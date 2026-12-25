# Tutorials and how-to guides

1. [Try the dashboard with the simulated robot](#1-try-the-dashboard-with-the-simulated-robot)
2. [Run against the real robot](#2-run-against-the-real-robot)
3. [Run a stop-time experiment](#3-run-a-stop-time-experiment)
4. [Build a reference library for edge matching](#4-build-a-reference-library-for-edge-matching)
5. [How-to: common tasks](#5-how-to-common-tasks)

---

## 1. Try the dashboard with the simulated robot

**You need:** Node.js 18+ and Python 3.11+. No hardware.

1. Install and build the frontend:

   ```bash
   cd "Yahboom Dashboard"
   npm install
   npm run build
   ```

2. Create the backend environment with the light demo dependencies:

   ```bash
   python -m venv backend/.venv
   backend/.venv/Scripts/python -m pip install -r requirements-demo.txt
   ```

   On macOS/Linux use `backend/.venv/bin/python`.

3. Start the backend in simulator mode:

   ```powershell
   cd backend
   $env:SIM_ROBOT = 1
   .venv\Scripts\python main.py
   ```

   On bash: `SIM_ROBOT=1 .venv/bin/python main.py`.

4. Open <http://localhost:3000>. The top bar shows a **SIMULATED ROBOT** badge and the status dot turns green within a second.
5. Open the layout menu in the top bar and choose **LiDAR View**. The **Local LiDAR Grid** shows the room around the robot and the **Persistent SLAM Map** starts filling in.
6. Drive with the **Movement Joystick** or **W A S D** (arrow keys pan/tilt the camera, **X** is e-stop). Watch the SLAM map grow and the **Event Log** record each command.
7. Drive straight at a wall. At 0.30 m the simulated safety node latches the **emergency stop**: the joystick stops working until you press resume on the **Emergency Stop** widget.
8. Press **EXPLORE** on the ROS Auto widget. The robot wanders on its own; press **STOP EXPLORING** to take control back.

For frontend hot reload, keep the backend running and start `npm run dev` in a second terminal; Vite proxies `/api` to port 3000.

## 2. Run against the real robot

**You need:** the Yahboom car with a Raspberry Pi running ROS 2, a LiDAR, a camera, Mosquitto on the Pi, and the Pi and your laptop on the same network.

### On the Pi

Copy `Yahboom Car/Code/` to the Pi, then run each script in its own terminal (SSH, VNC or HDMI):

```bash
# ROS 2 bridge: MQTT commands to /cmd_vel and servos, grid + drive status, auto explore
python3 mqtt_ros_node.py

# LiDAR safety stop (optional but recommended)
python3 lidar_safety_node.py

# Camera: WebRTC on :8080, /frame.jpg, MQTT frames for VIT
source ~/vit_env/bin/activate
python3 webrtc_server.py

# MobileCLIP embeddings and cache-aware offloading
source ~/vit_env/bin/activate
python3 VIT.py
```

### On the laptop

1. Copy `Yahboom Dashboard/.env.example` to `Yahboom Dashboard/.env` and set at least `MQTT_BROKER_IP` (the Pi's IP or `raspberrypi.local`). Delete the lines you don't set, so the defaults in `backend/config.py` apply. A line left blank, such as `FLASK_PORT=`, stops the backend from starting.
2. Install everything (this pulls PyTorch, Ultralytics and open_clip, so it takes a while):

   ```bash
   cd "Yahboom Dashboard"
   npm run setup
   ```

3. Start the backend and the frontend in two terminals:

   ```bash
   npm run dev:backend
   npm run dev
   ```

   In VS Code you can run the **Dashboard: Backend** and **Dashboard: Frontend** tasks instead.

4. Open the Vite URL. Click the eye icon in the top bar, type the Pi address if it differs from `.env`, and press **Connect**.

## 3. Run a stop-time experiment

The **Stop-Time Test Bench** (called Mission Test Bench in the widget picker) times a whole mission: from pressing START, through exploring, until the robot confirms it has stopped. To compare modes fairly, keep the start position and the object the same for every run. [How it is timed](implementation.md#stop-time-test-bench)

1. Put the target bottle somewhere ahead of the robot.
2. On the test bench choose a **Detection Mode**:
   - **YOLO**: the backend runs YOLOv8 on the camera frames (needs `ultralytics`).
   - **Cache Aware Offloading**: the Pi checks embeddings against its own cache and stops itself on a hit; misses are matched in the browser. START unlocks once the Pi reports `Cao_Ready`.
   The dashboard switches to the matching layout (Stop Test YOLO or Stop Test CAO).
3. Choose the **network type** and the **Stop Target** category, and set **Stop Similarity (%)**. Stop Target applies to Cache Aware Offloading; YOLO always looks for a bottle.
4. Press **START**. The robot starts exploring (`auto_on`). The bench records command time, movement start, mission end and mission time, and what stopped it (Cache Stop, Edge Stop, YOLO Stop or Manual). Using the e-stop cancels the run.
5. Measure the distance to the object in centimetres and type it into the row.
6. Repeat, then **Export CSV**.

To emulate a longer network path, raise the number of **hops** in the top bar. The delay is on by default at one hop. Each hop adds about 0.26 ms on average to every MQTT message and YOLO frame (live video is not delayed).

## 4. Build a reference library for edge matching

Edge matching compares live Pi embeddings with reference embeddings in `backend/app/services/vit/reference_library/<category>/`.

- **From the live camera:** add the **Live Reference Capture** widget, point the robot at the object, pick a category (for example `target_bottle`) and press capture. Take several angles.
- **From images:** add the **Upload Embeddings** widget and upload photos. This needs `torch` and `open_clip_torch` on the backend.
- **For the Pi cache:** run `capture_bottle_cache_multi.py` on the Pi while `VIT.py` is running to build `/home/pi/cache_embeddings.json`.

Choose which category triggers a stop with the **Stop Target** dropdown on the test bench.

## 5. How-to: common tasks

| Task | How |
|------|-----|
| Add or remove a widget | Press **P** (or the + button) to open the picker; remove with the widget's close button |
| Reset the layout | Choose a layout template from the top bar menu |
| Clear the SLAM map | Reset button on the Persistent SLAM Map widget (`POST /api/slam/reset`) |
| Change the backend port | `FLASK_PORT` in `.env`; also set `VITE_API_URL` for the Vite proxy |
| Use the MJPEG relay instead of WebRTC | `VIDEO_USE_MJPEG_RELAY=true` |
| Turn off YOLO | `YOLO_ENABLED=false` |
| See every API route and setting | [reference.md](reference.md) |
