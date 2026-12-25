# Simulator mode (`SIM_ROBOT=1`)

`Yahboom Dashboard/backend/sim_robot.py` lets the dashboard run with no robot, no Raspberry Pi and no MQTT broker. It exists for demos, the [hosted demo](https://yahboom.liewjiaen.com) and frontend work away from the lab.

## How it works

1. `main.py` reads `SIM_ROBOT` from `config.py`. When it is set, `sim_robot.install()` runs **before** any backend service is imported.
2. `install()` replaces `paho.mqtt.client.Client` with `FakeClient`, a small in-process publish/subscribe bus. `mqtt_service`, `slam_service` and `vit_service` create their MQTT clients as usual and get the fake one, so their real code runs unchanged.
3. A `SimRobot` thread subscribes to `yahboom/cmd` and simulates a unicycle robot in a 6 x 4 m room with a half wall and two boxes. Every 100 ms it moves the robot and ray-casts 360 LiDAR beams against the walls.
4. At 5 Hz it publishes the same payloads as the Pi:

| Topic | Payload | Real source on the Pi |
|-------|---------|-----------------------|
| `yahboom/grid` | 120 x 120 robot-centric occupancy grid (5 cm cells, -1 unknown / 0 free / 1 occupied) plus sector distances, `auto_mode`, `estop_active`, `timestamp` | `mqtt_ros_node.publish_grid_mqtt` |
| `yahboom/drive/status` | `status` (`moving_forward`, `turning_left`, `stopped`, `estop_active`, `auto_exploring`...) plus distances | `mqtt_ros_node.publish_drive_status` |
| `yahboom/safety/status` | `clear` / `warning` / `blocked,distance=0.27m,estop=...,auto=...` | `lidar_safety_node.publish_status` |
| `yahboom/cmd` | `estop_on` when the robot would drive into something closer than 0.30 m | `lidar_safety_node` safety latch (0.35 m on the real robot, and only in manual driving) |

## What it simulates

| Command | Behaviour |
|---------|-----------|
| `fwd`, `bck`, `left`, `right`, `fwdleft`, `fwdright`, `bckleft`, `bckright` | Moves at 0.25 m/s and turns at 1.1 rad/s (the SLAM dead-reckoning defaults) |
| `stop` | Stops |
| `auto_on` / `auto_off` | Wander: forward until something is within about 0.6 m, then turn left until clear |
| `estop_on` / `estop_off` | Latches or releases the stop; movement is ignored while latched |

## What it does not simulate

- **Camera**: no WebRTC video, no `yahboom/camera/frame`, so YOLO and the VIT / cache-aware stop modes have nothing to work on. The video widget shows "no stream".
- **Servos**: camera pan/tilt commands are accepted and logged but change nothing.
- **Noise and slip**: scans are perfect and motion matches the commands exactly.

## Safety for public hosting

In simulator mode `mqtt_service.connect_to_broker` ignores whatever host the visitor types and always uses `sim`. The backend never opens MQTT, SSH or HTTP connections to a user-supplied address, so the hosted demo cannot be used to reach other machines.

## Self-check

```bash
cd "Yahboom Dashboard/backend"
.venv/Scripts/python sim_robot.py      # prints "sim_robot self-check OK"
```

It checks that the ray-caster hits walls, the grid has free and occupied cells, and that driving straight at a wall stops short of it and publishes `estop_on`.

## Hosting

`deploy/deployer.json` builds the frontend, installs `requirements-demo.txt` (no PyTorch or Ultralytics) and starts `SIM_ROBOT=1 python main.py`. Flask serves the built frontend from `Yahboom Dashboard/dist`, so it is one process on one port (`FLASK_PORT`). Health check: `GET /api/status`.
