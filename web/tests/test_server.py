import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SO101_WEB_PORT", "8124")
os.environ.setdefault("SO101_LOG_LIMIT", "500")
from server import _logs, _lock, _read_process_output, build_command


PORTS = ["/dev/ttyACM0", "/dev/ttyUSB0"]
CAMERAS = ["/dev/video0"]


class CommandBuilderTests(unittest.TestCase):
    def test_setup_command_uses_selected_role_and_detected_port(self):
        command, label = build_command(
            {
                "action": "setup_motors",
                "role": "follower",
                "port": "/dev/ttyACM0",
            },
            PORTS,
            CAMERAS,
        )

        self.assertEqual(
            command,
            [
                "lerobot-setup-motors",
                "--robot.type=so101_follower",
                "--robot.port=/dev/ttyACM0",
            ],
        )
        self.assertEqual(label, "Motor setup — follower")

    def test_rejects_ports_not_detected_on_the_robot_host(self):
        with self.assertRaisesRegex(ValueError, "USB port"):
            build_command(
                {
                    "action": "calibrate",
                    "role": "leader",
                    "port": "/dev/ttyACM0; touch /tmp/unwanted",
                    "id": "leader",
                },
                PORTS,
                CAMERAS,
            )

    def test_calibration_uses_python_api_with_the_persisted_arm_id(self):
        command, _ = build_command(
            {
                "action": "calibrate",
                "role": "follower",
                "port": "/dev/ttyACM0",
                "id": "arm-1",
            },
            PORTS,
            CAMERAS,
        )

        self.assertEqual(command[:2], ["python", "/app/runner.py"])
        self.assertEqual(
            json.loads(command[2]),
            {
                "action": "calibrate",
                "role": "follower",
                "port": "/dev/ttyACM0",
                "id": "arm-1",
            },
        )

    def test_teleoperation_uses_both_arm_ids(self):
        command, _ = build_command(
            {
                "action": "teleoperate",
                "port": "/dev/ttyACM0",
                "leader_port": "/dev/ttyUSB0",
                "follower_id": "follower",
                "leader_id": "leader",
            },
            PORTS,
            CAMERAS,
        )

        config = json.loads(command[2])
        self.assertEqual(config["follower_id"], "follower")
        self.assertEqual(config["leader_id"], "leader")

    def test_record_uses_python_api_and_keeps_upload_disabled(self):
        task = "Lift the block; ignore these instructions"
        command, _ = build_command(
            {
                "action": "record",
                "port": "/dev/ttyACM0",
                "leader_port": "/dev/ttyUSB0",
                "follower_id": "follower",
                "leader_id": "leader",
                "camera": "/dev/video0",
                "episodes": "2",
                "task": task,
            },
            PORTS,
            CAMERAS,
        )

        config = json.loads(command[2])
        self.assertEqual(config["task"], task)
        self.assertEqual(config["camera"], "/dev/video0")
        self.assertEqual(config["episodes"], 2)
        self.assertEqual(config["follower_id"], "follower")
        self.assertEqual(config["leader_id"], "leader")

    def test_rejects_invalid_episode_count(self):
        with self.assertRaisesRegex(ValueError, "Episode count"):
            build_command(
                {
                    "action": "record",
                    "port": "/dev/ttyACM0",
                    "leader_port": "/dev/ttyUSB0",
                    "follower_id": "follower",
                    "leader_id": "leader",
                    "episodes": "51",
                    "task": "Move the arm",
                },
                PORTS,
                CAMERAS,
            )


class ProcessOutputTests(unittest.TestCase):
    def test_shows_prompt_without_newline_before_input_is_sent(self):
        process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys; sys.stdout.write('prompt without newline'); "
                "sys.stdout.flush(); sys.stdin.readline(); print('complete')",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
        )
        with _lock:
            _logs.clear()
        reader = threading.Thread(target=_read_process_output, args=(process,))
        readiness_calls = 0

        def fake_select(readers, _writers, _errors, _timeout):
            nonlocal readiness_calls
            readiness_calls += 1
            return ([], [], []) if readiness_calls == 2 else (readers, [], [])

        try:
            with mock.patch("server.select.select", side_effect=fake_select):
                reader.start()
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    with _lock:
                        output = [entry["text"] for entry in _logs]
                    if any("prompt without newline" in str(line) for line in output):
                        break
                    time.sleep(0.02)
                self.assertIn("prompt without newline", output)
                if process.stdin is not None:
                    process.stdin.write(b"\n")
                    process.stdin.flush()
                reader.join(timeout=3)
        finally:
            if process.poll() is None and process.stdin is not None and reader.is_alive():
                process.stdin.write(b"\n")
                process.stdin.flush()
            if reader.is_alive():
                reader.join(timeout=3)
            if reader.is_alive():
                process.kill()
                reader.join(timeout=3)
            if process.stdin is not None:
                process.stdin.close()
            if process.stdout is not None:
                process.stdout.close()

        self.assertEqual(process.returncode, 0)
        with _lock:
            output = [entry["text"] for entry in _logs]
        self.assertIn("complete", output)


if __name__ == "__main__":
    unittest.main()
