# What to test before release

Nothing below has been tried on a real Windows PC with MSFS yet. Work top to bottom: each part needs the
one before it. Tick what works. For anything that doesn't, note what you did, what happened and what you
expected, and send the files listed under each part.

**Before you start:** in Quick Settings, turn on **Developer mode**. Every flight is then recorded with
its audio. When something goes wrong, press **Mark** at that moment; afterwards, **Export session** makes a
zip in Downloads. The zip is the most useful thing you can send back.

## 1. Install and update (Windows)

- [ ] `LocalTC-Setup.exe` (from the release, or `dist\` after `python tools/build_installer.py`) installs without admin
      rights into `%LOCALAPPDATA%\Programs\LocalTC` with no console window and no downloads, and **Start LocalTC**
      on its last page and the Start menu shortcut open the app. Windows SmartScreen warns (it isn't code-signed): More info → Run anyway.
      Settings → Apps lists LocalTC, and uninstalling it from there works: with both boxes ticked,
      `%LOCALAPPDATA%\LocalTC` and the language model in Ollama are gone; with "Settings, logbook and recordings"
      unticked, the logbook and the recordings are still there.
      *If not:* a screenshot, plus `%LOCALAPPDATA%\LocalTC\logs\`.
- [ ] The app window opens; all five tabs load (ATC, Quick Settings, Live Map, Airport Lookup, Logbook).
- [ ] The setup guide's **Your computer**: **Download now** installs Ollama first, then the models (language model,
      Whisper, voice); with an NVIDIA card, **Install** under *Whisper on your graphics card* adds the CUDA libraries.
      Quick Settings → Performance shows the same, and **Preview** speaks.
- [ ] Windows asks once about the firewall for LocalTC (that's the companion app's port, 47800). Allow it on private networks.
- [ ] The **Buy me a coffee** button in the header opens the page in your browser and then disappears for good,
      including after restarting the app.
- [ ] Updating: after a newer release exists, Quick Settings → Updates offers it, and **Install** restarts into the new version.
      (Test this with the next release.)

## 2. The IFR flight (the big one)

Fly a SimBrief flight you know, for example KSAN → KPHX, with the copilot **off** so you do all the talking.

- [ ] **Start** connects to MSFS 2024 (and to MSFS 2020, run on its own), and COM1/COM2 and the transponder follow the sim.
- [ ] Clearance: "... IFR to Phoenix, with information X, ready to copy" gets the full clearance, and reading it back gets "readback correct".
- [ ] Ground: pushback (at a gate), taxi with the route and the hold-short, and the handoff to tower.
- [ ] Tower: line up and wait / cleared for takeoff, then the handoff to departure once airborne.
- [ ] Departure → Center → Center: each handoff comes at a sensible point, and checking in gets "radar contact".
- [ ] Descent: "descend via" or a descend-and-maintain around the SimBrief top of descent, then approach.
- [ ] Approach: vectors or the approach clearance, then over to tower on final.
- [ ] Tower: cleared to land, then "exit and contact ground" once you're off the runway.
- [ ] Ground: taxi to the gate; the Live Map pins the gate.
- [ ] Push-to-talk works with your key or yoke button, and what you said appears correctly in the radio log.
- [ ] ATC's voice is clear, each station sounds different, and nothing talks over you.
- [ ] Send me the **Export session** zip from this flight either way. It's the best test data I can get.

- [ ] Emergency diversion (on a later flight, or at the end of this one, over open country far from the
      destination): "Mayday mayday mayday, [callsign], engine fire". ATC asks nature, fuel and souls, then
      within about 15 seconds names the nearest suitable airport. "Request vectors to the nearest suitable
      airport" gets a heading and a descent; the flight's destination (ATC tab, phone) changes to it; flying well off the
      heading for a minute gets a new one; approach and tower take you in.

Things to watch for: calls ATC never answers, "say again" when you said it right, readbacks marked wrong
when they were right, handoffs too early or late, ATC talking when it shouldn't.

### Re-check from the Denver to Seattle flight (fixed since)

- [ ] Centre hands you on as you cross into the next one (Denver → Salt Lake → Seattle), with the altimeter
      on STD or not, and near the top of descent gives "descend via" your arrival (or "request descent" gets it).
- [ ] Approach vectors: a downwind, a base turn, then "turn ... heading ..., maintain X until established on the
      localizer, cleared ILS ..." and "contact tower" once you're on the localizer. Fly the headings.
- [ ] Parked at the gate, tuning the ATIS frequency plays that airport's ATIS.
- [ ] After the clearance readback: "readback correct, contact Ground ... when ready".
- [ ] A long taxi route read back naturally is accepted, even with a slip; a wrong taxiway still isn't.
- [ ] After landing: "request gate" (or "request parking") gets the gate and the route.
- [ ] The frame rate no longer drops when you talk (the language model only reads what the grammar can't).

### Re-check from the Montreal to Los Angeles flight (fixed since)

- [ ] On STD up high (the CS300's own altimeter, whatever the sim says): no "check altitude" and no deviation alert.
      Telling ATC "we're on standard" gets "roger".
- [ ] Take a handoff with just the station and "good day" ("Montreal Centre, good night"): accepted, no "say again".
- [ ] Check in climbing: "radar contact, continue climb" (or the next climb). Saying the level again gets nothing, not a loop.
- [ ] The climb goes up in steps: departure to 17,000, the centre to its step (FL230-280), then your cruise.
- [ ] Tower doesn't clear you onto a runway with someone landing on it; with someone rolling on it, it's "line up and wait".
- [ ] Just off the push, no "stopped ahead" for aircraft parked at their gates. Tower greets you once, not again with the takeoff.
- [ ] No centre asks after the ride. Pause the sim: ATC doesn't call you until you unpause.
- [ ] Ask something off the script (for example about the weather en route): no "stand by"; the radio log shows the controller thinking (three dots), then an answer (Ollama running). Ask the altimeter or "any idea what our departure runway will be?": answered at once.
- [ ] Other traffic: now and then you hear the controller with other flights, dimmed in the radio log. Quick Settings → ATC
      turns it off. Does it feel like a real frequency? Too much, too little?
- [ ] Radio range: call a tower from far away (parked at another airport): no answer, and the log says it's out of range.
- [ ] Call with a wrong callsign on purpose ("Westjet 123, request taxi"): "station calling ..., say again your callsign".
- [ ] Listen for the voices: tower quicker, centre slower, the ATIS flat. Different fields' ground controllers word
      things a little differently.

- [ ] Runways: with Quick Settings → ATC → **Enforce FPLN runway assignments** off, taxi, takeoff and the approach use the
      ATIS runway even when SimBrief planned another. Turn it on: they use SimBrief's departure and arrival runways.

## 3. VFR (short hops are fine)

- [ ] New Flight → Manual, set the rules to **VFR**. The Live Map switches itself to the **VFR** map (terrain plus airspace circles).
- [ ] The IFR/VFR switch on the map works any time, and the pick holds until the next flight's rules differ.
- [ ] Pattern work at a towered field: "ready for departure, closed traffic" → "make left closed traffic, cleared for takeoff";
      "midfield left downwind, touch and go" → cleared touch and go; after the touch and go → "make left closed traffic".
- [ ] A hop with flight following: tower gives "frequency change approved" after takeoff; calling departure with
      "request flight following" gets a squawk, then "radar contact ..."; near the destination "radar service terminated".
- [ ] Inside a Class B without asking (for example near KSEA or KLAX): an alert. Asking "request Class Bravo clearance" gets it.
- [ ] Look over the Class B and Class C airport lists in `src/localtc/atc_core/airport/classes.py`: I wrote them by hand.

## 4. ICAO wording

- [ ] A flight outside the US and Canada (for example LIRF, EGLL or EDDF): QNH instead of altimeter, "holding point",
      "decimal" in frequencies, "vacate", flight levels above the transition altitude.
- [ ] Quick Settings → ATC → Phraseology **ICAO everywhere** at a US airport switches the wording; **By region** switches it back.

## 5. Account, dashboard and support

- [ ] Quick Settings → Account: the email code signs you in, and a finished flight syncs (the cloud mark in the Logbook).
- [ ] The Logbook tab's map shows your flights; clicking a route marks its rows, and clicking a row shows its route.
- [ ] localtc.tech → **Dashboard**: signed out, only the sign-in shows. Sign in with the code or the link; the sidebar
      switches between Flight Tracker, Logbook, Support and Account, and Logbook shows the same flights on the map.
- [ ] Dashboard → **Flight Tracker** while flying: the phase, the frequencies, the aircraft on the map, traffic and the radio log.
      (The map needs Quick Settings → Account → "Away from this Wi-Fi, send the map ..." on.)
- [ ] Dashboard → **Support**: send yourself a test message. It arrives at your email with the account's address as the reply-to.
- [ ] Quick Settings → **Support & feedback** in the app sends one too (signed in; signed out, Send is greyed).
- [ ] Dashboard → devices: signing out another device works; **Download my data** gives a JSON file.
- [ ] Logbook (app or Dashboard) → **Share** on a flight: the card previews, the quote list offers the clearance first,
      Share gives a `localtc.tech/f/…` link. Open it in a private window: the card draws itself. Paste it into
      Discord or iMessage: it unfurls with the card's picture. **Stop sharing**: the link says "No longer shared".
- [ ] **Wrapped** (app: the Logbook's button; Dashboard: the sidebar): it opens on **last** month and plays its slides
      (arrows, a tap). The arrow forward shows this month locked, counting down to its end; nothing older is offered.
      **Save image** saves a slide; **Share my month** gives a `/w/…` link.
- [ ] Dashboard logbook: every flight has **Share flight**, the Aircraft column has the type (a hard refresh the first time).

## 6. The iPhone companion app

It installs from Xcode onto your own phone (free Apple ID: plug in the phone, open `ios/LocalTC Companion.xcodeproj`,
pick your phone and your team, press Run). A free-account install stops working after 7 days; run it again from Xcode.

- [ ] Sign in with the same email; the badge says **Same Wi-Fi** when the phone and PC share a network.
- [ ] **My Flight**: the aircraft and traffic on the map, the IFR/VFR switch, and the card at the bottom opens the details.
- [ ] **Comms**: the radio log, the COM1/COM2 filter, and typing a call (on the same Wi-Fi) makes ATC answer it on the PC.
- [ ] **Frequencies**: the tuned and next stations light up in the airport lists.
- [ ] **EFB → Airports**: the departure and arrival airports with runways, ILS and ATIS.
- [ ] **EFB → Checklists**: the copilot's checklist as it reads it (ticks, the item asked, held on a wrong one); Run, Checked, Skip, Hold and Resume work from the phone.
- [ ] **EFB → Briefing**: the METAR, TAF and NOTAMs (ATC's ones marked) for the flight's airports.
- [ ] **EFB → Gates** (same Wi-Fi): the destination's stands coloured free / occupied / yours / too small, "My airline" and "All gates"; asking for a free one is approved by Airport Ops and ground sends you there.
- [ ] **EFB → Scratchpad**: a note added on the phone shows in the app's EFB and the other way round.
- [ ] **EFB → Airport Ops**: the services, de-icing, the messages; a note to Ops is acknowledged.
- [ ] **EFB → Charts** (same Wi-Fi, ChartFox connected in the app): the airport's charts, one opens, with the credit.
- [ ] **My Flight**: a hold ATC gives shows as a racetrack with HOLD fix · EFC; TFRs and SIGMETs around are drawn.
- [ ] **Logbook**: your synced flights; one with an uploaded replay plays (map, radio, scrubber).
- [ ] **Logbook**: swipe a flight right → Share: the card draws, Share gives a link to send. The chart button opens **Wrapped**.
- [ ] Turn the phone's Wi-Fi off (use cellular): the badge changes to **Via server** and the map still moves.
- [ ] Handoffs and clearances pop up as banners.

## 7. The ground crew (with GSX, then without)

Turn it on in Settings → Ground crew. Say each on the ramp frequency ("tune ramp" to the copilot), and some on the intercom
starting with "ramp".

- [ ] "Catering, fuel and a GPU please": all three come, one after another, with no menu to answer. *If not:* Mark, and say which.
- [ ] "Fuel 60 percent" up front, and once with no level: when the truck's in position they ask how much, in time. *If not:* did
  the truck leave?
- [ ] "What's still outstanding?": what's going, what's waiting and on what, what's done.
- [ ] "Cancel catering" mid-service, while it's driving in and again once it's working.
- [ ] "Speed up catering": they say they can't, and offer to finish it. "Yes" finishes it.
- [ ] "Ground power off", "connect the jetway", "disconnect the jetway", the stairs. Asked twice, they say it's already done.
- [ ] A door they're waiting on ("open R4"): they tell you, and not every 15 seconds.
- [ ] "Start boarding" to the ramp, and "cabin, start boarding": the cabin crew answer. Boarding complete comes from them, once.
- [ ] Asked with the engines running, or moving: refused, saying why.
- [ ] **Pushback, each of left, right and straight:** with no clearance the tug waits; call ground; once cleared it connects by
  itself. "Release parking brake", "Cleared to start", "Set parking brake" (repeated until it's set), the disconnect and the hand
  signal on the right side. *If not:* Mark. **These are the first real pushes: export the session.**
- [ ] "Ask ground for the push" on the intercom is still the copilot's, and ATC's frequencies don't answer ramp words.
- [ ] Changing gate by voice: ATC agrees or says why not. Parked somewhere else than ATC gave: they say so, once.
- [ ] Each aircraft: iniBuilds A350 and A330, FSLabs A321, PMDG 777, Fenix, FlyByWire. *Note anything GSX waits on forever.*
- [ ] A cloud model on: something said your own way ("top up the drinking tank") is understood. Off: "say again".
- [ ] Without GSX (Settings → Ground crew → Without GSX): the sim's jetway, and the sim's tug. **Moves the aircraft.**
- [ ] From the phone, Airport Ops: request and cancel a service, and watch it change.

## 8. In your language (with [crew] language set: try one you speak)

- [ ] To the copilot, by voice: gear, flaps, lights, a heading, "ten thousand feet" and a speed said as words, a checklist. *If not:* Mark, and say what it wrote down in the log.
- [ ] Without a language model: "how much fuel?", altitude, speed, heading, time to go. The answer's in your language.
- [ ] With a cloud model: small talk, in your language, not falling back to English.
- [ ] "Ramp" in your language, then a service: understood and answered in it. The push's safety calls stay in English.
- [ ] "Cabin" in your language, then a coffee: understood and answered in it.
- [ ] The voice: can you understand it, and is it the right language? **Polish especially.**
- [ ] ATC in your language (Quick Settings, ATC, "ATC's language" on "Yours"): ask for the clearance in it. It comes
  in your language, in its voice, and your readback in it gets "readback correct" in it. *If not:* Mark, and say
  what the log shows you said.
- [ ] Through a whole flight in it: taxi, takeoff, the handoffs, a level change, the approach, landing. Anything
  said in English that shouldn't be? Mark it.
- [ ] A call in English halfway: ATC is in English from then on, and back in your language when you call in it.
- [ ] The copilot on the radio (if you give it the radio): its check-ins and readbacks in your language.
- [ ] With a cloud model: ATC's replies still in your language, not in English.

## What to send back

- The **Export session** zip from the IFR flight (and from any flight where something went wrong)
- Screenshots of anything that looks off
- `%LOCALAPPDATA%\LocalTC\logs\` if the app itself misbehaved
- This list, ticked, with notes
