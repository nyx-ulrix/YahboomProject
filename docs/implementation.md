# Implementation

How the main systems work, written from the source. [Architecture](architecture.md) shows how the parts connect, and [reference.md](reference.md) lists routes and settings.

## Contents

- [The problem](#the-problem)
- [Robot bridge](#robot-bridge)
- [Auto-explore](#auto-explore)
- [Obstacle safety](#obstacle-safety)
- [Emergency stop](#emergency-stop)
- [The occupancy grid message](#the-occupancy-grid-message)
- [SLAM](#slam)
- [Camera and WebRTC](#camera-and-webrtc)
- [Embeddings on the Pi](#embeddings-on-the-pi)
- [Matching in the browser](#matching-in-the-browser)
- [YOLO on the backend](#yolo-on-the-backend)
- [Reference library](#reference-library)
- [Stop-time test bench](#stop-time-test-bench)
- [Backhaul delay model](#backhaul-delay-model)
- [Simulated robot](#simulated-robot)
- [Edge cases and error handling](#edge-cases-and-error-handling)
- [Complexity](#complexity)
- [Testing](#testing)
- [Limitations](#limitations)

## The problem

A robot that must stop when it sees an object can do the seeing in several places. On the robot, there is no network delay but little computing power. On a server, there is more power, but each frame has to travel. The project builds both, adds a middle path in the browser, and gives them the same controls, map and test bench so they can be compared.

## Robot bridge

Source: [`mqtt_ros_node.py`](../Yahboom%20Car/Code/mqtt_ros_node.py).

The node listens to `yahboom/cmd` and publishes ROS 2 messages.

**Motion.** Commands set a *target* speed: 0.5 m/s forwards or 1.0 rad/s turning in manual mode. A 20 Hz timer moves the current speed towards the target by at most 0.02 m/s and 0.05 rad/s per tick, then publishes `/cmd_vel`. Ramping avoids sudden starts and stops.

**Camera.** Two servos hold pan (−90° to 90°) and tilt (−90° to 20°). A held command moves them in 10° steps, or 5° for diagonals, ten times a second.

**Status.** The node publishes a JSON motion status with a timestamp from the Pi's clock. The test bench relies on that timestamp.

## Auto-explore

`auto_on` hands the targets to `auto_movement_logic()`, which runs on each 20 Hz tick:

```text
if there is no scan yet:            stop
if front >= 0.40 m:                 drive forward, 0.08 to 0.25 m/s, faster with more room,
                                    steering gently to the more open side
else use the best direction:
    within 8 degrees of straight:   creep forward
    within 18 degrees:              creep and steer
    further:                        turn on the spot towards it
if no direction is good enough:     turn left or right towards the more open side
if neither side applies:            reverse, if there is room behind
otherwise:                          stop
```

**Finding the best direction.** The node tests headings from −100° to 100° in 4° steps. Each heading is a 12° window of LiDAR points:

1. Take the 20th percentile (near) and 60th percentile (typical) distance in the window.
2. Estimate the gap width as `2 × near × tan(6°)`, and skip headings under 0.195 m.
3. Score it: `(0.65 × typical + 0.35 × near) × forward weight`. The weight falls from 1 straight ahead to 0.2 at the sides, so small detours win over large ones.

Using percentiles instead of the minimum means one stray point doesn't close a gap.

## Obstacle safety

Source: [`lidar_safety_node.py`](../Yahboom%20Car/Code/lidar_safety_node.py).

The node looks at LiDAR points within 20° either side of straight ahead. It needs at least 8 points inside a limit before it reacts.

| Distance | State | Action |
|---|---|---|
| more than 0.60 m | `clear` | – |
| 0.60 m or less | `warning` | Reported only |
| 0.35 m or less, manual driving | `blocked` | Sends `estop_on` and `stop`; the stop is latched |
| 0.35 m or less, auto-explore | `blocked` | Sends `auto_soft_stop`: motion goes to zero, but exploring continues and can turn away |

After an `estop_off` it waits 30 seconds before it can latch again, which gives the driver time to back out.

## Emergency stop

The latch exists on both sides. The bridge refuses to move while its own flag is set. The backend refuses to *send* movement commands and answers with HTTP 403. Camera, `stop`, `auto_off` and e-stop commands still work.

After a release, the backend ignores e-stop messages for 2.5 seconds, so a status message already on its way doesn't set the latch again. If a grid message then reports that the robot isn't stopped, the backend clears its latch too.

## The occupancy grid message

Five times a second the bridge turns the latest scan into a square grid centred on the robot:

| Property | Value |
|---|---|
| Size | 120 × 120 cells of 5 cm, so ±3 m |
| Values | −1 unknown, 0 free, 1 occupied |
| Axes | Rows increase forwards, columns increase to the left |
| Extra fields | Sector distances, `auto_mode`, `estop_active`, timestamp |

## SLAM

Source: [`slam_service.py`](../Yahboom%20Dashboard/backend/slam_service.py). The code describes its matcher as Cartographer-style.

SLAM has to answer two questions at once: where is the robot, and what does the room look like? There is no wheel odometry, so the pose comes from the last command and from comparing scans.

```mermaid
flowchart TD
    A["Grid message"] --> B["Points in robot coordinates<br/>at most 720"]
    B --> C["1. Predict the pose<br/>from the last command"]
    C --> D["2. ICP against the previous scan"]
    D --> E{"Turning?"}
    E -- "yes" --> F["3. Estimate the rotation from bearings<br/>and calibrate the turn rate"]
    E -- "no" --> G["4. Correlative match<br/>against the whole map"]
    F --> G
    G --> H{"5. Guard: is the<br/>correction believable?"}
    H -- "no" --> I["Keep the earlier pose"]
    H -- "yes" --> J["Use the matched pose"]
    I --> K["6. Update the map by ray casting"]
    J --> K
    K --> L["Blur the map, store the pose"]
```

### 1. Dead-reckoning

The service listens to the same commands as the robot. It assumes 0.25 m/s and 1.1 rad/s and moves the pose for the time since the last scan. This is only a first guess.

### 2. ICP

Iterative closest point finds the small move that best lines up this scan with the last one:

```text
sample both scans to 240 points
repeat up to 8 times:
    pair each point with its nearest neighbour in the previous scan (k-d tree)
    drop pairs further apart than 0.35 m; stop if fewer than 20 are left
    keep the closest 70 % of pairs
    solve for the best rotation and translation (SVD)
confidence = share of points paired × (1 − error / 0.35)
```

The result is refused if the step is over 0.80 m or 0.70 rad (1.20 rad while turning). The confidence needed is lower when no command is active, because then ICP is the only source of motion.

### 3. Turn calibration

While a turn command is active, both scans become a profile of 360 bearings with the nearest distance in each. Sliding one profile along the other finds the rotation that matches best, to a fraction of a bin. The result also nudges the assumed turn rate a little each time, so the service learns how fast this robot really turns.

### 4. Correlative scan matching

ICP only compares neighbouring scans, so small errors add up. This step compares the scan with the whole map:

```text
P = the map as probabilities, blurred by 10 cm
for each of about 21 angles within ±0.5 rad (more when turning, ±0.9):
    S = the scan drawn on an empty grid at that angle
    scores = inverse FFT( FFT(P) × conj(FFT(S)) )     every shift at once
    take the best score within ±0.70 m
pose = the best angle and shift
```

The FFT scores every possible shift with one multiplication. The blur gives nearly aligned walls a partial score.

### 5. The guard

In a small or repetitive room, the best match can be wrong. A code comment names the risk: "snapping pose back to the origin blob". So the correction is refused when, for example, it is over 0.40 m with a confidence under 0.35, or when it points against the commanded motion. After a good ICP or turn estimate, only small refinements (0.25 m, 0.30 rad) are accepted. A scan with no reliable estimate at all is thrown away.

### 6. Map update

The map stores log-odds, so evidence adds up:

- The cell where a ray ends: +0.60.
- Each cell the ray passes through: −0.30.
- Values stay within ±5. Once a cell passes 1.25, rays through it no longer lower it, so an established wall isn't erased.

The map starts at 20 m × 20 m with 5 cm cells and grows in 5 m steps when needed. For display, cells become occupied (100), free (0) or unknown (−1). A writer thread saves the map every 0.5 s by replacing the file atomically, so a reader never sees half a file.

## Camera and WebRTC

Source: [`webrtc_server.py`](../Yahboom%20Car/Code/webrtc_server.py).

The camera runs at 320 × 240 and 15 frames per second. Each frame goes two ways:

- **To the viewer**, as WebRTC video. The browser posts its SDP offer to the backend, which forwards it to port 8080 on the Pi and returns the answer. The video then flows directly.
- **To the vision code**, as a JPEG (quality 70) in a JSON message on `yahboom/camera/frame`.

## Embeddings on the Pi

Source: [`VIT.py`](../Yahboom%20Car/Code/VIT.py).

An embedding is a list of numbers that describes an image, so that similar images have similar lists. The script encodes every fifth frame with MobileCLIP-S1:

```text
v = encoder(frame)
v = v / |v|
v = first 128, 256 or 512 numbers       512, 1024 or 2048 bytes
v = v / |v|
```

The dashboard picks the size with `embds1`, `embds2` or `embds3`. Normalising again after cutting keeps the dot product equal to the cosine similarity.

**Cache Aware Offloading.** With `Cao_ON`, each embedding is compared with the entries in the Pi's cache file:

```mermaid
stateDiagram-v2
    [*] --> Watching
    Watching --> Watching: miss, send the embedding on
    Watching --> Counting: hit, send nothing
    Counting --> Watching: miss
    Counting --> Stopped: third hit in a row
    Stopped --> Watching: 5 misses in a row
```

The threshold is the higher of the object's own value and the one set in the dashboard, 0.70 by default. On the third hit the script publishes what it saw, sends `stop` eight times at 50 ms intervals, and then `auto_off`. The latch and a 2-second cooldown keep one object from causing a series of stops.

A retained heartbeat on `yahboom/cache_aware/ready` tells the dashboard that the mode is ready.

## Matching in the browser

Source: [`useCosineSimilarityCheck.ts`](../Yahboom%20Dashboard/src/lib/useCosineSimilarityCheck.ts), [`cosineSimilarityCheck.ts`](../Yahboom%20Dashboard/src/lib/clientVit/cosineSimilarityCheck.ts), [`yoloStopLabelEstop.ts`](../Yahboom%20Dashboard/src/lib/yoloStopLabelEstop.ts).

This runs only in Cache Aware Offloading mode:

1. Poll the backend for the latest embedding every 180 ms.
2. Normalise it and take the dot product with every reference in the library.
3. Keep the best score for each label.
4. If the best match is in the **Stop Target** category and reaches the threshold, report a stop hit to the backend.
5. A second hook polls the backend's status every 500 ms. On a stop hit during a test it sends `auto_off` and then `stop`.

A 5-second cooldown keeps one sighting from stopping the robot repeatedly.

## YOLO on the backend

Source: [`yolo_service.py`](../Yahboom%20Dashboard/backend/app/services/yolo_service.py), [`yoloBottleStop.ts`](../Yahboom%20Dashboard/src/lib/yoloBottleStop.ts).

Frames arrive over MQTT and wait in a queue that holds one. A new frame replaces a waiting one, so the model always works on the latest view and never falls behind. A generation number marks frames from before a reset, and their results are dropped.

The model is `yolov8n` with a confidence floor of 0.25 and 640-pixel input. The browser polls for detections and stops the robot when a **bottle** reaches the Stop Similarity setting. The class name is fixed in the code, so the Stop Target setting doesn't change what YOLO looks for.

## Reference library

Source: [`reference_capture.py`](../Yahboom%20Dashboard/backend/app/services/vit/reference_capture.py).

References are stored as `reference_library/<category>/<size>/cache_embeddings.json`. A sample comes from the live camera or from an uploaded photo, which the backend encodes if PyTorch and open_clip are installed.

- Category names must match `^[a-z0-9_-]{1,48}$`, which also keeps them from escaping the folder.
- A live capture is refused if the last embedding is older than 12 seconds.
- Files are replaced atomically.

## Stop-time test bench

Source: `StopTestBenchWidget` in [`Widgets.tsx`](../Yahboom%20Dashboard/src/app/components/Widgets.tsx), [`testBenchSession.ts`](../Yahboom%20Dashboard/src/lib/testBenchSession.ts), [`testBenchStorage.ts`](../Yahboom%20Dashboard/src/lib/testBenchStorage.ts).

```mermaid
sequenceDiagram
    actor User
    participant T as Test bench
    participant P as Robot
    User->>T: START
    T->>P: auto_on
    Note over T: Mission Time starts, browser clock
    P-->>T: first movement status, Pi clock
    Note over P,T: robot explores until something stops it
    P-->>T: auto mode is off, Pi clock
    Note over T: Mission Time ends
    User->>T: type the distance to the object
    User->>T: Export CSV
```

| Column | Clock |
|---|---|
| Command Time, Movement Start, Mission End | Pi |
| Command to Move | Pi, as a difference |
| Mission Time | Browser, from pressing START to the end of the run |

Two things matter when reading the results:

- **Mission Time covers the whole run**, including the time the robot spends looking for the object. It isn't the delay from detection to stop. Runs can only be compared if the start position and the object stay the same.
- A run ended with the e-stop is cancelled, not recorded.

The bench waits up to 30 seconds after START for the robot to move. No measured results are stored in this repository.

## Backhaul delay model

Source: [`backhaul_delay.py`](../Yahboom%20Dashboard/backend/app/services/backhaul_delay.py), [`backhaul_config.json`](../Yahboom%20Dashboard/backend/backhaul_config.json).

The module reproduces a wired-backhaul model that the team was provided with. Each MQTT message except video waits for a random time:

```text
shape = floor((1 + 1.28 × M_BS / M_GW) × k1 + (h − 1) × k2)
scale = a + packet_size_bits × k3
delay = Gamma(shape, scale) seconds
```

With the stored values (`M_BS` 5, `M_GW` 1, `k1` 1, `k2` 2, `k3` 1e-8, `a` 1e-5, 12,000 bits):

| Hops (h) | Shape | Average delay |
|---|---|---|
| 1 | 7 | 0.91 ms |
| 2 | 9 | 1.17 ms |
| 5 | 15 | 1.95 ms |
| 10 | 25 | 3.25 ms |

The averages are calculated as shape × scale, so each extra hop adds 0.26 ms. The delay is on by default at one hop.

## Simulated robot

Source: [`sim_robot.py`](../Yahboom%20Dashboard/backend/sim_robot.py). It moves a robot through a 6 × 4 m room at 10 steps a second, casts 360 rays against the walls, and publishes the grid, status and safety messages at 5 Hz. [simulator.md](simulator.md) covers it in full.

## Edge cases and error handling

| Case | Handling |
|---|---|
| Unknown or empty command | HTTP 400 |
| Movement while the e-stop is latched | HTTP 403 |
| Broker not connected | HTTP 503 |
| Port already in use | `main.py` explains and exits, so two backends don't share a port |
| YOLO packages missing | The service reports the error; the rest keeps working |
| Delay model fails | The message goes through with no delay |
| Broker address changes | SLAM's monitor thread follows the main connection |
| Slow inference | Old frames are dropped, not queued |

## Complexity

| Step | Cost |
|---|---|
| Correlative match | O(A · N² log N) for A angles on an N × N map; about 21 angles and N = 400 by default |
| ICP | O(I · n log n) for I iterations and n points |
| Map update | O(points × ray length) |
| Best direction | O(headings × points) on every explore tick |
| Browser matching | O(references × dimensions) per embedding |

The cost of the correlative match grows with the map, so a larger map makes every update slower.

## Testing

| Check | Result on 24 December 2026 |
|---|---|
| `python sim_robot.py` | Prints `sim_robot self-check OK` |
| `npm ci` and `npm run build` | Builds, with a warning that the main bundle is over 500 kB |

The self-check covers ray casting, the grid, and stopping short of a wall. There are no unit tests for SLAM, matching or the frontend. Manual checks with the simulator:

| Check | How |
|---|---|
| Driving and map | LiDAR View, drive round the room: the map and path follow |
| Safety latch | Drive at a wall: blocked at 0.30 m, then movement is refused until released |
| Explore | EXPLORE, then STOP EXPLORING |
| Test bench | START, let it explore, press STOP EXPLORING, export the CSV |

The camera, embeddings, YOLO and the Pi scripts need the real robot.

## Limitations

- **No access control.** The backend listens on all interfaces with no login, through Flask's development server.
- **SLAM input.** The grid cuts LiDAR range to 3 m, and nothing publishes the raw scan topic that SLAM can also read.
- **SLAM speed guess.** It assumes 0.25 m/s, while manual driving on the robot is set to 0.5 m/s. `SLAM_LINEAR_MPS` corrects this. Auto-explore gives no motion hints at all.
- **Reverse turns.** The robot bridge and SLAM turn in opposite directions for `bckleft` and `bckright`.
- **Stops that need a tab.** Edge Stop and YOLO Stop are sent by the browser, so closing the dashboard disables them. Cache Stop isn't affected.
- **Bench timing.** Mission Time mixes searching with stopping, as described [above](#stop-time-test-bench).
- **Unused setting.** `YOLO_INFERENCE_INTERVAL_SEC` is read but has no effect.
- **Unused code.** `pi_ssh.py`, `pi_remote_launch.py`, `cache_aware_ssh.py`, `ros2_lidar_control.py`, `lidar.json` and `LoginPage.tsx` aren't used by the app.
- **Large files.** `Widgets.tsx` holds most widgets in about 3,700 lines.
