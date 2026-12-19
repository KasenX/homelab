// Shelly Plug S Gen3: native BTHome + socket telemetry.
let CONFIG = {
  url: "http://192.168.0.188:8428/write",
  intervalMs: 5000,
  host: "main",
  locations: {
    "fc:4d:6a:b9:b8:59": "indoor",  // bthomedevice:200
    "fc:4d:6a:b8:a8:3d": "balcony"  // bthomedevice:201
  }
};

let sensors = [];
let discoveryOffset = 0;
let discovering = false;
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

function fieldForObject(id) {
  if (id === 1) return "battery";
  if (id === 2 || id === 69) return "temperature"; // 0x02 / 0x45
  if (id === 3 || id === 46) return "humidity";    // 0x03 / 0x2e
  return null; // Ignore buttons and other objects.
}

function discover() {
  if (discovering || discoveryOffset === null) return;
  discovering = true;
  Shelly.call("Shelly.GetComponents", {
    offset: discoveryOffset,
    dynamic_only: true,
    include: ["config"]
  }, function(result, errorCode, errorMessage) {
    discovering = false;
    if (errorCode !== 0 || !result || !result.components) {
      print("BTHome discovery failed; retrying:", errorCode, errorMessage);
      return;
    }
    for (let i = 0; i < result.components.length; i++) {
      let component = result.components[i];
      if (component.key.indexOf("bthomesensor:") !== 0) continue;
      let config = component.config;
      if (!config || typeof config.addr !== "string") continue;
      let location = CONFIG.locations[config.addr.toLowerCase()];
      let field = fieldForObject(config.obj_id);
      if (!location || !field) continue;
      sensors.push({
        key: component.key,
        location: location,
        field: field,
        sentTs: null,
        sentValue: null
      });
      print("Mapped", component.key, "to", location, field);
    }
    let next = result.offset + result.components.length;
    if (next < result.total && result.components.length > 0) {
      discoveryOffset = next; // Fetch next page on the next tick.
    } else {
      discoveryOffset = null;
      print("Discovery complete:", sensors.length, "climate components (expected 6)");
    }
  });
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
  discover();
  if (posting) return; // Bound outstanding HTTP calls during an outage.
  let body = socketLine();
  let batch = [];
  for (let i = 0; i < sensors.length; i++) {
    let sensor = sensors[i];
    let status = Shelly.getComponentStatus(sensor.key);
    if (!status || !numeric(status.value)) continue;
    // Shelly docs use both spellings. Values are already in degrees C / %.
    let ts = status.last_updated_ts;
    if (!numeric(ts)) ts = status.last_update_ts;
    // Wait for a timestamped native reading; never stamp old cache as new data.
    if (!numeric(ts) || ts <= 0) continue;
    if (ts === sensor.sentTs && status.value === sensor.sentValue) continue;
    // Construct nanoseconds as text, avoiding loss of integer precision in JS.
    let timestamp = JSON.stringify(Math.floor(ts * 1000)) + "000000";
    body += "shelly_climate,location=" + escapeTag(sensor.location) + " " +
      sensor.field + "=" + status.value + " " + timestamp + "\n";
    batch.push({index: i, ts: ts, value: status.value});
  }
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
      return; // Keep climate samples unacknowledged; try latest values next tick.
    }
    for (let i = 0; i < batch.length; i++) {
      let sample = batch[i];
      sensors[sample.index].sentTs = sample.ts;
      sensors[sample.index].sentValue = sample.value;
    }
  });
}

Timer.set(CONFIG.intervalMs, true, tick);
tick();
