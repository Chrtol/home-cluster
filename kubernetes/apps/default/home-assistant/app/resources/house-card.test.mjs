// Run: node --test kubernetes/apps/default/home-assistant/app/resources/
import assert from "node:assert/strict";
import { test } from "node:test";
import { derive, wideLayout } from "./house-card.js";

const config = {
  sun: "sun.sun",
  weather: "weather.home",
  tv: "media_player.tv",
  washer: { state: "sensor.wash", remaining: "sensor.wash_left" },
  vacuum: { entity: "vacuum.v", dock: "bod", segments: { 3: "stue", 6: "bod" } },
  rooms: {
    stue: { name: "Stue", light: "light.stue", temperature: "sensor.t", lamps: { donut: "light.donut" } },
    soverom: { name: "Soverom", light: "light.sov", lamps: { bedside: ["light.a", "light.b"] } },
    balkong: { name: "Balkong" },
    ziggy: {
      name: "Ziggy",
      heat: "sensor.heat",
      readings: [
        { entity: "sensor.t", label: "Lampe" },
        { entity: "sensor.hum", label: "Fukt" },
        { entity: "sensor.gone", label: "Kald" },
        { entity: "sensor.t", label: "4" },
        { entity: "sensor.t", label: "5" },
      ],
    },
  },
};
const view = (states = {}) =>
  derive(config, Object.fromEntries(Object.entries(states).map(([id, s]) => {
    const [state, attributes = {}] = Array.isArray(s) ? s : [s];
    return [id, { state, attributes }];
  })));

test("room light: on, off, unavailable, missing entity, no light", () => {
  assert.equal(view({ "light.stue": "on" }).rooms.stue.light, "on");
  assert.equal(view({ "light.stue": "off" }).rooms.stue.light, "off");
  assert.equal(view({ "light.stue": "unavailable" }).rooms.stue.light, "na");
  assert.equal(view().rooms.stue.light, "na");
  assert.equal(view().rooms.balkong.light, "none");
});

test("drawn lamps follow their own entity, or the room when not mapped", () => {
  const v = view({ "light.stue": "on", "light.donut": "off", "light.sov": "off", "light.a": "off", "light.b": "on" });
  assert.equal(v.lamps.donut, false);
  assert.equal(v.lamps.tripod, true);
  assert.equal(v.lamps.bedside, true);
  assert.equal(v.lamps.string, false);
});

test("vacuum drives only while cleaning or returning", () => {
  const vac = (state, attributes = {}) => view({ "vacuum.v": [state, attributes] }).vacuum;
  assert.deepEqual(vac("cleaning", { current_segment: 3 }), { mode: "drive", room: "stue" });
  assert.deepEqual(vac("returning", { current_segment: 3 }), { mode: "drive", room: "stue" });
  assert.deepEqual(vac("paused", { current_segment: 3 }), { mode: "still", room: "stue" });
  assert.deepEqual(vac("idle", { current_segment: 3 }), { mode: "still", room: "stue" });
  assert.deepEqual(vac("docked", { current_segment: 3 }), { mode: "dock", room: "bod" });
  assert.deepEqual(vac("cleaning", { current_segment: 3, docked: true }), { mode: "dock", room: "bod" });
  assert.deepEqual(vac("error", { current_segment: 3 }), { mode: "error", room: "stue" });
  assert.deepEqual(vac("unavailable"), { mode: "na", room: "bod" });
});

test("vacuum in an unmapped segment keeps the last known room", () => {
  assert.equal(view({ "vacuum.v": ["cleaning", { current_segment: 99 }] }).vacuum.room, null);
});

test("tv animates only while playing", () => {
  const tv = (s) => view({ "media_player.tv": s }).tv;
  assert.equal(tv("playing"), "playing");
  for (const s of ["paused", "idle", "on", "buffering"]) assert.equal(tv(s), "still");
  for (const s of ["off", "standby", "unavailable", "unknown"]) assert.equal(tv(s), "off");
});

test("washer spins only during a wash, and shows time left", () => {
  const w = (s, left = "unknown") => view({ "sensor.wash": s, "sensor.wash_left": left }).washer;
  assert.deepEqual(w("running", "38"), { spin: true, text: "38 min" });
  assert.deepEqual(w("running", "80.4"), { spin: true, text: "1 t 20 min" });
  assert.deepEqual(w("running"), { spin: true, text: "" });
  assert.deepEqual(w("paused", "38"), { spin: false, text: "Pause" });
  assert.deepEqual(w("finished"), { spin: false, text: "Ferdig" });
  for (const s of ["off", "idle", "unknown", "unavailable"]) assert.deepEqual(w(s, "38"), { spin: false, text: "" });
});

test("readings: all of them, rounded, with a dash when missing", () => {
  const v = view({
    "sensor.t": ["31.99", { unit_of_measurement: "°C" }],
    "sensor.hum": ["30.3", { unit_of_measurement: "%" }],
    "sensor.gone": "unavailable",
  });
  assert.deepEqual(v.rooms.ziggy.readings.map((r) => r.value), ["32°", "30 %", "–", "32°", "32°"]);
  assert.equal(v.rooms.stue.temperature, "32°");
  assert.equal(view().rooms.stue.temperature, "–");
  assert.equal(v.rooms.balkong.temperature, "");
});

test("heat glow follows lamp output", () => {
  assert.equal(view({ "sensor.heat": "31.4" }).rooms.ziggy.heat, true);
  assert.equal(view({ "sensor.heat": "0" }).rooms.ziggy.heat, false);
  assert.equal(view({ "sensor.heat": "unavailable" }).rooms.ziggy.heat, false);
});

test("sun and weather", () => {
  const v = view({ "sun.sun": "below_horizon", "weather.home": ["cloudy", { temperature: 1.2 }] });
  assert.equal(v.night, true);
  assert.deepEqual(v.weather, { condition: "cloudy", text: "1°, overskyet" });
  assert.equal(view({ "sun.sun": "above_horizon" }).night, false);
  assert.equal(view({ "weather.home": ["cloudy", { temperature: -0.3 }] }).weather.text, "0°, overskyet");
  assert.equal(view().weather.text, "");
});

test("desktop layout: rooms fit the house and never overlap", () => {
  const readings = (n) => Array(n).fill({ entity: "sensor.t", label: "T" });
  for (const [ziggy, spyro] of [[0, 0], [4, 2], [1, 7], [8, 8]]) {
    const layout = wideLayout({ rooms: { ziggy: { readings: readings(ziggy) }, spyro: { readings: readings(spyro) } } });
    const boxes = Object.entries(layout.rooms).flatMap(([key, [x, y, w, h]]) =>
      // Stue is L-shaped, the kitchen sits beside Gang.
      key === "stue" ? [[x, y, w, h], [x, y + h, 214, 118]] : [[x, y, w, h]]);
    boxes.forEach(([x, y, w, h], i) => {
      assert.ok(x >= 4 && y >= 4 && x + w <= layout.width - 4 + 0.01 && y + h <= layout.height - 4 + 0.01);
      for (const [a, b, c, d] of boxes.slice(i + 1)) {
        assert.ok(x + w <= a + 0.01 || a + c <= x + 0.01 || y + h <= b + 0.01 || b + d <= y + 0.01);
      }
    });
    for (const [key, n] of [["ziggy", ziggy], ["spyro", spyro]]) {
      assert.ok(layout.rowsY + n * layout.rowH <= layout.rooms[key][3] + 0.01);
    }
  }
});
