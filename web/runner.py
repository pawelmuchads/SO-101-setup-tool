from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable


_PORT_RE = re.compile(r"^/dev/(?:ttyACM\d+|ttyUSB\d+)$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")


def _text(payload: dict[str, object], key: str, pattern: re.Pattern[str]) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"Invalid value for field {key}.")
    return value


def create_workflow(payload: dict[str, object]) -> tuple[Callable, object, dict[str, str]]:
    action = payload.get("action")

    from lerobot.robots.so_follower import SO101FollowerConfig
    from lerobot.teleoperators.so_leader import SO101LeaderConfig

    if action == "calibrate":
        role = payload.get("role")
        if role not in ("follower", "leader"):
            raise ValueError("Invalid arm role.")
        port = _text(payload, "port", _PORT_RE)
        arm_id = _text(payload, "id", _ID_RE)

        from lerobot.scripts.lerobot_calibrate import CalibrateConfig, calibrate

        if role == "follower":
            config = CalibrateConfig(robot=SO101FollowerConfig(port=port, id=arm_id))
        else:
            config = CalibrateConfig(teleop=SO101LeaderConfig(port=port, id=arm_id))
        return calibrate, config, {"action": action, "role": role, "id": arm_id}

    if action in ("teleoperate", "record"):
        follower_port = _text(payload, "port", _PORT_RE)
        leader_port = _text(payload, "leader_port", _PORT_RE)
        follower_id = _text(payload, "follower_id", _ID_RE)
        leader_id = _text(payload, "leader_id", _ID_RE)
        robot_kwargs: dict[str, object] = {}
        camera = payload.get("camera")
        if camera is not None:
            camera_path = _text(payload, "camera", re.compile(r"^/dev/video\d+$"))
            from lerobot.cameras.opencv.configuration_opencv import OpenCVCameraConfig

            robot_kwargs["cameras"] = {
                "front": OpenCVCameraConfig(
                    index_or_path=Path(camera_path),
                    width=640,
                    height=480,
                    fps=30,
                )
            }
        robot = SO101FollowerConfig(port=follower_port, id=follower_id, **robot_kwargs)
        teleop = SO101LeaderConfig(port=leader_port, id=leader_id)

        if action == "teleoperate":
            from lerobot.scripts.lerobot_teleoperate import TeleoperateConfig, teleoperate

            config = TeleoperateConfig(robot=robot, teleop=teleop)
            return teleoperate, config, {
                "action": action,
                "follower_id": follower_id,
                "leader_id": leader_id,
            }

        try:
            episodes = int(payload.get("episodes", 1))
        except (TypeError, ValueError) as error:
            raise ValueError("Invalid episode count.") from error
        if not 1 <= episodes <= 50:
            raise ValueError("Episode count must be between 1 and 50.")
        task = payload.get("task")
        if (
            not isinstance(task, str)
            or not task.strip()
            or len(task) > 160
            or any(character in task for character in "\r\n\x00")
        ):
            raise ValueError("Invalid task description.")

        from lerobot.configs.dataset import DatasetRecordConfig
        from lerobot.scripts.lerobot_record import RecordConfig, record

        repo_id = f"local/so101-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
        dataset = DatasetRecordConfig(
            repo_id=repo_id,
            root=Path(os.environ["HF_LEROBOT_HOME"]),
            single_task=task.strip(),
            num_episodes=episodes,
            push_to_hub=False,
        )
        config = RecordConfig(robot=robot, teleop=teleop, dataset=dataset, display_data=False)
        return record, config, {
            "action": action,
            "follower_id": follower_id,
            "leader_id": leader_id,
            "episodes": str(episodes),
            "camera": str(camera is not None),
        }

    raise ValueError("Unknown operation.")


def main() -> None:
    check_only = len(sys.argv) == 3 and sys.argv[1] == "--check"
    payload_argument = sys.argv[2] if check_only else sys.argv[1] if len(sys.argv) == 2 else None
    if payload_argument is None:
        raise SystemExit("Usage: runner.py [--check] JSON")
    payload = json.loads(payload_argument)
    if not isinstance(payload, dict):
        raise ValueError("Operation data must be a JSON object.")
    function, config, details = create_workflow(payload)
    if check_only:
        print(json.dumps(details, ensure_ascii=False))
    else:
        function(config)


if __name__ == "__main__":
    main()
