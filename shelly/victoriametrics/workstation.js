// Shelly Plug S Gen3: socket telemetry only.
let CONFIG = {
  url: "http://192.168.0.188:8428/write",
  intervalMs: 5000,
  host: "workstation"
};

let posting = false;

function numeric(value) {
  return typeof value === "number" && value - value === 0;
}

function escapeTag(value) {
  let out = "";
  for (let i = 0; i < value.length; i++) {
    let ch = value.slice(i, i + 1);
    if (ch === " " || ch === "," || ch === "=" || ch === "\\") out += "\\";
    out += ch;
  }
  return out;
}

function socketLine() {
  let status = Shelly.getComponentStatus("switch:0");
  if (!status) return "";
  let fields = [];
  if (numeric(status.apower)) fields.push("power=" + status.apower);
  if (numeric(status.voltage)) fields.push("voltage=" + status.voltage);
  if (numeric(status.current)) fields.push("current=" + status.current);
  if (typeof status.output === "boolean") fields.push("relay=" + (status.output ? 1 : 0));
  if (fields.length === 0) return "";
  return "shelly,host=" + escapeTag(CONFIG.host) + " " + fields.join(",") + "\n";
}

function tick() {
  if (posting) return; // Bound outstanding HTTP calls during an outage.
  let body = socketLine();
  if (body.length === 0) return;
  posting = true;
  Shelly.call("HTTP.POST", {
    url: CONFIG.url,
    content_type: "text/plain",
    body: body,
    timeout: 4
  }, function(result, errorCode, errorMessage) {
    posting = false;
    if (errorCode !== 0 || !result || result.code < 200 || result.code >= 300) {
      print("VictoriaMetrics write failed:", errorCode, errorMessage,
        result ? result.code : "no HTTP response");
    }
  });
}

Timer.set(CONFIG.intervalMs, true, tick);
tick();
