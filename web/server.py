from __future__ import annotations

import hmac
import importlib.metadata
import json
import os
import re
import secrets
import select
import signal
import subprocess
import threading
import time
from collections import deque
from glob import glob
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


PORT = int(os.environ["SO101_WEB_PORT"])
WEB_ROOT = Path(__file__).resolve().parent
CSRF_TOKEN = secrets.token_urlsafe(32)
LOG_LIMIT = int(os.environ["SO101_LOG_LIMIT"])
_lock = threading.RLock()
_logs: deque[dict[str, object]] = deque(maxlen=LOG_LIMIT)
_sequence = 0
_process: subprocess.Popen[bytes] | None = None
_job: dict[str, object] = {
    "running": False,
    "name": None,
    "started_at": None,
    "returncode": None,
}

_PORT_RE = re.compile(r"^/dev/(?:ttyACM\d+|ttyUSB\d+)$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")


def serial_ports() -> list[str]:
    from serial.tools import list_ports

    ports = []
    for port in list_ports.comports(include_links=True):
        device = port.device
        if _PORT_RE.fullmatch(device) or device.startswith("/dev/serial/by-id/"):
            ports.append(device)
    return sorted(set(ports))


def camera_devices() -> list[str]:
    return sorted(glob("/dev/video[0-9]*"))


def _validate_id(value: object, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ValueError(f"{field}: use 1–63 letters, digits, dots, hyphens, or underscores.")
    return value


def _validate_port(value: object, available: list[str]) -> str:
    if not isinstance(value, str) or value not in available:
        raise ValueError("Select a USB port detected on the remote machine.")
    return value


def build_command(
    payload: dict[str, object],
    available_ports: list[str],
    available_cameras: list[str],
) -> tuple[list[str], str]:
    action = payload.get("action")
    if action == "find_ports":
        return ["lerobot-find-port"], "Detecting USB ports"

    if action in ("teleoperate", "record"):
        role = "follower"
    elif action in ("setup_motors", "calibrate"):
        role = payload.get("role")
    else:
        raise ValueError("Unknown operation.")
    if role not in ("follower", "leader"):
        raise ValueError("Select either the follower or leader arm.")

    prefix = "robot" if role == "follower" else "teleop"
    role_type = f"so101_{role}"
    port = _validate_port(payload.get("port"), available_ports)

    if action == "setup_motors":
        return (
            [
                "lerobot-setup-motors",
                f"--{prefix}.type={role_type}",
                f"--{prefix}.port={port}",
            ],
            f"Motor setup — {role}",
        )

    if action == "calibrate":
        arm_id = _validate_id(payload.get("id"), "Arm ID")
        return (
            ["python", "/app/runner.py", json.dumps({
                "action": action,
                "role": role,
                "port": port,
                "id": arm_id,
            }, separators=(",", ":"))],
            f"Calibration — {role}",
        )

    if action == "teleoperate":
        leader_port = _validate_port(payload.get("leader_port"), available_ports)
        follower_id = _validate_id(payload.get("follower_id"), "Follower ID")
        leader_id = _validate_id(payload.get("leader_id"), "Leader ID")
        return (
            ["python", "/app/runner.py", json.dumps({
                "action": action,
                "port": port,
                "leader_port": leader_port,
                "follower_id": follower_id,
                "leader_id": leader_id,
            }, separators=(",", ":"))],
            "Leader → follower teleoperation test",
        )

    if action == "record":
        leader_port = _validate_port(payload.get("leader_port"), available_ports)
        follower_id = _validate_id(payload.get("follower_id"), "Follower ID")
        leader_id = _validate_id(payload.get("leader_id"), "Leader ID")
        task = payload.get("task")
        if not isinstance(task, str) or not task.strip() or len(task) > 160 or any(
            character in task for character in "\r\n\x00"
        ):
            raise ValueError("Task description must be 1–160 characters and cannot contain newlines.")
        try:
            episodes = int(payload.get("episodes", 1))
        except (TypeError, ValueError) as error:
            raise ValueError("Episode count must be a number from 1 to 50.") from error
        if not 1 <= episodes <= 50:
            raise ValueError("Episode count must be a number from 1 to 50.")

        command_payload: dict[str, object] = {
            "action": action,
            "port": port,
            "leader_port": leader_port,
            "follower_id": follower_id,
            "leader_id": leader_id,
            "episodes": episodes,
            "task": task.strip(),
        }
        camera = payload.get("camera")
        if camera:
            if not isinstance(camera, str) or camera not in available_cameras:
                raise ValueError("Select a camera detected on the remote machine or choose no camera.")
            command_payload["camera"] = camera
        return (
            ["python", "/app/runner.py", json.dumps(command_payload, separators=(",", ":"))],
            "Recording local dataset",
        )

    raise ValueError("Unknown operation.")


def _append_log(message: str) -> None:
    global _sequence
    with _lock:
        _sequence += 1
        _logs.append({"id": _sequence, "text": message.rstrip("\r\n")})


def _read_process_output(process: subprocess.Popen[bytes]) -> None:
    global _process
    assert process.stdout is not None
    pending = bytearray()
    while True:
        readable, _, _ = select.select([process.stdout], [], [], 0.1)
        if not readable:
            if pending:
                _append_log(pending.decode("utf-8", errors="replace"))
                pending.clear()
            continue
        chunk = os.read(process.stdout.fileno(), 4096)
        if not chunk:
            break
        pending.extend(chunk)
        while b"\n" in pending:
            line, _, remainder = pending.partition(b"\n")
            _append_log(line.decode("utf-8", errors="replace"))
            pending = bytearray(remainder)
    if pending:
        _append_log(pending.decode("utf-8", errors="replace"))
    returncode = process.wait()
    with _lock:
        if _process is process:
            _job.update(running=False, returncode=returncode)
            _job["finished_at"] = time.time()
            _process = None
    _append_log(f"Process exited with code {returncode}.")


def _start_process(command: list[str], name: str) -> None:
    global _process
    with _lock:
        if _process is not None and _process.poll() is None:
            raise RuntimeError("Stop the currently running operation first.")
        environment = os.environ.copy()
        environment["PYTHONUNBUFFERED"] = "1"
        try:
            process = subprocess.Popen(
                command,
                cwd="/workspace",
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
            )
        except OSError as error:
            raise RuntimeError(f"Could not start LeRobot: {error}") from error
        _process = process
        _job.update(
            running=True,
            name=name,
            started_at=time.time(),
            returncode=None,
        )
        _append_log(f"Started: {name}")
        threading.Thread(target=_read_process_output, args=(process,), daemon=True).start()


def _stop_process() -> None:
    with _lock:
        process = _process
    if process is None or process.poll() is not None:
        raise RuntimeError("There is no active process to stop.")
    try:
        process.send_signal(signal.SIGINT)
    except ProcessLookupError as error:
        raise RuntimeError("The process exited before the stop signal was sent.") from error
    _append_log("Interrupt sent. LeRobot should safely disconnect the arm.")


def _send_input(text: object) -> None:
    if not isinstance(text, str) or len(text) > 256 or any(character in text for character in "\r\n\x00"):
        raise ValueError("Response must be at most 256 characters and cannot contain a newline.")
    with _lock:
        process = _process
        if process is None or process.poll() is not None or process.stdin is None:
            raise RuntimeError("There is no active process waiting for a response.")
        process.stdin.write((text + "\n").encode("utf-8"))
        process.stdin.flush()
    _append_log("Response sent to process.")


def _status() -> dict[str, object]:
    with _lock:
        job = dict(_job)
        job["running"] = _process is not None and _process.poll() is None
    data_path = Path(os.environ["HF_LEROBOT_HOME"])
    return {
        "lerobot": importlib.metadata.version("lerobot"),
        "torch": importlib.metadata.version("torch"),
        "ports": serial_ports(),
        "cameras": camera_devices(),
        "data_path": str(data_path),
        "data_exists": data_path.exists(),
        "process": job,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "SO101Setup/1.0"

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; form-action 'self'; "
            "base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value: object) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _host_allowed(self) -> bool:
        return self.headers.get("Host", "").lower() in {
            f"127.0.0.1:{PORT}",
            f"localhost:{PORT}",
        }

    def _csrf_valid(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {
            f"http://127.0.0.1:{PORT}",
            f"http://localhost:{PORT}",
        }:
            return False
        token = self.headers.get("X-So101-Token", "")
        return hmac.compare_digest(token, CSRF_TOKEN)

    def do_GET(self) -> None:
        if not self._host_allowed():
            self._json(403, {"error": "Access is available only through the local SSH tunnel."})
            return
        path = urlsplit(self.path)
        if path.path == "/":
            page = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
            page = page.replace("__CSRF_TOKEN__", CSRF_TOKEN)
            self._send(200, page.encode(), "text/html; charset=utf-8")
        elif path.path == "/app.js":
            self._send(200, (WEB_ROOT / "app.js").read_bytes(), "text/javascript; charset=utf-8")
        elif path.path == "/app.css":
            self._send(200, (WEB_ROOT / "app.css").read_bytes(), "text/css; charset=utf-8")
        elif path.path == "/healthz":
            self._json(200, {"ok": True})
        elif path.path == "/api/status":
            self._json(200, _status())
        elif path.path == "/api/logs":
            try:
                after = int(parse_qs(path.query).get("after", ["0"])[0])
            except ValueError:
                self._json(400, {"error": "Invalid log entry ID."})
                return
            with _lock:
                events = [entry for entry in _logs if int(entry["id"]) > after]
                last = _sequence
            self._json(200, {"events": events, "last": last})
        else:
            self._json(404, {"error": "Resource not found."})

    def do_POST(self) -> None:
        if not self._host_allowed():
            self._json(403, {"error": "Access is available only through the local SSH tunnel."})
            return
        if not self._csrf_valid():
            self._json(403, {"error": "Invalid session token. Refresh the page."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(400, {"error": "Invalid request length."})
            return
        if not 0 < size <= 4096:
            self._json(413, {"error": "Request size must be at most 4 KB."})
            return
        try:
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("Request data must be a JSON object.")
            path = urlsplit(self.path).path
            if path == "/api/run":
                command, label = build_command(payload, serial_ports(), camera_devices())
                _start_process(command, label)
                self._json(202, {"ok": True, "name": label})
            elif path == "/api/input":
                _send_input(payload.get("text", ""))
                self._json(200, {"ok": True})
            elif path == "/api/stop":
                _stop_process()
                self._json(200, {"ok": True})
            else:
                self._json(404, {"error": "Resource not found."})
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
            self._json(400, {"error": str(error)})
        except RuntimeError as error:
            self._json(409, {"error": str(error)})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _shutdown(signum: int, _frame: object) -> None:
    with _lock:
        process = _process
    if process is not None and process.poll() is None:
        try:
            process.send_signal(signal.SIGINT)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
    raise SystemExit(0)


def main() -> None:
    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    server = Server(("0.0.0.0", PORT), Handler)
    print(f"SO-101 web UI listening on 0.0.0.0:{PORT}")
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
