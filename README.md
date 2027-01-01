# _https://buymeacoffee.com/petey1_
# LocalTC

<p align="center">
  <img src="docs/images/banner.svg" alt="LocalTC: air traffic control and a copilot for Microsoft Flight Simulator 2020 and 2024, and X-Plane 12" width="100%">
</p>

<p align="center">
  <a href="https://github.com/duckiest428/LocalTC/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/duckiest428/LocalTC?style=for-the-badge&color=2fbf71&label=release"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white">
  <img alt="MSFS 2020 and 2024" src="https://img.shields.io/badge/MSFS-2020%20%7C%202024-1f6feb?style=for-the-badge">
  <img alt="X-Plane 12" src="https://img.shields.io/badge/X--Plane-12-1f6feb?style=for-the-badge">
  <img alt="Free forever" src="https://img.shields.io/badge/price-free%20forever-2fbf71?style=for-the-badge">
  <a href="LICENSE"><img alt="AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-555?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="https://github.com/duckiest428/LocalTC/releases/latest/download/LocalTC-Setup.exe"><b>Download for Windows</b></a>
  · <a href="https://localtc.tech">Website</a>
  · <a href="CHANGELOG.md">What's new</a>
  · <a href="https://localtc.tech/dashboard#support">Support</a>
  · <a href="https://buymeacoffee.com/petey1">Buy me a coffee</a>
</p>

<p align="center"><a href="#for-pilots"><b>For pilots</b></a> · <a href="#for-developers"><b>For developers</b></a></p>

---

<a id="for-pilots"></a>

# For pilots

**LocalTC gives Microsoft Flight Simulator 2020 and 2024, and X-Plane 12, air traffic control you can actually talk to.** Press the push-to-talk key, make your call, and a controller answers—from clearance delivery all the way to the gate. Every station has a distinct voice, and a first officer accompanies you on the intercom.

It runs on your own PC, works offline, and is free. There is no subscription.

<p align="center">
  <img src="docs/images/radio.jpg" alt="The radio log: Vancouver Clearance and Ground, pilot calls and readbacks, and other traffic on the frequency" width="100%">
  <br><sub><i>A flight out of Vancouver: clearance, taxi, readbacks, and other traffic on the frequency.</i></sub>
</p>

## What you get

<table>
<tr>
<td width="50%" valign="top">
<h3>Real controllers</h3>
<p>Clearance, ground, tower, departure, centre, and approach. LocalTC supports SIDs and STARs, terrain-separated vectors, approaches, holds with expected further clearance times, conditional clearances, diversions, go-arounds, and unscripted requests.</p>
</td>
<td width="50%" valign="top">
<h3>Natural speech</h3>
<p>Hold a key or yoke button and speak normally. Speech recognition runs on your PC. You can also type a call.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>A copilot beside you</h3>
<p>Receive callouts and warnings for turbulence, wind shear, ice, fuel, and arrival restrictions over the intercom. The copilot can handle radio communications and operate supported cockpit controls.</p>
</td>
<td valign="top">
<h3>Radio voices</h3>
<p>Static, squelch, and station-specific voices remain consistent throughout a flight. Other aircraft communicate on the frequency. Controllers use accents appropriate to their region, including the full LocalTC voice library.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>A live map</h3>
<p>See your aircraft, route, AI traffic, nearby airports, and controlling airspace. VFR mode shows terrain and airspace classes. IFR mode emphasizes procedures and route structure.</p>
</td>
<td valign="top">
<h3>Logbook, replay, and Wrapped</h3>
<p>Each flight is logged with its landing rate. Replay it with the full radio transcript, share a flight card, or review your monthly or yearly flying in Wrapped.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>iPhone companion and web tracker</h3>
<p>Use COM1, COM2, and the copilot intercom from your phone, or let friends follow the flight on <a href="https://localtc.tech">localtc.tech</a>. Both are optional.</p>
</td>
<td valign="top">
<h3>Local and private</h3>
<p>The main features run entirely on your PC. Cloud language models and cloud voices are optional. Voice and flight data do not pass through a LocalTC server.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>An EFB</h3>
<p>Briefings, fuel and weight planning, airport information and gates, ChartFox charts, copilot checklists, a scratchpad, and flight-plan tools are available in the app.</p>
</td>
<td valign="top">
<h3>Optional real-world data</h3>
<p>LocalTC can display SIGMETs, weather radar, current NOTAMs, TFRs, and restricted areas, and pass relevant information to ATC. Most sources are free; some require a free key.</p>
</td>
</tr>
</table>

## Aircraft the copilot knows

The copilot provides callouts and warnings for every aircraft. Its cockpit controls and checklists depend on the aircraft:

| Aircraft | Copilot controls | Checklists |
|---|---|---|
| Airbus A320neo (stock), A319, A321 | Sim controls | Airbus A320 family normal checklist |
| Fenix A319 / A320 / A321 | Its own cockpit controls | Airbus A320 family normal checklist |
| FSLabs A319 / A320 / A321 | Its own cockpit controls, step by step | Airbus A320 family normal checklist |
| FlyByWire A32NX | Sim controls | The add-on's own checklist in supported versions; otherwise the A320 family checklist |
| FlyByWire A380X | Its own controls | Its own checklist from the EFB |
| Headwind A330-900 | Its own controls | Its own checklist from the EFB |
| iniBuilds A330-200 / A330-300 | Its FCU knobs and switches | Airbus widebody normal checklist |
| Airbus A350-900 / -1000 | Sim controls for most actions | Airbus widebody normal checklist |
| Boeing 737 MAX (stock) | Sim controls | Boeing 737 normal checklist |
| Boeing 737 (PMDG and others), 747, 777 | Sim standard controls where the aircraft follows them | Boeing 737 / 747 / 777 normal checklist |
| Boeing 787 | Sim standard controls | The stock 787 checklist |
| Synaptic A220 | Sim standard controls | Its own checklist |
| Aircraft with stock Microsoft Flight Simulator checklists | Sim standard controls | The sim's own checklist |
| Other aircraft | Sim standard controls | None; the copilot does not invent checklists |

“Own” means the add-on's checklists are read from the add-on installation. An aircraft family's normal checklist is the manufacturer's published checklist, used when the add-on provides none. Ask the copilot for a checklist by name, or let it offer each checklist at the appropriate point.

<p align="center">
  <img src="docs/images/map.jpg" alt="The Live Map: departure and centre airspace, tower boundary, route, and aircraft climbing out" width="100%">
  <br><sub><i>The Live Map showing ATC boundaries while climbing out with Vancouver Departure.</i></sub>
</p>

## How it works

<p align="center"><img src="docs/images/how-it-works.svg" alt="You speak, Whisper hears you locally, the ATC engine decides, and a voice answers over the radio" width="100%"></p>

Controller decisions come from a rules engine that follows real procedures, not from a chatbot. A small language model helps interpret calls phrased in natural language. Every model result is checked against the rules, including numbers, runways, and routes.

## Get started

1. **[Download LocalTC-Setup.exe](https://github.com/duckiest428/LocalTC/releases/latest/download/LocalTC-Setup.exe)** and run it. Administrator rights are not required. Windows may warn about an unknown publisher because the installer is not code-signed: choose **More info → Run anyway**.
2. **Complete setup.** The setup installs LocalTC without downloading the runtime components it carries with it. When LocalTC opens, the setup guide selects suitable speech and language models for the PC and downloads them once.
3. **Open LocalTC** from the desktop, select **New Flight** to import a SimBrief plan or enter one manually, load in MSFS 2020, MSFS 2024 or X-Plane 12, and select **Start**. Hold **Right Ctrl** and call clearance delivery.

> [!TIP]
> **Getting Started**, at the bottom of the app, explains a first flight call by call.

### Requirements

| | |
|---|---|
| **System** | Windows 10 or 11, with Microsoft Flight Simulator 2020 or 2024, or X-Plane 12 (12.1.4 or later) |
| **Audio** | Microphone and speakers or headset |
| **Disk** | Approximately 3 GB for speech and language models, downloaded once |
| **Hardware** | Any PC that runs MSFS or X-Plane. NVIDIA graphics improve speech recognition speed and accuracy. |

Updates are checked once a day. They install with one click from Settings → Updates and are never applied during a flight.

## Voices

Every LocalTC controller uses English with an accent appropriate to their location. The library includes 33 accents across many countries. At different stations, speech can include French at Charles de Gaulle, German in Frankfurt, Japanese at Haneda, Indian in Delhi, Arabic in Dubai, or Australian in Sydney. Other crew voices match their airlines.

The voice library runs locally using Kokoro-82M. Until it is downloaded, Piper provides the fallback voices. See [docs/voices.md](docs/voices.md).

When the copilot speaks another language, it uses either a matching Kokoro voice or a voice library for that language. Local voice options include German, French, Spanish, Italian, Portuguese, Polish, Dutch, Swedish, Russian, and Chinese.

## Privacy

- **Local by default.** Speech recognition, voices, ATC, the copilot, and the language model run on the PC.
- **Cloud services are opt-in.** When a cloud language model or voice is enabled, transmissions go directly from the PC to the selected provider, not through a LocalTC server.
- **The account is optional.** It copies logbook entries to the website and provides the phone and live tracker. It never sends voice recordings or settings. See the [privacy page](https://localtc.tech/privacy).

## FAQ

<details>
<summary><b>Is it really free?</b></summary>

Yes. LocalTC is open source under AGPL-3.0 and has no paid tier. If it made a flight better, you can [buy the developer a coffee](https://buymeacoffee.com/petey1).
</details>

<details>
<summary><b>Do I need to know real ATC phraseology?</b></summary>

No. Standard phraseology works best, but the language model understands calls in natural language. **Getting Started** shows example calls, and the copilot can operate the radio for you.
</details>

<details>
<summary><b>Does it work with add-on aircraft?</b></summary>

ATC works with any aircraft. Copilot controls and checklists vary by aircraft. When a control cannot be operated, the copilot announces it rather than pretending.

**Copilot controls checked in MSFS 2024**

| Aircraft | Lights | Flaps | Speed / heading / altitude | Squawk / COM |
|---|---|---|---|---|
| Asobo A320neo (stock) | Yes | Yes | Yes, including FCU knobs | Yes |
| Asobo A350 (stock) | Yes | Yes | Yes, including FCU knobs | Yes |
| Fenix A319 / A320 / A321 | Yes | Yes | Speed and altitude; heading manually | Squawk yes; COM standby manually |
| FlyByWire A380X | Yes | Yes | Yes | Squawk yes; COM standby manually |
| Headwind A330-900 | Yes | Yes | Yes | Yes |
| Boeing 737 MAX 8 (stock) | Yes | Yes | Yes | Yes |
| Boeing 747-8i (stock) | Yes | Yes | Yes | Yes |
| Boeing 787-9 / 787-10 | Yes | Yes | Yes | Yes |
| FSLabs A319 / A320 / A321 | Yes | Yes | Yes | COM yes; squawk not yet verified while powered |

In MSFS 2020, the stock Asobo A320neo was verified for lights, flaps, FCU speed/heading/altitude controls, squawk, and both COM frequencies on 2026-10-31.

The copilot operates radios, the transponder, its own altimeter, and supported gear, flaps, and FCU controls. It does not operate the parking brake, speedbrake, thrust, autopilot engagement, or exterior lights. When asked, it identifies these as operator actions.

For unsupported controls, the copilot reports that it cannot reach them rather than claiming success. Other aircraft use the sim's standard controls. Profiles can be added under `src/localtc/crew/profiles/`; see [docs/windows-session.md](docs/windows-session.md).
</details>

<details>
<summary><b>Does it work offline?</b></summary>

Yes. After initial setup, all core features run on the PC. Cloud options are optional.
</details>

<details>
<summary><b>Does it replace MSFS's or X-Plane's ATC, or VATSIM?</b></summary>

It is an alternative to the sim's built-in ATC for solo flying. It is not intended for shared networks such as VATSIM.
</details>

<details>
<summary><b>Something went wrong. How do I report it?</b></summary>

Enable **Developer mode** in Quick Settings. Each flight will be recorded. Use **Mark** to identify the relevant moment, then **Export session** to package logs, settings, flight data, and recordings for **Support & feedback**.
</details>

> [!NOTE]
> **Not yet implemented:** ground services such as GSX, full cabin crew, airline dispatch or operations, careers and missions, multiplayer ATC, and support for other simulators.

<p align="center"><sub>Made for simmers who want the radio to feel real. <a href="https://buymeacoffee.com/petey1">Buy me a coffee</a></sub></p>

---

<a id="for-developers"></a>

# For developers

The technical reference covers source installation, app architecture, the ATC engine, code layout, and testing. LocalTC runs on Windows, and with X-Plane 12 on Linux and on Macs with Apple Silicon; everything but the MSFS bridge also builds and tests there using recorded sessions. Start with [docs/architecture.md](docs/architecture.md).

## Detailed installation

Download [LocalTC-Setup.exe](https://github.com/duckiest428/LocalTC/releases/latest/download/LocalTC-Setup.exe) and run it. Administrator rights and Git are not required. The installer carries LocalTC, its private Python runtime, and all required packages. It installs under `%LOCALAPPDATA%\Programs\LocalTC`, with shortcuts in the desktop and Start menu.

Additional components are installed by the app from Quick Settings → Performance:

- Whisper models
- Kokoro or Piper voices
- The selected language model and Ollama
- CUDA support for NVIDIA graphics cards
- Microsoft Edge WebView2, when Windows does not provide it

Components come directly from their publishers over HTTPS. Windows verifies installer signatures before installation. The implementation is in `src/localtc/components.py`.

**Updates**

LocalTC checks GitHub once a day and reports available releases in Settings → Updates. Updates can be applied with one click. They never install during a flight and preserve the Python environment, recordings, and downloaded models. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

**Installing from source**

Clone LocalTC and double-click `Install LocalTC.cmd`, or run:

```powershell
powershell -ExecutionPolicy Bypass -File install\install.ps1
```

This installs all flight components in one operation and can be run repeatedly:

- Python 3.12, installed through `winget` if necessary
- LocalTC and required speech, voice, and push-to-talk packages
- CUDA support for NVIDIA graphics cards
- Ollama
- Hardware-specific Whisper and language models
- Desktop and Start menu shortcuts

Options:

- `-Quality light|balanced|quality`
- `-Cpu`
- `-NoOllama`

On Linux (X-Plane 12), unzip a release's `LocalTC-X.Y.Z.zip`, or clone the repository, and run:

```bash
bash install/install.sh
```

It names the system packages still missing (a compiler and Python's headers for the push-to-talk key, PortAudio, and
GTK's WebKit for the app's window) with the command for your distribution, then sets up `.venv`, Whisper on an NVIDIA
card when there is one, the speech and voice models, and LocalTC in the app menu. Start it with `./LocalTC`. A release
installed this way updates itself from the app; a clone updates with `git pull`, then the script again. Options:
`--no-models`, `--cpu`.

On a Mac with Apple Silicon (macOS 14 or later, X-Plane 12), drag LocalTC.app from its disk image to Applications. It
needs nothing else installed. Allow the microphone, and Input Monitoring for the push-to-talk key, when macOS asks. Its
settings, logbook, recordings and models are in `~/Library/Application Support/LocalTC`, and stay there when the app goes
to the Trash. To build it yourself (Xcode's command line tools and [uv](https://docs.astral.sh/uv/)):

```bash
python3 tools/build_mac_app.py
```

Or run LocalTC from its source, with the same script as on Linux, in the Terminal:

```bash
bash install/install.sh
```

It needs nothing installed first: without a Python 3.11 to 3.13 it fetches one for LocalTC alone, into `runtime/`. Start
LocalTC with `./LocalTC`, and allow the microphone when macOS asks (it asks for the Terminal, which started LocalTC). A
release installed this way updates itself from the app.

## App details

Start LocalTC from the shortcut, or run `.venv\Scripts\localtc` without a command.

To open the interface in a browser:

```bash
localtc app --port 8765 --browser
```

Use `--no-open` to print the address and wait without opening a browser. The server listens only on `127.0.0.1`.

| Tab | Purpose |
|---|---|
| **ATC** | COM1/COM2, transponder, frequencies, aircraft state, runway or approach assignment, flight phase, and radio traffic |
| **Quick Settings** | Performance profiles, model selection, voice preview, push-to-talk settings, and cloud services |
| **Live Map** | Aircraft, track, AI traffic, route, runways, and controlling airspace |
| **Airport Lookup** | Frequencies, runways, ILS data, and taxiways for visited airports |
| **Logbook** | Live-flight history, landing rates, totals, replay, and flight sharing |

**New Flight** imports a latest SimBrief plan or accepts a manually entered plan.

**Start / Stop** connects to MSFS 2020, MSFS 2024 or X-Plane 12 and begins or ends ATC.

**Talk** uses push-to-talk or typed radio calls.

**ATC** enables or disables controller speech. **Copilot** lets the copilot make and read back calls.

**Developer mode** records every flight with audio. **Mark** creates a marker, and **Export session** produces a support archive.

### Logbook and account

A live flight adds an entry to `%LOCALAPPDATA%\LocalTC\logbook.db` containing airports, gates, runways, times, distance, highest altitude, touchdown rate, and readback and alert counts. It works without an account. Logbook storage can be disabled with:

```toml
[logbook]
enabled = false
```

An account is optional. It can copy logbook entries to the [LocalTC Dashboard](https://localtc.tech/dashboard), provide a live flight tracker, and feed the companion app.

Flight position and radio data pass through the server only when an account-enabled remote tracker or companion is watching. Connections on the same Wi-Fi can use the PC directly. Replay audio is not uploaded; a replay contains track data and the radio transcript. Sharing creates a public flight card. Wrapped provides weekly, monthly, or yearly summaries.

The account never sends voice recordings or settings. It uses one-time sign-in codes by email. Session credentials are stored in Windows Credential Manager or macOS Keychain rather than in a file.

Settings are written as changes to `%LOCALAPPDATA%\LocalTC\settings.toml`, with `config/localtc.toml` as the base.

## Documentation

- [docs/architecture.md](docs/architecture.md): components, event bus, transmission flow, and app structure
- [docs/phraseology.md](docs/phraseology.md): adding phraseology templates
- [docs/state-machine.md](docs/state-machine.md): flight phases and dialogue extension
- [docs/replay-format.md](docs/replay-format.md): recorded flight format
- [site/](site/): website source; published through `.github/workflows/pages.yml`

## Layout

```text
src/localtc/
  sim_api/     Event types, SimSource interface, session clock, unit decoding
  sim_bridge/  Live MSFS 2020 / 2024 bridge (SimConnect) and X-Plane 12 bridge (xplane/)
  bus/         In-process asynchronous event bus
  recorder/    JSONL and WAV flight recording
  replay/      ReplaySource implementation
  atc_core/    ATC logic
  airports/    Airport data cache
  llm/         Ollama client and model evaluation
  copilot.py   Copilot behavior
  scenario.py  Scripted offline pilot scenarios
  stt/         Microphone, push-to-talk, and Whisper
  tts/dsp/     Voice synthesis and radio effects
  ui/          Local HTTP/SSE server and web interface
  flightplan.py
  models.py
  app.py
  cli.py
tools/         Development and release scripts
tests/         Tests
```

### Dependency rules

- Only `app.py` imports `sim_bridge`.
- `sim_api` does not import other LocalTC packages.
- `atc_core` imports only `sim_api`, `bus`, and `airports`.
- `lint-imports` and `tests/test_architecture.py` enforce these boundaries.

## Setup

Requires Python 3.11 or later. Python 3.12 is recommended.

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Windows:

```powershell
.venv\Scripts\pip install -e ".[dev]"
```

With uv:

```bash
uv sync --extra dev
```

## Usage

```bash
localtc replay tests/fixtures/pattern_short --speed 4
localtc inspect tests/fixtures/pattern_short
localtc record --print
localtc run --source replay --no-record --print
localtc phases tests/fixtures/ifr_kpae_kbfi --destination KBFI --cruise-ft 5000
localtc atc --scenario tests/scenarios/ifr_happy_path.toml
localtc atc recordings/<session> --pilot recorded [--llm live]
localtc replay tests/fixtures/ifr_kpae_kbfi --atc --type --speed 20 \
    --destination KBFI --cruise-ft 5000
localtc run --source live --type --destination KBFI --cruise-ft 5000
localtc debug airport KPAE --json KPAE.json --raw KPAE.bin
```

A typed call is transmitted on COM1. Tune COM1 before typing if using `--type`.

Pick the source in `config/localtc.toml`:

```toml
[source]
kind = "live" # or "replay"
```

Or use `LOCALTC_SOURCE=live|replay`.

## Language model

Install Ollama and pull the default model:

```bash
ollama pull qwen3:1.7b
```

Check the setup:

```bash
localtc llm check
localtc llm eval
```

Without Ollama, LocalTC logs a warning and uses grammar-only handling.

The grammar makes the decision. The language model is used only for calls the grammar cannot classify confidently. The model's output is parsed against a fixed schema, then checked against the pilot's exact words and the current ATC state. A conflicting or unsupported answer is rejected.

A timeout or invalid model result falls back to the grammar. Recorded model exchanges allow replay to reproduce a prior flight without making a live model call.

Cloud models are optional. Configure services such as Mistral, Groq, Google AI Studio, Cloudflare Workers AI, NVIDIA NIM, or SiliconFlow with your own API key in **Settings → AI & models → Cloud language models → Services**. You can also configure an OpenAI-compatible service. On Windows, sign in with an eligible ChatGPT account and enable **ChatGPT subscription** in the same list. Load the account's model list or enter a model name, then set the ATC and crew reasoning efforts separately. **Test connection** uses the saved model and efforts. Service changes apply from the next flight.

For the full model timing and fallback behavior, see `config/localtc.toml` and [docs/architecture.md](docs/architecture.md).

## Voice

```bash
localtc run --source live --voice --destination CYQB --cruise-ft 12000
localtc voice devices
localtc voice test
localtc voice eval recordings/<session>
localtc voice eval
```

Push-to-talk supports:

- `keyboard`: hold the configured key
- `joystick`: use a configured yoke or joystick button
- `enter`: start and stop transmissions from the app

Whisper transcribes transmissions locally. Aviation terms, callsigns, stations, airports, runways, and taxiways are included in its prompt. A transcript follows the transmission to the radio, even if COM1 is changed while transcription is running.

Test recordings are available in `tests/fixtures/voice_kpae`.

## ATC voice

```bash
localtc tts say
localtc tts say "Cessna 123, cleared for takeoff" --station "Phoenix Tower" --out approach.wav
localtc tts devices
localtc run --no-tts
```

Piper provides the default ATC voice. Kokoro provides a more natural local voice library with regional accents.

The radio effect includes band-pass filtering, compression, overdrive, static, carrier fading, and squelch. Transmissions are paced to avoid overlap and account for estimated speech duration.

## ATIS and weather

LocalTC builds airport ATIS reports from simulated weather and airport operations. Reports include wind, visibility, present weather, cloud, temperature, dew point, altimeter setting, runways and approaches in use, and relevant notices or advisories.

Real-world ATIS and weather sources can be enabled separately. Supported sources include digital ATIS providers and conventional METAR/TAF sources.

ATIS letters advance hourly and when a significant weather or runway/approach change occurs. ATIS is read repeatedly while tuned, with minor wording variation.

## Unscripted moments

The model can interpret unscripted requests, while the engine and templates produce the final clearance.

| Pilot says | ATC does |
|---|---|
| “Request direct BLAKO” | Clears direct BLAKO |
| “Request vectors for the ILS” | Provides vectors to the final approach |
| “Could we get runway 16R?” | Resolves a runway change or explains why it is unavailable |
| “Request return to Paine” | Changes the destination and issues a diversion clearance |
| “Going around” | Issues runway-heading instructions and a new approach plan |
| “Moderate chop at 7,000” | Acknowledges the turbulence report |
| “Traffic in sight” | Acknowledges visual traffic contact |
| “Request higher, 9,000” | Issues the climb or explains why it is unavailable |

LocalTC can also generate traffic advisories, altitude checks, missed-readback prompts, missed check-in prompts, and radio-range explanations.

## Readback strictness

Exact readbacks pass. Incorrect values receive a correction. Missing values receive a prompt to read them back. Values that are close enough to have been transcription or speech errors receive a confirmation request.

## Flight console

`localtc run` prints radio traffic and important ATC events rather than low-level internal diagnostics.

## Copilot

```bash
localtc run --source live --copilot full --destination CYQB --cruise-ft 12000
localtc run --source live --copilot assist --type --destination CYQB
localtc atc tests/fixtures/real_cyul --copilot full --destination CYQB --cruise-ft 12000 \
    --callsign DP69 --airports tests/fixtures/airports_real
```

- **Assist** reads back instructions and changes COM1 on handoffs.
- **Full** makes clearance, taxi, departure, check-in, final, and runway-clear calls itself.

COM1 changes use SimConnect. A two-decimal frequency name represents the 25 kHz channel.

### Copilot intercom

Press the configured intercom key or select **IC** to speak to the copilot. The copilot answers over the headset, not over the radio.

Supported requests include:

- Gear and flaps
- Landing, navigation, beacon, logo, and taxi lights
- Autopilot and autothrottle modes
- Heading, altitude, speed, and vertical-speed settings
- COM and transponder changes
- Altimeter, QNH, standard pressure, and parking brake

The copilot refuses unsafe actions and explains why. Several commands can be issued in one sentence.

### Callouts and warnings

The copilot provides standard callouts, landing and departure prompts, checklists, handoff reminders, fuel warnings, configuration warnings, traffic advisories, and altitude or heading deviations.

Verbosity modes are:

- **Quiet:** safety calls only
- **Standard:** callouts and reminders
- **Chatty:** status updates in addition to standard calls

Below 10,000 feet, the copilot does not make routine status updates.

### Aircraft profiles

Profiles live in `src/localtc/crew/profiles/*.toml`. User profiles in `%LOCALAPPDATA%\LocalTC\profiles` take precedence. Profiles specify flap detents, placard speeds, and any add-on-specific controls or variables.

## Cabin crew

The cabin crew follows the flight, makes passenger announcements, tracks boarding and cabin secure states, and varies language and tone for the airline and flight conditions.

Cabin members can respond to intercom requests such as:

- A beverage request
- Passenger count
- Landing preparation
- Turbulence timing
- Delay updates
- Passenger announcements

Words beginning with “Ladies and gentlemen” are treated as a captain's own announcement.

## Windows live bridge

Nothing needs to be installed in addition to the simulator. LocalTC can connect to SimConnect through the sim's local pipe or through `SimConnect.dll`.

If the connection fails:

- Verify `SimConnect.xml`
- Check the relevant Steam or Microsoft Store package folder
- Stop a leftover `simconnect_ws.exe` process after the simulator closes

To avoid duplicate ATC voice, mute Microsoft Flight Simulator's character voices and disable ATC subtitles or assistance.

LocalTC identifies MSFS 2024 as major version 12 and MSFS 2020 as major version 11.

## X-Plane 12

Nothing to install or switch on: LocalTC talks to X-Plane's own web API on this PC (X-Plane 12.1.4 or later) and finds
whichever simulator is running (Settings, Sim: *Simulator*, to pick one). While it's connected, X-Plane's own ATC can't
retune your radios. LocalTC's own traffic, the ground crew and the taxi arrows are MSFS's only for now; ATC works with
X-Plane's traffic and a plugin's such as LiveTraffic. If X-Plane's Settings, Network refuses incoming connections,
LocalTC says so. More in [docs/xplane.md](docs/xplane.md).

## ATC phases

```text
PARKED → TAXI_OUT → RUNWAY_HOLD → TAKEOFF → DEPARTURE →
CRUISE → ARRIVAL → APPROACH → LANDING → TAXI_IN
```

Every threshold can be overridden in `[atc.phase]`.

The IFR flow is:

1. Clearance delivery
2. Ground taxi
3. Tower departure
4. Departure/radar handoff
5. Centre
6. Approach
7. Tower landing
8. Ground taxi to parking

Approaches, radar vectors, controller personalities, automatic alerts, emergencies, and phraseology are implemented under `src/localtc/atc_core/`.

## Recording format

A recording is a directory:

```text
recordings/<YYYYMMDD-HHMMSS>_<source>/
  session.jsonl
  audio/
```

Line 1 is a header:

```json
{"type":"header","schema":1}
```

Later lines contain timestamped events and audio references.

## Tests

```bash
.venv/bin/pytest
.venv/bin/lint-imports
.venv/bin/pytest -m ollama -s
.venv/bin/pytest -m whisper -s
```

`tests/windows/` tests the live SimSource contract. It runs only on Windows with MSFS 2020 or 2024 and `LOCALTC_LIVE_SIM=1`.

## Releasing

1. Bump `pyproject.toml` and `src/localtc/__init__.py`.
2. Add a dated release section to `CHANGELOG.md`.
3. Commit the release.
4. Tag and push the tag:

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
```

Do not bump or build an upcoming release unless explicitly requested.

## License

LocalTC is free software under the GNU Affero General Public License v3 or later. It may be used, modified, and redistributed under that license. Distributed modifications and network services based on the project must provide corresponding source.

Third-party components remain subject to their own licenses. Third-party datasets and assets are listed in the relevant source directories and documentation.

_Shamelessly vibecoded_
```
