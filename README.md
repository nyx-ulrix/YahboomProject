<h1 align="center">Yahboom Robot</h1>
<p align="center"><strong>Web dashboard, edge vision and LiDAR SLAM for a ROS 2 robot car.</strong></p>
<p align="center">
  <a href="https://yahboom.liewjiaen.com">Live demo (simulated robot)</a> ·
  <a href="docs/tutorials.md">Tutorials</a> ·
  <a href="docs/architecture.md">Architecture</a> ·
  <a href="docs/implementation.md">Implementation</a> ·
  <a href="docs/reference.md">Reference</a> ·
  <a href="docs/decisions.md">Decisions</a> ·
  <a href="docs/simulator.md">Simulator</a> ·
  <a href="docs/troubleshooting.md">Troubleshooting</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/React-18-149ECA?logo=react&logoColor=white" alt="React 18">
  <img src="https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/Flask-2.3-000000?logo=flask&logoColor=white" alt="Flask 2.3">
  <img src="https://img.shields.io/badge/ROS_2-rclpy-22314E?logo=ros&logoColor=white" alt="ROS 2">
  <img src="https://img.shields.io/badge/MQTT-Mosquitto-3C5280?logo=eclipsemosquitto&logoColor=white" alt="MQTT">
  <img src="https://img.shields.io/badge/Vision-YOLOv8_%2B_MobileCLIP-7C3AED" alt="YOLOv8 and MobileCLIP">
</p>

This team project turns a Yahboom ROS 2 car on a Raspberry Pi into an experiment platform. A web dashboard drives the robot, shows its LiDAR and camera live, and maps the room. The research question is where vision should run: when the robot sees a target object, should it decide on the Pi, in the browser, or on a server? A built-in test bench times each approach.

No robot? Set **`SIM_ROBOT=1`**. A simulated robot in a small room answers the same MQTT commands and publishes the same LiDAR, drive and safety messages, so the dashboard works on a laptop. The [live demo](https://yahboom.liewjiaen.com) runs this mode; the server starts on your first visit, so give it a few seconds.

![Driving the simulated robot: LiDAR grid, SLAM map and event log update live](docs/media/demo.gif)

[Full recording](docs/media/demo.mp4) (70 s, simulated robot).

## Contents

[Features](#features) · [Screens](#screens) · [Skills demonstrated](#skills-demonstrated) · [System diagram](#system-diagram) · [Data flow](#data-flow) · [Three ways to stop](#three-ways-to-stop) · [Engineering trade-offs](#engineering-trade-offs) · [Tech stack](#tech-stack) · [Quickstart](#quickstart-simulated-robot) · [Real robot](#running-with-the-real-robot) · [Configuration](#configuration) · [Testing](#testing) · [Deployment](#deployment) · [Known limitations](#known-limitations) · [Project structure](#project-structure) · [Documentation](#documentation) · [Team and credits](#team-and-credits)

## Features

| Area | What it does |
|---|---|
| Drive and steer | Movement and camera joysticks, keyboard control, a full-screen Controller page, and a latched **emergency stop** |
| Autonomous explore | One button sends `auto_on`; the Pi wanders and avoids obstacles by itself |
| LiDAR safety | A separate node on the Pi stops the car when something is within 0.35 m in front. The dashboard shows clear, warning or blocked, with the distance |
| Local LiDAR grid | A 120 × 120 occupancy grid (5 cm cells) around the robot, at 5 Hz |
| Persistent SLAM map | The backend joins those grids into a growing room map and draws the robot's path |
| Live video | WebRTC from the Pi camera, set up through the backend |
| Object stop | YOLOv8 on the backend, or MobileCLIP embeddings matched on the Pi and in the browser |
| Stop-time test bench | Runs repeated trials, records what stopped the robot and how long the run took, and exports CSV |
| Backhaul delay | Adds simulated network hops to MQTT traffic |
| Reference library | Capture live embeddings or upload photos, grouped by object |
| Configurable layout | Drag, resize, add and remove widgets, with presets and light and dark themes |

Keyboard: `W A S D` drive, arrow keys move the camera, `C` recentres it, `X` is e-stop, `P` opens the widget picker.

## Screens

| | |
|---|---|
| ![LiDAR view](docs/media/lidar-view.png) | ![Controller page](docs/media/controller.png) |
| **LiDAR view**: local grid, SLAM map, safety status, joystick | **Controller page**: full-screen driving controls |
| ![Stop test bench](docs/media/stop-test.png) | ![Widget picker](docs/media/widget-picker.png) |
| **Stop Test CAO layout**: test bench, embedding decoder, event log | **Widget picker**: add any widget to the grid |
| ![LiDAR safety e-stop](docs/media/estop.png) | |
| **Safety latch**: driving at a wall latches the e-stop (0.30 m in the simulator) | |

All footage is from simulator mode. The video panel is empty because the simulator has no camera.

## Skills demonstrated

This was built by a team, so these describe the project rather than one person's share.

| Skill | Where to see it |
|---|---|
| SLAM and numerical Python | Scan matching by FFT, ICP and log-odds mapping in [`slam_service.py`](Yahboom%20Dashboard/backend/slam_service.py), explained [step by step](docs/implementation.md#slam) |
| Robotics with ROS 2 | The [MQTT bridge and explore logic](Yahboom%20Car/Code/mqtt_ros_node.py) and an independent [safety node](Yahboom%20Car/Code/lidar_safety_node.py) |
| Edge and cloud vision | MobileCLIP embeddings with an on-robot cache in [`VIT.py`](Yahboom%20Car/Code/VIT.py), and YOLOv8 in [`yolo_service.py`](Yahboom%20Dashboard/backend/app/services/yolo_service.py) |
| Real-time messaging | MQTT topics between six processes; see the [message map](docs/architecture.md#mqtt-topics) |
| Full-stack web | React and Zustand in [`src/`](Yahboom%20Dashboard/src), Flask blueprints in [`backend/app/`](Yahboom%20Dashboard/backend/app) |
| WebRTC | [`webrtc_server.py`](Yahboom%20Car/Code/webrtc_server.py) on the Pi and an offer proxy in the backend |
| Testing without hardware | [`sim_robot.py`](Yahboom%20Dashboard/backend/sim_robot.py) replaces the MQTT client, so the real service code runs unchanged |

## System diagram

```mermaid
flowchart LR
  subgraph Browser["Browser: React dashboard"]
    UI["Widget grid<br/>joysticks, e-stop, event log"]
    LG["LiDAR grid and SLAM map"]
    VF["WebRTC video"]
    I2I["Image-to-image matcher<br/>cosine similarity"]
    TB["Stop-time test bench"]
  end

  subgraph Hub["Flask backend"]
    API["/api/* REST"]
    MS["mqtt_service<br/>commands, e-stop latch, events"]
    SL["slam_service<br/>map and scan matching"]
    VS["vit_service<br/>embedding relay"]
    YS["yolo_service<br/>YOLOv8 on camera frames"]
    WR["WebRTC offer proxy"]
  end

  subgraph Pi["Raspberry Pi on the robot"]
    BR[("Mosquitto<br/>MQTT broker")]
    ROS["mqtt_ros_node.py<br/>MQTT to ROS 2, explore, grid"]
    SAF["lidar_safety_node.py<br/>obstacle stop"]
    CAM["webrtc_server.py<br/>camera, WebRTC"]
    VIT["VIT.py<br/>MobileCLIP and cache"]
  end

  SIM["sim_robot.py<br/>SIM_ROBOT=1 stands in for the Pi"]

  UI <--> API
  LG <--> API
  I2I <--> API
  TB <--> API
  VF <-- "SDP offer" --> WR
  API --- MS & SL & VS & YS
  MS <-- "commands, grid, status" --> BR
  SL <-- "grid, commands" --> BR
  VS <-- "embeddings, Cao_ON / Cao_OFF" --> BR
  BR -- "camera frames" --> YS
  WR <-- "HTTP :8080" --> CAM
  BR <--> ROS & SAF & CAM & VIT
  SIM -.-> MS
```

The browser sends every request to the Flask backend. The video stream itself is WebRTC from the Pi. The backend talks MQTT to a broker on the Pi, where separate scripts drive the motors, watch the LiDAR and run the camera and vision model. More in [Architecture](docs/architecture.md).

## Data flow

1. **Command.** A joystick move becomes `POST /api/send_command`. The backend refuses movement while the e-stop is latched, then publishes to `yahboom/cmd`.
2. **Move.** `mqtt_ros_node.py` turns the command into a ramped velocity on `/cmd_vel`, 20 times a second.
3. **Sense.** The same node turns LiDAR scans into a grid and publishes it at 5 Hz. The safety node checks the front independently.
4. **Map.** `slam_service` lines each grid up with the map so far and adds it.
5. **See.** The camera server publishes frames. `VIT.py` turns every fifth one into an embedding; the backend can run YOLOv8 on them instead.
6. **Show.** The browser polls the REST API and redraws.

## Three ways to stop

| Stop | Who decides | How |
|---|---|---|
| **Cache Stop** | The Pi | `VIT.py` compares the live embedding with its own cache. Three hits in a row stop the car, and nothing is sent to the backend |
| **Edge Stop** | The browser | On a cache miss the Pi sends the embedding. The browser compares it with the reference library |
| **YOLO Stop** | The backend finds the object, the browser stops the car | YOLOv8 runs on the camera frames and looks for a bottle |

Cache Stop and Edge Stop work together in **Cache Aware Offloading** mode. YOLO Stop belongs to **YOLO** mode. No measured results are stored in this repository; the bench exports them as CSV.

## Engineering trade-offs

| Choice | Benefit | Cost |
|---|---|---|
| [MQTT between the Pi and everything else](docs/decisions.md#adr-1-use-mqtt-as-the-only-link-to-the-robot) | The dashboard needs no ROS installation | A second message format beside ROS topics |
| [Keep a vision cache on the Pi](docs/decisions.md#adr-2-check-an-embedding-cache-on-the-pi-first) | Known objects stop the car without the network | The cache must be built and kept up to date |
| [Match embeddings in the browser](docs/decisions.md#adr-3-match-cache-misses-in-the-browser) | The backend does no matching and needs no model | Stopping depends on an open tab |
| [Several matchers in SLAM](docs/decisions.md#adr-5-combine-several-pose-estimates-in-slam) | Works without wheel odometry | About 1,350 lines and many tuning constants |
| [A separate safety node](docs/decisions.md#adr-6-run-obstacle-safety-as-its-own-node) | Obstacle stops don't depend on the bridge or the network | Two nodes can both stop the robot |
| [Simulate by replacing the MQTT client](docs/decisions.md#adr-7-simulate-the-robot-behind-the-mqtt-client) | Real backend code runs in the demo | No camera, noise or wheel slip |

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 18, TypeScript, Vite 6, Zustand, react-grid-layout, Tailwind CSS 4, Radix UI |
| Backend | Python 3.11, Flask 2.3, paho-mqtt 1.6, NumPy, SciPy |
| Vision (optional) | Ultralytics YOLOv8, OpenCV, PyTorch, open_clip |
| Robot | ROS 2 (rclpy), Mosquitto, aiortc, OpenCV, MobileCLIP-S1 |
| Messaging | MQTT topics under `yahboom/*` |

## Prerequisites

- **Simulator:** Node.js 18+ and Python 3.11+.
- **Real robot:** also a Yahboom car with a Raspberry Pi running ROS 2, a LiDAR, a camera and Mosquitto, on the same network as your computer.

## Quickstart (simulated robot)

```bash
cd "Yahboom Dashboard"
npm install
npm run build
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r requirements-demo.txt   # macOS/Linux: backend/.venv/bin/python
cd backend
SIM_ROBOT=1 .venv/Scripts/python main.py                              # PowerShell: $env:SIM_ROBOT=1; .venv\Scripts\python main.py
```

Open <http://localhost:3000>. The top bar shows **SIMULATED ROBOT** and a green status dot. Pick the **LiDAR View** layout and drive with the joystick or the Controller page. For hot reload, run `npm run dev` in a second terminal and open the Vite URL instead.

## Running with the real robot

1. Create `Yahboom Dashboard/.env` with `MQTT_BROKER_IP=` set to the Pi. If you copy `.env.example`, delete the lines you leave blank.
2. Run `npm run setup` in `Yahboom Dashboard/`. It installs everything, including YOLO and CLIP.
3. On the Pi, start `mqtt_ros_node.py`, `lidar_safety_node.py`, `webrtc_server.py` and `VIT.py`.
4. Run `npm run dev:backend` and `npm run dev`, then press **Connect**.

[Tutorial 2](docs/tutorials.md#2-run-against-the-real-robot) has the full steps.

## Configuration

Settings come from `Yahboom Dashboard/.env`, and [`config.py`](Yahboom%20Dashboard/backend/config.py) has a default for each. The ones you are most likely to set:

| Variable | Default | Purpose |
|---|---|---|
| `SIM_ROBOT` | off | `1` runs the simulated robot |
| `MQTT_BROKER_IP` | `raspberrypi.local` | Address of the broker on the Pi |
| `FLASK_PORT` | `3000` | Backend port |
| `VIDEO_SERVER_PORT` | `8080` | Camera server port on the Pi |
| `YOLO_ENABLED` | `true` | Turns YOLO off when `false` |

A blank numeric value stops the backend from starting, so remove lines you don't use. The [reference](docs/reference.md#environment) lists every variable.

## Testing

| Check | Command | Covers |
|---|---|---|
| Simulator self-check | `python sim_robot.py` in `Yahboom Dashboard/backend` | Ray casting, the grid, and stopping short of a wall |
| Frontend build | `npm run build` in `Yahboom Dashboard` | Bundling and imports |

There is no unit-test suite. The [implementation notes](docs/implementation.md#testing) list manual checks.

## Deployment

The simulator runs at [yahboom.liewjiaen.com](https://yahboom.liewjiaen.com). [`deploy/deployer.json`](deploy/deployer.json) builds the frontend and starts the backend in simulator mode for a self-hosted deployer. Flask serves both the API and the built frontend, so it is one process on one port. In simulator mode it opens no outside connections.

## Known limitations

- There is no login. Anyone who can reach the backend can drive the robot, so keep it on a trusted network.
- The camera and vision features need the real robot.
- SLAM has no wheel odometry, so the map drifts, most of all during auto-explore.
- The test bench times the whole run, not only the moment from detection to stop.

Causes and details are in [Implementation](docs/implementation.md#limitations).

## Project structure

```text
Yahboom Dashboard/                web app
  src/                            React frontend
    app/components/Widgets.tsx    the widgets
    lib/                          controls, matching, test bench logic
  backend/                        Flask hub
    app/routes/                   REST endpoints
    app/services/                 MQTT, video, YOLO, embeddings, delay
    slam_service.py               SLAM
    sim_robot.py                  simulated robot
Yahboom Car/Code/                 Raspberry Pi scripts
Yahboom Car/Embedding Snashots/   example embedding dumps
deploy/deployer.json              manifest for the hosted simulator
docs/                             documentation and media
```

## Documentation

| Document | What it covers |
|---|---|
| [Tutorials](docs/tutorials.md) | Simulator, real robot, stop-time experiment, reference library |
| [Architecture](docs/architecture.md) | Processes, MQTT topics, threads, sequence diagrams |
| [Implementation](docs/implementation.md) | SLAM, exploring, safety, vision, the test bench and the delay model |
| [Reference](docs/reference.md) | API routes, settings, widgets, Pi scripts |
| [Decisions](docs/decisions.md) | Why it is built this way and what each choice costs |
| [Simulator](docs/simulator.md) | What the simulated robot does and doesn't do |
| [Troubleshooting](docs/troubleshooting.md) | Common errors and FAQ |

## Team and credits

Built by a team. Contributors in the commit history: Jia_en (nyx-ulrix), Yeap-Jia-Hui, Iskandar-Create, JosephT266 and Pskm12E.

UI components are from shadcn/ui (MIT); see [ATTRIBUTIONS.md](Yahboom%20Dashboard/ATTRIBUTIONS.md). YOLOv8 is by Ultralytics and MobileCLIP by Apple.
