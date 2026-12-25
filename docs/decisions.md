# Architecture decision records

The decisions that shape the code, with what each one costs. They were written up on 24 December 2026 from the code and commit history. Dates are when each change landed.

| # | Decision | Status |
|---|---|---|
| [1](#adr-1-use-mqtt-as-the-only-link-to-the-robot) | Use MQTT as the only link to the robot | Accepted |
| [2](#adr-2-check-an-embedding-cache-on-the-pi-first) | Check an embedding cache on the Pi first | Accepted |
| [3](#adr-3-match-cache-misses-in-the-browser) | Match cache misses in the browser | Accepted |
| [4](#adr-4-use-yolov8n-for-the-server-side-mode) | Use YOLOv8n for the server-side mode | Accepted |
| [5](#adr-5-combine-several-pose-estimates-in-slam) | Combine several pose estimates in SLAM | Accepted |
| [6](#adr-6-run-obstacle-safety-as-its-own-node) | Run obstacle safety as its own node | Accepted |
| [7](#adr-7-simulate-the-robot-behind-the-mqtt-client) | Simulate the robot behind the MQTT client | Accepted |
| [8](#adr-8-model-the-network-as-a-gamma-delay) | Model the network as a gamma delay | Accepted |

## ADR 1: Use MQTT as the only link to the robot

**June 2026**

- **Context.** The robot runs ROS 2. The dashboard runs in a browser with a Python backend on another computer.
- **Decision.** Run a broker on the Pi and bridge it to ROS 2 in `mqtt_ros_node.py`. Everything outside the robot uses MQTT topics. Only the live video goes another way, over WebRTC.
- **Trade-off.** The backend needs no ROS installation, and several programs can listen to the same data. In return, the grid and status have their own JSON formats, and each new signal needs bridge code.

## ADR 2: Check an embedding cache on the Pi first

**July 2026**

- **Context.** Sending every embedding off the robot costs network time before the car can stop.
- **Decision.** In Cache Aware Offloading mode, `VIT.py` compares each live embedding with a small cache on the Pi. A hit stops the car locally; only misses are sent on.
- **Trade-off.** A known object stops the car with no network involved. In return, the cache file has to be built on the Pi, at the same embedding size, and kept separate from the dashboard's library.

## ADR 3: Match cache misses in the browser

**July 2026**

- **Context.** A missed embedding still has to be compared with the larger reference library.
- **Decision.** The backend relays embeddings, and the browser computes cosine similarity. Commit `a78e615` (14 July) moved the cache to image-to-image matching only.
- **Trade-off.** The backend needs no vision model for this mode. In return, Edge Stop only works while a dashboard tab is open, and it waits for the next poll (180 ms).

## ADR 4: Use YOLOv8n for the server-side mode

**17 July 2026**

- **Context.** The experiment needs a mode where the server does the vision. The commits of that day add a YOLO model and end on the nano version, after a larger one.
- **Decision.** Run `yolov8n` on frames from MQTT, one at a time, always the newest. Pause it in Cache Aware Offloading mode.
- **Trade-off.** The smallest YOLOv8 model can run without a GPU, and old frames never queue up. In return, it is less accurate than the larger models, and it finds only the classes it was trained on, such as "bottle".

## ADR 5: Combine several pose estimates in SLAM

**June 2026**

- **Context.** The backend gets a LiDAR grid at 5 Hz and no wheel odometry.
- **Decision.** Predict the pose from the last command, refine it with ICP and a turn estimate, and correct it with a correlative scan match against the map. Guards reject corrections that look wrong.
- **Trade-off.** Each method covers a weakness of another: ICP is precise for small moves, correlation recovers from larger errors. In return, the file is long and depends on many constants tuned for this robot.

## ADR 6: Run obstacle safety as its own node

**June 2026**

- **Context.** The bridge handles commands, exploring and publishing. A stop for an obstacle must not wait for any of that.
- **Decision.** `lidar_safety_node.py` reads the LiDAR itself and sends stop commands. In manual driving it latches the e-stop. In auto mode it only stops the current motion, so the explore logic can turn away.
- **Trade-off.** Safety keeps working if the dashboard disconnects. In return, it still relies on the broker and the bridge to carry out the stop.

## ADR 7: Simulate the robot behind the MQTT client

**18 December 2026**

- **Context.** The dashboard was only usable next to the robot.
- **Decision.** Replace `paho.mqtt.client.Client` with an in-process bus when `SIM_ROBOT=1`, and publish the same payloads from a simulated room.
- **Trade-off.** The backend services run their real code, and a hosted demo opens no outside connections. In return, it doesn't cover the camera, vision, noise or slip.

## ADR 8: Model the network as a gamma delay

**9 July 2026**

- **Context.** The comparison between edge and server should hold for longer network paths than one lab network.
- **Decision.** Sleep for a random, gamma-distributed time on every MQTT message except video, with the number of hops as the setting. The formula is kept identical to the script the team was provided with.
- **Trade-off.** Longer paths can be tried without new hardware. In return, the sleep blocks the thread that handles the message, and it is on by default at one hop.
