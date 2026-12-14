# SO-101 Remote Setup

SO-101 Remote Setup is a small, self-hosted web interface for preparing and
operating Hugging Face LeRobot SO-101 arms on a remote, headless Linux computer.
It was created to make the hardware workflow practical without a monitor or
repeated command-line interaction: connect the arms, configure their motors,
calibrate them, run a cautious teleoperation test, and record demonstrations
from a browser.

The interface is a guided front end for a fixed set of LeRobot operations. It
does not provide an arbitrary shell, binds the web service to host loopback
only, and stores datasets locally without uploading them to Hugging Face.
Access it through an SSH tunnel.

## Features

- Detect USB serial adapters and cameras on the robot host.
- Configure motor IDs one motor at a time, with the expected gear ratio shown
  for each LeRobot prompt.
- Calibrate the leader and follower separately.
- Test leader-to-follower teleoperation.
- Record local datasets with optional camera input.
- Display process output and forward interactive responses from the browser.
- Run in Docker with CPU-only PyTorch; policy training is out of scope.

## Requirements

- A Linux host connected to the SO-101 hardware.
- Docker Engine with the Docker Compose plugin.
- USB serial adapters and servo power supplies for the arms.
- `dialout` and `video` groups on the Linux host (or the equivalent groups for
  the attached devices).
- A browser and SSH access from the operator's computer.

The image pins LeRobot to 0.7.1. The setup-motors CLI is used directly;
calibration, teleoperation, and recording use LeRobot's Python API so arm IDs
are passed as typed configuration values.

## Configure the host

Copy the example environment file and fill in the host-specific numeric IDs:

```bash
cp .env.example .env
id -u
getent group dialout | cut -d: -f3
getent group video | cut -d: -f3
```

Set the output values as `SO101_UID`, `SO101_DIALOUT_GID`, and
`SO101_VIDEO_GID` in `.env`. Ensure `SO101_DATA_DIR` is writable by that UID.
The example provides standard Linux device major numbers and safe defaults
for the image name, data directory, web port, and log limit. Change them in
`.env` if the host requires different values.

`.env` is intentionally ignored by Git. Never commit host-specific
configuration, credentials, calibration files, or recorded datasets.

## Build and start

```bash
docker compose build
docker compose up -d web
docker compose ps
```

The panel is published only on `127.0.0.1`, using `SO101_WEB_PORT` from
`.env`. Keep this loopback binding; the panel can initiate robot movement.
Set `SO101_SSH_TARGET` in the operator's local `.env` to the SSH target
(`username@robot-host`). This value is used only to open the tunnel; Docker
Compose does not use it.

In PowerShell:

```powershell
$settings = ConvertFrom-StringData ((Get-Content .env | Where-Object { $_ -match '^[^#].*=' }) -join "`n")
ssh -N -L "$($settings.SO101_WEB_PORT):127.0.0.1:$($settings.SO101_WEB_PORT)" $settings.SO101_SSH_TARGET
```

In Bash:

```bash
set -a
. ./.env
set +a
ssh -N -L "${SO101_WEB_PORT}:127.0.0.1:${SO101_WEB_PORT}" "$SO101_SSH_TARGET"
```

Keep the SSH session open and browse to <http://127.0.0.1:8124>. If you
change `SO101_WEB_PORT`, use the new port on both sides of the tunnel and in
the browser URL.

To follow panel logs:

```bash
docker compose logs -f web
```

## Hardware workflow

1. Connect the USB adapter and servo power. Refresh devices in the panel.
2. If the motors are new or their IDs/baud rate need reconfiguration, configure
   each arm before assembly. Connect only the requested motor, directly to the
   controller; do not daisy-chain motors during setup.
3. Use the panel's gear-ratio guide and follow the prompts from gripper back
   to shoulder pan. The guide highlights the current motor, its ratio, and
   target ID.
4. Assemble the arms and connect each arm's motors.
5. Calibrate the follower and leader separately. Keep the same IDs for
   teleoperation and recording.
6. Clear the follower's range of motion and perform a slow movement test.
7. Record demonstrations locally if needed. Hub uploads are disabled.

### SO-101 motor setup order

| LeRobot prompt | Arm position | Follower | Leader | Target ID |
| --- | --- | --- | --- | ---: |
| `gripper` | Gripper | 1:345 | 1:147 | 6 |
| `wrist_roll` | Wrist roll | 1:345 | 1:147 | 5 |
| `wrist_flex` | Wrist flex | 1:345 | 1:147 | 4 |
| `elbow_flex` | Elbow flex | 1:345 | 1:191 | 3 |
| `shoulder_lift` | Shoulder lift | 1:345 | 1:345 | 2 |
| `shoulder_pan` | Shoulder pan / base | 1:345 | 1:191 | 1 |

Follower motors all use a 1:345 gear ratio. Leader motors use two 1:191
motors, one 1:345 motor, and three 1:147 motors. During setup, match the
physical motor to the position in the prompt, not just to its place in a box.

## Data and calibration

The `SO101_DATA_DIR` host directory is mounted at `/data` in the container.
LeRobot calibration files and local datasets are stored under
`/data/lerobot`; Hugging Face and PyTorch caches are also kept under `/data`.
Do not delete this directory if you need to preserve calibration or recordings.

The panel is bound to the host loopback address and has no login system. Use
SSH tunneling and do not change the Compose port binding to `0.0.0.0`.

## Troubleshooting

- **A USB adapter is missing:** refresh the device list, check the host's
  `/dev/serial/by-id`, `/dev/ttyACM*`, and `/dev/ttyUSB*` entries, and verify
  the configured supplementary group IDs.
- **A motor setup prompt is not visible:** refresh the page. The panel streams
  prompts even when LeRobot does not terminate them with a newline.
- **A motor was assigned at the wrong prompt:** stop before assembling. Run
  setup again and connect each motor at its matching prompt; LeRobot detects
  the motor's current ID and can assign the intended one.
- **A camera is missing:** check `/dev/video*` on the host and reconnect the
  camera before refreshing the panel.
- **A process is waiting for input:** read the current prompt in the log and
  use the response field. An empty response sends Enter.

## Development and tests

Run the backend tests and syntax checks from the repository root:

```bash
python -m unittest discover -s web/tests -v
python -m py_compile web/server.py web/runner.py web/tests/test_server.py
node --check web/app.js
docker compose config -q
```

## References

- [SO-101 setup and calibration](https://huggingface.co/docs/lerobot/en/so101)
- [LeRobot on real-world robots](https://huggingface.co/docs/lerobot/en/il_robots)
- [Official LeRobot Docker images](https://github.com/huggingface/lerobot/tree/main/docker)
