/* The ATC layer of a live map, shared by the app's Live Map and the website's Flight Tracker (the same file in
   both, like flightsmap.js): the flight plan's route and its fixes, the flight's runways, and the zones the
   engine hands over at (ui/zones.py): the centres, the departure and approach areas, the stretch of final,
   the taxi route ground gave, the gate, and each airport's controllers. On the VFR map, each airport's
   airspace class instead, labelled like a sectional. Leaflet draws it; the styles are in atcmap.css. */

const AtcMap = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const mhz = (v) => Number(v).toFixed(3);
  const ROUTE = { color: "#e978d6", weight: 2, opacity: 0.85 };

  /* The date line. Leaflet draws a line from 179°E to 179°W the long way, across the whole world: a flight from New
     York to Tokyo drew its route, the centres on it and their names across every continent. So nothing here is drawn
     at -180..180 as given: lines run on in one piece (Tokyo becomes 220°W after Anchorage), and everything else is
     drawn in the copy of the world nearest the aircraft (``setRef``: its longitude, as the path flown has it). */
  let ref = null;
  const wrapNear = (lon, to) => lon + 360 * Math.round((to - lon) / 360);
  const near = (lon) => (ref == null ? lon : wrapNear(lon, ref));
  /** Points joined up: each next one within 180° of the one before, the first near the aircraft. */
  function chain(points) {
    const out = [];
    for (const p of points) out.push([p[0], out.length ? wrapNear(p[1], out[out.length - 1][1]) : near(p[1])]);
    return out;
  }
  /** An outline in one piece, then moved as a whole to the copy of the world nearest the aircraft. */
  function ring(points) {
    const joined = [];
    for (const p of points) joined.push([p[0], joined.length ? wrapNear(p[1], joined[joined.length - 1][1]) : p[1]]);
    if (!joined.length) return joined;
    const mid = joined.reduce((a, p) => a + p[1], 0) / joined.length, shift = near(mid) - mid;
    return joined.map((p) => [p[0], p[1] + shift]);
  }
  const at = (lat, lon) => [lat, near(lon)];

  /** The planned route: a line through its fixes, each one dotted and named. Returns the line (or null). */
  function route(layer, plan) {
    const fixes = (plan && plan.fixes) || [];
    const pts = chain(fixes.map((f) => [f.lat, f.lon]));
    fixes.forEach((f, i) => {
      if (f.kind === "apt") return;
      L.circleMarker(pts[i], { radius: 3, color: "#e9d38a", weight: 1, fillOpacity: 0.8 }).addTo(layer);
      L.marker(pts[i], { icon: L.divIcon({ className: "", html: `<div class="fix-label" data-rank="50" style="margin:6px 0 0 6px">${esc(f.ident)}</div>`, iconSize: [0, 0] }),
        interactive: false, keyboard: false }).addTo(layer);
    });
    return fixes.length > 1 ? L.polyline(pts, ROUTE).addTo(layer) : null;
  }

  /** A plan typed without fixes: a straight dashed line from one airport to the other. */
  function straight(layer, from, to) {
    return L.polyline(chain([[from.lat, from.lon], [to.lat, to.lon]]), { ...ROUTE, dashArray: "6 6" }).addTo(layer);
  }

  /** An airport's runways as lines, and its code. ``a.runways``: {name, lat, lon, heading_true, length_m}. ``minor``: not
      one of the flight's own airports (one fetched on the way, for the traffic or ATC): its code ranked low, and left
      off zoomed out (``.map-far``), where a long flight had strung dozens of strips' codes along its route. */
  function runways(layer, a, { minor = false } = {}) {
    const shift = near(a.lon) - a.lon;
    for (const r of a.runways || []) {
      if (r.lat == null || r.lon == null || !r.length_m) continue;
      const half = r.length_m / 2, h = (r.heading_true * Math.PI) / 180;
      const dLat = (half * Math.cos(h)) / 111320, dLon = (half * Math.sin(h)) / (111320 * Math.cos((r.lat * Math.PI) / 180));
      // (closed by its ATIS: red and broken, as a NOTAM's closure is drawn)
      L.polyline([[r.lat - dLat, r.lon - dLon + shift], [r.lat + dLat, r.lon + dLon + shift]],
        r.closed ? { color: "#ff3b30", weight: 5, opacity: 0.9, dashArray: "10 6" } : { color: "#d9dde2", weight: 4, opacity: 0.9 })
        .addTo(layer).bindTooltip(`${esc(a.icao)} ${esc(r.name)}`);
    }
    L.marker(at(a.lat, a.lon), { icon: L.divIcon({ className: "", html: `<div class="tfc-label${minor ? " apt-minor" : ""}" data-rank="${minor ? 30 : 85}" style="color:#e9d38a;font-weight:700">${esc(a.icao)}</div>`, iconSize: [0, 0] }),
      interactive: false, keyboard: false }).addTo(layer);
  }

  /** An airport's ground close in (the app's ui/airport_layout.py): the taxiways outlined as on a chart with their
      names along them, the runways at their width with their numbers, the hold-short lines, and the gates by ATC's
      names (yours, and the taken ones). ``g``: {base, labels, gates, gateLabels} layer groups (shown by zoom) and a
      canvas ``renderer``: thousands of taxiway pieces drawn as two lines, not thousands of elements. */
  function ground(g, a) {
    const r = g.renderer, quiet = { renderer: r, interactive: false };
    // The real taxiways' bends and joins the scenery has no taxi path for (OpenStreetMap's: ``real_taxiways``), drawn so
    // no taxiway looks cut off where it turns into the next one; thinner and dimmer than the scenery's own, which ATC's
    // taxi routes follow
    const real = (a.real_taxiways || []).map((l) => chain(l));
    if (real.length) {
      L.polyline(real, { ...quiet, color: "#16120a", weight: 7, opacity: 0.6, lineCap: "round", lineJoin: "round" }).addTo(g.base);
      L.polyline(real, { ...quiet, color: "#e9b949", weight: 2, opacity: 0.6, lineCap: "round", lineJoin: "round" }).addTo(g.base);
    }
    const segs = (a.taxiways || []).map((s) => chain([s.a, s.b]));
    if (segs.length) {
      L.polyline(segs, { ...quiet, color: "#16120a", weight: 10, opacity: 0.85, lineCap: "round" }).addTo(g.base);
      L.polyline(segs, { ...quiet, color: "#e9b949", weight: 3, opacity: 0.95, lineCap: "round" }).addTo(g.base);
    }
    // The taxiways the airport's ATIS has closed (all of one, or a stretch of it): red, crossed by dashes
    const shut = (a.taxiways || []).filter((s) => s.closed).map((s) => chain([s.a, s.b]));
    if (shut.length) {
      L.polyline(shut, { ...quiet, color: "#ff4d4d", weight: 6, opacity: 0.9, lineCap: "butt", dashArray: "6 5" }).addTo(g.base);
    }
    for (const rw of a.runways || []) {
      L.polygon(ring(rw.outline), { ...quiet, color: rw.closed ? "#ff4d4d" : "#eef1f4", weight: rw.closed ? 2.2 : 1.4,
        fillColor: "#2f343a", fillOpacity: 0.97 }).addTo(g.base);
      const [p, q] = rw.ends.map((e) => at(e.at[0], e.at[1]));
      if (rw.closed) {
        // Closed (its ATIS or a NOTAM): crossed out along its length, as a chart marks one
        const o = ring(rw.outline), lerp = (u, v, f) => [u[0] + (v[0] - u[0]) * f, u[1] + (v[1] - u[1]) * f];
        const crosses = [];
        for (const f of [0.2, 0.5, 0.8]) {
          const a0 = lerp(o[0], o[1], f - 0.06), a1 = lerp(o[0], o[1], f + 0.06), b0 = lerp(o[3], o[2], f - 0.06), b1 = lerp(o[3], o[2], f + 0.06);
          crosses.push([a0, b1], [b0, a1]);
        }
        L.polyline(crosses, { ...quiet, color: "#ff4d4d", weight: 3, opacity: 0.95 }).addTo(g.base);
      } else {
        L.polyline([p, q], { ...quiet, color: "#eef1f4", weight: 1.2, opacity: 0.8, dashArray: "10 10" }).addTo(g.base);
      }
      for (const e of rw.ends) {
        // upright: read at a glance; the ATIS's runways in use marked ARR, DEP or ARR/DEP under the number
        const use = { arr: "ARR", dep: "DEP", both: "ARR/DEP" }[e.use] || "";
        L.marker(at(e.at[0], e.at[1]), { icon: L.divIcon({ className: "", iconSize: [0, 0],
          html: `<div class="rwy-num${use ? " in-use " + e.use : ""}" style="transform:translate(-50%,-50%)">${esc(e.ident)}${use ? `<span class="rwy-use">${use}</span>` : ""}</div>` }),
          interactive: false, keyboard: false }).addTo(g.labels);
      }
    }
    if ((a.holds || []).length) L.polyline(a.holds.map((h) => chain([h.a, h.b])), { ...quiet, color: "#ff4d4d", weight: 3, opacity: 0.95 }).addTo(g.base);
    for (const t of a.taxiway_labels || []) {
      L.marker(at(t.at[0], t.at[1]), { icon: L.divIcon({ className: "", iconSize: [0, 0],
        html: `<div class="twy-label" style="transform:translate(-50%,-50%) rotate(${t.heading - 90}deg)">${esc(t.name)}</div>` }),
        interactive: false, keyboard: false }).addTo(g.labels);
    }
    for (const s of a.gates || []) {
      const cls = s.yours ? "yours" : s.occupied ? "taken" : "free";
      const colour = { yours: COLOURS.yours, taken: COLOURS.parked, free: COLOURS.free }[cls];
      L.circleMarker(at(s.lat, s.lon), { renderer: r, radius: s.yours ? 6 : 3.5, color: s.yours ? "#fff" : "#0b0d0f", weight: s.yours ? 2 : 1,
        fillColor: colour, fillOpacity: 1 }).addTo(g.gates)
        // (Its card when clicked, not pointed at: a ramp full of them flickered cards over everything under the mouse)
        .bindPopup(`${esc(s.word === "gate" ? "Gate" : "Stand")} ${esc(s.label)}${s.yours ? ": yours" : s.occupied ? ": taken" : ""}`,
                   { closeButton: false, autoPan: false, className: "tfc-card" });
      L.marker(at(s.lat, s.lon), { icon: L.divIcon({ className: "", iconSize: [0, 0], html: `<div class="gate-label ${cls}">${esc(s.label)}</div>` }),
        interactive: false, keyboard: false }).addTo(g.gateLabels);
    }
  }

  /** The ATC zones (ui/zones.py's answer) into ``layer``, IFR or VFR. */
  function zones(layer, z, { vfr = false } = {}) {
    const label = (p, text, cls, rank) => L.marker(at(p[0], p[1]), { icon: L.divIcon({ className: "", html: `<div class="zone-label ${cls}" data-rank="${rank}">${esc(text)}</div>`, iconSize: [0, 0] }), interactive: false, keyboard: false }).addTo(layer);
    if (vfr) classes(layer, z);
    for (const c of vfr ? [] : z.centers || []) {
      const on = c.active || c.working;
      L.polygon((c.rings || []).map(ring), { color: "#d9dde2", weight: on ? 2.2 : 1, opacity: c.route ? 0.85 : 0.35, dashArray: c.route ? null : "4 6",
        fill: on, fillColor: "#d9dde2", fillOpacity: 0.04, interactive: false }).addTo(layer);
      if (c.label) label(c.label, c.name, `center ${c.active ? "here" : c.route ? "" : "dim"}`, c.active ? 90 : c.route ? 70 : 10);
    }
    for (const a of vfr ? [] : z.terminals || []) {
      L.polygon((a.rings || []).map(ring), { color: "#2fb67c", weight: a.working ? 2.2 : 1.4, opacity: 0.9, fillColor: "#2fb67c",
        fillOpacity: a.working ? 0.22 : 0.12 }).addTo(layer)
        .bindTooltip(`${esc(a.name)}: ${a.role === "departure" ? "departure works you until you leave this area" : "approach takes you in here"}`);
      if (a.label) label(a.label, a.name, "terminal", a.working ? 88 : 60);
    }
    if (z.final && !vfr) {
      L.polygon(ring(z.final.ring), { color: "#e7b24a", weight: 1.5, dashArray: "5 5", fillColor: "#e7b24a", fillOpacity: 0.1 }).addTo(layer)
        .bindTooltip(`Joining final for ${esc(z.final.approach || "runway " + z.final.runway)}: approach clears the approach here and sends you to tower`);
    }
    if (z.taxi && z.taxi.points && z.taxi.points.length > 1) {  // the route ground gave: to the runway, or in to the gate
      const via = z.taxi.taxiways && z.taxi.taxiways.length ? ` via ${z.taxi.taxiways.join(", ")}` : "";
      const pts = chain(z.taxi.points);  // outlined and glowing, over the taxiways' yellow
      L.polyline(pts, { color: "#04140a", weight: 13, opacity: 0.75, lineCap: "round", lineJoin: "round", interactive: false }).addTo(layer);
      L.polyline(pts, { color: "#3ee07a", weight: 7, opacity: 0.35, lineCap: "round", lineJoin: "round", interactive: false }).addTo(layer);
      L.polyline(pts, { color: "#46f08a", weight: 4, opacity: 1, lineCap: "round", lineJoin: "round" }).addTo(layer)
        .bindTooltip(`Taxi to ${esc(z.taxi.to)}${esc(via)}`, { sticky: true });
      L.polyline(pts, { color: "#eafff1", weight: 1.5, opacity: 0.9, dashArray: "2 12", interactive: false }).addTo(layer);
      L.circleMarker(pts[pts.length - 1], { radius: 6, color: "#46f08a", weight: 3, fillColor: "#04140a", fillOpacity: 1, interactive: false }).addTo(layer);
    }
    if (z.gate && z.gate.lat != null) {
      L.circleMarker(at(z.gate.lat, z.gate.lon), { radius: 6, color: "#fff", weight: 2, fillColor: "#8a6cf0", fillOpacity: 1 }).addTo(layer)
        .bindTooltip(z.gate.sent !== false ? `${esc(z.gate.name)} at ${esc(z.gate.icao)}: where ground sent you`
          : `${esc(z.gate.name)} at ${esc(z.gate.icao)}: your expected gate`, { permanent: true, direction: "right", className: "atc-gate" });
    }
    const KIND = { clearance: ["D", "b-clearance"], ground: ["G", "b-ground"], tower: ["T", "b-tower"], departure: ["A", "b-terminal"], approach: ["A", "b-terminal"] };
    for (const ap of z.airports || []) {
      if (ap.tower_nm && !vfr) L.circle(at(ap.lat, ap.lon), { radius: ap.tower_nm * 1852, color: "#e2574c", weight: 1.3, dashArray: "4 5", fillColor: "#e2574c", fillOpacity: 0.05, interactive: false }).addTo(layer);
      const stations = ap.stations || [];
      const seen = new Set();
      const badges = stations.filter((s) => KIND[s.controller] && !seen.has(KIND[s.controller][0]) && seen.add(KIND[s.controller][0]))
        .map((s) => {
          const all = stations.filter((o) => KIND[o.controller]?.[0] === KIND[s.controller][0]);
          const state = all.some((o) => o.tuned) ? "tuned" : all.some((o) => o.next) ? "next" : "";
          return `<span class="atc-badge ${KIND[s.controller][1]} ${state}">${KIND[s.controller][0]}</span>`;
        }).join("");
      const tip = stations.map((s) => `${esc(s.station)} ${mhz(s.mhz)}${s.tuned ? " ◀ tuned" : s.next ? " ◀ next" : ""}`).join("<br>");
      L.marker(at(ap.lat, ap.lon), { icon: L.divIcon({ className: "", html: `<div class="atc-badges" data-rank="100">${badges}</div>`, iconSize: [0, 0] }) })
        .addTo(layer).bindTooltip(`<b>${esc(ap.icao)}</b> ${esc(ap.name || "")}<br>${tip}`);
    }
  }

  /* The VFR layer: each airport's airspace class, with ceiling over floor on every ring like a sectional. */
  function classes(layer, z) {
    const STYLE = { B: ["b", "#2b6fd8", null, 2.4], C: ["c", "#b23a9e", null, 2.2], D: ["d", "#2b6fd8", "7 5", 1.8],
      CTR: ["d", "#2b6fd8", "7 5", 1.8], ATZ: ["atz", "#b23a9e", "4 4", 1.6] };
    const hundreds = (ft) => (ft ? String(Math.round(ft / 100)) : "SFC");
    const along = (a, nm) => [a.lat - (nm / 60) * Math.SQRT1_2, near(a.lon) + ((nm / 60) * Math.SQRT1_2) / Math.cos((a.lat * Math.PI) / 180)];
    for (const a of z.classes || []) {
      const st = STYLE[a.class];
      (a.rings || []).forEach((r, i) => {
        if (!st) return;
        L.circle(at(a.lat, a.lon), { radius: r.nm * 1852, color: st[1], weight: st[3], dashArray: st[2], fill: i === 0,
          fillColor: st[1], fillOpacity: 0.07, interactive: false }).addTo(layer);
        const inner = i ? a.rings[i - 1].nm : 0;  // the label sits in its band, southeast of the field
        L.marker(along(a, i ? (inner + r.nm) / 2 : r.nm * 0.62), { icon: L.divIcon({ className: "",
          html: `<div class="vfr-alt ${st[0]}"><span>${hundreds(r.ceiling)}</span><i>${hundreds(r.floor)}</i></div>`, iconSize: [0, 0] }),
          interactive: false, keyboard: false }).addTo(layer);
      });
      const color = a.towered ? "#1d5bbf" : "#8e2c7c";
      L.circleMarker(at(a.lat, a.lon), { radius: 5, color, weight: 2, fillColor: "#fff", fillOpacity: 1 }).addTo(layer)
        .bindTooltip(`<b>${esc(a.icao)}</b> ${esc(a.name || "")}<br>${a.label ? `${esc(a.label)}${a.class === "B" || a.class === "C" ? ` (Class ${a.class})` : ""}` : "No tower: uncontrolled"}`);
      L.marker(at(a.lat, a.lon), { icon: L.divIcon({ className: "", html: `<div class="vfr-apt ${a.towered ? "towered" : "other"}">${esc(a.icao)}</div>`, iconSize: [0, 0] }),
        interactive: false, keyboard: false }).addTo(layer);
    }
  }

  /** Who the flight talks to now and next, for the legend. */
  function talk(z) {
    const out = [];
    if (z.tuned) out.push(`<span class="now">▶ ${esc(z.tuned.station)} ${mhz(z.tuned.mhz)}</span>`);
    if (z.next) out.push(`<span class="then">next: ${esc(z.next.station)} ${mhz(z.next.mhz)}</span>`);
    if (!z.tuned && z.center) out.push(`in ${esc(z.center)} airspace`);
    return out.join("<br>");
  }

  /* The path flown, kept as the app keeps it (ui/companion.py): a point every ~200 m in the air and every ~10 m on
     the ground, so the taxi from the gate keeps its turns; one always on lifting off or touching down. Past `keep`
     points it's simplified (Douglas-Peucker): straight legs lose their points, the turns and the taxi keep theirs.
     Dropping every other point instead lost the taxi a few hours into a flight. */
  function track(keep = 3000) {
    return {
      pts: [], ground: false,
      add(lat, lon, ground) {
        ground = !!ground;
        if (nowhere(lat, lon)) return false;  // the sim's menu: no aircraft anywhere yet
        let last = this.pts[this.pts.length - 1];
        if (last && jumped(lat, lon, last)) { this.pts = []; last = undefined; }  // a new flight, or moved: a new path
        if (last) lon = wrapNear(lon, last[1]);  // on across the date line, never back across the world
        if (last && ground === this.ground && Math.abs(last[0] - lat) + Math.abs(last[1] - lon) < (ground ? 0.0001 : 0.002)) return false;
        this.ground = ground;
        this.pts.push([lat, lon]);
        if (this.pts.length > keep) this.pts = simplify(this.pts, keep);
        return true;
      },
      set(points) {
        const joined = [];
        for (const p of points) joined.push([p[0], joined.length ? wrapNear(p[1], joined[joined.length - 1][1]) : p[1]]);
        this.pts = simplify(joined, keep);
      },
      /** Where the aircraft is drawn: its longitude in the same copy of the world as the end of the path. */
      lon(lon) {
        const last = this.pts[this.pts.length - 1];
        return last && !jumped(0, lon, [0, last[1]]) ? wrapNear(lon, last[1]) : lon;
      },
    };
  }
  /* Where the sim puts the aircraft in its menus (0 N, 90 E, below the sea): no position. The path began there, the
     airport's longitude was then taken in the copy of the world nearest 90 E, and the aircraft was drawn a world away
     from San Diego, its own airport on the screen and no aircraft on it. */
  function nowhere(lat, lon) { return Math.abs(lat) < 0.01 && Math.abs(lon - 90) < 0.01; }
  /* Further than an aircraft goes between two readings: the flight loaded somewhere else, or moved in the sim. */
  function jumped(lat, lon, last) {
    return Math.abs(lat - last[0]) > 1 || Math.abs(((lon - last[1] + 540) % 360) - 180) > 2;
  }

  /* Traffic, as the app's Live Map shows it: each aircraft pointing its way, airborne cyan, taxiing amber and parked purple (grey blended into the map, coral looked like an emergency),
     labelled with its callsign, its altitude in hundreds of feet (or GND) and its type, drawn as what it is: an
     airliner, a widebody, a regional or business jet, a turboprop, a light aircraft or a helicopter (a Cessna was
     drawn as an airliner). */
  const SHAPES = {
    jet: "M16 2c1.2 0 2 1.4 2 3v7l11 6v3l-11-3v6l3 2v2.5l-5-1.5-5 1.5V26l3-2v-6L3 21v-3l11-6V5c0-1.6.8-3 2-3z",
    heavy: "M16 .8c1.4 0 2.3 1.6 2.3 3.5v6.9l12.9 7.2v3.3l-12.9-3.6v6.6l3.6 2.4v2.5l-5.9-1.6-5.9 1.6v-2.5l3.6-2.4v-6.6L.8 21.7v-3.3l12.9-7.2V4.3C13.7 2.4 14.6.8 16 .8zM7.6 16.2h2.2v3.6H7.6zM22.2 16.2h2.2v3.6h-2.2zM11.5 14h2v3.2h-2zM18.5 14h2v3.2h-2z",
    regional: "M16 4c.9 0 1.5 1.2 1.5 2.6v7.6l8.5 4.2v2.3l-8.5-2.3v4.4l.9.3v-3.4h2.1v4.1l1.2.4v2.1l-4.4-1.1-.7 1.6h-1.2l-.7-1.6-4.4 1.1v-2.1l1.2-.4v-4.1h2.1v3.4l.9-.3v-4.4L6 20.4v-2.3l8.5-4.2V6.6C14.5 5.2 15.1 4 16 4z",
    turboprop: "M15 3.5c0-.8.4-1.5 1-1.5s1 .7 1 1.5V11h11.5v3H17v9.5h4.5V26h-11v-2.5H15V14H3.5v-3H15zM8.4 8.5h2.2v6.8H8.4zM21.4 8.5h2.2v6.8h-2.2z",
    light: "M15.1 5.2c0-.9.4-1.7.9-1.7s.9.8.9 1.7v6.6h12.4v2.8H16.9v8.2h3.8v2.4h-9.4v-2.4h3.8v-8.2H2.7v-2.8h12.4zM12.6 2.6h6.8v1.2h-6.8z",
    heli: "M16 9.5c2.5 0 4.3 2.4 4.3 5.4s-1.8 5.4-4.3 5.4-4.3-2.4-4.3-5.4 1.8-5.4 4.3-5.4zM15.3 19.5h1.4v8.8h-1.4zM12.8 27.4h6.4v1.4h-6.4zM2.5 14.3h27v1.3h-27zM15.35 1.5h1.3v27h-1.3z",
  };
  const HEAVY = /^(A30|A31[0-7]|A33|A34|A35|A38|B74|B76|B77|B78|MD1|DC10|IL76|A124|C17|C5|KC10|K35R|A400|B52)/;
  const HELI = /^(H\d|EC\d|AS3|AS5|AS6|R22|R44|R66|B06|B40|B41|B42|B43|S76|S92|A10[9]|A119|A1[3-8]9|AW\d|BK17|MI8|UH|CH4|EH10|NH90)/;
  const LIGHT = /^(C1\d\d|C2[0-1][0-79]|C3\d\d|C4\d\d|PA\d|P28|P32|P46|SR2|DA\d|BE3|BE5|M20|TB\d|RV\d|AA5|DV2|GLID|J3|C42|EV97|PC6|TBM|KODI|M600|GA8|PIVI|ULAC)/;
  const TURBOPROP = /^(AT4|AT7|ATR|DH8|DHC|SF34|SB20|E120|B190|BE20|BE30|BE9|BE99|JS3|JS4|SW4|D328|F50|PC12|C208|L410|C130|AN2|AN3|Y12|MA60|BN2|C212|CN35|P180)/;
  const SMALL_JET = /^(CRJ|E1[34]5|E35|E17|E19|E75|E29|F70|F100|B712|C25|C5\d|C56|C68|C700|C750|CL30|CL35|CL60|GLF|GL5|GL7|GLEX|FA\d|F2TH|F900|LJ|E55P|E50P|PC24|HDJT|BE40|H25|SF50)/;
  /** What an aircraft is drawn as, from its ICAO type ("C172", "A359"), else its ADS-B category ("A1" light). */
  function kindOf(type, category) {
    const t = String(type || "").toUpperCase();
    if (t) {
      if (HELI.test(t)) return "heli";
      if (LIGHT.test(t)) return "light";
      if (TURBOPROP.test(t)) return "turboprop";
      if (SMALL_JET.test(t)) return "regional";
      if (HEAVY.test(t) && !/^A31[89]/.test(t)) return "heavy";
      return "jet";
    }
    return { A1: "light", A2: "turboprop", A5: "heavy", A7: "heli" }[String(category || "").toUpperCase()] || "jet";
  }
  /* One colour for each thing an aircraft can be doing, the same on the map and in the legend; a gate's dot is taken in
     a parked aircraft's purple, and yours in the purple of your gate's label. */
  const COLOURS = { own: "#5fd068", air: "#62c7e6", taxi: "#f0b849", parked: "#c46fd8", free: "#eef1f4", yours: "#b892ff" };
  const TAXIING_KT = 2;  // on the ground and moving at least this: taxiing, not parked
  const PLANE = (color, size, kind = "jet") => {
    const outline = kind === "heli" ? 0.8 : 1;
    return `<svg viewBox="0 0 32 32" width="${size}" height="${size}"><path fill="${color}" stroke="#000" stroke-width="${outline}" d="${SHAPES[kind] || SHAPES.jet}"/></svg>`;
  };
  /** The legend's contents: what each colour means, IFR and VFR (the map's data-mode shows one). */
  const LEGEND = `
    <div class="lg-talk"></div>
    <div class="lg-head">Aircraft</div>
    <div class="lg-row"><span class="lg-plane">${PLANE(COLOURS.own, 16)}</span>Your aircraft</div>
    <div class="lg-row"><span class="lg-plane">${PLANE(COLOURS.air, 16)}</span>In the air</div>
    <div class="lg-row"><span class="lg-plane">${PLANE(COLOURS.taxi, 16)}</span>Taxiing</div>
    <div class="lg-row"><span class="lg-plane">${PLANE(COLOURS.parked, 16)}</span>Parked</div>
    <div class="lg-row lg-muted">Its shape shows its size</div>
    <div class="lg-head">Gates</div>
    <div class="lg-row lg-gates"><span><span class="sw-gate" style="background:${COLOURS.yours}"></span>Your gate</span>
      <span><span class="sw-gate" style="background:${COLOURS.free}"></span>Free</span>
      <span><span class="sw-gate" style="background:${COLOURS.parked}"></span>Taken</span></div>
    <div class="lg-head">Airspace and routes</div>
    <div class="lg-ifr">
      <div class="lg-row"><span class="sw sw-center"></span>Centre: enroute, handed over at its boundary</div>
      <div class="lg-row"><span class="sw sw-terminal"></span>Departure / Approach area</div>
      <div class="lg-row"><span class="sw sw-final"></span>Joining final: cleared, then to Tower</div>
      <div class="lg-row"><span class="sw sw-taxi"></span>Taxi route ground gave</div>
      <div class="lg-row"><span class="sw sw-tower"></span>Tower's control zone</div>
      <div class="lg-row"><span class="sw sw-route"></span>Flight plan route</div>
      <div class="lg-row"><span class="sw sw-hold"></span>Hold ATC gave, and route amendments</div>
    </div>
    <div class="lg-row lg-wx"><span class="sw sw-sigmet"></span>SIGMET / AIRMET (red: thunderstorms)</div>
    <div class="lg-row lg-wx"><span class="sw sw-tfr"></span>TFR, restricted or danger area</div>
    <div class="lg-row"><span class="sw sw-twy-closed"></span>Taxiway closed (the ATIS's notices)</div>
    <div class="lg-vfr">
      <div class="lg-row"><span class="sw sw-b"></span>Class B: needs "cleared into the Class Bravo"</div>
      <div class="lg-row"><span class="sw sw-c"></span>Class C: talk to approach before entering</div>
      <div class="lg-row"><span class="sw sw-d"></span>Class D / control zone: call the tower first</div>
      <div class="lg-row"><span class="sw sw-atz"></span>Traffic zone (ATZ)</div>
      <div class="lg-row lg-muted">Labels: ceiling / floor in hundreds of feet MSL (SFC = surface)</div>
    </div>
    <div class="lg-row lg-badges"><span><span class="atc-badge b-clearance">D</span>Clearance</span>
      <span><span class="atc-badge b-ground">G</span>Ground</span> <span><span class="atc-badge b-tower">T</span>Tower</span>
      <span><span class="atc-badge b-terminal">A</span>Dep/App</span></div>
    <div class="lg-src lg-ifr">Airspace: VATSpy &amp; SimAware TRACON projects, CC BY-SA 4.0</div>
    <div class="lg-src lg-vfr">Airspace classes are simplified (typical sizes), not for real navigation</div>`;
  function trafficIcon(t, zoom = 12) {
    if (t.vehicle) {  // a ground vehicle LocalTC drives (an ops car, a tug): a small box, its name beside it close in
      const name = zoom >= 16 ? `<div class="tfc-label small" data-rank="15" style="margin-left:8px;margin-top:-12px">${esc(t.callsign || "")}</div>` : "";
      return L.divIcon({ className: "", html: `<div style="transform:rotate(${Number(t.hdg) || 0}deg);width:8px;height:12px;border-radius:2px;background:#f2b134;border:1px solid #1d1d1d"></div>${name}`,
        iconSize: [8, 12], iconAnchor: [4, 6] });
    }
    const moving = (Number(t.gs) || 0) >= TAXIING_KT;
    const color = !t.ground ? COLOURS.air : moving ? COLOURS.taxi : COLOURS.parked;
    const kind = kindOf(t.type, t.category);
    const size = { heavy: 24, light: 16, heli: 16, regional: 18, turboprop: 18 }[kind] || 20;
    // Its label by how close in the map is (a hub's gates were a heap of names, one on another): in the air, the
    // callsign, then its level and type closer in; on the ground no level ("GND" read as a frequency), the parked
    // ones only close in. Ranked for ``declutter``: one that would sit on another's is hidden, never the aircraft.
    const cs = esc(t.callsign || ""), type = esc(t.type || "");
    let text = "", rank = 0;
    if (!t.ground && zoom >= 6) {
      text = zoom >= 9 ? `${cs}<br>${Math.round((t.alt || 0) / 100).toString().padStart(3, "0")} ${type}` : cs;
      rank = 72;
    } else if (t.ground && moving && zoom >= 13) {
      text = zoom >= 16 && type ? `${cs}<br>${type}` : cs;
      rank = 62;
    } else if (t.ground && zoom >= 15) {
      text = zoom >= 17 && type ? `${cs}<br>${type}` : cs;
      rank = 25;
    }
    const label = text && cs ? `<div class="tfc-label${zoom < 14 ? " small" : ""}" data-rank="${rank}" style="margin-left:${size - 2}px;margin-top:-${size - 2}px">${text}</div>` : "";
    return L.divIcon({ className: "", html: `<div style="transform:rotate(${Number(t.hdg) || 0}deg);width:${size}px;height:${size}px">${PLANE(color, size, kind)}</div>${label}`,
      iconSize: [size, size], iconAnchor: [size / 2, size / 2] });
  }
  /* What an aircraft is doing, as the sim's own AI says (its "doing", runway and stand): one line of its card. */
  function doingLine(t) {
    const r = esc(t.runway || ""), s = esc(t.stand || "");
    switch (t.doing) {
      case "parked": return s ? `At ${s}` : "Parked";
      case "pushing": return "Pushing back";
      case "taxi_out": return r ? `Taxiing to runway ${r}` : "Taxiing out";
      case "lining_up": return r ? `Lining up on runway ${r}` : "Lining up";
      case "takeoff": return r ? `Taking off from runway ${r}` : "Taking off";
      case "enroute": return "En route";
      case "landing": return r ? `Landing on runway ${r}` : "Landing";
      case "rollout": return r ? `Landed on runway ${r}` : "Landed";
      case "taxi_in": return s ? `Taxiing in to ${s}` : "Taxiing in";
      case "postflight": return s ? `At ${s}` : "Parked";
      default: return "";
    }
  }
  /** The card shown when an aircraft is clicked: who it is, its type, where it's flying from and to, what it's
      doing, how high and fast, and its squawk. */
  function trafficCard(t) {
    const lines = [`<b>${esc(t.callsign || "")}</b>${t.heavy ? " heavy" : ""}${t.airline ? ` · ${esc(t.airline)}` : ""}`];
    if (t.type) lines.push(esc(t.type));
    if (t.from || t.to) lines.push(`${esc(t.from || "?")} → ${esc(t.to || "?")}`);
    const doing = doingLine(t);
    if (doing) lines.push(doing);
    if (t.departs_min) lines.push(`Leaves in ${t.departs_min} min`);
    lines.push(t.ground ? `${Math.round(t.gs || 0)} kt` : `${Math.round(t.alt || 0)} ft · ${Math.round(t.gs || 0)} kt`);
    if (t.squawk) lines.push(`Squawk ${esc(String(t.squawk))}`);
    // Whose it is (LocalTC's own, flying a real flight, or the sim's), and the model it's drawn with: an FSLTL model's
    // title says so.
    if (t.source) lines.push(t.source === "localtc" ? "LocalTC traffic" : "MSFS traffic");
    if (t.model) lines.push(`<span class="tfc-model">${esc(t.model)}</span>`);
    return lines.join("<br>");
  }
  /** The traffic ``list`` on ``map``, its markers kept in ``markers`` (a Map by id) from one update to the next. */
  function traffic(map, markers, list) {
    const seen = new Set(), zoom = map.getZoom();
    for (const t of list || []) {
      if (t.lat == null || t.lon == null) continue;
      seen.add(t.id);
      const pos = at(t.lat, t.lon), m = markers.get(t.id);
      const card = t.vehicle ? "" : trafficCard(t);
      if (m) {
        m.setLatLng(pos); m.setIcon(trafficIcon(t, zoom));
        if (card && m._card !== card) { m.setPopupContent(card); m._card = card; }
      } else {
        // (Clicked, its card, kept up to date while it's open; a vehicle has none and isn't in the way of the map)
        const made = L.marker(pos, { icon: trafficIcon(t, zoom), interactive: !!card }).addTo(map);
        if (card) {
          made.bindPopup(card, { offset: [0, -6], closeButton: false, autoPan: false, className: "tfc-card" });
          made._card = card;
        }
        markers.set(t.id, made);
      }
    }
    for (const [id, m] of markers) if (!seen.has(id)) { m.remove(); markers.delete(id); }
  }
  function simplify(path, keep) {
    let out = path;
    for (let tol = 0.00003; out.length > keep * 0.75 && out.length > 2; tol *= 2) out = douglasPeucker(out, tol);
    return out;
  }
  function douglasPeucker(path, tolerance) {
    const keep = path.map(() => false);
    keep[0] = keep[path.length - 1] = true;
    const stack = [[0, path.length - 1]];
    while (stack.length) {
      const [a, b] = stack.pop();
      if (b <= a + 1) continue;
      const k = Math.cos((path[a][0] * Math.PI) / 180);
      const ax = path[a][1] * k, ay = path[a][0], dx = path[b][1] * k - ax, dy = path[b][0] - ay, len2 = dx * dx + dy * dy;
      let worst = -1, at = a;
      for (let i = a + 1; i < b; i++) {
        const px = path[i][1] * k - ax, py = path[i][0] - ay;
        const u = len2 === 0 ? 0 : Math.max(0, Math.min(1, (px * dx + py * dy) / len2));
        const d = Math.hypot(px - u * dx, py - u * dy);
        if (d > worst) { worst = d; at = i; }
      }
      if (worst > tolerance) { keep[at] = true; stack.push([a, at], [at, b]); }
    }
    return path.filter((_, i) => keep[i]);
  }

  /* Real-world hazards around the flight (localtc.ops: GET ops/around): SIGMETs and AIRMETs by hazard, TFRs and
     restricted, prohibited and danger areas, each with its levels and its source in the tooltip. */
  const HAZARD = { TS: "#e2574c", CONVECTIVE: "#e2574c", TC: "#e2574c", TURB: "#e7a33e", ICE: "#5aa9e6", VA: "#b07ae0",
    MTW: "#e7a33e", IFR: "#9aa3ad", "MTN OBSCN": "#9aa3ad" };
  const AREA = { tfr: ["#ff4d6d", "TFR"], restricted: ["#d65db1", "Restricted"], prohibited: ["#ff2e2e", "Prohibited"],
    danger: ["#ff9f1c", "Danger area"] };
  const utc = (t) => new Date(t * 1000).toISOString().replace("T", " ").slice(5, 16) + "Z";
  /** When an area is in force: "active until ...", or "from ... (not yet)" when it starts later. */
  const when = (start, end) => {
    const now = Date.now() / 1000;
    if (start && start > now) return `<br><b>Not yet active</b>: from ${utc(start)}${end ? ` to ${utc(end)}` : ""}`;
    return end ? `<br>Active until ${utc(end)}` : "";
  };
  const levels = (lo, hi) => `${lo ? `${Math.round(lo / 100) * 100} ft` : "SFC"} – ${hi ? (hi >= 18000 ? `FL${Math.round(hi / 100)}` : `${hi} ft`) : "unl"}`;
  function hazards(layer, h) {
    for (const s of (h && h.sigmets) || []) {
      const c = HAZARD[String(s.hazard || "").toUpperCase()] || "#e9d38a";
      L.polygon(ring(s.polygon || []), { color: c, weight: 1.6, dashArray: s.kind === "airmet" ? "3 5" : null, fillColor: c,
        fillOpacity: s.kind === "airmet" ? 0.06 : 0.14 }).addTo(layer)
        .bindTooltip(`<b>${esc(String(s.kind || "").toUpperCase())} ${esc(s.hazard)}</b> ${esc(s.fir || "")}<br>${levels(s.base_ft, s.top_ft)}`
          + `<br><span class="muted">${s.valid_to ? `until ${new Date(s.valid_to * 1000).toISOString().slice(11, 16)}Z · ` : ""}aviationweather.gov</span>`, { sticky: true });
    }
    for (const a of (h && h.areas) || []) {
      const [c, what] = AREA[a.kind] || ["#d65db1", a.kind];
      L.polygon(ring(a.polygon || []), { color: c, weight: 1.8, dashArray: a.kind === "tfr" ? "6 4" : null, fillColor: c, fillOpacity: 0.1 })
        .addTo(layer).bindTooltip(`<b>${esc(what)}</b> ${esc(a.name || "")}<br>${levels(a.floor_ft, a.ceiling_ft)}${when(a.start, a.end)}<br><span class="muted">${esc(a.source || "")}</span>`, { sticky: true });
    }
  }

  /** The EFB's hazards list (the app's, relayed: {kind, hazard, name, floor_ft, ceiling_ft, polygon}) as ``hazards``
      takes it. */
  function hazardsFromEfb(list) {
    const sigmets = [], areas = [];
    for (const h of list || []) {
      if (h.kind === "sigmet" || h.kind === "airmet") sigmets.push({ ...h, base_ft: h.floor_ft, top_ft: h.ceiling_ft, fir: h.name });
      else areas.push({ ...h, source: h.kind === "tfr" ? "FAA TFR" : "openAIP" });
    }
    return { sigmets, areas };
  }

  /* What ATC is working the flight to (the engine's AtcOperations): the hold's racetrack with its fix, place and EFC,
     and each route amendment (a shortcut, vectors around an area, a deviation) as a line. */
  function operations(layer, ops) {
    if (!ops) return;
    const h = ops.hold;
    if (h && h.racetrack && ["cleared", "entering", "holding", "leaving"].includes(h.state)) {
      L.polyline(chain(h.racetrack), { color: "#4fd1c5", weight: 2.5, opacity: 0.95 }).addTo(layer)
        .bindTooltip(`<b>Hold at ${esc(h.fix)}</b>: inbound ${String(h.inbound).padStart(3, "0")}°, ${esc(h.turn)} turns, ${Number(h.altitude_ft).toLocaleString()} ft`
          + `<br>${h.reason === "arrival traffic" ? `number ${h.position}, ` : ""}${esc(h.reason)}${h.efc ? `, EFC ${esc(h.efc)}Z` : ""} · entry: ${esc(h.entry)}`, { sticky: true });
      L.marker(at(h.lat, h.lon), { icon: L.divIcon({ className: "", html: `<div class="zone-label hold" data-rank="95">HOLD ${esc(h.fix)}${h.efc ? ` · EFC ${esc(h.efc)}` : ""}</div>`, iconSize: [0, 0] }),
        interactive: false, keyboard: false }).addTo(layer);
    }
    for (const a of ops.routing || []) {
      if (a.state !== "active" || !a.line || a.line.length < 2) continue;
      const style = { shortcut: ["#e978d6", "6 6"], reroute: ["#ff9f1c", "8 5"], deviation: ["#e2574c", "2 6"] }[a.kind] || ["#e9d38a", "4 4"];
      L.polyline(chain(a.line), { color: style[0], weight: 2.4, dashArray: style[1] }).addTo(layer)
        .bindTooltip(`${a.kind === "shortcut" ? "Direct" : a.kind === "reroute" ? "Vectors around" : "Deviation"} ${esc(a.fix || "")}: ${esc(a.reason || "")}`, { sticky: true });
    }
  }

  /* The flight's airports' NOTAMs (the EFB's briefings): a badge on each airport with how many are in force and how
     many ATC works to, the list in its tooltip (ATC's first), and each runway a NOTAM closes drawn red over it.
     ``airports``: the zones' airports ({icao, lat, lon, runways}). */
  function notams(layer, briefings, airports) {
    for (const a of airports || []) {
      const items = ((briefings || {})[a.icao]?.notams?.items || []).filter((n) => n.in_force !== false);
      if (!items.length || a.lat == null) continue;
      const atc = items.filter((n) => (n.works_to || []).length);
      const closed = new Set();
      for (const n of atc) for (const [kind, subject] of n.works_to || []) if (kind === "runway_closed") closed.add(String(subject).replace(/\s/g, ""));
      for (const r of a.runways || []) {
        const name = String(r.name || "").replace(/\s/g, "");
        if (r.lat == null || !r.length_m || ![...closed].some((c) => c === name || name.split("/").includes(c) || c.split("/").some((e) => name.split("/").includes(e)))) continue;
        const half = r.length_m / 2, h = (r.heading_true * Math.PI) / 180, k = Math.cos((r.lat * Math.PI) / 180);
        const dLat = (half * Math.cos(h)) / 111320, dLon = (half * Math.sin(h)) / (111320 * k), shift = near(r.lon) - r.lon;
        L.polyline([[r.lat - dLat, r.lon - dLon + shift], [r.lat + dLat, r.lon + dLon + shift]], { color: "#ff3b30", weight: 6, opacity: 0.9, dashArray: "10 6" })
          .addTo(layer).bindTooltip(`${esc(a.icao)} runway ${esc(r.name)} closed (NOTAM)`);
      }
      const list = [...atc, ...items.filter((n) => !(n.works_to || []).length)].slice(0, 12)
        .map((n) => `<div class="notam-tip${(n.works_to || []).length ? " atc" : ""}"><b>${esc(n.id || "")}</b> ${esc(String(n.text || "").slice(0, 160))}</div>`).join("");
      L.marker(at(a.lat, a.lon), { icon: L.divIcon({ className: "", iconSize: [0, 0],
        html: `<div class="notam-badge${atc.length ? " atc" : ""}" data-rank="80">NOTAM ${items.length}${atc.length ? ` · ${atc.length} ATC` : ""}</div>` }) })
        .addTo(layer).bindTooltip(`<b>${esc(a.icao)} NOTAMs</b> (FAA)${list}${items.length > 12 ? `<div class="muted">and ${items.length - 12} more in the EFB</div>` : ""}`, { className: "notam-tooltip" });
    }
  }

  /* Labels that would sit on one another (Europe zoomed out: every centre's name and every airport's code in a heap).
     Each label drawn here carries a rank (``data-rank``): the controllers' badges, yours and the route's first, the
     other centres last. The higher ones are kept, a lower one that would touch them hidden until zoomed in. Panning
     moves them all together and changes nothing; run it again after a zoom or a redraw. Zoomed far out they're kept
     further apart (``zoom``), so a continent reads at a glance. */
  function declutter(container, zoom = 10) {
    if (!container) return;
    const items = [];
    for (const el of container.querySelectorAll("[data-rank]")) {
      // (A traffic label goes on its own: the aircraft stays drawn, whatever its name would have sat on.)
      const marker = el.classList.contains("tfc-label") ? el : el.closest(".leaflet-marker-icon") || el;
      let box = null;
      for (const part of [marker, ...marker.querySelectorAll("*")]) {
        const r = part.getBoundingClientRect();
        if (!r.width || !r.height) continue;
        box = box ? [Math.min(box[0], r.left), Math.min(box[1], r.top), Math.max(box[2], r.right), Math.max(box[3], r.bottom)]
          : [r.left, r.top, r.right, r.bottom];
      }
      items.push({ marker, box, rank: Number(el.dataset.rank) || 0 });
    }
    items.sort((a, b) => b.rank - a.rank);
    const placed = [], gap = zoom <= 5 ? 12 : zoom <= 7 ? 7 : 3;
    for (const it of items) {
      const b = it.box;
      const clear = !b || !placed.some((p) => b[0] < p[2] + gap && b[2] + gap > p[0] && b[1] < p[3] + gap && b[3] + gap > p[1]);
      it.marker.style.visibility = clear ? "" : "hidden";
      if (clear && b) placed.push(b);
    }
  }

  return { esc, route, straight, runways, ground, zones, talk, track, traffic, hazards, hazardsFromEfb, operations, notams, declutter, PLANE, COLOURS, kindOf, shape: (kind) => SHAPES[kind] || SHAPES.jet, LEGEND,
    setRef(lon) { ref = lon; }, get ref() { return ref; } };
})();
