# _https://buymeacoffee.com/petey1_

<p align="center">
  <img src="docs/images/banner.svg" alt="LocalTC: air traffic control and a copilot for Microsoft Flight Simulator 2020 and 2024" width="100%">
</p>

<p align="center">
  <a href="https://github.com/duckiest428/LocalTC/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/duckiest428/LocalTC?style=for-the-badge&color=2fbf71&label=release"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white">
  <img alt="MSFS 2020 and 2024" src="https://img.shields.io/badge/MSFS-2020%20%7C%202024-1f6feb?style=for-the-badge">
  <img alt="Free forever" src="https://img.shields.io/badge/price-free%20forever-2fbf71?style=for-the-badge">
  <a href="LICENSE"><img alt="AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-555?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="https://github.com/duckiest428/LocalTC/releases/latest/download/LocalTC-Setup.exe"><b>⬇️ Download for Windows</b></a>
  &nbsp;·&nbsp;
  <a href="https://localtc.tech">🌐 Website</a>
  &nbsp;·&nbsp;
  <a href="CHANGELOG.md">📝 What's new</a>
  &nbsp;·&nbsp;
  <a href="https://localtc.tech/dashboard#support">💬 Support</a>
  &nbsp;·&nbsp;
  <a href="https://buymeacoffee.com/petey1">☕ Buy me a coffee</a>
</p>

<p align="center"><a href="#for-pilots"><b>For pilots</b></a> · <a href="#for-developers"><b>For developers</b></a></p>

---

<a id="for-pilots"></a>

# ✈️ For pilots

**LocalTC gives Microsoft Flight Simulator 2020 and 2024 air traffic control you can actually talk to.** Press your
push-to-talk key, make your call the way a real pilot would, and a controller answers, from clearance delivery
to the gate. Every station is a different person with their own voice. You get a first officer on the intercom
too.

It runs on your own PC, works offline, and costs nothing. There's no subscription and no catch.

<p align="center">
  <img src="docs/images/radio.jpg" alt="The radio log: Vancouver Clearance and Ground, the pilot's calls and readbacks, other traffic on the frequency" width="100%">
  <br><sub><i>A real flight out of Vancouver: the clearance, the taxi, your readbacks and the other traffic on the frequency.</i></sub>
</p>

## ✨ What you get

<table>
<tr>
<td width="50%" valign="top">
<h3>🗼 Real controllers</h3>
<p>Clearance, ground, tower, departure, centre, approach. SIDs and STARs, vectors kept clear of the terrain, approaches, holds with an expected further clearance time, conditional clearances ("behind the landing A320, line up and wait behind"), shortcuts and reroutes around weather and restricted airspace, sequencing and handoffs, in real FAA or ICAO phraseology, for IFR and VFR. Get a readback wrong and they'll catch it.</p>
</td>
<td width="50%" valign="top">
<h3>🎙️ Just talk</h3>
<p>Hold a key or a yoke button and speak naturally. Speech recognition runs on your PC. Typing a call works too.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>🧑‍✈️ A copilot beside you</h3>
<p>Callouts, warnings for turbulence, wind shear, ice and fuel, and the arrival's restrictions, all over the intercom. Hand it the radios and it flies the comms for you. Behind the door, a cabin crew makes the announcements in the airline's own languages and brings you a coffee when you ask.</p>
</td>
<td valign="top">
<h3>📻 It sounds like a radio</h3>
<p>Static, squelch and a voice for each station that stays the same all flight. Other aircraft talk on the frequency. Every controller with the accent of where they are, from the <a href="docs/voices.md">LocalTC voice library</a> on your PC.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>🗺️ A live map that explains ATC</h3>
<p>Your aircraft, the route, AI traffic, the airports around you, and who controls which airspace. You can see where each handoff will happen before it does. VFR mode shows terrain and airspace classes.</p>
</td>
<td valign="top">
<h3>📒 Logbook, replays and Wrapped</h3>
<p>Every flight is logged with its landing rate. Replay it with the whole radio transcript, share a flight card, and look back on your month or year in Wrapped.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>📱 iPhone companion and web tracker</h3>
<p>COM1, COM2 and the copilot on your phone, plus a live tracker on <a href="https://localtc.tech">localtc.tech</a> for friends to follow along. Both are optional.</p>
</td>
<td valign="top">
<h3>🔒 Yours, offline</h3>
<p>Everything runs on your PC. A cloud language model or cloud voice is optional and uses your own key. Nothing goes through a LocalTC server.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>📋 An EFB</h3>
<p>The briefing (METAR, TAF, NOTAMs), the plan with its fuel and weights, the airport and its gates, charts from <a href="https://chartfox.org">ChartFox</a>, the copilot's checklists, a scratchpad, Airport Ops and achievements, in the app and on your phone.</p>
</td>
<td valign="top">
<h3>🌦️ The real world, optional</h3>
<p>SIGMETs, the weather radar, real NOTAMs, TFRs and restricted areas on the map and worked to by ATC, each with where it's from and how old it is. Free sources; some want a free key of your own.</p>
</td>
</tr>
</table>

## 🧑‍✈️ Aircraft the copilot knows

The copilot gives its callouts and warnings in any aircraft. Its hands (the flaps, gear, lights, autopilot knobs,
altimeters, transponder, seatbelt sign) and its checklists depend on the aircraft:

| Aircraft | The copilot's hands | Checklists |
|---|---|---|
| Airbus A320neo (the sim's own), A319, A321 | ✅ the sim's controls | Airbus A320 family normal checklist |
| Fenix A319 / A320 / A321 | ✅ its own cockpit controls | Airbus A320 family normal checklist |
| FSLabs A319 / A320 / A321 | ✅ its own cockpit controls, step by step | Airbus A320 family normal checklist |
| FlyByWire A32NX | ✅ the sim's controls | ✅ its own (from its EFB) where its version has them, else the A320 family's |
| FlyByWire A380X | ✅ its own controls | ✅ its own (from its EFB) |
| Headwind A330-900 | ✅ its own controls | ✅ its own (from its EFB) |
| iniBuilds A330-200 / A330-300 | ✅ its own FCU knobs and switches | Airbus widebody normal checklist |
| Airbus A350-900 / -1000 | ✅ the sim's controls (some knobs are yours: it says which) | Airbus widebody normal checklist |
| Boeing 737 MAX (the sim's own) | ✅ the sim's controls | Boeing 737 normal checklist |
| Boeing 737 (PMDG and others), 747, 777 | the sim's standard controls, where the aircraft follows them | Boeing 737 / 747 / 777 normal checklist |
| Boeing 787 | the sim's standard controls | ✅ the sim's own 787 checklist |
| Synaptic A220 | the sim's standard controls | ✅ its own |
| Any aircraft with the sim's own checklists | the sim's standard controls | ✅ the sim's own |
| Anything else (a Cessna, a business jet ...) | the sim's standard controls | none: the copilot doesn't make one up |

"Its own" means the add-on's own checklists, read from where it's installed on your PC; a family's normal checklist is
the manufacturer's published one, used when the add-on brings none. Ask the copilot for a checklist by name ("before
start checklist"), or let it offer each when it's due.


<p align="center">
  <img src="docs/images/map.jpg" alt="The Live Map in flight: the departure and centre airspace, the tower's zone, the route and the aircraft climbing out" width="100%">
  <br><sub><i>The Live Map with ATC zones: climbing out with Vancouver Departure, the centre's boundary ahead.</i></sub>
</p>

## 🛫 How it works

<p align="center"><img src="docs/images/how-it-works.svg" alt="You speak, Whisper hears you on your PC, the ATC engine decides, a voice answers over the radio" width="100%"></p>

The controllers' decisions come from a rules engine that follows real procedures, not from a chatbot. A small
language model helps understand calls phrased in your own words. Everything it produces is checked against the
script: every number, runway and route.

## 🚀 Get started in three steps

1. **[Download LocalTC-Setup.exe](https://github.com/duckiest428/LocalTC/releases/latest/download/LocalTC-Setup.exe)**
   and run it. It needs no admin rights. Windows may warn about an unknown publisher (the installer isn't
   code-signed): choose **More info → Run anyway**.
2. **Let it set up.** The setup installs LocalTC with everything it needs to start, without downloading anything.
   When LocalTC opens, its setup guide picks the right speech and language models for your PC and downloads
   them once. After that, flights work offline.
3. **Open LocalTC** from the desktop, press **New Flight** to import your **SimBrief** plan (or type one in), load
   up in MSFS 2020 or 2024, and press **Start**. Hold **Right Ctrl** and call clearance.

> [!TIP]
> New to talking to ATC? **Getting Started**, at the bottom of the app, walks you through your first flight call
> by call.

### What you need

| | |
|---|---|
| 🖥️ **System** | Windows 10 or 11 with Microsoft Flight Simulator 2020 or 2024 |
| 🎧 **Audio** | A microphone and speakers or a headset |
| 💾 **Disk** | About 3 GB for the speech and language models (downloaded once) |
| ⚡ **Hardware** | Any PC that runs MSFS. An NVIDIA card makes speech recognition faster and more accurate. |

Updates are checked once a day and install with one click, never during a flight
(Settings → Updates).

## 🔊 Voices

**The LocalTC voice library**: every controller speaks English with the accent of where they are. French at Charles
de Gaulle, German in Frankfurt, Japanese at Haneda, Indian in Delhi, Arabic in Dubai, Australian in Sydney: 33
accents, with every country in one of them. The other crews sound like their airline (an Air France crew is French at
JFK too). It runs on your PC (Kokoro-82M, a 337 MB download with the other models); until it's downloaded, Piper
speaks, with the same accents.

Hear any accent in **Quick Settings → Models → Voices**. The copilot talking with you in your language speaks it with
the library's voices (German, French, Spanish, Italian, Portuguese, Polish) or that language's own (Dutch, Swedish,
Russian, Chinese: a woman's and a man's, downloaded once).
More in [docs/voices.md](docs/voices.md).

## 🔐 Privacy

- **Local by default.** Speech recognition, the voices, ATC, the copilot and the language model all run on your
  PC.
- **Cloud is opt-in, with your own key.** Turn on a cloud language model or cloud voice and your transmissions go
  from your PC straight to the provider you picked, and to no one else.
- **The account is optional.** It copies your logbook to the website and feeds the phone and the live tracker.
  It never sends voice, recordings or settings. Details are on the [privacy page](https://localtc.tech/privacy).

## ❓ FAQ

<details>
<summary><b>Is it really free?</b></summary>

Yes. LocalTC is open source (AGPL-3.0) with no paid tier. If it made a flight better, you can
[buy the developer a coffee](https://buymeacoffee.com/petey1).
</details>

<details>
<summary><b>Do I need to know real ATC phraseology?</b></summary>

No. Standard phraseology works best, but the language model understands calls in your own words.
**Getting Started** in the app shows you what to say, and the copilot can work the radio for you.
</details>

<details>
<summary><b>Does it work with add-on aircraft?</b></summary>

ATC works with any aircraft. The copilot's hands (flaps, gear, lights) depend on the aircraft. Where it can't
move an aircraft's switches, it calls them out for you instead.

**Copilot's hands, checked in MSFS 2024** (each control moved by the copilot and seen in the cockpit, parked at a
gate; engaging the autopilot and V/S can only be checked in flight and haven't been yet):

| Aircraft | Lights | Flaps | Speed / heading / altitude | Squawk, COM |
|---|---|---|---|---|
| Asobo A320neo (stock) | ✅ | ✅ | ✅ (turns the FCU knobs) | ✅ |
| Asobo A350 (stock) | ✅ | ✅ | ✅ (turns the FCU knobs) | ✅ |
| Fenix A319 / A320 / A321 | ✅ | ✅ | speed, altitude ✅; heading yours | squawk ✅, COM standby yours |
| FlyByWire A380X | ✅ | ✅ | ✅ | squawk ✅, COM standby yours |
| Headwind A330-900 | ✅ | ✅ | ✅ | ✅ |
| Boeing 737 MAX 8 (stock) | ✅ | ✅ | ✅ | ✅ |
| Boeing 747-8i (stock) | ✅ | ✅ | ✅ | ✅ |
| Boeing 787-9 (HorizonSim) / 787-10 (stock) | ✅ | ✅ | ✅ | ✅ |
| FSLabs A319 / A320 / A321 | ✅ | ✅ | ✅ (clicks the FCU knobs, V/S too) | COM ✅ (RMP 1); squawk not yet seen powered |

**In MSFS 2020** the same was checked with the Asobo A320neo (stock): lights, flaps, the FCU's speed, heading and
altitude knobs, squawk and both COM frequencies ✅ (2026-10-31).

The copilot works its own side: the radios, transponder, its own altimeter, and the gear, flaps and FCU when you ask.
The parking brake, the speedbrake lever (spoilers), the thrust, engaging the autopilot and the exterior lights are
yours: asked for one, it says "Your side." and leaves it.

"Yours": the copilot tells you it can't reach that one on this aircraft, rather than pretending. Another aircraft gets
the sim's standard controls, which most stock aircraft follow; if one doesn't, the copilot notices after two tries and
leaves it to you. A profile for it can be added (`src/localtc/crew/profiles/`, [docs/windows-session.md](docs/windows-session.md)).
</details>

<details>
<summary><b>Does it work offline?</b></summary>

Yes. After the first setup, everything runs on your PC. The cloud options are extras.
</details>

<details>
<summary><b>Does it replace MSFS's own ATC or VATSIM?</b></summary>

It's an alternative to MSFS's built-in ATC, for flying on your own. It isn't for shared online networks like VATSIM.
</details>

<details>
<summary><b>Something went wrong. How do I report it?</b></summary>

Turn on **Developer mode** in Quick Settings. Every flight is then recorded, **Mark** notes the moment it went
wrong, and **Export session** zips everything up to send through **Support & feedback**.
</details>

> [!NOTE]
> **Not there yet:** ground services (GSX and the like), a proper cabin crew, airline operations (dispatch,
> ACARS), careers and missions, shared ATC in multiplayer, and other sims.

<p align="center"><sub>Made for simmers who want the radio to feel real. ☕ <a href="https://buymeacoffee.com/petey1">Buy me a coffee</a></sub></p>

---

<a id="for-developers"></a>

# 🛠 For developers

The technical reference: installing from source, how the app and the ATC work inside, the layout of the code,
and testing. LocalTC runs only on Windows, but everything except the live sim bridge builds and tests on macOS
and Linux against recorded sessions. Where to start: [docs/architecture.md](docs/architecture.md).

## Installing, in detail

Download **[LocalTC-Setup.exe](https://github.com/duckiest428/LocalTC/releases/latest/download/LocalTC-Setup.exe)**
and run it. It needs no administrator rights and no git, and downloads nothing: it carries LocalTC, a Python of
its own and every package LocalTC needs, and installs them to `%LOCALAPPDATA%\Programs\LocalTC` (LocalTC in
`src\`, the Python in `runtime\`, the environment in `.venv\`) with the desktop and Start menu shortcuts. Windows
may warn that the installer is from an unknown publisher (it isn't code-signed): choose **More info → Run anyway**.

The rest is installed from the app, when it first opens (its setup guide) or any time in Quick Settings →
Performance: the models picked for this computer (Whisper, the voice, the language model), Ollama (the language
model's engine, installed with it), Whisper on an NVIDIA graphics card (the CUDA libraries, about 1 GB) and, if
Windows lacks it, Microsoft Edge WebView2 for the app's window. Each comes from its maker over HTTPS, and an
installer only runs once Windows has checked its signature (`src/localtc/components.py`).

**Updates:** the app checks GitHub once a day (Settings, the gear → Updates) and says when a new version is
out. Install it with one click, let it install itself when LocalTC closes, or turn the check off. It never
updates during a flight, and keeps the Python environment, recordings and downloaded models. What changed
is in [CHANGELOG.md](CHANGELOG.md).

**From source** (developers, or without the installer): clone LocalTC and double-click
**`Install LocalTC.cmd`** in its folder, or run `powershell -ExecutionPolicy Bypass -File install\install.ps1`.
Update a clone with `git pull`, then run it again.

It installs everything a flight needs, in one go, and can be run again safely:
- Python 3.12, via winget if you don't have Python yet.
- LocalTC, with Whisper, Piper and push-to-talk support, and the app window (Edge WebView2).
- CUDA support for Whisper if there's an NVIDIA card.
- Ollama.
- **The models, picked for this computer**: its RAM and graphics card choose the *light*, *balanced* or
  *quality* set, and downloads them. After that, flights work offline.
- **LocalTC** shortcuts on the desktop and in the Start menu.

Options: `-Quality light|balanced|quality` (instead of automatic), `-Cpu` (no GPU support), `-NoOllama` (grammar only).

On macOS/Linux (development against recordings): `./install/install.sh`.

## The app, in detail

Start **LocalTC** from the shortcut, or run `.venv\Scripts\localtc` with no command.

To open it in a browser instead of its own window — handy for working on the page itself, and the
only way on macOS or Linux — run `localtc app --port 8765 --browser`. With `--no-open` it prints the
address and waits, so you can point any browser at `http://127.0.0.1:8765/`. It listens on the
loopback address only; nothing on the network can reach it. The page runs without the sim: the
tabs, settings and airport lookup all work, and **Start** is what needs MSFS.

| Tab | |
|---|---|
| **ATC** | COM1/COM2 and the transponder at the top. The airport's frequencies: click one to tune COM1. Your callsign, destination, assigned squawk, altitude, runway or approach, the phase, and what ATC expects next. Below that, the radio log. |
| **Quick Settings** | Performance profiles and the models (language model, Whisper size, ATC voice), each with its speed, quality and size, a **Download** button and a voice **Preview**. Also the push-to-talk key (press **Change**, then the key), yoke button, microphone, speakers, volume and speed, the copilot, ATC options, and developer mode. |
| **Live Map** | Your aircraft and its track, AI traffic, the flight plan route and fixes, and the runways. Two maps, switched with **IFR / VFR**: it opens on your flight's rules and follows them when they change. **VFR** is terrain (OpenTopoMap) with the airspace class around each airport in view: Class B shelves, C, D, or an ICAO control zone or traffic zone, labelled ceiling over floor in hundreds of feet like a sectional (simplified sizes, not for real navigation). On the **IFR** map, **ATC zones** (on by default) draws who controls what: the enroute centres on your route, the departure and approach areas, each airport's Clearance, Ground, Tower and Dep/App, the tower's zone, and the stretch of final where approach clears you and sends you to tower. These are the same outlines ATC hands you over at, so the map explains every handoff; the one you're talking to and the one you're about to be sent to are highlighted. |
| **Airport Lookup** | Frequencies, runways (length, heading, ILS) and taxiways for any airport a flight has visited. During a flight, any other ICAO is fetched from the sim. |
| **Logbook** | Every live flight, kept on this computer: date, callsign, route, air and block time, the landing rate, and totals (hours, airports, distance, readbacks right). A map shows every airport and route flown; click a route to find its flights, or a flight to see its route. **Replay** rewatches a flight: the aircraft moving on the map with the whole radio transcript in step, a timeline to scrub, and speeds up to 64× (skipping the quiet stretches). |

- **New Flight**: import your latest **SimBrief** plan (username or Pilot ID), or type one in (**Manual**). Then **Save and start flight**.
- **Start / Stop** (top right) connects to MSFS (2020 or 2024, whichever is running) and runs ATC.
- **Talk**: hold your push-to-talk key (Right Ctrl by default) or the headset button next to the text box. You can also type a call and press Enter.
- **ATC** switch: ATC's voice on or off (text only). **Copilot** switch: the copilot works the radio with ATC.
- **Support & feedback** (Quick Settings): write to the developer from the app, signed in to the account. It's emailed on, and the answer comes to the account's address. The website's [Dashboard](https://localtc.tech/dashboard#support) has a Support section too.
- **Buy me a coffee** (top right): if LocalTC made a flight better. Click it once and it's gone for good.
- **Developer mode** (Quick Settings): every flight is recorded with its audio. **Mark** notes the moment something goes wrong, and **Export session** zips the recording, logs, settings and flight plan into your Downloads folder, ready to send.

### The logbook and the optional account

When a live flight ends, LocalTC writes a line to the logbook (`%LOCALAPPDATA%\LocalTC\logbook.db`):
airports, gates, runways, block and air time, distance flown, highest altitude, the vertical speed at
touchdown, and how many readbacks and alerts there were. It needs no account and nothing leaves the computer.
Turn it off with `[logbook] enabled = false`. Each line knows its flight's recording (`[recorder]`), which is
what the Logbook's **Replay** plays.

An **account is optional** (Settings (the gear) → Account). It copies those logbook lines to
[localtc.tech](https://localtc.tech/dashboard)'s Dashboard, where there are totals, a map of the airports and
routes, a live **Flight Tracker** for the flight you're flying (the same map as the app's Live Map: the ATC
zones, the route, the path flown, the traffic), an export and a delete button, and it feeds the companion app while you fly (the phase, the frequency tuned
and next, and ATC's last call). Only while the Flight Tracker or the companion app watches from away from your
PC's network (and you allow it) do your position, path, route, ATC zones, traffic and radio pass through the
server, held in memory and never stored; on the same Wi-Fi the phone talks to the PC directly. A flight's **replay** (its track and radio
transcript, no audio) goes up only when you upload it from the Logbook, or turn on "upload each flight's
replay"; then it plays on the Dashboard and in the companion app's Logbook too. **Share** makes a flight's
card public at a link (the route, the numbers and one radio line you pick), and **Wrapped** tells your week,
month or year of flying as a story, any of them back to your first flight; both need the account. **Stats and
metrics** (off until you turn it on) adds a few numbers from each flight (the northernmost and southernmost points,
equator and date-line crossings, fuel burned, top speed, night landings, time in cloud) and turns on the Dashboard's
**Stats** page: countries and passport stamps, airlines, flight lengths, the days you flew, and more. It never sends voice, recordings or settings. There's
no password: signing in emails you a 6-digit code to type in. The sign-in is then kept in Windows Credential
Manager (or the macOS Keychain), not in a file. The server is in
[`server/`](server/README.md).

Settings save as you change them, to `%LOCALAPPDATA%\LocalTC\settings.toml`. Only the changes from
`config/localtc.toml` are written, and the command line uses them too.

## Documentation

- [docs/architecture.md](docs/architecture.md): the pieces, the event bus, a transmission end to end, the app.
- [docs/phraseology.md](docs/phraseology.md): adding phraseology templates.
- [docs/state-machine.md](docs/state-machine.md): extending the phases and the dialogue for new scenarios.
- [docs/replay-format.md](docs/replay-format.md): a flight's replay (the Logbook's Replay, the Dashboard, the phone).
- [site/](site/): the project's website, published to GitHub Pages by `.github/workflows/pages.yml`.

## Layout

```
src/localtc/
  sim_api/     Event types, SimSource interface, session clock, unit decoding (pure; any OS)
  sim_bridge/  Live MSFS 2020 / 2024 bridge over SimConnect (ctypes; Windows only at runtime)
  bus/         In-process async pub/sub
  recorder/    Bus events -> timestamped JSONL + WAV sidecars
  replay/      ReplaySource: plays a recording through the SimSource interface
  atc_core/    ATC logic (any OS)
    airport/       runway/taxiway geometry, runway selection, taxi routing
    airspace/      the world's enroute centres and approach areas (CC BY-SA data; tools/make_airspace.py)
    route.py       the filed route: when the climb ends and where the descent begins
    phase/         flight phase detection from telemetry + geometry
    phraseology/   FAA speech formatting, typed slots, TOML templates (templates/*.toml)
    readback/      transcript normalizer, element extractors, intents, interpreter chain
    llm/           the model's two jobs: understanding (prompt, few-shot examples, checks) and phrasing
    engine.py      AtcEngine: the IFR dialogue, handle(event) -> events
    session.py     SessionState + JSON SessionSnapshot (the Phase 2 LLM's view)
    service.py     connects the engine to the bus
  airports/    JSON airport cache (%LOCALAPPDATA%\LocalTC\airports)
  llm/         Ollama client (standard library HTTP) and the edge-case evaluation (eval_cases.toml)
  copilot.py   the copilot: reads back, changes frequencies, makes calls
  scenario.py  offline scripted-pilot scenarios
  stt/         microphone, push-to-talk, Whisper
  tts/ dsp/    the voices (the voice library: Kokoro and its accents; Piper), the radio effect, audio out
  ui/          the app: local HTTP/SSE server, controller, static page (HTML/CSS/JS, Leaflet)
  flightplan.py  SimBrief import and typed flight plans
  models.py    model catalog, hardware profiles, downloads
  app.py       Wiring: config -> source -> bus -> engine, voice, recorder; LiveSession controls
  cli.py       `localtc app | run | record | replay | atc | setup | ...`
tools/         Script shortcuts, plus make_fixture.py for the synthetic test recording
tests/         Runs on any OS; tests/windows/ needs a live sim
```

**Dependency rules:**
- Only `app.py` may import `sim_bridge`.
- `sim_api` imports nothing else from LocalTC.
- `atc_core` only imports `sim_api`, `bus` and `airports`: no HTTP, no copilot. `lint-imports` and `tests/test_architecture.py` both enforce this. Everything except the bridge can be built and tested on a Mac against recordings.

## Setup

Requires Python 3.11+ (3.12 recommended).

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"      # Windows: .venv\Scripts\pip install -e ".[dev]"
```

or with uv:

```bash
uv sync --extra dev
```

## Usage

```bash
localtc replay tests/fixtures/pattern_short --speed 4     # play back a recording (any OS)
localtc inspect tests/fixtures/pattern_short              # summarize a recording
localtc record --print                                    # record a live session (Windows + MSFS 2020 or 2024)
localtc run --source replay --no-record --print           # run with config/localtc.toml

# ATC (Phase 1)
localtc phases tests/fixtures/ifr_kpae_kbfi --destination KBFI --cruise-ft 5000   # phase timeline
localtc atc --scenario tests/scenarios/ifr_happy_path.toml                        # scripted IFR flight, offline
localtc atc recordings/<session> --pilot recorded [--llm live]                   # your flight's calls, answered by today's ATC
localtc replay tests/fixtures/ifr_kpae_kbfi --atc --type --speed 20 \
    --destination KBFI --cruise-ft 5000                   # type pilot calls against a replay
localtc run --source live --type --destination KBFI --cruise-ft 5000              # fly it live (Windows)
localtc debug airport KPAE --json KPAE.json --raw KPAE.bin                        # live airport data diagnostics
```

With `--type`, each line you type is a pilot transmission on COM1, so tune COM1 in the sim first. The ATC engine answers whichever controller works that frequency.

A `TUNE` line shows which facility LocalTC thinks is on COM1. If a call goes unanswered, check that line. `no ATC on this frequency` means LocalTC doesn't know that frequency (for example center, which comes from `[atc] center_mhz`). There is no voice input yet: type in the same terminal window.

**Windows (PowerShell):** run commands as `.venv\Scripts\localtc ...`, or activate the environment first with `.venv\Scripts\Activate.ps1`. After pulling new code, rerun `.venv\Scripts\pip install -e ".[dev]"`.

Pick the source in `config/localtc.toml` (`[source] kind = "live" | "replay"`) or with `LOCALTC_SOURCE=live|replay`.

## Language model (Phase 2)

1. Install [Ollama](https://ollama.com/download) and pull the model: `ollama pull qwen3:1.7b` (before 0.6.1, `llama3.2:3b`). It runs locally; nothing leaves the machine.
2. `localtc llm check`: is Ollama running, is the model installed, how fast does it answer.
3. `localtc llm eval`: runs the seeded edge cases (`src/localtc/llm/eval_cases.toml`) against your model and shows what it got right, what it got wrong and how long it took.

Without Ollama, LocalTC logs a warning and runs on the grammar alone, exactly as in Phase 1. `--no-llm` does the same on purpose.

With qwen3:1.7b the edge cases (54 of them, several from real flights) take about 0.5 s per call on a graphics card and about 2 s on an idle CPU (llama3.2:3b, the model before it, passed 53 of 54 at 3 s). A CPU the sim is using is several times slower: the model runs on the graphics card unless `[llm] cpu_only` is on. If `llm check` shows slower answers on your machine, raise `[llm] timeout_s` and `budget_s`. Keep `base_url` on `127.0.0.1`: on Windows, `localhost` tries IPv6 first and adds about 2 s to every call.

**The grammar decides, the model only listens.** Every call goes to the grammar first. The model is asked only when the grammar can't place the call confidently among the ones expected right now, and it answers with a small JSON form: the kind of call, the intent, and the values the pilot said. It never talks to the pilot, never issues a clearance and never picks an instruction: the engine (the state machine) acts on the form exactly as on the grammar's reading. "Say again" only comes once the model couldn't make the call out either.

**What sends a call to the model** (the trigger is recorded with each call, `atc_core/llm/triggers.py`):
- nothing matched, or two requests that don't go together;
- a readback that isn't right: wrong, partial, or a number only nearly right;
- a request or question riding along with a readback ("cleared to land 34R, actually can we make that a low approach") the grammar can't place (one it can, it answers itself);
- a self-correction or hesitation ("sorry", "I mean", "uh", a word said twice);
- the callsign missing, garbled or one digit off;
- an altimeter given as STD or QNE;
- a call that makes no sense to this controller in this phase (a pushback request to a tower, a check-in on the ground);
- a word for something the grammar has no call for ("deviation", "icing");
- speech-to-text unsure of the words (confidence under 0.5), or of numbers in them (under 0.7).

A readback the grammar finds correct, and a request it matched confidently, never wait for the model.

**What the model is shown** (one snapshot per call, the same key order every time): the callsign, the phase, who the pilot is talking to and what kind of controller that is, what's cleared (altitude, heading, squawk, runway, approach), traffic called in the last few minutes, the last few exchanges on the frequency, and the readback expected. **It may only answer with intents that fit that controller in that phase** (`readback/expected.py`): the schema's list of intents is cut to them, so on approach "cleared ILS 34R" can't come back as a request for an IFR clearance. The answer only has to carry what the pilot said (no empty fields), which keeps it short: on a CPU that's the difference between 3 and 2 seconds.

**Its answer is checked before it's used:**
- The form must match the schema (Ollama enforces it). An answer that doesn't is retried once, with the problem named.
- **Every value must have been said.** A squawk, frequency or altitude that isn't in the pilot's words (after number normalization) makes the whole answer invalid.
- **The intent has to fit the words.** An altitude request needs a request word ("request", "could we", "higher") and an altitude word. A small model otherwise calls every check-in an altitude request.
- Readback values are compared with the same rules as the grammar, and a value the grammar heard wins over the model's. If the grammar recognized a readback, the model can't turn it into a request.
- On a timeout, a missing model or two bad answers, the grammar's result is used. There are two exceptions. A question with a clear topic word ("say the winds") is still answered. A call the model kept calling a request, where the pilot said "request", is declined as unsupported.

**Numbers speech-to-text nearly got** (`values_close`): a readback number one slip from the right one (a digit wrong, two swapped, one dropped or added: "135105" for 135.05, "5051" for squawk 5015) is "confirm squawk 5015" while speech-to-text wasn't sure of what it heard (confidence under 0.85), and "negative, squawk 5015" when it heard clearly (or the call was typed). A number nothing like the right one is "negative" with the right one. A right one is "readback correct" where ATC says so.

**When it's asked** (`[llm] understanding`): `fallback` (the default) asks only on the triggers above. `primary` asks it about every call except a readback the grammar already finds correct. The model shares the PC with the sim, so every call costs frames; `fallback` keeps that to the calls that need it.

**Patience** (`[llm] patience_s`): the model shares the PC with the sim, and one that answers in 2 s on an idle machine can take 8 in flight. A call the model missed the first deadline on (`timeout_s`), and that the grammar alone couldn't answer, gets one more try with up to `patience_s` (15 s) before ATC answers; meanwhile the radio log shows the controller thinking, and nothing is said on the radio. If even that finds nothing, a long call in your own words gets "roger", and anything else "say again": never silence. A readback the grammar could read (right, wrong or partly) is answered from that at once.

**Timing** (Quick Settings → ATC → Language model timing, or `[llm] timeout_s`, `budget_s`, `patience_s`): how long to wait for an answer, for all tries of one call, and for the second try. Longer is more patient with a busy PC; shorter answers sooner. **Whenever the model runs out of time, the app says so**: a notice on screen, a line in the radio log and an entry under the alerts, saying whether it's being asked once more or ATC answered without it.

**Cloud language model** (`[cloud]`, Quick Settings → Cloud language model; off by default, **recommended for quality**). A large model in the cloud reads your calls and words replies far better than a 3B one beside the sim, and gets the whole flight as context (`LlmRequest.context`: every fact the engine has, the route, both ATIS, the last half hour on the radio), where the local model keeps its lean, topic-gated facts. `localtc.llm.cloud` speaks the OpenAI chat API to each service:

| No key | Free key |
|---|---|
| Pollinations | Mistral (first: the most generous free limits), Groq, Google AI Studio (Gemini), Cloudflare Workers AI (key `ACCOUNT_ID:TOKEN`), NVIDIA NIM, SiliconFlow |

**Your own service** ("Your own (OpenAI-compatible)" in the same card; `[cloud] custom_url`, `custom_models`, `custom_name`): any service speaking the OpenAI chat-completions API, such as OpenAI, OpenRouter, Together, DeepInfra, a company gateway, or LM Studio, vLLM or llama.cpp's server on your PC or network. Give the address up to and including the version (`https://api.openai.com/v1`) and its models first to last. Its key, if it needs one, goes in the credential store like the others. It's tried before the rest unless `[cloud] order` names `"custom"` somewhere else. Over the internet the address must be `https://`; `http://` is only allowed on your PC or network.

When a flight starts, each keyed service's `/models` list is read and models it doesn't offer are dropped. A call walks the services in `[cloud] order` (Mistral first, Pollinations last), each service's models in turn. A model that answers 429 or 402 rests until its `Retry-After` (else 30 s, doubling to 10 min), the service's other models carrying on (a 429 with a limit of 0, a model the plan doesn't include, drops it); 5xx, a timeout or a non-JSON answer rests it the same way; a refused key takes out the service and a missing model only that model, for the flight. Each try gets at most half the remaining wait while others are left, and when every route has failed the local model can answer with its usual prompt (`local_fallback`, off by default). Answers go through the same checks as the local model's. Keys are kept in the system credential store, not the settings file. Qwen Chat's, Qwen Code's, Qoder's and OpenCode's own free tiers are only for their own apps (private endpoints), so they aren't used.

**LocalTC's traffic, EXPERIMENTAL** (`[traffic] enabled`, Quick Settings → ATC; off by default). SimConnect can't take over the sim's own traffic, so LocalTC flies its own: the real flights around (`traffic/feed.py`: positions from adsb.lol and adsb.fi in turn, every 6 s, each timed by the source's own clock; routes and unknown types from adsbdb.com, kept on this PC; free, no key), each created as a non-ATC aircraft (`AICreateNonATCAircraft_EX1`) with FSLTL's model of its type and airline when installed, else FSLTL's unpainted one of the type, else one of the sim's own (`traffic/models.py`), with its callsign set for ATC. Each is shown 30 s behind the real one (`[traffic] live_delay_s`), always between two positions known: a new one appears 30 s after it's first heard, and what it does next is known in time for the controllers to tell it. The bridge freezes it against the sim's physics the moment the sim makes it, where it was made, and moves it every frame close by (`sim_bridge/motion.py`: dead reckoning on its speed, climb and turn for up to a minute, on the ground at the ground's height under it), gear and lights as a crew has them; a new live position is eased in over as long as it takes never to look more than 10% faster or slower (3 to 20 s); the nose points along its path in the air (on the ground: its heading, kept while it's pushed back), it rolls into and out of turns at 5° a second up to the bank the turn takes, and on the ground it's carried on 8 s at most. One taxiing in at taxi speed within 150 m of a free stand ahead of it is rolled onto the stand's marker at a walking pace and stops there. One at a gate stands on the sim's parking spot; an arrival stays on its stand 45 minutes (or until it's heard moving again for its next flight), then goes. The gates have only the real aircraft; the cargo and GA ramps of the airport you're on the ground at (below 40 kt, never while flying) fill as busy as it is at that hour, 40 at most by default, one a second, nearest first (`[traffic] fill_gates` fills the gates too, with the airlines that fly there: `traffic/airlines.py`); the gate ATC gives you (and wherever you're parked) is kept clear. The controllers talk to the real flights as they do things, just before they do them (the live data is 30 s ahead of what's shown): delivery's clearance to the destination of its route, ground's push and start, taxi out (a route on the airport's taxiways to the runway in use) and taxi in, tower's line up, takeoff and landing, each heard on that controller's frequency; the sim's own chatter leaves LocalTC's aircraft alone. With you on the runway (cleared to land within 4 nm, lined up, rolling), a real arrival on short final for it is sent around, one already on it is taken away, and a real departure about to go onto it is held short, then lines up and goes once you're done, one at a time, 90 s apart, the way you went; on the ground, one taxiing at you stops and gives way until you're clear. Tower says so when you're on its frequency (a hold short at most once a minute). An arrival that goes quiet low on final (out of the receivers' sight) within 15 nm of you is landed by LocalTC until it's heard again. MSFS's own traffic still around is noticed and you're told to turn it off. `TrafficControlStatus` (recorded, and shown in Quick Settings) says how many are flying and parked, from where, and its last decisions. Everything LocalTC made goes when it's turned off, the sim disconnects or the flight ends; a replay has none (the live flights are today's). `localtc debug traffic --live` runs it against the sim for a while and checks each one against the real flight.

**Controllers with personalities** (`[atc] personalities`, on by default). Each station is a controller of its own, picked from the station's name (`atc_core/personality.py`: the role narrows the kind, the name picks one, so Denver Center is the same person every flight and in every replay): calm, formal, friendly, strict, hurried, dry or conversational. The kind sets their acknowledgement and "say again", how often they greet and sign off and with what, how a repeated mistake is corrected (`firmer`: "negative, I say again ..."), their sentence length and habits of speech, and their voice (pace and expressiveness on top of the role's). How busy the frequency is (transmissions in the last five minutes, traffic within 15 nm) makes any of them terser and quicker. The language model gets the controller's description (`LlmRequest.persona`, not part of the replay key) for the words it chooses; the same checks hold every value, runway, route, frequency and readback. The log names each controller as the flight meets them.

**CPU or graphics card** (`[llm] cpu_only`, off by default): on, the model runs on the CPU and leaves the graphics card and its memory to the sim; its timeouts are doubled to match. Turn it on (Quick Settings → ATC) on a machine with no video memory to spare.

**The sim first** (`[llm] sim_first`, on by default): LocalTC lowers Ollama's processes on this PC below the sim on the graphics card (Windows' GPU scheduling priority, the one OBS raises to record over a game) and on the CPU (not with `cpu_only`, where the model's whole work is), and has it read each prompt `num_batch` tokens at a time (128; Ollama's own is 512). A call was a burst of work at the sim's priority, and the sim's frames waited behind it; now Ollama's work fills the gaps between them. The answers are the same; a call can take a little longer, and ATC's wait follows how long calls take. Ollama starts a new process each time it loads a model: LocalTC lowers it at its next call (`llm/priority.py`).

**Room on the card** (`[llm] vram_check`, on by default): before the model loads with the sim running, LocalTC reads the graphics card's free video memory (`llm/vram.py`: DXGI for its size, Windows' GPU Adapter Memory counters for what every program uses). If the model (its size on disk plus 0.45 GB of context) wouldn't leave the sim 1.5 GB, or a sixth of the card if that's more, it loads on the CPU instead and the log says why. Ollama on its own fills whatever is free at that moment, which is what the sim was about to use. A model already on the card stays. The local model behind the cloud always loads on the CPU, since it only loads mid-flight.

**Standard pressure.** "We're on STD", "set to standard", "QNE" and "29.92" are understood. Up in the flight levels ATC reads your altitude as the flight level (pressure altitude), whatever the sim's altimeter setting says. Some airliners keep their own STD while the sim's setting stays on the local one, and that is not an altitude deviation.

**Phrasing** (`[llm] phrasing`): routine calls stay exactly as the templates say. The model only words replies with no template: answers the sim can't give (altimeter, wind, runway, squawk and assigned altitude come straight from sim data) and declined requests ("unable direct at this time, continue as filed"). The reply may not contain an instruction or approval ("cleared", "climb", "contact", "approved", ...) or any number that isn't in the facts it was given. Otherwise ATC says "unable".

**Recordings.** Every model call is recorded as an `llm_exchange` event: prompt, answer, outcome, latency. A replay reuses the recorded answers, so it behaves exactly like the flight did, without a model (`localtc replay ... --llm live` asks the model again instead). `localtc atc <recording> --llm live` runs the model offline against a recording.

## Voice

```bash
localtc run --source live --voice --destination CYQB --cruise-ft 12000   # hold Right Ctrl and talk
localtc voice devices                                                    # microphones
localtc voice test                                                       # talk; see what Whisper heard and how fast
localtc voice eval recordings/<session>                                  # re-transcribe a recorded flight
localtc voice eval                                                       # the 34 spoken edge cases
```

**Push-to-talk** (`[voice] ptt`):
- `keyboard` (default): hold `ptt_key` (Right Ctrl). It works while the sim has focus. On macOS, allow Input Monitoring for the terminal.
- `joystick`: a yoke or joystick button (`ptt_joystick`, e.g. `joystick:0:button:3`), bound through SimConnect.
- `enter`: Enter starts and stops a transmission in the LocalTC window. It needs no permissions, which makes it handy for testing.

The microphone stays open and keeps 0.3 s from before the key went down, so the first word isn't cut off. Each clip is saved in the recording (`audio/*.wav`) with its transcript. The quiet before and after the words is trimmed before Whisper hears it.

**Microphone** (`[voice] input_device`, `--mic`): blank uses the system's default input; the log names it at startup. If a transmission comes through silent, LocalTC reopens the microphone, so a default you change in Windows Settings > Sound > Input takes effect on the next press, without a restart. To pin one, give part of its name (`--mic "Headset"`; `localtc voice devices` lists them).

**Whisper** (`[voice] model`, `device`): `auto` picks `small.en` on an NVIDIA GPU and `base.en` on the CPU. On a MacBook Air CPU, base.en takes about 0.4 s for a transmission and small.en about 1.3 s, with fewer errors. With an NVIDIA card, `pip install -e ".[cuda]"` (the installer does this) gets small.en on the GPU. To compare models on your own voice, re-transcribe a flight: `localtc voice eval recordings/<session> --whisper-model small.en`. `localtc setup` downloads the model to `%LOCALAPPDATA%\LocalTC\models`.

**Aviation vocabulary** (`[voice] vocabulary`): Whisper is prompted with standard phraseology and this flight's names: callsign, stations, airports, every runway, and the local taxiways. It is never given the numbers ATC just assigned. Priming it with the expected squawk could make it "hear" the right one when the pilot said another, and hide a readback error. Known mishearings are corrected afterwards: "whole short", "decent and maintain", "1-2000" for one two thousand, and "12,000,000 minutes" for "12,000, one zero minutes". On the spoken edge cases the prompt halves the word error rate (51% to 25%).

**Into the parser.** A transcript goes to the same understanding path as typed text. ATC waits for it before answering, and it belongs to the frequency you keyed on, even if you switch before Whisper finishes. Whisper's confidence is a trigger: in `fallback` mode, a low-confidence transcript goes to the model even if the grammar parsed it. Push-to-talk with no speech gets no reply.

**Testing without a sim or a microphone.** `tests/fixtures/voice_kpae` is a recording of the KPAE departure flown by voice, made with macOS speech voices (several accents, radio filtering, cockpit noise; `tools/make_voice_fixture.py`). `tests/fixtures/voice_clips` holds the 34 edge cases, spoken. `pytest -m whisper -s` checks that the departure flies identically from Whisper's transcripts: every readback correct, each under 0.7 s. It also runs the spoken edge cases; with Ollama, 30 of 34 are understood.

## ATC's voice (Phase 4)

```bash
localtc tts say                                   # hear a tower transmission
localtc tts say "..." --station "Phoenix Approach" --out approach.wav
localtc tts devices                               # speakers and headsets
localtc run ... --no-tts                          # text only
```

ATC talks through **Piper** (the `piper-tts` package ships prebuilt wheels for Windows, macOS and Linux, so there's no separate binary to install). The voice is `en_US-libritts_r-medium`: one 80 MB download (`localtc setup`, or automatically on the first flight) with 904 speakers. Every station gets its own speaker, and the same one every time: Phoenix Tower never sounds like Phoenix Approach. The pool is the 40 speakers Whisper understood best reading ATC phraseology over the radio (`tools/pick_speakers.py`). Synthesis takes about 0.3 s for a 10 s clearance.

**The voice library** (Quick Settings → Models → Voices; [docs/voices.md](docs/voices.md)): Kokoro-82M, on your PC, more natural than Piper, slower: a 337 MB download, about 0.2-0.3 s of CPU work per second of speech. Each region's accent is LocalTC's own (`tts/accents.py`): espeak's English phonemes moved onto the sounds of the speaker's language, then spoken by voices of that language where Kokoro has them (`tts/library.py`). The words are put into aviation English first, the same for either voice, and each station is the same person whichever voice speaks. Until it's downloaded, or if it can't speak a line, Piper does, with the same accents; with neither, ATC is text.

**Radio effect** (`[tts] radio_effect`, `static`): band-pass 300-3000 Hz, radio-style compression with light overdrive, slow carrier fading, hiss, and a squelch burst at the end of each transmission. The copilot's calls are spoken too (`[tts] copilot`) in a pilot voice, band-limited but without static.

**Manner** (`tts/voices.py` `DELIVERY`): Piper's pace (`length_scale`), expressiveness (`noise_scale`) and rhythm (`noise_w`) are set per call, by who is talking. Tower is quick and clipped, centre slower and measured, ground conversational, and the ATIS flat and even like the recording it is. Each station gets a few percent of its own on top, the same every time. The words differ too. Each controller has a usual way of saying each instruction, all standard phraseology: "runway 06L, taxi via A4" at one field, "taxi to runway 06L via A4" at another; "contact Toronto Centre 135.55", or "on 135.55". A controller mostly keeps to its own habit, and now and then (12%) says it another correct way. What has to be read back never changes.

**Pacing.** Transmissions never overlap, and the ATC engine knows how long its words take, so it doesn't start the next call (or answer the copilot) until the frequency is quiet.

## ATIS and weather

MSFS doesn't give add-ons its ATIS or METARs, only the weather where the aircraft is, so LocalTC builds each airport's ATIS itself (`atc_core/atis/`), in the FAA format (JO 7110.65 2-9-3, the AIM) in the US and Canada and the ICAO one (Annex 11, Doc 4444) elsewhere, or as `[atc] phraseology` says.

**The weather** is sampled on or near the airport (until you get there, from an airport within 150 nm; the altimeter is the airport's own):
- **Wind**: calm, variable ("wind variable at 4"), gusts, and a direction varying 60 degrees or more ("variable between 240 and 300").
- **Visibility** in statute miles with fractions ("1 1/4") or, ICAO, metres and kilometres ("10 kilometres or more"); **RVR** when it's a mile or less.
- **Present weather**: rain and snow by how hard they fall (light, heavy), freezing rain and fog below zero, a thunderstorm for a downpour with strong gusts, fog, mist, haze, smoke.
- **Sky**: the clouds the aircraft flew through climbing out or coming down within 30 nm (few, scattered, broken, overcast, the ceiling), an obscured sky with a vertical visibility in fog, "sky clear" once it's been seen clear high enough; ICAO: clouds below 5,000 ft, "no significant cloud", CAVOK. The sim has no cloud report, so until the aircraft has seen them the sky is left out, which the FAA's ATIS may do anyway in good weather.
- **Temperature and dew point** (the sim has no humidity: the dew point is estimated from the visibility and precipitation), the **altimeter** (inches, or QNH in hectopascals), the ICAO **transition level**, and remarks: density altitude, the pressure rising or falling rapidly.

**The operations:**
- **Approaches and runways in use**, one approach per landing runway ("ILS runway 34R approach in use"), simultaneous approaches to parallel runways far enough apart ("simultaneous ILS approaches in use, runways 06L and 06R"), landing and departing runways, and "runway change in progress" after one.
- **Notices** (`[atc] notams`, on by default): the sim has none, so each airport gets a few ordinary ones per session: a taxiway closed or under construction, a runway closed (never the longest), an ILS or its glideslope out, approach or edge lights out, a VOR out, bird activity. ATC works to them: a closed runway is never used (and asking for it gets "unable, runway 16R is closed"), taxi routes go round a closed taxiway where there's another way, an ILS out isn't an approach, a glideslope out makes it the localizer approach.
- **Advisories from the weather**: low visibility procedures, low level wind shear, runway condition codes and braking action on a wet, snowy or icy runway, de-icing.
- **Separate arrival and departure ATIS** where a US airport has two frequencies (Denver, Los Angeles): each with its own letters, and ATC gives the one for your flight.

**The letter** advances with every new hourly observation (at 53 minutes past, even if nothing changed), with a change in the weather that matters between them, and with any change in the runways, approaches, notices or advisories, at most every 10 minutes. If you're on ground, tower or approach when it does, ATC tells you: "information Charlie is now current, altimeter 29.90".

**It's read on a loop** while it's tuned, with small differences in the wording each time round, the way a controller's recording sounds; the information is the same.

- **The runway in use and the approach come from the ATIS**, for taxi clearances and arrivals alike: ATC expects you to fly the approach the ATIS advertises for your runway (unless your aircraft can't fly it, or you ask for another). The runway only changes when the tailwind on it passes 5 kt.
- ATC uses it: a taxi clearance adds "information Charlie is current, altimeter 29.92" if you didn't report the current letter ("with information Charlie"). The takeoff clearance gives the wind and any cautions. Descents give the destination altimeter, and approach checks you have the current ATIS. The landing clearance adds cautions.

## Unscripted moments

The language model reads what you say, the engine decides, and the templates speak. So you can go off script and still get a real answer:

| You say | ATC |
|---|---|
| "request direct BLAKO" / "direct to the airport" | "cleared direct BLAKO" (read it back) |
| "request vectors (for the ILS 26)" | a heading to an 8 nm final, then the approach as usual |
| "could we get runway 16R" (on the ground) | a new taxi route to it, or "expect runway 16R"; "unable, wind ..." if the tailwind is over 10 kt |
| "we'd like the visual runway 26" (arriving) | "expect visual approach runway 26"; unable in low visibility |
| "request return to Paine" | the departure airport becomes the destination: "cleared direct Paine Field airport, maintain ..., expect ..." |
| "going around" (or a go-around without a word) | "fly runway heading, climb and maintain ..., contact approach", then a new approach |
| "moderate chop at 7,000" | "roger, thanks for the report" |
| "traffic in sight" / "looking" | "roger" / nothing |
| "request higher, 9,000" | climb (or unable on the approach) |
| a question it has no answer for | a short answer from the model, or "unable" |

And ATC starts things too (`[atc] unscripted`, on by default):

- **Traffic advisories** from the sim's real AI traffic within 5 nm and 1,200 ft that's converging: "traffic, two o'clock, four miles, opposite direction, 3,500, B738". Each airplane is called at most every 5 minutes, and never one that's just landing or taking off.
- **Altitude checks:** once you've reached your altitude, drifting 300 ft off it for 15 s gets "check altitude, maintain 5,000".
- **A quiet pilot:** an instruction nobody reads back gets "how do you read?" after 30 s, is said once more, then dropped.
- **Missed check-in:** switched to the new frequency and said nothing for 45 s? Departure or approach calls you first. Still on the old frequency 45 s after reading back a handoff? You're told again.
- **"Clearance on request, stand by":** clearance delivery sometimes needs a moment.
- **Taxiway names** come from the sim's scenery, which is sometimes wrong. With real gate names on, OpenStreetMap's taxiways name the ones the scenery leaves unnamed, and replace the scenery's name where a different real taxiway runs right along it (an airport's taxiways renamed since the scenery was made); names spelled out ("Charlie", "Delta3") are said as letters. A numbered taxiway ("A4") that the data has in two unconnected places, leading to different runways, isn't named. To correct an airport, put an `airport_fixes.toml` in the LocalTC data folder (next to `settings.toml`): rename a stretch of taxiway, or say which taxiway a runway's holding point is on. The format is in `src/localtc/atc_core/airport/airport_fixes.toml`, which ships Montreal's.
- **Gates** (`[atc] real_gates`, Quick Settings → ATC → "Real gate names", on by default): ground sends you to gates by the airport's real names ("Gate E9"), even where the scenery numbers its stands differently ("GATE 88"), and an international arrival goes to a gate that takes international flights. The names come from OpenStreetMap, downloaded once per airport the first time a flight plan names it, and kept for 60 days (`%LOCALAPPDATA%\LocalTC\gates`). Without a connection, or where OpenStreetMap has no gates, ATC uses the scenery's names.
- **ATIS source** (`[atc] atis_source`, Quick Settings → ATC): "hybrid" (default; "real" is the same) or "sim"; see below. **The destinations' weather**: the sim gives only the weather where the aircraft is, so in hybrid mode LocalTC fetches the departure's and the destination's latest METAR from aviationweather.gov (the US National Weather Service's free public service; only the airport codes are sent), every half hour while flying. ATC answers weather questions about a far airport from it and picks the runway and approach to expect from it; close in, the sim's own weather there takes over. Offline, ATC says a far airport's weather isn't available. The reports are recorded with the flight, so its replay decides the same way.
- **Real ATIS** ("hybrid" and "real"): US airports' digital ATIS from atis.info; elsewhere the airport's own digital ATIS from ATIS.guru (about 560 airports in 68 countries) (its runways, approaches and notes; the weather is the real METAR's, and the network's own notes, "submit your TOBT at vats.im", aren't read out). Only the airport codes are sent. Its letter and runways in use, spoken in LocalTC's words. A real report wins over the sim's weather however old it is: the ATIS is the real ATIS, else LocalTC's from the real METAR, and the sim's weather only where there's no real report at all; a real runway with a tailwind in the sim's wind isn't used. Each ATIS shows its source and age ("VATSIM ATIS 2150Z, 12 min old").
- **Runways** (`[atc] enforce_fpln_runways`, Quick Settings → ATC → "Enforce FPLN runway assignments", off by default): off, ATC gives the runways in use, from each airport's ATIS (or the best for the wind), whatever the flight plan says, as real controllers do. On, it gives the flight plan's departure and arrival runways (SimBrief's `plan_rwy`, or typed in), where the airport has them. A runway you ask for ("request runway 34R") wins either way.
- **Other traffic on the frequency** (`[atc] chatter`): now and then, when it's quiet, you hear the controller with other flights. "Westjet 452, runway 06L, cleared to land, wind 060 at 6", and the readback. They use the airport's own runway in use, wind and real taxi routes, and airlines that fly there. Nothing is behind them: no traffic is simulated, and nothing is for you to answer. They show dimmed in the radio log and never step on your own exchanges. Tower and ground are busiest; centres are quieter.
- **Callsigns** (`[atc] callsign_check`): a call with another flight's callsign ("Westjet 452", or your airline with another number) isn't answered as yours: "station calling Montreal Ground, say again your callsign". One digit off on a first call ("Air Canada 797" for 779) gets the same. Speech-to-text slips are fine ("Canada 779", "Air Canada 79"), and so is a readback without the callsign.
- **Radio range** (`[atc] radio_range`): an airport's frequencies reach only so far. VHF stops at the radio horizon, about 1.23 × (√ your height + √ the antenna's) nm. Within it, each kind of frequency works out to twice its FAA protected service volume (FAA Order 6050.32B):
  - ground and clearance: 3 nm protected, so a few miles
  - tower: 10, 15 or 30 nm by the size of the airport
  - approach and departure: 30-55 nm
  - ATIS: up to 60 nm

  Call a tower 60 miles away and nobody answers; the log says why ("Montreal Tower is 60 nm away; its radio reaches about 30 nm at this altitude"). Centres aren't limited: each works its whole airspace through remote sites.

**Climbing out.** Departure climbs an airliner to the top of its airspace (17,000 ft, or the filed level if lower) and hands it on. Each centre has its own usual step on the way up (FL230 to FL280). You get that, then your cruise once you're nearly at the step. Checking in on the way up gets "continue climb", and a handoff taken with "good day" and the station's name is taken, even without the frequency. With the sim paused, ATC doesn't call you; answers to your own calls still come.

The copilot answers these too ("looking", "loud and clear").

`localtc llm eval` had 48 cases then, including the new requests: all 48 passed with llama3.2:3b, at about 1.2-1.7 s per call.

## Readback strictness

Exact readbacks pass. A wrong value gets "negative, ..." and a missing one "read back ...". A value that's probably right but misheard or misspoken gets **"confirm ..."**: a frequency missing a digit ("12.1" for 120.1), "1508" for 1,500, or "08 left" for runway 08. Answer "affirm" or read it again. Self-corrections count: "cleared to land 08 left, correction 08" is fine.

## The flight console

`localtc run` prints the radio, not the plumbing: ATC's words wrapped under the station name, your transmissions, COM1 changes, ATIS, phase changes, readback results and alerts. Timings, language model calls and push-to-talk edges go to `%LOCALAPPDATA%\LocalTC\logs\localtc.log`. `-v` shows them on the console, and `--events` prints the raw event stream.

## Copilot

```bash
localtc run --source live --copilot full --destination CYQB --cruise-ft 12000     # it works the radio
localtc run --source live --copilot assist --type --destination CYQB              # you talk, it reads back
localtc atc tests/fixtures/real_cyul --copilot full --destination CYQB --cruise-ft 12000 \
    --callsign DP69 --airports tests/fixtures/airports_real                         # the same, offline
```

- **assist:** reads back every instruction and tunes COM1 whenever ATC hands you off. You make the requests and check-ins.
- **full:** also makes every call itself: IFR clearance, taxi, ready for departure, check-ins, final, clear of the runway.

It tunes COM1 through SimConnect (`COM_RADIO_SET_HZ`). Two-decimal frequency names are the 25 kHz channel ("120.42" is 120.425). If the aircraft doesn't follow, the copilot retries once and then logs a `copilot` alert and skips the call. It won't say the same thing a third time in a row.

### The intercom: the copilot as Pilot Monitoring

A second key talks to the copilot instead of ATC (`[voice] intercom_key`, Right Alt by default, or a yoke button
with `intercom_joystick`; Quick Settings → Copilot). It hears you on the same microphone and answers in a dry
headset voice, never over the radio. The **IC** button holds the intercom from the app, and **COPILOT** sends typed
words to the copilot instead of transmitting them.

It works the aircraft through SimConnect and says so once the sim shows it ("Flaps 2."), or that it didn't take:

| Say | It does |
|---|---|
| "gear down", "gear up" | the gear |
| "flaps one" (A320: "one plus F"), "flaps full", "flaps up" | the flaps, named the way the aircraft names them |
| "landing lights on", "strobes off", "beacon on", "taxi lights", "nav lights", "logo lights" | the lights |
| "arm the spoilers", "speedbrakes extend" / "retract" | the spoilers |
| "autopilot on" / "off", "autothrottle on", "heading mode", "nav mode", "approach mode", "altitude hold", "vertical speed mode", "level change" | the autopilot |
| "set heading 270", "altitude 10,000", "flight level 240", "speed 250", "vertical speed minus 1,500" | the autopilot's settings |
| "squawk 4521", "tune 121.9", "standby 118.7", "swap" | the transponder and COM1 |
| "altimeter 29.92", "QNH 1013", "standard", "parking brake set" / "release" | the rest |

Several in one breath work ("gear down, flaps three, landing lights on"). It refuses what isn't safe, with the reason:
gear up on the ground or without a positive rate, flaps or gear above their limit speeds (from the aircraft's profile),
any flap change on the takeoff roll, speedbrakes below 1,000 ft, the parking brake while moving. It asks you to
"confirm" first for an emergency squawk, a squawk other than ATC's, an altitude other than the one ATC cleared, and
the autopilot off below 500 ft. A radio call said on the intercom by mistake is offered to be sent.

The copilot's voice is female, male or either (`[crew] voice_sex`, eight voices each with `voice_pick`); it uses the
same voice for its readbacks on the radio.

**It speaks first.** The copilot watches the sim and ATC and says what a Pilot Monitoring says, unasked: a greeting
with the route and the fuel against the SimBrief plan, the ATIS, "call for the clearance when you're ready", checklist
and briefing prompts; on the roll "one hundred knots" (Airbus; "eighty" otherwise), V1 and rotate from the plan's
speeds or the aircraft's own, "positive rate"; "one thousand to go", ten thousand, the transition; the handoffs; top
of climb and of descent, the destination's ATIS, "localizer alive"; on approach "one thousand, stable" (or what isn't),
minimums, "spoilers", the rollout call; and a summary at the gate. It warns of what's unsafe: config on the roll, a
runway ahead without a clearance, gear not down at 1,000 ft, not cleared to land at 500 ft, a stall or overspeed, flap
and gear speeds, an engine failure, the altitude or heading off what ATC gave, a readback or handoff missed, traffic
closing, low fuel. Every call has its trigger, says once (or again only after a pause, and not more than twice), and
never talks over ATC or you; safety calls cut in.

- `[crew] verbosity`: `quiet` (safety only), `standard` (callouts, relays and reminders) or `chatty` (status updates
  too). Below 10,000 ft it never chats. Say "quiet please", "keep me posted" or "normal callouts" mid-flight.
- `[crew] hands = "pm"`: it works its own side as it calls it: the next frequency in standby, the transponder code, the
  altimeter at the transition, gear up on positive rate and the flaps on schedule after takeoff, the cleared altitude
  and heading, the flaps up after landing. The captain's side (parking brake, engines, the autopilot, the exterior
  lights, flaps for takeoff and landing) it never touches; it says when something there is missed. `"calls"`: it
  touches nothing.
- "before takeoff checklist" (or "run the checklist") reads one against the aircraft, setting its own side and holding
  on anything of yours that isn't right; "brief" gives the departure or arrival briefing; "status" the fuel, distance
  and ETA.
- It also watches for turbulence (from the load factor), wind shear below 1,500 ft and ice; reads the destination's and
  alternate's ATIS for the weather ahead (the sim gives nothing along the route); suggests step climbs (asking ATC
  itself when it works the radio); checks the STAR's restrictions from the sim's navdata while descending via it; asks
  "field in sight?" on the way in to a visual; confirms the autobrake and calls the reversers; says when you leave the
  taxi route; and on an emergency, engine failure or low fuel names the nearest suitable airports. `[crew] repeat_atc`
  (chatty only) has it say ATC's instruction back to you before your readback.
- From the phone or the website's full-screen Flight Tracker (the INT channel beside COM1 and COM2), typed lines go to
  the copilot on the intercom instead of ATC. The phone can take them by voice too (the microphone in the message box).
- `[ui] replay_audio` (Quick Settings → ATC voice → Play buttons): a play button on each transmission in the app, on the
  phone and on the website, ATC and the copilot as heard and you as the microphone took you. Kept in memory only.

**Aircraft profiles** (`src/localtc/crew/profiles/*.toml`, and your own in `%LOCALAPPDATA%\LocalTC\profiles`, which win)
name the flap detents, the placard speeds, and any action an add-on wants sent another way: its own key event, or an
L:var, the autobrake's positions and whether it has reversers. The stock A320neo has one; everything else gets the sim's standard key events. Add-on aircraft that
ignore those (PMDG, Fenix) need a profile of their own; until then the copilot says when a command didn't take.

### The cabin crew

`[cabin]` (Settings → Cabin crew; the setup guide asks): a cabin manager who follows the flight from what the aircraft
does, on airline flights and in airliners. Boarding music and the welcome at the gate; boarding complete on the
interphone when you switch the beacon on; the doors armed; the welcome (the flight time, the airline's loyalty members,
who's running the cabin) and the safety demonstration with the aircraft's own exits during the taxi; "cabin secure for
takeoff"; the seatbelt sign announced when you switch it off and back on; a call before the service, then the trolley;
the descent with the destination's local time, weather and a word about the city; "cabin secure for landing"; the
welcome to the city, the doors to manual, the goodbye. Each crew member words them their own way, and for the moment:
night or morning, a delay, a full or half-empty cabin, the weather, a short or long flight, a bumpy one. The crew is the airline's:
names and English from its country, and the announcements in its languages (Air Canada English and French, Lufthansa
German and English) with English repeated when `english_too` is on. `crew` picks who leads the cabin: claire
(polished), jamie (cheerful), grace (warm), daniel (brisk), sophie (the storyteller), or auto.

On the intercom, start with "cabin", "cabin crew", "purser" or their name: "cabin, a coffee please, white, one sugar",
"cabin, how many on board?", "cabin, prepare for landing", "cabin, turbulence in five minutes", "cabin, we've got a
twenty minute delay", "cabin, tell the passengers we're number two for departure". Words starting "Ladies and
gentlemen" are your own announcement. The copilot never answers what's for the cabin. The crew's announcements,
calls, chimes and music have their own slider on the mixer (Cabin).

## Live bridge setup (Windows)

1. **Nothing to install.** LocalTC talks SimConnect to the sim itself (`live.connection = "builtin"`, the default),
   over the sim's own local pipe, or the ports in its `SimConnect.xml`. To go through the MSFS SDK's `SimConnect.dll`
   instead, set `live.connection = "dll"`; it's then found in this order:
   1. `live.dll_path` in the config
   2. `LOCALTC_SIMCONNECT_DLL`
   3. `%MSFS2024_SDK%\SimConnect SDK\lib\SimConnect.dll` (or `%MSFS_SDK%`, MSFS 2020's)
   4. `C:\MSFS 2024 SDK\SimConnect SDK\lib\SimConnect.dll`, then `C:\MSFS SDK\...` (the installers' default locations)
   5. `.\SimConnect.dll`
2. **Connection.** The default local named pipe needs no setup. If connecting fails, check `SimConnect.xml`:
   - Steam: `%APPDATA%\Microsoft Flight Simulator 2024\` (MSFS 2020: `%APPDATA%\Microsoft Flight Simulator\`)
   - MS Store: `%LOCALAPPDATA%\Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache\` (MSFS 2020:
     `Microsoft.FlightSimulator_8wekyb3d8bbwe`)
   - If a leftover `simconnect_ws.exe` is still running after the sim closed, end it in Task Manager.
3. **Mute the built-in ATC.** SimConnect can't disable it. In MSFS, set Sound → Character voices to 0 and turn off ATC subtitles and assistance.

On connect, LocalTC logs the sim version (major 12 = MSFS 2024, 11 = MSFS 2020), shows it in the status, and saves it in
each recording header. Both sims answer the same client; what MSFS 2020 hasn't, LocalTC does another way: its AI
aircraft are made by the calls before 2024's (a 2020 title is the model and livery in one), its installed aircraft (for
LocalTC's traffic) are read from its packages' `aircraft.cfg`, and the taxi guidance's package goes in its Community
folder as in 2024's. The few variables 2020 doesn't know (`AMBIENT IN SMOKE`, `LIVERY NAME`, the approaches'
`IS_RNPAR`) only lose themselves.

## ATC (Phase 1)

**Flight phases** come only from telemetry and airport geometry (see `atc_core/phase/detector.py`):

PARKED → TAXI_OUT → RUNWAY_HOLD → TAKEOFF → DEPARTURE → CRUISE → ARRIVAL → APPROACH → LANDING → TAXI_IN

Every threshold can be overridden in `[atc.phase]`.

**The IFR flow:**
1. Clearance delivery gives the IFR clearance ("CRAFT").
2. Ground gives the taxi route (computed from the sim's taxiway graph).
3. Ground hands off to tower at the hold-short line; tower clears for takeoff.
4. Tower hands off to departure, which gives radar contact and the climb.
5. Departure hands off to center.
6. Center gives the descent, then hands off to approach.
7. Approach clears the approach and hands off to tower.
8. Tower clears to land, then hands off to ground after the runway exit.
9. Ground gives the taxi-to-parking route.

**Radar vectors** (`atc_core/vectors.py`): approach flies an arrival round a pattern worked out in the runway's frame: a join to a downwind on the arrival's side, a base turn about 17 nm out (10 for slow aircraft), and a 30 degree intercept that carries the approach clearance ("maintain 4,000 until established on the localizer", or "on the final approach course" for a VOR, NDB or RNAV approach).

**Approaches** (`atc_core/airport/approaches.py`): every kind the sim's airport data lists: ILS, localizer (LOC), LDA and SDF, the localizer back course (reverse sensing), RNAV (GPS) with its minima lines (LPV, LNAV/VNAV, LP, LNAV), RNAV (RNP) (RNP AR, offered only to an aircraft that can fly it: an airliner), VOR and VOR/DME, NDB and NDB/DME, and circling-only procedures (VOR-A). Each has typical minima: a decision altitude on a glidepath (ILS 200 ft and 1/2 mile, LPV 250, LNAV/VNAV 350) or a minimum descent altitude with step-down fixes (LNAV and localizer 450, VOR 550, NDB 650). The RNAV line depends on the aircraft: the sim's GA navigators have WAAS and fly the LPV, airliners the LNAV/VNAV. ATC gives the approach with the lowest minima the aircraft can fly among those the weather allows, the visual in good weather in the US and Canada, and whatever you ask for by name ("request the VOR 34", "the localizer back course 26", "the RNAV Yankee"). A glideslope out of service turns the ILS into the localizer approach ("ILS or LOC"); an ILS out takes the localizer approaches away; approach lights out raise the visibility needed. A runway with no instrument approach, in weather too poor for a visual, gets one to another runway and a circle to land, with the side restricted when the landing is the other way round: "cleared VOR runway 16 approach, circle west of the airport for a left downwind to runway 34" (FAA JO 7110.65 4-8-6). Circling minima and the circling area grow with the approach category (A to D). The sim doesn't say which localizer approaches need DME, so they're all "LOC"; LOC/DME, VOR/DME and NDB/DME asked for or read back are understood. Altitudes step down with the miles still to fly; an arrival too high for the distance is sent out on a downwind first. The pattern only moves forward, so drifting over a boundary never turns an aircraft back.

**Controllers' habits** (`atc_core/personality.py`): each station, by its name, greets or not on its first real call ("good afternoon", by the sun where you are) and signs off handoffs its own way.

**Automatic alerts:** moving without a taxi clearance, runway incursion, takeoff or landing without a clearance, and emergencies.

**Emergencies** (`atc_core/diversion.py`): a mayday or pan-pan gets priority and the questions (nature, fuel, souls). Far from the destination, ATC looks for the nearest suitable airport: a hard runway long enough for the aircraft's weight, with an ILS or a tower counting as a few miles closer. It fetches the layouts of the airports the sim lists around the aircraft, then offers the best one ("the nearest suitable airport is Yuma MCAS, 25 miles east, runway 21R, 13,300 feet, ILS available, say intentions"). Ask for it ("request vectors to the nearest suitable airport"), or name another ("divert to El Centro"), and it becomes the destination: a heading there with a descent at your discretion, a new heading if you stray, then approach and tower as for any arrival. Close to the destination (40 nm), or with nothing much closer, it's "cleared direct" the destination instead.

**Phraseology** lives in `src/localtc/atc_core/phraseology/templates/*.toml`: one file per controller, with typed `{slots}`, required and optional readback elements, and an example pilot readback. Templates are validated when loaded. ICAO wording overlays the same ids from `templates/icao/*.toml` (text and pilot readback only, so readback checking is identical); which one a controller uses comes from its region (`atc_core/region.py`). VFR flights (`[flight] rules = "VFR"`) take the calls in `templates/vfr.toml`, handled by `atc_core/vfr.py`; the airspace class around an airport (Class B/C/D, ICAO CTR/ATZ) is in `atc_core/airport/classes.py`, with the Class B and C airport lists kept by hand.

**Readbacks** go through the transcript normalizer and the element extractors. The result is `correct`, `incorrect` ("negative, squawk …") or `incomplete` ("read back …"). An unparseable or ambiguous call gets "say again". After three failed tries ATC repeats the instruction once and stops asking, with a `readback_unresolved` alert. With the language model, the model reads the call first (see above) and returns the same `Interpretation`.

**Session snapshot:** `AtcEngine.snapshot()` is JSON covering phase, assignments, clearances, the pending readback, recent exchanges and alerts. It's the read-only context for the Phase 2 LLM. `localtc atc … --snapshot` prints it.

**Scenarios** (`tests/scenarios/*.toml`) run a recording plus a scripted pilot through the engine. Each has a golden transcript. After an intended behavior change, run `pytest tests/test_scenarios.py --update-goldens` and review the diff.

**Synthetic data:**
- `tools/make_ifr_fixture.py` regenerates `tests/fixtures/ifr_kpae_kbfi` and the airport JSON files in `tests/fixtures/airports/`.
- Those test airports are simplified stand-ins. Real layouts come from `localtc debug airport`.

## Recording format

A recording is a directory `recordings/<YYYYMMDD-HHMMSS>_<source>/`:

- `session.jsonl` (or `.jsonl.gz`)
  - Line 1 is a header: `{"type":"header","schema":1,...}`.
  - Every later line is one event, e.g. `{"type":"ownship_state","t":12.5,...}`.
  - `t` is seconds since the session started.
- `audio/NNNN.wav`: push-to-talk captures, referenced by `audio_ref`.

Event types live in `src/localtc/sim_api/events.py`. Their `type` tags are part of the file format.

## Tests

```bash
.venv/bin/pytest
.venv/bin/lint-imports
.venv/bin/pytest -m ollama -s      # the edge cases against your real model (skipped without Ollama)
.venv/bin/pytest -m whisper -s     # speech-to-text on the voice recordings (needs: localtc setup)
```

**macOS: `No module named 'localtc'`.** If the project is in an iCloud-synced folder such as `~/Desktop`, macOS can mark the editable install's `.pth` file as hidden, and Python 3.12.13+ skips hidden `.pth` files. Tests aren't affected, because pytest adds `src` to the path itself. For the CLI, either move the project outside the synced folder, run `chflags nohidden .venv/lib/python3*/site-packages/*.pth`, or prefix commands with `PYTHONPATH=src`.

`tests/windows/` runs the SimSource contract against the live sim. It only runs on Windows with MSFS 2020 or 2024 running and `LOCALTC_LIVE_SIM=1`.

## Releasing

1. Bump the version in `pyproject.toml` and `src/localtc/__init__.py`, and add a `## [X.Y.Z] - date` section
   to `CHANGELOG.md` (the release notes, and what the app shows under "What's new").
2. Commit, then tag and push the tag: `git tag vX.Y.Z && git push origin vX.Y.Z`.

`.github/workflows/release.yml` checks that the versions agree, runs the tests, and publishes
`LocalTC-X.Y.Z.zip` (the source tree, minus what `.gitattributes` marks `export-ignore`),
`LocalTC-Setup.exe` (NSIS, `installer/localtc.nsi`, built by `tools/build_installer.py`) and `SHA256SUMS` as a GitHub release. A tag with a
suffix (`v0.3.0-rc1`) is a pre-release, which the updater doesn't pick up.

The app's updater needs those exact names: a release tagged `vX.Y.Z` (or `X.Y.Z`), marked latest, with
`LocalTC-X.Y.Z.zip` and a `SHA256SUMS` that lists it. To make the release by hand instead,
`python tools/build_installer.py --release` builds all of it in `dist/`: the setup, the zip, `SHA256SUMS` and
`notes.md` (this version's CHANGELOG section).

The setup carries the committed source (git `HEAD`: commit first), Python 3.12 (python.org's NuGet package) and
every package as a Windows wheel, resolved for Windows with uv from any system (about 140 MB). Building it needs
NSIS and uv: `brew install makensis` and `pip install uv` on a Mac, `winget install NSIS.NSIS` on Windows.

## Licence

LocalTC is free software under the [GNU Affero General Public License v3 or later](LICENSE). Run it
for anything, read and change the source, pass it on — and if you distribute a modified version, or
run one as a service other people use, those people get your source under the same licence.

Third-party components keep their own licences: the Whisper models, the Piper voices, and the Inter
and JetBrains Mono typefaces bundled with [the website](site/fonts/) under the SIL Open Font License.
The airspace outlines in [`src/localtc/atc_core/airspace/`](src/localtc/atc_core/airspace/README.md) come
from the VATSIM community's VATSpy Data Project and SimAware TRACON Project and are CC BY-SA 4.0.
Real gate names are © OpenStreetMap contributors and are available under the Open Database License (ODbL).
The cabin's boarding music is "Airport Lounge", "Lobby Time", "Local Forecast - Elevator", "Bossa Antigua", "Smooth
Lovin" and "Easy Lemon" by Kevin MacLeod (incompetech.com), licensed under Creative Commons: By Attribution 3.0 (https://creativecommons.org/licenses/by/3.0/); its chime is "Airplane Chime Sound Effect"
by Sharelk (CC0, Wikimedia Commons). The Live Map's airports are OurAirports' (public domain).
The world's airlines (their ICAO and IATA codes, callsigns, names and countries,
[`src/localtc/atc_core/airlines.tsv.gz`](tools/make_airlines.py)) are from Wikipedia's "List of airline codes", CC BY-SA
4.0; which logo is an airline's is Wikidata's (CC0), and a logo shown for an airline no logo service has is fetched from
Wikimedia Commons under that file's own licence.


_Shamelessly vibecoded_
