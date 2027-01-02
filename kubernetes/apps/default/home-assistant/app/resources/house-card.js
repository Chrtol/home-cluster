// Illustrated house card for Home Assistant. No dependencies, no build step.
// Entity IDs and room names come from the dashboard config, never from here:
// this repo is public. Tests: node --test (house-card.test.mjs).
//
// After changing this file, bump the number in the served file name, see
// ../kustomization.yaml.

// ---------------------------------------------------------------- state logic

const GONE = new Set([undefined, "unavailable", "unknown"]);
const LAMP_ROOMS = {
  tripod: "stue", ball: "stue", globe_high: "stue", globe_low: "stue", donut: "stue",
  table: "gang", bedside: "soverom", string: "balkong", ceiling: "bod",
};
const WEATHER = {
  "clear-night": "klart", cloudy: "overskyet", exceptional: "uvær", fog: "tåke", hail: "hagl",
  lightning: "torden", "lightning-rainy": "torden og regn", partlycloudy: "delvis skyet",
  pouring: "kraftig regn", rainy: "regn", snowy: "snø", "snowy-rainy": "sludd", sunny: "sol",
  windy: "vind", "windy-variant": "vind og skyer",
};

const number = (entity) => {
  const n = entity && entity.state !== "" ? Number(entity.state) : NaN;
  return Number.isFinite(n) ? n : null;
};

function reading(entity) {
  const n = number(entity);
  if (n === null) return "–";
  const unit = entity.attributes.unit_of_measurement ?? "";
  // + 0 turns -0 into 0
  return `${Math.round(n) + 0}${unit === "°C" ? "°" : unit && ` ${unit}`}`;
}

function vacuumView(entity, { dock, segments = {} }) {
  if (!entity || GONE.has(entity.state)) return { mode: "na", room: dock };
  const { state, attributes } = entity;
  // null means "somewhere unmapped": the card keeps the last known room.
  const room = segments[attributes.current_segment] ?? null;
  if (state === "error") return { mode: "error", room: attributes.docked ? dock : room };
  if (state === "docked" || attributes.docked) return { mode: "dock", room: dock };
  return { mode: state === "cleaning" || state === "returning" ? "drive" : "still", room };
}

function washerView(state, remaining) {
  if (["starting", "running", "ending"].includes(state)) {
    const min = number(remaining);
    if (min === null) return { spin: true, text: "" };
    const m = Math.round(min);
    return { spin: true, text: m < 60 ? `${m} min` : `${Math.floor(m / 60)} t ${m % 60} min` };
  }
  if (["paused", "user_paused", "interrupted"].includes(state)) return { spin: false, text: "Pause" };
  if (["finished", "anti_wrinkle", "clean"].includes(state)) return { spin: false, text: "Ferdig" };
  return { spin: false, text: "" };
}

/** Turn Home Assistant states into everything the drawing needs to know. */
export function derive(config, states) {
  const isOn = (id) => states[id]?.state === "on";
  const rooms = {};
  const lamps = {};
  for (const [key, room] of Object.entries(config.rooms)) {
    const light = states[room.light];
    rooms[key] = {
      light: !room.light ? "none" : GONE.has(light?.state) ? "na" : light.state === "on" ? "on" : "off",
      temperature: room.temperature ? reading(states[room.temperature]) : "",
      heat: (number(states[room.heat]) ?? 0) > 0,
      readings: (room.readings ?? []).map((r) => ({ label: r.label, value: reading(states[r.entity]) })),
    };
  }
  for (const [slot, key] of Object.entries(LAMP_ROOMS)) {
    const mapped = config.rooms[key]?.lamps?.[slot];
    lamps[slot] = mapped ? [mapped].flat().some(isOn) : rooms[key]?.light === "on";
  }
  const tv = states[config.tv]?.state;
  const weather = states[config.weather];
  const known = weather && !GONE.has(weather.state);
  const degrees = known ? weather.attributes.temperature : undefined;
  return {
    night: states[config.sun]?.state === "below_horizon",
    weather: {
      condition: known ? weather.state : "",
      text: known
        ? [degrees === undefined ? "" : `${Math.round(degrees) + 0}°`, WEATHER[weather.state] ?? weather.state].filter(Boolean).join(", ")
        : "",
    },
    rooms,
    lamps,
    vacuum: config.vacuum ? vacuumView(states[config.vacuum.entity], config.vacuum) : null,
    tv: tv === "playing" ? "playing" : GONE.has(tv) || tv === "off" || tv === "standby" ? "off" : "still",
    washer: washerView(states[config.washer?.state]?.state, states[config.washer?.remaining]),
  };
}

// -------------------------------------------------------------------- drawing

// key: [x, y, width, height, wall, floor, floor height]
const ROOMS = {
  stue: [4, 4, 366, 165, "#e5a390", "#ca8b77", 32],
  gang: [222, 173, 148, 114, "#efb75c", "#d59b41", 28],
  soverom: [4, 291, 214, 124, "#cfc8e4", "#a99fcb", 28],
  balkong: [222, 291, 148, 124, "#98c0a6", "#7aa389", 28],
  ziggy: [4, 419, 181, 132, "#e9cf95", "#dcbd7c", 26],
  spyro: [189, 419, 181, 132, "#dfb084", "#cf9a69", 26],
  bad: [4, 555, 214, 124, "#9dcbdb", "#7fb0c3", 28],
  bod: [222, 555, 148, 124, "#c3c69b", "#a3a777", 28],
};
// Desktop: the same house with the terrariums in their own, larger column.
const PHONE = { width: 374, height: 683, rooms: ROOMS };
export function wideLayout(config) {
  const count = (key) => config.rooms[key]?.readings?.length ?? 0;
  const tank = 170; // room name and drawing, above the list of readings
  const free = 535 - 2 * tank;
  const rows = Math.max(count("ziggy") + count("spyro"), 1);
  const rowH = Math.min((free - 16) / rows, 34);
  const pad = (free - rows * rowH) / 4;
  const ziggyH = tank + count("ziggy") * rowH + 2 * pad;
  const spyroH = 535 - ziggyH;
  const place = (key, x, y, w, h, floorH = ROOMS[key][6]) => [x, y, w, h, ROOMS[key][4], ROOMS[key][5], floorH];
  return { width: 668, height: 547, rowH, rowsY: tank + pad, rooms: {
    stue: ROOMS.stue, gang: ROOMS.gang, soverom: ROOMS.soverom, balkong: ROOMS.balkong,
    bad: place("bad", 4, 419, 214, 124), bod: place("bod", 222, 419, 148, 124),
    ziggy: place("ziggy", 374, 4, 290, ziggyH, ziggyH - tank + 6),
    spyro: place("spyro", 374, 8 + ziggyH, 290, spyroH, spyroH - tank + 6),
  } };
}
// Stue is L-shaped: the kitchen continues below it, beside Gang.
const STUE_CLIP = "M4 0H362a4 4 0 0 1 4 4V161a4 4 0 0 1-4 4H214V279a4 4 0 0 1-4 4H4a4 4 0 0 1-4-4V4a4 4 0 0 1 4-4z";

const glow=(slot,x,y,r)=>`<circle class="glow" data-l="${slot}" cx="${x}" cy="${y}" r="${r}" fill="#fff0b8" fill-opacity=".55"/>`;
const window_=(x,y,w,h)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="3" fill="#fbf4ea"/><rect class="pane" x="${x+5}" y="${y+5}" width="${w-10}" height="${h-10}"/><path d="M${x+5} ${y+5}h9q0 ${h*.5}-7 ${h-10}h-2zM${x+w-5} ${y+5}h-9q0 ${h*.5} 7 ${h-10}h2z" fill="#fff" opacity=".85"/>`;
const gecko=`<g><path class="tail" d="M58 73Q34 70 22 84Q38 80 60 83z" fill="#2e2a2c"/><path d="M49 73.2l-3 7.4 4.5-.2 2.5-7zM39 74.6l-3.5 6 4-.5 3-6.3z" fill="#ead9a0"/><path d="M64 80l-6 10h7l5-9zM92 80l5 10h7l-5-11z" fill="#7d6350"/><path d="M54 76Q70 62 96 68Q104 60 116 63Q127 67 125 72Q120 78 106 77Q94 87 62 84Q54 82 54 76z" fill="#2e2a2c"/><path d="M55 79.500Q80 83 104 75Q115 76 124 72.500Q119 78 106 77Q94 87 62 84Q56 83 55 79.500z" fill="#efe9dc"/><g fill="#e8c65a"><circle cx="62" cy="77.5" r="1.3"/><circle cx="67" cy="78.8" r="1.2"/><circle cx="72" cy="77.6" r="1.4"/><circle cx="77" cy="79" r="1.2"/><circle cx="82" cy="77.6" r="1.4"/><circle cx="87" cy="78" r="1.2"/><circle cx="92" cy="76.2" r="1.4"/><circle cx="97" cy="75.2" r="1.2"/><circle cx="69" cy="74.6" r="1"/><circle cx="79" cy="74.4" r="1"/><circle cx="89" cy="73.8" r="1"/></g><path d="M66 71.500q8-3 15-2.500M86 69.500q5 0 9 1M105 66.500q3-1.5 6-1.5" stroke="#c9a46a" stroke-width="1.6" stroke-linecap="round" fill="none"/><circle cx="115" cy="68" r="3.1" fill="#e8c65a"/><circle class="eye" cx="115" cy="68" r="2.1" fill="#151314"/><path d="M116 74q5 0 8-2" stroke="#2b2622" stroke-width=".9" fill="none"/></g>`;
const dragon=`<g><path class="tail" d="M74 60Q50 60 34 74Q25 82 14 82Q30 87 44 79Q58 72 76 73z" fill="#d95a24"/><path d="M76 70l-9 13h9l8-10zM104 70l3 13h9l-5-15z" fill="#b5441c"/><path d="M68 66Q78 53 100 56Q109 57 114 60L112 72Q96 79 76 75Q68 73 68 66z" fill="#e8692b"/><path d="M80 57l2-4 3 3 3-4 3 3 3-4 3 4 3-3 2 4z" fill="#b5441c"/><path d="M108 57l-2-6 6 3 3-5 4 5q13 2 17 9-3 5-13 6l-3 5-4-4-4 4-2-5-4 1z" fill="#ee8a3a"/><path d="M110 69l2 7 4-4 4 5 3-6z" fill="#c2321c"/><circle class="eye" cx="124" cy="60" r="2.1" fill="#2b2622"/><path d="M125 67q6 0 9-3" stroke="#2b2622" stroke-width=".9" fill="none"/><path d="M80 66q12-5 26 0" stroke="#ffa95c" stroke-width="2.5" stroke-dasharray="4 3" fill="none"/></g>`;
const terrarium=(liz,wall,sand,rock,x)=>`<rect x="10" y="26" width="161" height="76" rx="5" fill="#2f2a2b"/><rect x="14" y="30" width="153" height="68" rx="2" fill="${wall}"/><path class="heat" d="M106 36l-26 58h66l-26-58z" fill="#ffd27a"/><path d="M104 30h18l4 8h-26z" fill="#1f1b1c"/><path d="M14 88q40-6 80-2t73-2v14H14z" fill="${sand}"/>${rock}${x}${liz}<path d="M90 30v68" stroke="#fff" stroke-opacity=".3"/><path d="M20 34h14L18 62z" fill="#fff" opacity=".18"/>`;
const grass=`<path d="M152 90q-3-30-14-42M152 90q0-34 4-48M152 90q3-26 12-36M152 90q-6-20-20-24" stroke="#6d9c50" stroke-width="2.6" fill="none" stroke-linecap="round"/><ellipse cx="152" cy="91" rx="9" ry="4" fill="#d9b7a0"/><path d="M22 92q-2-22-1-34M21 72l9-10M21 66l-5-8" stroke="#c9b6a4" stroke-width="3.5" fill="none" stroke-linecap="round"/>`;
const ART={
stue:`<g transform="translate(0,-13)">${window_(48,36,84,52)}
<path d="M34 98q0-10 10-10h92q10 0 10 10v24H34z" fill="#a9566a"/><rect x="24" y="106" width="16" height="34" rx="7" fill="#bd6578"/><rect x="140" y="106" width="16" height="34" rx="7" fill="#bd6578"/><rect x="36" y="118" width="108" height="22" rx="5" fill="#bd6578"/><path d="M36 140v9M144 140v9" stroke="#6d3440" stroke-width="5"/><rect x="50" y="98" width="21" height="20" rx="4" fill="#fbe6de"/><rect x="108" y="98" width="21" height="20" rx="4" fill="#f0c264"/>
${glow('tripod',194,72,42)}<path class="lampoff" data-l="tripod" d="M180 58h28l7 25h-42z" fill="#f7dcc0"/><path d="M194 83v22M194 100l-15 49M194 100l15 49M194 100v45" stroke="#6b4030" stroke-width="3" stroke-linecap="round"/>
<rect x="236" y="54" width="100" height="60" rx="4" fill="#59303a"/><rect class="scr" x="240" y="58" width="92" height="52"/><svg x="240" y="58" width="92" height="52"><g class="pic"><rect width="92" height="52" fill="#a9cdf0"/><circle cx="66" cy="14" r="7" fill="#fff0c0"/><path class="wv" d="M-10 30q25-18 50-2t70-4v40H-10z" fill="#6f9ed6"/><path class="wv" style="animation-duration:7s" d="M-10 42q30-14 60-2t70-2v30H-10z" fill="#3e6cae"/></g></svg>
<text class="note" x="308" y="50">♪</text><text class="note" x="294" y="48" style="animation-delay:1.3s">♫</text>
<rect x="230" y="126" width="112" height="15" rx="3" fill="#6d3440"/><path d="M240 141v8M332 141v8" stroke="#6d3440" stroke-width="5"/>${glow('ball',248,117,17)}<circle class="lampoff" data-l="ball" cx="248" cy="117" r="8.500" fill="#f7dcc0"/>${glow('globe_high',351,74,17)}${glow('globe_low',359,98,14)}<path d="M351 148V80M351 104h8" stroke="#6b4030" stroke-width="2.500"/><path d="M344 149h14" stroke="#6b4030" stroke-width="4" stroke-linecap="round"/><circle class="lampoff" data-l="globe_high" cx="351" cy="74" r="8" fill="#f7dcc0"/><circle class="lampoff" data-l="globe_low" cx="359" cy="99" r="6.500" fill="#f7dcc0"/></g>
<g transform="translate(0,165)"><rect width="214" height="118" fill="#d99683"/><rect y="90" width="214" height="28" fill="#bd806d"/><g transform="translate(160,0) scale(-1,1)"><rect x="16" y="14" width="62" height="24" rx="2" fill="#8c4557"/><path d="M47 14v24" stroke="#d99683" stroke-width="1.500"/><path d="M92 14h30l7 20H85z" fill="#fbf4ea"/><rect x="100" y="0" width="14" height="14" fill="#fbf4ea"/><rect x="16" y="56" width="128" height="6" fill="#fbf4ea"/><rect x="18" y="62" width="124" height="34" fill="#8c4557"/><rect x="24" y="68" width="30" height="24" rx="2" fill="#a9566a"/><rect x="60" y="68" width="22" height="24" rx="2" fill="#a9566a"/><rect x="90" y="68" width="34" height="22" rx="2" fill="#4a2630"/><path d="M94 72h26" stroke="#d99683" stroke-width="1.500"/><path d="M96 45h22v11H96zM92 47h4M118 47h4" fill="#f0c264" stroke="#f0c264" stroke-width="2"/><path d="M34 56v-11q0-4 4-4h3" stroke="#6d3440" stroke-width="2.500" fill="none"/><rect x="60" y="45" width="8" height="11" rx="2" fill="#4c8a72"/></g><rect x="154" y="18" width="42" height="80" rx="4" fill="#fbf4ea"/><path d="M154 46h42M160 30v10M160 53v14" stroke="#d8c5b8" stroke-width="2"/></g>`,
soverom:`<g transform="translate(0,-18)">${window_(80,30,56,44)}<g transform="translate(-14,-7)">${glow('bedside',177,76,30)}<rect x="164" y="93" width="27" height="28" rx="3" fill="#73649c"/><path d="M168 106h19" stroke="#a594ca" stroke-width="2"/><path class="lampoff" data-l="bedside" d="M170 65h15l5 16h-25z" fill="#eee6fa"/><path d="M177 81v12" stroke="#5f5286" stroke-width="3"/></g><g transform="translate(-10,0)"><rect x="24" y="66" width="122" height="46" rx="9" fill="#8778ad"/><rect x="34" y="78" width="44" height="17" rx="6" fill="#fffaf4"/><rect x="92" y="78" width="44" height="17" rx="6" fill="#fffaf4"/><path d="M20 98q0-7 8-7h114q8 0 8 7v18H20z" fill="#a594ca"/><path d="M20 101h130" stroke="#c6b9e2" stroke-width="5"/><path d="M27 116v7M143 116v7" stroke="#5f5286" stroke-width="5"/></g></g>`,
balkong:`<path d="M0 32q37 18 74 0t74 0" stroke="#48705a" stroke-width="1.5" fill="none"/>${[18,46,74,102,130].map((x,i)=>{const y=[39,40,33,39,39][i];return glow('string',x,y+4,12)+`<circle class="lampoff" data-l="string" cx="${x}" cy="${y+4}" r="4.5" fill="#d9e6d4"/>`}).join('')}<g transform="translate(0,-18)"><path d="M0 79h148M12 79v34M34 79v34M56 79v34M78 79v34M100 79v34M122 79v34M144 79v34" stroke="#3f6a55" stroke-width="3.5"/><path d="M40 98q-22-24-18-42 16 12 18 42 0-34 15-46 9 22-15 46" fill="#3f7a5b"/><path d="M27 96h27l-4 22H31z" fill="#d5754a"/><path d="M92 101q-14-13-10-25 11 7 10 25 3-20 14-24 3 14-14 24" fill="#54906d"/><path d="M82 100h20l-3 18H85z" fill="#e5955f"/></g>`,
ziggy:terrarium(`<g transform="translate(20,-1)">${gecko}</g>`,'#6f7f78','#b5613f','<path d="M62 92l8-12 24-3 34 3 12 12z" fill="#8494a3"/><path d="M74 82l18-3 10 5z" fill="#aebbc6"/>',grass),spyro:terrarium(`<g transform="translate(10,-6)">${dragon}</g>`,'#59565a','#a9694c','<path d="M26 92l8-14 34-3 44 1 32 4 12 12z" fill="#7b5a58"/><g fill="#523b3c"><circle cx="50" cy="84" r="2.5"/><circle cx="68" cy="88" r="2"/><circle cx="96" cy="86" r="3"/><circle cx="122" cy="88" r="2"/><circle cx="84" cy="82" r="1.6"/></g>','<path d="M150 94q-2-18 8-28M152 80l-8-8" stroke="#d0b18c" stroke-width="5" fill="none" stroke-linecap="round"/>'),
gang:`<rect x="100" y="24" width="38" height="66" rx="3" fill="#8f5424"/><rect x="106" y="31" width="26" height="20" rx="2" fill="#a96a35"/><circle cx="106" cy="60" r="2.500" fill="#f8dc8f"/>${glow('table',70,48,23)}<path class="lampoff" data-l="table" d="M62 39h16l5 15H57z" fill="#fbe3b4"/><path d="M70 54v13" stroke="#85551f" stroke-width="3"/><path d="M63 67h14" stroke="#85551f" stroke-width="3"/><rect x="50" y="68" width="40" height="5" rx="2" fill="#7a4519"/><path d="M54 73v19M86 73v19" stroke="#7a4519" stroke-width="3.500"/><rect x="54" y="76" width="32" height="6" fill="#96592a"/>`,
bad:`<g transform="translate(0,-18)"><g transform="translate(14,0)"><circle cx="35" cy="54" r="17" fill="#3d687c"/><circle cx="35" cy="54" r="13.5" fill="#e3f1f3"/><path d="M12 84h46q-2 17-14 17H26q-12 0-14-17z" fill="#fff"/><path d="M31 101h8v13h-8z" fill="#e6eff0"/><path d="M35 84v-7h7" stroke="#3d687c" stroke-width="3" fill="none"/></g><g transform="translate(42,0)"><g class="wm"><rect x="80" y="54" width="56" height="61" rx="5" fill="#fbf8f2"/><rect x="86" y="59" width="19" height="6" rx="2" fill="#c7d6da"/><circle cx="129" cy="62" r="2.6" fill="#e5955f"/><circle cx="108" cy="89" r="19" fill="#b9c9cf"/><circle cx="108" cy="89" r="15" fill="#355c70"/><g class="drum"><circle cx="108" cy="89" r="14" fill="#6da5bd"/><path d="M108 89q-12-9-5-13 9-2 5 13 12-5 13 2-2 9-13-2-5 12-12 7-2-8 12-9" fill="#f3d27a"/><path d="M108 89q8 3 5 12-8 1-5-12" fill="#d9715c"/></g></g><text class="washtxt" x="100" y="46" text-anchor="middle" font-size="12" font-weight="650"></text></g></g>`,
bod:`<g transform="translate(14,-18)">${glow('ceiling',55,34,20)}<path d="M55 0v24" stroke="#666a42" stroke-width="2"/><circle class="lampoff" data-l="ceiling" cx="55" cy="31" r="7" fill="#eef0d4"/><path d="M12 54h86M12 84h86M15 46v72M95 46v72" stroke="#6d7148" stroke-width="4"/><rect x="21" y="63" width="25" height="19" fill="#c98f55"/><path d="M31 63h5v8h-5z" fill="#e9c48f"/><rect x="52" y="68" width="16" height="14" fill="#6f95a5"/><rect x="72" y="60" width="17" height="22" rx="2" fill="#cf6f52"/><rect x="24" y="93" width="34" height="20" fill="#b57f49"/><rect x="24" y="93" width="34" height="5" fill="#d3a068"/></g>`};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function houseSvg(config, layout) {
  const wide = layout !== PHONE;
  const clip = (key, w, h) => (key === "stue" ? `<path d="${STUE_CLIP}"/>` : `<rect width="${w}" height="${h}" rx="4"/>`);
  let defs = "", rooms = "", bulbs = "", dock = "";
  for (const [key, [x, y, w, h, wall, floor, floorH]] of Object.entries(layout.rooms)) {
    const room = config.rooms[key] ?? {};
    const shadeH = key === "stue" ? 283 : h;
    const columns = wide ? (room.readings ?? []).map((r, i) => {
      const y = layout.rowsY + layout.rowH * (i + 0.5) + 5;
      return `<text class="rn" x="18" y="${y}">${esc(r.name ?? r.label)}</text><text class="rv end" x="272" y="${y}"></text>${i ? `<path d="M18 ${y - 5 - layout.rowH / 2}H272" stroke="#2b2622" stroke-opacity=".16"/>` : ""}`;
    }).join("") : (room.readings ?? []).slice(0, 4).map((r, i, all) => {
      const cx = 10 + (161 / all.length) * (i + 0.5);
      return `<text class="rv" x="${cx}" y="117"></text><text class="rl" x="${cx}" y="128">${esc(r.label)}</text>`;
    }).join("");
    defs += `<clipPath id="c-${key}">${clip(key, w, h)}</clipPath>`;
    rooms += `<g class="room" id="${key}" data-open="${key}" role="button" tabindex="0" aria-label="${esc(room.name)}" transform="translate(${x},${y})"><g clip-path="url(#c-${key})">
      <rect width="${w}" height="${h}" fill="${wall}"/><rect y="${h - floorH}" width="${w}" height="${floorH}" fill="${floor}"/>${wide && room.readings ? `<g transform="translate(0,-7) scale(1.602)">${ART[key]}</g>` : ART[key]}
      <rect class="shade" width="${w}" height="${shadeH}"/><text class="nm" x="10" y="19">${esc(room.name)}</text><text class="tp" x="${w - 9}" y="19"></text>${columns}${key === "stue" ? `<path class="ring" d="${STUE_CLIP}"/>` : `<rect class="ring" width="${w}" height="${h}" rx="4"/>`}</g></g>`;
    if (room.light) {
      bulbs += `<g class="btn" data-light="${key}" role="button" tabindex="0" aria-label="Lys ${esc(room.name)}" transform="translate(${x + w - 42},${y + h - 29})"><rect x="-10" y="-17" width="52" height="46" fill="transparent"/><rect class="b" width="36" height="24" rx="8"/><path d="M15 16.500v-2q-3-2-3-5a6 6 0 0 1 12 0q0 3-3 5v2zM16 19h4" fill="none" stroke="#2b2622" stroke-width="1.500" stroke-linecap="round" stroke-linejoin="round"/><path class="slash" d="M10 5l16 15" stroke="#2b2622" stroke-width="1.500" stroke-linecap="round"/></g>`;
    }
    if (config.vacuum?.dock === key) {
      dock = `<g class="tap" data-open="vacuum" transform="translate(${x + 6},${y + h - 48})"><rect x="-6" y="-10" width="44" height="58" fill="transparent"/><rect width="17" height="25" rx="4" fill="#fbf5ea"/><rect x="4" y="5" width="9" height="3" rx="1" fill="#6b6b75"/></g>`;
    }
  }
  const vacuum = config.vacuum
    ? `<g id="vac" class="tap" data-open="vacuum" role="button" tabindex="0" aria-label="${esc(config.vacuum.name)}"><g id="run"><rect x="-5" y="-17" width="46" height="44" fill="transparent"/><circle class="puff" cx="0" cy="8" r="3" fill="#fff"/><circle class="puff late" cx="-1" cy="6" r="2.300" fill="#fff"/><rect x="2" y="3" width="32" height="9" rx="4.500" fill="#35303a"/><rect x="12" y="0" width="11" height="4" rx="2" fill="#f1c45c"/><circle cx="29" cy="7" r="1.400" fill="#8fe0c0"/><path d="M8 12.500h4M24 12.500h4" stroke="#17141a" stroke-width="2"/><g class="alert"><circle cx="18" cy="-9" r="7" fill="#c8402f"/><path d="M18-13v5M18-5.500v.5" stroke="#fff" stroke-width="2" stroke-linecap="round"/></g></g></g>`
    : "";
  return `<svg id="house" viewBox="0 0 ${layout.width} ${layout.height}"><defs>${defs}</defs><rect width="${layout.width}" height="${layout.height}" rx="9" fill="#fdf8ee"/>${rooms}
    <g id="donut" class="tap" data-open="stue" transform="translate(250,215)"><circle r="11" fill="none" stroke="#d9742f" stroke-width="7.500"/><circle class="glow" data-l="donut" r="20" fill="#ffe3b0" fill-opacity=".6"/><circle class="glow" data-l="donut" r="11" fill="none" stroke="#fff3d6" stroke-width="6"/></g>
    ${dock}${bulbs}${vacuum}</svg>`;
}

// Served next to the card, see ../helmrelease.yaml. @font-face does not work inside
// a shadow root, so it is added to the document. Without it the system font is used.
if (globalThis.document?.fonts) {
  const font = new FontFace("Nunito", `url(${new URL("../house-card-font/nunito.woff2", import.meta.url)})`, { weight: "200 1000" });
  document.fonts.add(font);
  font.load().catch(() => {});
}

const SKY = `<svg id="sky" viewBox="0 0 64 48" aria-hidden="true"><circle id="orb" cx="34" cy="19" r="14"/><g class="cl"><path d="M14 40a9 9 0 0 1 2-18 13 13 0 0 1 24-1 10 10 0 0 1 9 19z" fill="#fffdf6" opacity=".95"/></g><path class="rain" d="M18 41l-2 5M28 41l-2 5M38 41l-2 5" stroke="#5f8fb4" stroke-width="2" stroke-linecap="round"/><g class="snow" fill="#fff" stroke="#9db4c4" stroke-width=".6"><circle cx="18" cy="43" r="2"/><circle cx="29" cy="43" r="2"/><circle cx="40" cy="43" r="2"/></g><path class="bolt" d="M32 32l-6 9h5l-3 7 9-10h-5l4-6z" fill="#f2b632"/></svg>`;

const CSS = `
:host{display:block;--ink:#2b2622}
*{box-sizing:border-box}
#page{min-height:calc(100dvh - var(--header-height,56px));background:linear-gradient(#d6e2e4,#dcdcd2 40%);color:var(--ink);font-family:Nunito,ui-rounded,system-ui,sans-serif;padding:14px 8px calc(12px + env(safe-area-inset-bottom));transition:background .8s;-webkit-tap-highlight-color:transparent;user-select:none;-webkit-user-select:none}
#page.night{background:linear-gradient(#1f2a44,#3a3f58 45%);color:#f3ead9}
#wrap{max-width:460px;margin:0 auto}
.top{display:flex;align-items:center;gap:12px;padding:0 8px 12px}
#clock{font-size:52px;font-weight:500;letter-spacing:-2px;line-height:1;font-variant-numeric:tabular-nums}
.date{font-size:14px;font-weight:650;line-height:1.35}.date span{display:block;font-weight:450;opacity:.8;font-size:13px}
#sky{margin-left:auto;width:64px;height:48px;flex:none}#orb{fill:#f5c766}.night #orb{fill:#f4ecd2}
.cl,.rain,.snow,.bolt{display:none}
.w-partlycloudy .cl,.w-cloudy .cl,.w-fog .cl,.w-rainy .cl,.w-pouring .cl,.w-snowy .cl,.w-snowy-rainy .cl,.w-hail .cl,.w-lightning .cl,.w-lightning-rainy .cl,.w-windy-variant .cl{display:inline}
.w-rainy .rain,.w-pouring .rain,.w-lightning-rainy .rain,.w-snowy .snow,.w-snowy-rainy .snow,.w-hail .snow,.w-lightning .bolt,.w-lightning-rainy .bolt{display:inline}
#house{display:block;width:100%;height:auto}#house text{font-family:inherit;fill:#2b2622}
.nm{font-size:13px;font-weight:650}.tp{font-size:12.5px;font-weight:550;text-anchor:end}
.rv{font-size:13px;font-weight:650;text-anchor:middle}.rl{font-size:10px;text-anchor:middle;opacity:.85}
.room,.btn,.tap{cursor:pointer;outline:none}.room:focus-visible .nm{text-decoration:underline}.btn:focus-visible .b{stroke:#2b2622;stroke-width:2}
.btn .b{fill:#fff;fill-opacity:.42;transition:fill .3s,fill-opacity .3s}.btn.on .b{fill:#fbdc7c;fill-opacity:1}
.slash{opacity:0}.btn.na{opacity:.6}.btn.na .slash{opacity:1}
.glow{opacity:0;transition:opacity .5s}.glow.on{opacity:1}
.lampoff{transition:fill .4s}.lampoff.on{fill:#fff1bd}
.shade{fill:#1b2148;opacity:0;transition:opacity .6s;pointer-events:none}
.night .l-off .shade{opacity:.42}.night .l-on .shade{opacity:.06}.night #bad .shade,.night #balkong .shade{opacity:.2}
.l-na .shade{fill:#85817d;opacity:.5}.night .l-na .shade{fill:#3a3a48;opacity:.55}
#house .night-ink{fill:#fff6e4}
.pane{fill:#cfe2e8;transition:fill .8s}.night .pane{fill:#2c3a60}
.heat{opacity:0;transition:opacity .6s}.hot .heat{opacity:.6;animation:heat 4s ease-in-out infinite}
.scr{fill:#3b3a45}.pic{opacity:0;transition:opacity .5s}.tv-still .pic{opacity:.75}.tv-playing .pic{opacity:1}
.tv-playing .wv{animation:wave 5s ease-in-out infinite}
.note{opacity:0;font-size:13px}.tv-playing .note{animation:note 2.6s infinite}
.drum{transform-box:fill-box;transform-origin:center}.wash .drum{animation:spin 1.6s linear infinite}.wash .wm{animation:shake .22s linear infinite}
.tail{transform-box:fill-box;transform-origin:100% 40%;animation:tail 3.4s ease-in-out infinite}
.eye{transform-box:fill-box;transform-origin:center;animation:blink 5s infinite}
.cl{animation:cloud 9s ease-in-out infinite}
#vac{transition:opacity .35s}#vac.hide{opacity:0}#vac.na{opacity:.4}
#run.move{animation:drive var(--t) linear infinite;animation-play-state:paused}.drive #run.move{animation-play-state:running}
#run{transform-origin:18px 7px}
.puff{opacity:0;transform-box:fill-box}.drive .puff{animation:puff 1.1s ease-out infinite}.drive .puff.late{animation-delay:.55s}
.alert{display:none}#vac.error .alert{display:inline}
.rn{font-size:13.5px}.rv.end{font-size:15px;text-anchor:end}
.ring{fill:none;stroke:#2b2622;stroke-width:5;opacity:0;pointer-events:none;transition:opacity .2s}.room[data-sel] .ring{opacity:1}
@media(hover:hover){.room:hover .ring{opacity:.55}.scenes button:hover,.act button:hover{filter:brightness(.96)}}
.wide#page{padding:20px 24px}
.wide #wrap{--h:max(calc(100dvh - var(--header-height,56px) - 40px),480px);max-width:none;display:grid;grid-template-columns:minmax(0,calc(var(--h)*1.2212)) minmax(290px,360px);gap:24px;justify-content:center;align-items:start}
.wide aside{display:flex;flex-direction:column;gap:16px;max-height:var(--h)}.wide .top{padding:0 4px}.wide .scenes{padding:0}
.wide .panel{background:#fffaf0;color:var(--ink);border-radius:18px;overflow:auto;min-height:0}.wide .row{min-height:44px}.wide .row .info{min-height:43px}
.wide .panel.home .close{visibility:hidden}
.scenes{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:8px;padding:12px 4px 0}
button{font:650 14px Nunito,ui-rounded,system-ui,sans-serif;color:var(--ink);cursor:pointer;border:0}
.scenes button{min-height:46px;border-radius:13px;background:#fffaf0}.night .scenes button{background:#525873;color:#f6eedd}
.scenes button:active,.act button:active{transform:scale(.97)}
dialog{border:0;padding:0;margin:auto auto 0;width:100%;max-width:460px;max-height:85dvh;overflow:auto;border-radius:20px 20px 0 0;background:#fffaf0;color:var(--ink);font-family:Nunito,ui-rounded,system-ui,sans-serif}
dialog::backdrop{background:rgba(20,22,40,.5)}
.sheet{padding:16px 16px calc(20px + env(safe-area-inset-bottom))}
.sheet header{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}.sheet h2{margin:0;font-size:20px}
.close{width:44px;height:44px;border-radius:50%;background:#efe6d6;font-size:18px}
#cam{display:block;width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:12px;background:#2f2a2b;cursor:pointer;margin-bottom:8px}#cam[hidden]{display:none}
.row{display:flex;align-items:center;gap:10px;min-height:50px;border-top:1px solid #ece2d0}
.row .info{flex:1;display:flex;justify-content:space-between;gap:10px;text-align:left;background:none;min-height:48px;align-items:center;padding:0}.row .val{font-weight:500;opacity:.8}
.sw{width:52px;height:32px;border-radius:16px;background:#cfc6b6;position:relative;flex:none;transition:background .2s}.sw::before{content:"";position:absolute;inset:-6px}.sw::after{content:"";position:absolute;top:3px;left:3px;width:26px;height:26px;border-radius:50%;background:#fff;transition:transform .2s}
.sw[aria-checked=true]{background:#e9b53a}.sw[aria-checked=true]::after{transform:translateX(20px)}.sw:disabled{opacity:.4}
.act{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:4px 0 12px}.act button{min-height:48px;border-radius:12px;background:#f6d98a}
@keyframes drive{0%{transform:translateX(0) scaleX(1)}47%{transform:translateX(var(--d)) scaleX(1)}50%{transform:translateX(var(--d)) scaleX(-1)}97%{transform:translateX(0) scaleX(-1)}100%{transform:translateX(0) scaleX(1)}}
@keyframes puff{0%{opacity:.7;transform:translate(0,0) scale(.5)}100%{opacity:0;transform:translate(-9px,-6px) scale(1.4)}}
@keyframes spin{to{transform:rotate(360deg)}}@keyframes shake{50%{transform:translateX(.7px)}}
@keyframes note{0%{opacity:0;transform:translate(0,4px)}30%{opacity:.9}100%{opacity:0;transform:translate(6px,-14px)}}
@keyframes wave{50%{transform:translateX(-14px)}}@keyframes tail{50%{transform:rotate(7deg)}}
@keyframes blink{0%,94%,100%{transform:scaleY(1)}97%{transform:scaleY(.1)}}@keyframes heat{0%,100%{opacity:.45}50%{opacity:.75}}
@keyframes cloud{50%{transform:translateX(5px)}}
.paused *{animation-play-state:paused!important}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
`;

// ----------------------------------------------------------------------- card

const VACUUM_TEXT = {
  cleaning: "Rengjør", returning: "På vei til dokken", docked: "I dokken", paused: "Pause",
  idle: "Venter", error: "Trenger hjelp",
};

const WIDE_FROM = 860; // card width in px where the desktop layout starts

class HouseCard extends (globalThis.HTMLElement ?? class {}) {
  setConfig(config) {
    if (!config?.rooms) throw new Error("house-card: 'rooms' is required");
    this._config = config;
    this._last = this._vacuumKey = this._vacuumRoom = undefined;
    this._build();
    if (this._hass) this.hass = this._hass;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    const view = derive(this._config, hass.states);
    const key = JSON.stringify(view);
    if (key !== this._last) {
      this._last = key;
      this._apply(view);
    }
    if (this._open) this._fillSheet();
    else if (this._wide) this._showHome();
  }

  connectedCallback() {
    this._size = new ResizeObserver(() => {
      // No width means hidden, not narrow.
      if (this._config && this.clientWidth && this.clientWidth >= WIDE_FROM !== this._wide) {
        this._last = this._vacuumKey = undefined;
        this._build();
        if (this._hass) this.hass = this._hass;
      }
    });
    this._size.observe(this);
    this._tick();
    this._clock = setInterval(() => this._tick(), 1000);
    this._onVisibility = () => this._$("#page")?.classList.toggle("paused", document.hidden);
    document.addEventListener("visibilitychange", this._onVisibility);
    this._onVisibility();
  }

  disconnectedCallback() {
    this._size.disconnect();
    clearInterval(this._clock);
    if (!this._wide) this._closeSheet();
    this._sheetClosed();
    document.removeEventListener("visibilitychange", this._onVisibility);
  }

  getCardSize() {
    return 14;
  }

  _$(selector) {
    return this.shadowRoot?.querySelector(selector);
  }

  _build() {
    const root = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    const buttons = (this._config.buttons ?? []).map((b, i) => `<button data-action="${i}">${esc(b.name)}</button>`).join("");
    this._wide = this.clientWidth >= WIDE_FROM;
    this._layout = this._wide ? wideLayout(this._config) : PHONE;
    this._sheetClosed();
    clearTimeout(this._vacuumTimer);
    const top = `<div class="top"><div id="clock"></div><div class="date"><b id="date"></b><span id="weather"></span></div>${SKY}</div>`;
    const scenes = `<div class="scenes">${buttons}</div>`;
    const house = houseSvg(this._config, this._layout);
    const box = this._wide ? "section" : "dialog";
    const sheet = `<${box} class="box panel"><div class="sheet"><header><h2></h2><button class="close" aria-label="Lukk">✕</button></header><img id="cam" alt="" hidden><div id="rows"></div></div></${box}>`;
    root.innerHTML = `<style>${CSS}</style><div id="page" class="${this._wide ? "wide" : ""}"><div id="wrap">${
      this._wide ? `${house}<aside>${top}${scenes}${sheet}</aside>` : `${top}${house}${scenes}`}</div></div>${this._wide ? "" : sheet}`;
    const page = this._$("#page");
    page.addEventListener("click", (e) => this._tap(e));
    page.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.closest("[role=button]")) {
        e.preventDefault();
        this._tap(e);
      }
    });
    const dialog = this._$(".box");
    dialog.addEventListener("click", (e) => this._sheetTap(e));
    dialog.addEventListener("close", () => this._sheetClosed());
    this._tick();
  }

  _tick() {
    const clock = this._$("#clock");
    if (!clock) return;
    const now = new Date();
    const time = now.toLocaleTimeString("nb-NO", { hour: "2-digit", minute: "2-digit" });
    if (clock.textContent === time) return;
    clock.textContent = time;
    const date = now.toLocaleDateString("nb-NO", { weekday: "long", day: "numeric", month: "short" });
    this._$("#date").textContent = date[0].toUpperCase() + date.slice(1);
  }

  _apply(view) {
    const page = this._$("#page");
    page.classList.toggle("night", view.night);
    page.classList.toggle("wash", view.washer.spin);
    page.classList.toggle("tv-playing", view.tv === "playing");
    page.classList.toggle("tv-still", view.tv === "still");
    this._$("#weather").textContent = view.weather.text;
    this._$("#sky").setAttribute("class", `w-${view.weather.condition}`);
    this._$(".washtxt").textContent = view.washer.text;
    for (const [key, room] of Object.entries(view.rooms)) {
      const el = this._$(`.room[data-open="${key}"]`);
      if (!el) continue;
      el.setAttribute("class", `room l-${room.light}${room.heat ? " hot" : ""}`);
      const lightInk = view.night && (room.light === "off" || room.light === "na");
      el.querySelectorAll(".nm,.tp").forEach((t) => t.classList.toggle("night-ink", lightInk));
      el.querySelector(".tp").textContent = room.temperature;
      el.querySelectorAll(".rv").forEach((t, i) => (t.textContent = room.readings[i].value));
      const button = this._$(`.btn[data-light="${key}"]`);
      button?.setAttribute("class", `btn ${room.light}`);
      button?.setAttribute("aria-pressed", String(room.light === "on"));
    }
    for (const [slot, on] of Object.entries(view.lamps)) {
      this.shadowRoot.querySelectorAll(`[data-l="${slot}"]`).forEach((el) => el.classList.toggle("on", on));
    }
    if (view.vacuum) this._placeVacuum(view.vacuum);
  }

  _placeVacuum({ mode, room }) {
    const vac = this._$("#vac");
    const dock = this._config.vacuum.dock;
    room = this._layout.rooms[room] ? room : this._vacuumRoom ?? dock;
    const parked = mode === "dock" || mode === "na";
    const spot = `${room}/${parked}`;
    const put = () => {
      const [x, y, w, h] = this._layout.rooms[room];
      const distance = Math.max(w - 96, 10);
      vac.setAttribute("transform", `translate(${x + (parked ? 12 : 8)},${y + h - 17})`);
      vac.style.setProperty("--d", `${distance}px`);
      vac.style.setProperty("--t", `${Math.max(distance / 16, 4)}s`);
      this._$("#run").classList.toggle("move", !parked);
      vac.setAttribute("class", `tap ${mode}`);
    };
    clearTimeout(this._vacuumTimer);
    if (this._vacuumKey === undefined || this._vacuumKey === spot) put();
    else {
      // Fade out, change room, fade in.
      vac.classList.add("hide");
      this._vacuumTimer = setTimeout(put, 350);
    }
    this._vacuumKey = spot;
    this._vacuumRoom = room;
  }

  _call(domain, service, entity_id, data = {}) {
    return this._hass.callService(domain, service, { entity_id, ...data });
  }

  _tap(e) {
    const el = e.target.closest("[data-light],[data-action],[data-open]");
    if (!el || !this._hass) return;
    const { light, action, open } = el.dataset;
    if (light) {
      const state = derive(this._config, this._hass.states).rooms[light].light;
      if (state === "na") this._openSheet(light);
      else this._call("light", state === "on" ? "turn_off" : "turn_on", this._config.rooms[light].light);
    } else if (action) {
      const button = this._config.buttons[action];
      if (button.confirm && !confirm(button.confirm)) return;
      if (button.scenes) this._call("scene", "turn_on", button.scenes);
      if (button.turn_off) this._call("light", "turn_off", button.turn_off);
    } else this._openSheet(open);
  }

  // Details: a sheet on phones, the side panel on desktop. Shows a room's lamps and sensors, or the vacuum controls.

  _openSheet(key) {
    const target = key === "vacuum" ? this._config.vacuum : this._config.rooms[key];
    if (!target) return;
    clearInterval(this._camera);
    this._open = key;
    this.shadowRoot.querySelectorAll(".room").forEach((el) => el.toggleAttribute("data-sel", this._wide && el.dataset.open === key));
    this._rows = undefined;
    this._$("h2").textContent = target.name ?? "";
    const cam = this._$("#cam");
    cam.hidden = !target.camera;
    if (target.camera) {
      const refresh = () => {
        const url = this._hass.states[target.camera]?.attributes.entity_picture;
        if (url && !document.hidden) cam.src = `${url}${url.includes("?") ? "&" : "?"}t=${Date.now()}`;
      };
      refresh();
      this._camera = setInterval(refresh, 5000);
    }
    this._fillSheet();
    if (this._wide) {
      this._$(".box").hidden = false;
      this._$(".box").classList.toggle("home", key === "vacuum");
    } else this._$("dialog").showModal();
  }

  // Desktop: the side panel shows the vacuum until a room is chosen.
  _showHome() {
    this._sheetClosed();
    this._$(".box").hidden = !this._config.vacuum;
    this._openSheet("vacuum");
  }

  _closeSheet() {
    if (this._wide) return this._showHome();
    if (this._open) this._$("dialog")?.close();
    this._sheetClosed();
  }

  _sheetClosed() {
    this._open = undefined;
    clearInterval(this._camera);
    this.shadowRoot?.querySelectorAll("[data-sel]").forEach((el) => el.removeAttribute("data-sel"));
  }

  _text(id) {
    const entity = this._hass.states[id];
    if (!entity || GONE.has(entity.state)) return "Utilgjengelig";
    return this._hass.formatEntityState?.(entity) ?? `${entity.state} ${entity.attributes.unit_of_measurement ?? ""}`;
  }

  _fillSheet() {
    const { states } = this._hass;
    const row = (id, name, toggle) => {
      const state = states[id]?.state;
      const label = esc(name ?? states[id]?.attributes.friendly_name ?? id);
      const sw = toggle
        ? `<button class="sw" role="switch" aria-label="${label}" aria-checked="${state === "on"}" data-toggle="${esc(id)}" ${GONE.has(state) ? "disabled" : ""}></button>`
        : "";
      return `<div class="row"><button class="info" data-more="${esc(id)}"><span>${label}</span><span class="val">${toggle && !GONE.has(state) ? "" : esc(this._text(id))}</span></button>${sw}</div>`;
    };
    let html;
    if (this._open === "vacuum") {
      const { entity, sensors = [] } = this._config.vacuum;
      const state = states[entity]?.state;
      html = `<div class="act"><button data-vacuum="start">Start</button><button data-vacuum="pause">Pause</button><button data-vacuum="return_to_base">Til dokken</button></div>
        <div class="row"><button class="info" data-more="${esc(entity)}"><span>Status</span><span class="val">${esc(VACUUM_TEXT[state] ?? this._text(entity))}</span></button></div>${sensors.map((s) => row(s.entity, s.name)).join("")}`;
    } else {
      const room = this._config.rooms[this._open];
      html = [
        room.light ? row(room.light, "Alle lys", true) : "",
        ...(room.details ?? []).map((d) => row(d.entity, d.name, d.entity.startsWith("light."))),
        ...(room.readings ?? []).map((r) => row(r.entity, r.name ?? r.label)),
      ].join("");
    }
    if (html === this._rows) return;
    this._rows = html;
    this._$("#rows").innerHTML = html;
  }

  _sheetTap(e) {
    if (e.target === this._$("dialog") || e.target.closest(".close")) return this._closeSheet();
    const el = e.target.closest("[data-toggle],[data-more],[data-vacuum],#cam");
    if (!el) return;
    if (el.dataset.toggle) {
      const on = this._hass.states[el.dataset.toggle]?.state === "on";
      this._call("light", on ? "turn_off" : "turn_on", el.dataset.toggle);
    } else if (el.dataset.vacuum) this._call("vacuum", el.dataset.vacuum, this._config.vacuum.entity);
    else {
      const entityId = el.dataset.more ?? this._config.rooms[this._open].camera;
      // Home Assistant's own dialog would open behind the modal sheet.
      if (!this._wide) this._closeSheet();
      const event = new Event("hass-more-info", { bubbles: true, composed: true });
      event.detail = { entityId };
      this.dispatchEvent(event);
    }
  }
}

if (globalThis.customElements && !customElements.get("house-card")) {
  customElements.define("house-card", HouseCard);
  (window.customCards ??= []).push({ type: "house-card", name: "House card", description: "Illustrated house" });
}
