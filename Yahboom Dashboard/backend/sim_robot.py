"""
Simulated Yahboom robot for demos without hardware (SIM_ROBOT=1).

Replaces paho's MQTT client with an in-process bus, so every backend service
(mqtt_service, slam_service, vit_service) runs its normal code path. A
simulated robot in a small room subscribes to yahboom/cmd and publishes the
same payloads mqtt_ros_node.py and lidar_safety_node.py publish on the Pi:
the robot-centric occupancy grid, drive status and LiDAR safety status.

Not simulated: the camera (no video, YOLO or VIT embeddings).
"""

from __future__ import annotations

import json
import math
import threading
import time

import numpy as np
import paho.mqtt.client as mqtt

# ── In-process MQTT bus ───────────────────────────────────────────────────────

_subs: dict[str, list["FakeClient"]] = {}
_lock = threading.Lock()


class _Msg:
    def __init__(self, topic: str, payload: bytes):
        self.topic = topic
        self.payload = payload
        self.qos = 0
        self.retain = False


class _Info:
    rc = 0
    is_published = staticmethod(lambda: True)

    def wait_for_publish(self, timeout=None):
        return None


def publish(topic: str, payload) -> None:
    if isinstance(payload, str):
        payload = payload.encode()
    with _lock:
        clients = list(_subs.get(topic, ()))
    for c in clients:
        if c.on_message:
            try:
                c.on_message(c, None, _Msg(topic, payload))
            except Exception:  # a subscriber bug must not kill the publisher
                pass


class FakeClient:
    """Just enough of paho.mqtt.client.Client for this backend."""

    def __init__(self, *args, **kwargs):
        self.on_connect = None
        self.on_disconnect = None
        self.on_message = None

    def connect(self, *_args, **_kwargs):
        if self.on_connect:
            threading.Timer(0.05, self.on_connect, (self, None, {}, 0)).start()
        return 0

    def subscribe(self, topic, *_args, **_kwargs):
        with _lock:
            lst = _subs.setdefault(topic, [])
            if self not in lst:
                lst.append(self)
        return (0, 1)

    def publish(self, topic, payload=None, *_args, **_kwargs):
        publish(topic, payload or b"")
        return _Info()

    def disconnect(self, *_args, **_kwargs):
        with _lock:
            for lst in _subs.values():
                if self in lst:
                    lst.remove(self)
        return 0

    def loop_start(self):
        return 0

    def loop_stop(self, *_args):
        return 0

    def is_connected(self):
        return True


# ── Room + robot ──────────────────────────────────────────────────────────────

# Wall segments (x1, y1, x2, y2) in metres: a 6 x 4 m room, a half wall and two boxes.
def _box(x, y, w, h):
    return [(x, y, x + w, y), (x + w, y, x + w, y + h),
            (x + w, y + h, x, y + h), (x, y + h, x, y)]


_WALLS = np.array(
    _box(-3.0, -2.0, 6.0, 4.0)
    + [(0.8, 2.0, 0.8, 0.4)]
    + _box(-2.2, 0.8, 0.6, 0.5)
    + _box(1.6, -1.4, 0.5, 0.5),
    dtype=np.float64,
)

# Match the SLAM dead-reckoning model so manual driving stays consistent.
LIN_MPS = 0.25
ANG_RPS = 1.1
MAX_RANGE = 3.0          # mqtt_ros_node.MAX_SCAN_RANGE
RES = 0.05               # mqtt_ros_node.GRID_RESOLUTION
SIZE = int(MAX_RANGE * 2 / RES)
BLOCK_M = 0.30           # lidar_safety_node stop distance
WARN_M = 0.50
N_RAYS = 360

_V = {"fwd": 1, "fwdleft": 1, "fwdright": 1, "bck": -1, "bckleft": -1, "bckright": -1}
_W = {"left": 1, "fwdleft": 1, "bckleft": 1, "right": -1, "fwdright": -1, "bckright": -1}


def raycast(x: float, y: float, th: float) -> np.ndarray:
    """Range per ray (ROS convention: angle 0 = forward, CCW positive)."""
    ang = th + np.linspace(-math.pi, math.pi, N_RAYS, endpoint=False)
    dx, dy = np.cos(ang)[:, None], np.sin(ang)[:, None]
    x1, y1, x2, y2 = (_WALLS[:, i][None, :] for i in range(4))
    ex, ey = x2 - x1, y2 - y1
    den = dx * ey - dy * ex
    with np.errstate(divide="ignore", invalid="ignore"):
        t = ((x1 - x) * ey - (y1 - y) * ex) / den
        u = ((x1 - x) * dy - (y1 - y) * dx) / den
    t = np.where((np.abs(den) > 1e-9) & (t > 0) & (u >= 0) & (u <= 1), t, np.inf)
    return t.min(axis=1)


def build_grid(ranges: np.ndarray) -> list[list[int]]:
    """Same layout as mqtt_ros_node.build_grid: row = forward (up), col = +y."""
    c = SIZE // 2
    grid = np.full((SIZE, SIZE), -1, dtype=np.int8)
    ang = np.linspace(-math.pi, math.pi, N_RAYS, endpoint=False)
    for a, d in zip(ang, ranges):
        hit = d <= MAX_RANGE
        d = min(d, MAX_RANGE)
        x, y = d * math.cos(a), d * math.sin(a)
        for f in np.linspace(0, 1, max(1, int(d / RES)), endpoint=False):
            r, col = c - int(round(x * f / RES)), c + int(round(y * f / RES))
            if 0 <= r < SIZE and 0 <= col < SIZE and grid[r, col] != 1:
                grid[r, col] = 0
        if hit:
            r, col = c - int(round(x / RES)), c + int(round(y / RES))
            if 0 <= r < SIZE and 0 <= col < SIZE:
                grid[r, col] = 1
    return grid.tolist()


class SimRobot:
    def __init__(self):
        self.x, self.y, self.th = -1.5, -0.8, 0.0
        self.cmd = "stop"
        self.auto = False
        self.estop = False
        self.ranges = raycast(self.x, self.y, self.th)
        self._bus = FakeClient()
        self._bus.on_message = self._on_cmd

    def _on_cmd(self, _c, _u, msg):
        cmd = msg.payload.decode(errors="replace").strip()
        if cmd == "estop_on":
            self.estop, self.auto, self.cmd = True, False, "stop"
        elif cmd == "estop_off":
            self.estop = False
        elif cmd == "auto_on" and not self.estop:
            self.auto = True
        elif cmd == "auto_off":
            self.auto, self.cmd = False, "stop"
        elif cmd == "stop":
            self.cmd = "stop"
        elif cmd in _V or cmd in _W:
            if not self.estop:
                self.auto, self.cmd = False, cmd
        else:
            return
        # mqtt_ros_node publishes drive status as soon as a command lands.
        self.publish_drive()

    def publish_drive(self) -> None:
        publish("yahboom/drive/status", json.dumps({**self.payload(), "status": self._status()}))

    def _sector(self, lo_deg: float, hi_deg: float) -> float:
        ang = np.degrees(np.linspace(-math.pi, math.pi, N_RAYS, endpoint=False))
        return float(np.min(self.ranges[(ang >= lo_deg) & (ang <= hi_deg)]))

    def _status(self) -> str:
        if self.estop:
            return "estop_active"
        if self.auto:
            return "auto_exploring"
        return {"fwd": "moving_forward", "bck": "moving_backward", "left": "turning_left",
                "right": "turning_right", "fwdleft": "moving_forward_left",
                "fwdright": "moving_forward_right", "bckleft": "moving_backward_left",
                "bckright": "moving_backward_right"}.get(self.cmd, "stopped")

    def step(self, dt: float) -> None:
        front = self._sector(-20, 20)
        cmd = self.cmd
        if self.auto:  # wander: go forward, turn left away from walls
            cmd = "fwd" if front > WARN_M + 0.1 else "left"
        v = _V.get(cmd, 0) * LIN_MPS
        w = _W.get(cmd, 0) * ANG_RPS
        if v > 0 and front < BLOCK_M:
            if not self.auto:  # lidar_safety_node latches the e-stop
                publish("yahboom/cmd", "estop_on")
            v = 0.0
        if v < 0 and self._sector(160, 180) < 0.2 and self._sector(-180, -160) < 0.2:
            v = 0.0
        self.th = (self.th + w * dt + math.pi) % (2 * math.pi) - math.pi
        self.x += math.cos(self.th) * v * dt
        self.y += math.sin(self.th) * v * dt
        self.ranges = raycast(self.x, self.y, self.th)

    def payload(self) -> dict:
        r = lambda lo, hi: round(min(self._sector(lo, hi), 9.99), 2)
        return {"front": r(-20, 20), "left": r(70, 110), "right": r(-110, -70),
                "front_left": r(20, 75), "front_right": r(-75, -20),
                "rear": r(160, 180), "rear_left": r(110, 160), "rear_right": r(-160, -110),
                "auto_mode": self.auto, "estop_active": self.estop, "timestamp": time.time()}

    def run(self) -> None:
        self._bus.subscribe("yahboom/cmd")
        last, tick = time.time(), 0
        while True:
            time.sleep(0.1)
            now = time.time()
            self.step(now - last)
            last, tick = now, tick + 1
            if tick % 2 == 0:  # 5 Hz like GRID_PUBLISH_RATE
                p = self.payload()
                publish("yahboom/grid", json.dumps({**p, "grid": build_grid(self.ranges),
                                                    "resolution": RES, "size": SIZE,
                                                    "robot_row": SIZE // 2, "robot_col": SIZE // 2}))
                self.publish_drive()
                front = p["front"]
                state = "blocked" if front < BLOCK_M else "warning" if front < WARN_M else "clear"
                if self.auto:
                    state = "auto_" + state
                publish("yahboom/safety/status",
                        f"{state},distance={front:.2f}m,estop={str(self.estop).lower()},"
                        f"auto={str(self.auto).lower()}")


def install() -> None:
    """Swap paho's Client for the in-process bus and start the robot."""
    mqtt.Client = FakeClient
    threading.Thread(target=SimRobot().run, daemon=True, name="sim-robot").start()


if __name__ == "__main__":
    # Self-check: walls are hit, grid has obstacles, safety stops at the wall.
    bot = SimRobot()
    assert np.isfinite(bot.ranges).all() and bot.ranges.max() < 7
    g = np.array(build_grid(bot.ranges))
    assert g.shape == (SIZE, SIZE) and (g == 1).sum() > 50 and (g == 0).sum() > 500
    seen = []
    probe = FakeClient()
    probe.on_message = lambda _c, _u, m: seen.append(m.payload.decode())
    probe.subscribe("yahboom/cmd")
    bot.cmd = "fwd"
    for _ in range(400):
        bot.step(0.1)
    assert bot._sector(-20, 20) >= BLOCK_M - 0.05 and "estop_on" in seen, "safety stop failed"
    print("sim_robot self-check OK")
