# Troubleshooting and FAQ

## Backend

**`Port 3000 is already in use — another backend is still running.`**
Only one backend may run. Stop the other terminal or VS Code task, or set `FLASK_PORT` to another port (and `VITE_API_URL` to match).

**`Backend venv not found. Run: npm run setup:backend`**
`npm run dev:backend` always uses `backend/.venv`. Create it with `npm run setup:backend`, or follow the simulator steps in the [tutorials](tutorials.md#1-try-the-dashboard-with-the-simulated-robot).

**`Python dependencies are installed in backend/.venv, but you are using system Python`**
Run `backend/.venv/Scripts/python main.py` (or `npm run dev:backend`) instead of a global `python`.

**`Failed to load YOLOv8: No module named 'ultralytics'`**
Harmless unless you want YOLO mode. Install the full `requirements.txt`, or set `YOLO_ENABLED=false` to silence it. The simulator never needs it.

**Startup is slow (10-20 s) on Windows.**
NumPy and SciPy import slowly on first run, and the full install also loads PyTorch. Wait for `Running on http://...`.

**`ValueError: invalid literal for int() with base 10: ''` at startup.**
A numeric setting in `.env` is blank, for example `FLASK_PORT=`. Give it a value or delete the line.

## Connection

**The status dot stays red.**
- Check the Pi is reachable: `ping raspberrypi.local`.
- Check Mosquitto is running on the Pi and listening on 1883 (`MQTT_BROKER_PORT`).
- Check the IP in the top bar (eye icon) or `MQTT_BROKER_IP` in `.env`.

**Commands return `Emergency stop is active — resume control first.` (HTTP 403).**
The e-stop is latched, either by you or by the LiDAR safety node. Press resume on the Emergency Stop widget. Camera, `stop`, `auto_off` and e-stop commands still work while latched.

**The robot stops by itself near walls.**
That is `lidar_safety_node.py` latching the e-stop at 0.35 m (0.30 m in the simulator). Press resume, then back away. During auto-explore the real robot only pauses and turns away.

## Video and vision

**No video.**
The backend probes `http://<pi>:8080` every 12 s. Start `webrtc_server.py` on the Pi and wait for the next probe, or check `GET /api/stream_status?force=1`. The simulator has no camera, so video is always empty there.

**YOLO shows "paused".**
YOLO only runs in the YOLO detection mode; it pauses in Cache Aware Offloading mode.

**Cache Aware START stays disabled.**
START waits for the Pi to publish `Cao_Ready` on `yahboom/cache_aware/ready`. Make sure `VIT.py` is running and `/home/pi/cache_embeddings.json` exists.

**Edge Stop never fires.**
It works only in Cache Aware Offloading mode, after START, with the dashboard open. Check the **Stop Target** category has samples at the current embedding size, and that the similarity threshold is not set above what you see in the VIT decoder widget.

## SLAM

**The map smears or doubles walls.**
SLAM uses command dead-reckoning (`SLAM_LINEAR_MPS`, `SLAM_ANGULAR_RPS`) as its motion hint. If the real robot is faster or slower than these, tune them in `.env`; it is the calibration knob. Reset the map after changing settings.

**The SLAM map smears during auto-explore, even in the simulator.**
Auto-explore sends no motion commands, so SLAM has only ICP and the correlative scan matcher to track the robot, and on clean scans they under-count forward motion. Manual driving holds up better because commands feed dead-reckoning. A wheel-odometry topic would fix this properly; until then reset the map (CLEAR) and map by driving manually.

## FAQ

**Is there a login?** No. `LoginPage.tsx` is an unused mock screen; the dashboard opens directly.

**Where are settings stored?** Backend settings come from `.env` (see `.env.example`). Browser preferences (layout, broker IP, test bench mode, stop target) live in `localStorage`.

**Is `.env` committed?** No. It was removed from the repository; copy `.env.example` instead. Never commit real credentials.

**Do I need a GPU?** No. YOLOv8n runs on CPU; MobileCLIP runs on the Pi.
