const token = document.querySelector('meta[name="csrf-token"]').content;
const logElement = document.querySelector("#log");
const motorRoleSelect = document.querySelector("#motor-role");
let lastLogId = 0;
let activeSetupRole = null;
let activeMotorPrompt = null;

const motorSequences = {
  follower: [
    { prompt: "gripper", position: "Gripper", ratio: "1:345", id: 6 },
    { prompt: "wrist_roll", position: "Wrist roll", ratio: "1:345", id: 5 },
    { prompt: "wrist_flex", position: "Wrist flex", ratio: "1:345", id: 4 },
    { prompt: "elbow_flex", position: "Elbow flex", ratio: "1:345", id: 3 },
    { prompt: "shoulder_lift", position: "Shoulder lift", ratio: "1:345", id: 2 },
    { prompt: "shoulder_pan", position: "Shoulder pan / base", ratio: "1:345", id: 1 },
  ],
  leader: [
    { prompt: "gripper", position: "Gripper", ratio: "1:147", id: 6 },
    { prompt: "wrist_roll", position: "Wrist roll", ratio: "1:147", id: 5 },
    { prompt: "wrist_flex", position: "Wrist flex", ratio: "1:147", id: 4 },
    { prompt: "elbow_flex", position: "Elbow flex", ratio: "1:191", id: 3 },
    { prompt: "shoulder_lift", position: "Shoulder lift", ratio: "1:345", id: 2 },
    { prompt: "shoulder_pan", position: "Shoulder pan / base", ratio: "1:191", id: 1 },
  ],
};

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.method === "POST") {
    headers["Content-Type"] = "application/json";
    headers["X-So101-Token"] = token;
  }
  const response = await fetch(path, { ...options, headers, cache: "no-store" });
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `HTTP error ${response.status}`);
  return value;
}

function setConnection(text, state) {
  const element = document.querySelector("#connection");
  element.textContent = text;
  element.className = `status-pill ${state}`;
  const dot = document.createElement("i");
  element.prepend(dot);
}

function updateSelect(select, values, placeholder, emptyLabel = "Select...") {
  const previous = select.value;
  select.replaceChildren();
  if (values.length === 0) {
    select.add(new Option(placeholder, ""));
    return;
  }
  select.add(new Option(emptyLabel, ""));
  for (const value of values) select.add(new Option(value, value));
  if (values.includes(previous)) select.value = previous;
}

function renderMotorGuide(role, prompt = null) {
  const sequence = motorSequences[role] || motorSequences.follower;
  const rows = document.querySelector("#motor-sequence");
  rows.replaceChildren();
  for (const motor of sequence) {
    const row = document.createElement("tr");
    if (motor.prompt === prompt) row.classList.add("is-current");
    for (const value of [motor.prompt, motor.position, motor.ratio, motor.id]) {
      const cell = document.createElement("td");
      cell.textContent = String(value);
      row.append(cell);
    }
    rows.append(row);
  }

  const current = sequence.find((motor) => motor.prompt === prompt);
  document.querySelector("#motor-guide-title").textContent = current
    ? `Current prompt: ${current.prompt}`
    : `${role === "leader" ? "Leader" : "Follower"} motor sequence`;
  document.querySelector("#motor-guide-instruction").textContent = current
    ? `Connect only the ${current.position} motor. Use a ${current.ratio} motor, then send Enter.`
    : "The highlighted row will follow LeRobot's prompts. The ratio shown must match the motor for that position.";
  document.querySelector("#motor-guide-ratio").textContent = current?.ratio || "—";
  document.querySelector("#motor-guide-id").textContent = current
    ? `Target ID ${current.id}`
    : "Target ID —";
}

function handleLogEvent(text) {
  const start = text.match(/^Started: Motor setup — (follower|leader)$/i);
  if (text.startsWith("Started: ")) {
    activeSetupRole = start ? start[1].toLowerCase() : null;
    activeMotorPrompt = null;
    renderMotorGuide(activeSetupRole || motorRoleSelect.value);
  }

  const prompt = text.match(/Connect the controller board to the '([^']+)' motor only and press enter\./i);
  if (activeSetupRole && prompt) {
    activeMotorPrompt = prompt[1];
    renderMotorGuide(activeSetupRole, activeMotorPrompt);
  }

  if (text.startsWith("Process exited with code ")) {
    activeSetupRole = null;
    activeMotorPrompt = null;
    renderMotorGuide(motorRoleSelect.value);
  }
}

function renderDevices(status) {
  const ports = document.querySelector("#ports");
  ports.replaceChildren();
  if (status.ports.length === 0) {
    ports.append(Object.assign(document.createElement("span"), {
      className: "empty-chip",
      textContent: "No USB adapters detected",
    }));
  } else {
    for (const port of status.ports) {
      ports.append(Object.assign(document.createElement("span"), { className: "chip", textContent: port }));
    }
  }

  const cameras = document.querySelector("#cameras");
  cameras.replaceChildren();
  if (status.cameras.length === 0) {
    cameras.append(Object.assign(document.createElement("span"), {
      className: "empty-chip",
      textContent: "No camera detected — you can connect one later",
    }));
  } else {
    for (const camera of status.cameras) {
      cameras.append(Object.assign(document.createElement("span"), { className: "chip", textContent: camera }));
    }
  }

  for (const select of document.querySelectorAll(".port-select")) {
    updateSelect(select, status.ports, "Connect an adapter first");
  }
  updateSelect(document.querySelector("#record-camera"), status.cameras, "No camera", "No camera");

  document.querySelector("#port-count").textContent = String(status.ports.length);
  document.querySelector("#port-summary").textContent = status.ports.length
    ? "USB ports detected"
    : "Connect an adapter to machine .26";
  document.querySelector("#camera-count").textContent = status.cameras.length
    ? `${status.cameras.length} detected`
    : "Optional";
  document.querySelector("#camera-summary").textContent = status.cameras.length
    ? status.cameras.join(", ")
    : "No camera detected";
  document.querySelector("#data-path").textContent = status.data_path;
}

function renderProcess(process) {
  const running = Boolean(process.running);
  const name = document.querySelector("#job-name");
  name.textContent = running
    ? `${process.name} — running`
    : process.name
      ? `${process.name} — finished (code ${process.returncode})`
      : "No process running";
  document.querySelector("#stop").disabled = !running;
  document.querySelector("#send-input").disabled = !running;
  for (const button of document.querySelectorAll(".run-action")) button.disabled = running;
  setConnection(running ? "Operation in progress" : "Connected", running ? "busy" : "online");
}

async function refreshStatus() {
  try {
    const status = await request("/api/status");
    renderDevices(status);
    renderProcess(status.process);
    document.querySelector("#software-status").textContent = "Ready";
    document.querySelector("#software-detail").textContent = `LeRobot ${status.lerobot} · PyTorch ${status.torch}`;
    document.querySelector("#footer-version").textContent = status.lerobot;
  } catch (error) {
    setConnection("Disconnected", "");
    document.querySelector("#software-status").textContent = "Connection error";
    document.querySelector("#software-detail").textContent = error.message;
  }
}

async function refreshLogs() {
  try {
    const result = await request(`/api/logs?after=${lastLogId}`);
    for (const event of result.events) {
      if (lastLogId === 0) logElement.textContent = "";
      logElement.textContent += `${event.text}\n`;
      lastLogId = event.id;
      handleLogEvent(event.text);
    }
    if (result.events.length) logElement.scrollTop = logElement.scrollHeight;
  } catch {
    // Keep the last output visible while the status panel reports connection errors.
  }
}

async function startAction(payload, confirmationText) {
  if (confirmationText && !window.confirm(confirmationText)) return;
  try {
    const result = await request("/api/run", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    document.querySelector("#job-name").textContent = `${result.name} — starting`;
    await refreshLogs();
    await refreshStatus();
  } catch (error) {
    window.alert(error.message);
  }
}

document.querySelector("#refresh").addEventListener("click", refreshStatus);
document.querySelector("#find-ports").addEventListener("click", () => {
  startAction({ action: "find_ports" });
});

motorRoleSelect.addEventListener("change", () => {
  if (!activeSetupRole) renderMotorGuide(motorRoleSelect.value);
});
renderMotorGuide(motorRoleSelect.value);

document.querySelector("#setup-motors").addEventListener("click", () => {
  if (!document.querySelector("#motor-confirm").checked) {
    window.alert("Confirm the motor setup safety check first.");
    return;
  }
  startAction({
    action: "setup_motors",
    role: motorRoleSelect.value,
    port: document.querySelector("#motor-port").value,
  }, "This writes IDs to the motors' internal memory. Is only one motor connected to the bus?");
});

document.querySelector("#cal-role").addEventListener("change", (event) => {
  document.querySelector("#cal-id").value = event.target.value;
});

document.querySelector("#calibrate").addEventListener("click", () => {
  if (!document.querySelector("#cal-confirm").checked) {
    window.alert("Confirm the calibration safety check first.");
    return;
  }
  startAction({
    action: "calibrate",
    role: document.querySelector("#cal-role").value,
    port: document.querySelector("#cal-port").value,
    id: document.querySelector("#cal-id").value,
  }, "The arm will move during calibration. Is its full range of motion clear?");
});

document.querySelector("#teleoperate").addEventListener("click", () => {
  if (!document.querySelector("#test-confirm").checked) {
    window.alert("Confirm the movement safety check first.");
    return;
  }
  startAction({
    action: "teleoperate",
    port: document.querySelector("#test-follower-port").value,
    leader_port: document.querySelector("#test-leader-port").value,
    follower_id: document.querySelector("#test-follower-id").value,
    leader_id: document.querySelector("#test-leader-id").value,
  }, "Start movement with the leader controlling the follower?");
});

document.querySelector("#record").addEventListener("click", () => {
  if (!document.querySelector("#record-confirm").checked) {
    window.alert("Confirm the recording safety check first.");
    return;
  }
  startAction({
    action: "record",
    port: document.querySelector("#record-follower-port").value,
    leader_port: document.querySelector("#record-leader-port").value,
    follower_id: document.querySelector("#record-follower-id").value,
    leader_id: document.querySelector("#record-leader-id").value,
    camera: document.querySelector("#record-camera").value,
    episodes: document.querySelector("#record-episodes").value,
    task: document.querySelector("#record-task").value,
  }, "Start recording? The follower will move and data will be saved locally.");
});

document.querySelector("#stop").addEventListener("click", async () => {
  if (!window.confirm("Send an interrupt to LeRobot and disconnect the arm?")) return;
  try {
    await request("/api/stop", { method: "POST", body: "{}" });
    await refreshStatus();
  } catch (error) {
    window.alert(error.message);
  }
});

document.querySelector("#input-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.querySelector("#process-input");
  try {
    await request("/api/input", {
      method: "POST",
      body: JSON.stringify({ text: input.value }),
    });
    input.value = "";
  } catch (error) {
    window.alert(error.message);
  }
});

refreshStatus();
refreshLogs();
setInterval(refreshStatus, 3000);
setInterval(refreshLogs, 900);
