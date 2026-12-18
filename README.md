# Yahboom Robot: web dashboard, edge vision and LiDAR SLAM

A full control stack for a Yahboom ROS 2 robot car on a Raspberry Pi: a React dashboard you drive the robot from, a Flask hub that speaks MQTT to the Pi, LiDAR occupancy-grid SLAM, a live WebRTC camera feed, and an experiment bench that measures how fast the robot stops when it sees a target object, comparing cloud YOLO against on-robot "cache-aware" vision embeddings.

No robot? Run it with **`SIM_ROBOT=1`**: a simulated robot in a small room answers the same MQTT commands and publishes the same LiDAR, drive and safety messages, so the whole dashboard works on a laptop.

![Driving the simulated robot: LiDAR grid, SLAM map and event log update live](docs/media/demo.gif)

> **Skills demonstrated:** TypeScript, React 18, Vite, Zustand, Tailwind, Python, Flask, MQTT (paho), ROS 2 (rclpy), WebRTC (aiortc), NumPy/SciPy, OpenCV, YOLOv8 (Ultralytics), MobileCLIP image embeddings. Techniques: occupancy-grid SLAM with correlative scan matching and ICP, edge/cloud offloading with an embedding cache, cosine-similarity image matching in the browser, real-time robot telemetry over pub/sub, latency experiments with Pi-clock timestamps, a hardware simulator that drops in behind the real MQTT client.

## Contents

- [Architecture](#architecture)
- [Features](#features)
- [Tech stack](#tech-stack)
- [Screenshots and video](#screenshots-and-video)
- [Quick start (simulated robot)](#quick-start-simulated-robot)
- [Running with the real robot](#running-with-the-real-robot)
- [Repository layout](#repository-layout)
- Docs: [Tutorials](docs/tutorials.md) · [Reference (API, env, widgets, MQTT)](docs/reference.md) · [Simulator](docs/simulator.md) · [Troubleshooting / FAQ](docs/troubleshooting.md)

## Architecture

```mermaid
flowchart LR
  subgraph Browser["Browser: React dashboard (Vite)"]
    UI[Widget grid<br/>joysticks, e-stop, event log]
    LG[LiDAR grid + SLAM map]
    VF[WebRTC video]
    I2I[Image-to-image matcher<br/>cosine similarity]
    TB[Stop-time test bench]
  end

  subgraph Hub["Flask backend (dashboard host)"]
    API["/api/* REST"]
    MS[mqtt_service<br/>commands, e-stop latch, events]
    SL[slam_service<br/>occupancy grid + scan matching]
    VS[vit_service<br/>embedding relay, reference library]
    YS[yolo_service<br/>YOLOv8 on camera frames]
    WR[WebRTC offer proxy]
  end

  subgraph Pi["Raspberry Pi on the robot"]
    BR[(Mosquitto<br/>MQTT broker)]
    ROS[mqtt_ros_node.py<br/>MQTT to ROS 2, auto-explore, grid]
    SAF[lidar_safety_node.py<br/>obstacle stop]
    CAM[webrtc_server.py<br/>camera, WebRTC :8080]
    VIT[VIT.py<br/>MobileCLIP embeddings + cache]
  end

  SIM[[sim_robot.py<br/>SIM_ROBOT=1 replaces the broker<br/>and the Pi with an in-process robot]]

  UI <--> API
  LG <--> API
  I2I <--> API
  TB <--> API
  VF <-->|SDP| WR
  API --- MS & SL & VS & YS
  MS <-->|yahboom/cmd, grid,<br/>drive/status, safety| BR
  SL <-->|yahboom/grid, cmd| BR
  VS <-->|vit/embedding, Cao_ON/OFF| BR
  YS <-->|camera/frame| BR
  WR <-->|HTTP :8080| CAM
  BR <--> ROS & SAF & CAM & VIT
  SIM -.-> MS
```

The browser only talks to the Flask backend. The backend talks MQTT to a broker on the Pi; the Pi scripts bridge MQTT to ROS 2 (motors, servos, LiDAR) and run the camera and vision models. In simulator mode `sim_robot.py` swaps paho's MQTT client for an in-process bus, so every backend service runs its normal code path against a fake robot.

## Features

- **Drive and steer**: movement and camera joysticks (8 directions plus camera pan/tilt), keyboard driving (W A S D to move, arrow keys for the camera, X for e-stop, C to recentre the camera, P for the widget picker), a full-screen Controller page, and a latched **emergency stop** that blocks movement until released.
- **Autonomous explore**: one button sends `auto_on`; the Pi wanders and avoids obstacles on its own.
- **LiDAR safety**: the Pi latches the e-stop when something is inside 0.30 m in front; the dashboard shows clear / warning / blocked with the distance.
- **Local LiDAR grid**: the robot-centric 120 x 120 occupancy grid (5 cm cells) at 5 Hz.
- **Persistent SLAM map**: the backend stitches grids into a growing room map with a correlative scan matcher, ICP and command dead-reckoning, and draws the robot's trajectory.
- **Live video**: WebRTC from the Pi camera, proxied through the backend.
- **Object stop, two ways** (the research part):
  - **YOLO (cloud)**: the backend runs YOLOv8 on camera frames and stops the robot when a bottle is seen above a confidence threshold.
  - **Cache-Aware Offloading (edge)**: the Pi computes MobileCLIP embeddings and checks its own cache; on a cache hit it stops itself, on a miss it forwards the embedding and the browser matches it against a reference library.
- **Stop-time test bench**: start a run, record Pi-clock timestamps for command, movement and stop, enter the stopping distance and export CSV to compare the modes.
- **Backhaul delay simulation**: add "hops" of artificial delay to MQTT traffic to emulate a longer network path.
- **Reference library**: capture live embeddings or upload images per category (target bottle, can, phone...).
- **Configurable layout**: drag, resize, add and remove widgets; presets for stop tests, VIT and LiDAR views; dark and light themes.
- **Simulator mode**: `SIM_ROBOT=1` for demos and development without hardware (no video, YOLO or VIT in this mode).

## Tech stack

| Layer | Technology |
|-------|------------|
| Frontend | React 18, TypeScript, Vite 6, Zustand, react-grid-layout, Tailwind CSS 4, Radix UI, MUI icons, lucide |
| Backend | Python 3.11, Flask, paho-mqtt, NumPy, SciPy (SLAM), Ultralytics YOLOv8 + OpenCV (optional), PyTorch + open_clip (optional) |
| Robot (Pi) | ROS 2 (rclpy), Mosquitto, aiortc WebRTC, OpenCV, MobileCLIP-S1 |
| Messaging | MQTT topics under `yahboom/*` (see [reference](docs/reference.md)) |

## Screenshots and video

| | |
|---|---|
| ![LiDAR view](docs/media/lidar-view.png) | ![Controller page](docs/media/controller.png) |
| **LiDAR view**: local grid, SLAM map, safety status, joystick | **Controller page**: full-screen driving controls |
| ![Stop test bench](docs/media/stop-test.png) | ![Widget picker](docs/media/widget-picker.png) |
| **Stop Test CAO layout**: test bench, VIT decoder, event log | **Widget picker**: add any widget to the grid |
| ![LiDAR safety e-stop](docs/media/estop.png) | |
| **Safety latch**: driving at a wall latches the e-stop at 0.30 m | |

Full recording (simulated robot, 70 s): [docs/media/demo.mp4](docs/media/demo.mp4)

All footage is from simulator mode. The video panel is empty because the simulator has no camera.

## Quick start (simulated robot)

Prerequisites: Node.js 18+, Python 3.11+.

```bash
cd "Yahboom Dashboard"
npm install
npm run build
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r requirements-demo.txt   # macOS/Linux: backend/.venv/bin/python
cd backend
SIM_ROBOT=1 .venv/Scripts/python main.py                              # PowerShell: $env:SIM_ROBOT=1; .venv\Scripts\python main.py
```

Open <http://localhost:3000>. The top bar shows **SIMULATED ROBOT** and a green status dot. Pick the **LiDAR View** layout and drive with the joystick or the Controller page. For frontend hot reload, run `npm run dev` in a second terminal and open the Vite URL instead.

More in [docs/tutorials.md](docs/tutorials.md) and [docs/simulator.md](docs/simulator.md).

## Running with the real robot

1. Copy `Yahboom Dashboard/.env.example` to `Yahboom Dashboard/.env` and set `MQTT_BROKER_IP` to the Pi.
2. `cd "Yahboom Dashboard" && npm run setup` (installs everything, including YOLO and CLIP).
3. On the Pi, start `mqtt_ros_node.py`, `lidar_safety_node.py`, `webrtc_server.py` and `VIT.py` (see [Tutorial 2](docs/tutorials.md#2-run-against-the-real-robot)).
4. `npm run dev:backend` and `npm run dev`, then press **Connect**.

## Repository layout

```
Yahboom Dashboard/          web app
  src/                      React frontend (widgets in app/components/Widgets.tsx)
  backend/                  Flask hub: routes/, services/, slam_service.py, sim_robot.py
  .env.example              settings template (copy to .env, never commit .env)
  requirements.txt          full backend deps; requirements-demo.txt for the simulator
Yahboom Car/Code/           Raspberry Pi scripts (ROS 2 bridge, LiDAR safety, WebRTC, VIT)
Yahboom Car/Embedding Snashots/  example embedding dumps (reference only)
deploy/deployer.json        manifest for the hosted simulator demo
docs/                       tutorials, reference, simulator, troubleshooting, media
```

## Credits

UI components from shadcn/ui (MIT): see [ATTRIBUTIONS.md](Yahboom%20Dashboard/ATTRIBUTIONS.md). YOLOv8 by Ultralytics; MobileCLIP by Apple.
