import { DurableObject } from "cloudflare:workers";
import type { Auth } from "./auth";
import { es256Jwt } from "./crypto";
import type { Env } from "./env";
import { HttpError, allowedOrigin, json, now, readJson, str } from "./http";
import { limit } from "./rate";

/*
 * The companion app's live view, one LiveRoom (Durable Object) per account.
 *
 * - The flight's status (phase, frequencies, ATC's last line) is kept in storage, so a phone opening the
 *   app sees the latest even after the room was evicted.
 * - Position, traffic, the radio log, the flight's airports, its route and the ATC zones the app's Live Map
 *   draws arrive only while a phone (or the website's Flight Tracker) is watching through the server (the
 *   desktop checks the watcher count in every answer). They're held in memory and passed on, never
 *   written to storage: when the room is evicted, they're gone.
 * - Where the phone can reach the PC on the local network, and the key it needs there, is stored until the
 *   desktop replaces it.
 *
 * - A radio call typed on the phone or the website ("POST /v1/live/say") waits here, in memory, for the desktop to
 *   pick up with its next update (or its poll while somebody watches) and transmit, as if typed in the app; one
 *   not picked up within CALL_TTL_MS is dropped (the PC is off, or the flight is over).
 *
 * - The desktop keeps one WebSocket open for the flight ("GET /v1/live/desktop") and sends all of the above over it, as
 *   {type, data}: one request to the Worker for the flight, instead of one a second while somebody watches. The room
 *   tells it at once when somebody starts or stops watching, and hands it typed calls as they come. The HTTP routes do
 *   the same for a desktop without it (an older version, a network that blocks WebSockets, between two connections).
 *
 * Everything the phone receives over the WebSocket is {type, data}, as in docs/companion-protocol.md.
 */

const STALE_MS = 10 * 60_000; // no word from the app for this long: the flight is over (or the PC is off)
const CONNECT_MS = 24 * 3600_000; // local-network details older than this are dropped
const MAX_STATUS = 8 * 1024;
const MAX_FRAME = 128 * 1024; // the path flown (up to TRAIL_KEEP points) and the traffic around a big airport
const RADIO_KEEP = 50;
const TRAIL_KEEP = 2000; // points of the path flown, for a map opened mid-flight (simplified beyond: ``thin``)
const TRAIL_STEP_DEG = 0.002; // a new point every ~200 m of movement in the air
const TRAIL_STEP_GROUND_DEG = 0.0001; // and every ~10 m on the ground, so the taxi from the gate keeps its turns
const TRAIL_TOLERANCE_DEG = 0.00003; // the simplification's first try (~3 m off the line), doubled until it fits
const MAX_AIRPORTS = 32 * 1024;
const MAX_MAP = 384 * 1024; // the route and the zones: a long flight crosses a dozen centres' outlines
const CALL_TTL_MS = 60_000; // a radio call from the phone or website the desktop hasn't picked up by then is dropped
const CALLS_KEEP = 5; // calls waiting at once (more is somebody typing faster than ATC can answer)
const CALL_MAX = 300; // characters in one call, as the desktop's own box takes
const CLIP_MAX = 200 * 1024; // a transmission's audio (8 kHz, 8 bits: 20 s at most)
const CLIPS_KEEP = 40; // the last few, to play again from the radio log

type Station = { station?: string; mhz?: number } | null;
export interface Status {
  active: boolean;
  callsign?: string;
  aircraft?: string;
  origin?: string;
  destination?: string;
  phase?: string;
  phase_label?: string;
  squawk?: string;
  altitude_ft?: number;
  runway?: string;
  gate?: string;
  rules?: "IFR" | "VFR";
  tuned?: Station;
  next?: Station;
  ete?: { nm: number; min: number } | null;
  last_atc?: { station?: string; mhz?: number; text?: string } | null;
  crew?: boolean; // the copilot is on the intercom: a typed call can go to it
  updated_at?: string;
}

const STATUS_KEYS = ["active", "callsign", "aircraft", "origin", "destination", "phase", "phase_label", "squawk",
  "altitude_ft", "runway", "gate", "rules", "tuned", "next", "ete", "last_atc", "crew"] as const;
const OWN_KEYS = ["t", "lat", "lon", "alt", "agl", "hdg", "hdg_mag", "gs", "vs", "ground", "com1", "com2", "squawk"] as const;
const TRAFFIC_KEYS = ["id", "callsign", "type", "lat", "lon", "alt", "hdg", "gs", "ground"] as const;
const RADIO_KEYS = ["kind", "t", "station", "mhz", "text", "ok", "level", "unclear", "radio", "audio"] as const;
const ALERT_KINDS = ["handoff", "clearance", "traffic", "emergency"];

function pick(raw: unknown, keys: readonly string[]): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (!raw || typeof raw !== "object") return out;
  for (const k of keys) if (k in (raw as object)) out[k] = (raw as Record<string, unknown>)[k];
  return out;
}

/** Only the fields the companion shows; anything else sent is dropped here. */
export function cleanStatus(raw: Record<string, unknown>): Status {
  const out = pick(raw, STATUS_KEYS);
  out.active = !!raw.active;
  if ("rules" in out) out.rules = out.rules === "VFR" ? "VFR" : "IFR";
  if ("crew" in out) out.crew = out.crew === true;
  if (JSON.stringify(out).length > MAX_STATUS) throw new HttpError(413, "The status is too big.");
  return out as unknown as Status;
}

export type Point = [number, number];
export interface Frame { own?: Record<string, unknown>; traffic?: Record<string, unknown>[]; trail?: Point[] }

const isLatLon = (p: unknown): p is Point => Array.isArray(p) && p.length === 2
  && typeof p[0] === "number" && typeof p[1] === "number" && Math.abs(p[0]) <= 90 && Math.abs(p[1]) <= 180;

export function cleanFrame(raw: Record<string, unknown>): Frame {
  const out: Frame = {};
  if (raw.own) out.own = pick(raw.own, OWN_KEYS);
  if (Array.isArray(raw.traffic)) out.traffic = raw.traffic.slice(0, 300).map((t) => pick(t, TRAFFIC_KEYS));
  // The path flown so far, which the app sends when someone starts watching mid-flight: [[lat, lon], ...].
  if (Array.isArray(raw.trail)) {
    out.trail = thin(raw.trail.slice(0, 8 * TRAIL_KEEP).filter(isLatLon)
      .map(([lat, lon]) => [round5(lat), round5(lon)] as Point));
  }
  if (JSON.stringify(out).length > MAX_FRAME) throw new HttpError(413, "Too much traffic at once.");
  return out;
}

const round5 = (x: number) => Math.round(x * 1e5) / 1e5;

/** The path in at most TRAIL_KEEP points with its shape: Douglas-Peucker, the tolerance doubled until it fits in
 * three quarters of that. Straight legs lose their points; the turns and the taxi from the gate keep theirs.
 * (Every other point dropped lost the taxi altogether a few hours in; cutting the oldest off moved the start.) */
export function thin(path: Point[]): Point[] {
  if (path.length <= TRAIL_KEEP) return path;
  let out = path;
  for (let tol = TRAIL_TOLERANCE_DEG; out.length > (TRAIL_KEEP * 3) / 4 && out.length > 2; tol *= 2) out = douglasPeucker(out, tol);
  return out;
}

function douglasPeucker(path: Point[], tolerance: number): Point[] {
  const keep = new Array<boolean>(path.length).fill(false);
  keep[0] = keep[path.length - 1] = true;
  const stack: [number, number][] = [[0, path.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop()!;
    if (b <= a + 1) continue;
    const k = Math.cos((path[a][0] * Math.PI) / 180); // a degree of longitude is shorter away from the equator
    const ax = path[a][1] * k, ay = path[a][0], dx = path[b][1] * k - ax, dy = path[b][0] - ay;
    const len2 = dx * dx + dy * dy;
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

export function cleanRadio(raw: unknown): Record<string, unknown>[] {
  if (!Array.isArray(raw)) throw new HttpError(400, "Send the radio lines as a list.");
  return raw.slice(-RADIO_KEEP).map((line) => {
    const out = pick(line, RADIO_KEYS);
    if (typeof out.text === "string") out.text = out.text.slice(0, 600);
    return out;
  });
}

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : null);
const num = (v: unknown): number | undefined => (typeof v === "number" && Number.isFinite(v) ? v : undefined);
const text = (v: unknown, max = 80): string | undefined => (typeof v === "string" ? v.slice(0, max) : undefined);
const flag = (v: unknown): boolean => v === true;
const points = (v: unknown, max: number): Point[] => (Array.isArray(v) ? v.slice(0, max).filter(isLatLon) : []);
function list<T>(v: unknown, max: number, each: (x: Obj) => T): T[] {
  return Array.isArray(v) ? v.slice(0, max).map(obj).filter((x): x is Obj => x !== null).map(each) : [];
}
const station = (s: Obj) => ({ station: text(s.station), controller: text(s.controller, 20), mhz: num(s.mhz) });

export interface LiveMap { route?: Obj | null; zones?: Obj | null; efb?: Obj | null }

const MAX_EFB = 96 * 1024;
const EFB_KEYS = ["checklist", "ops", "atc", "scratchpad", "achievements", "chartfox", "briefings", "charts", "book",
  "hazards"] as const;

/** The EFB as the desktop has it for the flight (src/localtc/ui/efb_api.py ``state``): only its own parts, and not
 * too big. Held in memory like the rest of the map. */
export function cleanEfb(raw: unknown): Obj | null {
  const e = obj(raw);
  if (!e) return null;
  const out = pick(e, EFB_KEYS) as Obj;
  if (JSON.stringify(out).length > MAX_EFB) throw new HttpError(413, "The EFB is too big.");
  return out;
}

/** The flight plan's route and the Live Map's ATC layer (the desktop's ui/zones.py), field by field. */
export function cleanMap(raw: Obj): LiveMap {
  const out: LiveMap = {};
  if ("route" in raw) {
    const r = obj(raw.route);
    out.route = r && {
      origin: text(r.origin, 8), destination: text(r.destination, 8),
      fixes: list(r.fixes, 600, (f) => ({ ident: text(f.ident, 12), lat: num(f.lat), lon: num(f.lon), kind: text(f.kind, 8) }))
        .filter((f) => f.lat !== undefined && f.lon !== undefined),
    };
  }
  if ("zones" in raw) {
    const z = obj(raw.zones);
    const area = (a: Obj) => ({
      id: text(a.id), name: text(a.name), kind: text(a.kind, 20), label: isLatLon(a.label) ? a.label : null,
      rings: (Array.isArray(a.rings) ? a.rings.slice(0, 12) : []).map((ring) => points(ring, 2000)),
      active: flag(a.active), route: flag(a.route), working: flag(a.working), icao: text(a.icao, 8), role: text(a.role, 20),
    });
    const final = obj(z?.final), taxi = obj(z?.taxi), gate = obj(z?.gate), tuned = obj(z?.tuned), next = obj(z?.next);
    out.zones = z && {
      rules: z.rules === "VFR" ? "VFR" : "IFR", center: text(z.center),
      tuned: tuned && station(tuned), next: next && station(next),
      centers: list(z.centers, 60, area), terminals: list(z.terminals, 8, area),
      final: final && { icao: text(final.icao, 8), runway: text(final.runway, 8), ring: points(final.ring, 8) },
      taxi: taxi && { icao: text(taxi.icao, 8), to: text(taxi.to), points: points(taxi.points, 800),
        taxiways: (Array.isArray(taxi.taxiways) ? taxi.taxiways.slice(0, 40) : []).map((t) => text(t, 12)).filter(Boolean) },
      gate: gate && { icao: text(gate.icao, 8), name: text(gate.name), lat: num(gate.lat), lon: num(gate.lon) },
      airports: list(z.airports, 4, (a) => ({
        icao: text(a.icao, 8), name: text(a.name), lat: num(a.lat), lon: num(a.lon), role: text(a.role, 20), tower_nm: num(a.tower_nm),
        stations: list(a.stations, 24, (s) => ({ ...station(s), tuned: flag(s.tuned), next: flag(s.next) })),
        runways: list(a.runways, 24, (r) => ({ name: text(r.name, 12), lat: num(r.lat), lon: num(r.lon),
          heading_true: num(r.heading_true), length_m: num(r.length_m) })),
      })),
      classes: list(z.classes, 40, (a) => ({
        icao: text(a.icao, 8), name: text(a.name), lat: num(a.lat), lon: num(a.lon), class: text(a.class, 4), label: text(a.label),
        towered: flag(a.towered), rings: list(a.rings, 4, (r) => ({ nm: num(r.nm), floor: num(r.floor), ceiling: num(r.ceiling) })),
      })),
    };
  }
  if ("efb" in raw) out.efb = cleanEfb(raw.efb);
  if (JSON.stringify(out).length > MAX_MAP + MAX_EFB) throw new HttpError(413, "The map is too big.");
  return out;
}

const AIRPORT_KEYS = ["icao", "name", "role", "lat", "lon", "elev_ft", "atis"] as const;
const FREQUENCY_KEYS = ["label", "kind", "mhz", "name"] as const;
const RUNWAY_KEYS = ["name", "length_ft", "heading_mag", "ils"] as const;

/** The flight's airports for the phone's Frequencies and Airports tabs: published data, nothing personal. */
export function cleanAirports(raw: unknown): Record<string, unknown>[] {
  if (!Array.isArray(raw)) throw new HttpError(400, "Send the airports as a list.");
  const out = raw.slice(0, 4).map((a) => {
    const airport = pick(a, AIRPORT_KEYS);
    const src = (a ?? {}) as Record<string, unknown>;
    airport.frequencies = Array.isArray(src.frequencies) ? src.frequencies.slice(0, 40).map((f) => pick(f, FREQUENCY_KEYS)) : [];
    airport.runways = Array.isArray(src.runways) ? src.runways.slice(0, 20).map((r) => {
      const runway = pick(r, RUNWAY_KEYS);
      runway.ils = Array.isArray(runway.ils) ? runway.ils.slice(0, 4).map(String) : [];
      return runway;
    }) : [];
    return airport;
  });
  if (JSON.stringify(out).length > MAX_AIRPORTS) throw new HttpError(413, "Too much airport data.");
  return out;
}

export function cleanAlert(raw: Record<string, unknown>): { kind: string; title: string; body: string; mhz?: number } {
  const kind = String(raw.kind ?? "");
  if (!ALERT_KINDS.includes(kind)) throw new HttpError(400, "Unknown alert kind.");
  return { kind, title: String(raw.title ?? "").slice(0, 120), body: String(raw.body ?? "").slice(0, 600),
    ...(typeof raw.mhz === "number" ? { mhz: raw.mhz } : {}) };
}

/** Private addresses only: this is for a phone on the PC's own network, never a public server. */
export function cleanConnect(raw: Record<string, unknown>): { lan: string[]; key: string } {
  const key = str(raw.key, "Key", 100);
  if (!/^[\w-]{20,100}$/.test(key)) throw new HttpError(400, "That isn't a companion key.");
  if (!Array.isArray(raw.lan)) throw new HttpError(400, "Send the addresses as a list.");
  const lan = raw.lan.slice(0, 8).filter((u): u is string => typeof u === "string" && isPrivateUrl(u));
  return { lan, key };
}

function isPrivateUrl(u: string): boolean {
  const m = /^http:\/\/(\d+)\.(\d+)\.(\d+)\.(\d+):(\d{1,5})$/.exec(u);
  if (!m) return false;
  const [a, b] = [Number(m[1]), Number(m[2])];
  return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
}

/** What changed that deserves a notification on the phone: a handoff, or the flight ending. */
export function pushFor(before: Status | null, after: Status): { title: string; body: string } | null {
  const next = after.next?.station;
  if (after.active && next && next !== before?.next?.station) {
    return { title: `Contact ${next}`, body: `${after.next?.mhz?.toFixed(3) ?? ""} ${after.callsign ?? ""}`.trim() };
  }
  if (before?.active && !after.active) {
    return { title: "Flight ended", body: `${before.callsign ?? ""} ${before.origin ?? ""} → ${before.destination ?? ""}`.trim() };
  }
  return null;
}

/** Who a typed call is for: ATC on COM1 ("atc"), on COM2 ("com2"), the copilot on the intercom ("crew"), or the
 * EFB ("efb": a command from the phone's EFB, as JSON: a checklist, a note, a gate request, a note to Ops, the ground crew). */
export type Listener = "atc" | "com2" | "crew" | "efb";
const EFB_ACTIONS = ["checklist", "scratchpad", "gate", "ops_note", "ground"];
const EFB_CALL_MAX = 2000;

/** A typed call: its words, trimmed to one line, and who it's for. */
export function cleanCall(raw: Record<string, unknown>): { text: string; to: Listener } {
  if (raw.to === "efb") {
    const command = obj(raw.command);
    if (!command || !EFB_ACTIONS.includes(String(command.action))) throw new HttpError(400, "That isn't an EFB command.");
    const text = JSON.stringify(command);
    if (text.length > EFB_CALL_MAX) throw new HttpError(413, "That EFB command is too long.");
    return { text, to: "efb" };
  }
  const text = typeof raw.text === "string" ? raw.text.replace(/\s+/g, " ").trim() : "";
  if (!text) throw new HttpError(400, "Nothing to say.");
  return { text: text.slice(0, CALL_MAX), to: raw.to === "crew" || raw.to === "com2" ? raw.to : "atc" };
}

const CLIP_ID = /^[0-9a-f]{16}$/;

/** A transmission's audio from the desktop: a WAV, under the id its radio line carries. */
export function cleanClip(id: string, body: ArrayBuffer): ArrayBuffer {
  if (!CLIP_ID.test(id)) throw new HttpError(400, "That isn't a transmission's id.");
  if (body.byteLength > CLIP_MAX) throw new HttpError(413, "That transmission is too long.");
  const head = new TextDecoder().decode(new Uint8Array(body.slice(0, 12)));
  if (!head.startsWith("RIFF") || head.slice(8, 12) !== "WAVE") throw new HttpError(400, "Send a WAV.");
  return body;
}

export interface Call { id: string; text: string; to: Listener; at: number }

const DESKTOP = "desktop"; // the tag on a desktop's socket; every other one is a phone's or the Flight Tracker's
const UID_HEADER = "X-LocalTC-Uid"; // the account, from the Worker to its room
/** What a socket carries through the room's hibernation: a desktop's account, or that a viewer still needs the radio log. */
interface Tag { uid?: string; since?: number; fresh?: boolean }
/** Trackers open on one flight at once (the phone, the website's, ...); one more closes the oldest with REPLACED. */
export const MAX_VIEWERS = 3;
export const REPLACED = 4001;

const tagOf = (ws: WebSocket): Tag => (ws.deserializeAttachment() as Tag | null) ?? {};
/** The most one message of each kind may be, as over HTTP. */
const MAX_MESSAGE: Record<string, number> = {
  status: MAX_STATUS, alert: MAX_STATUS, got: MAX_STATUS, frame: MAX_FRAME, radio: MAX_FRAME, airports: MAX_AIRPORTS, map: MAX_MAP,
};
const utf8 = new TextEncoder();

export class LiveRoom extends DurableObject<Env> {
  // In memory only. Never written to this.ctx.storage.
  private calls: Call[] = [];
  private own: Record<string, unknown> | null = null;
  private traffic: Record<string, unknown>[] = [];
  private radio: Record<string, unknown>[] = [];
  private airports: Record<string, unknown>[] = [];
  private trail: Point[] = [];
  private trailGround = false;
  private route: Obj | null = null;
  private zones: Obj | null = null;
  private efb: Obj | null = null;
  private clips = new Map<string, ArrayBuffer>(); // the last CLIPS_KEEP transmissions' audio, oldest first
  // The desktop has sent the whole picture (its radio log so far, the path, the map) since this memory was last empty.
  // Not so once the room has slept: it's asked for again when somebody opens the view.
  private whole = false;

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    // Keepalives are answered without waking the room.
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  private forget(): void {
    this.own = null; this.traffic = []; this.radio = []; this.airports = []; this.trail = []; this.route = null; this.zones = null;
    this.efb = null;
    this.calls = []; this.clips.clear(); this.whole = false;
  }

  private desktops(except?: WebSocket): WebSocket[] {
    return this.ctx.getWebSockets(DESKTOP).filter((ws) => ws !== except && ws.readyState === WebSocket.OPEN);
  }

  /** The phones and Flight Trackers following the flight. */
  private viewers(except?: WebSocket): WebSocket[] {
    const desktops = new Set(this.ctx.getWebSockets(DESKTOP));
    return this.ctx.getWebSockets().filter((ws) => ws !== except && !desktops.has(ws) && ws.readyState === WebSocket.OPEN);
  }

  /** How many watch, to the desktop, as it changes. ``resend``: it's to send the whole picture again. */
  private tellDesktops(watchers: number, resend = false): void {
    for (const ws of this.desktops()) post(ws, "watchers", { watchers, resend });
  }

  private waiting(): Call[] {
    return this.calls.filter((c) => Date.now() - c.at <= CALL_TTL_MS);
  }

  /** The calls waiting for the desktop, handed over once: each answer to the desktop carries them. */
  private take(): Call[] {
    const fresh = this.waiting();
    this.calls = [];
    return fresh;
  }

  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    const watchers = () => this.viewers().length;
    const clip = /^\/clip\/([0-9a-f]{16})$/.exec(url.pathname);
    if (clip && request.method === "PUT") {
      this.keepClip(clip[1], await request.arrayBuffer());
      return json({ ok: true, watchers: watchers(), calls: this.take() });
    }
    if (clip && request.method === "GET") {
      const wav = this.clips.get(clip[1]);
      if (!wav) return json({ error: "That transmission isn't here (only the last few, while someone watches)." }, 404);
      return new Response(wav, { headers: { "Content-Type": "audio/wav", "Cache-Control": "private, max-age=3600" } });
    }
    switch (`${request.method} ${url.pathname}`) {
      case "POST /wipe": {
        for (const ws of this.ctx.getWebSockets()) ws.close(1000, "account deleted");
        await this.ctx.storage.deleteAll();
        this.forget();
        return json({ ok: true });
      }
      case "GET /ws": {
        if (request.headers.get("Upgrade") !== "websocket") return json({ error: "Expected a WebSocket." }, 426);
        // At most MAX_VIEWERS watch one flight: the one opened longest ago makes way (a tab left open somewhere), so
        // the one in your hand always gets in. Refused, a phone would only knock again every few seconds.
        const open = this.viewers().sort((a, b) => (tagOf(a).since ?? 0) - (tagOf(b).since ?? 0));
        for (const old of open.slice(0, Math.max(0, open.length - MAX_VIEWERS + 1))) {
          try { old.close(REPLACED, "Opened on another device"); } catch { /* already closing */ }
        }
        const pair = new WebSocketPair();
        // The first one to watch, or one opening the view after the room slept: the desktop, when it's connected, is
        // asked for the whole picture. Its radio log then comes from there, not twice.
        const fresh = this.desktops().length > 0 && (watchers() === 0 || !this.whole);
        this.ctx.acceptWebSocket(pair[1]);
        pair[1].serializeAttachment({ fresh, since: Date.now() } satisfies Tag);
        post(pair[1], "hello", { protocol: 1, status: await this.current(), own: this.own,
          traffic: this.traffic, radio: fresh ? [] : this.radio, airports: this.airports, trail: this.trail, route: this.route,
          zones: this.zones, efb: this.efb });
        this.tellDesktops(watchers(), fresh);
        return new Response(null, { status: 101, webSocket: pair[0] });
      }
      case "GET /desktop": {
        if (request.headers.get("Upgrade") !== "websocket") return json({ error: "Expected a WebSocket." }, 426);
        const pair = new WebSocketPair();
        this.ctx.acceptWebSocket(pair[1], [DESKTOP]);
        pair[1].serializeAttachment({ uid: request.headers.get(UID_HEADER) ?? "", since: Date.now() } satisfies Tag);
        post(pair[1], "hello", { watchers: watchers(), resend: watchers() > 0 && !this.whole, calls: this.waiting() });
        return new Response(null, { status: 101, webSocket: pair[0] });
      }
      case "PUT /status": {
        const { status, userId } = (await request.json()) as { status: Status; userId: string };
        await this.setStatus(status, userId);
        return json({ ok: true, watchers: watchers(), calls: this.take() });
      }
      case "PUT /frame":
        this.setFrame((await request.json()) as Frame);
        return json({ ok: true, watchers: watchers(), calls: this.take() });
      case "PUT /map":
        this.setMap((await request.json()) as LiveMap);
        return json({ ok: true, watchers: watchers(), calls: this.take() });
      case "POST /radio":
        this.addRadio((await request.json()) as Obj[]);
        return json({ ok: true, watchers: watchers(), calls: this.take() });
      case "PUT /airports":
        this.setAirports((await request.json()) as Obj[]);
        return json({ ok: true, watchers: watchers(), calls: this.take() });
      case "POST /alert": {
        const { alert, userId } = (await request.json()) as { alert: ReturnType<typeof cleanAlert>; userId: string };
        this.alert(alert, userId);
        return json({ ok: true, watchers: watchers() });
      }
      case "POST /say": {
        // A call typed on the phone or the website. Only while a flight is on: otherwise nothing would answer it.
        const { text, to } = (await request.json()) as { text: string; to?: Listener };
        const now = await this.current();
        if (!now.active) return json({ error: "LocalTC isn't flying right now." }, 409);
        if (to === "crew" && !now.crew) return json({ error: "The copilot isn't on in LocalTC." }, 409);
        this.calls = this.waiting()
          .concat([{ id: crypto.randomUUID(), text, to: to === "crew" || to === "com2" || to === "efb" ? to : "atc", at: Date.now() }]).slice(-CALLS_KEEP);
        // To the desktop now, the one connected last; kept until it says it has them.
        const desktop = this.desktops().sort((a, b) => (tagOf(b).since ?? 0) - (tagOf(a).since ?? 0))[0];
        if (desktop) post(desktop, "calls", this.calls);
        return json({ ok: true, waiting: this.calls.length });
      }
      case "GET /calls":  // the desktop's poll while somebody watches and nothing else is going up
        return json({ ok: true, watchers: watchers(), calls: this.take() });
      case "PUT /connect": {
        await this.ctx.storage.put("connect", { ...(await request.json() as object), updated_at: Date.now() });
        return json({ ok: true });
      }
      case "GET /connect": {
        const c = await this.ctx.storage.get<{ lan: string[]; key: string; updated_at: number }>("connect");
        if (!c || Date.now() - c.updated_at > CONNECT_MS) return json({ lan: [], key: null });
        return json({ lan: c.lan, key: c.key });
      }
      case "GET /memory":  // what's held in memory (tests use it to check nothing is persisted)
        return json({ own: this.own, traffic: this.traffic, radio: this.radio, airports: this.airports, trail: this.trail,
          route: this.route, zones: this.zones, efb: this.efb, calls: this.calls, clips: [...this.clips.keys()],
          stored: [...(await this.ctx.storage.list()).keys()] });
      case "GET /":
        return json({ ...(await this.current()), watchers: watchers() });
    }
    throw new HttpError(404, "Not found.");
  }

  // --- what the desktop sends, over its socket or HTTP ------------------------------------------------------------

  private async setStatus(status: Status, userId: string): Promise<void> {
    const before = await this.current();
    const after = { ...status, updated_at: now() };
    await this.ctx.storage.put("status", after);
    if (!after.active) this.forget();
    this.broadcast("status", after);
    const push = pushFor(before.active ? before : null, after);
    if (push) this.ctx.waitUntil(notify(this.env, userId, push));
  }

  private setFrame(frame: Frame): void {
    if (frame.trail) { this.trail = frame.trail; this.broadcast("trail", this.trail); }
    if (frame.own) { this.own = frame.own; this.extendTrail(frame.own); this.broadcast("own", frame.own); }
    if (frame.traffic) { this.traffic = frame.traffic; this.broadcast("traffic", frame.traffic); }
  }

  private setMap(map: LiveMap): void {
    if (map.route !== undefined) { this.route = map.route; this.broadcast("route", this.route); }
    if (map.zones !== undefined) { this.zones = map.zones; this.broadcast("zones", this.zones); }
    if (map.efb !== undefined) { this.efb = map.efb; this.broadcast("efb", this.efb); }
  }

  private addRadio(lines: Obj[]): void {
    for (const line of lines) this.broadcast("radio", line);
    this.radio = this.radio.concat(lines).slice(-RADIO_KEEP);
  }

  /** The whole radio log so far: all of it to a viewer who has none yet, and to the others only what they missed. */
  private setRadio(lines: Obj[]): void {
    const had = new Set(this.radio.map((l) => JSON.stringify(l)));
    const missed = this.whole ? lines.filter((l) => !had.has(JSON.stringify(l))) : [];
    for (const ws of this.viewers()) {
      const fresh = tagOf(ws).fresh === true;
      for (const line of fresh ? lines : missed) post(ws, "radio", line);
      if (fresh) ws.serializeAttachment({ since: tagOf(ws).since } satisfies Tag);
    }
    this.radio = lines.slice(-RADIO_KEEP);
    this.whole = true;
  }

  private setAirports(airports: Obj[]): void {
    this.airports = airports;
    this.broadcast("airports", this.airports);
  }

  private alert(alert: ReturnType<typeof cleanAlert>, userId: string): void {
    this.broadcast("alert", alert);
    this.ctx.waitUntil(notify(this.env, userId, { title: alert.title, body: alert.body }));
  }

  private keepClip(id: string, wav: ArrayBuffer): void {
    this.clips.delete(id);
    this.clips.set(id, wav);
    while (this.clips.size > CLIPS_KEEP) this.clips.delete(this.clips.keys().next().value as string);
  }

  /** One message from the desktop, checked exactly as its HTTP route checks it. */
  private async fromDesktop(ws: WebSocket, message: string | ArrayBuffer): Promise<void> {
    if (typeof message !== "string") { // a transmission's audio: its id, then the WAV
      const id = new TextDecoder().decode(message.slice(0, 16));
      this.keepClip(id, cleanClip(id, message.slice(16)));
      return;
    }
    let parsed: unknown;
    try { parsed = JSON.parse(message); } catch { throw new HttpError(400, "That isn't JSON."); }
    const { type, data } = (obj(parsed) ?? {}) as { type?: unknown; data?: unknown };
    const max = typeof type === "string" && Object.hasOwn(MAX_MESSAGE, type) ? MAX_MESSAGE[type] : undefined;
    if (max === undefined) throw new HttpError(400, "Unknown message.");
    if (message.length > max || (message.length * 3 > max && utf8.encode(message).length > max)) throw new HttpError(413, "That's too big.");
    const body = obj(data) ?? {};
    const uid = tagOf(ws).uid ?? "";
    switch (type) {
      case "status": return this.setStatus(cleanStatus(body), uid);
      case "frame": return this.setFrame(cleanFrame(body));
      case "map": return this.setMap(cleanMap(body));
      case "airports": return this.setAirports(cleanAirports(body.airports));
      case "alert": return this.alert(cleanAlert(body), uid);
      case "radio": {
        const lines = cleanRadio(body.lines) as Obj[];
        return body.all === true ? this.setRadio(lines) : this.addRadio(lines);
      }
      case "got": { // the typed calls it has: not handed over again
        const ids = new Set(Array.isArray(body.ids) ? body.ids : []);
        this.calls = this.calls.filter((c) => !ids.has(c.id));
      }
    }
  }

  /** The path grows with the positions passed on, so a second viewer gets it all in its hello. */
  private extendTrail(own: Record<string, unknown>): void {
    const { lat, lon } = own;
    if (typeof lat !== "number" || typeof lon !== "number") return;
    const ground = own.ground === true;
    const last = this.trail[this.trail.length - 1];
    // Lifting off or touching down is always a point.
    if (last && ground === this.trailGround
      && Math.abs(last[0] - lat) + Math.abs(last[1] - lon) < (ground ? TRAIL_STEP_GROUND_DEG : TRAIL_STEP_DEG)) return;
    this.trailGround = ground;
    this.trail.push([round5(lat), round5(lon)]);
    this.trail = thin(this.trail);
  }

  private broadcast(type: string, data: unknown): void {
    const text = JSON.stringify({ type, data });
    for (const ws of this.viewers()) {
      try { ws.send(text); } catch { /* closing; the runtime drops it */ }
    }
  }

  async current(): Promise<Status> {
    const s = await this.ctx.storage.get<Status>("status");
    if (!s || (s.active && Date.now() - Date.parse(s.updated_at ?? "") > STALE_MS)) return { ...(s ?? {}), active: false };
    return s;
  }

  async webSocketMessage(ws: WebSocket, message: string | ArrayBuffer): Promise<void> {
    if (message === "ping") { ws.send("pong"); return; }
    if (!this.ctx.getTags(ws).includes(DESKTOP)) return; // a viewer has nothing to say here ("POST /v1/live/say" has)
    try {
      await this.fromDesktop(ws, message);
    } catch (err) {
      if (!(err instanceof HttpError)) console.error(err);
      post(ws, "error", { error: err instanceof HttpError ? err.message : "Something went wrong on the server." });
    }
  }

  async webSocketClose(ws: WebSocket, code: number): Promise<void> {
    // 1005/1006 mean "no code given" and may not be sent back; answer those with a plain close.
    try { ws.close(code === 1005 || code === 1006 ? 1000 : code, "bye"); } catch { /* already closed */ }
    this.gone(ws);
  }

  async webSocketError(ws: WebSocket): Promise<void> {
    this.gone(ws);
  }

  /** A viewer left: the desktop stops sending the position when it was the last. */
  private gone(ws: WebSocket): void {
    if (!this.ctx.getTags(ws).includes(DESKTOP)) this.tellDesktops(this.viewers(ws).length);
  }
}

function post(ws: WebSocket, type: string, data: unknown): void {
  try { ws.send(JSON.stringify({ type, data })); } catch { /* closing; the runtime drops it */ }
}

function room(env: Env, auth: Auth): DurableObjectStub {
  return env.LIVE.get(env.LIVE.idFromName(auth.user.id));
}

function send(env: Env, auth: Auth, method: string, path: string, body?: unknown): Promise<Response> {
  return room(env, auth).fetch(`https://live${path}`, { method, body: body === undefined ? undefined : JSON.stringify(body) });
}

export async function put(env: Env, request: Request, auth: Auth): Promise<Response> {
  const status = cleanStatus(await readJson(request, MAX_STATUS));
  return send(env, auth, "PUT", "/status", { status, userId: auth.user.id });
}

export async function get(env: Env, auth: Auth): Promise<Response> {
  return send(env, auth, "GET", "/");
}

export async function frame(env: Env, request: Request, auth: Auth): Promise<Response> {
  return send(env, auth, "PUT", "/frame", cleanFrame(await readJson(request, MAX_FRAME)));
}

export async function map(env: Env, request: Request, auth: Auth): Promise<Response> {
  return send(env, auth, "PUT", "/map", cleanMap(await readJson(request, MAX_MAP)));
}

export async function radio(env: Env, request: Request, auth: Auth): Promise<Response> {
  const body = await readJson<{ lines?: unknown }>(request, MAX_FRAME);
  return send(env, auth, "POST", "/radio", cleanRadio(body.lines));
}

export async function alert(env: Env, request: Request, auth: Auth): Promise<Response> {
  return send(env, auth, "POST", "/alert", { alert: cleanAlert(await readJson(request, MAX_STATUS)), userId: auth.user.id });
}

/** A radio call from the phone or the website's Flight Tracker, for the desktop to transmit. The website signs in
 * with its cookie, which a browser sends by itself: only the site's own pages may send one that way. */
export async function say(env: Env, request: Request, auth: Auth): Promise<Response> {
  if (auth.viaCookie && !allowedOrigin(env, request.headers.get("Origin"))) throw new HttpError(403, "Not from this site.");
  const call = cleanCall(await readJson(request, 8 * 1024));
  await limit(env, `say:${auth.user.id}`, 120, 3600);
  return send(env, auth, "POST", "/say", call);
}

/** A transmission's audio from the desktop, for the phone and the Flight Tracker to play again. */
export async function putClip(env: Env, request: Request, auth: Auth, id: string): Promise<Response> {
  const body = cleanClip(id, await request.arrayBuffer());
  return room(env, auth).fetch(`https://live/clip/${id}`, { method: "PUT", body });
}

/** One to play: the website's (with its cookie, from its own pages) or the phone's. */
export async function getClip(env: Env, request: Request, auth: Auth, id: string): Promise<Response> {
  if (!CLIP_ID.test(id)) throw new HttpError(400, "That isn't a transmission's id.");
  if (auth.viaCookie && request.headers.get("Origin") && !allowedOrigin(env, request.headers.get("Origin"))) {
    throw new HttpError(403, "Not from this site.");
  }
  return room(env, auth).fetch(`https://live/clip/${id}`);
}

/** The desktop picking up the calls waiting for it. */
export async function calls(env: Env, auth: Auth): Promise<Response> {
  return send(env, auth, "GET", "/calls");
}

export async function putConnect(env: Env, request: Request, auth: Auth): Promise<Response> {
  return send(env, auth, "PUT", "/connect", cleanConnect(await readJson(request, MAX_STATUS)));
}

export async function getConnect(env: Env, auth: Auth): Promise<Response> {
  return send(env, auth, "GET", "/connect");
}

export async function airports(env: Env, request: Request, auth: Auth): Promise<Response> {
  const body = await readJson<{ airports?: unknown }>(request, MAX_AIRPORTS);
  return send(env, auth, "PUT", "/airports", cleanAirports(body.airports));
}

export async function socket(env: Env, request: Request, auth: Auth): Promise<Response> {
  // The website's Flight Tracker signs in with the cookie, which a browser sends by itself: only the
  // site's own pages may open the socket that way (the app and the phone use a bearer token).
  if (auth.viaCookie && !allowedOrigin(env, request.headers.get("Origin"))) throw new HttpError(403, "Not from this site.");
  return room(env, auth).fetch(new Request("https://live/ws", request));
}

/** GET /v1/live/desktop: the app's one connection for the flight. With its token only, never a browser's cookie. */
export async function desktop(env: Env, request: Request, auth: Auth): Promise<Response> {
  if (auth.viaCookie) throw new HttpError(403, "For the LocalTC app.");
  const headers = new Headers(request.headers);
  headers.set(UID_HEADER, auth.user.id);
  headers.delete("Authorization");
  return room(env, auth).fetch(new Request("https://live/desktop", { method: "GET", headers }));
}

export async function addPushToken(env: Env, request: Request, auth: Auth): Promise<Response> {
  const body = await readJson(request);
  const token = str(body.token, "Token", 200);
  if (!/^[0-9a-fA-F]{32,200}$/.test(token)) throw new HttpError(400, "That isn't an APNs device token.");
  await env.DB.prepare(
    `INSERT INTO push_tokens (token, user_id, platform, created_at) VALUES (?1, ?2, 'ios', ?3)
     ON CONFLICT(token) DO UPDATE SET user_id = excluded.user_id`,
  ).bind(token.toLowerCase(), auth.user.id, now()).run();
  return json({ ok: true });
}

export async function removePushToken(env: Env, auth: Auth, token: string): Promise<Response> {
  await env.DB.prepare("DELETE FROM push_tokens WHERE token = ?1 AND user_id = ?2").bind(token.toLowerCase(), auth.user.id).run();
  return json({ ok: true });
}

let providerToken: { jwt: string; at: number } | null = null;

/** Send an alert to every iPhone signed in to the account. Off until the APNS_* settings exist. */
async function notify(env: Env, userId: string, push: { title: string; body: string }): Promise<void> {
  if (!env.APNS_TOPIC || !env.APNS_KEY_ID || !env.APNS_TEAM_ID || !env.APNS_PRIVATE_KEY) return;
  const { results } = await env.DB.prepare("SELECT token FROM push_tokens WHERE user_id = ?1").bind(userId).all<{ token: string }>();
  if (!results.length) return;
  // Apple wants a new provider token at most every 20 minutes and at least every hour.
  if (!providerToken || Date.now() - providerToken.at > 40 * 60_000) {
    const jwt = await es256Jwt(env.APNS_PRIVATE_KEY, { kid: env.APNS_KEY_ID }, { iss: env.APNS_TEAM_ID, iat: Math.floor(Date.now() / 1000) });
    providerToken = { jwt, at: Date.now() };
  }
  const payload = JSON.stringify({ aps: { alert: push, sound: "default", "thread-id": "flight" } });
  for (const { token } of results) {
    const res = await fetch(`https://${env.APNS_HOST ?? "api.push.apple.com"}/3/device/${token}`, {
      method: "POST",
      headers: { authorization: `bearer ${providerToken.jwt}`, "apns-topic": env.APNS_TOPIC, "apns-push-type": "alert",
        "apns-priority": "10", "content-type": "application/json" },
      body: payload,
    });
    if (res.status === 410 || res.status === 400) {  // the app was deleted, or the token is for another build
      await env.DB.prepare("DELETE FROM push_tokens WHERE token = ?1").bind(token).run();
    }
  }
}
