import { describe, expect, it, vi } from "vitest";
import { MAX_VIEWERS, REPLACED, cleanStatus, pushFor } from "../src/live";
import { env, evictDurableObject } from "cloudflare:test";
import worker from "../src/index";
import { API, bearer, call, data, signIn } from "./helpers";

const cruise = {
  active: true, callsign: "FFT2084", origin: "KSAN", destination: "KPHX", phase: "CRUISE",
  tuned: { station: "Los Angeles Center", mhz: 132.15 }, next: null, last_atc: { station: "Los Angeles Center", text: "Frontier 2084, roger." },
};

describe("the companion's live view", () => {
  it("shows what the desktop app sent last", async () => {
    const { token } = await signIn();
    expect((await data(await call("GET", "/v1/live", undefined, bearer(token)))).active).toBe(false);
    expect((await call("PUT", "/v1/live", cruise, bearer(token))).status).toBe(200);
    const now = await data(await call("GET", "/v1/live", undefined, bearer(token)));
    expect(now.phase).toBe("CRUISE");
    expect(now.tuned.station).toBe("Los Angeles Center");
  });

  it("keeps no position, even if one is sent", () => {
    const s = cleanStatus({ ...cruise, lat: 33.1, lon: -115.2, alt_msl_ft: 36000 });
    expect(s).not.toHaveProperty("lat");
    expect(s).not.toHaveProperty("alt_msl_ft");
  });

  it("passes the flight rules on, as IFR or VFR only", () => {
    expect(cleanStatus({ ...cruise, rules: "VFR" }).rules).toBe("VFR");
    expect(cleanStatus({ ...cruise, rules: "<script>" }).rules).toBe("IFR");
    expect(cleanStatus(cruise)).not.toHaveProperty("rules");
  });

  it("notifies on a handoff and when the flight ends, not on every update", () => {
    const handoff = { ...cruise, next: { station: "Albuquerque Center", mhz: 133.65 } };
    expect(pushFor(cruise, handoff)?.title).toBe("Contact Albuquerque Center");
    expect(pushFor(handoff, { ...handoff, phase: "CRUISE" })).toBeNull();
    expect(pushFor(cruise, { active: false })?.title).toBe("Flight ended");
  });

  it("is only the account's own", async () => {
    const a = await signIn();
    const b = await signIn();
    await call("PUT", "/v1/live", cruise, bearer(a.token));
    expect((await data(await call("GET", "/v1/live", undefined, bearer(b.token)))).active).toBe(false);
  });

  it("registers an iPhone for notifications", async () => {
    const { token } = await signIn();
    expect((await call("POST", "/v1/push-tokens", { token: "ab".repeat(32) }, bearer(token))).status).toBe(200);
    expect((await call("POST", "/v1/push-tokens", { token: "not hex" }, bearer(token))).status).toBe(400);
  });
});

describe("the relay's map and radio log", () => {
  const own = { t: 12.5, lat: 33.1, lon: -115.2, alt: 36000, hdg: 88, gs: 450, vs: 0, ground: false, secret: "x" };
  const traffic = [{ id: 7, callsign: "SWA118", type: "B738", lat: 33.2, lon: -115.0, alt: 35000, hdg: 270, gs: 440, ground: false, owner: "x" }];

  it("reports how many phones watch, and passes frames to them", async () => {
    const { token } = await signIn();
    expect((await data(await call("PUT", "/v1/live", cruise, bearer(token)))).watchers).toBe(0);
    const ws = await call("GET", "/v1/live/ws", undefined, { ...bearer(token), Upgrade: "websocket" });
    expect(ws.status).toBe(101);
    const socket = ws.webSocket!;
    const got: any[] = [];
    socket.accept();
    socket.addEventListener("message", (e) => got.push(JSON.parse(e.data as string)));
    expect((await data(await call("PUT", "/v1/live/frame", { own, traffic }, bearer(token)))).watchers).toBe(1);
    await call("POST", "/v1/live/radio", { lines: [{ kind: "atc", t: 1, station: "Albuquerque Center", mhz: 133.65, text: "Frontier 2084, roger.", extra: 1 }] }, bearer(token));
    await call("POST", "/v1/live/alert", { kind: "handoff", title: "Albuquerque Center", body: "contact Phoenix Approach 119.2" }, bearer(token));
    await new Promise((r) => setTimeout(r, 300));
    expect(got.map((m) => m.type)).toEqual(["hello", "own", "traffic", "radio", "alert"]);
    expect(got[1].data).not.toHaveProperty("secret");
    expect(got[2].data[0]).not.toHaveProperty("owner");
    expect(got[3].data).not.toHaveProperty("extra");
    socket.close();
  });

  it("hands a tracker opened mid-flight the path flown so far", async () => {
    const { token } = await signIn();
    await call("PUT", "/v1/live", cruise, bearer(token));
    const open = async () => {
      const ws = await call("GET", "/v1/live/ws", undefined, { ...bearer(token), Upgrade: "websocket" });
      const socket = ws.webSocket!;
      const got: any[] = [];
      socket.accept();
      socket.addEventListener("message", (e) => got.push(JSON.parse(e.data as string)));
      return { socket, got };
    };
    const first = await open();
    const trail = [[33.0, -117.0], [33.1, -116.9], ["x", 1], [95, 0], [33.2, -116.8]];
    await call("PUT", "/v1/live/frame", { trail }, bearer(token));
    await call("PUT", "/v1/live/frame", { own: { ...own, lat: 33.3, lon: -116.7 } }, bearer(token));
    await new Promise((r) => setTimeout(r, 300));
    expect(first.got.find((m) => m.type === "trail").data).toEqual([[33.0, -117.0], [33.1, -116.9], [33.2, -116.8]]);
    const second = await open();  // a second viewer: the path, and the positions passed on since
    await new Promise((r) => setTimeout(r, 300));
    expect(second.got[0].data.trail).toEqual([[33.0, -117.0], [33.1, -116.9], [33.2, -116.8], [33.3, -116.7]]);
    await call("PUT", "/v1/live", { active: false }, bearer(token));
    const third = await open();
    await new Promise((r) => setTimeout(r, 300));
    expect(third.got[0].data.trail).toEqual([]);  // the flight is over: gone
    for (const v of [first, second, third]) v.socket.close();
  });

  it("passes the flight's airports on, whitelisted", async () => {
    const { token } = await signIn();
    const ws = await call("GET", "/v1/live/ws", undefined, { ...bearer(token), Upgrade: "websocket" });
    const socket = ws.webSocket!;
    const got: any[] = [];
    socket.accept();
    socket.addEventListener("message", (e) => got.push(JSON.parse(e.data as string)));
    const airports = [{ icao: "KPHX", name: "Phoenix Sky Harbor", role: "arrival", lat: 33.43, lon: -112.01, elev_ft: 1135, atis: "D",
      owner: "x", frequencies: [{ label: "TWR", kind: "tower", mhz: 118.7, name: "Phoenix Tower", secret: 1 }],
      runways: [{ name: "08/26", length_ft: 11489, heading_mag: 76, ils: ["26 (IPHX)"], lat: 1 }] }];
    expect((await call("PUT", "/v1/live/airports", { airports }, bearer(token))).status).toBe(200);
    await new Promise((r) => setTimeout(r, 300));
    const sent = got.find((m) => m.type === "airports").data[0];
    expect(sent).not.toHaveProperty("owner");
    expect(sent.frequencies[0]).toEqual({ label: "TWR", kind: "tower", mhz: 118.7, name: "Phoenix Tower" });
    expect(sent.runways[0]).toEqual({ name: "08/26", length_ft: 11489, heading_mag: 76, ils: ["26 (IPHX)"] });
    socket.close();
  });

  it("passes the route and the ATC zones on, field by field, and forgets them with the flight", async () => {
    const { token } = await signIn();
    await call("PUT", "/v1/live", { active: true, callsign: "DAL290" }, bearer(token));
    const open = async () => {
      const ws = await call("GET", "/v1/live/ws", undefined, { ...bearer(token), Upgrade: "websocket" });
      const socket = ws.webSocket!;
      const got: any[] = [];
      socket.accept();
      socket.addEventListener("message", (e) => got.push(JSON.parse(e.data as string)));
      return { socket, got };
    };
    const first = await open();
    const route = { origin: "KLAX", destination: "LFPG", fixes: [{ ident: "DOTSS", lat: 33.9, lon: -118.4, kind: "wpt", x: 1 }, { ident: "BAD" }] };
    const zones = {
      rules: "IFR", center: "Los Angeles Center", tuned: { station: "SoCal Departure", controller: "departure", mhz: 124.3, extra: 1 },
      centers: [{ id: "KZLA", name: "Los Angeles Center", kind: "center", label: [34, -117], rings: [[[33, -118], [35, -118], ["x", 0], [35, -116]]], active: true, route: true, working: false, secret: 1 }],
      terminals: [], final: null, taxi: { icao: "KLAX", to: "runway 25R", points: [[33.94, -118.4], [33.95, -118.41]], taxiways: ["B", "AA", 7] },
      gate: null, airports: [{ icao: "KLAX", lat: 33.94, lon: -118.4, role: "departure", tower_nm: 5,
        stations: [{ controller: "tower", station: "Los Angeles Tower", mhz: 133.9, tuned: true, next: "yes" }],
        runways: [{ name: "07L/25R", lat: 33.93, lon: -118.4, heading_true: 83, length_m: 3300 }] }],
      classes: [{ icao: "KLAX", class: "B", towered: true, lat: 33.94, lon: -118.4, rings: [{ nm: 10, floor: 0, ceiling: 10000 }] }],
    };
    expect((await call("PUT", "/v1/live/map", { route, zones }, bearer(token))).status).toBe(200);
    await new Promise((r) => setTimeout(r, 300));
    expect(first.got.find((m) => m.type === "route").data.fixes).toEqual([{ ident: "DOTSS", lat: 33.9, lon: -118.4, kind: "wpt" }]);
    const sent = first.got.find((m) => m.type === "zones").data;
    expect(sent.centers[0]).not.toHaveProperty("secret");
    expect(sent.centers[0].rings[0]).toEqual([[33, -118], [35, -118], [35, -116]]);
    expect(sent.tuned).toEqual({ station: "SoCal Departure", controller: "departure", mhz: 124.3 });
    expect(sent.taxi.taxiways).toEqual(["B", "AA"]);
    expect(sent.airports[0].stations[0]).toMatchObject({ tuned: true, next: false });
    const second = await open();  // opened later: the hello has them
    await new Promise((r) => setTimeout(r, 300));
    expect(second.got[0].data.route.destination).toBe("LFPG");
    expect(second.got[0].data.zones.classes[0].rings[0]).toEqual({ nm: 10, floor: 0, ceiling: 10000 });
    await call("PUT", "/v1/live/map", { zones: null }, bearer(token));  // the flight's zones gone, its route kept
    await call("PUT", "/v1/live", { active: false }, bearer(token));
    const third = await open();
    await new Promise((r) => setTimeout(r, 300));
    expect(third.got[0].data.route).toBeNull();
    expect(third.got[0].data.zones).toBeNull();
    for (const v of [first, second, third]) v.socket.close();
  });

  it("lets the website's tracker open the socket with its cookie, from its own pages only", async () => {
    const { res } = await signIn(undefined, "web");
    const cookie = res.headers.get("Set-Cookie")!.split(";")[0];
    const fromSite = await call("GET", "/v1/live/ws", undefined, { Cookie: cookie, Origin: "https://localtc.test", Upgrade: "websocket" });
    expect(fromSite.status).toBe(101);
    fromSite.webSocket!.accept();
    fromSite.webSocket!.close();
    const elsewhere = await call("GET", "/v1/live/ws", undefined, { Cookie: cookie, Origin: "https://evil.example", Upgrade: "websocket" });
    expect(elsewhere.status).toBe(403);
  });

  it("keeps position, traffic and radio in memory only", async () => {
    const { env, runInDurableObject } = await import("cloudflare:test");
    const { token } = await signIn();
    await call("PUT", "/v1/live", cruise, bearer(token));
    await call("PUT", "/v1/live/frame", { own, traffic }, bearer(token));
    await call("POST", "/v1/live/radio", { lines: [{ kind: "atc", text: "roger" }] }, bearer(token));
    const ids = await env.DB.prepare("SELECT user_id FROM sessions").all<{ user_id: string }>();
    for (const { user_id } of ids.results) {
      const stub = env.LIVE.get(env.LIVE.idFromName(user_id));
      await runInDurableObject(stub, async (_instance, state) => {
        const keys = [...(await state.storage.list()).keys()];
        expect(keys.every((k) => k === "status" || k === "connect")).toBe(true);
      });
    }
  });

  it("hands the phone the PC's local address and key, private addresses only", async () => {
    const a = await signIn();
    const b = await signIn();
    const key = "k".repeat(43);
    await call("PUT", "/v1/live/connect", { lan: ["http://192.168.1.20:47800", "http://8.8.8.8:47800", "http://10.0.0.5:47800"], key }, bearer(a.token));
    expect(await data(await call("GET", "/v1/live/connect", undefined, bearer(a.token)))).toEqual({ lan: ["http://192.168.1.20:47800", "http://10.0.0.5:47800"], key });
    expect((await data(await call("GET", "/v1/live/connect", undefined, bearer(b.token)))).key).toBeNull();
    expect((await call("PUT", "/v1/live/connect", { lan: [], key: "short" }, bearer(a.token))).status).toBe(400);
  });

  it("refuses alerts it doesn't know", async () => {
    const { token } = await signIn();
    expect((await call("POST", "/v1/live/alert", { kind: "spam", title: "x", body: "y" }, bearer(token))).status).toBe(400);
  });
});

describe("radio calls from the phone and the website", () => {
  it("waits for the desktop and goes to it once, with its next update", async () => {
    const { token } = await signIn();
    await call("PUT", "/v1/live", cruise, bearer(token));
    expect((await call("POST", "/v1/live/say", { text: "  Los Angeles Center,\n FFT2084 request higher " }, bearer(token))).status).toBe(200);
    const answer = await data(await call("PUT", "/v1/live/frame", { own: { lat: 33.1, lon: -115.2 } }, bearer(token)));
    expect(answer.calls.map((c: { text: string }) => c.text)).toEqual(["Los Angeles Center, FFT2084 request higher"]);
    expect((await data(await call("GET", "/v1/live/calls", undefined, bearer(token)))).calls).toEqual([]);
  });

  it("goes to the copilot on the intercom when it's on, and says who it's for", async () => {
    const { token } = await signIn();
    await call("PUT", "/v1/live", cruise, bearer(token));
    expect((await call("POST", "/v1/live/say", { text: "gear down", to: "crew" }, bearer(token))).status).toBe(409);  // no copilot
    await call("PUT", "/v1/live", { ...cruise, crew: true }, bearer(token));
    expect((await call("POST", "/v1/live/say", { text: "gear down", to: "crew" }, bearer(token))).status).toBe(200);
    expect((await call("POST", "/v1/live/say", { text: "radio check", to: "anything" }, bearer(token))).status).toBe(200);
    expect((await call("POST", "/v1/live/say", { text: "Ground, radio check", to: "com2" }, bearer(token))).status).toBe(200);
    const answer = await data(await call("GET", "/v1/live/calls", undefined, bearer(token)));
    expect(answer.calls.map((c: { text: string; to: string }) => [c.text, c.to])).toEqual(
      [["gear down", "crew"], ["radio check", "atc"], ["Ground, radio check", "com2"]]);
  });

  it("takes the phone's EFB commands for the desktop, only the ones it knows", async () => {
    const { token } = await signIn();
    await call("PUT", "/v1/live", cruise, bearer(token));
    const ground = { action: "ground", do: "request", service: "Catering" };
    expect((await call("POST", "/v1/live/say", { to: "efb", command: ground }, bearer(token))).status).toBe(200);
    const gate = { action: "gate", gate: "B25" };
    expect((await call("POST", "/v1/live/say", { to: "efb", command: gate }, bearer(token))).status).toBe(200);
    expect((await call("POST", "/v1/live/say", { to: "efb", command: { action: "shutdown" } }, bearer(token))).status).toBe(400);
    expect((await call("POST", "/v1/live/say", { to: "efb", command: { action: "scratchpad", text: "x".repeat(3000) } },
      bearer(token))).status).toBe(413);
    const answer = await data(await call("GET", "/v1/live/calls", undefined, bearer(token)));
    expect(answer.calls.map((c: { text: string; to: string }) => [JSON.parse(c.text), c.to])).toEqual([[ground, "efb"], [gate, "efb"]]);
  });

  it("passes the EFB on with the map, its own parts only, and forgets it", async () => {
    const { token } = await signIn();
    await call("PUT", "/v1/live", cruise, bearer(token));
    const ws = await call("GET", "/v1/live/ws", undefined, { ...bearer(token), Upgrade: "websocket" });
    const socket = ws.webSocket!;
    const got: any[] = [];
    socket.accept();
    socket.addEventListener("message", (e) => got.push(JSON.parse(e.data as string)));
    const efb = { checklist: { id: "before_start", status: "waiting" }, scratchpad: [{ id: "1", text: "SQ 4521" }], secret: "no" };
    expect((await call("PUT", "/v1/live/map", { efb }, bearer(token))).status).toBe(200);
    await new Promise((r) => setTimeout(r, 300));
    const sent = got.find((m) => m.type === "efb").data;
    expect(sent.checklist.id).toBe("before_start");
    expect(sent).not.toHaveProperty("secret");
    expect((await call("PUT", "/v1/live/map", { efb: { scratchpad: ["x".repeat(100 * 1024)] } }, bearer(token))).status).toBe(413);
    socket.close();
  });

  it("is refused when nothing is flying, or there's nothing to say", async () => {
    const { token } = await signIn();
    expect((await call("POST", "/v1/live/say", { text: "radio check" }, bearer(token))).status).toBe(409);
    await call("PUT", "/v1/live", cruise, bearer(token));
    expect((await call("POST", "/v1/live/say", { text: "   " }, bearer(token))).status).toBe(400);
  });

  it("comes from the website with its cookie, from its own pages only", async () => {
    const email = `pilot-${crypto.randomUUID()}@example.com`;
    const desktop = await signIn(email);
    await call("PUT", "/v1/live", cruise, bearer(desktop.token));
    const { res } = await signIn(email, "web");
    const cookie = res.headers.get("Set-Cookie")!.split(";")[0];
    expect((await call("POST", "/v1/live/say", { text: "radio check" }, { Cookie: cookie, Origin: "https://evil.example", "X-LocalTC": "1" })).status).toBe(403);
    expect((await call("POST", "/v1/live/say", { text: "radio check" }, { Cookie: cookie, Origin: "https://localtc.test", "X-LocalTC": "1" })).status).toBe(200);
    const answer = await data(await call("GET", "/v1/live/calls", undefined, bearer(desktop.token)));
    expect(answer.calls.map((c: { text: string }) => c.text)).toEqual(["radio check"]);
  });
});

describe("the path flown", () => {
  it("keeps the start of a long flight, less dense, never cut off", async () => {
    const { thin } = await import("../src/live");
    const path = Array.from({ length: 5000 }, (_, i) => [i / 100, 0] as [number, number]);
    const kept = thin(path);
    expect(kept.length).toBeLessThanOrEqual(2000);
    expect(kept[0]).toEqual([0, 0]);
    expect(kept[kept.length - 1]).toEqual([49.99, 0]);
  });

  it("keeps the taxi's turns when a long flight is simplified", async () => {
    const { thin } = await import("../src/live");
    // An L-shaped taxi (10 m steps), then a long zigzag-free climb and cruise.
    const taxi = [...Array.from({ length: 50 }, (_, i) => [40, -73 + i * 0.0001]),
      ...Array.from({ length: 50 }, (_, i) => [40 + i * 0.0001, -72.995])] as [number, number][];
    const cruise = Array.from({ length: 4000 }, (_, i) => [40.005 + i * 0.002, -72.995] as [number, number]);
    const kept = thin([...taxi, ...cruise]);
    expect(kept.length).toBeLessThanOrEqual(2000);
    expect(kept[0]).toEqual([40, -73]);
    // The corner is still there (within a step), not cut across from the gate to the runway.
    expect(kept.some(([lat, lon]) => Math.abs(lat - 40) < 1e-4 && Math.abs(lon + 72.995) < 2e-4)).toBe(true);
  });
});

describe("a transmission's audio, to play again", () => {
  const wav = (n = 100) => {
    const bytes = new Uint8Array(44 + n);
    bytes.set(new TextEncoder().encode("RIFF"), 0);
    bytes.set(new TextEncoder().encode("WAVE"), 8);
    return bytes;
  };
  const put = (id: string, body: Uint8Array, token: string) => worker.fetch(new Request(`${API}/v1/live/clip/${id}`, {
    method: "PUT", body, headers: { "Content-Type": "audio/wav", ...bearer(token) } }), env);

  it("is held for the account's phone and website, the last few only", async () => {
    const { token } = await signIn();
    expect((await put("0123456789abcdef", wav(), token)).status).toBe(200);
    const back = await call("GET", "/v1/live/clip/0123456789abcdef", undefined, bearer(token));
    expect(back.status).toBe(200);
    expect(back.headers.get("Content-Type")).toBe("audio/wav");
    expect((await back.arrayBuffer()).byteLength).toBe(144);
    for (let i = 0; i < 45; i++) await put(i.toString(16).padStart(16, "0"), wav(10), token);
    expect((await call("GET", "/v1/live/clip/0123456789abcdef", undefined, bearer(token))).status).toBe(404);
    const other = await signIn();
    expect((await call("GET", "/v1/live/clip/" + (44).toString(16).padStart(16, "0"), undefined, bearer(other.token))).status).toBe(404);
  });

  it("must be a WAV, not too long, under a transmission's id", async () => {
    const { token } = await signIn();
    expect((await put("0123456789abcdef", new Uint8Array(50), token)).status).toBe(400);
    expect((await put("not-an-id", wav(), token)).status).toBe(404);
    expect((await put("0123456789abcdef", wav(300 * 1024), token)).status).toBe(413);
  });
});


describe("the desktop's one connection for the flight", () => {
  const own = { t: 1, lat: 33.1, lon: -115.2, alt: 36000, hdg: 88, gs: 450, vs: 0, ground: false, secret: "x" };
  const line = (n: number) => ({ kind: "atc", t: n, station: "Albuquerque Center", mhz: 133.65, text: `call ${n}` });
  /** Messages take as long as they take (a busy test machine: longer): waited for, never a fixed time. */
  const soon = (check: () => unknown) => vi.waitFor(check, { timeout: 5000, interval: 5 });
  async function open(token: string, path: string) {
    const res = await call("GET", path, undefined, { ...bearer(token), Upgrade: "websocket" });
    expect(res.status).toBe(101);
    const socket = res.webSocket!;
    const got: any[] = [];
    socket.accept();
    socket.addEventListener("message", (e) => got.push(e.data === "pong" ? "pong" : JSON.parse(e.data as string)));
    const closed: number[] = [];
    socket.addEventListener("close", (e) => closed.push(e.code));
    await soon(() => expect(got[0]?.type).toBe("hello"));
    return { socket, got, closed, of: (type: string) => got.filter((m) => m.type === type).map((m) => m.data),
      send: (type: string, data: unknown) => socket.send(JSON.stringify({ type, data })) };
  }
  const desktop = (token: string) => open(token, "/v1/live/desktop");
  const viewer = (token: string) => open(token, "/v1/live/ws");

  it("needs the account, with its token and not a browser's cookie", async () => {
    expect((await call("GET", "/v1/live/desktop", undefined, { Upgrade: "websocket" })).status).toBe(401);
    const { token } = await signIn();
    expect((await call("GET", "/v1/live/desktop", undefined, bearer(token))).status).toBe(426);
  });

  it("isn't a viewer, and is told at once when one comes and goes", async () => {
    const { token } = await signIn();
    const pc = await desktop(token);
    expect(pc.got[0]).toEqual({ type: "hello", data: { watchers: 0, resend: false, calls: [] } });
    pc.send("status", cruise);
    await soon(async () => expect((await data(await call("GET", "/v1/live", undefined, bearer(token)))).phase).toBe("CRUISE"));
    expect((await data(await call("PUT", "/v1/live", cruise, bearer(token)))).watchers).toBe(0);
    const a = await viewer(token);
    const b = await viewer(token);
    const told = (counts: number[]) => soon(() => expect(pc.of("watchers").map((w) => w.watchers)).toEqual(counts));
    await told([1, 2]);
    a.socket.close();
    await told([1, 2, 1]);
    b.socket.close();
    await told([1, 2, 1, 0]);
    expect(pc.got.every((m) => ["hello", "watchers"].includes(m.type))).toBe(true); // none of the viewers' messages
    pc.socket.close();
  });

  it("passes everything on to a viewer, whitelisted as over HTTP", async () => {
    const { token } = await signIn();
    const pc = await desktop(token);
    const v = await viewer(token);
    pc.send("status", { ...cruise, lat: 33 });
    pc.send("frame", { own, trail: [[33, -115], ["x", 1]] });
    pc.send("radio", { lines: [{ ...line(1), extra: 1 }] });
    pc.send("alert", { kind: "handoff", title: "Albuquerque Center", body: "contact" });
    pc.send("airports", { airports: [{ icao: "KPHX", owner: "x" }] });
    pc.send("map", { route: { origin: "KSAN", destination: "KPHX", fixes: [] } });
    await soon(() => expect(v.got.map((m) => m.type)).toEqual(
      ["hello", "status", "trail", "own", "radio", "alert", "airports", "route"]));
    expect(v.of("status")[0]).not.toHaveProperty("lat");
    expect(v.of("own")[0]).not.toHaveProperty("secret");
    expect(v.of("radio")[0]).not.toHaveProperty("extra");
    expect(v.of("airports")[0][0]).not.toHaveProperty("owner");
    const wav = new Uint8Array(16 + 44);
    wav.set(new TextEncoder().encode("0123456789abcdefRIFF....WAVE"));
    pc.socket.send(wav);
    await soon(async () => {
      const clip = await call("GET", "/v1/live/clip/0123456789abcdef", undefined, bearer(token));
      await clip.arrayBuffer();
      expect(clip.status).toBe(200);
    });
    for (const s of [pc, v]) s.socket.close();
  });

  it("gives each viewer the radio log once, whole, whenever they open the view", async () => {
    const { token } = await signIn();
    const pc = await desktop(token);
    pc.send("status", cruise);
    const texts = (v: Awaited<ReturnType<typeof viewer>>) =>
      [...v.got[0].data.radio, ...v.of("radio")].map((l: any) => l.text);
    const first = await viewer(token);
    await soon(() => expect(pc.of("watchers")[0]).toEqual({ watchers: 1, resend: true }));
    pc.send("radio", { lines: [line(1), line(2)], all: true });
    pc.send("radio", { lines: [line(3)] });
    await soon(() => expect(texts(first)).toEqual(["call 1", "call 2", "call 3"]));
    const second = await viewer(token); // the room has it all: nothing is asked for again
    await soon(() => expect(pc.of("watchers")[1]).toEqual({ watchers: 2, resend: false }));
    expect(texts(second)).toEqual(["call 1", "call 2", "call 3"]);
    first.socket.close(); second.socket.close();
    await soon(() => expect(pc.of("watchers").at(-1).watchers).toBe(0));
    const third = await viewer(token); // nobody watched for a while: call 4 wasn't sent on
    await soon(() => expect(pc.of("watchers").at(-1)).toEqual({ watchers: 1, resend: true }));
    pc.send("radio", { lines: [line(1), line(2), line(3), line(4)], all: true });
    await soon(() => expect(texts(third)).toEqual(["call 1", "call 2", "call 3", "call 4"]));
    pc.send("radio", { lines: [line(1), line(2), line(3), line(4), line(5)], all: true }); // the app back after a gap
    await soon(() => expect(texts(third)).toEqual(["call 1", "call 2", "call 3", "call 4", "call 5"]));
    for (const s of [pc, third]) s.socket.close();
  });

  it("carries on after the room has slept: connections kept, the picture asked for again, no line twice", async () => {
    const { token, id } = await (async () => {
      const a = await signIn();
      const row = await env.DB.prepare("SELECT id FROM users ORDER BY rowid DESC LIMIT 1").first<{ id: string }>();
      return { token: a.token, id: row!.id };
    })();
    const pc = await desktop(token);
    pc.send("status", cruise);
    const first = await viewer(token);
    pc.send("radio", { lines: [line(1)], all: true });
    await soon(() => expect(first.of("radio")).toHaveLength(1));
    await evictDurableObject(env.LIVE.get(env.LIVE.idFromName(id)));
    pc.send("frame", { own }); // wakes it; the connections are still there
    await soon(() => expect(first.of("own")).toHaveLength(1));
    const second = await viewer(token);
    await soon(() => expect(pc.of("watchers").at(-1)).toEqual({ watchers: 2, resend: true }));
    pc.send("radio", { lines: [line(1), line(2)], all: true });
    pc.send("radio", { lines: [line(3)] }); // after it: once this is there, so is all that came before
    await soon(() => expect(second.of("radio").map((l) => l.text)).toEqual(["call 1", "call 2", "call 3"]));
    await soon(() => expect(first.of("radio").map((l) => l.text)).toEqual(["call 1", "call 3"]));
    for (const s of [pc, first, second]) s.socket.close();
  });

  it("gets typed calls at once, and again if it never said it has them", async () => {
    const { token } = await signIn();
    const pc = await desktop(token);
    pc.send("status", { ...cruise, crew: true });
    await soon(async () => expect((await data(await call("GET", "/v1/live", undefined, bearer(token)))).active).toBe(true));
    await call("POST", "/v1/live/say", { text: "request higher" }, bearer(token));
    await soon(() => expect(pc.of("calls")).toHaveLength(1));
    const [sent] = pc.of("calls");
    expect(sent.map((c: any) => [c.text, c.to])).toEqual([["request higher", "atc"]]);
    pc.socket.close(); // dropped before it answered
    const back = await desktop(token);
    expect(back.got[0].data.calls.map((c: any) => c.id)).toEqual([sent[0].id]);
    back.send("got", { ids: [sent[0].id] });
    back.send("nothing", {}); // answered after it: the room has read what came before
    await soon(() => expect(back.of("error")).toHaveLength(1));
    expect((await data(await call("GET", "/v1/live/calls", undefined, bearer(token)))).calls).toEqual([]);
    back.socket.close();
  });

  it("refuses what isn't a message, and stays open", async () => {
    const { token } = await signIn();
    const pc = await desktop(token);
    pc.socket.send("not json");
    pc.send("constructor", {});
    pc.send("status", { active: true, callsign: "x".repeat(9000) });
    pc.send("alert", { kind: "spam", title: "x" });
    await soon(() => expect(pc.of("error")).toHaveLength(4));
    pc.socket.send("ping");
    pc.send("status", cruise);
    await soon(() => expect(pc.got).toContain("pong"));
    await soon(async () => expect((await data(await call("GET", "/v1/live", undefined, bearer(token)))).active).toBe(true));
    pc.socket.close();
  });

  it("lets three watch a flight at once: a fourth closes the one opened longest ago", async () => {
    const { token } = await signIn();
    const pc = await desktop(token);
    const views: Awaited<ReturnType<typeof viewer>>[] = [];
    for (let i = 0; i < MAX_VIEWERS; i++) views.push(await viewer(token));
    await soon(() => expect(pc.of("watchers").at(-1).watchers).toBe(MAX_VIEWERS));
    const late = await viewer(token);
    await soon(() => expect(views[0].closed).toEqual([REPLACED]));
    await soon(() => expect(pc.of("watchers").at(-1).watchers).toBe(MAX_VIEWERS));
    expect(views.slice(1).every((v) => v.closed.length === 0) && late.closed.length === 0).toBe(true);
    for (const s of [pc, late, ...views.slice(1)]) s.socket.close();
  });

  it("takes nothing from a viewer's socket", async () => {
    const { token } = await signIn();
    const v = await viewer(token);
    v.send("status", cruise);
    v.socket.send("ping"); // read by the room by the time it's answered
    await soon(() => expect(v.got).toContain("pong"));
    await new Promise((r) => setTimeout(r, 300));
    expect((await data(await call("GET", "/v1/live", undefined, bearer(token)))).active).toBe(false);
    v.socket.close();
  });
});
