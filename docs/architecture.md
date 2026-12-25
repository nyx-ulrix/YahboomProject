# Architecture

The system is three programs in three places: a React app in the browser, a Flask backend on a laptop or server, and a set of Python scripts on the robot's Raspberry Pi. This page shows how they connect. For the algorithms, see [implementation.md](implementation.md); for every route and setting, see [reference.md](reference.md).

## Processes

| Where | Process | Job | Source |
|---|---|---|---|
| Browser | React app | Controls, displays, embedding matching, test bench | [`src/`](../Yahboom%20Dashboard/src) |
| Laptop or server | Flask backend | REST API, MQTT client, SLAM, YOLO, embedding relay | [`backend/`](../Yahboom%20Dashboard/backend) |
| Pi | Mosquitto | MQTT broker | – |
| Pi | `mqtt_ros_node.py` | Commands to motors and servos, explore, grid, drive status | [source](../Yahboom%20Car/Code/mqtt_ros_node.py) |
| Pi | `lidar_safety_node.py` | Stops for obstacles | [source](../Yahboom%20Car/Code/lidar_safety_node.py) |
| Pi | `webrtc_server.py` | Camera, WebRTC, frames over MQTT | [source](../Yahboom%20Car/Code/webrtc_server.py) |
| Pi | `VIT.py` | Embeddings and the on-robot cache | [source](../Yahboom%20Car/Code/VIT.py) |

The Pi scripts are started by hand. They only share the broker and the ROS 2 graph, so one can be restarted without the others.

## MQTT topics

| Topic | From | To | Carries |
|---|---|---|---|
| `yahboom/cmd` | Backend, safety node, `VIT.py` | Bridge, `VIT.py`, SLAM | Commands: movement, camera, `auto_on`, `estop_on`, `Cao_ON`, `embds1`… |
| `yahboom/grid` | Bridge | Backend, SLAM | 120 × 120 grid and sector distances, 5 Hz |
| `yahboom/drive/status` | Bridge | Backend | Motion state, mode and Pi timestamp |
| `yahboom/safety/status` | Safety node | Backend | `clear`, `warning` or `blocked`, with distance |
| `yahboom/camera/frame` | Camera server | `VIT.py`, YOLO | JPEG frames as base64 in JSON |
| `yahboom/vit/embedding` | `VIT.py` | Backend | Live embedding |
| `yahboom/detect/status` | `VIT.py` | Backend | A cache hit that stopped the robot |
| `yahboom/cache_aware/ready` | `VIT.py` | Backend | Retained readiness message |
| `yahboom/cossim` | Backend | `VIT.py` | Similarity threshold set in the dashboard |

SLAM also subscribes to `yahboom/scan` for raw LiDAR scans, but no script in this repository publishes it, so SLAM works from the grid.

## Driving, end to end

```mermaid
sequenceDiagram
    actor User
    participant B as Browser
    participant F as Flask mqtt_service
    participant M as MQTT broker
    participant R as mqtt_ros_node
    participant S as lidar_safety_node
    User->>B: push the joystick forward
    B->>F: POST /api/send_command fwd
    F->>F: e-stop latched? if so, 403
    F->>M: yahboom/cmd fwd
    M->>R: fwd
    R->>R: ramp the speed, publish /cmd_vel at 20 Hz
    R->>M: yahboom/drive/status, yahboom/grid
    M->>F: status and grid
    B->>F: poll /api/grid_status, /api/safety_status
    S->>S: obstacle within 0.35 m
    S->>M: yahboom/cmd estop_on, stop
    M->>R: robot halts
    M->>F: e-stop latched
```

## Vision modes

```mermaid
flowchart TD
    F["Camera frame"] --> M{"Detection mode"}
    M -- "YOLO" --> Y["Backend: YOLOv8"]
    Y --> YB{"bottle at or above<br/>Stop Similarity?"}
    YB -- "yes" --> YS["Browser sends auto_off, stop<br/>YOLO Stop"]
    M -- "Cache Aware Offloading" --> E["Pi: MobileCLIP embedding"]
    E --> C{"match in the Pi cache?"}
    C -- "hit, 3 in a row" --> CS["Pi sends stop, auto_off<br/>Cache Stop"]
    C -- "miss" --> R["Backend relays the embedding"]
    R --> B{"Browser: match in the<br/>stop category?"}
    B -- "yes" --> ES["Browser sends auto_off, stop<br/>Edge Stop"]
```

The dashboard sets the mode with `Cao_ON` and `Cao_OFF`. In YOLO mode the Pi still sends embeddings for display, but the browser doesn't match them.

## Threads in the backend

`main.py` starts one process. Inside it:

| Thread | Work |
|---|---|
| Flask (threaded) | One thread per request |
| `mqtt_service` client | Receives status, grid and events |
| SLAM client, writer and monitor | Processes grids; saves the map every 0.5 s; follows the main connection every 1.5 s |
| VIT client | Relays embeddings |
| YOLO client and worker | Queue of one frame, newest wins |
| Video probe | Checks the camera server every 12 s |

Shared state sits behind locks in each service. The browser gets all of it by polling:

| Data | Interval |
|---|---|
| Embeddings | 180 ms |
| YOLO, test bench | 100 ms |
| Grid, safety, VIT status | 500 ms |
| Drive status | 1 s |
| Connection status, events | 3 s |

## Frontend structure

- [`store.ts`](../Yahboom%20Dashboard/src/app/store.ts) holds the layout and settings in Zustand and saves the layout in `localStorage`.
- [`Widgets.tsx`](../Yahboom%20Dashboard/src/app/components/Widgets.tsx) holds most widgets, including the test bench.
- [`hooks.ts`](../Yahboom%20Dashboard/src/app/hooks.ts) holds the polling hooks.
- [`src/lib/`](../Yahboom%20Dashboard/src/lib) holds logic without layout: controls, matching, and the test-bench session and storage.

## Simulator

With `SIM_ROBOT=1`, [`sim_robot.py`](../Yahboom%20Dashboard/backend/sim_robot.py) replaces paho's MQTT client before the services are imported. They create their clients as usual and get an in-process bus with a simulated robot on it. See [simulator.md](simulator.md).
