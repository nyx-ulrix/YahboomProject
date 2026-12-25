"""
YOLOv8 object detection on the live Pi video relay.

Uses Ultralytics YOLOv8 weights from the Hugging Face model hub:
https://huggingface.co/Ultralytics/YOLOv8
"""

from __future__ import annotations

import base64
import logging
import queue
import threading
import time
from datetime import datetime, timezone
from typing import Any

import numpy as np

from config import (
    YOLO_CONFIDENCE,
    YOLO_ENABLED,
    YOLO_HF_REPO,
    YOLO_IMGSZ,
    YOLO_MODEL_FILE,
    YOLO_READINGS_STALE_MS,
    SIM_ROBOT,
)

log = logging.getLogger("yolo")

_MAX_SESSION = 500


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _iso_age_ms(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        ts = datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
        return int((time.time() - ts) * 1000)
    except (TypeError, ValueError):
        return None


class YoloService:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model = None
        self._model_error: str | None = None
        self._model_path: str | None = None
        self._enabled = YOLO_ENABLED
        self._confidence = YOLO_CONFIDENCE
        self._imgsz = YOLO_IMGSZ
        self._last_frame_at: str | None = None
        self._latest: dict[str, Any] | None = None
        self._session: list[dict[str, Any]] = []
        self._video_active = False
        self._inference_count = 0
        self._started = False
        self._frame_listener = self._on_frame
        self._detection_mode = "cloud_aware"
        # One pending frame is enough: while inference is busy, replace it with
        # the newest arrival so the worker never drains a stale-frame backlog.
        self._frame_queue: queue.Queue[tuple[int, bytes]] = queue.Queue(maxsize=1)
        self._frame_generation = 0
        self._frame_worker_thread: threading.Thread | None = None

    def _is_inference_enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def sync_detection_mode(self, mode: str) -> bool:
        """Run YOLO inference only in cloud_aware (YOLO) test-bench mode."""
        if mode == "edge_aware":
            mode = "cloud_aware"
        should_run = mode == "cloud_aware" and YOLO_ENABLED
        with self._lock:
            prev_mode = self._detection_mode
            was_enabled = self._enabled
            self._detection_mode = mode
        if not should_run:
            self.clear_session()
        enabled = self.set_enabled(should_run)
        if prev_mode != mode or was_enabled != enabled:
            if enabled:
                log.info("YOLO running — detection mode %s", mode)
            else:
                log.info("YOLO paused — detection mode %s", mode)
        return enabled

    def start_background(self) -> None:
        if self._started:
            return
        self._started = True
        from app.services.video_relay import video_relay
        video_relay.add_frame_listener(self._frame_listener)
        self._ensure_frame_worker()
        try:
            from app.services.vit.vit_service import vit_service
            self.sync_detection_mode(vit_service.get_detection_mode())
        except Exception:
            pass
        if self._is_inference_enabled():
            threading.Thread(
                target=self._load_model_async,
                name="yolo-model-load",
                daemon=True,
            ).start()

    def _load_model_async(self) -> None:
        try:
            self._ensure_model()
        except Exception as exc:
            log.warning("YOLO model load failed: %s", exc)

    def _resolve_weights_path(self) -> str:
        """Load YOLOv8 weights from Ultralytics/YOLOv8 on Hugging Face when available."""
        try:
            from huggingface_hub import hf_hub_download

            path = hf_hub_download(repo_id=YOLO_HF_REPO, filename=YOLO_MODEL_FILE)
            log.info("Loaded YOLOv8 weights from Hugging Face %s (%s)", YOLO_HF_REPO, YOLO_MODEL_FILE)
            return path
        except Exception as exc:
            log.warning(
                "Hugging Face download failed (%s); using Ultralytics hub for %s",
                exc,
                YOLO_MODEL_FILE,
            )
            return YOLO_MODEL_FILE

    def _ensure_model(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            if SIM_ROBOT:
                self._model_error = "not available in the simulator (no camera)"
                raise RuntimeError(self._model_error)
            try:
                from ultralytics import YOLO

                weights = self._resolve_weights_path()
                model = YOLO(weights)
                self._model = model
                self._model_path = weights
                self._model_error = None
                log.info("YOLOv8 ready (%s)", weights)
            except Exception as exc:
                self._model_error = str(exc)
                log.error("Failed to load YOLOv8: %s", exc)
                raise

    def set_enabled(self, enabled: bool) -> bool:
        with self._lock:
            self._enabled = enabled
            if not enabled:
                self._invalidate_pending_frames_locked()
        if enabled and self._model is None:
            threading.Thread(
                target=self._load_model_async,
                name="yolo-model-load",
                daemon=True,
            ).start()
        if enabled:
            self._ensure_frame_worker()
        return self._enabled

    def set_confidence(self, value: float) -> float:
        conf = max(0.01, min(1.0, float(value)))
        with self._lock:
            self._confidence = conf
        return conf

    def clear_session(self) -> None:
        with self._lock:
            self._invalidate_pending_frames_locked()
            self._session.clear()
            self._latest = None
            self._last_frame_at = None
            self._video_active = False

    def _invalidate_pending_frames_locked(self) -> None:
        """Invalidate in-flight work and discard the pending frame."""
        self._frame_generation += 1
        while True:
            try:
                self._frame_queue.get_nowait()
            except queue.Empty:
                break
            else:
                self._frame_queue.task_done()

    def _ensure_frame_worker(self) -> None:
        with self._lock:
            if self._frame_worker_thread and self._frame_worker_thread.is_alive():
                return
            self._frame_worker_thread = threading.Thread(
                target=self._frame_worker_loop,
                name="yolo-frame-worker",
                daemon=True,
            )
            self._frame_worker_thread.start()

    def _enqueue_frame(self, jpeg: bytes) -> None:
        """Keep only the newest frame waiting for inference."""
        if not jpeg:
            return
        with self._lock:
            if not self._enabled:
                return
            generation = self._frame_generation
            try:
                self._frame_queue.put_nowait((generation, jpeg))
            except queue.Full:
                # The worker is still processing its previous frame. Replace
                # the pending frame so its next inference uses the latest one.
                try:
                    self._frame_queue.get_nowait()
                except queue.Empty:
                    pass
                else:
                    self._frame_queue.task_done()
                self._frame_queue.put_nowait((generation, jpeg))

    def _frame_worker_loop(self) -> None:
        while True:
            generation, jpeg = self._frame_queue.get()
            try:
                if not self._frame_is_current(generation):
                    continue
                self._apply_frame_hop_delay()
                if not self._frame_is_current(generation):
                    continue
                self._process_jpeg(jpeg, generation)
            finally:
                self._frame_queue.task_done()

    def _frame_is_current(self, generation: int) -> bool:
        with self._lock:
            return self._enabled and generation == self._frame_generation

    def _note_frame(self, generation: int) -> bool:
        with self._lock:
            if not self._enabled or generation != self._frame_generation:
                return False
            self._last_frame_at = _now_iso()
            self._video_active = True
            return True

    def _frame_input_fresh(self) -> bool:
        if self._last_frame_at is None:
            return False
        age = _iso_age_ms(self._last_frame_at)
        return age is not None and age < YOLO_READINGS_STALE_MS

    def _expire_stale_readings(self) -> None:
        with self._lock:
            if self._latest is not None and not self._frame_input_fresh():
                self._latest = None
            if not self._frame_input_fresh():
                self._video_active = False

    @staticmethod
    def _apply_frame_hop_delay() -> float:
        """Simulate wired-backhaul delay on YOLO frame ingest when hops are enabled."""
        try:
            from app.services.backhaul_delay import backhaul_delay

            return backhaul_delay.apply()
        except Exception:
            return 0.0

    def handle_mqtt_frame(self, payload: dict[str, Any]) -> None:
        """Decode a JPEG frame published by webrtc_server.py on yahboom/camera/frame."""
        jpg_b64 = payload.get("jpg_b64")
        if not jpg_b64:
            return
        try:
            jpeg = base64.b64decode(jpg_b64)
        except Exception:
            return
        self._enqueue_frame(jpeg)

    def _on_frame(self, jpeg: bytes) -> None:
        self._enqueue_frame(jpeg)

    def _process_jpeg(self, jpeg: bytes, generation: int) -> None:
        if not self._frame_is_current(generation):
            return
        if not self._note_frame(generation):
            return

        try:
            self._ensure_model()
        except Exception:
            return

        if self._model is None:
            return

        try:
            import cv2

            arr = np.frombuffer(jpeg, dtype=np.uint8)
            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if frame is None:
                return

            height, width = frame.shape[:2]
            with self._lock:
                conf = self._confidence
                imgsz = self._imgsz

            results = self._model.predict(
                frame,
                verbose=False,
                conf=conf,
                imgsz=imgsz,
            )
            detections = self._parse_results(results[0])
            if not detections:
                # Keep the last reading visible — empty frames are normal between hits.
                return

            top = detections[0]
            payload = {
                "timestamp": _now_iso(),
                "frame_width": width,
                "frame_height": height,
                "detections": detections,
                "top_detection": top,
            }
            with self._lock:
                if not self._enabled or generation != self._frame_generation:
                    return
                self._latest = payload
                self._session.append({
                    "timestamp": payload["timestamp"],
                    "top_label": top["label"],
                    "top_confidence": top["confidence_percent"],
                    "detection_count": len(detections),
                })
                if len(self._session) > _MAX_SESSION:
                    self._session = self._session[-_MAX_SESSION:]
                self._inference_count += 1
        except Exception as exc:
            with self._lock:
                self._model_error = str(exc)
            log.warning("YOLO inference error: %s", exc)

    @staticmethod
    def _parse_results(result) -> list[dict[str, Any]]:
        boxes = getattr(result, "boxes", None)
        if boxes is None or len(boxes) == 0:
            return []

        names = result.names or {}
        parsed: list[dict[str, Any]] = []
        for box in boxes:
            cls_id = int(box.cls[0])
            conf = float(box.conf[0])
            label = str(names.get(cls_id, f"class_{cls_id}"))
            xyxy = [float(v) for v in box.xyxy[0].tolist()]
            parsed.append({
                "label": label,
                "class_id": cls_id,
                "confidence": conf,
                "confidence_percent": round(conf * 100.0, 1),
                "bbox": xyxy,
            })

        parsed.sort(key=lambda d: d["confidence"], reverse=True)
        return parsed

    def get_status(self) -> dict[str, Any]:
        self._expire_stale_readings()
        with self._lock:
            latest = self._latest
            session_count = len(self._session)
            enabled = self._enabled
            model_ready = self._model is not None
            model_error = self._model_error
            model_path = self._model_path
            confidence = self._confidence
            inference_count = self._inference_count
            last_frame_at = self._last_frame_at
            readings_fresh = self._frame_input_fresh()
            detection_mode = self._detection_mode
            paused_for_cache_aware = detection_mode == "cache_aware_offloading"
        try:
            from app.services.video_relay import video_relay
            stream_relay_active = video_relay.is_active()
        except Exception:
            stream_relay_active = False

        return {
            "enabled": enabled,
            "detection_mode": detection_mode,
            "paused_for_cache_aware": paused_for_cache_aware,
            "stream_relay_active": stream_relay_active,
            "model_ready": model_ready,
            "model_error": model_error,
            "model_file": YOLO_MODEL_FILE,
            "model_repo": YOLO_HF_REPO,
            "model_path": model_path,
            "model_family": "YOLOv8",
            "video_active": readings_fresh,
            "readings_fresh": readings_fresh,
            "last_frame_at": last_frame_at,
            "readings_stale_ms": YOLO_READINGS_STALE_MS,
            "confidence_threshold": confidence,
            "confidence_threshold_percent": round(confidence * 100.0, 1),
            "inference_interval_sec": 0.0,
            "inference_count": inference_count,
            "latest": latest,
            "detection_count": len(latest["detections"]) if latest else 0,
            "session_count": session_count,
        }


yolo_service = YoloService()
