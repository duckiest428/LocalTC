# Changelog

Every release of LocalTC, newest first. The app shows a version's section when an update is available,
and the website's changelog page is built from this file. Versions follow [semantic versioning](https://semver.org):
a new minor version adds features, a patch fixes them.

## [0.6.4] - Upcoming

### Added
- **A whole ramp, or a spot on it, asked for:** "taxi to the cargo ramp" (or the FedEx, UPS or DHL ramp) gets you there
  and the spot is yours to pick; "space 84", "spot 12" or "parking 40" gets you that one, even where the scenery
  draws it too small for your aircraft. The gate map gives those too, and says they're small.
- **Use your ChatGPT plan** (Windows, thanks to Alex Henry): Settings > AI & models > Cloud language models > Services >
  ChatGPT subscription. Sign in with ChatGPT in your browser, no API key, and ATC and the crew are answered from your
  Plus or Pro plan. Pick the model from your account's list, set how hard it thinks for ATC and for the crew
  separately, and test it there. Off until you turn it on.
- **Each cloud service can be switched off** in the same list, its key kept: only the ones switched on answer.
- **Parked aircraft at the gates on VATSIM and IVAO:** Settings > Traffic > "With VATSIM or IVAO". Off by default: with a
  network hybrid its aircraft are the traffic, as before. "Static aircraft" fills the gates and ramps with LocalTC's
  parked ones, nothing of its own moving, and one goes when a pilot of the network comes to its stand. "All of it" has the
  live flights too. It can be changed in flight. Left off with LocalTC's traffic on, the radio log says so as the flight
  starts.
- **LocalTC's own radio, for flying beside VATSIM or IVAO:** Settings > ATC > "LocalTC's own radio". LocalTC's ATC
  gets a frequency of its own, a third radio shown in place of COM1 at the top of the app (click it to type a
  frequency, or click one on the ATC tab), and hears you whichever COM your aircraft transmits on. It never tunes the
  aircraft's radios, so COM1 and COM2 stay free for the network's client: unicom, guard, its controllers. The copilot,
  and a handoff you read back, take LocalTC's radio to the next frequency.
- **VFR departures to the side:** "request right downwind departure" (or left crosswind) to the tower, or with the
  taxi call, is approved with the takeoff clearance ("right downwind departure approved") instead of straight out.
- **The ATIS on COM2:** with COM2 on an airport's ATIS frequency and listened to (its receive switch on) while you
  talk on COM1, the ATIS plays, ATC on COM1 talking over it, and it starts again when they're done. It stops when
  COM2 leaves it or you stop listening.
- **LocalTC on Linux, with X-Plane 12** (thanks to Szarikow): unzip the release's `LocalTC-X.Y.Z.zip` and run
  `bash install/install.sh`. It names what your system still needs with the command for your distribution (a
  compiler and Python's headers for the push-to-talk key, PortAudio, GTK's WebKit for the app's window), then sets up
  LocalTC, Whisper on an NVIDIA card, the voices and the models, and LocalTC in your app menu. Updates install
  themselves from the app, as on Windows. From a clone, `git pull` and run the script again.
- **LocalTC on Macs with Apple Silicon, with X-Plane 12** (early): a Mac app, LocalTC.app, that needs
  nothing else installed, or from the Terminal: unzip the release's `LocalTC-X.Y.Z.zip` and run `bash install/install.sh` (macOS 14 or later). It fetches a Python of its own
  if your Mac has none it can use, and LocalTC opens in a window of its own. Your settings, logbook and models are in
  `~/Library/Application Support/LocalTC`; what an earlier version kept in `~/.cache/localtc` is moved there. Updates
  install themselves from the app.
  - **LocalTC.app:** drag it to Applications. macOS asks for the microphone and the keys in LocalTC's own name, not the
    Terminal's; its recordings are with the logbook, and an update replaces the whole app, its signature checked first,
    putting the old one back if it can't.
  - **LocalTC isn't slowed down behind X-Plane:** macOS slows an app whose window is covered, and is now told that
    LocalTC is at work.
  - **Your flight on Discord** works on a Mac too.
  - **AirPods, or any microphone or headset, connected with LocalTC open** are in Settings within a few seconds, and used
    as the system's default from the next flight: they weren't there until LocalTC was started again.
  - **Push-to-talk:** Right Cmd unless you pick another key (a MacBook has no Right Ctrl), or a button on any yoke, stick
    or throttle, which keeps its number when it's unplugged and back. LocalTC says so when macOS doesn't let it hear your
    keys or use the microphone, with a button to the right page of System Settings.
  - **With two X-Planes installed** (a release and a beta), the airports, gates and procedures are read from the one
    that's running.
  - **Ollama** is installed from Settings > AI & models, as on Windows, and its app is found and started when a flight
    needs it. What only MSFS has (LocalTC's traffic, the
    ground crew, the taxi arrows, the toolbar button) isn't in Settings or the setup guide.
  - **Less work for the Mac beside X-Plane** (Settings > AI & models): speech recognition can run on the Apple GPU
    (experimental; a call takes about a twentieth of the CPU's time, and the CPU takes over if it fails), the simpler
    voices take about a ninth of the CPU's time a line, and "Least load on this Mac" sets those voices and turns off the
    language model on the Mac in one go. Speech recognition stays on the CPU unless you choose the Apple GPU.
- **A joystick or yoke button to talk on Linux** (thanks to Szarikow): push-to-talk, the intercom and the cabin, set in
  Settings > Push-to-talk as on Windows. With no controller connected, a keyboard key can be set there too: it said
  "Nothing pressed in 15 s" at once.
- **More boarding music:** five more tracks, ten in all, a different one each flight: "Jazz Brunch", "George Street
  Shuffle", "Laid Back Guitars", "Cool Vibes" and "Breaktime" (all Kevin MacLeod, incompetech.com, CC BY 3.0).
- **Jetways for the traffic (experimental, MSFS 2024):** Settings > Traffic > "Jetways for the traffic at the gates".
  Each of LocalTC's airliners at a gate, parked or a live flight, is parked by the sim's own ATC, so the gate's jetway
  docks to it. The sim picks the gate; where it picks one LocalTC can't use (another of LocalTC's there, your gate,
  beside you) it's asked again. A departure's jetway goes back before its push. An arrival LocalTC lands near you
  taxies in to the gate the sim gives it, and the jetway docks as it stops.
- **"Set managed":** the copilot pushes an Airbus's altitude knob for "set managed", "start the descent" or "push the
  altitude", and on the Fenix too. Cleared to "descend via" at your cruise level it sets the altitude and leaves the
  knob until the top of descent; still level two minutes past it, the copilot starts you down.
- **A quiet cruise looks further for traffic:** with five real flights or fewer around you up there, they're taken from
  80, then 105 nautical miles out instead of 60, and back as it fills up or you start down.
- **X-Plane 12 named beside MSFS 2020 and 2024:** in the installer's welcome page, the setup guide's "Load the aircraft"
  step (in all ten languages), the README (a badge, the requirements, and how X-Plane connects) and the banner.
- **The centre offers a shortcut before giving it:** when a direct further down your route saves real miles, the
  controller now asks ("direct OSPOK is available, it saves about 15 miles, advise if you'd like it") instead of
  clearing you straight to it. "Yes please", "affirm" or "request direct OSPOK" gets the clearance; "negative, we'll
  stay on the route" gets a "roger". In all ten languages.
- **Ground sorts out who goes first with LocalTC's traffic:** one of LocalTC's aircraft crossing ahead of you gets you
  "hold position, give way to the Delta Airbus A321 crossing left to right", then "continue taxi" once it's past; if
  you'll be there first, it's the one held ("hold position, traffic crossing ahead"), short of your taxiway. One
  coming the other way holds at the junction short of your taxiway ("continue taxi, the Airbus A321 is holding for
  you"); only one already on your taxiway goes another way round or pulls off, and if neither works, ground gives you
  an amended route round it from where you are.
  You never wait more than a minute and a half: after that, the traffic waits instead. In all ten languages.
- **The sim's own AI aircraft for business jets and light aircraft:** MSFS 2024's Citations, Phenoms, King Airs, PC-12s,
  TBMs and others, in their liveries, fill the GA ramps alongside FSLTL's few, a mix of types with no one model taking
  over a ramp. Settings says when no light aircraft or business jet models are installed (the GA ramps then stay
  empty).

### Changed
- **Uninstalling from Windows Settings > Apps removes everything**, with a tick for each part: the downloaded models and
  voices (the language model in Ollama too), and your settings, logbook, recordings and sign-ins. Untick what you want
  to keep. LocalTC's packages in the sims' Community folders go as well. Ollama itself stays, as other apps may use
  it. (The new uninstaller comes with LocalTC-Setup.exe: an update from the app keeps the one you have.)
- **Freight airlines park on the cargo ramp**, not at a passenger gate.
- **The voices:**
  - **Your crew's voices are theirs alone.** The copilot's voice is set aside before anyone speaks, and the cabin
    crew's and the ramp's as soon as they first talk. No controller, ATIS or other flight's pilot is ever given one of
    them, or a blend with one of them in it, even when every other voice is taken.
  - **Each frequency is its own controller.** Every sector of a centre, and every approach and ground frequency, is a
    different person, as in the real thing. The other flights on it hear the same one.
  - **More voices where there are more controllers.** Regions with more controllers have more voices to draw on. Each
    new voice is a blend built on one of the voice library's better voices. It's kept only if it sounds unlike the
    others and Whisper still understands it through the radio as well as the region's own voices.
  - **Clearer and quicker.** Voices are brought to your sound card's rate, and each person's pitch is set, without the
    dulling and faint fizz of before. The radio effect does a line's work in a third of the time and the cabin's
    announcements in a sixth, with the same sound.
- **Your Discord profile shows the flight number and the aircraft type:** "AC 757 · CYYZ → KSAN · Cruise · B757".
- **The live view of your flight uses one connection to LocalTC's server:** while somebody follows along (the phone away
  from your Wi-Fi, or the website's Flight Tracker) the position went up as a request of its own every second. A flight
  is now a single connection: the position shows the moment the tracker is opened, and a call typed there is
  transmitted at once instead of within a couple of seconds. Where a network doesn't allow it, it works as before.
- **Nothing sent that nobody sees:** with no one following, the miles to go counting down are no longer sent up every few
  seconds.
- **Live Flights every 30 seconds in a steady cruise**, and still every 10 in a climb, a descent, a turn and on the
  ground. The map moves your aircraft on in between.

### Removed
- **Pollinations is gone from the cloud language models:** the one service with no key answered once every 45 seconds at
  best, and lately not at all. The cloud needs a key now, and Mistral's is free (no card). With the cloud on and no key,
  the radio log says so as the flight starts.
- **The in-game charts:** MSFS 2024's own charts are out of the EFB and of LocalTC's window in the sim: they
  were unreliable and could take LocalTC down. The EFB's Charts tab is ChartFox's again.

### Fixed
- **Vectored away from a diversion airport, back and away again:** within 40 miles, approach vectors a diversion as it does
  any arrival: one pattern, the descents on the way, and the approach clearance with the turn onto the final. The headings
  used to be worked out afresh each minute, with no descent, until the flight happened to cross the final and was cleared.
- **The altimeter setting with a descent out of the flight levels:** cleared from at or above the transition altitude
  (18,000 feet in the US) to an altitude below it, or down an arrival, the pilot gets the altimeter setting (the QNH) with
  the clearance, once from each controller. It was left out until the aircraft was already below.
- **"You appear to be off course" while on course:** on the way from the airport to the route's first fix, center took the
  miles still to go for miles off the route. That leg counts as the route now, and so does the line of a direct ATC gave
  you. "We're following the route" is taken as the answer, where it could get "say again".
- Approach's first descent stays above the mountains between the aircraft and the airport, and a higher altitude given for
  the terrain isn't called a climb to an aircraft still above it.
- **Vectors to the nearest five degrees** ("turn left heading 080", not 079): the downwind, the base, the turn onto
  the final, headings round weather and to a diversion, and those given to other traffic.
- **The mountains around the destination remembered:** ATC keeps the terrain around the departure and destination airports
  for the whole flight. On flights of about an hour or more it was forgotten on the way, and an arrival among mountains
  was brought down as over flat ground.
- **Brought down on vectors, then told to climb again:** a descent on vectors stops at an altitude good for the
  headings still to come (the downwind, the base and the turn onto the final), not only the one being flown: no more
  "climb and maintain 6,000" on the downwind after a descent to 4,000.
- **"You're past your descent point" on an arrival flown to its altitudes:** ATC goes by the arrival's own published
  altitudes now, and says something only when you're too high to make one of them, not by a straight line from the flight
  plan's top of descent.
- **Cleared for the approach too far out:** on an arrival that leads onto the approach, the clearance comes within about
  10 miles of where the approach starts. It was 25.
- **The copilot makes the requests you ask it to:** "request direct OLM", "request the ILS", "request vectors", "request
  runway 35" or "request to divert to KTIW" goes out on the radio. It answered you on the intercom, and ATC never heard it.
- **"Request RNAV 35"** gets runway 35 without the word "runway" in it. It got the approach to the runway in use.
- **A callsign's digits aren't an altitude:** "N900SB, 16,900 descending 8,000" was read as 900 feet.
- **"No descent clearance yet"** isn't said once ATC has cleared you down, and after a diversion the top of descent is worked
  out for the new airport, not taken from the plan to the old one.
- "Flight level 17,000" isn't said for 17,000 feet.
- **The copilot asks for another level:** "request a climb to FL240", "requesting climb", "get us lower" or "make a radio
  call to request FL240" is asked on the radio. It said "climb requested" and ATC never heard it; it doesn't say it has
  called them any more when it hasn't.
- **Tower keeps you until you're across its runways:** landed with a parallel or another runway in use between you and the
  gate (Seattle's 16C from 16R), tower has you hold short of it, crosses you, and only then gives you ground. Ground and
  tower sent you to each other. "Holding short of 16C" on the way in gets you across, or held for traffic, from either
  of them, never a takeoff clearance.
- **The pushback faces you the way you'll taxi,** from where the push ends; where the lane behind the gate is joined from
  the other side it was the wrong way round. "Request tail right" gets you tail right, and if the side was lost ground asks
  "tail left or tail right?" where it said "unable".
- **"Direct" to a fix you don't have:** a fix name heard wrong is matched to your own route first, and never to another
  departure's. "Unable", or "we don't have that point", takes the direct back; it was asked for again.
- **No "roger" to your readback:** ATC's own words said back where no readback was needed get no answer, and "copy that"
  isn't said to a readback ATC still wants.
- **RNAV is said "R-NAV"** by every voice, not spelled out letter by letter, and heard better when you say it ("RNAB" and
  "RNAG" are RNAV).
- **The language model set to leave memory when the flight ends** could now and then be loaded again at that moment, and
  stay for half an hour.
- **Stop, or closing LocalTC, while it waits for the simulator** took 15 seconds, and is now at once.
- **Closing LocalTC with its page still open in a browser** (Ctrl-C, or an update) no longer waits 20 seconds before it ends.
- **Thunderstorms, hail and ice pellets in the ATIS** (with thanks to Plane14, as the five below): a real report's "TS",
  "GR", "GS" or "PL" was read as no weather at all, and so was any group with two kinds ("TSRAGR", "-RASN").
- **After "cancel IFR", or flight following ended,** ATC kept the altitude, heading and speed it had given, and said them
  when asked for your clearance. They end with the service.
- **A frequency that flickers for a moment** isn't the pilot retuning any more: it dropped the calls, check-ins and
  tunes the copilot had waiting.
- **A radio slow to change frequency:** the copilot tries for longer before it skips the call.
- **Turboprops in X-Plane** were taken for jets ("no reversers" after landing a King Air).
- **A part of LocalTC that fails during the flight** is named in the log.
- **The approach you ask for by its letter:** "can we get the RNAV Zulu" got the RNAV Yankee. Without asking, ATC now
  picks the one your filed arrival leads onto, so it can be flown straight from the arrival; and an RNAV (RNP) approach
  comes after an RNAV (GPS) one with a glidepath. Asked for the approach you're cleared for already, ATC says so
  instead of "unable".
- **No arrival information:** cleared to "descend via" an arrival, you never heard which approach to expect, from the
  centre or from approach. Approach now says it when you check in.
- **Left on runway heading:** a centre that took the flight over already level at a low cruise never turned it on course.
- **"Moving without a taxi clearance" on VATSIM or IVAO:** no such alerts, for the takeoff and landing too, and no "we
  don't have our clearance yet" from the copilot, while one of the network's controllers has you.
- **The copilot's check-in after a moment on another frequency:** tuned away before it was made and back again, it's
  made after all.
- **"JETS" as the aircraft type** on Live Flights: some X-Plane aircraft carry that word where the type goes. The type
  comes from the aircraft's name then, or the flight plan. The Beluga and the A300 are known by name.
- **"I couldn't set 10,000" while you're turning the knob yourself:** the copilot leaves it to you.
- **"Speed 180 until five mile final", then a turn away from the field:** not said any more before the vectors round.
- **"Caution high density altitude" in winter:** said at high airports only when it's warm, by the FAA's temperatures.
- **"Has the traffic"** is heard as traffic in sight.
- **Delta's callsign in a readback:** with "Readbacks must include the callsign" on, no readback of a Delta flight ever
  passed, by voice, typed or the copilot's ("I still need the readback of callsign"): "Delta" was taken for the letter
  D. A callsign speech-to-text only half got counts too, as it does on a first call.
- **ATC silent after asking for the callsign:** with a language model, the readback that followed made ATC fail, and
  nothing was answered.
- **The copilot says a VATSIM or IVAO frequency once**, not every ten minutes. With LocalTC's own radio, LocalTC now goes
  by the aircraft's radios for who you're with on the network: on one of its controllers it's quiet, and nobody tells
  you to set the frequency you're on. 135.505 counts as 135.500.
- **"Out of VATSIM coverage" while on their ground or tower:** a controller with transceivers across a whole region was
  placed in the middle of them, far from their airport.
- **"In the United States" on a domestic flight:** the cabin crew name the country only on a flight from another one.
- **Real gate names came back "Not Acceptable"** from OpenStreetMap's server, so airports kept the scenery's.
- **The tower's pattern entry on a short VFR hop:** a flight that never levels off for long stays in its departure
  phase, and calling the tower ahead got only a "roger", then the landing clearance at "long final". It now gets the
  pattern entry ("enter right downwind runway 28R"), with the runway in use there, not the one you left.
- **Flight following with the taxi call:** "ready to taxi, VFR to Montgomery, request flight following" got the taxi
  but no squawk code; ground now gives both. Asked of the tower just after takeoff, it's given there too, not first by
  departure.
- **The copilot stops saying "Say again?" when its model gave no answer:** it says "Sorry, can't answer that right now."
  and the radio log says why.
- **The copilot's key works on keyboards with AltGr:** Right Alt (the intercom key) on a German, French, Polish or other
  keyboard with AltGr comes with a Left Ctrl of Windows' own, again and again while it's held, and LocalTC took every
  press for a shortcut and threw it away: the key lit up and the copilot heard nothing. Only a real key with it (Alt+Tab)
  makes a shortcut now. And a press of the copilot's key that comes to nothing says why in the radio log ("held only
  0.2 s", "the microphone sent only silence", "used in a shortcut").
- **A 737 nose to nose with you at a junction:** one of LocalTC's coming along the taxiway you're about to turn onto
  now goes by first, at its own speed, and turns off further on to its gate, while ground holds you short ("hold
  position, give way to the WestJet Boeing 737 crossing left to right", then "continue taxi"). It used to stop there
  "taking another way round", then come up to you and stand.
- **The push isn't held for traffic that isn't coming your way:** ground looks at where LocalTC's aircraft are going,
  not only at how near they are and which way they point.
- **Aircraft without a jetway:** the Dash 8s, ATRs, CRJ-700s and freighters, whose models take none, no longer stand at
  jetway gates as if one were coming, nor on a 777's gate: they go to the smallest gates they fit, and the gates with
  jetways get aircraft that use them.
- **De-icing, then the taxi:** "done de-icing, request departure" from the pad gets the taxi to the runway, not "contact
  tower", and asking ground for a taxi after being sent to tower gets you one. GSX's "Select Position" page is never
  read out over the interphone: if it comes back up, the crew picks its de-icing again.
- **Tower knows its runways:** say you're holding short of a runway the airport doesn't have ("32R" at Calgary) and tower
  puts you right and clears you from the one you're at. Lined up on another runway than the one you're cleared for, it
  takes the clearance back before you roll ("hold position, cancel takeoff clearance, you're at runway 35R"), then
  clears you from there if that runway can be used.
- **London's arrivals end in radar vectors:** the STARs into Britain end at a holding fix, and approach now vectors you
  from there instead of clearing the ILS from 14,000 feet. Anywhere, cleared for an approach and flying straight on
  past the arrival's last fix, you're taken back for vectors once you're three miles off the way in, not once
  you're 25 miles past the field.
- **Edmonton is "ED-men-ten"**, and Moncton, Kelowna, Dubai, Reykjavik, Bremen, Karlsruhe, Stavanger, Fukuoka and some
  fifteen other places are said as they are there.
- **Ground vehicles cross the runway by the end in use** ("cross runway 35L", not "17R").
- **Two of everything:** Start pressed twice quickly started two whole flights: two copilots, two of every aircraft and
  vehicle, and only one of them could be stopped. The second press does nothing now.
- **No more vectors off your arrival:** ATC never takes a flight off its filed STAR "for descent", however high it is. With the
  STAR changed to another runway's ending, its entry fix was also put in the route a second time after its end, so a flight
  with forty miles of arrival to fly was taken for one past all of it. The STAR is flown to its end, and "descend 4,000,
  cleared ILS" comes on the way, where it was held at 6,000 until the turn onto the final.
- **One aircraft can't stop all the traffic:** a type with no wingspan listed (a 777-300 in the live data) failed the whole
  traffic every second, and everybody stood where they were until it had gone. The size is known now, and a fault with one
  aircraft, or in one part of the traffic, leaves the rest flying.
- **The same warning counts up on one line** ("... (12)") instead of filling the radio log with itself.
- **Landings touch down on the runway that's there:** LocalTC's arrivals came down to the airport data's runway height, tens of
  feet under (or over) the sim's at some airports, and not counting how high the model sits on its wheels: into the
  ground at the approach's rate, then up out of it level. They use the sim's ground now, flare, touch down on the mains,
  hold the nose off and lower it over several seconds. A takeoff lifts off from where its wheels are.
- **No parked aircraft hovering over its stand:** far from you the sim's ground is only roughly right, and one that parked
  there kept that height. It's asked again as you come nearer.
- **An aircraft you're told to follow keeps going:** closing up behind it in a turn made it stop dead to give way to you.
- **Tower crosses you over a runway in use:** with anyone taking off, waiting at it or on its final, ground sends you to tower
  for the crossing, and tower sends you back.
- **"Number 2" means it:** at the hold line nobody waiting at another entry is counted ahead of you, and they go after you. "Number 2
  for clearance, stand by" is followed by a wait, not by the clearance in the same breath, and is always said that way.
- **Hong Kong sounds like Hong Kong:** its controllers, pilots and crews have Hong Kong accents and voices, not British ones.
- **Gates with a side** ("N60R") are heard whole, with no "N60 isn't available" for a gate you did get.
- A frequency written down with one digit too many ("1251025" for 121.025) is the one you were given. Traffic that has passed you
  the other way isn't called any more. The ground crew asks for the parking brake once the tug has lifted the nose gear.
- The airports' real gate names aren't asked for at every airstrip flown over any more, which had OpenStreetMap's server turn
  LocalTC away by the time it needed the destination's.
- **Nobody crosses ahead of an aircraft on the runway:** ground looked only at the arrivals on final, and could clear you
  across with a departure rolling towards you. Now you hold short for anybody rolling on it, taking off or landing, and
  are cleared across once they're by. A crossing given minutes earlier is taken back if somebody's coming as you reach
  the line, and LocalTC's own departures and arrivals wait while you cross. In all ten languages.
- **The live flights no longer run dry during the day:** one of the two live sources answers some 500 times a day, and it
  was asked so often that it had nothing left after two and a half hours of flying. For the rest of the day you had only
  the other one's aircraft, which at some airports is hardly any. It's now asked when it helps, more often round an airport
  than in the cruise, and lasts the whole day; and both sources' flights are shown together.
- **With few real flights about, you get all of them:** on the ground, everybody within 60 nautical miles, not only the
  airport's own.
- **Short of frames, only the static aircraft go:** never a live one. What's slow and what's spare is judged by your own
  sim's best, a short dip changes nothing, and the static ones come back. A few slow minutes (the boarding starting) used to
  take the traffic down to 20 live and 10 parked aircraft, and only 35 frames a second brought any back.
- **More live flights at the airport:** on the ground, the arrivals for your airport are taken from 40 nautical miles out
  (it was 15), so they're there from the start. Flights that landed in the last hour and a half, and a few real
  departures to come, stand at the gates beside the live ones. Flying in, the live flights come first and the parked
  aircraft from 10 miles out, the other way round from the departure.
- **"Line up and wait" again:** it comes as the aircraft ahead starts its roll, never with one still lined up in front. At
  the hold line you're no longer held for minutes behind somebody waiting at another entry.
- **Other aircraft stop at the hold line:** with the nose at it, where a big one used to stop well past it. One landing on
  the parallel runway is no longer sent around for you.
- **One altitude on the way down:** the descent goes to a round altitude clear of the ground around the airport (3,000 to
  6,000 feet where there are no mountains) and stays there until you're established: no 1,900 feet, no climb
  back up, no steps. It's given three minutes before the top of descent for the level you're really flying.
- **The arrival is flown to its end:** filed for another runway than the one in use, the same arrival now has its ending
  for the right runway, and no vectors while there are fixes left to fly. One speed at a time.
- **Stations and places by their names:** Sydney Approach (it was "Walton Approach"), and "cleared to Sydney" or "Helsinki"
  where the airport has another name.
- **Long clearances are read slower:** a taxi route or a route clearance, not "contact tower".
- **Your readbacks in the log as you meant them:** once it's right, "Good for takeoff", "Holtra of runway 9R" or "via A2, A
  Gulf, into 6" is written as it should be. "Gate" heard as "gay", "deboarding" as "keyboarding", and a digit of your
  callsign out of place are understood.
- **The iniBuilds A380:** the copilot turns its altitude, heading and speed knobs, and has its APU, seat belt and landing
  light switches.
- **The copilot:** the fuel warning once, and once more an hour from landing; "thirteen hours thirty-two" and "twelve point
  eight tonnes" said as numbers; flight levels when checking in; and no "080 set. I couldn't set heading 080".
- **The on-block time of a long flight:** it counted ten hours late as you left the gate. An hour or more is now shown as
  hours and minutes.
- **LocalTC's traffic stands on the ground at airports that aren't flat:** taxiing up or down a slope it kept the height
  it set off at, so it sank into the taxiway or floated over it. Its height now follows the ground all the way; the
  ground vehicles' too.
- **No more standoffs among LocalTC's traffic:** its taxi routes go with the others' instead of against them, as an
  airport's do. Two that still end up in each other's way get past each other within seconds, where they used to stand
  there for good and block everyone behind them. Each runway spaces its own departures, so the line for one no longer
  holds up the other's. And working out who gives way takes a small part of the processor time it did.
- **Other flights wait for their clearance to be said:** they set off as they asked for it. Now they push, taxi, cross
  and line up once the controller's words have been heard. Tower also gives them "line up and wait" and "no delay".
- **Taxi routes of a few taxiways:** ground keeps to as few of them as it can (Madrid's 14L: "I9, M, G6, A, KB, K2" in
  place of twenty, and no longer across 14R), and names the links ("LINK 3").
- **Runways on your taxi route:** one nobody's using is crossed in the taxi clearance itself ("cross runway 34"); one in
  use you hold short of and ask ground; a very busy one, ground sends you to tower for. In all ten languages. The stop
  bar of the taxi guidance is at the airport's own hold line.
- **ATC doesn't talk over a long readback:** it asked "did you copy?" half a minute into one, and for "a readback of the
  hold short" while your words were still being worked out. Asked for one thing missing, it no longer reads you the whole
  clearance again after it.
- **One descent, not four:** the first altitude on the way down accounts for the mountains on your route. ATC also no
  longer clears you direct to "TOD", and gives one heading for a turn instead of a few degrees and then the rest.
- **Heard right:** "can we get a gate 9, sorry, gate A9" is A9, "Gulf" is golf, and a frequency with one digit misheard
  is taken as read. Your callsign isn't said twice. "Number 3 for the approach" doesn't become number 7.
- **"Follow the A320 ahead"** once for a line, and not when you're nearly at the holding point.
- **The iniBuilds A350's APU:** the copilot starts it with its own switches. It reads as running all flight, so "getting
  the APU going" did nothing, and the cabin went dark with the engines.
- **The copilot** tells you of the destination's weather again only when it's a good deal worse, says first what changed
  in a new ATIS, and doesn't call a taxi speed you've already slowed from.
- **"Deboarding please"** at the gate no longer gets "ready for takeoff" from the cabin, and "request pushback and start
  up" on the ramp's frequency is the push, never the ground power unit.
- **Ground vehicles keep off your taxi route:** they wait beside it, or pull off onto the grass, instead of stopping on it.
- **One aircraft, not two:** an arrival's copy that takes its jetway stays out of sight until it takes over.
- **Other flights' clearances** name where they're really going: a Qatar Airways flight out of Heathrow was cleared to Dubai.
- **The sim loading your flight again no longer starts LocalTC over:** after a crash of the aircraft's own systems, or of
  the sim, load the flight again in the air and it's the same flight: your clearances, level and squawk, the controller
  you're with, the copilot and the cabin all carry on. It works when you pick it up further along the route too. The
  copilot puts COM1 back on the controller's frequency (the sim resets it as it loads, which used to count as you
  tuning away, and nobody called ATC again) and dials the squawk back in. No "Altitude! 1,900 high" while the
  altimeter settles.
- **A taxi route from every gate:** where the scenery leaves a gate's lane short of the taxiways (gate 74 at Calgary,
  by 29 m), ground said only "runway 35R, taxi to the runway", and LocalTC's own traffic could never leave it. The lane
  is now joined to the nearest taxiway, so you get the whole route.
- **Nobody stands on your taxiway waiting for you:** one of LocalTC's that found another way round you was still told
  to stop where it was every second, and stood there until you'd taxied through it. It turns off at the junction and
  goes. It's seen coming from 900 m, not 400, and when ground gives you your route, anything that would come down it
  the other way is sent another way at once. It no longer goes round in a circle to come back at a junction it has just
  passed, turns round on a taxiway after pulling aside, or takes a three-kilometre way round to let another by.
- **The real flights on the ground come first:** at the gate the live flights come from 15 nm around, from 25 once you've
  got your taxi clearance, and from 60 in the air. Those only flying by are left out on the ground beyond 8 nm, and any
  places left go to the ones on the ground. With the sim short of frames, static aircraft out of your sight go first,
  down to ten, before any real flight does. Those beside your gate are there in the first minute and a half, and no
  more are made behind you as you taxi off. Settings > Traffic counts them apart: real flights, how many of those are at
  their gates, and static ones (the "Up to" is for static ones only).
- **Fewer go-arounds for LocalTC's traffic:** an arrival was sent around at three quarters of a mile with a departure
  still on the runway, even one at 110 knots, 1,700 m down it. Now only if the runway's still not going to be clear.
- **The copilot starts the descent properly:** past the top of descent with the cruise level still in the window, it
  sets the altitude you're cleared to before it pushes the knob (it pushed at 39,000 ft, seven times over, and nothing
  happened). If the aircraft still isn't going down after two tries, it tells you.
- **The copilot answers "say intentions"** when it has the radios ("we're following the route in our flight
  management"), and that controller doesn't ask again. The weather at a destination you've flown past isn't read out
  any more.
- **Directs count from where you are:** flying past a fix of your route some way off it counts as passing it, so a
  centre doesn't offer you a "shortcut" to one behind you, and LocalTC started (or loaded again) half way is on the
  right leg from the start.
- **Holds only when they're needed:** a delay that speed control and vectors take up (up to 8 minutes beyond the time
  to the field) gets "reduce speed to 250 knots, number 6 for the approach" instead of a hold. A hold is now at the
  start of the arrival (the STAR's first fix still ahead, up to 90 nm out), not at its last fix where the vectors
  should be. No more than three other flights are held with yours on the frequency (Dubai's had eleven), and LocalTC's
  own arrivals don't circle on top of one already circling.
- **Fewer words on a busy frequency:** no "now number 6, delay 10 minutes" updates, no greetings and no sign-offs
  when the frequency is busy; the instruction alone.
- **Everybody sounds different:** each controller has their own way of saying things, and uses it with the other
  flights as well as with you (the other flights' lines were picked at random, so every controller sounded like every
  other). Each crew of the other flights reads back its own way too. About 80 more wordings for the calls heard most
  (handoffs, check-ins, climbs, descents, headings, speeds, directs, approach clearances, hold updates), shaped by
  about 15,800 real controllers' lines from public research transcripts (UWB-ATCC, ATCOSIM, ATCO2) and the FAA's
  phraseology; every one still says what must be read back. Outside the US, handoffs end the way real controllers'
  do: often with nothing, else mostly "goodbye", "bye bye" or "bye", rarely "good day".
- **More ways to say it, on the ground and in the tower too:** about 110 more English wordings for taxi clearances
  ("taxi to holding point runway 24 via B", "runway 24, taxi via B"), push and start, runway crossings, line-up,
  vacating ("vacate via B, contact ground 121.9", "when vacated, contact ground"), the approach clearance and
  intercept, check-ins and holds. ATC in the other nine languages has about 55 more wordings in each, for the 35 calls
  heard most (they were said one or two ways): each country's own wording and sign-offs ("auf Wiederhören", "bonne journée",
  "hasta luego", "do widzenia", "до свидания"). Outside the US some controllers name the next centre by its place
  alone, as in the transcripts: "contact Rhein 120.92", "contact Reims 134.4" (never a tower or an approach), and
  none says "so long" or "have a good one", which are American.
- **A word in the crew's own language:** European controllers often greet or sign off a crew of their own language in
  it, and LocalTC's do too, now and then: a Lufthansa crew in Germany may hear "contact Langen Radar 128.95, tschüss",
  an Austrian one "servus", Air France "bonjour" and "au revoir", Alitalia and ITA "buongiorno" and "ciao", Iberia
  "adiós". The instruction stays in English, and the voices say the word as it's said. Never in the UK, Ireland or
  the US, and never to a crew from elsewhere outside the multilingual centres (Switzerland, Belgium, Luxembourg).
- **"Line up runway 24 and wait" and "descend now to FL110" are understood** when read back that way (European crews
  do), so ATC can say them that way too.
- **The copilot, the cabin crew and the ramp say things more than one way:** the copilot's routine calls ("FL240
  set.", "Speed checked for flaps 2.", "Level at FL350.", a checklist's prompt, off blocks, the gear prompt) and its
  short replies ("Asking.", "Copy.", "Say again?") have several wordings each; the calls that switch something and
  every safety callout keep their standard words. The cabin crew's replies to you have three or more wordings each,
  and in the other nine languages their calls to the flight deck (boarded, cabin secure, everyone off) and their
  replies have more than one. The ramp's lines in the other nine languages (the tug on its way, each service done,
  the farewell) have two or three wordings each, and the English lines that had one have two.
- **Head on, one holds:** two aircraft coming at each other on the ground, yours and one of LocalTC's or two of
  LocalTC's, no longer both carry on until they're nose to nose and one turns round on the taxiway: the one to wait holds
  at the junction short of the other's taxiway and goes on once the other's by. Another way round only for one already
  on the other's taxiway, and never one that crosses a runway its own way didn't (an A330 at Madrid went off across
  14R). Nothing ever backs down a taxiway any more: an aircraft can't reverse, and one was "pushed back" 215 m at
  2 knots; with no way out at all it waits, and is taken away only where you can't see it go.
- **Taxi routes an aircraft can follow:** no turn sharper than 120 degrees from one taxiway onto the next (Lisbon's "H1,
  U" was a 173-degree turn back onto U: now "H1, U, G, T, W"); and the scenery's apron lanes ("GATE4" at Madrid) are
  no longer named in a clearance.
- **"Give way, then follow" only when there's something to give way to:** one already ahead of you in line (holding
  short of the runway) is "follow the Ryanair Boeing 737"; "give way to the ..., then follow it" is for one joining
  your taxiway ahead of you or crossing ahead, out to the same runway. In all ten languages.
- **No go-around for one turning off:** an aircraft turning off the runway at an exit, its nose already off it, well
  down the runway, isn't in the way any more (an A320 2 km down Lisbon's 20, turning off at 9 knots, had you sent
  around at three quarters of a mile).
- **Lisbon's 4,000 ft is "4,000 feet":** a transition altitude is itself an altitude, so ATC and the copilot no longer
  say "FL040" where the transition altitude is 4,000 ft (or "FL060" where it's 6,000); above it, flight levels. The
  US's 18,000 is still FL180.
- **The copilot knows the arrival's restrictions:** cleared down to 4,000 on a STAR that holds you at 7,000 for a
  while, it no longer says "We're cleared to 4,000, still level at 7,000" while you fly the STAR's restriction.
- **The copilot is one voice:** his readback on the radio waits for what he's saying on the intercom, and the other way
  round, so you never hear two of him at once.
- **More voices where a region has few:** when every voice of a region is already talking (Spain's men are two Kokoro
  voices: Barajas Tower and Madrid Departure were one man), a new controller gets a new blend of that region's own
  voices, the one least like anybody already on the air.
- **The traffic on the ground sits on the ground:** some aircraft models sat several feet into the ground (an FSLTL
  737 at Madrid's holding point) or floated over it. Each model's height on its wheels is now read once from the sim
  as it's made, and used to place it, instead of its centre of gravity's figure.
- **The jetway's aircraft rolls to where it parks:** an arrival taxiing in to a jetway gate stops where the sim's ATC
  parked its copy, a few metres short of the stand's mark, instead of stopping on the mark and rolling back to it.
- **Static aircraft have one limit:** the first "Up to" in
  Settings > Traffic is now every static aircraft, on the ramps and at the gates together (30 at Kennedy was 30 on the
  ramps and 30 more at the gates); the second, how many of those at the gates at most. Its default is now 30.
- **Runway crossings are called before the runway:** LocalTC's departures saw a runway only 40 m ahead of their nose,
  so after a turn "cross runway 04R" came as one was at its edge. They look along their taxi route now: called from
  200 m, stopped 50 m short if the call hasn't come.
- **Two cautions are one:** "caution low visibility and snow on the runway", not "caution ..., caution ...".
- **What you said, heard better:** "Queer for takeoff" is "Cleared for takeoff"; "119.1 squawk, 3633" is
  "119.1, squawk 3633".
- **The copilot waits longer at the top of descent:** it says you're past it after 3 minutes, and starts the descent
  itself (hands on) only after 6, not 2 (LocalTC's top of descent can be ahead of the aircraft's).
- **No endless gear commands:** the sim's own parked models (a Phenom 100) have no gear to set; they were told to lower
  it every six seconds for hours, a SimConnect error each time. Now four tries at most, and none for those models.
- **LocalTC's traffic on the ground no longer shakes:** between two of LocalTC's moves the sim's own physics sprang an
  aircraft up and down on its gear, a foot at a time (a 767 at Miami read 24.0 and 25.1 ft by turns, twenty times a
  second), worst on the takeoff roll. The sim's physics is switched off for LocalTC's aircraft on the ground (on again
  in the air); measured since, one height every time.
- **The gates make room:** "auto" gates are "up to" the hour's share: as live arrivals and replayed departures take
  gates, a parked filler out of your sight goes every minute until it's back to that share. Dubai's departures are
  replayed as well where the feed hears fewer taxiing out than climbing out (2 against 4 was taken for its own).
- **No aircraft made again and again:** with the live feed switching sources every poll, a flight dropped out of the ones
  shown for a moment was taken away and made again every two seconds (Finnair 1077, thirteen times through the sim's
  jetway parking). One already in the sim now stays until it's been left out for half a minute.
- **ATC's words:** "follow the Finnair ATR" isn't "alpha tango romeo" (nor "T B M", "M D eleven"); a taxi asked for "to
  the runway" doesn't add "expect runway 22R for departure" to a clearance that names it; a taxiway the scenery numbers
  Z10 isn't renamed Z11 from OpenStreetMap (a different letter, as at Des Moines, still is).
- **The ramp's calls in a row** don't each open with "ground to cockpit": only the first of a conversation does.
- **X-Plane connects:** LocalTC reached X-Plane's web API as "localhost", which Windows tries as IPv6 first, and X-Plane
  only listens on IPv4. Every request lost 2 seconds (12 seconds to connect), and where a firewall drops IPv6 instead of
  refusing it, the connection never opened and LocalTC stayed at "Connecting to the simulator". It now goes straight to
  127.0.0.1: connected in a fraction of a second.
- **Aircraft types said as people say them:** the copilot's "in the A350" was "in the alpha three five zero", and the
  cabin's "A350-1000" "A three hundred fifty dash one thousand". Now: "A three fifty", "A three twenty-one neo", "seven
  thirty-seven eight hundred", "triple seven", "E one seventy-five", "C R J nine hundred".
- **Nothing a voice reads wrongly:** GSX's menus read out without their snowflake and brackets, a language model's
  *emphasis* and emoji left out, "8:47 pm" said "eight forty-seven", "66°F" "sixty-six degrees Fahrenheit", "1+F" "one
  plus F", "TA/RA", "&", "%" and "Ft Lauderdale" as they're said.
- **Accents:** "hotel", "tango" and "zero" have one pure "o" in the accents that had split it in two (heard as "Houtel");
  "one" is never "von"; the Finnish accent hardens b and g only at the end of a word ("gate one four" was "Kate von
  for").
- **Other flights' pilots:** a voice given to a pilot heard once is free again once six others have spoken since (on a
  long flight every voice had gone, and three pilots in a row on one frequency shared one), and each new pilot is
  given the voice least like the controllers' and the pilots' just heard.
- **"Can we speed up boarding?":** a request that starts with "yeah" just after the cabin mentioned boarding was taken
  as "yes, start boarding" ("boarding's starting right away"). Only a plain yes to their offer starts it now.
- **De-icing at a pinned pad with GSX:** GSX still gave the gate you'd left as your stand, so LocalTC called its
  de-icing directly and GSX's position page went to its military ramps, read out to you. At the pad it's now always
  GSX's own "Request De-icing service here" row.
- **The gates:** "auto" keeps a quarter of each size of gate free (two at least), so a widebody arriving finds a heavy
  gate (at Helsinki 13 of the 14 round your A350 were filled). With jetways, a stand the sim picks is taken whatever
  the scenery's radius says (at LAX nearly every pick was turned down: 737s at gates 31 to 84, A350s at 150 and 154) and
  a remote one too, and a flight the sim couldn't park isn't asked again every few minutes.
- **Replayed departures** start after a minute, not two and a half, where the live feed has nobody on the airport's
  ground at all.
- **Add-on airports:** an airport fetched once kept its old layout for good, so a scenery installed since (Flightbeam's
  Phoenix, with 249 stands where the default had 183) went unseen by ATC and the traffic. It's now read from the sim
  again once each session, and LocalTC's aircraft there keep their stands.
- **The sim's toolbar window:** its text now grows and shrinks with the window, so a larger window is easier to read
  (in VR too) and a small one still fits.
- **The Fenix's FCU:** "5,000 set" left the window at 100 ft. The copilot now reads the Fenix's own altitude, speed and
  heading windows, turns each knob by what's missing and checks it. The heading knob, the seat belt sign and altitudes
  between thousands work too, and the parking brake is read from the aircraft's own lever (the ground crew kept asking
  for it with it set).
- **"Number 2 for clearance":** with another flight asking just before you, ATC failed on the words and said nothing.
  One call that can't be said no longer takes the ones after it along.
- **The Tow Coordinator isn't your controller:** Toronto lists one (and a slot coordinator) with its ground frequencies,
  and you were sent to it for the push and back to ground for the taxi.
- **"Direct TILAM":** on a SID that starts with a heading and radar vectors, departure sends you to the fix where the
  vectors end (in Canada and under ICAO too, where the takeoff clearance only names the SID).
- **One call for the one ahead of you:** an aircraft taxiing out to your runway in front of you gets one "give way, then
  follow it", not "give way", "traffic's passed", "follow it" and "hold position" over again at each of its turns. The
  copilot answers ground's new routes, "give way", "follow" and "continue taxi", in all ten languages.
- **The other flights on the ground:** sent to the tower as they near their runway, given their gate by name, rolling
  only once their takeoff clearance has been heard, and cleared to land on the runways the ATIS has in use. "Line up
  and wait" comes once the one ahead is rolling. Canadian and Mexican registrations keep their hyphen.
- **Your gate, free:** an aircraft LocalTC only parked to fill a gate is taken away when you ask for that gate. ATC no
  longer says "Gate 118 is occupied" for one. Real flights on it stay.
- **Voices sooner:** the copilot's readbacks and the other flights' answers are made while ATC is still talking, the
  voices leave the sim more of the processor, and the other flights say less while the voices are behind.
- **Push-to-talk with a shortcut:** Alt+Tab while you held another push-to-talk key dropped the whole transmission.
- **The ground crew:** "have a good flight" comes after the hand signal, a door is asked for three times at most, two
  doors are named as one ("the aft cargo and forward cargo doors"), and "You're on None 38" is "Gate 38".
- **"Boarding please" heard as "warning please"** starts the boarding, and "deep boarding" isn't repeated back to you.
- **The first airport search** takes half as long: the app read every airport on the PC twice.
- **Moving the aircraft in slew:** no more "Speed, speed!", "Overspeed!" or "Gear speed!" from the copilot.
- **Controllers:** up to four calls in a row with "break, break" on a busy frequency, no "push and start at your
  discretion" from ground, and no "runway 27" at the end of a taxi clearance you asked for "off the runway".
- **Off the runway once:** LocalTC's arrivals could turn off at one arm of an exit, go round and back onto the runway by
  its other arm, then leave at the next one (Heathrow's A9W): you were sent around on short final for an aircraft gone
  by the time you got there, and the ones behind jammed at the exit. They turn off and stay off, and one making way for
  another is never pushed back onto a runway.
- **LocalTC's arrivals spaced all the way in:** two could turn onto the final together, a few hundred metres apart. Each
  now keeps its distance behind the one ahead from the downwind on (more behind a heavy): slowed first, then its base
  taken further out. One already down the final when you arrive simply lands, and none is flown round low and level.
- **Nobody on the wrong runway:** LocalTC's aircraft get no runway until the airport's real ATIS is in (one was sent to
  08 from the wind, seconds before the ATIS said 25R), and a departure still taxiing when the runways change goes to the
  new one.
- **The airport doesn't turn round on you:** a new real ATIS for the opposite direction waits until you've taken off, or
  landed, once you're taxiing out or cleared for the approach (unless you'd have over 10 knots of tailwind). Everyone
  else had begun landing straight at you.
- **Less radio clutter:** traffic is called to another flight only when the two really come close, and now and then, not
  five times in a row; a flight is given a climb or descent once, not every five minutes; "go around" is said once,
  without "I say again"; and other flights are given the field's wind, not the wind up where you are.
- **Missed the approach:** asking for vectors after flying through it gets you sent to approach and vectored back, not
  "unable"; and a flight cleared for the approach but flying away from the airport is called.
- **"Follow the A320":** tower names the aircraft right ahead of you and your real place in the line, not the one
  nearest the runway.
- **The ATIS letter with the first call:** the copilot gives it to delivery with the clearance request, as other flights
  now do, and doesn't repeat it to ground. Told once, ground doesn't tell you it's current.
- **Your readbacks shown and heard right:** taxiway A9W isn't written "A9, W" nor "H. B", and "121, 705" or "one to one
  the small 705" is 121.705.
- **"Can we get deboarding started?"** starts it, and the cabin crew say so, instead of "it's all yours, Captain".
- **Fuller gates:** up to 30 aircraft parked at the gates instead of 12 (18 while the sim is below 20 frames a second).
- **LocalTC's traffic made and taken away each second:** between 30 and 40 miles from the destination, the real flights
  on its ground were put in the sim and removed over and over.
- **The filed STAR flown:** where the sim's navdata has another cycle's revision of your STAR (VUTE4D for your VUTE3D),
  ATC clears the one you filed and follows it, not another that goes round the other side of the airport: the live map
  showed the wrong waypoints, and approach vectored you with the arrival's waypoints still ahead.
- **Down the arrival without asking:** with nothing published holding you up any more, approach steps you down before you
  level off, instead of leaving you at the arrival's last altitude until you ask.
- **One speed on the approach:** "maintain 180 until five mile final" isn't followed by 160 sixteen seconds later, then
  "slow to 160" while you're already slowing.
- **Other flights get what you get on the radio:** traffic is called to them, their place in the landing order, the last
  speed until five miles, the next centre as they leave one's airspace, and the taxiway to vacate onto. A flight
  checks in with a centre only as it comes into its airspace, and with approach only before it's been spoken to; each
  is sent on to the next controller once; and their readbacks are in figures on every frequency.
- **"170" for FL170** is the readback ("read back the altitude"). A SID or STAR is shown in your readback as ATC gave it,
  however speech-to-text heard it ("the DG1 pop-up departure" for DEGE1P), and "expect runway 32, climb 9,000" isn't
  shown as the level to expect. A controller greets you once ("good morning, good day").
- **The push with GSX, icing:** "start engines after the pushback is complete" as it begins. Once GSX only waits for the
  good engine start, LocalTC picks "Stop here and complete pushback" at once; an aircraft creeping at half a knot was
  taken as still being pushed, for over two minutes.
- **The ground crew's gate:** the language model can't put in a gate, door or number of its own ("you'll see 'em at Gate
  B7", parked at E67).
- **The FlyByWire A380X's seat belt sign** is set by its own switch.
- **Rejoining close in:** LocalTC restarted low near the destination (5,000 ft, 30 miles out) sends you to its
  approach, not the centre (Reims Control then cleared a flight at 5,000 ft to "descend" to FL150).
- **An answer said twice:** "can we get a runway 27R ILS?" was answered "expect ILS runway 27R approach, expect ILS
  runway 27R approach"; an answer riding along with a reply isn't said again when the reply says it.
- **Traffic behind you never turns back:** one of LocalTC's waiting in line behind you no longer goes "round" you by
  turning round and driving off the way it came; it waits.
- **The destination's parked aircraft:** none is made while you're flying in, only once you've landed; where they'll
  stand is worked out 40 miles out, so ground never gives you a gate one is about to fill. The real flights on the
  ground there (at the gates, taxiing out) are there before you land.
- **The filed SID given:** where the sim's navdata has another cycle's revision of the SID you filed (RBO4N for your
  RBO3N), you're cleared via the one you filed, not some other departure that passes the same fix.
- **Your readbacks heard right:** a SID read back as speech-to-text mangles it ("Be not for November" for PINA4N) is
  the SID when it's the flight's only one with that number and letter, or spelled out ("R B O three November"); "flip
  by route" is "flight planned route"; in a taxi readback "Mic" is Mike, "I9" is taxiway I9 and "Alpha Zulu" is AZ (it
  was "negative" for a readback that was right); a frequency's last decimal written apart ("118 decimal 0A") is read.
- **Other flights on the radio as you are:** another aircraft's clearance now goes as yours does: "stand by for your
  clearance", the clearance, its readback, then "readback correct, contact ground". Their readbacks are shown in
  figures ("runway 14R"), not as they're said.
- **The push with GSX:** "release parking brake" waits until GSX has asked which way and been told (it was said as GSX
  raised the nose gear), and LocalTC opens GSX's menu for that question itself (you had to open it). In icing, where
  GSX asks about de-icing, "cleared to start engines" comes after the push, as GSX says. "Pin's out, safe trip" waits
  until GSX has finished, not as the tug starts coming off.
- **No more cloud model warnings:** a cloud model that's out or resting, or a reply put in the script's words, isn't
  shown on screen any more: the next model or service answers. They're still in the flight's recording and report.
- **No taxi arrows warning:** LocalTC updates its arrows only while the sim is closed (put in under a running sim,
  they showed none until a restart), so there's nothing to warn about.
- **LocalTC's aircraft head on, again:** two coming down one taxiway at speed met nose to nose, the one to wait decided
  too late, then pushed back down the very taxiway the other was coming along with the other creeping after it. Now
  it's decided from over a kilometre off: the one to wait takes another way round, or pulls aside into the nearest
  taxiway off the other's way and goes on once it's by. One pushed back clear goes into a side taxiway, the other
  holding meanwhile. And LocalTC's traffic no longer taxis along a runway when there's another way (an Air China rolled
  2 km down 14R after "cross runway 14R").
- **ATC went silent on the way in:** an approach transition in the sim's navdata with a leg that has no position (a
  course or an altitude to fly, not a fix) made ATC fail on every position from there on, on a restart too. Such legs
  are skipped when ATC measures the transition.
- **The taxi guidance's arrows were black:** the arrows and the stop bar showed in the sim, pointing the right way,
  but drawn black, not amber and red: their models gave each corner's colour in a form the sim reads as "not a
  number". They're coloured and glowing now (the arrows' package is version 1.2.0: LocalTC puts it in the sim's
  Community folder when it starts, and the sim shows it from its next start).
- **LocalTC's aircraft vanishing in front of you:** one on the gate you were given, one shown twice, or one stood on
  a runway with no more reports was taken away wherever you were. Now one on your gate stays where you can see it
  (ground gives you another gate, as with anyone's), a parked double waits until it's out of your sight, and one
  lined up on a runway when its reports stopped takes off, flown by LocalTC; one stood any other way on a runway goes
  once it's out of your sight, or after three minutes (a runway isn't kept blocked).
- **Made on top of you:** when the traffic first comes on, a departure could be made at the holding point you were
  standing on. Nothing's made within 90 m of you now.
- **LocalTC's aircraft and the sim's own:** LocalTC's taxiing aircraft now line up behind the sim's own a proper gap
  back, as behind their own, instead of driving up to them and taking a line at the holding point for something stuck
  (going round it, pulling off, backing away). One of the sim's stood across the way is gone round after two minutes.
- **Spaced by size:** a live aircraft standing too near another of LocalTC's wasn't made within a flat 30 m, so an
  A380 could be made on a 747's tail and two Cessnas a stand apart weren't; it's by their two wingspans now.
- **The same GA aircraft over and over:** the limit on one model per ramp was counted afresh each time the parked
  aircraft were planned again, so an hour on the same TBM came back; it counts what's already standing there now.
- **A departure sent in front of an arrival:** one held its longest at the holding point went whatever was on short
  final if it wasn't LocalTC's own. It waits for the sim's own arrivals and the live ones too.
- **LocalTC's aircraft nose to nose with each other (or you):** nothing decided between two of its own coming at
  each other down one taxiway, so both stopped, or drove into each other. Now one always goes first (the one further
  down the stretch, then a departure before an arrival, then the bigger), and the other waits short of the junction
  before the stretch. One that's formed anyway is got out of within half a minute a step: another way round, into a
  free stand nearby until the other's past, pushed back clear, and at the very last taken away, so nobody waits for
  good. A ring of three waiting on each other is broken the same way. With you, it's always the traffic that moves:
  ground tells you ("hold position, the Airbus A321 is pulling into a stand to let you by, then continue taxi", "... is
  being pushed back clear of you", "... is taking another way round"), then "continue taxi". In all ten languages.
- **Never into another aircraft:** a last safety net stops any of LocalTC's taxiing aircraft short of every other
  aircraft on its way, its own, the sim's or yours, looking as far ahead as it needs to stop, and LocalTC's traffic
  plans its taxi routes for its own wingspan, keeping off taxiways too narrow for it where there's another way.
- **LocalTC's traffic stopped in your way and stayed there:** it stopped for you the moment it saw you coming, ground
  then only said "caution, an aircraft stopped ahead", and you were left nose to nose. It now goes by ground's word on
  who gives way (above), and stops short of you or behind you, never in your path.
- **A line of LocalTC's traffic taxiing through you at the holding point:** each one waited three minutes behind you,
  then was taken away in plain sight or drove on through your aircraft. They now line up behind you, a gap back, for as
  long as you're there, and go after your takeoff; none is ever moved through you or taken away where you can see it.
- **"We're off the taxi route" going round traffic:** the copilot no longer says it while you go round an aircraft
  in the way, or give way to one, and ground gives you a new route from where you are if you've had to leave yours.
- **The same black and red TBM on every GA ramp, even at jetways:** every turboprop spot drew the one TBM installed in
  its one livery. Now a mix (above); a stand the scenery calls a GA ramp but names a gate, or puts among the gates
  (Kennedy's Gates 31 to 33), gets an airliner, a real business jet or light aircraft is parked on a GA ramp, never at a
  jetway, and a spot with nothing installed that fits stays empty.
- **"Your gate's no longer available" while taxiing in:** LocalTC filled the gates around you only once you'd landed,
  one every 3 seconds through your taxi in, and one could land on the gate ground had just given you. The destination's
  gates are now filled from 40 nm out, long before they're in sight; ground never gives you a stand LocalTC is about to
  fill, nothing's made on your gate or beside your way in, and a gate swapped before you were told it isn't apologised
  for.
- **Flying on COM2:** with the transmit switched to COM2, the copilot kept setting COM1 at every handoff and told you
  "COM1 didn't change" each time, and the other flights on the frequency went unheard (the voices still followed what
  was left on COM1). The copilot now tunes the radio you transmit on, and the frequency you're on is the one heard.
- **An airport whose real ATIS out is the arrival one alone:** its runway was given for the takeoff as well (Madrid's
  arrivals ATIS said 32R, so departures went off 32R with "radar vectors" in place of the filed SID). Your flight plan's
  departure runway is now taken there when it points the same way as the landings, for you and LocalTC's departures,
  and a direct after takeoff is never to a fix of a SID you weren't given.
- **"Push anyway?" asked over and over:** with a service still running (the GPU), answering yes, or asking for the push
  again, got the same question back each time. Either one now starts the push, and a plain yes or no to the crew's
  question is never re-read by the language model.
- **"Gear up" just after lift-off** heard a little unclearly was asked back ("Gear up?"); the call the moment's waiting
  for (gear up climbing away, gear down low on the approach) is now done straight away.
- **A level typed as "FL170"** in a check-in wasn't read at all ("read back the altitude"); it's a check-in now.
- **The other flights treated like you:** their clearances come with the airport's own initial altitude and the
  runway to expect, as yours do, and they read back in the words they were given ("as filed" back for "as filed").
  A flight checks in with each controller once (one checked in with Madrid Control four times), and none is still on a
  frequency after it's been handed on. A padded flight number is said and shown as it's spoken ("Iberia 123", not
  "Iberia 0123").
- **Fiumicino's AF:** tower told you to turn onto an exit pointing back the way you'd landed. An exit that turns back
  against the landing is no longer given.
- **A call keyed just before the radio reached the next controller** ("request taxi" with ground showing on the radio
  three seconds in) went to the one before, who said "contact ground"; the controller the radio's on by the end of the
  call answers it.
- **LocalTC's traffic taxiing head-on along your route:** an arrival taxied in along the taxiways you'd been cleared on,
  stopped nose to nose with you, and you had to go round it. LocalTC's own traffic now plans its way round your cleared
  route where there's another way, and one stopped in your way takes another way round while you're moving too.
- **"Debarding please"** (and "disembark", "deplaning") typed to the cabin got a reply and nobody got off; it starts the
  deboarding now.
- **A card that said "Barcelona"** for an aircraft LocalTC had just landed at Madrid: the route database's destination
  was wrong, and the card now shows the airport LocalTC lands it at (and departs it from).
- **The stock 737 MAX's seatbelt sign was read the wrong way round:** its switch has three positions, and LocalTC saw
  the sign off when it was on and on when it was off. The cabin crew announced "the seatbelt sign's off" as it went on
  for the descent, and never started the drinks service with it off in the cruise. It's read the right way now, and
  the cabin crew see the switches as the copilot does on every aircraft with a profile.
- **"Have a good flight" after landing:** a controller's sign-off on the way down or after landing is "good day" (or
  "good night"), never one for a flight about to begin.
- **The copilot and ATC contradicting each other on the descent:** given "descend and maintain" by approach, the
  copilot went on calling the arrival's restrictions missed; an altitude given outright now ends the "descend via".
- **A frequency read back right was "negative":** "one two four decimal five" written by speech-to-text as "124.005"
  is 124.5. And a correction reworded by the language model can't name a controller it wasn't meant to ("negative,
  frequency 124.5, contact Cleveland Approach", sending the pilot back to approach instead of to the tower).
- **The real ATIS outside the US, as it is:** LocalTC's ATIS took only the real one's letter and runways and used the
  METAR for the rest, up to half an hour older, with a transition level of its own (Zurich's "230 at 11, 4,000 m,
  QNH 1019, TRL 70" came out as "230 at 5, 10 km, 1018, transition level 80"). It now reads each country's way of
  writing the wind, visibility, weather, clouds, temperatures, QNH and transition level, and says those. The METAR
  is looked for every ten minutes, the real ATIS every two and a half. `tools/atis_compare.py` puts LocalTC's ATIS
  beside the real one for any airport and lists what differs.
- **An arrival ATIS given to departures:** ATIS.guru's METAR card could be read as an ATIS for both, its letter given
  to departures. Only its ATIS cards are read now. Where the arrival and departure ATIS both name the same runways
  (Beijing's 36L and 36R), both are used both ways.
- **The push asked for again went unheard:** GSX took the call for the tug and nothing came. Asked again, the ground
  crew said "we're on the push already" each time. With nothing showing in GSX, the push is now picked from its menu
  instead, on its own or when you ask again.
- **"Zero zero zero zero zero zero zero zero" on the radio:** a live flight sending no callsign but zeros now goes by
  its registration.
- **Too many readbacks for one new taxi route:** after "amended routing, taxi via ...", the copilot's readback came
  after ground's next call and was taken for a new taxi request, so ground gave the whole route again. It's read as the
  readback now.
- **LocalTC's traffic turning round on the taxiway:** sent another way round you, an A330 turned on the spot, its wing
  swinging over you. Traffic never turns back on a taxiway now. It turns off at a junction ahead, pulls into a stand,
  or is pushed back by a tug and then goes round from there. Only when there's no way round at all is it taken away.
- **"Taking another way round" and standing still:** told to go round you, the traffic was held where it was by ground's
  own decision, on your taxiway, for a minute and a half. It goes now, and ground says it once, never after you've
  passed it.
- **No tower handoff at the holding point:** stopped there with the parking brake set, the flight counted as parked, so
  ground never sent it to tower, and "request handoff to tower" got "copy that, continue taxiing". The brake set on a
  taxiway is still the taxi out, and asking for tower gets "contact tower".
- **The map's arrival and departure runways:** drawn before the real ATIS came in, they stayed blank or out of date
  until the next letter, and never changed with the ATC zones off. They follow the ATIS now.
- **"Direct" to the wrong side of the Atlantic:** offered direct BEALE, "we'll grab that direct VEULE" (speech-to-text's
  word for it, a fix in France) was cleared to VEULE, and "sorry, direct BEALE" got "negative, direct VEULE" twice. A
  fix that sounds like the one offered, or is an ocean away, is taken as the offer. A readback naming another fix with
  "sorry" or "please" is a new request.
- **"You're past your descent point" too soon:** given "when ready, descend", the reminder came 16 miles past
  SimBrief's top of descent, which was planned from FL370 with the flight at FL330. The top of descent now allows for
  a lower cruise, and the reminder waits 25 miles instead of 15.
- **"Descend 5,000", "climb 6,000", twice:** approach's descents into Zurich went below the minimum vectoring altitude
  where the aircraft was, and the terrain check then climbed it back. Vectors now keep to that minimum where the
  aircraft is and along the heading it's on, sampled closely enough to agree with the check.
- **COM1 read as a number 185 digits long, and "no ATC on this frequency":** a sim that doesn't know one of the values
  LocalTC asks for leaves it out, and everything after it (the radios, wind, fuel, gear and brakes) was read out of
  place. LocalTC now reads the rest without that value, and the log names it.
- **A lower cruise you asked for, taken back:** given FL330 for "request FL330", the next climb check or the next centre
  sent you back up to the filed level. It's your cruise now (thanks to Alex Henry), also when asked for on the climb,
  a little under the level, or as a smoother ride, and "disregard the request" puts the old one back.

## [0.6.2] - 2026-12-08

### Added
- **MSFS's own traffic, as its AI says it is:** with the sim's air traffic on, LocalTC now reads what the sim's AI says
  of each of its aircraft every few seconds: where it's flying from and to, what it's doing (asleep at its gate until
  its departure time, pushing back, taxiing, lining up, landing, taxiing in), the runway and stand it was given,
  whether it's a heavy, the frequency its radio is on and its squawk. ATC uses it:
  - An aircraft at its gate is pushed back only when it's about to go, not one that'll sit there another forty minutes.
  - Departures are told the runway the sim is really sending them to, and arrivals are cleared to land on theirs
    (before, ATC guessed the runway, and the aircraft then went to another).
  - One taxiing in is sent to its own stand ("American 1660, taxi to gate 22E via ..."), the way there from where it is.
  - Each is talked to by the controller its radio is on: ground doesn't taxi one in that's still with the tower, the
    tower doesn't clear one to land that's still with approach, and the centre leaves those with approach alone.
  - Heavies are called heavies ("Abex 3108 heavy"), and "super" for an A380 in FAA airspace.
  - Their flights' lengths shape the climbs and descents they're given, and the runways they're sent to count
    towards the ATIS's runway in use.
- **A card for each aircraft on the Live Map:** point at one to see its callsign, airline, type, where it's flying
  from and to, what it's doing ("Taxiing to runway 26R", "At Gate 17J", "Leaves in 15 min"), its altitude and speed,
  and its squawk. In all ten languages. LocalTC's own traffic has the card too, and every card says whose aircraft it
  is ("LocalTC traffic" or "MSFS traffic") and the model it's drawn with, so an FSLTL model's name shows it's in use.
- **VFR and the airspace:** Class C and D, and a European control zone or traffic zone, need you to talk to their
  controller before you go in. 2.5 miles before one, with no contact yet, the copilot says who to call and on what
  ("The Paine Field Class Delta is ahead: call Paine Tower on 120.2 first"); go in without it and it says so. Calling
  approach outside the destination's control zone gets "cleared to enter the control zone VFR, not above 2,500 feet,
  report aerodrome in sight". The copilot also says when you're VFR up in Class A, at the wrong VFR cruising altitude
  for your direction ("VFR eastbound is odd thousands plus five hundred: 3,500 or 5,500"), inside a Class B's Mode C
  veil without the transponder on ALT, or in cloud. In all ten languages.
- **More of VFR, as the FAA's controller handbook (JO 7110.65) and the UK's radiotelephony manual (CAP 413) have it:**
  - **Cancelling IFR:** "cancel IFR" or "cancelling my IFR flight, proceeding VFR" in the air is answered "IFR
    cancellation received" ("IFR flight cancelled at 1432" in ICAO words), and the flight goes on VFR. A radar
    controller keeps giving traffic advisories; near an airport with no tower the radar service ends with it.
  - **Cancelling flight following** ("cancel flight following", "terminate radar services", "cancel VFR"): "radar
    service terminated, squawk VFR, frequency change approved".
  - **Closing the flight plan:** "close my flight plan" is answered "flight plan closed".
  - **Special VFR** into or out of a zone: "cleared to enter the surface area, maintain special VFR conditions at or
    below 2,000" ("Special VFR not above 2,000" in ICAO words).
  - **A pop-up IFR clearance:** a VFR flight asking for IFR in the air ("request IFR to Boeing Field") is cleared
    direct at an IFR altitude above the minimum there, with a code, and is IFR from then on.
  - **The low approach and the stop and go,** each cleared as asked, not as "the option".
  - **Spacing in the pattern:** reporting with traffic on the final ahead, a VFR flight is told "extend downwind,
    number two, I'll call your base" (then "turn base now" once it's landed), a three-sixty on the base, or "number
    two, follow the Cessna on final".
  - All of it in all ten languages. What's covered and what isn't (an overhead join, VFR-on-top) is listed in
    docs/vfr-phraseology.md.
- **Three switches for the copilot** (Settings, Crew, beside "What it says by itself"), each on with the copilot:
  **Talks to you first** (the greeting, reminders, what it heard, offers; off, it only answers you), **Checklists**
  (offered as each is due; off, only when you ask for one) and **Callouts** ("eighty knots", "rotate", "positive rate",
  "minimums" and the rest). Warnings (gear, flaps, speed, "not cleared to land") are always said. In all ten languages.
- **X-Plane 12:** LocalTC's ATC, copilot, EFB, logbook, Live Map and companion app with X-Plane 12 (12.1.4 or later), as
  with MSFS 2020 and 2024, nothing to install. LocalTC finds whichever simulator is running (Settings, Sim: Simulator,
  to pick one), talks to X-Plane's own web API on this PC, and reads the airports (runways, frequencies, the taxi network
  and its hold lines, the gates and stands), the SIDs, STARs and approaches from X-Plane's own files, custom scenery and
  a Navigraph cycle included. While it's connected, X-Plane's own ATC can't retune your radios. The copilot works the
  radios, the transponder, the lights, the flaps, the autopilot and its modes, the parking brake, the autobrake, the
  speedbrake and the altimeter, and X-Plane's 737's APU by its own knob. ATC works with X-Plane's own traffic and a
  traffic plugin's (LiveTraffic, for example), as it does with MSFS's: it sees them within 27 nm, takes the runways in
  use from the way they're going, calls them as traffic by their type, spaces you with them and talks to them on the
  frequency. LocalTC's own traffic (the live flights it flies, the gates it fills) and the ground crew are MSFS's only
  for now, and say so in the setup guide and Settings. Tried in X-Plane 12.4 with its 737 at Toronto: the clearance
  asked for and read back, the squawk set by the copilot, and the taxi out on X-Plane's own taxiways, drawn on the Live
  Map. What each part reads and does, and what's next, in docs/xplane.md.
- **Today's real departures where the live feed has nobody on the ground:** most airports' receivers don't hear the
  aircraft on the ground (Montreal's feed had nobody there, so nothing pushed back, taxied or took off). There, the
  flights that really left the airport today come back 75 minutes later, with their own callsign, aircraft,
  registration, livery and destination, in the real order and spacing. Each is at a gate 45 minutes before its push,
  gets its clearance, pushes back on time, taxis out in the line with you, waits at the holding point for its real
  one's takeoff roll and takes off, then flies the real one's track (OpenSky's, or the live feed's where it heard the
  climb-out), handled by ATC as a live flight is: delivery, ground, tower, the handoff to departure, and the calls in
  the air. The real one isn't shown as well (the same aircraft's next flight is). Away from the airport's gates (just
  after your takeoff, or arriving there) they show once they're flying, as live departures do. They come from OpenSky's public list
  of the airport's departures (no account: today's, by UTC day), the live feed, and adsbdb for each one's aircraft and
  route; one nobody could say the type of flies its airline's usual model. LocalTC decides by itself: nobody taxiing
  out at the airport in the feed's first two and a half minutes there (an arrival heard rolling out doesn't count), and at once at an airport decided that way before. Settings,
  Traffic: Auto, On (every airport) or Off. Tried in the sim: at Montreal it turned itself on, and Jazz, WestJet, Air
  Transat, Porter and Air Canada flights stood at the gates, pushed back at their real times, taxied out to 24R and took
  off; at Phoenix (turned on) Southwest, United, Alaska, American and FedEx did the same. At Montreal ground gave them
  their push and taxi routes on its frequency and they read them back, and Porter 2327 held at 24L until its real
  one's roll (75 minutes on, to the minute), took off and turned onto the real one's track. Few just after midnight
  UTC, when OpenSky's day starts.
- **Your own cloud model service, with your own key:** Settings, AI & models, Cloud language model has "Your own
  (OpenAI-compatible)": any service that speaks the OpenAI chat-completions API (OpenAI, OpenRouter, Together,
  DeepInfra, a company gateway, or LM Studio, vLLM or llama.cpp's server on your PC or network). Give its address,
  its models (first to last) and a name; its key, if it needs one, is kept in the system's credential store with the
  others. It's tried first, before Mistral (`[cloud] order` can put "custom" elsewhere), and steps aside like the
  others when it's busy or down. Over the internet the address must be https://; plain http:// only on your PC or
  network. In all ten languages.
- **Pin where you want to be de-iced:** on the EFB's Airport page, the gate map of the airport you're leaving has
  "Pin a de-icing spot": click a pad, an apron, a stand or a taxiway, and when you ask ground for taxi they send you
  there first ("taxi to the de-icing pad via C, A, report de-icing complete"). Stopped there with the parking brake
  set, the ramp crew de-ices you: GSX's de-icing where GSX offers it, the crew's own trucks where it doesn't (or
  without GSX), and they tell you when it's done. Then ask ground for taxi again, and it's to the runway. Tower
  doesn't take you over on the way to the pin. The pin can be moved or taken off until you take off. In all ten
  languages. Not yet tried in the sim, GSX's de-icing away from a gate least of all.
- **"Number 2 for departure":** at the hold line with others waiting in front of you for the same runway, tower says
  "hold short runway 04L, number 2 for departure" and clears you once you're first, never from the back of the line
  (Kennedy cleared a 737 for takeoff two back in the line and took it away a minute later). The copilot doesn't call
  ready for departure until you're first. In all ten languages.
- **"Number 3 for your clearance":** clearance delivery always says "stand by" first, and with other flights asking
  for theirs just before, says where you are in the line and gives yours after them. In all ten languages.
- **Ground vehicles on the Live Map,** as small boxes with their names ("Ops 2"); the log says when the sim makes one,
  and when it doesn't (its vehicle isn't installed), and another is tried.
- **Ground vehicles** (off unless turned on: Settings, Traffic): the sim's own ops cars, follow-me, maintenance
  trucks, tugs, catering, buses and a fire truck drive between the stands on the taxiways of the airport you're on
  the ground at, as many as it's big (two to ten). One whose way crosses a runway stops short of it and asks the
  tower ("Seattle Tower, Ops 2, request to cross runway 16L"), crosses once it's cleared ("Ops 2, cross runway 16L")
  and reports it off ("Ops 2, runway 16L vacated"). It never crosses with you, or one of LocalTC's airliners, landing
  or taking off on that runway: "Ops 2, hold short runway 16L, traffic landing", and it waits. They stop for your
  aircraft in front of them, and go when you take off. Heard on the tower's frequency, as the other flights are.
- **ATC says things more than one way, and as its country does:** the clearance has four to five wordings in the
  US and with ICAO (the squawk before the frequency, "maintain" or "climb to", "initial climb"), and taxi, takeoff,
  landing, handoffs, check-ins, descents and approaches have more; each controller has a habit and now and then
  says it another way. The English is the country's: Britain's "cheers", "surface wind" and "localiser",
  Australia's "g'day" and "track direct", India's "ATC clears you" and "kindly", China's "initial altitude" and
  "radar identified", Canada's "cleared to the Vancouver airport", Russia's "goodbye", and their own in Europe,
  the Middle East, Asia, Latin America and Africa. The clearances have more wordings in all nine other languages
  too. Every wording carries what's to be read back, checked for each one. `[atc] regional_wording = false` keeps
  the FAA's and ICAO's words alone. "Initial altitude 6,000" read back is understood, and in German "rollen Sie
  auf Piste 27R und warten Sie" and in Polish "pas 21, zajmij i czekaj" are line up and wait.
- **Play again everyone who spoke:** the radio log's play buttons are on the ATIS, the cabin crew's announcements and
  calls, and the ramp's (on the interphone and on its frequency) too, as well as ATC, the copilot and you. The ATIS and
  an announcement are kept whole (ATC's calls up to 20 s), and each plays again at its own volume in the mixer.
- **The Mark box is on the Live Map too** (with developer mode on), and in the map's pop-out: mark a moment for the
  report without leaving the map.
- **Indonesia's airlines:** Super Air Jet ("Prosper") and Susi Air are new; Garuda ("Indonesia"), Batik, Lion Air
  ("Lion Inter"), Citilink ("Supergreen"), Sriwijaya, Wings Air, NAM Air, TransNusa, Pelita, Indonesia AirAsia and
  Trigana keep their callsigns. Their aircraft stand at the gates in Jakarta, Surabaya, Bali, Medan, Makassar, Batam
  and across Indonesia, the cabin crew knows them, and Citilink shows its logo (it had been given
  Indonesia AirAsia's code).
- **ATC understands requests said your own way, without the language model:** "can I get push", "any chance of
  higher", "is direct BLAKO available", "permission to take off", "we'd like to go up to 38,000", "can we get a
  shortcut to BLAKO", "we're on the go", "tally ho", "come again", "how do you hear me", "give us two minutes", and
  what speech-to-text makes of words ("taxy", "clearence", "request decent", "push bag"). A call too short for that
  ("Delta 123, ready") is read by who you're talking to and when: ready for departure to the tower at the runway, the
  clearance to delivery, the taxi to ground once pushed back. In every language LocalTC hears ("können wir höher?",
  "on peut décoller ?", "¿podemos rodar?", "possiamo salire?", "mogen we hoger?", "czy możemy kołować?", "podemos
  decolar?", "можно взлетать?", "kan vi få högre?", "可以直飞BLAKO吗"). Of 303 English calls said loosely, 221 had
  been understood, now all; of 531 in the other nine languages, 257 before and all now; of 80 more written afterwards
  only to check (never tuned to), 45 before and all now. "We don't need vectors", "we don't want to hold" and "not an emergency" ask for
  nothing (they had asked for vectors, a hold and declared one). The copilot hears "drop the gear", "raise the gear",
  "slow to 180 knots", "put 118.7 in the standby", "brakes off" and "call ground for taxi".
- **Pop a view out:** the button at the end of the tabs puts the view you're on (ATC, the Live Map, the EFB, any of
  them) in a window of its own, so ATC and the map are both in sight on the taxi and wherever it's busy. The window
  has the view alone, edge to edge, as the sim's toolbar window has it; the map opens where yours is (the same
  place, zoom, IFR or VFR, following or not) and as it looks. It closes with LocalTC's. In the browser it's a
  window of the browser's. In all ten languages.
- **Ask for the STAR:** "request the STAR", "can we fly the STAR instead of vectors", "request own navigation":
  approach (or the centre) sends you direct to the filed arrival's next fix ahead, and the headings stop while you fly
  it. "Can we fly the STAR instead of vectors" had been taken for a request for vectors.
- **Qwen3 1.7B is LocalTC's language model:** lighter and quicker than Llama 3.2 3B (1.8 GB of memory instead of 2.5,
  about half a second a call on a graphics card) and as good with what pilots say off the script. If you have Llama
  3.2 3B, LocalTC asks once: download Qwen3 1.7B and remove Llama 3.2 3B (only once Qwen is in, so a failed download
  leaves you a model to fly with), download it and keep Llama 3.2 3B (still in Quick Settings → Language models), or
  stay with Llama 3.2 3B. Models that think before answering (Qwen3) are told not to: it cost seconds on every call.
  In all ten languages.
- **Every airline in the world, flying today or gone:** about 5,900 ICAO airline codes, up from 250, each with its
  radio callsign, so a flight plan's callsign is said the way ATC says it ("PAA123" is "Clipper 123", "NWA44"
  "Northwest 44", "TRS801" "Citrus 801") and another flight calling with one is heard as another flight. A code given
  again goes to the airline flying with it today. Callsigns that are also words said on the radio ("Speed", "Line")
  or a light aircraft's name ("Baron", "Citation") are left out, so a readback isn't taken for another flight calling.
- **The cabin crew know every airline:** about 150 more by hand with their loyalty programmes and alliances (Gulf
  Air's Falconflyer, Royal Jordanian's Royal Club, Scoot's KrisFlyer, Cebu Pacific's Go Rewards, Allegiant's Allways
  Rewards…), and the airlines of retro liveries as they were (Pan Am's WorldPass, TWA's Aviators, Continental's
  OnePass, Northwest's WorldPerks, Alitalia's MilleMiglia, Air Berlin's topbonus, Varig's Smiles, Malév's Duna Club,
  Ansett's Global Rewards…). Any other airline is welcomed aboard by its name, with crews from its country speaking its
  language where LocalTC's voices do. An airline they didn't know used to be announced by its three-letter code.
- **Logos for far more airlines, and for gone ones:** the en-route card's logo for any airline flying today with a
  two-letter code, and for about 800 more, defunct ones among them, from Wikimedia Commons. A defunct airline never
  shows the logo of whoever has its two letters now (Pan Am's "PA" is airblue's).
- **Parked airliners at the gates have their own setting**, beside the static aircraft on the ramps: Auto, Fixed or
  None, and "Up to" with its own number (5 to 80). Auto fills the gates as busy as the airport is at that hour,
  counts the real aircraft already at them, and always leaves at least a quarter of the gates free for the arrivals
  and you; Fixed puts the number chosen there. The ramps and the gates no longer share one limit. The old "parked
  airliners at the gates too" switch, if it was on, is Auto.

- **Every language has voices of its own for everyone who speaks it:** the copilot, ATC (when it answers in your
  language), the cabin crew and the ramp each speak with a voice of that language, and no two of them share one while
  another is free. Each language had two voices, one woman's and one man's. They now have two to seven, chosen by
  Whisper reading LocalTC's own radio calls back through the radio. German speaks with Thorsten, Kerstin and two other
  German men (the voice library's British voice had read it, and Whisper lost a quarter of its words); Mandarin has men's voices
  (both sexes had been Huayan's woman's voice); Polish has a clearer man; French, Spanish, Italian and Portuguese mix
  the voice library's voices with more native ones. Where the voice library speaks the language, a cabin crew member
  keeps their own voice in it, so a PA in two languages is one person.
- **New voices are offered when LocalTC adds them:** a pilot who has a language's voices, or the voice library, is asked
  at the start whether to download the new ones (with their size). "Later" asks again at the next start, and the
  voices already there stand in meanwhile. In all ten languages.

### Changed
- **The Live Map's cards open when clicked:** an aircraft's or a gate's card shows when you click it, not whenever the
  mouse passes over one.
- **The other flights on the frequency are always on**, and their switch ("Other traffic on the frequency") is gone
  from Settings and the setup guide. ATC works whatever traffic the sim has (LocalTC's own, the sim's, or another
  injector's: FSLTL, AIG): it works out what each aircraft is doing and makes its calls and readbacks.
- **One box for each key:** the transmit, intercom and cabin keys are each a single box, in Settings and the setup
  guide. Click it, then press a keyboard key or a yoke or joystick button, and that's the key. There's no separate
  push-to-talk type or button field any more, and a key replaces the button set before (and a button the key).
- **Fewer settings:**
  - Speakers for everyone: the headset or speakers choice is gone from the setup guide, and the sidetone is gone from
    the mixer.
  - The setup guide no longer checks the microphone's gain (the mixer still has it).
  - The built-in SimConnect is always used (its switch is gone).
  - The openAIP key box (Account, Real-world data) is gone.
  - Settings' Mixer button and the voice's Speed and Static sliders are gone (the mixer at the top of the window
    still has Static).
- **ATC no longer says minimum altitudes:** no "caution, mountainous terrain, the minimum altitude in your area is",
  no "low altitude alert", and a descent asked for below the terrain is just "unable". An altitude ATC itself gave
  under the terrain is still put right with a climb, and the map still shows the minimums.
- **Approach works the other arrivals the way it works you:** while you're held for the arrival traffic, the ones
  still well out are held at the same fix, stacked a thousand feet apart above you with later EFCs, and told their
  new number as the line moves (always behind yours); the ones coming in fast are slowed (210 knots on the downwind,
  180 on the base), alongside the check-ins, vectors, approach clearances and the handoffs to tower they had.
- **The EFB's briefing shows the whole ATIS**, as it's broadcast, not only its runway and approach.
- **"We've gone through final!" is gone** from the copilot.
- **The live positions are asked for every 8 seconds** (6 before): adsb.lol said it was busy dozens of times in a flight.
- **Tower's go-around is said in two:** "Swiss 345, go around." first, then a few seconds later the heading, altitude
  and frequency to fly it. All of it at once was too much at that moment. (A go-around you call yourself is answered as
  before.)
- **The gates are filled by default** (Settings, Traffic: Parked airliners at the gates, Auto): the airlines that fly
  there, as busy as the hour, the real aircraft counted and a quarter of the gates left free. With only the real ones,
  Heathrow at half past six felt empty: few transponders on at the gates, and the first departures not out yet.
- **LocalTC's traffic taxis at 25 knots** on a straight taxiway (it was 15), slowing for the corners, the line and the
  stand as before; light aircraft and vehicles keep to 15.
- **One Settings tab:** Quick Settings is called Settings, and the gear is gone: its settings are sections of the tab,
  in this order: App (language, appearance, the simulator, updates, developer mode), Account (with support), AI &
  models, ATC, Traffic, Crew, Voice & radio.
- **Airport Lookup is a section of the EFB**, not a tab of its own.
- **Each flight's replay is uploaded to your account by default** (its track and radio transcript, never audio).
- **Fewer settings, LocalTC's to decide:**
  - the radio range, the controllers' personalities and their natural speech are always on;
  - the cabin crew always repeat their announcements, in the language ATC speaks to you in (German with ATC in
    German), English otherwise;
  - the copilot uses the same language model as ATC (the cloud one when it's on, with the one on this PC behind it),
    and may always answer beyond the sim's data;
  - how long ATC and the copilot wait for the language model follows how quick it is on this PC, shorter on a quick
    one and longer on a slow one, in place of the three wait settings;
  - the phone's direct line on the same Wi-Fi and the map through the server go with "Show the flight in the
    companion app".
  - also LocalTC's now: ATC's unscripted moments and its callsign check, the flight ending at the gate, the
    phraseology (FAA in the US and Canada, ICAO elsewhere) and ATC's language (the one you picked for LocalTC), LocalTC's
    own traffic under ATC's control and the runways the sim's traffic uses, the cabin crew's words in the radio log,
    each airline's own turnaround (a balanced one for an airline LocalTC doesn't know), the radio effect, the ATIS read
    aloud and the copilot's calls spoken. The copilot's "chatty only" repeat of ATC's words is gone;
  - no Performance boxes to choose between: LocalTC picks the speech recognition for the computer (the quickest on one
    with few CPU threads, the more accurate one on an NVIDIA card) and downloads what it needs by itself, at the start;
    Settings, Models still changes each of them;
  - for everyone, not only new installs: what an earlier version saved for any of these is ignored, and taken out of
    the settings file when the app starts (everything else in it stays as it was).
- **The pilot's name in Account:** the name the cabin crew welcome you aboard with ("Captain Reyes"), and, signed in,
  your account's name on the dashboard and your shared flights (changed on the dashboard, it changes here too). It was
  a setting of the cabin crew's.
- **The radio log's play buttons are in Account.**
- **New voices download by themselves** after LocalTC is updated, at its first start: no question to answer first.
- **The Mark box over the Live Map** can be turned off in Developer mode (the one in the radio log stays).
- **Parked aircraft on the Live Map are purple**, not grey: grey ones blended into the map, and red looked like an
  emergency.
- **The language model's notices at the start stay in the log file:** that it's on the CPU, or that ATC waits longer
  for it, are LocalTC's to manage, not the radio log's.
- **An account in the setup guide:** after the language, a page to make a LocalTC account (an email and the code sent
  to it), or skip it. Without an account, Live Flights is there but greyed out, saying it needs one.
- **The Live Map opens on the whole world**, not Seattle, until your aircraft is there.
- **The traffic steers as an aircraft does:** LocalTC's airliners and ground vehicles roll the way their nose
  points, turned by a nose wheel that turns only so fast and so far for the speed and for the length of the
  aircraft (a 777 swings wider than an A320), looking a little way along the taxiway as a pilot on the tiller
  does: no more sliding sideways round corners, light as a feather. They slow for the turns, keep to the
  taxiway's line, never turn off the runway back the way they came, and the nose wheel is turned in the sim too
  (not yet seen in the sim).
- **No jetways for the parked airliners any more:** they're placed on their stands by LocalTC, as the live
  traffic's are (`[traffic] ai_jetways` is dropped from a saved settings file). Your own jetway is as before.
- **More time to read a clearance back:** "how do you read?" waits a minute after a full IFR clearance (half a minute
  after anything else), long enough to write it down.
- **Traffic calls only for traffic that matters:** a call when the other aircraft will pass within 3 miles in the
  next four minutes, or is within 2 miles and closing, and never for one behind you unless it's that close; two
  minutes apart at least. Fort Lauderdale's approach called four in five minutes, one six miles behind crossing away.
- **The copilot sets what ATC said once ATC has said it:** a heading or altitude is set about four seconds after the
  call starts, not before the words were out ("telling the future"), and a heading ATC has since changed isn't set.
- **On the ground, the airport's own traffic first:** the live aircraft at the gates and taxiing out get the places
  before the arrivals (half to the gates, nearly a third to the departures, the arrivals a sixth), and a share that
  isn't used goes to the next in that order; up to 30% of the places taxi out at once while you're on the ground.
- **The language model gives the sim the graphics card first:** each call had the sim stutter, the model's
  work on the card at the sim's own priority and the sim's frames waiting behind it. Ollama now works below the sim
  on the graphics card and the CPU (as Windows schedules them), and reads each prompt in smaller pieces, so its work
  fits between the sim's frames. The answers are the same; one may come a moment later. `[llm] sim_first = false`
  puts it back as it was.
- **The language model only goes on the graphics card with room left for the sim:** before it loads with the sim on,
  LocalTC looks at the card's free video memory. If the model wouldn't leave the sim at least 1.5 GB (or a sixth of
  the card), it goes on the CPU, and the log says how much was free. A model loaded into the memory the sim was about
  to need froze the sim within a second, and it closed a minute later; a warm-up on a full card held a 757 at 7 fps.
  A model already on the card stays there. `[llm] vram_check = false` leaves it to Ollama, as before.
- **The local model behind the cloud loads on the CPU:** it's only loaded when every cloud service fails, which is
  mid-flight, the worst moment to put 2 GB on the sim's graphics card. Its waits are doubled to match.
- **Parked airliners come one every 3 seconds** (one a second before): the sim loads each model's textures as it
  arrives, and ten in ten seconds held the frame rate down while they did.
- **Pollinations alone says so:** with no other cloud service set up, the log says at the start that it answers once
  every 45 seconds, so most calls in a busy moment go to the local model, and that a free Mistral key answers every
  call.
- **The setup's Mistral key is optional, and says so:** it was step 2 of the setup, the second thing a new pilot saw,
  before they'd heard ATC once. It's now at the end of "Your computer", under "Optional: a model in the cloud", and
  everything works without it as before. In all ten languages.
- **No more "how much it leans on it":** the four settings for how much ATC, the copilot, the cabin crew and the ground
  crew lean on the language model are gone. LocalTC decides: the model reads and words what's said, as "Fully LLM"
  did, and everything it says is still checked against the script. A choice saved before is dropped; the copilot's
  "None" (no model at all) stays.
- **The language model runs on the graphics card:** on a CPU the sim was using, each call took 4 to 12 seconds, two or
  three of them for everything you said. On the card Qwen3 1.7B takes 1.6 GB of its memory and answers in about half a
  second (AMD's cards too, through Ollama's Vulkan). Quick Settings → Language models → "Run it on the CPU only" puts it
  back on the CPU.
- **Fewer calls to the model for each thing you say:** a readback the script finds right word for word no longer waits
  for the model to agree (a clearance read back perfectly took 7 seconds). When the model's version of ATC's reply
  doesn't say what the script decided, the script's words are said at once, not after a second try. When its reading
  of your call contradicts your words and the script has one that fits, the script's is used, not a second try.

### Fixed
- **An arrival that joins the final at a fix on it is cleared for the approach from it:** Princess Juliana's ULUBA1 comes
  in to ULUBA, ten miles out on runway 10's final, at an angle, then goes on to the field. It was taken for an arrival
  ending at the airport and vectored off into a loop out west and back; approach now clears the RNAV 10 from the STAR.
  And a jet a little high 15 to 20 miles out is let get down on the way in, not sent outbound and round.
- **"Backtrack runway 10":** rolled out past the taxiway the way in starts from (a runway with no parallel taxiway), the
  taxi clearance says to backtrack the runway first ("back-taxi on runway 10" in the US). In all ten languages.
- **The taxi readback:** speech-to-text running two taxiways together ("via FA, G, Z" for F, A, G, Z) or mishearing one
  ("Foxtra") is read as said; it was "negative" three times over.
- **A departure lifting off isn't "landing" traffic:** an A330 rotating off the runway, not yet climbing, was "Airbus
  A330 landing" to a pilot held short for it.
- **"Ready for departure" is said once:** the copilot said it on tower's frequency, then again at the hold line after
  "hold short, traffic landing".
- **The ground crew keeps to its own words:** the model's "just need you to line up on the ramp" for "we just need you
  cleared by ground first" is turned away (a crew line may not add a controller's words, nor leave out the one it
  names). And with the tug off and the pin out, the crew says goodbye: "Have a nice trip to Sint Maarten!", in the
  crew's language.
- **Aircraft cards in the cruise said "parked":** the sim reports every aircraft an add-on flies (LocalTC's own among
  them) as waiting to start; that's no longer read as parked, and LocalTC's own say what LocalTC is flying them doing.
- **Departures in the US, as a US tower and departure control give them:**
  - On an RNAV SID the takeoff clearance gives no heading: "RNAV to KAYLN, runway 21L, cleared for takeoff".
    On a SID flown by radar vectors it's the SID's published heading ("runway 30L, fly heading 250, cleared for
    takeoff"), or runway heading, and departure turns the flight on course after. Which
    kind a SID is now comes from its legs in the sim's navdata (a heading flown until vectored, or a path from the
    runway), not a guess from the flight plan's fixes.
  - The clearance's altitude: jets are cleared higher than props, as published SIDs have them ("jets 7,000, props
    5,000"), and never below the highest altitude restriction published on the SID.
  - "Expect FL350 10 minutes after departure", always ten in the US ("17" and "19 minutes" aren't said).
- **Arrivals in the US:**
  - "Descend via" only on an arrival with altitudes published on it. Chicago's WYNDE3 has none: it's "descend and
    maintain" an altitude now, as for a flight without a STAR, and approach takes it down from there.
  - The centre no longer gives the runway or the approach ("expect ILS runway 28C"): approach does, as in the US.
    Outside the US the area controller still says what to expect.
  - A STAR that runs on past the airport (the WYNDE3 to BAMBB, its downwind for O'Hare's east flow, flown while
    landing west) is left early for vectors onto a base, rather than flown out past the field and turned back round. A
    STAR that ends ahead of the field, or on a downwind abeam it, is still flown to its end.
- **US taxi clearances** always start with the runway: "runway 22R, taxi via B, C" (never "taxi to runway 22R via ...",
  which isn't said in the US). The language model's example taught it the other way round; its wording is now turned
  away if it changes the order. Canada keeps its own "taxi to runway" wordings.
- **The altimeter read back:** "3012, Delta 123", "altimeter three zero one two" or "30.12" with nothing else is a
  roger (nobody has to read the altimeter back); it was taken for a call nobody understood, or as asking for the
  altimeter.
- **"O'Hare" said "Oscar Hare":** a capital letter before an apostrophe was spelled in the phonetic alphabet.
- **LocalTC's traffic on the ground and on the runways:**
  - Nothing of LocalTC's taxis across a runway with one of its departures lined up or rolling on it, one landing on
    it, or one within 2.5 miles of landing on it; and a departure isn't cleared with one crossing its runway downfield.
  - An arrival isn't cleared to land while another is lined up waiting on its runway or crossing it (before, it
    was cleared and then sent around).
  - A light aircraft with no known route, descending near a hub, is left to land at the field beside it (Flying Cloud
    and St Paul by Minneapolis), not flown onto the hub's runways, unless it's lined up on one of them.
  - Your takeoff waits for an arrival by how long it is from the runway, not by its miles alone: a Cessna four miles
    out is nearly three minutes away, a gap a departure goes in.
  - FSLTL has no livery of every airline's every type: a flight it has nothing for in its colours is drawn in them on
    another type of its size (Endeavor's E175 as Delta's CRJ-900), not as the unpainted model.
- **The sim's own traffic's types:** a type the sim gives as "AC_MODEL_PRAETOR" or "AC_MODEL_B757" was read out
  letter by letter on the radio ("alpha charlie mike oscar delta echo lima ..."); it's "Praetor" and "Boeing 757" now.
  FSLTL's "777" counted as no type at all (so not a heavy, and nothing on the Live Map); the type now comes from the
  model's name too ("FSLTL_TFS_B77L_UAE" is a 777-200LR).
- **LocalTC's own traffic** sends the sim its airline as it's said ("United", as the sim's own traffic does, not
  "UAL"), and a transponder code once it's moving (the real flight's, from the live feed, where it has one), so other
  add-ons showing traffic see them as the sim's own. Its heavies are called heavies on the radio too.
- **The push with GSX:** a pushback asked for without a way ("can we get a pushback here?") was taken as straight
  back, which GSX couldn't do at that stand; it's the way ground cleared ("tail right") again, or GSX's question. An
  aircraft whose parking brake reads set through the push (the 777) had none of the push's words ("set parking brake",
  "cleared to start engines") until minutes later, all of them as it taxied to the runway; the push is followed from
  the aircraft moving and GSX's own words now, and once GSX's push is over nothing more is said about it.
- **Real departures where the live feed has only a little of the ground:** one aircraft heard taxiing at Dubai, with a
  dozen heard climbing out, turned the replayed departures off, and the gates and taxiways stayed nearly empty. They
  stay on where the feed hears far fewer taxiing out than climbing out, and one seen taxiing out live isn't replayed as
  well.
- **Approach is heard talking to others before your approach clearance:** at Haneda nobody else was on the frequency
  for thirteen minutes, holding included, and then everybody at once. Tower too, while you're still out on the approach.
- **Not cleared for the approach in the hold:** Haneda's ARLON hold is on 34L's final, and approach cleared the ILS while
  you were going round it. You're let out of the hold first.
- **Other flights' departures off the runways in use:** at Haneda (departing 05 and 34R) departures were given 16L,
  the wind behind them, because 05 is short for a heavy and any long runway would do. It's the runways in use for the
  other way first, then only ones facing the same way round. Your own runway too.
- **LocalTC's arrivals go around later while you're turning off:** an A321 four miles out was sent around with you
  almost off the runway. Turning off, it's the last mile; slowing on the rollout, two.
- **A gate the scenery numbers one off from the real one:** Haneda's scenery calls the stand OpenStreetMap and its
  markings call 149 "148", and you were sent to 148. A stand keeps the scenery's name only where that real gate is the
  one at it, measured from where the aircraft's nose is (OpenStreetMap's gate is the door).
- **The copilot's numbers are shown as numbers:** "Squawk 5705, initial 8,000", not "five-seven-zero-five, eight
  thousand", when the language model put its line in its own words.
- **The destination's weather isn't called out six times over China:** the copilot says it within 300 miles of it.
- **A taxiing aircraft stopped in your way goes round you sooner** (8 seconds after you've both stopped, not 20).
- **Live traffic on the ground:** an aircraft moving on the airport's ground whose route the free sources don't know
  wasn't made at all (17 of 25 at Heathrow). It's a departure now when it was heard standing before it moved, or never
  heard in the air; one heard landing is still an arrival taxiing in, and a follow-me car with a transponder isn't an
  aircraft.
- **LocalTC's arrivals are spaced by their way in:** each is given its place behind the ones LocalTC is already flying
  to that runway (a longer downwind, a wider base), instead of each flying its shortest way and turning round in front
  of the final for the one already on it (a dozen an hour at Heathrow, which looked like go-arounds).
- **The airport's parked aircraft go once it's 10 miles behind** in the air (they were kept until 30 miles, at 6,000
  ft); the real ones at their gates stay to 30.
- **Tower gives landed traffic its chance to turn off:** at Zurich "go around, traffic on the runway" came at 1.3
  miles with LocalTC's A321 slowing to turn off, and it was off the runway seconds later. One that's landed and still
  rolling is now given until 0.8 miles; a stopped aircraft or one lining up still sends you around at 1.5.
- **Zurich's approach altitudes:** "descend to 5,000 feet" over ground with a 6,500 ft minimum, then "climb to
  6,000", then "maintain 3,500 until established" over the hills south of the field. Approach's descent at the
  check-in and the intercept altitude are never under the minimum there now, and the mountainous-terrain caution isn't
  said when you're going down to an altitude ATC gave that's clear of it.
- **The hold:** Zurich's "hold at GIPOL, maintain FL070" came at FL190, three minutes from GIPOL. A hold is given at a
  fix at least three minutes and 8 miles ahead, at a level you can get down to by then. Flown straight past the fix,
  ATC notices: "you didn't enter the hold, hold cancelled, proceed direct MILNI" (in all ten languages), not "now number
  3" thirty miles beyond it.
- **The other flights' climbs and descents make sense:** a flight's level fits its trip (its route from the live
  data): a short hop levels off low, a Ryanair to Gatwick comes down, a centre brings a flight down only within 220
  miles of where it's going, no type is climbed past its usual ceiling (a 737 at FL410), departure only climbs its
  departures and approach only brings its arrivals down ("American 108, descend 2,000 feet" was Heathrow Departure's).
- **GSX's push ends:** with the aircraft back and stopped and GSX still on the push, its "Interrupt pushback?" page is
  answered "Stop here and complete pushback". The good start was waited on a minute, and left to you in GSX.
- **The copilot's destination weather** waits until above 10,000 ft on the climb ("Zurich's weather: ceiling 500
  feet" came at 350 ft off Heathrow's runway), and says "Heads up, Zurich is reporting ...".
- **The A320neo V2's altitudes between thousands:** the copilot puts the FCU's 100/1,000 switch to 100 for 3,500
  ("I couldn't set 3,500"), and back for a whole thousand (not yet seen in the sim). A value the knob's steps can't
  make doesn't count against the copilot's inputs, and nothing about them is said on the runway ("my altitude inputs
  aren't reaching this aircraft" came on the landing roll).
- **The SID at an airport whose layout LocalTC had kept:** Paris gave "flight planned route, radar vectors to TOC"
  (the plan's top of climb) with no SID: its departures from the sim came half an hour later. They're asked for with
  the kept layout now, a SID whose name the sim cuts shorter is the one given (OPA7HL for the OPAL6E filed, from
  08L), and the plan's top of climb is never a fix to be vectored to.
- **The push at Paris:**
  - the copilot asked for taxi seven seconds after "push back approved", the tug not even there: an approved push is
    done first (or asked for on the intercom);
  - ground always says which way ("tail left"), even while the airport's taxiway names are still coming in ("push
    back approved" alone, with no direction);
  - the ramp asks "nose left or nose right?" (it was "and");
  - de-iced at the gate, the engines are cleared once the push is done, as GSX says, not as it begins.
- **No traffic at Paris:** the sim's nearest "airport" to its stands was a point with no runways, and Paris's real
  departures were replayed there. OpenSky's list of departures that doesn't come is asked for again in three minutes,
  not fifteen.
- **Into Heathrow:**
  - "vectors for descent" a minute past the top of descent, on the arrival with "descend when ready": the descent's
    miles went straight to the airport, not round to 09L's final, ten miles beyond it, and made the flight 4,700 ft
    high;
  - the ILS was cleared 15 miles before BIG, via a transition from BIG 45 miles round to the final that nobody named:
    a transition that long is vectors from the arrival's end now;
  - "request vectors for 09L" after "contact the tower when established", not established yet, got "contact Heathrow
    Tower": approach is still yours until you're on the final, and vectors you.
- **The ground vehicles keep off your gate:** a catering truck drove onto Heathrow's 402 as the flight taxied in to
  it and stopped where the aircraft was to park. They're never sent to the gate you're given, move off it when it's
  given, and stop beside a stand, not on it.
- **The cabin crew's goodbyes:** "travel home safely tonight", flight after flight. A wording said on the last few
  flights is said another way while there's another, and the night's arrival and goodbye have several more.
- **Each person keeps their voice:** a controller has the same voice every flight, even when someone met earlier in
  the flight would have taken it (another flight's pilot gives it up).
- **Directs asked for:** a direct through weather (a SIGMET's storms) is given, with the deviations round it approved
  ("cleared direct ELDAK, deviations left and right of course approved for weather"); every one asked for past the Sea
  of Japan's storms was "unable", said or typed, and the centre gave one of them itself ten minutes later. Through
  restricted airspace, "unable" says why. A fix said in two words ("Mao Mu") is the one ahead it sounds like (MAKMU),
  never one already flown past (it was MAKNO, 700 miles back). In all ten languages.
- **Off your route:**
  - across the 180th meridian a leg is the short way round: Anchorage Center told a flight on course over the Bering
    Sea it was 97 miles off its route;
  - flying round weather with the deviations approved, "you appear to be off course" isn't said until you're past the
    fix and back near the route;
  - "I show myself on course", "returning to course after the weather" answer "say intentions" with a "roger" (it was
    "say again").
- **Backtracking:** where a runway's taxiway reaches its end without a hold line in the scenery, the taxi is to the
  end, for the full length ("taxi to holding point runway 10 via A" at St Maarten, not "holding point D", 880 m down
  the runway). Onto a runway part way down it with less than 2,500 m ahead, tower clears you to backtrack (back-taxi,
  in the US) to its end first ("backtrack runway 10, cleared for takeoff"), and the copilot doesn't call the wrong
  runway as you roll back along it. Not for a light aircraft, which goes from where it is. In all ten languages.
- **The copilot:**
  - the 747-8's flaps are Boeing's (up, 1, 5, 10, 20, 25, 30): flaps 20 was read as "4", and "flaps 30" was turned down
    as no such setting. The 737 MAX's and the 787's are Boeing's too; a handle the sim counts another way isn't read at
    all, rather than named wrongly;
  - "Clear of the runway" once you're well past its edge (a 747 heard it 10 m past the edge of Anchorage's 07R, its
    tail still on it), and in full radio mode the call to ground ("clear of runway 07R") waits until you are;
  - "Before takeoff" in answer to "Which checklist?" runs that one ("Say again?" before);
  - "Do you have the field?" on the way in to a visual is gone;
  - a wrong turn on the taxi names the taxiway to stay on ("Not this turn, we want Hotel Five"), not the whole route;
  - "We've gone through final!" only once you're half a mile past the centreline and still going away from it, not
    on a turn in that runs a little wide.
- **The cabin crew:** "deboarding pls", typed, starts the deboarding (it went to the model, which said all the
  passengers were already off). A model's reply saying everyone's off, or on board, before they are isn't said.
- **Voices:** the voice library waits up to 20 seconds for a line (8 before), and one slow line no longer hands the
  voice to another for half a minute: Fort Lauderdale Tower changed voice mid-approach.
- **Traffic:**
  - a live flight cruising over an airport that goes quiet in the feed (adsb.lol busy) is no longer taken for one
    landing there: an Avianca 787 at FL390 over St Maarten, bound for Europe, was flown down in circles and landed on
    its short runway;
  - an aircraft parked at its gate isn't "stopped on the taxiway ahead of you";
  - the ground vehicles aren't made in your view (one appeared on the stand you'd just pushed back from), nor on your
    own stand;
  - approach and tower talk to the others more often, more so the busier it is.
- **Smaller fixes:** "request taxi to Gulf 8" is gate G8 (it got G6); tower no longer says "reduce to final approach
  speed" over the threshold, nor inside four miles.
- **De-icing:**
  - "No no deice" (and "no thanks, no de-icing") is a no: it was taken for a request, GSX's ice warning went
    unanswered and de-icing was called anyway. A no with the service named calls it off where it was called;
  - off GSX's stands (the de-icing pad) the ramp picks GSX's own "Request De-icing service here" row. GSX's remote call
    picks its menu's eighth row whatever page is up, and on its "Select Position" page that was a gate list, read out
    over the radio twice;
  - stopped at the spot you pinned is at the pad, though the taxiway point it's on is further away (93 m at Montreal:
    ATC never saw you there);
  - de-iced by GSX on the pad before ATC saw you there, it isn't called again;
  - "Ground, de-icing is finished" and "done de-icing, request taxi to the runway" get the taxi to the runway ("copy
    that" twice before);
  - the copilot says nothing about being off the taxi route at its very end (pulling onto the pad, or into the stand).
- **Ramp:** "disconnect the jetway" typed as "dissconnect" is understood, and a jetway asked for while it's on the
  aircraft is said to be connected, not "under way already".
- **Live traffic up high:** while the live feed said it was busy, every cruising aircraft around was taken for frozen
  and removed, again and again (over Turkey and Iraq: "is there really not a single soul in my area?"). They're carried
  on along their tracks meanwhile, and only reports that really stand still count.
- **Dubai's arrival:**
  - approach steps you down the STAR to its next restrictions as you near the level you have: it left you at 10,000
    for nine minutes on a STAR that went on down, then said "check altitude";
  - the new STAR ATC gives (another runway's) is drawn on the Live Map in place of the plan's;
  - "the vectors are for the sequence" is said once; a better place after that is "you're now number 2";
  - a busy frequency sounds busy: the other flights are heard more often the more traffic there is (Dubai's approach,
    with twenty arrivals in, was heard six times in forty minutes);
  - the ATC tab's frequencies list the one ATC uses first (it showed Minhad's 122.5 for Dubai's approach and Air North's
    118.75 for the tower while ATC worked 120.25 and 119.05).
- **Radio words:**
  - "going round" is a go-around (a language model's "landing at Dubai International, alt 4000, FL350, wind 250@4"
    was said instead); a model's reply written like data is turned away;
  - "for the ILS approach runway 30L, we have information G" to the tower is a call on the approach, not "copy that";
  - a taxi readback with the gate in it ("... to gate B6") isn't turned down for a taxiway B6, and the radio log writes
    the taxiways you said as letters ("K8, K, W, U", not "Kilo, Whiskey, Uniform").
- **The copilot:**
  - says its altitudes as thousands ("ten thousand feet set", not "one zero zero zero zero");
  - says it'll go over to the tower once established, when told "contact tower when established";
  - gives the aircraft 6 seconds to show a switch it set (an A350's squawk showed after 5 s, and the copilot asked you to
    set it).
- **Cabin crew:** "alright, boarding time" starts the boarding, and a yes to their word about boarding ("yes please
  start it") on the cabin's key is theirs (the copilot answered "Copy.", and nobody boarded).
- **The language model's waits:** longer on a slow PC: up to four times its usual answer time (at least 6 s) for a
  call, and twice that for all its tries ("more leniency on the time because of a slow model").
- **Ground vehicles** crossing a runway name it when they've vacated ("runway zero vacated" before).
- **On the ground with LocalTC's traffic:**
  - an aircraft standing waiting for you on its way (a Korean 777 taxiing in, nose to nose with you just pushed back,
    each waiting for the other for three minutes) takes another way round after 20 seconds where the airport has one;
  - one taxiing ahead of you no longer stops for you coming up behind it (an American taxiing out stood two and a half
    minutes in front of you, "waiting" for you stopped behind it);
  - nothing is made on the ground within 400 m of you once the traffic's in (an A321 appeared on the stand beside the
    one you'd just pushed back from);
  - ground vehicles drive the airport's service roads, the taxiways only where the roads don't go, plan their trips
    clear of you, and stop for any aircraft moving in front of them (at Las Vegas they had driven the taxiways in use).
- **Flight levels up high:** above FL180 an aircraft's level is what its altimeter reads on standard, whatever setting
  the sim reports (an A320 on STD kept its QNH, 30.09, in the sim's setting). Live traffic was placed 170 ft off, and a
  737 at the user's own FL390 was called as "FL410" and turned for four times. Traffic calls now say the level the
  other aircraft is flying, not its true altitude.
- **Directs that agree:** after a turn for traffic, ATC sends you direct to your next fix (or the one after, if it's
  close), and during a weather deviation, to the deviation's own fix. Once sent direct anywhere, you're no longer
  asked about the deviation's fix ("direct ELITE", then "direct LEEVP", then "advise when able direct ELITE").
- **Other flights check in with a centre as they come into its airspace**, not at any moment.
- **The readback heard the way pilots say it:** "information in Delta" (speech-to-text's "in") is information Delta;
  "off to departure, Frontier 1728" takes the handoff (tower had said it again, then asked "how do you read?");
  "cross runway, Frontier 1728" takes the crossing without its number (the crossing was given twice more).
- **The copilot names the taxiway you should be on**, off the taxi route ("We're on C2, should be on Bravo Five"),
  not the whole route again.
- **Gate names from an earlier LocalTC's cache** are used until they're fetched again, not thrown away (OpenStreetMap
  answering "502" left Las Vegas with none), and the log no longer calls them "unreadable".
- **Live Map:** the airports fetched along the way (their runways and codes) show only with Airports on; with it off they
  had stayed, a string of white dashes and codes along the route.
- **Each airline's liveries:** an airline's aircraft wear its everyday colours, with its special schemes now and then
  (every Southwest 737-800 at Las Vegas was in "Tennessee One").
- **The ground crew:** the jetway at the arrival gate is brought when asked ("already sorted, the jetway is working" had
  been about the one left at the departure gate, pulled off at the push).
- **The cabin crew talk back with the local model:** without a cloud model, what their script has no answer to ("how
  are you doing?") is answered by the local language model, not "Sorry, say again?"; the announcements stay theirs.
  "Let's get deporting started" (speech-to-text's "deboarding") starts the deboarding.
- **Discord** shows "Ramp 119.990" on the ground crew's frequency, not "Not on a frequency".
- **The clearance from the tower, where there's no delivery or ground:** at Bandar Abbas, with only a tower, "IFR to
  Sanandaj, requesting clearance" got "unable, clearance not available" however it was asked, and on whichever
  frequency, so the flight left without a squawk. The tower (or the centre, at a field without one) gives it now. A
  first call that says IFR at the gate asks for the clearance however long it is ("Bandar Abbas International to
  Sanandaj in the Boeing 707, IFR"); "do you have our flight plan?" is answered ("affirmative, IFR to Sanandaj on
  file, ready to copy your clearance?"), and "what is our assigned transponder?" gets the squawk.
- **Whisper on the graphics card leaves the sim its room:** a PC froze whole, the screens black and the sound gone
  until it was switched off, the moment a call went to Whisper on the graphics card while the sim loaded a new
  airport. Whisper now loads on the card only with room left there for the sim (1.5 GB, or a sixth of the card), and
  each call is heard on the CPU when the sim needs the card at that moment (that call a little slower; the card again
  for the next). Its work on the card runs below the sim's priority, as the language model's does, and the log says
  how much the card had free at each call. `[voice] card_check = false` keeps it on the card regardless.
- **No plan filed, the destination said in the request:** "IFR to Toronto, ready to copy" is cleared to Toronto
  Pearson International airport by name, not "CYYZ airport", when the clearance is worded before the destination's
  layout has come from the sim.
- **A diversion goes where the pilot says, and only an emergency is one:** asking to divert for fuel over Arkansas
  went wrong at every step, and now:
  - an airport named by its code, said or spelled ("Kilo Bravo Victor X-ray", "K4 A5"), is the one diverted to, its
    layout asked of the sim when ATC hasn't it yet; a name is matched by its own words, never by "Regional" or
    "County" (Batesville Regional had become Millington Regional Jetport, Searcy County Ozark-Franklin County);
  - the airport ATC offered is the one the pilot takes ("I'll take it", "as you suggested", or its name as heard);
  - "requesting approach to" another airport is a diversion, not "say again";
  - the nearest suitable is chosen from the airports around the aircraft now (they're asked for first), with their
    weather: one in fog with no instrument approach counts as far further, an instrument approach as closer, and, with
    no emergency, an airport behind the flight as further (it was offered Drake Field 68 miles back the way it came,
    and sent to an RNAV strip in zero visibility);
  - "emergency equipment will be standing by" only with an emergency declared;
  - "emergency equipment not necessary" or "negative, no emergency" never declares one ("say nature of emergency"
    was the answer, and an emergency it then cancelled was still running);
  - the language model's reading of a call as an emergency needs one of its words (a clearance request, "IFR to
    Memphis", was answered "say nature of emergency");
  - "low fuel, we need to divert" gets the diversion, not "advise if you need any assistance" as well;
  - the direct ATC gave round a SIGMET, taken ("we are direct BRBBQ"), isn't "unable".
- **A light aircraft's callsign as pilots say it and as speech-to-text hears it:** a Baron is "Baron 43B", not "B55
  43B" (a type the sim gives as a code is said by its name, or its maker's); "Cessna" heard as "says no", "this isn't"
  or "it says" before the registration is Cessna, and the speech-to-text is told the type as well; "4 Charlie Tango"
  or "for Charlie Tango" is this flight's (it got "read back callsign"); "Searcy County, 9 miles" is no other flight
  calling (County is an airline's name, and a number with miles after it no flight number).
- **The clearance at a field with no clearance delivery:** "IFR to Memphis, request clearance" to the centre, parked,
  was "unable, IFR not available at this time" whenever the language model couldn't place it; the grammar's reading
  stands. "Ready to copy" on the clearance frequency is the clearance (it was taken for "ready to taxi" and sent to
  ground), and "request back at the start" is the push and start. Ready for departure there, the centre releases the
  flight ("released for departure, runway 18, report airborne"), not "cleared for takeoff", which is a tower's.
- **The taxi out stops on this side of the departure runway:** at Phoenix, J, C, R, F13 crossed 25R to the hold line
  beyond it, a few metres nearer the threshold than the one on the way; now J, C, R, E, E13. (Pueblo's 08R had the
  same: across the runway to the line beyond.)
- **No heading that's the one already flown:** on its arrival, already flying the way approach's vectors would send
  it, the flight is left on its own navigation with the descent alone ("fly heading 031" on the HANBL3's own 031 leg).
- **Live departures already out on the taxiways when you load:** made where they are, taxiing on or holding short at
  the runway, not at a gate pushing back minutes behind their real ones (or not at all). An airport's vehicles with a
  transponder of their own don't count as departures taxiing out (Detroit's "F73" kept its replayed departures off),
  and the destination's replayed departures are at its gates and on its taxiways while you're coming in to it (40
  miles out), not only once you're on the ground.
- **The Live Map at a busy airport and on a long flight:**
  - each aircraft's name by how close in the map is: the parked ones' only close in, the taxiing ones' at an airport's
    scale, those in the air further out (their level and type closer in), smaller further out, and one that would sit
    on another's left off (the most important kept, never the aircraft); no "GND" beside the ones on the ground;
  - the small airports fetched on the way (for the traffic, or a diversion) keep their runways but not their codes
    zoomed out, nor over anything more important: a long flight had strung dozens of strips' codes along its route;
  - the real taxiways' bends and joins the scenery has no taxi path for are drawn too, thinner (from OpenStreetMap,
    with the gates), so a taxiway no longer looks cut off where it turns into the next; and a big airport's gates and
    taxiways are found when OpenStreetMap has the airport as a point (Detroit had 29 of its taxiways and no gates).
- **Gates the scenery calls small, with an airliner's room around them, take airliners:** Bogotá's airline gates
  are "small" in its scenery (a 9 to 15 m radius, a regional jet's) though they're 39 to 84 m apart, so only 7 of
  its 32 took an A320: its gates stood nearly empty, what was parked at the rest were American Eagle and Japanese
  regional jets, and the replayed Avianca, LATAM and Iberia departures were turned away for want of a gate. A gate's
  room now counts as well as the scenery's word: one whose neighbours leave an A320's or a 737's wings room takes
  one (the airport's own airline's, of its fleet's models in turn); a heavy goes to the roomiest gates when the
  scenery has none that big; and a replayed departure with every gate taken takes the place of one LocalTC parked
  to fill them, as a live one does. Bogotá at 3:30 pm: 21 of its 32 gates taken, with real Avianca, LATAM, Satena,
  Wingo, Iberia and Turkish departures among them, where 3 were before.
- **The ATIS says what the real one says, whatever LocalTC doesn't put in its own words:** Montreal's "simultaneous
  instrument and visual approaches to parallel runways in effect" and its runways' condition codes ("runway 24L
  condition codes 6 6 6, dry") were left out, and its two runways each way were split into one for landing and one
  for departures; Kennedy's "aircraft filed over RBV or DIXIE expect runway 31L" was dropped with the runway line it
  was in, and "approach in use ILS RY 4L, RNAV Y 4R" was read out again as it's written. "NUM" is "numerous".
- **Centre handoffs after you tuned it yourself:** switched to Montreal Centre before departure handed you over, the
  flight stayed on it all the way to Pittsburgh. The centre you tune is now the one that hands you on.
- **The approach after a STAR that ends on a downwind:** Fort Lauderdale's CUUDA3 ends 11 miles out abeam the final;
  the base turn now comes there, with its lead, instead of the downwind going on to 23 miles.
- **"Check heading" while turning:** a heading check waits while you're turning onto the heading.
- **"Start your descent now" while descending:** judged on the last minute, not on a moment's level-off between two of
  the arrival's constraints.
- **A wrong frequency read back to departure is corrected,** not answered by the handoff said again; "Departure
  12.42" (a digit dropped) is taken as the readback it is.
- **Pushback tail with the route starting ahead:** "push approved" with no tail direction when the taxi route's first
  point was straight ahead; the tail is now from the route further on, else the runway's side.
- **The push isn't over before it's over:** "pushback complete" came while GSX paused the push ("do not set parking
  brake"); it's now on GSX's "set parking brake", or the aircraft stopped well back. "Set the parking brake" is said
  once more after 45 s, then left to you, and the engines' "good start" answer doesn't open GSX's "interrupt
  pushback?" while it's still pushing.
- **GSX's question answered after its menu closed:** "yeah" to de-icing, said as the menu closed, was dropped; the
  menu is opened again and the answer given, and the same question coming back within 90 s gets the same answer.
- **Double "flaps up" call:** a flaps call queued before you called the flaps yourself is dropped.
- **"Fuxtrot", "foxtrott"** are Foxtrot, and "Bravo for Bravo" is B4 B.
- **"Factors into final"** (speech-to-text for "vectors") asks for vectors.
- **"How much time left do we have for boarding?"** gets the boarding's minutes from the cabin, not "say again?".
- **The iniBuilds A330's squawk:** the sim's transponder event doesn't reach its panel ("squawk 6044 failed"); the
  copilot now types it on the aircraft's own keypad (its input events), CLR first. Not yet tried in the sim.
- **"Vacate left j8"** says J8.
- **"Expect about a nine delay"** says nine minutes; parked aircraft by the runway's end aren't counted in the line.
- **An AI aircraft never drives through yours:** one that had waited its longest for you went on through your
  aircraft; once it's waited its longest with you stopped right on its way, it's taken away instead.
- **A live aircraft left on a runway with no reports** (lining up when the feed lost it, standing at an angle on
  Kennedy's 04L while LocalTC's arrivals went around for it) is taken away after 45 s.
- **"Let me know if we need to divert" isn't a diversion:** told of a passenger who'd fainted, "give them water, keep
  an eye on them, let me know if we need to divert" was taken as the decision to divert, and ATC sent the flight to an
  air base. What's said after "let me know if", "if", "in case" is for later: the cabin carries on and keeps watching.
- **Cancel a diversion:** "cancel diversion", "we're cancelling our diversion and continuing to our intended
  destination", "we're not diverting", "continuing to our original destination": ATC answers "roger, diversion
  cancelled, proceed direct Yemelyanovo, maintain FL390", and the flight's destination is the one it had again. Each
  of these had been taken for another request to divert. The copilot's and the cabin crew's "say again?" to it are
  "understood" now. In all ten languages.
- **A diversion to an airline airport, not an air base:** the airports with airline service around are looked at
  first and count as closer; an air base is suggested only with nowhere else to go. "We should go to Koltsovo airport"
  (even as speech-to-text spells it, "CultSovo") is a diversion there.
- **One set of headings on a diversion:** approach's vectors for the runway waited until the flight is 12 miles from
  the diversion airport; they'd taken turns with the diversion's own ("heading 109" between each "heading 266").
- **"Niner" written as an R:** "flight level 39R0" is 390, and runway "29R" read back for a runway 29 (an airport with a
  29 has no 29R) is right, not "unclear".
- **The airline's code spelled is the callsign:** "alpha zulu victor three five two niner" and "AZV3529" are AZV3529,
  whatever its radio name; every readback with them had been "read back callsign".
- **Tower's "continue taxi, hold short" is a taxi clearance:** moving off after it was "taxi without clearance".
- **A call with the station and callsign alone is answered:** "Krasnoyarsk Tower, AZV3529" on final got "roger" twice.
- **"Read back" and "say again" kept in the language model's words:** "read back callsign" became "Tyumen Control".
- **A field with only small GA spots has a stand for an airliner:** Krasnoyarsk's scenery has 37 GA spots of 7 and
  14 m and no gates; a 757 was told every one was too small, and "taxi to the apron". Its biggest free one is given now.
- **The copilot's command on the cabin's key goes to the copilot:** "Tune Novosibirsk Control 133.2" (the station named
  first, as said) is tuned, not "Sorry, Captain, I didn't quite catch that". "Descending now" to the cabin is "thanks,
  Captain, we'll get the cabin ready".
- **Two teas are brought as two:** "two green teas" came as "One teas, as ordered".
- **LocalTC started again in the air keeps its cabin crew:** the same people for the same flight that day, and they
  carry on: no "you're now free to move around the cabin" and "a word about your aircraft" again in the cruise.
- **The copilot in a light aircraft isn't an airline's:** in a piston aircraft (a Cessna 210, VFR) there's no "Ten
  thousand. Seatbelt sign on", no "Seatbelt sign off" at the parking spot and no "Sixty knots" on the rollout. The
  sim's own overspeed warning isn't believed in one either: a Carenado T210's came on at 136 knots at FL210, well in
  the green, and the copilot called "Overspeed!" seven times (an aircraft's own speed limit, where its profile has
  one, still counts). An engine the sim reads as stopped for a second isn't "Engine failure!" any more, in any aircraft:
  it's called once the engine has stayed out four seconds.
- **Los Angeles' real ATIS, not LocalTC's own:** where LocalTC runs an arrival and a departure ATIS (Los Angeles on
  133.8 and 135.65) and the real one is one for both ("LAX ATIS INFO G"), both broadcasts are it. The arrival one had
  been LocalTC's own: information Quebec where the real one was Golf, landing 07L and 06R from a 6-knot easterly where
  the airport was landing 24R and 25L. It's read as published: "Expect ILS or RNAV approach. Landing runways 24R, 25L.
  Departing runways 24L, 25R" (its "SIMUL INST APCHS AND RNAV RNP RWYS 24R AND 25L" and "DEPARTURES IN PROG RWYS 24 AND
  25"); the approaches are no longer taken from its outages ("ILS 24L DME OTS, SANTA MONICA VOR OTS" had it expecting a
  VOR approach), "CTC L A GC ON 121.75 FOR PUSH OR TAXI ON A" is "contact LA ground control on 121.75 for push or taxi
  on alpha", "HAZD WX ... FM FSS" "hazardous weather ... from flight service". LocalTC's own ATIS giving way to the real
  one isn't "runway change in progress".
- **"Information Golf", not "arrival information Golf":** an ATIS says arrival or departure only where the airport
  has the two with letters of their own.
- **Any key can be the push-to-talk, intercom or cabin key**, not only a letter: a digit, a sign (";", "-", "/"),
  the keypad's keys, the arrows, Enter, Backspace, Left Shift (which had been refused), Print Screen, the media keys,
  and any other key by its code. A key is matched by the key itself, so it works with Shift or Ctrl held and in any
  keyboard layout ("1" on an AZERTY keyboard), and the keypad's 1 isn't the top row's.
- **No "climb" at FL360 after "descend via":** the arrival's lowest altitude, under the terrain's minimum there, made
  ATC "put right" a level the flight was nowhere near, and a flight still at FL360 heard "climb and maintain 6,000",
  then 7,000. The arrival's own altitudes keep it clear, as an approach's do, and a level under the minimum is now
  said the way the aircraft goes to it: never a climb to below it.
- **Never sent to clearance delivery in the air:** "please increase altitude clearance to 3,000" went to the field's
  clearance delivery, out of range, and every call to approach for half an hour after was "contact Lindbergh
  Clearance". An altitude asked for in those words (and "quest climb to 3,000", "request" misheard) is an altitude
  request; in the air nobody is handed to clearance or ground, and a handoff somewhere that can't be reached lets the
  controller you're on take you back.
- **Vectors climb over the hills instead of going round them:** after a go-around, San Diego's approach kept the flight
  at 2,000 and, its downwind running into rising ground, gave "the nearest safe heading" again and again: south for
  25 miles, then east toward the hills at 1,200 ft above them. A go-around now climbs to the minimum vectoring altitude
  around the field; a vector that would have to turn more than 30 degrees off the pattern to miss the terrain is a
  climb instead; a vector asked for checks the terrain too; and a climb asked for on vectors is given, not "unable".
- **No "read back" after the readback:** a correction about the last try, held while you were talking, was said after
  the right readback ("line up and wait, Spirit 3148", then "read back line up and wait, callsign").
- **Lined up behind a departure, it goes:** one of LocalTC's departures lining up stopped dead once you were told to
  line up and wait behind it, and each of you waited for the other for ten minutes. It now lines up and goes. "Ready
  for departure" while lined up and waiting gets "hold position, traffic departing ahead", not "line up and wait" again.
- **Turns for traffic at the level:** ATC turned you for converging traffic at most once every 15 minutes, only in the
  cruise; two more head-on at FL360 came through. Now one each, up in the centre's or departure's airspace too.
- **"Minimums on this heading?"** gets the minimum altitude along it, from the terrain (the model had made one up).
- **"Continue on the downwind"** isn't said to a flight coming straight in (it was still counted on the downwind it
  had flown before a hold).
- **Not "on approach" 100 miles out:** lined up with another field's runway at FL270 had counted as the approach.
- **No hold for other fields' traffic:** a hold "due to arrival traffic" counted light aircraft about the area, jets
  slowing on another field's runway and arrivals far below any path to this one: Fort Lauderdale held a flight as
  "number 10" for Miami's. When which runway they land on isn't known, only airliners pointed at the field count.
- **No check-in answered that wasn't made:** back on the centre after the ATIS and a look at the arrival's
  frequencies, it said "roger, descend via the LUCKI1" to a flight checked in 37 minutes before.
- **The copilot's readbacks to new calls aren't "rejected":** "Looking" to three traffic calls in two minutes, or
  "heading 165" to approach giving it again, counted as ATC turning it down, and the copilot stopped saying it.
- **"Niner" heard as "nine or"** ("fly heading 0, 9 or 5") is the digit; "cleared to land" heard as "cleared to LYNDI"
  (a fix nearby) is the landing clearance; "takeoff" heard as "TOC off" is the takeoff.
- **Liveries named for the airline:** FSLTL models named "Southwest" (not "SWA") are now used for it: every Southwest
  737 had been white. The same for the other models named that way.
- **Play buttons on your radio's device:** a transmission played again from the log plays on the speakers or headset
  the radio uses (Quick Settings → Voice), not the browser's default.
- **Flight following was never answered with no flight plan loaded:** a flight without a plan is taken for IFR, and
  "request flight following" got no reply at all, not even "say again". Saying VFR ("VFR departure to the south") or
  asking for flight following now makes it a VFR flight, and departure or the centre gives the code and radar
  contact. An IFR flight that asks gets "roger" (it's on radar already).
- **The airport you name on the way in is your destination:** with no plan, "30 miles west of Claremore, inbound"
  got "contact Pueblo Tower", the departure airport's, hundreds of miles back. Named in flight, a nearby airport
  (even one the sim sends only minutes later) becomes the destination, and Airport Ops gives gates there. Landed
  somewhere with no destination at all, that airport is the arrival, not "the departure airport".
- **No more far-away controllers:** a frequency shared with a tower far behind (Pueblo Tower's 119.1 near Tulsa)
  is no longer that tower, nobody sends you to a tower or approach out of radio range, and calling a controller
  you've left sends you on to one in reach.
- **Lisbon's centre was missing:** the airspace data had dropped the whole Lisbon FIR (its first listing is
  military), so a flight out of Faro was sent to its destination's centre, "Scottish Control". It's Lisboa
  Control now. With no airspace data at all, the first centre is named for where the flight starts, never the
  destination's.
- **Crossing a runway on the way out:** holding short of a runway to cross (Pueblo's 35, on the way to 08R), ground
  sent the flight to tower, and tower cleared the takeoff from there. Ground clears it across first, as you stop
  at the line, and hands over at the departure runway; the copilot doesn't call "ready for departure" at another
  runway's line.
- **Low altitude alerts that weren't:** none for a VFR flight (the minimum vectoring altitude is IFR's), none
  climbing out of the field just left, and none cleared for the approach and nearly at the field (turning onto the
  parallel's final at Manchester).
- **"What am I cleared down to?"** is answered with the altitude, not "unable, that information is not available";
  and "visibility too low, unable" to a traffic call is taken as no contact, not answered "unable, visibility not
  available".
- **An airline LocalTC doesn't know takes the sim's callsign:** with SimBrief's IEA482 and the livery's "ASPRO",
  ATC says "Aspro 482", as the pilot does, and the flight is an airline's: it had been sent to the general aviation
  apron at Manchester. An aircraft the size of an airliner is never sent to the GA ramp, and the copilot asks for
  the gate (a stand, outside the US), not "parking".
- **The copilot on a VFR flight:** it called the departure airport's tower "inbound for landing" eight miles out on
  the climb away; it waits until it has really been away. And "inbound runway None" is just "inbound".
- **The ATIS of an airport off the plan plays:** tuned on the way in to a field you chose in flight (Claremore),
  its real METAR is fetched now; it had nothing to read.
- **Airline callsigns that were wrong:** Air Malta (AMC) was called "Afrigiya" (Afriqiyah's is AAW), Tunisair was
  under another airline's code (it's TAR), Batik Air was "Bektas", STARLUX "Starjet" (it's "Starwalker"), Scoot "Go
  Cat" (Tigerair's, before Scoot took its code: "Scooter"), AirAsia "Asian Express" (it's "Red Cap"), Thai AirAsia
  "Red Phoenix" ("Thai Asia"), Transaero "Transo" ("Transoviet"), BA Euroflyer "Rednose" ("Griffin"), and Norwegian's
  NAX and NSZ had each other's ("Norshuttle", "Rednose"). Sunwing was under West Atlantic Sweden's code (SWN; it's SWG).
- **"Unable, information not available" to a routine request:** "request clearance to Rome as filed" and "request
  taxi, we have information C" were both answered "unable": the model's first reading didn't fit the words, and told
  so, it settled on "something ATC can't do". A request the script recognises wins over that now.
- **A perfect taxi readback was "negative":** a route with a taxiway named like GATE4, read back "gate four", was
  heard as ending at "gate", and ATC said "negative" and repeated the whole clearance, three times. The copilot's
  answer to the "negative" came out "Taxi via i, gate4, lb" (its letters lowercased), and was heard as wrong too.
- **Whisper stays on the graphics card:** the 90 seconds the card has to answer at the start counted the model's
  download and loading too, so a first start, or a slow card, put Whisper on the CPU every time. Only the card's first
  words are timed now. And when the graphics card is chosen and Whisper is on the CPU anyway, the start says why
  (its graphics card part not installed, and where to get it; or what the card said).
- **Your language on the radio is heard as it:** a call in French mixed with aviation's English words ("demande
  clearance pour LFPZ") was read as not quite French, heard as English ("Demand clearance to LFPZ", "Charge the wall
  battery"), and the ramp said "Tu peux répéter ?" round and round. With ATC's language chosen in the settings, or
  once a call was in it, a less certain reading of it is enough; a clearly English call is English again.
- **A go-around is a go-around:** going around a couple of miles out, still lined up and climbing, approach took the
  flight for one joining the final, cleared the approach again, and tower cleared it to land over "going around". Not
  while it's climbing away, nor for two minutes after.
- **"Break, break" waits for no readback:** a busy controller's two calls back to back, and the first flight read its
  handoff back after the second's climb anyway. Only the second answers now.
- **The ramp hears two asks in one call:** "let's get the jetway disconnected and let's get some icing" disconnected
  the jetway and never asked for the de-icing ("icing" wasn't a word for it, and "disconnect" was taken for both).
- **"Pushback complete" when it is:** three seconds into the push, still rolling back, the headset said "Pushback
  complete. Set parking brake" with "cleared to start engines". GSX's words about the brake end the push only once the
  aircraft has stopped.
- **The way off the runway you landed on:** landed on the parallel of the runway cleared for (Punta Cana's 09, cleared
  08), tower looked for exits along the other one and said only "vacate when able".

## [0.6.0] - 2026-11-23

### Added
- **ATC in your own language:** call ATC in German, French, Spanish, Italian, Portuguese, Dutch, Polish, Swedish,
  Russian or Mandarin and they answer in it, in that language's radiotelephony: "Air France un deux trois, montez
  niveau un deux zéro", "Lufthansa eins zwo drei, Piste zwo fünf links, frei zum Start", "国航幺两三，上升到高度层幺两洞
  保持". Every instruction is worded natively, with the numbers, runways, levels and frequencies said the way that
  language says them on the radio, and spoken by a voice of that language. Your readbacks and requests in it are
  checked the same way as English ones ("montons niveau un deux zéro" is a correct readback of FL120, "Piste 25L,
  frei zum Start" of a takeoff clearance). The copilot's radio calls and its readbacks go out in the same
  language, and the ramp talks with you in it. Call in English and ATC is in English again. Speech-to-text tells
  which language each call was in, and hears it in that language. Quick Settings, ATC, "ATC's language":
  yours (the copilot's language, else the window's) by default, English only, or one of them. Other flights on
  the frequency and the ATIS stay in English.
- **Live Flights (optional, off by default):** show your flight on the public map at localtc.tech/live while you
  fly. Settings, Account, "Show my flight on the public Live Flights map" opens a dialog listing exactly what's
  sent, every 10 seconds: your display name, callsign, aircraft type, departure and arrival, filed route, IFR or
  VFR, the phase, position, altitude, ground speed, heading and the station you're tuned to. Never your voice,
  recordings, settings or email, and nothing during a replay. Share this flight only or every flight, hide your
  route or name, and delay what's shown by 5, 10 or 15 minutes. It's offered on the setup's last page too. It needs
  the account; stop it in Settings or on the dashboard. The flight leaves the map when it ends, when you stop, when
  LocalTC closes, or 90 seconds after the last update.
  The map's card shows your filed route fix by fix and your airline's logo (the route's fixes are sent once a
  flight, the airline's code with each update).
- **An apron controller where the airport has one:** at an airport whose sim data has an apron frequency (Incheon
  among them), delivery sends you to the apron ("contact Incheon Apron 121.65 when ready"), the apron gives
  the push and start, and "ready to taxi" there is handed to ground ("contact Incheon Ground 118.75"). It was one
  "Incheon Apron Ground" doing all of it. An airline's own ramp tower in the US ("AA Control Ramp" at Los Angeles)
  isn't one for every flight, and stays out of it.
- **Holding over a VOR or NDB by its name:** "request holding over Pisa VOR" is given there with no flight plan, from
  OurAirports' list of the world's navaids, the nearest of that name. It used to be "unable" unless the fix was on
  the filed route, and a hold couldn't be asked for during the departure at all. A name it can't place gets "say
  again", never a made-up fix.
- **South Korea's airlines by their callsigns:** Air Busan, Air Seoul, Aerohanguk (Aero K), Eastar, Jeju Air, Jin Air
  and Parata Air, and Trinity Airways (formerly T'way) as "Sonorous". Their own aircraft in the traffic at Incheon,
  Gimpo, Gimhae and Jeju.
- **A rejected takeoff is answered:** "we have a rejected takeoff, vacating onto Juliet" gets "roger, vacate onto J
  when able, advise when ready for departure", and the takeoff clearance is withdrawn; the next "ready for departure"
  gets a new one. Tower said nothing: the call named the runway just read back, and was taken for that readback again.
- **"Break, break" on a busy frequency:** now and then a busy controller gives two of the other flights their
  instructions back to back, "break, break" between them, and both read back after.
- **The other flights wait for their clearances:** with you on the frequency, LocalTC's traffic moves only once its
  clearance has been said: it taxis after "taxi to holding point ...", lines up after "cleared for takeoff" (given at
  the holding point now, not once it's already on the runway), and a runway on its way out gets "cross runway 09".
  With the frequency busy it waits for a gap, and goes after 45 seconds whatever; with nobody listening it just goes.
  At Punta Cana an Air Canada 787 taxied before its "ready to taxi", crossed a runway untold and lined up on its own.

### Changed
- **Microphone and speakers change in flight:** picking another microphone or output in the settings takes effect at
  once, and the radio log says which is now in use. Only settings a flight can't take up as it goes (the voice
  models, push-to-talk, ATC's style) still show "Restart flight to apply".
- **Each sound device is listed once:** Windows lists every device four ways (MME, DirectSound, WASAPI, WDM-KS), and
  each showed up four times in the microphone and output lists. Each is shown once now, by its whole name, and one
  chosen that isn't plugged in stays on the list.
- **"LocalTC" in the app's top bar is white** (the theme's brightest text), no longer green.
- **Clearance delivery is "Delivery" outside the US and Canada:** "Incheon Delivery", "Heathrow Delivery", as it's
  called there; "Boston Clearance" in the US and Canada as before, and in Puerto Rico and the US Virgin Islands too
  ("San Juan Clearance"; it was "San Juan Delivery"). San Juan's centre is "San Juan Center", as the FAA's is called.
- **A controller waits for your check-in:** a departure, centre or approach controller's own calls (a SIGMET, a
  direct, a traffic call, an altitude check) wait until you've called on its frequency, and come after its answer to
  you ("radar contact", then the SIGMET). San Juan Departure gave a SIGMET four seconds after the frequency was tuned,
  before a word from the pilot. Terrain, emergency and go-around calls don't wait, and after 45 seconds of silence the
  controller calls you. The tower, on the final, waits ten seconds for your call before clearing you to land.
- **Why a direct:** a shortcut says what it saves ("cleared direct PREPI, that saves you about 25 miles"), and the
  direct after vectors round a restricted area says you're clear of it.
- **A SIGMET you're already in:** "convective SIGMET in your area", not "about 5 miles ahead" (San Juan was under one
  as the flight took off), and every SIGMET call says how high it goes ("thunderstorms up to FL430").
- **The ramp crew say it differently each time:** the push's calls (tug connected, pushing back, cleared to start,
  set parking brake, the hand signal) each have several wordings, every one with the same instruction in it word for
  word, and the call now and then opens "Ground to flight deck" or "Cockpit, ground".
- **A SIGMET's levels in plain words:** "thunderstorms up to FL500" (or "FL250 to FL400"); "tops FL500" was heard at
  FL150 as weather above the cruise. A convective SIGMET with no floor reaches down to the ground.
- **Approach slows you only when it has to:** "reduce speed to 210 knots" and "180 until five mile final" only with
  another arrival within 10 miles ahead of you. 250 knots below 10,000 feet is still asked for.
- **The tower doesn't line you up into an arrival's way:** behind a departure still on the runway, you hold short if an
  arrival would be at the threshold before you could go (behind a heavy, its wake time counted). At Punta Cana a line
  up behind a departing 787, two minutes of wake to wait, sent the A320 on a seven mile final around.
- **An arrival isn't sent around for you already rolling:** it goes around for your takeoff only within 1.5 miles once
  you're rolling (2.5 cleared and about to roll); JetBlue was sent around four miles out, as you rolled.
- **Departures go between arrivals four miles apart** (five before), so a line at the holding point moves.
- **The Dominican Republic flies altitudes below 18,000 feet**, as Puerto Rico does: "climb 6,000", not "FL060".
- **The language model's turned-away words are for dev mode:** the alert that ATC's or the ground crew's model words
  were turned away and the script's said instead (the same instruction) shows in dev mode only.

### Fixed
- **No departure head-on into your landing:** Fort Lauderdale's ATIS says "DEPG RWYS RWY 28R AND 28L"; the doubled
  word wasn't read, the first runways in it were taken instead (10L, from "RY 10L ALS OTS"), and LocalTC's departures
  went off 10L straight at the arrivals on 28R. One passed over you at 600 ft after tower had cleared you to land.
  The ATIS is read right; tower never clears a landing with an aircraft on the runway coming the other way (it sends
  you around); and none of LocalTC's departures goes off the other end of the runway you're landing on with you
  within 15 miles.
- **Holds only when the runway can't take the ones ahead first:** five arrivals anywhere ahead held you, Miami's and
  Palm Beach's counted as Fort Lauderdale's, and your number went from 6 back to 10. Now only the arrivals landing
  there count, a hold comes only when they need more runway time than your own minutes to the field (and five more),
  and your number only goes down: arrivals since go behind you.
- **Back from the ATIS, still checked in:** tuned to the ATIS and back, Miami Center answered a check-in nobody made
  ("roger, descend via the OLAHS3 arrival").
- **The copilot sets the Fenix's FCU altitude right:** asked for 17,000 it left 0100: the Fenix takes each turn of
  its encoder and puts the counter back, and the second turn was worked out from the counter before. Each turn is from
  the counter as it is.
- **"Line-up checklist?" at the runway you take off from,** not at one you're holding short of to cross.
- **No "when able" ATC didn't mean:** the model added it to the push, a runway crossing and a descent ("cross runway 09
  when able"), giving you your own time where the controller gave none. It's taken out unless the instruction has it.
- **The LocalTC button on the sim's toolbar is there:** the toolbar panel (the radio log and the radios inside the
  sim, for VR) had never been built into the app, so no button ever showed. It's built now and goes into the sims'
  Community folders when the app starts; the button shows from the sim's next start, with LocalTC's control tower
  for its icon. Quick Settings, ATC, "LocalTC
  button on the sim's toolbar" turns it off (out of the Community folders) and on again. Its window no longer says
  "LocalTC isn't running" with LocalTC flying: its first question to LocalTC was one LocalTC couldn't read.
- **Iran's controllers don't sound Indian:** the voices for Iran, the Arab states and Turkey were half Kokoro's Hindi
  voices, and Tabriz sounded Indian. They're Mediterranean voices now, with the region's accent on their English.
  Tehran's radar sectors ("Tehran North Radar") had no country at all and spoke American; they're Iran's now, and so
  are Buenos Aires' (Ezeiza) and Adria's.
- **No terrain made of bad data:** the elevation tiles have single bad points, 5,551 ft on 100 ft lowland near Samara,
  and ATC said "low altitude alert, minimum FL076" at 2,600 ft on a vector. A point standing more than 1,000 ft above
  everything around it is taken as the noise it is; real summits are kept.
- **Approach takes an arrival kept at FL180:** Samara Control descended a flight to its STAR's FL180 and then had
  nothing lower to give, and approach only took arrivals below 17,000 ft. The flight crossed the field at FL180 and
  went 18 miles past before the pilot came down on their own. Approach takes it there now.
- **An old METAR isn't today's weather:** Tabriz's latest was nine days old, and its calm wind made the day's ATIS.
  One more than three hours old is left out, and the sim's weather is used.
- **Whisper caught in a loop is caught:** "Tabriz Ground, Tabriz Ground, ..." seven times, from half a second of
  speech, went to ATC as a call. A word or a few said over and over is heard again without the airport's names, and
  dropped if it's still a loop ("squawk two two two two" is still a call).
- **The apron answers on the way in:** at an airport with an apron frequency of its own (Samara Apron 118.8 beside
  Samara Ground 119.0), the apron was only there for the departure; called off the runway for a gate, nobody
  answered. It says "contact Samara Ground 119.0" now, and ground's taxi goes to the gate asked for.
- **Restarting a flight no longer hangs at "Loading Whisper":** with the graphics card failing Whisper (a CUDA library
  that wouldn't load), the restart tried the card again and never got past loading; only closing the app and waiting
  got it going. Once the card has failed, the rest of that run goes straight to the CPU (restart the app to try the
  card again). A card that doesn't answer within 90 seconds is left for the CPU too, and a restarted flight reuses
  the Whisper already loaded instead of loading it again.
- **ATC's voice stays on the output you chose:** when the microphone was reopened, the sound devices were numbered
  afresh, and ATC kept playing on the old number, which could now be another device. Only an app restart brought it
  back. The output is found again by its name each time.
- **Departure hears a check-in made just before you switch:** "Denver Departure, with you climbing 9,000", said
  while still on the tower's frequency and switched a moment later, went unanswered. There was no radar contact and
  no climb for fourteen minutes, at 9,000 ft under a 10,100 ft minimum. Now the controller you named answers it once
  you're on its frequency.
- **No altitude under the mountains:** a departure or centre controller with you at an altitude below the terrain's
  minimum climbs you above it with the terrain warning, and never says "check altitude" to send you back down to it.
  "Request altitude increase" gets a climb (it was read as a request for the 9,000 ft complained about, and answered
  "unable, terrain").
- **"Request flight level 290" is a request:** it was taken for a check-in at FL290 and went unanswered; "request
  FL290" and "request one seven thousand" are read too.
- **LocalTC's arrivals land on the arrival runways:** at an airport with separate arrival and departure ATIS
  (Denver), its arrivals were given the departure ATIS's runways and landed on 25 every two minutes, with you held
  short of it for a quarter of an hour. And held short of a runway for landing traffic for three minutes, the
  arrivals still to come go round once before their final, so you can go.
- **A runway change on the taxi brings its departure procedure:** cleared on ROCKI7 for 26, then sent to 25 at the
  taxi, ground now says "runway change, runway 26 no longer in use, BAYLR6 departure". In the other ATC languages
  too.
- **Runways that don't exist are never said:** "Am I at the correct runway?" was answered "runway 25L" at Denver,
  which has one 25. A model's reply naming a left, right or centre runway the airport hasn't is turned away, even
  with "Let the model answer beyond the sim's data" on. The copilot no longer takes the destination's runway for the
  one you're holding short of ("negative, runway 25R is in use").
- **"Level at" says the level you're at:** "Level at FL360" was said at FL290, cleared to FL360 and not climbing
  yet.
- **A gate asked for by number and letter:** "request taxi to gate 46B" was heard as gate 46, and Los Angeles gave
  Gate 14 without a word. A gate that isn't there is said so ("gate 46B isn't available") before the one given.
- **No more "contact Montreal Centre 0.0":** the settings page once had a centre name and frequency; saved empty,
  they came back as "" and 0.0, and the first centre after departure was given that frequency (the copilot tuned
  0.000, or nothing). An empty name or a frequency off the airband is the default again, and no controller is ever
  given a frequency outside 118 to 137 MHz.
- **A blink of a pause is no pause:** the Bluebird 757's EFB (an MSFS 2020 aircraft in 2024) pauses the sim for a
  tenth of a second at each touch, and each was "sim paused, sim unpaused" in the radio log with ATC's calls held. A
  pause now counts once it has lasted a second.
- **A microphone Windows renamed is found again:** unplugged and back, "Microphone (K66)" comes back as "Microphone
  (2- K66)", the saved name matched nothing, and every press for the last hour of a flight was "too short for speech".
  It's found under its new name; gone altogether, the system's default input is used until it's back, and each press
  tries again (it used to give up after the first try). A microphone plugged in (or woken by Windows) after the app
  started is found when the flight starts: Windows's list is read again. Every start had stopped with "no input device
  matching 'Microphone (K66)'" while Windows showed the K66 working.
- **No SID unless one is filed:** a plan starting "DCT LOMLO" with no SID was cleared on CWBOY2 (the departure from
  17R that reaches LOMLO). A SID is still swapped for the runway's when the filed one doesn't leave from it.
- **No "cleared to land" onto a taken runway:** one of LocalTC's arrivals inside three miles isn't cleared while another
  is still on its runway (Calgary cleared an A330 and sent it around eight seconds later); it's cleared once it's free.
- **GSX's de-icing question is yours:** "Ice warning: do you request the de-icing treatment?" at the push was answered
  "No" for you (GSX's own choice) at -8 °C. It's read out and waits for your answer, unless you've been de-iced
  already. And once de-iced, "cleared to start engines" comes when the push is done, not as it begins.
- **GSX's invoice isn't read over the radio** ("Latest Invoice? 1: Open in browser, 2: Close").
- **"Stopping the push" only once it's stopped:** asked to stop with the tug still on its way, the ramp said "stopping
  the push" and, in the same breath, that the tug wouldn't stand down (GSX had no way to stop it yet). Now one or the
  other, as GSX takes it.
- **Talk about the APU doesn't start it:** "it doesn't seem it works without the APU, so I'll wait for the startup"
  had the copilot start the APU. It's started when asked ("start the APU", "APU on", "APU please").
- **One crew meal:** a second mention of dinner ("not the crew meals ...") ordered a second tray, and both came.
- **The cabin's announcements keep their voice:** Kokoro slow for a moment (the sim busy with the push) had Piper read
  the rest of the French safety briefing in an English voice. An announcement waits three times as long for its own.
- **The radio log writes the frequency ATC took:** "Tower on 118, Dec. 7, 7, 7, 5" shows as "Tower on 118.775" once
  ATC has taken the readback; "9 decimal 75" as 119.75; and the clearance's level to expect ("Expect 5L, 3300, 23M,
  departure" is "Expect FL330 23 minutes after departure"). The recording keeps what was heard, and a value ATC turned
  down is left as it was.
- **A press with nothing said is no call:** "A, B, D, E, F.", the airport's taxiways read back by Whisper from a press
  with only noise in it, got "say again" from ground. Words that are only the airport's taxiway or runway names are
  dropped.
- **"Expect flight level 150" isn't asked for when it wasn't given:** the clearance said "climb FL060"; the readback
  "climb flight level 060" was taken by the model as the cruise, and delivery said "negative, expect flight level 150".
- **"Hold short R9" ends the taxi route:** the runway written as R9 (and a word Whisper made of "hold short") was read as
  two more taxiways, and ground said "negative".
- **The stand's letter:** Punta Cana's gate 20B was "20M" on the map, the logbook and to ATC: the sim numbers a stand's
  letter the way it numbers its gates (12 is A, so 13 is B), and LocalTC took 13 as M.
- **No asterisks read out:** "*shaken, not stirred*" in the cabin's words was read as "asterisk". A model's markdown
  is taken out of every crew and ATC line, and the voices never say it.
- **The ramp doesn't turn a question into an order:** "We've still got the GPU on. Do you want to push regardless?"
  became "hold off on pushback" in the model's words. A reply that answers the crew's own question, or tells you to
  wait when the script didn't, is said in the script's words. Asked to take the GPU away when GSX's menu has no such
  row, the ramp says GSX takes it away itself when the push starts.
- **"Radar contact" before the SIGMET:** a controller's own call held for your check-in now also waits for its answer
  to it (the model was nine seconds over "radar contact" and the SIGMET went first); 30 seconds at most.
- **A line at the holding point stays a line:** one waiting its turn there (or for its clearance) was gone round after
  two minutes, into it: a 787 drove into the A330 ahead, and two stood on one holding point. Ten minutes now.
- **The airport you left empties:** what LocalTC had on its ground (parked, taxiing, waiting at the holding point) goes
  once you're airborne and 30 miles away. 45 miles past Punta Cana, six were still there.
- **"Break, break" for a go-around:** another flight's readback still to come isn't said in between; the one sent
  around answers.
- **Frequency readbacks heard right:** "tower on 1, 3, 2, 0, 0, 5" (the "point" heard as a zero) is 132.05, and "one
  through two decimal zero five" ("three" heard as "through") is too. Both were "confirm frequency".
- **"Can we go boarding?"** starts the boarding; it went to the cabin crew's model, who said boarding hadn't been
  reported yet.
- **The exit off the runway at Kennedy:** its scenery never says the aircraft is on a runway, so tower only ever said
  "contact ground when clear". The runway's outline counts too now: "vacate right DB, contact Kennedy Ground".
- **An arrival taxiing in doesn't stand nose to nose with you:** it gave way to any aircraft within 90 m of where its
  nose pointed, and waited as long as you stood there (a JetBlue sat 135 m from a flight just pushed). It waits now
  only for an aircraft moving toward it or standing on its way in, three minutes at most, as the departures already did.
- **Arrivals' spoilers come in:** an arrival LocalTC landed and taxied in kept its spoilers up to the gate.
- **Whisper on the graphics card stays on it:** with the graphics card picked in the settings, the CUDA libraries
  were never added, so Whisper failed with "cublas64_12.dll is not found" and went back to the CPU at every start.
- **The sim's own placeholder position isn't a flight:** while the sim reloaded it put the aircraft at 0 N 0 E at
  53,820 ft for a few seconds. LocalTC took that for a flight joined in the cruise ("call Accra Oceanic"), kept its
  level, and after the takeoff from Pisa said "check altitude, maintain FL098" over and over. A start over on the
  ground after a join that never flew also drops what the join took as given.

## [0.5.8] - 2026-11-17

### Added
- **The arrival sequence:** approach tells you where you are in the landing order ("number three for runway 28R"), stretches
  the downwind to the gap behind the one ahead (its wake spacing, and "extend downwind, I'll call your base"), and a direct
  asked for with arrivals stacked ahead waits for the sequence ("unable direct for sequencing, expect it in about four
  minutes"), given unasked once it fits.
- **Side-steps:** on final to a runway with an aircraft stopped on it, a free parallel beside it in visual weather: tower moves
  you across and clears you there; asked for ("request side-step to 28L") on the approach, the same.
- **Landing after a departure:** on final with a departure starting its roll, the landing clearance comes with it ("traffic
  A320 departing ahead"; ICAO "behind the departing ..."), watched: still there on short final, a go-around.
- **Below visual minimums:** a visual approach expected and the weather going under it before the clearance: the
  instrument approach to that runway instead, and said why.
- **Named visual approaches:** the FAA's 49 charted visuals at 34 airports (the River Visual at Washington, Quiet Bridge
  and Tipp Toe at San Francisco ...), given by name in the weather for their landmarks, or asked for by name.
- **The push and the taxi congestion:** ground holds the push for an aircraft taxiing behind you, or at the gate for a while
  when the line at the runway is long, and calls you when it's time; GSX waits armed until then.
- **Say again in other words:** a clearance asked for again is "I say again" and another of its wordings, not the same
  recording.
- **Ride reports:** "any reports of turbulence?" is answered from the real pilot reports around the flight (aviationweather.gov's
  free feed) and your own ("moderate chop at 350", tops, icing), and "request a smoother ride" gets the level with the
  least reported, checked against the terrain; "what's our clearance?" is answered from what you're cleared for.
- **Traffic:** departures wait two minutes behind a heavy (three behind a super), a longer line for the runway while
  you're on the ground, landings with a flare, the nose lowered and spoilers out, takeoffs with a rotation; light
  aircraft heard in the circuit (touch and goes, the option) and on flight following; other pilots heard on COM2 too
  when it's being listened to, and never on clearance delivery.
- **Sights from the cabin:** in the cruise the cabin crew points out a famous landmark by day, or a big city (its lights at
  night), on the side you'll see it.
- **The sim's toolbar panel (VR):** a LocalTC button on the sim's toolbar showing the radio log and the radios inside the
  sim, from the app on this PC (port 47810). Built once with the MSFS 2024 SDK (`tools/build_sim_panel.py`, the sim
  running), then put in the Community folders by the app.
- **The turnaround as a timeline:** twelve milestones from parked to ready for departure, each with its time and the reason for it (the
  passengers and doors, the fuel still to load, the seats, the airline's kind of operation, the airport), what it waits on, and how it
  stands against the plan's off-block time. Too early, the ramp tells you when a service's slot opens and calls it then (ask twice
  and they come anyway); the copilot reminds you when something's late and what it does to the push; the ramp, the cabin and the
  copilot each answer how it's going; the EFB's Airport Ops shows it. Quick Settings → Ground crew: off, times and reminders only, or
  realistic, and an airline profile (full service, low cost, regional, cargo, or from the airline).
- **Cabin incidents** (off unless you turn them on: rare, normal, frequent): a medical event, an unruly passenger, smoke or a smell, a
  security concern, a cabin system fault, or a passenger needing help at the gate, played by the cabin crew. You decide: carry on, get
  assistance, divert or declare, and ATC, Airport Ops and the emergency services follow. When they come depends on the flight (its
  length, the passengers, the weather, how late it is), never in a critical phase, one at a time and an hour apart, and a replay has the
  same ones. Each ends with its outcome recorded.
- **ATC's conditions:** "behind the departing ..., line up and wait behind", "follow the ..." on the taxi (and "slow down" when
  catching it), and each condition records what it needed next.
- **Dynamic routing:** vectors for descent when well above the profile, "reduce to 250 for spacing" behind a slower arrival and
  "resume normal speed" after, a turn for traffic that's still coming after it's been called, the descent held at FL240 when
  arrivals are stacked ahead, and every direct, heading and altitude checked against the route, hazards and terrain.
- **Terrain:** minimum safe altitudes by phase and region, route corridors, a caution in mountains, a descent kept high until the
  way to the arrival is clear of the ground, a vector into rising ground turned to a safe heading, and an altitude below the
  minimum refused.
- **VATSIM/IVAO controller integration:** off by default, so a flight is LocalTC's ATC alone. Turn it on in Quick Settings → ATC, and the ATC tab has the choice
  whether it's flown with Only LocalTC, VATSIM hybrid (+ LocalTC) or IVAO hybrid (+ LocalTC), with the rule explained beside it (Only LocalTC until you pick another). With a network, its controllers around
  the route are looked up each minute from its public data feed. Their sectors are LocalTC's own: a centre works its FIR
  and an approach its approach area, the same outlines LocalTC hands flights between and the Live Map draws (one with
  no outline, up to 60 nm round its airport and never across into the next FIR: Zurich's approach doesn't work
  Milan); delivery,
  ground and tower their own airport (a tower its zone too, never the next field's). The networks' top-down rule is
  kept: a controller works the positions below theirs that nobody's on, in their own airspace, never one above (an
  approach with no tower or ground does all three, a tower with no ground does ground, a centre with nobody below does
  everything, a tower never works an approach). When one works your airspace for the phase you're in, the copilot says
  "VATSIM connection for this airspace, set 121.800 on COM1"; when the one you're on can't work the next phase and
  nobody online can (their ground, at the runway, with no tower, approach or centre), it gives you LocalTC's controller
  and frequency for it. While COM1 is on
  their frequency (or the network's ATIS), LocalTC's controllers and its other traffic stay quiet, nothing is said on
  the radio for you, and your push-to-talk isn't recorded or transcribed: you're talking to a person through the
  network's own client. The copilot carries on with its callouts, checklists and warnings on the intercom; a call it
  would have made on the radio it hands to you. Off their frequency, or once they log off, LocalTC's ATC takes the
  flight on from where it is. The choice can be changed in flight too: it applies at once, nothing restarted.
  On their frequency LocalTC's last level, heading, speed and squawk are theirs: neither LocalTC nor the copilot holds
  you to them, and the flight plan waits. Off it (their "contact unicom" too), the copilot says once which LocalTC
  controller to call: the airspace after the one the network's controller worked, along the flight (released by an
  online FIR, the next FIR, never LocalTC's version of the one you left), and LocalTC carries on from there with the
  plan. LocalTC's own controllers hand you over too, saying only where, by the network's airspace ("contact Roma
  Radar 124.2"); the copilot is the one who says it's VATSIM's or IVAO's, once a controller, after your readback (or
  once you're on their frequency), never over the controller. An online controller that released you isn't
  proposed again (nor any other sector of that airspace: Wien's other radar too) for twenty minutes or until you've
  left it, and a route clipping it again along a border stays with the centre it's with. On an online controller's frequency a few miles before their
  airspace (they asked on the network's chat), you're with them: no "nobody online" from the copilot; that's only for
  a position below the one the flight needs (their ground, at the runway) with nobody above online.
- **The flight's frequencies on the Live Map:** a table at the top, beside the zoom buttons and folded until you open it (as the legend now is too), with every airspace of the flight in the order it's
  flown (the departure's delivery, ground, tower and departure, each FIR along the route, the arrival, tower and ground),
  its frequency, and who works it: LocalTC's controller, or the online network's (marked where it's top-down, working a
  position below its own that nobody's on). It's worked out by the ATC with the rule it flies by, and the row COM1 is on
  is lit.
- **Ground crew:** the turnaround and the push by voice, with no menus. Call them on the ramp frequency, 119.990 at every
  airport (RAMP in the frequency list, or "tune ramp" to the copilot), or on the intercom starting with "ramp". Off by
  default, in Settings → Ground crew.
- **What the ground crew do:** fuel, catering, water, lavatory, cleaning, de-icing, the GPU, the jetway and stairs, several
  in one call ("catering, fuel and a GPU please"), what's still outstanding, and calling one off. They answer GSX's
  questions for you and tell you what it's waiting on (GSX through its own Remote API; without it, the sim's own tug and
  jetway). The push waits for ATC's clearance, the parking brake and the engines, and the cabin crew look after boarding.
  Without a cloud language model they understand set phrases; with one, what you say your own way.
- **Every language gets the full copilot, ground crew and cabin crew:** in German, French, Spanish, Italian, Portuguese,
  Dutch, Polish, Swedish, Russian and Mandarin, numbers said as words ("zehntausend Fuß", "deux cent cinquante"), feet,
  knots and flight levels are understood, and the copilot's common answers (fuel, altitude, speed, heading, time to go)
  come in your language without a language model. The ground crew answer you in it (the push's safety calls stay in
  aviation English), and so do the cabin crew.
- **Your flight on Discord:** an option in Settings, off by default, shows your route, the phase and the frequency you're
  on, with a "Fly on LocalTC" button to localtc.tech.
- **How the cabin crew use the language model:** Fully scripted, Semi, Mostly or Fully LLM, in Settings → Cabin crew.
- **ATC clears you on a SID that leaves from your runway,** read from the airport's procedures in the sim. A SID filed for
  another runway is swapped for the one from your runway going the same way; with none, you're cleared with radar vectors
  to your first fix. The runway is still ATC's choice, or the plan's with `enforce_fpln_runways`.
- **COM2 works:** ATC, the ground crew and the copilot follow the radio selected to transmit on. Click COM1 or COM2 in the radio bar to choose, also on an aircraft whose own selector ignores the sim.
- **Play buttons on the ground crew's calls**, on the radio and on the interphone.
- **Approach clears you from the STAR's end onto the approach:** LocalTC reads each approach's transitions from the sim. Where a STAR ends at a fix the approach goes on from (Denver's LONGZ at KAILE, the ILS 17R's KAILE transition), you're cleared for the approach on the STAR, with no headings. A STAR filed under another revision than the sim's (LONGZ3 and LONGZ4) is still found. Approach says nothing more once it has handed you to tower.
- **Break break:** an urgent call (a go-around, a hold short) comes at once, even straight after ATC's words to you, with "break, break", and your readback of what went before isn't waited for.
- **Join a flight in progress:** start LocalTC (or restart it) in the air, or taxiing in, and press New Flight with your filed plan. The flight carries on from where it is: the clearance, takeoff and SID count as given, your squawk as assigned, your level as cleared. ATC works out who you should be talking to (departure, the centre for where you are, approach, tower) and tells you, and your first call there is the check-in. With the copilot on the radio, it tunes and checks in for you. No "off blocks, 40 minutes late" in the cruise.
- **A new Getting Started:** a guide in sections, each a short tutorial. Quick start, your first flight call by call from gate to gate, talking on the radio, the copilot, the cabin and ground crews, joining a flight under way, a tour of the app, voices and models, the phone and tracker, troubleshooting, and reporting a problem. It opens on the last section you read, in all ten languages (the example radio calls stay in English, like the radio). A joystick push-to-talk shows as "button 0 on controller 0", not its setting.
- **More boarding music:** a different track each flight, and the next one after it ends. "Lobby Time", "Local Forecast - Elevator", "Bossa Antigua", "Smooth Lovin" and "Easy Lemon" join "Airport Lounge" (all Kevin MacLeod, CC BY 3.0).

### Changed
- **ATC runs the live traffic's runways:** the live feed now only says roughly where a real flight is and who it is.
  From about 25 miles out, LocalTC flies each arrival itself to the runway ATC gives it, one of the ATIS's landing
  runways, never the one the real flight used (an Air Transat landed on 06L with only 06R in use). It comes straight
  in, by a base, or round by a downwind from the wrong side, spaced on the final behind the one ahead (or you), with a
  turn round when it's too close or too high. Tower clears it to land on that runway. A runway still taken sends it
  around, then round for another approach. Departures taxi to ATC's departure runway, wait for an arrival close in,
  and fly to the real flight's track after takeoff before following it again.
- **Quick Settings comes in sections** (Voice & radio, ATC, Crew, Traffic, AI & models) with a box to find a setting. The switches beside the radio box say what they do, "ATC voice" and "Copilot radio", each with a light, and the X beside the typing box is gone.
- **Many more real arrivals:** 75 real aircraft to start with, not 40 (up to 120 with frames to spare, fewer if the sim
  struggles), seen out to 60 nm. Arrivals, departures and the gates each get a share, so at a busy airport the aircraft
  on the ground no longer take every place, and light aircraft no longer count as arrivals.
- **The traffic manages itself:** how many real aircraft follows the sim's frame rate, and which follows where you are
  (at an airport, climbing out or coming in, or in the cruise).
- **Traffic is lighter on the frame rate:** real aircraft on the ground are shown within 8 nm of you, up to 12 made-up
  ones on the ramps by default, no more than three of one model on a GA ramp, and six real departures taxiing at once.
- **Static aircraft (Quick Settings → Traffic)** are Auto (was Realistic), Fixed or None, with an "Up to" limit of their
  own.
- **The Live Map draws the airports around you with or without a flight plan,** not only the plan's origin and
  destination.
- **ATC understands more of your own words, with a small local model too:** "good to go" at the runway, "can we go" at
  the gate, "off the runway, where do you want us". A question about traffic gets an answer, and the destination's tower
  frequency asked for in the cruise is told.
- **ATC in an emergency acts on your intentions:** "we need to land at the nearest airport" gets vectors instead of "say intentions" again, souls and fuel already given aren't asked for, a mayday on the old frequency is answered there, and an engine failure or "immediate landing" counts as an emergency.
- **The language model is kept from more wrong replies:** "clearance granted" for a clearance on request, "continue as
  filed" at the gate, "unable" to a call that asked nothing, made-up traffic, emergency details left out. The crew's
  refusals and facts ("Parking brake first") are always said as written.
- **The copilot** turns the seatbelt sign off at the gate, takes "yes, please ask for it" as a yes, and says it doesn't
  know instead of "say again". Its language model is on Fully LLM by default, and its Polish voice is Piper's (the voice
  library's was hard to make out; the pack downloads the first time it's needed).
- **The cabin crew's language model is a cloud one only:** without a cloud model they use the script's words. Safety
  announcements are never reworded.
- **Speech recognition hears the crew's words in your language** ("checklist" was heard as "Cake list", "Klappen" as
  "Captain"), and numbers as they're written ("10.000", "10 000", "CAP270").
- **Talking to ATC with the copilot in another language:** the radio is heard by the English speech model ("Frontier 603"
  was "Frontier 600 and 3"), and your own language on the radio gets "ATC only works in English" from the copilot
  instead of ATC's "say again".
- **The ATC voice and Copilot radio switches look like the checkboxes they are.** The copilot's language model is on Fully LLM by default.
- **The cabin crew:** each crew member has many more wordings of their own, and lines for the moment: night or morning, a delay, a full or a half-empty cabin, rain, snow, heat or cold, a short or a long flight, a bumpy one. The boarding announcement waits until half the passengers are on. Their words to you on the interphone are to you, not the passengers. They know what they just asked you, and they can't name another airline or say "good morning" in the evening. A second GSX boarding with the real passenger count is the one they announce. "We're up at flight level 380" waits until you are. "Sunny" is never said in the dark.
- **ATC's long lines start sooner:** a long transmission is played a sentence at a time, the first as soon as it's made. A clearance took 16 seconds from your call to its first word.

### Fixed
- **The real ATIS read as published:** Europe's spelled-out wind ("WIND TDZ 040/5KT VRB BTN 010 AND 080") is the
  ATIS's wind, not the METAR's "calm"; CAVOK and the METAR's clouds are said; a "notice for pilots" and "when ready
  contact ... ramp" are put back together across datalink's line ends and read out.
- **The arrival for the runway in use:** a filed STAR that doesn't go to the runway landing on (the sim's navdata) is
  swapped for the one that does from the same place, or none and vectors; no vectors before the flight is on it.
- **Vectors:** the base turn is towards the final from the side the aircraft is really on; vectored off the STAR, the
  level cleared stays (no unsaid 11,100); altitudes in round numbers (2,000, not 2,100); no hold once vectored; hold
  updates and the landing number said less often, the number only when it gets better.
- **Directs:** never the same fix twice, never onto the STAR, only when they save 15 miles or more.
- **Tower:** a go-around of the traffic to line up behind lets the takeoff clearance come; a conditional line-up no
  longer sends LocalTC's arrival around.
- **The copilot:** off the radio at the start of every flight; switched on after a handoff, it changes frequency and
  calls; never sets the altimeter by itself; "Altitude!" three times at most; no "off the taxi route" on the runway;
  its calls written as numbers in the radio log.
- **ICAO clearances** without the FAA's "expect FL390 ... minutes after departure"; the model's words must keep
  "cleared to" the destination, and no "no problem" or "looking good".
- **Speech:** "Inflammation" is information, "mic" Mike, "Bravo Tango" taxiway BT where the airport has it; a long call
  heard as a few words is heard again with a shorter prompt.
- **The app** opens without the last flight's plan once that flight has parked.
- **Other flights on the radio:** told to climb or descend from where they really are (their flight level, not their
  true altitude: one at FL410 was told "climb to FL390"); they always ask for their clearance, push and taxi first;
  callsigns with letters in their number said as the airline ("Ryanair 9SY", "Turkish 1YH", "Nas Express 660",
  "El Al", "Air India", "Sky Dubai"); none in a controller's voice; no controller handing one to itself.
- **Traffic calls** in good time (from 8 miles), one a minute at most, and the same aircraft never called twice.
- **"Start your descent now"** no sooner than two minutes after the descent was given; no mountain caution on a
  cleared approach or where the minimum is low.
- **Gates for the biggest aircraft:** where the scenery lists no gate big enough (Dubai's say 32 m for an A380), its
  biggest gates take it, in the gate list and when asked for; "taxi to Gate A3", not "stand Gate A3".
- **GSX:** its parking page (asked for the jetway before it has you parked) is put away with a word, never read out;
  its handler matched by any of the airline's names and codes.
- **The cabin** starts boarding early without talk of being ahead of the plan.
- **LocalTC's traffic** settles onto the runway at touchdown instead of dropping, and the sim is told how fast each
  one is turning as it taxies.
- **SID, STAR and fix names heard through speech recognition:** a name read back right but written as the word it sounds
  like is taken as the flight's own: "direct Diamond" (DYAMD), "Lobster" (LBSTA), "loss at" (LOZIT), "Itloaf" (ITLOV),
  "the Ocean 5 arrival" (OOSHN5), "the Angel for arrival" (ANJLL4, its number heard as a word), "Holt's niner" (HOLTZ9),
  Europe's said as their whole fix with their letter ("Lazet one alpha" LAZE1A, "Vuteb three echo" VUTE3E). Only where
  it sounds clearly more like that name than any other of the flight's, so a wrong fix or procedure said clearly is still
  caught. Found by LocalTC's voices reading correct readbacks in ten accents to Whisper: 209 of 324 were taken as right
  before, 302 now (297 of another 324 not tuned on). The flight's names in Whisper's prompt were tried and left out:
  long readbacks came back cut short (11 of 30 clearances).
- **Accents on the radio:** "direct" heard as "Dehect", "Dishect", "They hacked" or "Directs"; "hold at" as "hold a",
  "hold it", "holt at" or "older"; "flight level 1 under" (one hundred), "1 to 0" (one two zero), "12-Z-Hoe" (a
  "tsero"); "Esquark", "Isquark" and "is squawk"; "fly, level"; "then as filed" heard "Dennis filed"; "climb under
  maintain"; "5350 in 10" (five thousand, three five zero in ten); "hold at" heard "halter".
- **The live map** no longer piles labels on one another: where an airport's code, a centre's name, a fix or a badge
  would cover another, the less important is hidden until you zoom in (your controllers, your route and its centres
  first), and they're kept further apart zoomed far out.
- **The app's tabs** stretch across the window, wider as it widens.
- **The copilot in your language** says its everyday lines in it with no language model, in all nine: leaving
  something alone, "already" (gear, flaps, lights, the seatbelt sign, the autopilot, the APU, the parking brake,
  the transponder, the autobrake), why it won't ("negative, we're on the ground", "not below 1,000 feet"), what it
  asks first (the autopilot off low, an emergency squawk, a level that isn't the clearance, "did you say ..."), the
  radio calls it offers to make or leaves to you, where we are ("about 20 miles north-northeast of ...") and the
  runway's headwind and crosswind. They were English before, or the language model's translation. A copilot with a
  personality no longer puts its English "um"s into another language.
- **The cabin crew's own calls** to the flight deck (boarding complete, cabin secure for takeoff and landing, running
  late, the service, everyone off) are in your language when you talk with them in one, as their answers already were.
- **The cabin's announcements in your language too:** with the copilot in another language, each announcement is made
  in the airline's own languages first, then in yours, then in English (Lufthansa with a Polish captain: German,
  Polish, English; Delta with a German one: English, German). An order to the crew ("doors to automatic") is still
  given once, in the airline's first.
- **Every announcement in every language:** the night departure, the exit rows, the rest of the safety briefing (flight
  mode, laptops, no smoking), the seatbelt sign off again, the service paused for turbulence and the word about the
  aircraft were only ever made in English. They're in all ten now, and the US doors call and the plain "seatbelt sign
  off" use each language's own.
- **The cabin crew talk to you in your language, all of it:** a problem on board (a medical case, a disruptive
  passenger, smoke, a security concern, the lavatories, help at the gate) is reported in it with its question, how
  it's going, what happens with your decision and when it's sorted. Your answer is understood in it too ("weiterfliegen",
  "wir weichen aus", "Notfall erklären", "объявляем бедствие", "备降"). The boarding and turnaround timing, and what
  they thought of the landing, are in it too. A call with any piece not translated is made whole in English, never
  half in each.
- **"Noch etwa twenty-two Minuten":** a number the crew told you in another language was English words. Digits now.
- **Said by a man or a woman:** the copilot's and the cabin crew's lines in Polish, Russian, French, Spanish, Italian,
  Portuguese and German take the speaker's forms ("Zrozumiałam" from a woman, "Понял" from a man): the cabin's Polish
  and Russian answers were a woman's whoever was on.
- **Your language on the radio is told again:** with the copilot in another language, a radio call in that language
  is heard as it was said and you're told ATC works in English. The check that tells the language never ran (it
  called a step that wasn't there), so every call was heard as English of a sort and only got "say again". Only
  a language it's sure of (0.95) counts: English read back in a French accent measured 0.90 French, and is heard
  as English; French, Spanish, Italian, Portuguese and Mandarin said on the radio measured 0.99 and up.
- **A word Whisper writes a letter or two off** is read as the copilot's, ramp's or cabin's word it is ("Inserici il
  pilota automatico", "Connecta", "Spenni il segnale cinture", "Fahrwerk einfachen", "Schöckliste fertig",
  "Toilitten", "lavavos", "Lampa boardink"), where it's clearly that word and no other. The copilot asks a reading
  like that back ("Did you say autopilot on?") and never just does it. Found by the copilot's and the crew's voices
  saying 72 things in each language to Whisper base: 315 of 720 read before, 384 now on the same recordings.
- **The ramp asks again rather than order a service** when a word beside it can't be read: a misheard "abbrechen" or
  "abklemmen" ("Rampe, Catering, Applichen") had the catering asked for instead of cancelled. More of the ramp's
  words: German "abklemmen" and "bitte schön", Dutch "boarden" and "koppel de GPU af", Russian "посадку", Swedish
  "tabort", "60%".
- **Numbers in Polish and Russian** agree with their noun ("22 minuty", "5 minut", Russian's "21 минута"), the
  minutes in the cabin's calls too.
- **Readbacks heard oddly but said right:** every readback ATC asks for, said right and written the ways speech
  recognition writes it (tens of thousands of variations), is now taken as right. Among them: "climbing to 8,000",
  "descending to 6,000", "descending 6,500" for the altitude you were given, "climbing and maintaining",
  "squawking 4636", "210 knot", "lining up and waiting", "runway 1, 5", "flight level 6, 0", "1 4,500", "are nav",
  "squad 4521", "hitting 270", and "expect 14,010 minutes" for the level and the 10 minutes run together. A frequency
  followed by the callsign after a full stop ("134 decimal 05. 2LT") is no longer one number. "Juliett" spelled with
  two t's no longer breaks the taxi route, the callsign after the last taxiway ("via Echo 7, 2LT") no longer runs into
  it, and "runway 17, 2LT" is no longer read as N172LT. With the MONTN2 departure filed, "climb and maintain 2,000" is
  no longer heard as "climb and MONTN2,000" (ATC's own words are never a procedure or a fix).
- **A flight that turns back:** the centres no longer give "direct" to fixes the flight has already flown (an
  autopilot lost over the Atlantic brought "direct EBMOS" and "direct MOBUB", the route's first fixes), and a flight
  30 miles off its route in the cruise with nothing given to explain it is asked for its intentions.
- **The push that never came:** once the push is called, GSX's "attach pushback tug?" is answered yes (it was
  answered no, as while boarding, and the aircraft sat at the gate until the pilot pushed in GSX by hand); GSX's
  questions and the crew's answers are in the log.
- **The taxi after the push:** with a pushback to come, the copilot asks for taxi once pushed, not as soon as the
  push is approved; and with GSX doing the push it no longer says the parking brake's still set (GSX wants it set
  until the tug's on, and the ramp says when).
- **The cabin's announcements, spread out again:** the exit rows on their own, a while after the welcome; the
  safety demonstration once the aircraft really moves (GSX's push called isn't moving) and a while after that.
- **Moved at the gate:** GSX moving the aircraft in jumps isn't the taxi ("watch the speed, 234 knots" at the
  stand), and a U-turn onto the runway at 30 knots isn't a takeoff roll, nor the copilot's "wrong runway".
- **Fuel a long way out:** the projection to landing allows for the burn falling as the fuel goes; an A350 ten
  hours from Dubai was told it would land with nothing.
- **The airline's logo** has no white card behind it.
- **No instruction before the check-in:** departure and the centres give the next climb only once you've called them
  (one gave "climb and maintain 11,000" the moment you tuned in); a flight quiet on a centre's frequency is called by
  it after 45 seconds, as departure and approach already did. That also stops a flight being kept at 17,000 with no
  further climb: it's handed on to the centre.
- **The STAR flown as filed:** approach no longer vectors you off a STAR that still has fixes to fly (San Juan's BEANO3
  was read from its second fix, so the flight looked 36 miles off it); a flight on its way to the STAR's first fix is
  on it.
- **Procedure names heard in pieces:** "F falls three" is FOLZZ3, "FOL ZZ 3" too, "this NAPR 2" SNAPR2, and "beano
  three" BEANO3, for the flight's own SID and STAR; a runway said "2, 6, left" is 26L, and "Poppa" is Papa.
  "Request taxiways" after landing is the taxi in, not a question.
- **The push held, and why:** a push held for the line at the runway says how many are in it and for which runway,
  and comes as soon as the line's shorter, not at the time first said.
- **Weather on the route:** a convective SIGMET is told within 150 miles of it ("about 840 miles ahead" was said),
  once for the deviations it brings, not again for the next SIGMET along the same way, and the "advise when able
  direct" reminder comes once.
- **The good engine start:** with the engines running, the ground crew put GSX's "good engine start" in themselves;
  GSX's "Interrupt pushback?" page you open isn't closed on you any more (it was, every few seconds), and the crew
  stop opening GSX's menu for it when GSX only shows that page.
- **Your arrival gate stays at the arrival:** the gate picked for the destination is no longer sent to GSX at the
  departure gate ("we've got you at B5, not C9"), and the live map says "the gate you asked for" until ground gives
  it.
- **Your traffic asks first:** LocalTC's departures wait for their pushback call when the frequency's busy, rather
  than pushing without a word.
- **Flights over the ocean:** a flight in the cruise that drops out of the live feed (few receivers at sea) carries on
  along its track for up to 15 minutes, not gone on the spot.
- **The cabin's announcements spread out:** the welcome a minute after the doors, the safety demonstration well after
  it with the push or the taxi, not five announcements in two minutes. The purser keeps their own voice in the
  second language (Swiss's German was in another person's voice).
- **The ATIS out of range:** tuned too far away to hear it, LocalTC says how far it is and how far it reaches.
- **San Juan's voices:** more Caribbean voices, so its four stations aren't two of the same.
- **V1 and rotate the same speed:** the copilot says "Rotate" alone.
- **Arriving where there's no tower:** approach no longer sends you around "not cleared to land" at a field with no
  tower. Once you're established it gives the wind and sends you to the field's radio where it has one ("contact Tarama
  Radio 118.6"), else to the advisory frequency, and a landing clearance asked for gets the same, not "unable". The
  approach is cleared there too, and the visual's "below minimums" is judged by the field's weather, not a cloud
  you fly through.
- **Approach's descent on the vectors:** no longer held high by a long way round for the sequence (San Juan kept a
  flight at 11,000 thirty miles out), and a flight under its altitude on the way in is cleared lower where the ground
  allows, not told twice to check its altitude and climb back.
- **Traffic in your way:** a real flight from the live feed flying on top of you (JetBlue on San Juan's final, a tenth
  of a mile off, level) is sent around if it's behind you on your final, else taken away; LocalTC's own arrivals
  taxiing in hold short of the runway you're cleared onto (one crossed O'Hare's 27L in front of a takeoff).
- **Boarding when you ask:** the captain's call starts it, ahead of the turnaround's plan or not (it was refused twice
  first), and the cabin says if it's early and why; "a boarding starter" and "deep boarding" are heard as what was
  meant. Speeding up boarding through the cabin no longer gets the ramp answering too.
- **The flight loading:** the cabin no longer says everyone's on board, nor the copilot asks for the before start
  checklist, a second in, when the sim's first reading shows every light on; the beacon has to stay on.
- **The copilot** doesn't set and call out the altitude it already set at the clearance again after takeoff.
- **A frequency read back with a digit said twice** ("120.555" for 120.55, speech-to-text's) is taken as said.
- **Accents:** San Juan and the Spanish Caribbean (Puerto Rico, the Dominican Republic, Cuba) have a Caribbean
  accent, not American, and Thailand a Thai one of its own.
- **Boarding music:** "Local Forecast - Elevator" is gone; it was lift music.
- **The copilot flies VFR as VFR:** no more "IFR to Montreal, ready to copy" on a VFR flight. It asks ground for the taxi
  the VFR way ("VFR to Lachute, westbound, ready to taxi, with information Foxtrot", "VFR local", "closed traffic") once
  the engine's running, says which way at the hold short line, asks for a VFR clearance only out of Class B or a control
  zone, calls tower inbound from about ten miles with its position and altitude (nobody hands a VFR flight back to tower),
  and reports the downwind in the pattern.
- **"Contact tower when established"** is done on the localiser, not straight after the readback 30 miles out.
- **Back with a controller left earlier** (Boston sending the flight back to New York), the copilot checks in again; it
  stayed silent, and the call it meant to make was still waiting six hours later.
- **The ATIS when the real one is out of date:** LocalTC's own from the METAR keeps the runways the airport was using
  (Zurich landing 14 and departing 28) where the wind still allows them; it had one runway for everything.
- **An APU reading stuck at 100%** all through the cruise (the iniBuilds A330's) is no longer taken for a running APU at
  the gate: the copilot starts it and says it can't read it.
- **Boarding asked for early** gets the turnaround's reason from the cabin ("boarding's slot opens about 22:40"), and
  asked again it starts; it got "the ramp can't do that now".
- **Closed runways on the live map:** the ones the ATIS closes are drawn crossed out on the airport and red on the
  overview, as a NOTAM's are.
- **"Foxtruck"** is heard as Foxtrot, and the airport cache no longer fails with "Access is denied" when an airport is
  written twice at once.
- **VFR, as pilots actually say it:** "we'd like to pick up a departure to the west" at the ramp is the taxi request (it got
  "unable"), "request VFR departure" and "we'd like to do some touch and goes" too; flight following asked for on the
  ground gets a code and departure's frequency (it got "roger"); "request frequency change" and "leave the zone to the
  west" are approved; a zone transition gets "transition approved, report leaving the zone" (it was taken for an
  inbound call); "request straight in" gets the straight-in; "abeam the numbers" and "staying in the circuit" are
  understood.
- **A VFR plan asks for little:** the rules first, and with VFR no cruise, route or alternate, and the destination may be
  blank for a local flight (back where it left); the copilot calls it "a local VFR flight", not "Montreal to Montreal".
- **Taxi out:** ground now clears you across a runway on your route at airports whose data has few hold lines, answers "request
  to cross" even when the runway number comes out wrong, and sends you to tower when you get there.
- **The descent left undone:** past the top of descent and still level, the copilot says so and keeps saying so, and ATC tells you to
  start down and then asks your intentions. A flight still up at cruise isn't sent to a hold thousands of feet below it. Over the
  ocean toward a destination with no FIR in the data, its own centre takes you, in its own phraseology and named "Control" outside North America.
- **Live Map NOTAMs:** "TWY N CLSD BTN TWY Z AND TWY M2" closes that stretch, not all of N and Z, so a whole airport's taxiways no
  longer go red. A closure only for some aircraft is left out.
- **Headwind A330neo:** the parking brake is read from the aircraft, so the ramp no longer says to set one that's set; "standard" pulls
  both baro knobs instead of leaving QNH 1013.
- **Speed up boarding** said to the cabin crew goes to the ramp and GSX.
- **The copilot leaves the transponder's mode to you** (no TA/RA at takeoff, nor in a checklist): it only sets the code.
- **The cabin crew member you pick keeps their name;** their accent follows the airline. On Auto the name does too.
- **The radio log** shows an announcement in a few words ("Safety briefing", the whole text on hover) and once, however many languages
  it's said in. The voice still says all of it.
- **Voices start sooner:** long radio lines are made and played a phrase at a time, and the copilot's fixed callouts are made ahead.
- The flight details row goes away while the flight status with the bar is showing. Visibility is said in metres outside North
  America, the ATIS says all of a runway list and "short", and TAP's boarding welcome no longer says good morning at night.
- **The newer GSX, and the older one still:** with an updated GSX the gate ground gives you becomes GSX's stand on the taxi in,
  matched to GSX's own name for it, and "speed up boarding" or deboarding really does: the passengers go as densely as GSX
  allows, and its setting is put back when they're done. An older GSX works as before.
- **The descent in Europe, as Europe does it** (from lorenzobusy-art): "when ready descend FL110, cleared TINI9W arrival"
  ahead of the top of descent, so you start down at your own (not "descend via" alone, the FAA's); "continue descent
  3,000 feet" from the next controller, read back like any altitude; and the approach clearance with the altitude to
  join the final at, never above what the STAR already gave ("descend 3,000 feet, cleared ILS Y runway 35 approach,
  contact Linate Tower 118.1 when established"). Where an arrival ends is its lowest published restriction from the
  sim's navdata, not the plan's predicted level at its last fix.
- **Smaller ATC fixes** (from lorenzobusy-art): an arrival said again is an arrival ("I say again, via the TINI9W
  arrival", not "departure"); a level reported to radar is answered; on a frequency shared by a clearance and a tower
  (Malpensa's 120.9) the tower answers in the air; a "direct" only to a fix that exists ("direct knob" is NOBKE).
- **An emergency can be cancelled** (from lorenzobusy-art): "cancel the emergency", "cancel mayday" gets "roger, emergency
  cancelled", and the copilot drops it too, instead of taking the words for another emergency.
- **Taxi routes said as a controller says them** (from lorenzobusy-art): "G1, G2, G3" is "G"; a link on its own stays
  ("C3, C, C1").
- **QNH up in the flight levels:** the shipped settings put the transition at 18,000 ft everywhere, so outside North
  America approach gave the QNH at FL165 and the copilot called 9,000 ft "FL090". Each country's own transition now.
- **An answer after you've switched:** a controller's reply still to come when you tune the next one isn't heard.
- **"K and a H three"** read back is K and H3, not a taxiway A.
- **More voices in continental Europe:** eleven men's and seven women's voices instead of four each, so the purser,
  ground and the other crews no longer share one. When a region's voices run out, a controller shares with another
  flight's pilot, never with the crew or another controller.
- **The cabin's announcements carry on while ATC talks;** only their calls to the flight deck wait.
- **The descent announcement waits for the descent:** a dip of a few seconds in the climb isn't it, and the copilot
  checks in "climbing" or "descending" by the last half minute, not the vertical speed of the moment.
- **"Descent and approach checklist please"** runs the checklist (the "approach" in it was taken for a radio call), "yeah,
  we can do it" at the end of a muddled answer is a yes, and the answer to a checklist line ("Cabin, ready") is the
  copilot's, not the purser's.
- **The Synaptic A220's checklists** say the altimeter and flap setting where they had "()".
- **The copilot no longer says "set" for an altitude it couldn't set** ("initial FL090 set. I couldn't set 9,000").
- **Deboarding** starts when asked for in more words ("get the deboarding started", Whisper's "deborings"), and "start
  boarding" at the gate after the flight is the deboarding.
- **The ground crew answer a call once** ("catering and water" got two replies) and say "open the forward service door"
  instead of GSX's "open Forward Service".
- **Waiting for the parking brake:** a jetway, stairs or push asked for before it's set comes once it is, the way you
  asked for it. The FSLabs' own brake is read, and where a brake can't be read at all, "it's set" is taken at your word.
- **"Request jetway disconnection"** takes the jetway away instead of asking for it.
- **GSX services called twice:** one GSX has taken is no longer called again or reported as not responding, and one it
  didn't take is called once more (not the jetway, stairs or push, where a second call would undo them). When GSX stops
  at its first menu page, the crew pick the row themselves.
- **The push with GSX:** "Pushback complete" isn't called until the aircraft has moved, nor "Disconnecting" while GSX waits on which way to go. The crew tell GSX the way ground cleared, unless you said another. GSX's "Interrupt pushback?" page is closed instead of read out, and a question that comes and goes is read once. "Until left" is heard as "tail left".
- **The ground crew's answers:** several services asked for at once get one answer, cleaners come once the passengers are
  off, the handler is your airline's where GSX lists it, and "which stand are we on?" gets GSX's answer or "I can't see
  it", never a made-up gate.
- **Cabin crew:** "can we get boarding started?" starts it, the welcome waits until people are walking on, the passenger
  count is GSX's (else the plan's), an A321 is called an A321, and a delay is announced at 15 minutes, not after the push.
- **Taxi readbacks:** a taxiway named by a number alone ("via C, B, A, 3, 5" at LaGuardia) and a callsign with a letter in its number ("Emirates 98P") no longer make a correct readback "negative", for you or the copilot.
- **What you say, written properly:** "119. Decimal 7" is 119.7, "climate" and "crime and maintain" are climb, "via Tango, Charlie" is "via T, C", "gate Delta 1" is "gate D1", "Tower 118, 3" is 118.3, "via A. A3 Bravo" is "via A, A3, B", and "RNAV to JETTI" heard in pieces is written as that. While a takeoff or landing clearance is owed, "clear" with a garbled word after it counts, and the speech recogniser expects the words owed.
- **ATC:** the tower waits up to 30 seconds for your call before the landing order; the rest of another flight's exchange
  isn't shown once you've tuned away; a model's "Charlie, Bravo, three" for "C, B, 3" is accepted.
- **The ATIS no longer invents mist:** a METAR's 9999 was read as "visibility 9 kilometres, mist" outside the US. It's now 10 km or more, and the weather read out from a METAR is only what the METAR says. Where one runway does both, an ICAO ATIS says "arrival and departure runway 04" instead of "runway in use 04".
- **Traffic:** an aircraft with its gear up on the way down is told again until it's out, and an arrival taken over on
  its rollout no longer swings round and slides off the runway.
- **The Daylight theme:** the typing box, buttons, hover colours, errors, the radio log's names and the map's panels are
  readable.
- **Right Alt works as a key.** COM2 stays in the radio bar on a narrow window, the off-block time isn't lost while the sim
  loads, and the plan's on-block time takes over once you've left the gate.
- **The release notes in another language** stay in English as written, instead of words being cut up.
- **A translation is no longer thrown away** over how it writes a number ("29,92", "une heure").
- **The ground crew read an add-on's own parking brake:** on the FSLabs the sim's own brake variable never shows it set, so the crew kept asking for a brake that was on. They now see it as the copilot does. Where an aircraft's brake can't be read at all, "it's set" is taken at your word.
- **A push asked for before the brake is set comes once it is**, with the way you asked for, as the jetway and stairs already did. "Can we get a pushback? Tail left please" is one call, not two.
- **"Request jetway disconnection" takes the jetway away** instead of asking for it, and doesn't need the brake. A typed "parking break" is read as the brake.
- **A service GSX has taken isn't reported as not responding:** GSX's own variables show it requested long before its Remote API does, so the crew no longer call it twice or say nothing's happened.
- **A language model can't change what the crew's refusals and facts say:** "Parking brake first" became "Parking brake set", and "the jetway isn't running" became "Jetway's down". Those lines are now said as written. No GPU announcement just because it was already on when the app connected.
- **No more than three of one model on an airport's GA ramps**, where a ramp could fill up with whichever one or two models were picked first.
- **The Live Map draws the airports around you, with a flight plan or without one:** taxiways, runways and gates were only drawn for a plan's origin and destination, so with no plan the map showed none of it.
- **Jetway and stairs when GSX stalls:** GSX can accept a call and stop at the first page of its menu. The crew now pick the row themselves, and no longer close the menu under it or say nothing's happened too soon.
- **The copilot takes "yes, please ask for it"** as the yes to its offer to ask ATC.
- **ATC understands more of a pilot's own words, with a small local model too:** "good to go" at the runway, "can we go" at the gate, "off the runway, where do you want us". A question about traffic gets an answer, and the destination's tower frequency asked for in the cruise is told, not a handoff to the airport you left.
- **A SID that leaves from the runway you're given:** ATC reads the airport's departure procedures from the sim. A SID filed for another runway is swapped for the one from your runway going the same way, or, with none, you're cleared with radar vectors to your first fix. Birmingham's UNGA1M off runway 15 can't happen any more. The runway itself is still ATC's choice, or the plan's with `enforce_fpln_runways`.
- **Right Alt works as a key:** Windows reports it under another name, so it did nothing.
- **Ground crew:** several services asked for at once get one answer. A model can't say a jetway is clear while it's still on the door. Cleaners asked for with passengers aboard come once they're off. The handler is your airline's if GSX lists it, else GSX's choice, else the first. On a GSX version that can be told, it's told the gate ATC gave.
- **Cabin crew:** "can we get boarding started?" starts it. The welcome waits until people are walking on (the music doesn't). The passenger count is GSX's, else the plan's. An A321 is called an A321. The passengers hear about a delay at 15 minutes, not 10, and not once you've pushed.
- **ATC:** the tower waits up to 30 seconds for your call before giving the landing order. The rest of another flight's exchange isn't shown once you've tuned away. A model's "Charlie, Bravo, three" for "C, B, 3" is accepted, and a correction keeps its "negative". An ATIS no longer calls a METAR "1151 min old" when the sim's clock is set earlier than the real one.
- **The copilot** turns the seatbelt sign off at the gate, and says it doesn't have the answer to a plain question instead of "say again".
- **COM2 stays in the radio bar on a narrow window,** and the off-block time isn't lost to a moment of speed while the sim loads. The plan's on-block time (IBT) takes over from it once you've left the gate.
- **Traffic's gear:** the sim's own reading of each aircraft's gear is checked, and one on the ground or on the way down with its gear up is told again until it's out.
- **Traffic turning off the runway:** an arrival LocalTC takes over on its rollout no longer swings round and slides sideways off the runway at the moment it's given its way to a stand.
- **The runway exit tower gives is one you can make:** chosen by how fast you're rolling, a high-speed exit by the speed it's built for. Denver's M4 is no longer passed over for M2.
- **The traffic gets the calls you get:** tower sends an arrival to ground as it slows on the runway, and a departure to departure once it's up.
- **Traffic no longer waits forever for you at your gate:** one taxiing out stopped for a parked aircraft beside its way and held up the line behind it. It waits only for you on its way, and three minutes at most for you standing still.
- **A hold short not read back:** tower asks "read back hold short instructions" instead of "how do you read?".
- **The ground crew on the push:** "Tug connected, release parking brake" waits until GSX has the nose wheel up. Let go too early, and you're told to set the brake and release it again. They ask "Confirm good engine start?" and tell GSX on your "yes", even with the engines already running, and "Disconnecting" comes as the tug lets go.
- **The copilot:** no "Engine failure, below V1" on the landing rollout. The seatbelt sign goes off at the gate once the engines are off, not at a stop on the taxiway. No "flaps up" call right after doing what you asked. No "late off block" again after the push, and the altimeter comes out of STD on the way down on the A320neo.
- **Your microphone back after it drops out:** reconnected under a new number by Windows, it's found again, and if it stays silent the same microphone is tried another way.
- **Your aircraft on the Live Map:** the sim's menu position (0 N, 90 E) no longer starts the path, so your aircraft is drawn where it is, not a world away.
- **No more crash when the microphone drops out:** reopening it restarted the audio system while a voice was playing, and the app vanished. It now waits for the voices to finish, and reopens the microphone without the restart if they don't.
- **A first call is a check-in:** "Budapest Departure, Airbus November Golf Alpha, good day" went unanswered, so departure never handed the flight on, and it was left on Budapest's frequencies all the way to Germany. A controller you've left behind now sends you on to the one working you, never back.
- **The runway from your clearance is kept** while the ATIS still has it in use; when it's no longer in use, ground says "runway change". Ground prefers named taxiways, so a route through unnamed apron lanes no longer comes out as just "taxi to the runway".
- **One push, not seven:** a reading of 0.7 knots after the push no longer flips the phase between parked and pushback.
- **The cabin crew and ground crew:** Jamie waits while you're on the radio, and leaves a breath between announcements. "Can you start our boarding?" starts it. "Disengage the jetway" takes it away. A push request always gets an answer. The cabin crew talk about the off-block time; the copilot no longer says it too.
- **The real ATIS, not the sim's first:** with the real ATIS chosen, LocalTC waits up to two minutes for it instead of reading the sim's weather in the meantime. "Direct Fonz" is heard as FAWNS.
- **A hold that lasts:** "hold at HIGGZ, number 6, delay 10 minutes" was followed 24 seconds later by "cleared out of the hold", and then the same again. Your place in the sequence now moves up no faster than the runway lands aircraft (one every two minutes), and once out of a hold you aren't held again straight away. A new place in the line is "now number 3, expect further clearance 0352"; "revised" only when the time changes.
- **The copilot after a joined flight:** no "Hey. All set on my side" on the landing roll, and no "ready to taxi" once parked at the destination.
- **"Doors to manual and cross-check"** is said once, not again in French: it's the crew's order, not an announcement.
- **A microphone that sends nothing** is found a few seconds into the flight, not at your first press. LocalTC tries each of Windows' ways to it, and tells you to unplug it and plug it back in if none works.

### Removed
- **The ramp frequency setting:** it's always 119.990.
- **The Center name and Center frequency settings:** the fallback for where no airport or airspace gives a centre stays
  as a hidden default.
- **No more clapping on landing:** the applause and its setting are gone.

## [0.5.5] - 2026-11-02

### Added
- **The cabin crew have their own key and buttons.** A cabin key or yoke button (Settings → Cabin crew), and beside the
  transmission box CABIN (typed) and CAB (hold to talk): whatever you say there is theirs, without starting with "cabin".
- **The flight keeps to the plan's off-block time.** The time and how far off it is show beside the Zulu clock while
  you're at the gate. The copilot says when the clearance is still to come, when the time arrives, how late you are at
  5, 15, 30 and 60 minutes and what's holding you up, and how it went at the push. The cabin crew call when boarding
  hasn't started 25 minutes out, when it runs past the time (with about how long is left at GSX's pace), and when
  they're ready and waiting, and they apologise to the passengers at 10 and 30 minutes late, in the airline's languages.
  "Are we on time?" and "how long for the boarding?" are answered. A plan more than three hours from the sim's clock
  isn't held to, and the copilot says so once.
- **MSFS 2020 as well as 2024**: LocalTC finds the sim that's running and connects to it, with nothing to install or
  set for either. The status shows which it is ("MSFS 2020 11.0 ..."), and everything works the same in both: ATC, the
  ATIS, the copilot and its hands (checked in 2020 with the stock A320neo: lights, flaps, the FCU's knobs, squawk and
  both radios), the taxi guidance's arrows (its package goes in 2020's Community folder too, shown from the sim's next
  start), and LocalTC's traffic, drawn with the aircraft installed in 2020 (FSLTL's when you have them) as it is in
  2024.
- **The LocalTC voice library: accents from all over the world.** Every controller speaks English with the accent of
  where they are: French at Charles de Gaulle, German in Frankfurt, Japanese at Haneda, Indian in Delhi, Brazilian in
  São Paulo, Arabic in Dubai, Australian in Sydney, 33 accents in all, with every country of the world in one of them.
  Each is the region's own way of saying English (a French controller drops the h and says "s" for "th", a German says
  "v" for "w", a Japanese ends a word on a vowel), spoken by voices of that language where there are some (Kokoro's
  French, Spanish, Italian, Portuguese, Hindi, Japanese and Mandarin voices) and blends of the nearest elsewhere, and
  kept light enough that every number still comes through the radio. The other crews on the frequency sound like their
  airline (an Air France crew is French at JFK too), and the copilot's English callouts carry the accent of the language
  it talks with you in.
- **The copilot in German, French, Spanish, Italian, Portuguese or Polish** talks with you in the voice library's
  voices, more natural than before (Dutch, Swedish, Russian and Chinese keep their own voices).
- **Hear an accent** (Settings → Models → Voices): any of them, as a controller of that region on the radio.
- `localtc tts accents`: each accent through the radio, scored by Whisper, and written to WAV files with `--out`.
- **A cabin crew** (Settings → Cabin crew; the setup guide asks): a cabin manager who looks after the passengers and
  works with you through the flight, from what the aircraft does. Boarding music and the welcome at the gate, boarding
  complete on the interphone with how many are aboard, "doors to automatic and cross-check", the welcome with the
  flight time, a word for the airline's loyalty members (Aeroplan, SkyMiles, Miles & More ...) and who's running the
  cabin, the safety demonstration with this aircraft's exits, the lights dimmed at night, "cabin secure for takeoff";
  the seatbelt sign announced when you switch it off (and back on in turbulence), a call to the flight deck before the
  drinks, then the trolley (for sale on a low-cost airline); the descent with the destination's local time, weather and
  a word about the city, the approach, "cabin secure for landing", applause for a soft landing, the welcome to the city,
  "doors to manual", the goodbye and everyone off, with a word about your landing. The crew is the airline's: their
  names and English from its country, the announcements in its languages too (Air Canada in English and French,
  Lufthansa in German and English, and 9 languages in all), with the chimes, the cabin's speakers and the interphone's
  handset. Five people to choose from to lead the cabin, each with a manner of their own (polished, cheerful, warm,
  brisk, the storyteller), or a different one each flight.
  The chime is a real airliner's (the high-low pair before an announcement, the low note for the seatbelt sign), and
  the boarding music is a real piece, Kevin MacLeod's "Airport Lounge" (CC BY 3.0).
- **Talk to the cabin** on the intercom by starting with "cabin", "cabin crew", "purser" or their name: a coffee (white,
  two sugars) or a meal brought up a few minutes later, how the cabin is, how many are on board, "prepare the cabin for
  landing", turbulence ahead, a delay ("we've got a twenty minute delay") or anything to pass on ("tell the passengers
  we're number two for departure"), all announced to the cabin. "Ladies and gentlemen ..." is your own announcement:
  nobody answers it, and the copilot never answers what's for the cabin.
- **The cabin works to what's happening at the gate, not a clock:** boarding begins and ends with GSX's own boarding
  state, and without GSX with the door the jetway comes to; the doors are armed then, and the safety demonstration
  starts with the push. Nothing is said at a dark gate.
- **Talk to the cabin in your own words:** with a language model on, the crew's answers are theirs, knowing the flight;
  after they've called you (or you've called them), your next words go to them without "cabin" first, commands to the
  copilot aside.
- **Scripts from what crews really have to say:** the exit rows, flight mode, lithium batteries down the side of a seat,
  the washrooms' smoke detectors and the belt low and tight, each aircraft's own exits (over-wing exits included), and
  in the cruise a word about the aircraft you're on.
- **Settings → Cabin crew → Show their words in the radio log:** off, they're only heard.
- **The time in Zulu** in the radio bar: the sim's during a flight, the computer's otherwise.
- **The airports around you on the Live Map** (the new Airports button): every airport with airline service, its IATA
  code beside it, the big ones bigger and the only ones shown zoomed far out; click one for its name and how far it is.
  From OurAirports' data, kept in LocalTC, so they show before a flight too.

### Changed
- **What you say is written with the flight's own names:** "Raider 2" is RADYR2, "from to 1469" is Frontier 1469, "L-Y-N-D-I"
  is LYNDI, "Echo 10" is E10, "information Mike" is M. A wrong procedure or number doesn't sound the same, so it stays wrong,
  and ATC catches it.
- **The cabin crew vary:** many more wordings for each crew member, and with a cloud model their long announcements (not the
  safety ones) in fresh words each flight, keeping every fact. No ding on the interphone. The address system, the handset
  and a crew member in person each sound their own way.
- **Clearance's "stand by"** is shorter and rarer.
- **The Live Map's aircraft have one colour for each thing they can be doing,** in the legend now: green you, blue in
  the air, amber taxiing, grey parked, their shape showing their size. Gates are in the legend too, and a free gate's
  dot is no longer the colour of an aircraft in the air.
- **The airport's arrival and departure ATIS are one:** the ATIS you hear has the landing runways and approaches, the
  departing runways, and the notices of both. Where only one is out it's still used, rather than LocalTC's own ATIS on
  another runway.
- **The transmission box:** CREW is now COPILOT, with IC between it and COM. The cabin manager's lines in the log are
  under their name, in place of CABIN and the name again.
- **Real-world data is one key, in Settings (the gear)**: the EFB's Data section is gone, and openAIP's key, for
  restricted, danger and prohibited areas, moved to Settings. OpenSky, AirLabs and the FAA NOTAM API are no longer used.
  With them go the departures due at the gates before they push (LocalTC's traffic still flies the real flights around
  and can fill the gates with the airport's airlines) and the EFB's NOTAM list: the notices are on the ATIS, and ATC
  works to them.
- **The real ATIS outside the US is the airport's own, no longer a VATSIM controller's:** its live digital ATIS from
  ATIS.guru (about 560 airports in 68 countries): the real letter, runways, approaches and closures, with the real
  METAR's weather. Where it has no recent one, LocalTC's ATIS from the real METAR.
- **One voice: the LocalTC voice library** (a 340 MB download, with the other models), in place of choosing Piper or
  Kokoro. Until it's downloaded, Piper speaks, with the same accents.
- **The Live Map's legend folds away** with its header (who you talk to now and next stays), and stays as you left it.
- **Settings → Sim → Connect to: "MSFS"**, no longer "MSFS 2024": the one connection for both sims.
- **The Discord buttons** go to the server's new invite link.

- **Step climbs without levelling off:** a centre gives the next level about 3,000 feet before you reach the one you have.
- **A shorter way round to the final:** jets are turned onto base about 14 miles out rather than 17, on a closer downwind,
  for a final of about 8 to 12 miles. Too high to get down from there, they're still given more room.
- **Approach slows you down in good time:** 210 knots from about 25 miles, 180 from 12, 160 from 8, whatever other traffic
  there is, and after the approach clearance too.

### Fixed
- **A release's files could go missing:** the release's build stopped on an arrow in its notes, on GitHub's Windows machines.
- **Installing an update closed the app and installed nothing:** the installing step never ran. Updating from a version
  before this one still needs LocalTC-Setup.exe.
- **The flight starting from the wrong airport:** the plan's departure airport is used while you're at it, and fetched
  if it isn't known yet. Where the nearest airport had no runways, no origin was found, and the destination's Clearance,
  ATIS and traffic were all there was.
- **"Everyone's on" with nobody on board, and "off blocks" at the gate:** one reading of 2.5 knots as GSX's jetway came up
  counted as moving. While GSX is boarding, the beacon or an engine doesn't end it either.
- **"Boeing 737 landing" with nobody landing:** LocalTC's own traffic was read as 0 knots and off the ground. Its real speed
  is worked out now, so ATC and the map see it taxiing. Held departures roll onto the runway round a curve, no longer
  sliding there with the nose swinging on the spot.
- **Aircraft put on your gate as you pushed back:** it's kept empty until you're well away.
- **Tower's first words a speed before you'd called:** approach's speed ends with the handoff to tower.
- **Out of a hold:** on to the next filed fix or the approach's, no longer "direct" the airport; "cleared out of the hold" is
  taken as the readback, and a hold's missing fix is asked for as "hold at", not "direct".
- **A problem report went unanswered:** ("our managed speed isn't working").
- **Commands in a checklist:** "full flaps, please" is done, not taken as the answer to "Landing gear?".
- **The copilot read the destination's ATIS during the takeoff:** now once the climb's out of the way.
- **Voices giving up on a long line:** an ATIS could run out of time on both voices and be left unsaid.
- **The window, small:** the transmission box keeps its width (its buttons move below it), and the radios take less room.
- **A crash below Python** (a graphics driver, the speech model) now leaves a trace in `crash.log`, in the logs' folder.
- **"Words count mismatch" in the log** is gone.
- **The airport on the Live Map wasn't drawn:** no runways, taxiways or gates close in.
- **A transponder sending no callsign** was called "@@@@@@@@" in the traffic's calls.
- **"Hello there, Stefan" went to the copilot,** who answered as if it was its name. A greeting with the cabin manager's
  name is theirs.
- **Taxiway India lost from a taxi clearance:** the language model could drop it from "via K, A, I", being the word "I".
- **ATC silent after a callsign on its own:** asked again for the callsign with "readbacks must include the callsign" on,
  the answer made ATC fail on the call.
- **No "contact tower" at airports with no ground frequency:** the clearance frequency giving the taxi now hands the
  flight to tower near the hold short, as ground does.
- **Vectors around a TFR in the middle of radar vectors to the final:** approach gave a heading around it, took it back
  30 seconds later, and said "proceed direct" after the approach clearance. Once approach is turning a flight onto the
  final, the headings are approach's alone.
- **Announcements talked over ATC:** the cabin and the copilot now wait for a long clearance to finish. The cabin's lines
  come one at a time, in the log and aloud, and an order to the crew ("doors to automatic") is given once, not in each
  language.
- **Other flights heard after you'd tuned away** from their frequency.
- **"This is Swiss 2027" put in your mouth:** the callsign Whisper is told to expect is no longer taken for your words.
- **The preflight checklist is offered before the before start**, where the aircraft has one.
- **Airport Ops and the copilot's profile share the sim's variables:** one replaced the other's, so GSX's state wasn't read.
- **Settings that wouldn't save during a flight:** every change made with a flight running failed (a setting of the
  removed Azure voices was still read).
- **No flight at all where Hugging Face can't be reached (China):** Whisper and the Piper voices are fetched from
  Hugging Face's public mirror when huggingface.co doesn't answer, and when neither does, the flight starts on a Whisper
  model already on the PC (the same size, or the nearest smaller) and says so, instead of stopping before it began.
- **The copilot's first line in another language lost:** its voice took 8 s to load at that line, the line ran out of
  time and the voices were rested for 30 s. It's loaded when the flight starts now.
- **Two controllers at once, and ATC still talking with LocalTC closed:** LocalTC opened a second time ran a second
  ATC beside the first. Only one runs now: opening it again brings the open window to the front. Closing the window
  ends LocalTC entirely, and a flight restarted with a new plan is fully stopped before the new one starts.
- **Untowered airports:** no "moving without a taxi clearance" (or takeoff or landing clearance) alert where the
  airport has no tower or ground controller, and an AWOS or ASOS is read as an automated weather observation, not an
  ATIS: no information letter, runway or "advise on initial contact".
- A SID or STAR filed in the route ("TOMA4F TOMAL J10 ... NURIT NURI1B") is in the clearance even when SimBrief's navlog doesn't mark its fixes as one, and a typed route's SID and STAR are read too: some plans were cleared with no SID at all.
- **"cublas64_12.dll was not found" when a flight starts** on a PC with an NVIDIA graphics card but without Whisper's
  GPU libraries (Quick Settings → Models → Whisper on your graphics card): Whisper used the card all the same and failed
  at the first words. It now uses the card only when those libraries are installed, and if the card still fails, it
  moves to the processor and hears the words again there, without an error.

## [0.5.3] - 2026-10-30

### Added
- **A new version is said in a popup**: when LocalTC finds an update, a window opens by itself (never during a
  flight) with what's new, **Update now** (it downloads, then **Install and restart**), **Later** (asked again the next
  time LocalTC starts) and **Skip this version**. Before, it was only in Settings → Updates, where nobody saw it.
- **Links and headings in a release's notes** are shown as links and headings, in the popup and in What's new.

## [0.5.2] - 2026-10-29

### Added
- **LocalTC in your language**: the whole window now comes in German, French, Spanish, Italian, Portuguese, Dutch,
  Polish, Swedish, Russian and Mandarin as well as English. The language is the setup guide's first question, can be
  changed any time in Settings (the gear), and a pilot who had LocalTC before is asked once. ATC stays in aviation
  English, as on the real radio.
- **The copilot talks with you in your language**: what it says to you, and what it hears from you on the intercom, in
  the language you picked (speech recognition that knows it, and a voice that speaks it). Its callouts, checklists and
  radio calls stay in aviation English. Each language has a voice pack of its own, a woman's and a man's voice native
  to it (the copilot's voice setting picks between them), downloaded by itself when the language is picked, with a
  preview of each in Quick Settings → Models.
- **A preview for every voice**: Piper, Kokoro, and your language's voices each have a ▶ Preview in Quick Settings →
  Models, and the setup guide's "Hear ATC" plays the voice chosen.
- **The setup guide asks about the copilot**: fly with a copilot or alone, and whether it may work its side of the
  cockpit; choosing who it is comes next, and is skipped when you fly alone. The second step suggests a free Mistral
  key for the language model, and the last offers LocalTC's traffic (EXPERIMENTAL), reminding you to turn off any other
  live traffic first.
- **A section of its own for the language models** in Quick Settings: the model on this PC, then ATC's and the
  copilot's settings, apart from the speech recognition and the voices.

### Changed
- **The copilot understands your language without a language model**: the common things said to it in German,
  French, Spanish, Italian, Portuguese, Dutch, Polish, Swedish, Russian or Mandarin are understood at once, as English
  is: yes and no ("ja", "oui, confirmé", "sí"), its commands ("Fahrwerk ausfahren", "volets un", "放下起落架", the
  lights, the autopilot, heading and altitude, the checklists by name) and the questions answered from the sim (the
  fuel, what ATC said, the time to go, the weather there). Before, everything but English went to the language model,
  commands asked "confirm?" in English and a "ja" never counted, so nothing said in another language got done.
- **Its replies in your language, checked**: the copilot's short words and set lines ("Say again?", "Flaps 3,
  confirm?", "I couldn't get the gear down from here") come in your language at once; its other replies are put into it
  by the language model and checked to keep every number and unit (pounds stay pounds) and to really be in your
  language. What ATC said is quoted in ATC's English. A reply that can't be put into your language is said in English,
  and shown as English. Its callouts and checklists stay in aviation English, in the same voice: the copilot no longer
  switches between two voices.
- **ATC works in English, and the copilot says so**: call ATC in your own language and the copilot reminds you, once a
  flight, to call them in English.
- **Mistral recommended for your language**: picking a language other than English, the setup guide says that the
  model on this PC speaks it only roughly, and that Mistral speaks it well.
- **One place to choose the copilot's language model**: "Its language model" (the cloud's, this PC's, or none), then
  how much it leans on it. The cloud card's own copilot switch and the "Off" among the script-or-model choices are gone.
- **The voices, laid out plainly**: Piper and Kokoro side by side in Quick Settings → Models, each with its state, its
  download and a preview, no longer folded away.
- **The copilot's defaults**: "Let it answer beyond what it knows from the sim and ATC" is now on, and the copilot no
  longer works its side of the cockpit unless you ask it to (Settings, or the setup guide).
- **The popups take turns**: the setup guide, the language question, the welcome notes, what's new and the account
  prompt open one at a time, never one over another, and a message shown with a dialog open is seen over it.
- **At night, the ATIS gives the instrument approach** where the runway has one, not the visual.
- **Ground says "caution, aircraft stopped ahead"** about traffic stopped in front of you, not "hold position": you
  holding while it waited for you left both stuck.
- **LocalTC's traffic** lines up and waits after its takeoff clearance is given on the radio before it rolls, a line of
  aircraft goes round one that hasn't moved in two minutes, and the real-world flight with your own callsign isn't
  shown beside you.

### Removed
- **Azure AI Speech**: every voice now runs on this PC. A settings file that chose Azure has Kokoro where Kokoro stood
  in for it, else Piper; nothing is sent to Microsoft any more.
- **Piper's single-voice models** (Lessac, Ryan, Alan), with which every station sounded the same: LibriTTS gives each
  station its own voice from one download.

### Fixed
- **Updates under a tag with a capital V** ("V0.5.2") are found as updates too.
- **The copilot's replies in your language checked as its English ones are**: a reply saying it did something it
  didn't ("я уже выпускаю колёса", the gear still up) is no longer said; numbers as your language writes them ("12.000",
  "12 000") are the same numbers, and "um pouco" or "en aning" no longer count as a 1; a reply in metres or kilograms,
  or with its thousands in words, is held back; and a reply with English left in it isn't taken as your language.
- **Mandarin replies**: the copilot's lines put into Mandarin always came back empty, and are now said in it, numbers
  written in characters (二八零) read and checked.
- **"Unable, speed 280, gear limit 250"** and the flaps' limit come in your language as set lines, no longer as the
  language model's guess ("Reifenbelastung").
- **More ways of naming the gear**: the wheels ("Räder", "roues", "ruedas", "колёса", "轮子"), "lass mal…",
  "fais descendre", "põe … cá fora" and "放下来" are understood without a language model.
- **A line left in English is read in the English voice**, and the copilot's own words in your language with some
  English in them in your language's voice.
- **The last English in the translated window**: the copilots' descriptions in their list, and where the language
  model is loaded ("Now loaded: 2.4 GB, all on the graphics card"), are in your language too.
- **Arriving traffic taken away in the air**: the check for aircraft frozen in the air removed real arrivals that were
  still being reported; it now goes by the live reports.
- **A pushback, taxi or clearance request said to the copilot** ("ask ground for pushback") is made on the radio, not
  answered on the intercom.
- **"Yes, please do it"** and **"just please"** are taken as yes to the copilot's offer to run a checklist, and the
  copilot no longer says it ran a checklist it didn't.
- **A fix spelled out in a readback** ("direct E-B-A-K-E") is read as that fix, a taxiway and a number said apart
  ("Alpha 15") aren't joined into another taxiway, and "runway 22 to the left" is heard as 22 left.
- **A setting the aircraft won't take**: the copilot no longer says "set" and then that it couldn't; after two failed
  tries at a control it leaves it to you and says so once.
- **"Shutdown checklist?"** isn't offered while still taxiing in: only stopped, with the engines having run or the
  parking brake set.
- **On a visual approach** the copilot says it went through the final, not the localizer.
- The log's "words count mismatch" warnings from Kokoro's pronunciation are gone (they never affected the voice).
- A long choice in Quick Settings no longer makes the page scroll sideways.

## [0.5.0] - 2026-10-26

### Highlights
- **A copilot beside you**: a first officer on its own intercom key that makes the callouts, runs real checklists
  against the aircraft, works its side of the cockpit (flaps, gear, lights, the autopilot's settings) when you ask,
  and can take the radio. Choose who it is: each copilot has a voice and a personality of its own.
- **The real world's ATC**: the real ATIS worldwide, read whole, with its runways, approaches and closures worked to;
  each flight's runway from the live traffic; controllers who work in shifts and sound like where they are.
- **LocalTC's traffic (EXPERIMENTAL)**: the real flights around you, taxiing, departing and landing alongside you,
  and parked aircraft as busy as the airport really is.
- **The EFB, charts and taxi guidance**: an electronic flight bag with ChartFox charts, Airport Ops and the
  copilot's checklists, and arrows to your gate.
- **A setup guide on the first start** that downloads what this computer needs, sets up the microphone and
  push-to-talk, and lets you pick your copilot. A new setup that installs LocalTC without a console window.
- **Fly first, file later**, the mixer, more natural voices (optional), Stats and every Wrapped on the dashboard, and
  the LocalTC Discord.

### Added
- **A new setup**: LocalTC-Setup.exe now carries everything LocalTC needs to start (LocalTC, a Python of its own and
  every package) and installs it in its own window, with no console window and nothing downloaded, then starts
  LocalTC from its last page. What used to come after, in a PowerShell window, is now in the app: its setup guide
  (and Quick Settings → Performance) installs Ollama with the language model, Whisper on an NVIDIA graphics card (the
  CUDA libraries) and, if Windows lacks it, the app's window (WebView2), each with its progress shown. Installers
  only run once Windows has checked their signature. Run over an older LocalTC, the setup keeps its settings,
  logbook, models and GPU libraries.
- **Ollama started when it isn't running**: installed but not started (after a restart without its tray app), LocalTC
  starts it for the flight.
- **Fly first, file later**: a new setting (Settings, beside your SimBrief account, and in the setup guide) to not
  require a flight plan to start a flight. Off, you press **Start** and fly, and the **New Flight** button becomes
  **File Plan**: your SimBrief plan or one typed in goes to ATC whenever you have it, without restarting the flight (a
  clearance already given stands; the next one is to the plan). A filed plan is that flight's only. On (the default),
  it's as before.
- **The copilot asks ATC for you**: "can you ask clearance for a radio check?", "ask ATC what the temperature is"
  are asked on the radio by the copilot, not answered "loud and clear" on the intercom.
- **V1 and rotate**: the copilot calls them on the takeoff roll from your SimBrief speeds, after "one hundred knots"
  ("V1, rotate" when they're the same).
- **Two things at once**: "put down flaps 3 and let's do the approach checklist" sets the flaps and runs the
  checklist (only the checklist was run).
- **The plan's times for the copilot**: "when do we leave?" is answered from SimBrief's scheduled off-block and
  takeoff, worked out from the time now.
- **ATC's altimeter set**: when ATC gives an altimeter (with the taxi clearance, on approach), the copilot sets it,
  below the transition. It no longer sets the altimeter by itself at the gate.
- **The real ATIS worldwide**: outside the US, an airport's ATIS is now the one a VATSIM controller there is
  broadcasting, when one is on (from VATSIM's public data feed, only the airport codes sent): its letter, runways in
  use and approaches, in LocalTC's words, with the real METAR's weather. Europe's and Asia's wording is read too ("RWY
  IN USE FOR ARRIVALS 24 LEFT", "DEP AND ARR RWY 10", "ARRIVAL RUNWAY 23R"), and the network's own notes ("submit your
  TOBT ...") are left out. Each ATIS says where it's from: "VATSIM ATIS 2150Z, 12 min old".
- **A runway change for arrivals**: when the destination's ATIS changes its landing runways before your approach
  clearance, ATC says so ("runway change, expect ILS runway 30L approach") and the approach follows it.
- **Ask for a gate area**: "can we get an Alpha or a Bravo gate, not the Sierra gates" on the way in gets a free gate
  there and the route to it, not "negative" and the same route again. A gate by name ("gate Alpha 3") works as before.
- **"Welcome to ..."** now and then in tower's way off the runway at the end of a flight.
- **Parked aircraft, realistically**: the ramps' parked aircraft can be "Realistic" (the new default): as busy as the
  airport is at that hour, by its size, the local time there and how busy the live traffic shows it today, up to 60.
  The fixed counts are still there, and now mean that many.
- **The copilot calls a missed localizer**: cleared for the approach and gone straight through the final without
  turning onto it, "We've gone through the localizer!" (worked out from the runway, so it works in aircraft that don't
  show the sim their localizer).
- **Each copilot personality has a short description** in the settings' list ("veteran, dry humour", "minimalist,
  few words").
- **The real ATIS, read whole**: where an airport's digital ATIS is known, LocalTC's broadcast carries everything it
  says, in words: its approaches ("expect ILS, RNAV, or visual approach"), its notices and cautions ("taxiway foxtrot
  between taxiway bravo and taxiway charlie closed", "increased bird strike hazard all runways", "runway two seven
  left shortened, seven thousand feet available"), its own readback line, not just the letter, the weather and a runway.
- **A runway for each flight**: an airport with several runways in use gives each flight its own. Where the ATIS lands
  and departs on the same parallels, the ones with an ILS land and their neighbours depart; a heavy is never given a
  runway too short for it; a departure gets the runway nearest its gate and an arrival the final it reaches soonest;
  and the flights are spread over the runways in use, so one runway doesn't carry everyone's arrivals and departures.
  A runway once given is kept. LocalTC's traffic and the other flights on the frequency are given theirs the same way.
- **The ATIS's closures are worked to**: a taxiway closed only between two points ("TWY F BTN TWY B AND TWY C CLSD",
  "TWY K BTN RWY 9L AND TWY A CLSD") closes just that stretch, and ground's routes and LocalTC's traffic go round it.
  The Live Map shows the closed stretches red and dashed, and each runway end in use marked ARR, DEP or ARR/DEP.
- **Aircraft drawn as what they are**: on the Live Map, the website's Flight Tracker and the companion app, an
  airliner, a widebody, a regional or business jet, a turboprop, a light aircraft or a helicopter, from its type (a
  Cessna was drawn as an airliner). Your own aircraft too.
- **Tower says which way off the runway**: slowing through about 70 knots on the rollout, "turn right at Alpha 3,
  contact ground", an exit you still have the room to make, on the side of where you're parking.
- **"Speed managed", "open descent"**: ask the copilot to push or pull the FCU's speed, altitude or heading knob
  ("set the speed managed", "pull the altitude", "managed descent") in the FSLabs Airbus.
- **The airport on the Live Map, close in**: zoomed in on an airport, its taxiways as on a chart (yellow, outlined) with their names along them, the runways at their real width with their numbers at each end, the red hold-short lines, and every gate and stand by the name ATC uses (the airport's real gate names when they're known): yours highlighted, the taken ones greyed. The taxi route ground gave you is a bold green line, outlined and glowing, over the taxiways, and the other aircraft's callsigns, altitudes and types sit in boxes that read over anything.
- **A setup guide on the first start**: a new install opens with a few steps through what's worth choosing before the first flight: the models for your computer (and their downloads), your microphone, push-to-talk and intercom keys or buttons with a microphone test, your speakers or headset (the sidetone with a headset), the voices, your copilot's personality (each one's voice heard with a click), the copilot's radio work and how much it says, ATC's phraseology and manner, a free cloud language model's key, and your SimBrief username; the welcome notes are its last page. Everything saves as you go; skip it at any point. Installs that have seen the welcome don't get it (Settings > Developer mode shows it again).
- **Copilot personalities** (Quick Settings > Copilot > Copilot's personality, with a preview): Neutral (the copilot as it was, its voice yours to choose) or one of ten people, each with a voice, pace and liveliness of their own: Marcus Hale (a calm veteran, dry humour), Priya Nair (by the book, warm), Jake Mulligan (a laid-back GA pilot), Elena Vargas (ex-military, crisp), Oliver Bennett (British, understated), Sofia Lindqvist (very few words), Dale Peterson (a grizzled grumbler), Maya Chen (an eager newer first officer), Tom Whitaker (an instructor: he tells you what to include in your readback next time) and Hannah Brooks (a chatty long-haul companion, who offers the destination's weather on a long cruise). They say the routine calls their way ("Stable at one thousand. Continue."), add a word of their own now and then outside the sterile cockpit, and the language model talks as they would. The safety calls (stall, overspeed, wind shear, minimums, "not cleared to land", config, the gear) keep their standard words for every one, and no personality changes a number.
- **The mixer** (the sliders at the top of the window): ATC, the ATIS, other flights, the copilot on the intercom and on the radio, and the radio's clicks, each at its own volume with its own mute, under a master, heard as you move them. Your microphone's gain, with a test that records you and plays you back as ATC hears you, and says whether the level is good. And the sidetone: you on the radio in your headset while you hold the key, as in a real aircraft (off until you turn it up: with speakers, the microphone would hear it).
- **A new logo**: a control tower, on the app's window and taskbar, the desktop shortcut and the flight cards you share.
- **"Expect runway ___" in the IFR clearance**: "cleared to Denver airport as filed, expect runway 27C, climb and maintain 8,000, ...", when the runway in use is known.
- **A setting for how many parked aircraft LocalTC's traffic puts out** (Quick Settings > ATC > Traffic): none, a few, some, busy or packed, for the frame rate.
- **The PMDG 777** (-200ER, -300ER, F) gets its own copilot profile: Boeing's flap detents (up, 1, 5, 15, 20, 25, 30, with their speeds), and the MCP, lights, signs, transponder and altimeter left to the pilot, said so ("8,000, yours to set"), since PMDG's cockpit ignores the sim's events for them.
- **Other flights call first too**: most of the time the other aircraft asks ("O'Hare Ground, United 1921, request pushback", "ready to taxi", "holding short runway 27C, ready for departure", "final runway 16L") before the controller answers; it was always the controller first.
- **The copilot makes a radio call you ask for** with the radio yours ("can you do the call to ground?", "request pushback for us"): that one call, tuned to the station first if need be. "Do the call" alone is the next one due (the clearance, the pushback, the taxi, ready for departure).
- **The ATC tab's boxes resize**: drag the line between the airport box (or the flight's status) and the flight row, or under the flight row, and the radio log takes the rest; double-click it for the usual size. Kept for next time.
- **The flight's status en route**: between the departure's area and 150 miles from the destination, the ATC tab's airport box shows the flight instead of frequencies hours from being any use: the airline's logo (else its colour), the flight number and aircraft, a line from origin to destination with the aircraft along it, the miles flown and to go, the time left and ETA, altitude, speeds, heading, wind, outside temperature, fuel and the controller you're with.
- **The APU on the way in**: taxiing in, about 500 m from the gate (or near the stands without one), the copilot starts the APU, puts its bleed on once it's running and says if it doesn't come up; "start the APU", "APU bleed on" ask for it any time (the FSLabs's own overhead buttons).
- **Minimums from the chart**: "minimums 280" (or a decision altitude, "DA 380") sets the copilot's minimum for the approach; "hundred above" and "minimums" are called by the height above the runway's touchdown zone, not the radio height over the ground short of it.
- **Seatbelt sign off at 10,000 ft** in the climb, when it's smooth: the copilot does it and says so.
- **Taxi guidance**: amber arrows on the ground in the sim, glowing (green was lost at night among the taxiway's own green lights), along the taxi route ground gave (off it, back onto it from where you are), from about 25 m ahead of the aircraft for 300 m, and a red stop bar short of a runway you aren't cleared onto or across (and at the hold short of the departure runway). On in Quick Settings; LocalTC puts its arrows (a small package of its own) in the sim's Community folder when it's turned on, and they show from the sim's next start.
- **NOTAMs on the Live Map**: each of the flight's airports shows how many NOTAMs are in force and how many ATC works to, the list in its tooltip (ATC's first), and a runway a NOTAM closes drawn red over it. With the SIGMETs, the radar, TFRs and restricted areas under one button (Weather, areas & NOTAMs); an area that isn't active yet says when it will be.
- **What's new**: after an update, the first time LocalTC opens, it shows the new version's notes, once (not on a new install: the welcome is shown then). The companion app does the same with its own notes.
- **Other flights by their callsigns in the radio log** with LocalTC's traffic on: the real flights' calls and ATC's calls to them are no longer greyed out as "OTHER", but shown like any transmission, under the flight's callsign in its airline's colour (Ryanair blue, British Airways red, easyJet orange ...), each flight a shade of it.
- **One version for everything, three changelogs**: the companion app carries LocalTC's version, and the website's changelog page has a tab each for the Main App, the Companion App and the Website, each with its versions and its upcoming one.
- **LocalTC's traffic, EXPERIMENTAL** (Quick Settings → ATC → LocalTC's traffic; off by default), in place of the experimental traffic control. The real flights around you, live from free ADS-B sources (adsb.lol, adsb.fi, with routes from adsbdb.com: no account, no key), fly in the sim with their own airline's FSLTL model when FSLTL is installed (else FSLTL's unpainted one, else the sim's own), under their own callsigns, moved smoothly every frame with their gear and lights as a crew has them. The gates of the airport you're on the ground at fill as busy as it is at that hour (nearly full overnight, a hub busier than a small field), with the airlines that fly there today (the live flights' routes), its own based airlines (TAP at Lisbon, United at Newark), else the country's; a real departure coming to life at a gate takes the place of the one parked there, and the gate ATC gives you is kept clear. ATC controls them: with you on the runway, a real arrival on short final is sent around and a real departure about to go onto it holds short, then they go once you're done, one at a time and spaced; on the ground, one taxiing at you stops and gives way until you're clear. Tower says so on the frequency, now and then, never a string of calls. An arrival that drops out of the receivers' sight low on final is landed rather than left hanging. Turn MSFS's own air traffic off while it's on (LocalTC tells you if it's still there); everything it made is taken out when it's turned off or the flight ends.
- **Nothing to install for SimConnect.** LocalTC now talks to MSFS itself (Settings → Sim → Built-in SimConnect, on by default), over the sim's own local pipe or the ports in its SimConnect.xml, so the MSFS SDK isn't needed any more. Everything works through it: ATC, the copilot's hands, airport data and traffic. Turn it off to go through the SDK's SimConnect.dll as before.
- **More natural voices, optional** (Quick Settings → ATC voice → Voices). **Kokoro** runs on your PC like Piper, and sounds more like a person (a 337 MB download; it takes longer to speak, a second or two before a long clearance). **Azure AI Speech** is Microsoft's neural voices in the cloud, with your own Speech resource's key (the free tier gives 500,000 characters a month, about 50-60 hours of flying); while it's chosen, the words ATC and the copilot say go to Microsoft to be spoken, nothing else. Off unless chosen; Piper stays the default. If the chosen voice can't speak a line (no network, out of allowance, too slow, a bad answer), Kokoro (when on) and then Piper do, and with none ATC carries on as text. The status shows each voice's speed, failures and Azure's characters this month, and a Test button speaks the same line with each.
- **Stations speak their region's English** where the voice has it: British at Heathrow, Australian in Sydney, Irish in Dublin, Indian in Delhi (Azure; Kokoro has American and British).
- **Each station is one person whichever voice speaks**: the same voice all flight and in its replay, a different one for every station while there are enough, and the same sex when another voice stands in.
- **ATC works in shifts**: each station keeps the same controller, voice and manner all flight (and in its replay), and when you fly again 5 hours or more after your last flight ended, other people are on: other personalities and other voices at every station.
- **Checks against the sim** (`localtc debug aircraft`, `hands` and `traffic`): the aircraft's copilot profile and its MSFS 2024 input events; every control the copilot moves, read back and put back as it was; the AI traffic as LocalTC sees it, and an aircraft created and removed. Each writes a report.
- **A close button on the Wrapped banner** in the logbook, which also goes away for good once Wrapped is opened.
- **"Where are we?"** is answered from the aircraft's position and a list of towns and cities ("about 20 miles north-northeast of Charlotte, North Carolina"), never guessed.
- **The FSLabs Airbus works with the copilot's hands**: it clicks the FSLabs' own cockpit controls (the lights, the flap and gear levers, the FCU's speed, heading, altitude and V/S knobs, the first officer's baro, RMP 1 and the transponder) a step at a time until the aircraft's own variables show the position, and reads the cockpit by those variables, since the sim's flap, light and FCU readings don't follow the FSLabs.
- **The copilot works its own side only.** The parking brake, the speedbrake lever (spoilers), the thrust, engaging the autopilot and the exterior lights are yours: asked for one, it says "Your side." and leaves it; it no longer switches the beacon, taxi, strobe or landing lights itself (at ten thousand feet it asks "Landing lights?" when they're still off or on); after landing it leaves the spoilers to you with a word.
- **A gate taken on the way in**: the sim parks aircraft at the gates only as you get close, so ground checks the gate again on the taxi in and sends you to another, saying the first is occupied.
- **The copilot reads what you say before doing anything.** Each thing said on the intercom is a command, a question, a report, a correction, a "don't", an acknowledgement, a yes or no, a radio call on the wrong key, chat, or nothing usable, and only commands and corrections are ever done. "Did you set the gear?" and "is the autopilot on?" are answered from what the aircraft shows; "I'll put flaps two" and "gear down, three green" are acknowledged, not done; "gear down?" is answered and offered ("That sounded like a question. Gear's up. Want gear down?"); speech-to-text going round in circles ("3,000. 3,000. 3,000 ...") gets no answer.
- **Every utterance is kept** (yours on the intercom and the radio, the copilot's, ATC's): who said it to whom, speech-to-text's confidence and the audio, when, and the flight's state at that moment, with what was made of it.
- **It asks when it isn't sure.** A spoken number nothing from ATC backs up is read back before it's set ("Confirm heading 240?"; one that matches the clearance, the code, the handoff or the ATIS is set at once, and a typed one as written); the same words handed over twice are done once. A command heard clearly is done; heard only fairly well it's said back first ("Heading 240?"), heard badly "Did you say heading 240?". A number that disagrees with ATC is asked about ("The ATIS has QNH 1012. Set 1020?"), and what's at high stake (the autopilot off near the ground, an emergency squawk, a go-around heard unclearly, declaring an emergency) always waits for your yes. Several commands in one breath are each done ("flaps two and QNH 1013": the QNH was dropped before).
- **A yes counts only for the question just asked**: within ten seconds, and only while what it depended on still stands. Asked before ATC changed the clearance, or before the phase changed, the copilot says so and asks again; a new question replaces the old one; "no, flaps two" replaces "Flaps 1?"; "never mind" drops it; a yes with nothing asked does nothing.
- **"Say again"** repeats what the copilot last said; **"don't touch the flaps"** keeps its own hands off them; **"no, don't go around"** stops it reading the go-around back on the radio, and it tells you tower is expecting it.
- **The radio and intercom copilots work from one flight deck**: anything either is about to say or do is checked again the moment before. Your own call on the radio, tuning the radio yourself, a new instruction from ATC, a go-around, a phase change, a new flight or the sim reconnecting, and changing the copilot's mode each drop what no longer fits; the same words aren't said twice in a row, nothing goes out while you hold the push-to-talk, and what ATC is waiting for goes first (a readback, then a check-in, a call, a request). Every decision (heard, asked, done, dropped and why) is recorded for the replay.
- **Calls on request**: "request pushback", "get us taxi", "ask for the clearance", "tell tower we're ready" (the radio copilot makes them in assist or full mode; with the radios yours, it says who to call), "go around" (it tells tower when it has the radios) and "declare an emergency" (after your yes).
- **The autobrake is the copilot's to set**: "autobrake max / low / medium / off"; "turn on the autobrake" before takeoff asks "Autobrake max for takeoff?".
- **Back from a long pause** (two minutes or more), the copilot says where things stand: altitude and heading, the clearance, who you're with, and what ATC said meanwhile.
- **Head, tail and crosswind on the landing runway** are worked out from the wind and the runway, and the copilot's model can't give other numbers (it said 12 knots of crosswind with the wind straight down the runway).
- **The copilot is one person**: its model is given a fixed first officer (a name that goes with its voice, a base, years and types) and answers about itself the same way all flight.
- **When the radio copilot's frequency change doesn't take, or a check-in gets no answer**, you're told on the intercom; with no answer twice it goes back to the frequency it came from.
- **The destination's real weather**: LocalTC fetches the departure's and the destination's METAR (aviationweather.gov's free public service; only the airport codes are sent) every half hour. "What's the weather at the destination?" (or "at KJLN", "at Joplin", "at the airport" once you're on your way) is answered from it ("Joplin Regional wind 120 at 3, visibility 10, temperature 18, altimeter 30.01"), and the runway and approach to expect are chosen from it. Close in, the sim's own weather there takes over. Offline, there's no report, and ATC says the weather isn't available; a far airport's runway is then the one for calm wind.
- **Where an airport has no approach controller, the centre works the approach**: vectors onto the final, the descent and speed, "maintain 4,000 until established on the localizer, cleared ILS runway 13 approach", then "contact Joplin Tower".
- **"Requesting engine startup"** from a stand you taxi out of (a GA ramp) gets "start up approved, advise ready to taxi", with no push.
- **Departure turns you on course**: off on runway heading with no SID, radar contact comes with "proceed direct" the first fix of your route (or your destination when the route has none).
- **GA flights taxi to the GA ramp** ("taxi to the general aviation ramp via C, D, B"), the scenery's GA parking, never an airliner's gate.
- **"Requesting radio to the tower"**, "request frequency change to tower" and the like are asked for a frequency change; from a centre working the approach, it comes with the approach clearance.
- **ATIS source** (Quick Settings → ATC): **Hybrid** (the default) gives the airport's real ATIS where it has one (US airports, the FAA's digital ATIS), else LocalTC's ATIS from the airport's real METAR, else from the simulator; **Real-world ATIS** gives the real one where there is one and the simulator's otherwise; **Simulator only** downloads nothing. The real ATIS keeps its letter and runways in use, spoken in LocalTC's words. Real-world data never overrides what the sim is giving you: once you're at or near an airport, the sim's own weather there wins, and the ATIS says when the real report differs; a real runway with a tailwind in the sim's wind isn't used. Every ATIS shows where it's from and how old it is (in the radio log, and under the airport on the ATC tab).
- **A welcome**, once, the first time LocalTC starts (existing installs too): what to expect, and the recommended language model, voices and speech-to-text.
- **"Stop immediately"**: on the takeoff roll, still below 80 knots, with an aircraft about to be on the runway ahead, tower stops you.
- **Real-world data, each with its age, expiry and source** (EFB → Data; each on by default, cached, and recorded for the replay): the departure's and destination's **TAFs**; **SIGMETs and AIRMETs** (aviationweather.gov); the **weather radar** (RainViewer); **real NOTAMs** from the FAA's NOTAM API (a free key of your own: EFB → Data), which the ATIS and ATC work to in place of LocalTC's own notices (a runway or taxiway closed, an ILS, glideslope, approach lights or navaid out, birds); **TFRs** (the FAA's) and **restricted airspace** (openAIP, a free key); and **terrain** (free elevation tiles, kept for offline use) for the highest ground around. Keys are kept in the system's credential store, never in a file.
- **The EFB** (a new tab, the same on the phone): the **briefing** for each of the flight's airports (its METAR, TAF and NOTAMs, the ones ATC works to marked, and the ATIS ATC gives with where it's from and how old); the **plan** to type or edit, SimBrief's to import, and "Open in SimBrief" to make the OFP there with it filled in; **fuel and weights** (SimBrief's figures, or an estimate for the type from typical figures: the trip over the route, contingency, the alternate, the final reserve and the taxi, and the zero-fuel, takeoff and landing weights against their limits; an estimate says so); **alternates** near the destination with a long enough runway; the **airport** (runways, ILS, approaches, frequencies, the plan's SID and STAR) and its **gate map** (each stand free, occupied, yours or too small; click one to ask Airport Ops for it); the **copilot's checklists** (run one, answer, hold, resume, skip, as on the intercom); a **scratchpad** (notes kept by flight, in step with the phone; what looks like a clearance picked out and shown as yours, not the sim's, against what ATC gave); **Airport Ops**; your **documents** (PDFs, pictures and text in the EFB's folder); **achievements**; and the data services' keys (**Data**).
- **Charts from ChartFox** (EFB → Charts): connect your free ChartFox account once (signed in through the LocalTC account server, which keeps ChartFox's secret; your tokens stay in Windows' credential store), and each airport's charts are there by kind, the one for the phase of the flight first (the ground chart at the gate, the runway's approach on the way in), with your position on the georeferenced ones. "Chart data powered by ChartFox", for simulation only.
- **Airport Ops**: a gate asked for on the gate map goes through ATC's gate assignment (approved when it's free and fits; ground then sends you there, with a new route if it had given one), the turnaround's services (cleaning, catering, fuel, boarding, deboarding) from GSX when it's running (its own published variables) and the fuel from the sim's, not made up without them; de-icing at or below 3°C with moisture before the push, with your place in the queue; the airport's NOTAM closures; notes to Ops for maintenance or dispatch. Its messages are in the EFB, never on the ATC frequency.
- **Achievements**: first flight, readbacks, the IFR clearance, a flight by the book, landing where planned, on stand, a safe diversion, a hold flown, a go-around and back, a turnaround, and milestones from the logbook (airports, regions, types, airlines, flights, days in a row), each once, with exactly what met it; the smoothest landing as a personal best. A flight that broke a rule (an incursion, a takeoff or landing without a clearance, a low altitude alert, a conditional clearance not kept to) earns no flight-quality ones. A recording can be checked too.
- **The Live Map shows the weather and restrictions** ("Weather & areas"): SIGMETs and AIRMETs by hazard, the weather radar, TFRs and restricted, prohibited and danger areas with their levels and source; the hold ATC gave (its racetrack, fix and EFC), each reroute or direct as a line, and ATC's minimum altitude where you are.
- **Conditional clearances, kept and watched.** Every condition ATC puts on a clearance is kept as it stands (waiting, met, run out, not kept to, taken back) and watched, and what follows from it is said: in ICAO regions "behind the landing Airbus A320 on short final, line up and wait behind" (read back with the condition; the FAA never conditions a line-up) and "behind the landing ..., cross runway 27R behind"; in the FAA's, held short of a runway on the taxi for landing traffic and cleared across once it's by; "cross, expedite" with an arrival a few miles out; "cleared for takeoff, no delay" with one just beyond the margin, cancelled if you aren't rolling in time; the wake time behind a heavy that just departed the same runway, then "caution wake turbulence" (and on the landing clearance behind a heavy); "number two, follow the Boeing 737", and "reduce to final approach speed" when closing on it; "continue, traffic vacating" with the runway still occupied; "maintain 180 knots until five mile final", said again if you're well off it. Lining up or crossing before the traffic has passed is an alert.
- **Holds and the arrival sequence.** With more arrivals ahead than the runway takes in time, the weather below every approach's minimums, or the runways closed, centre or approach holds you at the arrival's last fix (the STAR's, else the route's): "hold at BLAKO, inbound course 160, right turns, maintain FL120, expect further clearance 1432, number five, delay eight minutes due to arrival traffic", read back. The hold's entry, laps and state are followed; a better place in the sequence or a new EFC is said; it clears you out of the hold when your turn comes or the reason is gone. "Request holding at BLAKO" gets one as requested, and "ready to continue" ends it. On the Live Map and the companion: the racetrack, your number and the EFC.
- **Terrain-aware vectoring.** ATC keeps you above the ground it knows from the terrain tiles (recorded with the flight, so a replay has the same ground): vectors and step-downs never below the minimum vectoring altitude along the new heading (1,000 ft above the ground within 3 miles, 2,000 over mountains), the arrival's altitudes above the minimum sector altitude around the airport, the first climb above it at a mountain airport, and "low altitude alert, check your altitude immediately, the minimum altitude in your area is ..." below it off the final approach.
- **Dynamic routing.** A quiet centre gives "proceed direct" a fix further down the route when it saves real miles; with a convective SIGMET along the route ahead it says so and approves deviations either side, with the fix to go direct to after it; the route through an active TFR or restricted, prohibited or danger area at your level gets vectors around it, then "proceed direct" once clear; "request deviation 20 degrees left for weather" is approved with where to go after; without a STAR, the descent comes with a crossing restriction ("cross BLAKO at 11,000"). Each amendment is drawn on the Live Map and the companion's.

- **The arrivals on approach's frequency are worked like you**: they check in ("Seattle Approach, Alaska 12, 11,000, information Bravo") and are told the approach to expect, get headings from where they are (the vectors you'd get there), are cleared for the approach and sent to tower, instead of only ever "descend and maintain".
- **A heading asked for in the air is given** ("request a left turn, heading 020, we're high"): it was only a request on the ground, and centre gave a hold instead.
- **Stats and metrics** (Settings (the gear) → Account; off by default): each flight's logbook line also keeps the
  northernmost and southernmost points flown, equator and date-line crossings, the fuel burned, the top ground speed,
  night takeoffs and landings, time in cloud, the coldest outside air and the strongest wind, and the dashboard's
  Stats page shows them with the rest of the logbook in numbers. Off, none of it is worked out, and the account's copy
  is deleted.
- **Every Wrapped**: the Wrapped tab opens any week, month or year back to the first flight, and "All weeks" (or
  months, years) charts the flights in each to pick one from.
- **The LocalTC Discord**: a button at the top of the window and in Support & feedback.
- **Attach anything to a support message** (Settings (the gear) → Support & feedback): a session export, logs or
  screenshots, up to 5 files and 25 MB, sent with the message.

### Changed
- **The departure line moves**: LocalTC's departures wait at the holding point for their real flight to take off a
  little over a minute at most, then go in their turn, a minute apart. Each waited for its real one, and one whose
  real flight was slow held the whole line (and you in it) for ten minutes.
- **Smooth stops in the queue**: an aircraft in line brakes to stop a gap behind the one ahead, and for you, instead of
  stopping dead from taxi speed.
- **Traffic on the ground follows the ground smoothly**: its height eases to the sim's ground instead of snapping to
  it every couple of seconds (aircraft twitching up and down, landed ones not sticking to the runway).
- **The copilot waits for ATC**: it doesn't talk over ATC talking to you (it still talks over other aircraft's chatter,
  and a warning is said at once).
- **Las Vegas-style runways**: a real ATIS's runway is kept with a tailwind up to 10 knots, as the airport works it,
  and your arrival runway is one departures don't use when there's one (26L, not 19R shared with departures).
- **The traffic moves like aircraft on the ground**: each turn is taken no faster than its radius allows and slowed
  for in good time ahead (a gentle sideways pull, a passenger's), then accelerated out of; the nose swings round
  instead of snapping to the next taxiway; and the last stretch to a stand eases in rather than crawling the final
  80 metres. Worked over the next 150 metres of each one's path only: light on the PC.
- **Callouts in their moment**: "hundred above", "minimums", "spoilers", "reversers", "seventy knots", "100 knots"
  and "positive rate" are said at once, over the radio if need be, or not at all. They used to wait for a quiet
  frequency, and behind tower's calls came up to 40 seconds late.
- **The copilot's routine calls in more than one wording**: checklist prompts, "yours to set", ten thousand, top of
  climb and descent, the transition, the APU, clear of the runway and others are said a few different ways, by every
  personality and by Neutral, and differently from one flight to the next. The calls you act on keep their standard
  words.
- **"Real" ATIS uses the real METAR too**: "real" and "hybrid" are now the same, the real ATIS, else LocalTC's from the
  real METAR, else the sim's weather. "Real" used to go straight to the sim's weather outside the US, so a far
  destination's runway came from a wind sampled hundreds of miles away.
- **Runways follow the traffic**: with the traffic all going one way, the ATIS takes its runway that way with up to 10
  knots of tailwind (5 before), so you aren't sent head-on into the live arrivals.
- **Tower gives the way off the runway at 100 knots** (75 before), with an exit you can still slow down for.
- **An airport's own stations first**: where the sim lists a sector or a neighbour first ("AIR NORTH" for a tower's
  north position, an air base's approach), ATC is now the airport's own ("<city> Tower", "<city> Approach"), and
  sector words (North, Arrivals, VFR) are left out of the callsign.
- **Middle Eastern controllers in a mix of Englishes**: Azure has no voice that speaks English with an Arabic accent,
  so where Arabic is spoken the stations are now cast from British, Irish, South African, Australian and Indian voices,
  as the region's international controllers sound, not British every one. Azure's experimental "AIGenerate" voices
  are left out.
- **The altitude call keeps coming**: "Altitude! 1,200 low" was said twice and then never again, all the way down. It's
  now said again for each further thousand feet, with the altitude you're cleared to.
- **A fuel shortfall is said early when it's past doubt**: the fuel projection waited for the last hour before landing
  (a long way out it's a guess). Now one that's short by more than any guess is said as soon as the cruise burn is
  known.
- **A big airliner gets a real gate**: where none of the scenery's gates is big enough by its own numbers, the biggest
  gates are given, not a remote stand on a cargo ramp. The airline's own parked aircraft are matched by their airline
  too, not only by their callsign.
- **The copilot flies a new altitude open on vectors**: given a heading by ATC (off the flight plan's path), the FSLabs
  Airbus's altitude knob is pulled (open climb or descent) once the new altitude is set, not pushed: managed descent
  needs NAV, and the aircraft stayed level.
- **The before start checklist comes before the start**: offered once the clearance is read back, or the push is
  approved, not as the aircraft is already being pushed back. The approach checklist is offered on the approach, not
  at the transition level.
- **The APU is started coming up to the gate**: close to the gate ground gave, or near the stands without one; never on
  a timer from the landing. An aircraft that doesn't show its APU's state isn't told "the APU hasn't come up".
- **"We should be with ... by now" after three minutes**, not one.
- **The copilot talks like a person when it's quiet**: small talk and questions in the cruise get a friendly sentence,
  never just "Copy."
- **Less of the same words**: controllers say things their own way more often (now and then another equally correct
  wording), other crews read back in their own words ("two six via charlie", "down to one one thousand", "over to
  tower"), and a centre answers a flight checking in level with "roger" or "radar contact", not "maintain flight
  level 320" each time.
- **"Fly present heading"**: already pointing the way approach wants, an arrival is told to keep it, not given its
  own heading's number as if it were a turn.
- **The turn onto a visual final comes in time**: given a turn radius ahead at an airliner's 25 degrees of bank, and the
  seconds the call and the readback take, so the turn rolls out on the centreline instead of through it.
- **LocalTC's traffic turns on the taxiways as a curve**, at taxi speed, not on the spot at each node; and a real
  aircraft taxiing picks up and loses speed at an airliner's pace, never faster than 30 knots off a runway.
- **The other flights on ground**: an aircraft already taxiing is handed to tower, not cleared to taxi out of the
  blue; one at the gate asks for its push first.
- **Controllers and the other pilots sound like people**: now and then an "uh" as they find the next thing to say ("United 318, uh, turn left heading 270"), the other flights' pilots a little more often, only where pilots really pause: after the station they call ("Seattle Approach, uh, Alaska 12, with you") or before their callsign at the end of a readback, never to start a call or in the middle of one. How often goes by the controller: a conversational one more, a strict or formal one hardly ever, and less on a busy frequency. Only in what's said (the radio log keeps the clean words), never inside a number, runway, heading or frequency, and never in anything urgent (a go-around, "stop", a traffic alert). Quick Settings > ATC > Natural speech turns it off.
- **The radio sounds like an aircraft's radio**, built the way the real one is: the speaker's boom microphone with the room or flight deck behind them, swelling between the words as the transmitter's level control lifts it; the AM transmitter's lopsided clip on the peaks; the narrow airband channel, boxy in the middle; the carrier's fading and the receiver's hiss, more of both for a distant aircraft (each of the other flights comes through a little differently, from its own flight deck); a click and a moment of carrier before the first word, and the squelch's tail when it drops. Your push-to-talk clicks when pressed, and the receiver rushes when you let it go.
- **Approach's speeds only on vectors**: none while you fly a STAR (its published speeds are the ones), 210 on the downwind and base, 180 only for traffic landing ahead, and never faster than the STAR's last published speed (the sim's navdata).
- **The copilot does a switch first and says it after**: "Ten thousand. Seatbelt sign off." comes once the sign is seen to go off; one that doesn't move is asked of the pilot ("I couldn't get seatbelt sign off from here. Can you do it?", "I couldn't set 8,000. Can you set it?"), not "sent, but I can't see it. Check it."
- **A visual approach's last vector is the final itself**: "turn left heading 170, cleared visual approach runway 16L", given as the turn onto the final has to start, not a 30 degree cut ("heading 203"). One that joins the final by itself first is cleared there.
- **The approach is the one the ATIS gives**: the real ATIS's approach is read for each runway ("ILS RWY 27C APCH, VISUAL APCH RWY 28C", "EXPECT VISUAL APCH RWY 16L"; of "ILS, RNAV, or visual" the visual in good weather, else the ILS) and ATC works to it; it was read, then ignored, and every US arrival in good weather expected the visual. LocalTC's own ATIS (no real one) goes by the weather, the wind too: gusting 25 knots or more, the ILS. A real ATIS more than 90 minutes old is set aside.
- **The approach frequency is busier**: another flight can be heard again on the same frequency after a couple of minutes (a descent, a turn, a speed, the handoff), not once only.
- **The 777 is the "triple seven"** in the copilot's hello, not "the seven-seven-seven".
- **Ground hands you to tower on the way to the runway**, about 300 m from the hold short with no runway left to cross, not only at the hold line (IFR; VFR as before). Tower then says "continue taxi, hold short" until you're there.
- **No "thanks" from ATC**: the controllers' acknowledgements and the model's wording leave it out ("start up approved, thanks", "taxi to runway 24R via F, B4, and B, thanks").
- **No "one thousand to go"** from the copilot before each level-off.
- **Flap and gear overspeed** said again every 45 s while it lasts, not every 15.
- **Why the gates are empty**: the departures due at the gates (45 minutes before they push) need a free OpenSky or AirLabs account (EFB > Data); without one, the traffic's status says so instead of leaving the gates empty without a word.
- **LocalTC's traffic moves smoothly further out**: written to the sim every frame or so to 15 miles (it was 3), and many times a second to 60; traffic five miles off in the cruise stepped along twice a second.
- **The destination's real ATIS fetched every minute** within 300 miles of it, so the copilot reads out the latest one on the way in.
- **The departure frequency is optional** in an IFR clearance readback: misheard or left out, it holds nothing up.
- **ATC waits for your readback** before talking to the other flights (tower cleared another for takeoff over the pilot's readback of a handoff), and a call it couldn't make is made later instead of dropped.
- **No "call for the clearance when you're ready"** from the copilot, and its reworded lines never start with "roger" or "copy" to nothing.
- **"Field in sight" before the aircraft can fly the visual** (on the wrong side of the field, heading away) gets "expect the visual, vectors to final" and the vectors go on; the turn onto the final clears the visual. It was cleared there and then, handed to tower, and nobody turned it in.
- **A GA arrival's parking spot fits it**: a business jet isn't sent to a light aircraft's tie-down.
- **LocalTC's traffic** flies and taxies with its engines running (the aircraft were cold and dark, gliding about), with its nose along the way it's going on the ground.
- **The radio is the frequency you're on**: changing frequency cuts what was still being said (or waiting to be) on the old one at once; keying your microphone stops what's being said on the radio; the copilot's intercom is its own channel and talks over the radio when it has to.
- **Approach's headings to the degree** (a 30 degree cut onto the final is 037, not 040, and joins the final as it should), and the first vector to an aircraft already pointing about right is the heading it's on ("fly heading 186"), not a four degree turn.
- **The copilot doesn't call traffic**: telling you about other aircraft is ATC's job.
- **The FSLabs Airbus**: the copilot pushes the FCU's altitude knob once a new altitude shows in the air (the climb or descent managed) and pulls the heading knob once a heading shows (flown, not just set); it works the overhead's seat belts switch; and its gear lever (the lever's two click codes are the other way round in the two cockpit models: a control that doesn't move is tried with its other code).
- **Parked airliners are always in an airline's colours**: with none of the airport's airlines installed in that size, another airline's, never FSLTL's white one.
- A real ATIS is looked for every five minutes (a new letter is used soon after it's out).
- **LocalTC's traffic has its own section** in Quick Settings (Traffic): its master switch, the scheduled departures at the gates, ATC controlling them, the runways following the traffic and other flights on the frequency, together.
- **Controllers sound of where they are, worldwide** (Azure): Frankfurt's speak English in a German voice, Tokyo's in a Japanese one, Sao Paulo's in a Brazilian one, where Azure has a voice for the region; the nearest English otherwise.
- **The copilot** works the iniBuilds A330-300 too, sets both altimeters by their knobs and the transponder to TA/RA, calls the transition from where the aircraft is, switches the seatbelt sign itself at 10,000 ft, says "one thousand to go", waits for the push to finish before asking for taxi, and no longer asks back a clear flaps call or the ATIS's own altimeter.
- **ATC** never repeats a handoff you read back, gives the climb to a flight checking in level below it, gives the airport's wind (not the wind aloft) in the landing clearance, and keeps a big aircraft off narrow taxiways on the way to a stand its wings fit near its airline's own.
- **LocalTC's traffic**: the departures due wait at gates 45 minutes before they push (a free OpenSky or AirLabs account), an arrival the receivers lose is landed and taxied to a stand, business jets (not Cessnas) on a hub's GA ramp.
- **LocalTC's traffic follows the real flights 30 seconds behind**, always between two positions known: the step from the ground into the air and back is as smooth as the rest, and what each does next is known in time for the controllers to tell it. Ground, tower and delivery now talk to the real flights as they do things: the clearance to its destination at the gate, push and start, the taxi out on the real taxiways, line up, takeoff, the landing clearance and the taxi in. The chatter no longer talks to aircraft that aren't there.
- **The gates have only the real aircraft**: no terminal full of made-up ones at six in the morning (only the cargo and GA ramps are filled; `[traffic] fill_gates` puts the old behaviour back). An arrival stays on its stand 45 minutes, or until it's heard pushing back for its next flight, then goes.
- **The copilot doesn't call "V1" or "rotate"**: it isn't flying. It calls "gear up" and raises the gear right after "positive rate", yours or its own.
- **No more "in cloud at 2 degrees; engine anti-ice?" questions.**
- **The copilot sets an Airbus's altitude knob to managed** once the new altitude shows (the A350's and the iniBuilds A330-200's knob pushed), and its own baro to STD by the knob (pulled) and back to QNH (pushed).
- **No "still level below" calls on a SID**: below 10,000 ft on the departure, its level-offs are the procedure's.
- **A taxi out given a new route when a new ATIS turns the runway round**, with a tailwind on the old one.
- **The ATIS is the real one wherever there's a real report**: the airport's real ATIS (US airports), else LocalTC's from the real METAR, however old; the sim's weather only where there's no real report at all. (The sim's weather, once seen at the airport, used to win.)
- **ATC may answer beyond what the sim tells it, by default** (Quick Settings → ATC → "Let the model answer beyond the sim's data"): its answers may use what it knows itself; it still never gives an instruction that way.
- **The copilot works the seatbelt sign**, and takes "standard", "set standard" or "STD on your altimeter" for 29.92. Your own light calls ("taxi lights on, strobes and beacon on") get one "Check." instead of "Your side." for each light.
- **The iniBuilds A330-200 has a profile**: the copilot turns its FCU's heading, speed, altitude and vertical speed knobs and its seatbelt switch by the aircraft's own controls (the sim's autopilot events didn't reach them: "heading 130 didn't take" every time). Not yet tried in the sim.
- **Other flights checking in with a centre are answered as you are** ("radar contact, maintain FL370", now and then a step climb), not "roger" every time.
- **Parked aircraft only once you're on the ground**, at the airport you're at, slowed below 40 kt, one a second, nearest first: none at the airfields under you in cruise, and none appearing while you're on final.
- **The other flights' pilots on the frequency speak in the voices on this PC** (Kokoro or Piper), so the cloud voice's characters go on ATC and the copilot, not on chatter. A setting under the Azure key (Kokoro and Azure: "Other pilots on the frequency in this PC's voices", on by default) puts them back in the cloud voice.
- **Numbers are put into words before any voice speaks them** (frequencies digit by digit, "niner", runways, flight levels, callsigns and taxiway letters in the phonetic alphabet), the same for every voice, so none reads "119.2" or "FL350" its own way.
- **A voice failing never stops ATC**: a line no voice could speak stays text, and the next is spoken.
- **The copilot talks less, and only when it should.** No more prompts for the briefings and the clearance after you've said "later" (or "not now", "quiet"): its suggestions wait a quarter of an hour, while the callouts and warnings carry on. No ATIS read out unasked (it still sets its side of the altimeter), no "they're waiting for a readback", no "autopilot's available", no lights asked about one by one. A "check", "roger" or "yep" gets no reply.
- **Real checklists, and none made up.** The copilot reads the aircraft's own normal checklists: the add-on's own when it's installed on this PC (FlyByWire's A32NX and A380X and Headwind's A339 from their EFBs, the Synaptic A220's, the sim's own checklists of an aircraft that has them, like the 787), else its family's normal checklist (the Airbus A320 family, the Airbus widebodies, the 737, 747, 777 and 787, from the manufacturers' published normal checklists). An aircraft without either gets none: asked for one, the copilot says so. Each is offered when it's due (the beacon on: before start; the engines started; the taxi; lined up; after takeoff; leaving cruise; the transition; landing; after landing; parking), or read straight away (Settings → Copilot → Checklists: offer, run, or only when asked), in one of three ways: **challenge and response** (the default: it asks each of your items and waits for your answer, checks it against the aircraft and holds on one that isn't right; its own side, the seatbelt sign, the transponder and its altimeter, it answers and sets itself), **read** (it reads each line and says what's wrong, nothing waits) or **full automatic** (as read, and it sets what it can, with the actions the aircraft's own checklist gives its copilot). "Hold the checklist", "resume the checklist" and "skip" work while one is read. Each checklist's state is sent to the app and the companion, and recorded for the replay.
- **The copilot only says what it knows.** Its language model gets the aircraft's position, the autopilot, the localizer and glideslope, the autobrake and what it can't see (the weather radar, outside), and every reply is checked against them: one claiming the autoland is armed, that we're on the glideslope, that the spoilers or autobrake are set, naming a place, or saying "we'll be fine" without the facts for it isn't said ("Can't tell that from here." instead). What you tell it you did ("I've deployed the speedbrakes") is acknowledged, never taken as a request, and a command it reads must name the thing ("auto brake off" is no longer the autopilot).
- **Only the copilot's own talk is put in its words**: callouts and warnings keep theirs (reworded, "moderate turbulence" had become "turbulence ahead").
- **The copilot's fuel calls**: the fuel against the plan's block is checked when the engines start (an add-on's tanks are often filled after the flight loads), and said only when it's off; the cruise burn is measured over level flight only and the descent counted at its own burn, so a level-off no longer projects "we'd land with 0".
- **A switch that doesn't take is said once**; if none of the copilot's own ever take, it stops reaching for them and says so. A single control that never moves for it, with the aircraft's reading never moving either (an A350's autopilot knobs), is left to you after two tries ("My altitude inputs aren't reaching this aircraft. I'll call them; you set them."), and its callouts no longer say "set" for what it didn't set. A reading that has never moved in an aircraft without a profile of its own isn't believed: "flaps up" is sent, not answered "flaps are already up" (the A350's flaps read up at flaps 1).
- **In full mode the copilot waits for the crew at the gate**: after the clearance it asks for push and start once the beacon is on (or you ask), and for taxi once the taxi light is on (or you ask), instead of calling "ready to taxi" from the gate. A pushback or taxi you started yourself counts as ready. Its check-in says "level" when a clearance higher or lower has gone unflown for five minutes (five hours of "35,000 climbing 37,000" at 35,000), and the copilot says when you're still level below (or above) the cleared altitude.
- **Step climbs are always your call**: the plan's step climb is suggested ("Want me to ask?"), never asked for by itself (it asked for the plan's FL370 with the flight meant to stay at FL350); a no and none are suggested again that flight.
- **The copilot's fuel predictions** start only in the last hour before the destination (from a long way out they were guesses: "we'd land with 0 pounds"), stop when you say they're off ("your fuel prediction is off"), and the fuel against the plan's block is checked once the fuel has stopped going up after engine start (a refuel still running read "120,800 pounds under the plan's block").
- **No engine anti-ice prompt at -40 °C and colder.**
- **A copilot failure never stops ATC**: an error in either copilot is logged and recorded, and the next event carries on.
- **Reminders that no longer apply aren't said**: a heading or speed reminder after ATC gave a new one, "gear up" after you called it; the assigned speed isn't nagged once cleared for the approach. Turbulence is called at most every ten minutes, and "smooth again" after two calm minutes. A step climb is asked for only once checked in with the new controller. The taxi speed call starts at 5 knots over the limit.
- **The app clears the last flight** 10 minutes after it ends (the map, the aircraft, the radio log and the flight's details), and opens clean: a flight plan that's been flown isn't loaded again.
- **Replays follow without the map going grey**: Follow moves the map only when the aircraft nears the edge and zooms in animated half steps, so the map's tiles stay loaded (a new zoom every frame had them reloading endlessly, worst on a phone); and it keeps your own zoom when you zoom in or out while following (the mouse wheel zooms on the aircraft then).

### Fixed
- **"Fair enough" and "I know" quieted the copilot** for 15 minutes when said in a sentence: the cockpit preparation
  checklist asked for was never read out, and the takeoff had no callouts. Now only "shut up", "not now" and the like
  on their own quiet it, and a checklist asked for or a takeoff callout is said regardless.
- **"Going around" in conversation** at the gate was taken as a go-around call.
- **The stock A320neo V2**: the copilot's APU start, STD at the transition (both baro knobs pulled, not "standard set"
  with QNH 1013 still in) and the managed climb (the altitude knob pushed after setting it) now use the aircraft's
  own controls; its spoilers, which never read armed, are the captain's word on the checklist ("they are armed,
  continue" goes on past an item held); its false stall warning at 151 knots on final no longer brings "speed, speed".
- **"Hold position" read back** was taken for "ready for departure", and ground sent the flight to tower.
- **"Contact tower" in the queue**: stopped near a runway's ILS critical-area line, ATC took it for the holding point.
- **"Reduce speed to 180"** was said to an aircraft already slower, on final.
- **The low altitude alert** went off at the altitude ATC had given, and on a visual approach.
- **"Contact ground when ready"** after the clearance no longer waits for a readback.
- **A gate asked for** ("can we get Echo 9 as our gate?") was taken for a wrong readback; one the scenery doesn't have
  now gets the nearest of its letter, said so, instead of a gate across the airport.
- **Another aircraft heard while you transmit**: a line of chatter finished just as you keyed the microphone was played
  over you.
- **A landing aircraft looping back up the runway**: taken over on its rollout, it went back to where the late live
  reports had it and round through an exit behind it. It now carries on from where it's shown.
- **An aircraft hanging in the air**: one whose live reports stopped stood still at 4,100 ft for eight minutes. One
  shown standing still in the air is now taken away.
- **Departures to a closed runway**: an aircraft crossing a runway was taken for one lined up on it (Seattle's closed
  16C was given to departures).
- **The New Flight window's X** didn't close it (the empty destination field stopped it).
- **Live aircraft pushed back from their gates for no reason**: one standing at its gate was pushed back as soon as the
  receivers showed it at 2 knots, which their positions do at a gate; and an arrival LocalTC had parked was pushed
  back when the real one, still taxiing in, moved on. Spawning at an airport, half its gates pushed back. Now a live
  aircraft pushes back only when the real one is first heard taxiing out from here, or is seen moving well off its
  stand (20 metres) on a departure; one that arrived stays at its gate for its turnaround.
- **The FlyByWire A380X's altitude and APU**: the copilot's altitude was set but read back from the wrong variable
  ("I couldn't set 8,000", then "my altitude inputs aren't reaching this aircraft"), and its APU start used the sim's
  event, which the A380X ignores. Both now go through FlyByWire's own (the APU's master and start buttons, its bleed).
- **Traffic calls saved up for when you tuned in**: the controllers' calls to LocalTC's traffic waited until you were
  on that frequency, so tuning ground brought four "ready to taxi" in a row and then silence. Each is now said within
  45 seconds of when it happens, or not at all, as on a real frequency.
- **A landed airliner crawled down the runway**: LocalTC's traffic braked to 8 knots straight after landing and rolled
  two kilometres to its exit that slowly, with you on final behind it. It now brakes to reach its exit at turn-off
  speed.
- **"Go around" said again on the rollout**: a go-around you didn't take was repeated after touchdown. Once you're on
  the ground it's dropped.
- **A descent far from the destination was taken for the arrival**: starting down without a clearance 20 minutes or
  more before the top of descent now gets "check altitude", not "descend via the arrival".
- **The Live Map's route ended on the planned runway**: with ATC's runway another, the route now turns in to its final.
- **Crosswind at the destination**: "how much crosswind is there at ...?" now gets the wind there and the crosswind on
  the runway expected, not "information not available".
- **Small slips in ATC's words**: "there's Boeing 777 stopped ahead" now has its "a", and a question no longer ends
  "?." ("how do you read?.").
- **The ATIS fetch's log** said "METAR ... not fetched" for an ATIS; it says ATIS now, and US-only sources are no
  longer asked about airports elsewhere.
- **A seaplane runway was the runway in use**: an airport's water runway (the sim names some just "08/26") was chosen
  for an airliner: "expect visual approach runway 08", in the water. Water runways are never ATC's runways for a
  landplane now, and the Live Map leaves them out.
- **A real ATIS's runways without their sides**: "LNDG/DEPG RWYS 9/27" read no landing runways, and "9" found none of an
  airport's 9L and 9R. Both are read now.
- **Drawn notices against a real ATIS**: LocalTC's own made-up notices closed a runway the real ATIS was departing on.
  With a real ATIS, only real notices count. The weather in its remarks isn't the weather either: "SHRA DSNT"
  (showers in the distance) was read as rain on the field.
- **"Advise when able to proceed direct" a fix behind**: a deviation's fix already flown past ends it, not a question.
- **Words nobody said**: Whisper's captions out of a second of noise ("NASA Jet Propulsion Laboratory, California
  Institute of Technology") were heard as a call, and ATC answered.
- **An approach facility named by its code**: a scenery's "NCT APPROACH" was "Nct Approach"; the US TRACONs it names
  by their codes are called by their names now ("NorCal Approach").
- **"Read back" shown for clearance's "contact ground when ready"**, which needs no readback: the next step is shown
  instead.
- **LocalTC's traffic landed above the runway**: it flew down to the airport's elevation, not the runway's, and floated
  along it.
- **The same aircraft twice**: a real aircraft at the gate and its flight in the air, or one heard under two codes, were
  both shown. The one flying is kept and the one on the ground taken away; otherwise the real one, or the one shown
  first. An aircraft taken away while the sim was still making it is removed once it appears.
- **The copilot's "FL three-four-zero"** was turned away as leaving the flight level out.
- **Vectors onto the final**: on a base a little more than square to the final (approach's own heading, 108 degrees off it), the turn onto the final never came, and the flight went through the centreline and was sent back the other way ("turn left heading 306"). The turn in now comes in time for the whole turn, and a flight through the final is turned back onto it from the side it's on.
- **Taxi guidance after an update showed no arrows all flight**: the arrows' new package was put in the sim's Community folder with the sim running, so the sim had the old one with its files gone. LocalTC now says so when the flight starts: restart the sim.
- **LocalTC's departures queued nose to tail**: each gave way only to you, so they all ran onto the same hold short; now one stops behind the one ahead.
- **"Direct V-A-L-L-I"** (a fix spelled out) is VALLI, not "cleared direct V".
- **Out of the hold when you say you're done with it** ("we don't need the holding pattern anymore", "we're back on track, can we continue"): it got "copy that", or the hold said again, and the hold stayed.
- **ATC stopped on a convective SIGMET 100 miles or more ahead** (the distance couldn't be said in words).
- **No whispering voice**: one of Kokoro's voices whispers, which on the radio sounded awful; it's out of the pool.
- **A microphone sending no audio at all** (a USB microphone's stream stuck in Windows) is said so, with what to do (unplug it and plug it back in), instead of only "push-to-talk too short for speech" on every press.
- **Other flights talked over your exchange with ATC**: while ATC was still working out its answer to you (a model's answer takes a few seconds), the traffic got its own calls; and they came while you owed a readback. They wait for the answer and for your readback now (a minute at most; a go-around doesn't wait), and an exchange's lines come in turn: the other pilot's readback appeared in the radio log before the controller's words had been heard.
- **A long readback lost to the speech-to-text**: a 22 s clearance readback came out as "United 318, A15, A15, A15, ..." (caught on the airport's taxiway names it's given), was thrown out, and ATC asked "how do you read?". It's heard again without them.
- **LocalTC's traffic on the ground is LocalTC's own**, as MSFS's live traffic does it: the live positions are used in the air only. One heard on the ground is put on a stand LocalTC picks (never where it's reported: departures jumped about the apron, into your path and back). When the real one pushes, LocalTC's pushes back, starts, taxies its own route to the runway (giving way to you, never across your runway), holds short until the real one has gone and your runway is free, takes off, and follows the live track again once up near it. An arrival low on final is landed, turned off and taxied to a free gate by LocalTC, and stays there until the real one pushes for its next flight.
- **"Stop immediately, traffic on the runway" on your takeoff roll** for one of LocalTC's own: a real flight was made where it was reported, rolling on your runway, and taken away at once. Nothing is made at a reported ground position now.
- **"Cleared direct KDEN" in the cruise with a STAR filed**: SimBrief's route ends with the airport as the STAR's last fix, and the centre's shortcut took it for a fix down the route. Never the destination, nor into the filed STAR.
- **The gate showed as yours before you'd asked for one**: ATC picks the stand early for itself (the runway exit on its side); the app, the map and Airport Ops show it once ground gives it or the gate map's request is approved.
- **Flights weren't saved to the logbook (or the dashboard)**: the real-world data's background loop never ended, so a flight's end waited on it until the app gave up and cut the flight off before its logbook line was written. The flight's end no longer waits on anything for more than a few seconds, the line is written whatever happens, and it's kept up to date every minute during the flight, so closing the app (or it crashing) mid-flight still leaves it. When the app starts, a flight with a recording but no line gets one from its recording (the flights lost since 14 October come back), then goes to the account like any other.
- **The logbook map**: every route is one unbroken line from its airport. Where the routes go all the way round the world, the map is cut where the fewest of them cross, and a route over the cut runs on to its airport drawn again there. The busiest airports' dots no longer grow so large, and an airport's visits count landing there (or a first departure), not flying in and out again as two.
- **The FSLabs's squawk**: its CLR takes one digit off, so after one CLR, 1200 became 1204 and 4-7-0-1 went nowhere. It's pressed once a digit now, then the code typed.
- **The copilot and "don't forget"**: "Don't forget to set your altimeter to 30.39" was taken as "don't touch the altimeter". "No, change it to 30.39" was turned away for not saying "altimeter", and the number 30.39 for not being said. A command the model read and couldn't check is asked ("Seatbelt sign on, confirm?"), not replied to as done ("Seatbelt sign on." with nothing done). "Seapelt signs" is the seatbelt sign.
- **"We're cleared to push; parking brake's still set"** came as the push finished and the brake was set. The checklist's "parking brake" answered "off" during the push, as the aircraft showed it, held the checklist; it's the captain's answer now.
- **Tower held a departure short of 24R for a 737 rolling out on 24L**: a final was taken as a mile wide right up to the threshold, so an aircraft 1,600 m to the side, on the parallel, was "landing" on this one. A final is narrower close in now.
- **"Severe turbulence!" through a TCAS resolution**: the g from the aircraft being flown about isn't turbulence (the climb stopped and started again: not counted). "Still level at 15,700" came the second a climb levelled; level for two minutes now.
- **"Request frequency for tower"** after a missed handoff was taken as its readback; it gets the frequency again.
- **The taskbar called the app "Python"** (its menu, with Python's icon): the shortcuts now carry the app's id, so Windows names it LocalTC (from the next install).
- **The FSLabs's APU** read from the aircraft's own variable: the sim's APU reading stayed at 0, and "APU hasn't come up" was said with it started.
- **The departure runway from a real ATIS that lists landing and departure runways apart**: Las Vegas lands 26L and 1L and departs 1R and 1L; 26L, the first landing runway, was given for the takeoff (with a crosswind caution) and the flight plan's 01R refused. The ATIS's departure runways now, the flight plan's first if it's one of them. "1L AT BRAVO", "1R FULL LENGTH" are read as runways too. "Request departure 01L" at the gate is a runway request.
- **Vectors in the mountains**: vectored off an arrival it was descending via, the aircraft was taken as already cleared to the arrival's bottom altitude, and no step down ever came (12,000 ft all the way to the localizer). The "too high, out on a downwind" call flipped at its line, so the headings went base, downwind, base. "Maintain 180 until five mile final" came 30 miles from landing on a downwind abeam the field.
- **Tower cleared a runway at another airfield** ("runway 18W", a seaplane base's) to an arrival that had flown on past the destination: only the destination's runways now.
- **A balloon on short final was a go-around**: 700 fpm for six seconds, low and slow with the thrust up, had tower give missed approach instructions and the landing flagged as without a clearance. A go-around climbs hard or for a while.
- **"Request I for to Orlando as filed"** (IFR, as speech-to-text writes it) is an IFR clearance request, not a question about the ATIS.
- **The copilot's checklist**: answered with what the aircraft shows ("one plus F" with the plan's 2) it's the captain's call and goes on (held, the answer went unheard and it never moved again); "can we continue the checklist?" asks the held item again (the language model had said "complete").
- **The copilot forgot an altitude**: the call that sets a new altitude waited for a quiet frequency and expired behind a busy centre's other traffic; one that sets something waits longer now, and not for the quiet gap.
- **The FSLabs's squawk**: typed after CLR and slower (the keys didn't take at 0.15 s apart).
- **LocalTC's traffic**: a source that keeps timing out is left alone a while (adsb.lol, 500 times in a flight); a feed that's down isn't every arrival out of the receivers' sight (each was "landed by LocalTC", then heard again, then landed again: a jump each time); one stopping for you doesn't stop and start every two seconds.
- **A centre taking a flight straight from tower turns it on course**: off on runway heading with no SID and no departure controller, the centre now says "proceed direct" the route's first fix, as departure does; it was left flying runway heading.
- **One centre all the way**: handed by tower straight to a centre, the flight was never passed on to the next one. Each centre now hands it to the next along the route.
- **"Check altitude" straight after a descent at pilot's discretion**: an altitude reached once on the climb counted as reached when it was given again for the descent, so a flight still level at cruise was told to check its altitude. It's to be reached again now.
- **Approach taking an arrival too late**: where the destination's approach area is small, a fast arrival was handed over only inside it (30 miles out, still at 11,000 ft and 300 kt), with no room left to get down. It's handed over in time for the descent it still needs (three miles a thousand feet, and some to spare).
- **"Follow the 777 on a one mile final" for a parked aircraft**: an aircraft standing still that the sim reports as a few feet off the ground was taken for an arrival ahead, and the landing clearance waited for it to land, until 100 ft. Nothing standing still is traffic on final now.
- **Tower sending the flight to the departure airport's ground**: at an airport with no ground controller, tower's handoff after landing fell back on the other end's ground frequency. Tower gives the taxi in itself there now.
- **ATC back at the departure airport after landing**: speeding back up on the runway to a far exit was taken for a takeoff, then a rejected one, and ground answered with the departure airport's runway, taxiways and frequency. A takeoff after landing needs a real takeoff roll now, and the destination stays the airport until the aircraft is off the ground.
- **A frequency named for an airport hundreds of miles behind**: a centre's frequency showed as the departure airport's tower when they share it; an airport's tower, ground or clearance more than 80 nm off in the air (approach and departure 200) isn't the one on the frequency.
- **ATC and the other flights with the sim paused**: no calls to the other flights while it's paused, and "how do you read?" no longer comes the moment it's unpaused (the pause isn't silence on the frequency). No call to another flight while you're transmitting.
- **LocalTC's traffic**: an airliner held still in mid-air for minutes (a source re-sending a moving aircraft's last position with a new time) and then dived to where the real one was; one taxiing eased backwards along the taxiway when the reports lagged (it now slows or waits for the real one); one taking off jumping 600 ft between two reports; a big correction on the ground sliding across the apron (out of your sight it's put there; in sight it's taken slowly); a flight taken away and made again cleared to taxi a second time.
- The airport box's "CLEARANCE_PRETAXI" is "PRE-TAXI".
- **The EFB's briefings reach the phone.** The companion's EFB said no flight was running during one: the airports' weather and NOTAMs were fetched once at the start, before LocalTC knew the airports (then not for 15 minutes), and once fetched were never sent on, since the update was taken for no change. They're fetched the moment the airports are known or change, and sent.
- **ChartFox charts load in the EFB** (and on the phone): a chart opens from its file (an image or the FAA's PDF), not ChartFox's web page, which left it blank.
- **Proper parked aircraft at big airports.** A large ramp spot at an airline airport is a remote airliner stand (Haneda's scenery calls its remote stands GA ramps): it gets an airliner of its size in one of the airport's airlines' colours, not a Cessna or a Diamond. A hub's GA ramps get business jets or stay empty, never light aircraft; those are for small fields. A new switch (Quick Settings → Traffic) fills the gates the departures don't take with parked airliners too.
- **LocalTC's traffic pointing its nose at the ground on takeoff**: the sim's pitch and bank are the other way round; climbing aircraft now pitch up and bank into their turns.
- **Taxiing traffic swinging left and right**, and turning round while pushed back: on the ground the nose follows its heading.
- **Tower clearing other aircraft onto your runway** while you were cleared for takeoff (one at 140 knots into your roll), and LocalTC's aircraft left sitting on your runway ("stop immediately, traffic on the runway"). One on it as you get the runway is taken away.
- **Tower's "hold short, traffic landing"** said for a departure: "traffic departing" when you're the one taking off.
- **Departure handing you to the centre at 1,500 ft**, before your check-in: it waits for the check-in, and for 5,000 ft near the field.
- **The copilot checking in again and again**, then saying "no answer" and going back to departure: a check-in ATC already heard isn't made again, and a controller who spoke since counts as an answer.
- **ATC ignoring a check-in** after you'd been on another frequency, and answering a later one with "roger": back on a frequency, a check-in is answered as one.
- **"Transition, standard" without setting it**: a QNH of 1013 reads 29.92 and was taken for standard already. Standard is now set at the transition.
- **Taxi routes with link taxiways' stubs in them**: "A, A6, A, A5, A, A3, A1" is "A, A1".
- **The microphone stopping mid-flight**: after hours its stream can stop sending without an error, and every transmission was the same 0.3 s of silence ("can't transmit anything"). It's reopened at the next press.
- **A long transmission lost**: a 21 s readback with a long vocabulary prompt asked speech-to-text for more than it can hold, and failed. The prompt is shortened to fit.
- **Ground at the destination using the departure airport**: stopped with the brake set on the way in, a request for a gate got the departure airport's runway, taxiways and altimeter, and a second one "unable". Stopped after landing is the taxi in: the request is for a stand at the destination.
- **The ATC engine stopping over and over** on another flight's callsign ending in two letters (one in every few chatter calls over the ocean).
- **"Hold position, taxi clearance required" at the gate**: the sim's ground speed with the parking brake still set (getting ready to push) was taken for taxiing.
- **The copilot set standard on the approach** after setting the QNH: a bump through the transition altitude at a level-off counted as climbing through it. Only a climb-out (or a go-around) does.
- **"QNH" and "ILS" read as the phonetic alphabet** ("quebec november hotel", "I lima sierra"): said as letters.
- **Readbacks taken as wrong**: a fix spelled out ("direct K, E, B, G, O") and "121.0 to Montreal Ground" heard as "121.02".
- **ATC's own words turned away for the script's**: "contact departure 120.42" in a clearance, "direct KEBGO" for "proceed direct", the callsign in the middle of a reply, "no problem", a taxi route with its holding point named first; and no thank-you "for the help" the pilot never gave.
- **The copilot's own words turned away** for writing a number in words ("six thousand", "four-seven-three-two").
- **"Ceiling 0 overcast" and low visibility operations in the ATIS** on a clear day: the sim's "in cloud" on the runway isn't a cloud layer.
- **LocalTC's traffic making and removing the same aircraft every 2 s**: an arrival out of the receivers' sight far from you was landed, taken away for the distance and made again. Only one close by is landed.
- **Changing a setting during a flight works again** (choosing Real-world ATIS, for one, gave an error and wasn't kept).
- **LocalTC's traffic stopped** for the rest of the flight the first time tower held a real departure short for you.
- **LocalTC's traffic looks natural**: a new aircraft appears where it is and carries on from there (it flew off on its own while the sim loaded it, then slid back); each live position is eased in slowly enough that it never looks faster or slower than it is (the two free sources' clocks put them a few seconds apart, and the aircraft surged back and forth); a few reports missed no longer stops one in mid-air.
- **LocalTC's traffic turns like an aircraft**: it rolls into a turn and out of it at an airliner's roll rate, banks as far as the turn takes, and its nose points the way it's going, on a taxiway too (it turned on its heading alone, wings level, then snapped to a bank).
- **An arrival taxiing in stops on its stand's marker**, facing the terminal, instead of driving on into the building when its transponder went off at the gate; on the ground, one is carried on past its last report a few seconds at most.
- **Departures held short for you go one at a time, the way you went**: four were cleared at once, two of them down the runway the other way, with eight calls in a row on tower.
- **Fewer dropped frames with LocalTC's traffic**: 40 parked aircraft at most by default (it was 80), made one at a time (all at once stalled the sim while it loaded their textures), nearest you first, and drawn with a handful of models over and over instead of a new livery for each.
- **"Gear up didn't take"** when it had: some airliners' gear handles take seconds to show it (the Headwind A330's took 4), so the copilot waits for the handle or the gear moving.
- **"Request clearance to Lisbon as filed"** got "copy" and a made-up pushback: "clearance" was taken for the station's name (Los Angeles Clearance) and the request turned away. A reply in the model's words can't give an instruction ("hold short", "pushback", "tail left") any more.
- **Noise turned into words**: 0.8 s of noise came back from speech-to-text as "A,B4, A5, A7, ..." after 28 s, and ATC answered "copy". Speech-to-text is never given more words than the audio could hold, a few words over and over is dropped, and a call neither speech-to-text nor the model could make out gets "say again".
- **A SID read back in pieces** ("via the OSH, NN1 departure") is the SID, and "expect FL330 26 minutes after departure" is no SID: a right clearance readback got "negative".
- **The model's words for a clearance with "two six minutes"** were turned away for adding 26, and the script's said instead.
- **ATC's model replies are spoken right**: "oshnn one departure", "flight level three three zero", "runway two five right", "eight thousand" (they were "OSHNNone", "FLthree three zero", "two fiveR", "eight zero zero zero").
- **"How do you read?" after a handoff** gets the copilot's readback alone (it said the readback and "loud and clear" at once).
- **Yoke and joystick buttons for push-to-talk and the intercom work while MSFS has focus.** MSFS 2024 accepts a button bound through SimConnect and then never reports it, so LocalTC now reads the buttons from Windows itself (and the sim still gets them). Detect in Settings reads them the same way: press it and it's set.
- **The copilot's hands in MSFS 2024 airliners**: the aircraft's list of cockpit controls (its input events) was thrown away because the sim sends a little more than it counts, so no aircraft could be worked through them. The stock A320neo's and A350's FCU (heading, speed, altitude) ignores the autopilot key events: the copilot now turns the FCU's knobs until the window shows the value, so what it sets is what you see. The A350 has a profile of its own (flap speeds, its landing lights). The airliners it's been checked with, control by control, are listed in the README (the stock 747-8i, 787-10 and the HorizonSim 787-9 needed nothing).
- **The FlyByWire A380 has a copilot profile**: its FCU through FlyByWire's own events (heading, speed, altitude), its flap lever and parking brake. Spoilers and COM standby are left to you.
- **The Headwind A330-900 has a copilot profile**: its FCU through FlyByWire's events (the altitude read where its FCU keeps it), its flap lever and parking brake. Spoilers are left to you.
- **The stock 737 MAX's landing, nav and strobe lights** are switched by the copilot (they ignored it).
- **The Fenix A319/A320/A321 has a copilot profile** (it used to get the stock A320neo's, whose events don't reach it): its lights, flap lever, and the FCU's speed and altitude through the Fenix's own switches. Its heading, V/S, autopilot, spoilers and COM standby can't be set from outside yet, and the copilot says they're yours from the start instead of trying.
- **The app's window shows LocalTC's icon** in its title bar and on the taskbar, as an app of its own, not Python's.
- **Vectors from far out**: an arrival 30 miles out at 12,000 feet was judged too high from the join point alone and turned away on a downwind, heading north from an airport to its south. The miles before the join count now (a light aircraft still gets no steep descent).
- **Runways on the taxi in** are crossed with a clearance, as on the way out, and the taxi-in route replaces the one out (the copilot quoted the departure airport's taxiways at the arrival).
- "Vectors" heard as "factors", and "taxi via" as "taxiviate".
- **A shared flight's whole replay** shows the map, the aircraft pointing the way it flies, and the calls and phases along the timeline in their places.
- **A replay's map fills its whole area** when the player opens or the window changes size, instead of a corner of it.
- **Readbacks**: "125 decimal to" is 125.2 (and "point for" is 4); a taxiway speech-to-text turned into a word ("trile" for Charlie) no longer cuts the route short and fails a good readback; a taxiway's number ("delta eight") is never taken for the runway to hold short of. A second request for a missing item asks for that item ("I still need the readback of frequency 125.2"), not "a full readback".
- **Taking back a request**: "can we abort our taxi request, we're not quite ready" (abort, withdraw and belay join cancel and disregard) cancels the taxi clearance, and ground says "advise when ready" instead of giving it again and asking "did you copy?".
- **"Request back and start"** (speech-to-text's "push back and start") is the pushback request.
- **A centre on a frequency an airport also uses**: after the handoff to Gander Oceanic on 120.4, LocalTC took the frequency for Heathrow Director's, 1,900 miles away, and nobody answered the check-in.
- **No handing back and forth along a boundary**: a route along two centres' boundary was handed Shannon, Scottish, Shannon, Scottish in eight minutes; going back to the centre just left now takes ten minutes in its airspace.
- **The landing order**: tower clears you to land only with nobody still ahead on the same final; traffic that appears ahead after the clearance (the sim adds AI aircraft late) gets "number two, follow the A321 on a two mile final, continue", and the clearance comes again once the runway's free. Other traffic is cleared for the runway it's lined up with, not the one in use.
- **The taxi in across a runway** says "hold short runway 09R" in the clearance, and the clearance to cross comes as you reach it, not as you leave the runway you landed on (the same runway, crossed further along).
- **A gate taken on the way in** is swapped for the free one nearest to it, with an apology first ("sorry, Gate 403 is occupied, taxi to Gate 402 via W, T"), not one across the airfield.
- **The squawk is different every flight.** It came from the callsign alone, so flying as the same callsign gave the same code each time. It's the same for the whole flight once given.
- **The runway in use follows the wind**: it changed only once the tailwind on it was too strong, so a wind swinging from 070 to 110 at 16 knots left runway 05 in use with 14 knots across it and 13 nearly into the wind. With a crosswind of 12 knots or more and another runway nearly into the wind, the runway changes, with a new ATIS.
- **Taxiway names**: where the scenery leaves most taxiways unnamed or has old names, the real ones (OpenStreetMap's) are used: Des Moines's taxiway P had been called "A" and its D "B". Taxiways the scenery spells out ("Charlie", "Delta3", "Charlie1vDelta") are said as letters ("C", "D3", "C1"): ATC had said "vacate right Charlie1vDelta" and the copilot read every name back letter by letter.
- **No level-off waiting for a handoff**: a flight given 15,000 sat level there for four minutes, departure leaving the next climb to the centre and the centre waiting for the handoff. It's handed over while still climbing.
- **A far airport's runway isn't chosen from the wind up high**: with nothing known of Joplin's weather, "expect RNAV runway 31" came from the wind at FL300.
- **The weather asked for in the cruise** is the destination's, not the departure's 300 miles behind, and never the wind where the aircraft is.
- **The first call to ground after landing** ("Ground, good evening, on Charlie") gets the taxi in; it got "copy that". "Requesting taxi" is understood.
- **The taxi in asked for again** after reading it back is said again without asking for another readback ("how do you read?" followed); "loud and clear" to ATC's "how do you read?" is taken as the answer, not answered "say again".
- **No runway crossing left from the departure**: just off Joplin's runway 13, ground cleared the flight across "runway 13", Des Moines's 13/31 crossed on the way out.
- **"Direct" to a place with a phonetic-alphabet word in its name** ("direct Quebec") is read back right; it was taken for the letter Q.
- **No takeoff clearance with traffic landing across your runway**: tower waits for an arrival close in on a runway that crosses yours (San Francisco's 28s and 01s), and for an aircraft rolling along it onto yours.
- **No go-around for landed traffic well down the runway**: an aircraft ahead rolling on is judged where it will be as you cross the threshold (about 5,000 ft down is enough), not where it is two miles out.
- **The runway to cross is named by the end on your side** ("hold short runway 01L", not 19R), and a readback naming either end is right. The clearance to cross comes about 90 m from the hold line, not 200.
- **Departure climbs in big steps**: 6,000 to 12,000 ft at a time up to its top, not 3,000.
- **Controllers are mostly men**, as in the job: about a fifth of stations are women (by region), and other pilots on the frequency about one in twenty. It was half and half.
- **The departure frequency is listed as DEP** on the ATC tab where the sim has it as an approach frequency.
- **Readbacks**: "heading 3500" is 350; "ILS young Yankee for the runway 26L" is the ILS Y 26L; "an I-less for 26 left" is an ILS; "we're probably going to do another go around ... can we get 26 left" asks for 26L instead of going around; "heading 230 as well as the other stuff" isn't answered "unable". The model can't ask for a readback of something ATC didn't give ("read back the altitude" to an approach).
- **No takeoff clearance said again once airborne**, and no "Harry Reid International Airport airport".
- **The copilot**: turbulence only when the aircraft is jolted back and forth, not when it pitches over at a level-off; "shut up", "chill out" and "I know" keep it to safety calls for a quarter of an hour; no "speed, we're assigned 180" while slowing down to it; restrictions said plainly ("We're high for COKTL: between 16,000 and FL190."); no ATIS read out once ATC has given the approach, nor after a go-around, and its letter said as a word; a remark like "time to start up our engines" whose model reply was turned away gets "Copy.", not "Say again?".

## [0.4.0] - 2026-09-28

### Added
- **A cloud language model, recommended for quality** (Quick Settings → Cloud language model; off by default). A large model understands your calls and words ATC's and the copilot's replies far better than one small enough to run beside the sim, and it's given the whole flight: the route, every clearance, both ATIS, where the aircraft is and what was said on the radio, where the model on your PC gets only the essentials. Mistral goes first (the most generous free limits) and Pollinations, which needs no key but has the tightest allowance, last; with a free key, Groq, Google AI Studio (Gemini), Cloudflare Workers AI, NVIDIA NIM and SiliconFlow. Each service's own model list is read when a flight starts, so a renamed or retired model is skipped. A model that's rate limited, out of allowance, slow or down steps aside for a while (a model your plan doesn't include, for the flight) and the next answers (each try gets at most half the wait, so one slow service never costs the call); a refused key or a model that's gone is skipped for the flight; and, if you turn it on, the model on your PC answers when every service fails. Every answer goes through the same checks as the local model's. Keys are kept in Windows Credential Manager; each service has a Test button. While it's on, your words and the flight's details go to the service answering (see the privacy page).
- **The copilot on the cloud model too** (Quick Settings → Cloud language model → "The copilot uses it too"; on with the cloud): its own connection to the services, so its questions never hold up ATC's, and the whole flight as context like ATC's. Off: the copilot uses the model on this PC.
- **Traffic control, EXPERIMENTAL** (Quick Settings → ATC → Traffic control; off by default). SimConnect can't remove or take over MSFS's own Live Traffic, so it's never moved. *Shadow* follows every aircraft around you (who it is, what it's doing) and notes anything odd: a teleport, a callsign changing, two with the same callsign, one vanishing. *Reinject* also puts back an aircraft MSFS drops nearby: the same model and livery (FSLTL's model when FSLTL is installed), parked where it was, or flying on to one of your flight's airports with the runway from LocalTC's ATIS in its flight plan. Never one that was taxiing, taking off or landing, never twice, never more than eight; a copy is taken out if MSFS's own comes back, and all of them when it's turned off, the sim disconnects or the flight ends. A replay only watches. The status shows what's shadowed, put back and dropped.
- **Controllers with personalities** (Quick Settings → ATC; on by default): each station has its own controller, the same every flight and in replays: calm, formal, friendly, strict, hurried, dry or conversational. It shows in their greetings ("good evening", "hello", or nothing), acknowledgements ("roger", "copy", "roger, thanks"), how they ask for a repeat, how firm a second correction gets ("negative, I say again ..."), their sign-offs, their pace and cadence on the voice, and how the language model words their replies (it's told who's talking and how busy the frequency is). A busy frequency makes any of them shorter and quicker. The instruction itself (every value, runway, route, frequency and readback) is never touched, and the model's words are checked as before.
- **Settings and Quick Settings apart**: the gear opens Settings, for what isn't about flying (the account, appearance, the sim connection, updates, support, SimBrief, developer mode); the Quick Settings tab keeps what changes how a flight goes (the models, the cloud model, push-to-talk, the voices, the copilot, ATC).
- **The whole replay on a shared flight's page**: when you share a flight, pick the short replay that plays by itself, the whole replay in the logbook's player (scrub, follow, every call), or none; in the app, on the website and on the phone.
- **Replays follow like the phone's map**: Follow keeps the aircraft in view and zooms with it, close on the ground and wider up high.
- **The copilot's language model works like ATC's** (Quick Settings → Copilot → Script or model): fully LLM, mostly LLM, semi, fully scripted, or off; automatic is mostly LLM with the cloud model and fully scripted with the one on this PC. In the LLM modes it understands what you say in your own words, remembers the conversation and what's happened on the flight deck (engines started, the pushback, ATC's last calls), answers like a first officer ("Check.", not the cockpit recited back), says it can't do what isn't on its list instead of doing something else, and puts its own routine calls in its own words (every number and name kept; safety calls stay as they are).
- **Checklists are challenge and response**: the copilot asks each of your items and waits for your answer, holding the checklist on one the aircraft doesn't show yet, and answers (and sets) its own side itself. Asked once more if there's no answer.
- **"Beacon, check", "set", "checked"** are taken as a yes to what the copilot just asked.
- **The copilot moves controls the way MSFS 2024 aircraft do**: through the aircraft's input events where its profile names them, and every aircraft's list of them goes in the log (for its profile).
- **The copilot's settings** (Quick Settings → Copilot): a master switch for the intercom copilot (off: only the radio copilot), and its own language model section like ATC's: what it uses the model for, which model (the cloud or this PC), whether its answers may go beyond what it knows from the sim and ATC, and how long it waits.
- **Find a yoke or joystick button by pressing it**: for push-to-talk and the intercom, pick the device from the list of connected controllers, press Detect, then the button; the MSFS name (joystick:0:button:3) is filled in.
- **The cloud services fold away** in Quick Settings: one line each until opened.
- **An account, suggested once**: after your third flight, if you have no account, the app asks once whether you'd like one and what it adds (the logbook online, the companion app, the Flight Tracker, Wrapped, replays, support). Either answer, it never asks again.
- **The copilot speaks first**, the way a Pilot Monitoring does: a greeting with the route and the fuel against the SimBrief plan (and the zero fuel weight), the ATIS, "call for the clearance when you're ready", checklist and briefing prompts; the takeoff callouts (one hundred or eighty knots by aircraft, V1 and rotate from the plan or the aircraft, positive rate); one thousand to go, ten thousand, the transition; handoffs, top of climb and descent, the destination's ATIS, localizer and glideslope alive; on approach "one thousand, stable" or what isn't, hundred above and minimums, spoilers and the rollout call; a summary at the gate. And the warnings: config on the roll, a runway ahead without a clearance, wrong runway, gear not down at 1,000 ft, not cleared to land at 500 ft, stall, overspeed, flap and gear speeds, an engine failure, off the cleared altitude or heading, a missed readback or handoff, traffic closing, fuel below the plan or the reserve. Each has its trigger, is said once (reminders twice at most), never over ATC or you; safety calls cut in. Below 10,000 ft only what matters.
- **How much the copilot says** (Quick Settings → Copilot): quiet (safety only), standard, or chatty; or say "quiet please" / "keep me posted" mid-flight.
- **The copilot works its own side** (Quick Settings → Copilot → "Its hands"): the next frequency in standby on a handoff, the transponder code, the altimeter, the exterior lights, gear up on positive rate and flaps on schedule after takeoff, the cleared altitude and heading, the after-landing flow. Your side (parking brake, engines, the autopilot, flaps for takeoff and landing) it never touches, but it tells you when something there is missed. Or calls only.
- **Checklists and briefings on the intercom**: "before takeoff checklist" (or just "checklist") is read against the aircraft, the copilot setting its side and holding on anything of yours that isn't right until it is; "brief" gives the departure or arrival briefing from the clearance, the plan and the ATIS; "status" the fuel, distance and ETA.
- **SimBrief's fuel, weights and takeoff and landing speeds** are read with the plan, for the copilot's checks and calls.
- **Talk to the copilot from the phone and the website**: Comms → Copilot in the companion, and Copilot in the website's Flight Tracker; its answers and callouts show in the radio log as intercom lines.
- **The Flight Tracker full screen** on the website (/tracker): the map takes the screen, with the traffic labelled as on the app's Live Map, and the radio and intercom beside it as on the phone: COM1, COM2 and INT (the copilot) along the bottom, each the channel you see and the one you talk on, with a dot where something new was said. The dashboard's tracker is now only a preview: the map and the facts.
- **Play buttons on the radio log** (Quick Settings → ATC voice → Play buttons; off by default): ATC and the copilot as you heard them, and you as the microphone took you, in the app, on the phone and on the website. Nothing plays by itself; the last 80 are kept in memory only.
- **COM1, COM2 and INT on the phone**: the Comms tab has the channels along the bottom like an audio panel, the copilot on INT, a play button on kept transmissions, and a microphone in the message box that turns what you say into the message with Apple's speech recognition (on the phone where it can be).
- **The copilot watches more**: moderate and severe turbulence (and "smooth again"), wind shear below 1,500 ft, ice building up, and the destination's and alternate's weather from their ATIS (gusts, low visibility, low cloud, freezing rain; the sim gives no weather along the route, so it never claims to see storms there).
- **Step climbs**: at the SimBrief plan's step points (or every 5 percent of the weight burned) the copilot suggests the next level, and asks ATC for it itself when it works the radio. Not when you're already up there or ATC just said unable.
- **The arrival's restrictions**: the copilot fetches the STAR from the sim's navdata, says when a restriction was missed while descending via it ("Missed the at or below 12,000 at CEPIN"), and warns before one the descent won't make. Vectors or a plain "descend and maintain" cancel them. If the sim's STAR has none, it says so.
- **"Field in sight?"** on the way in to a visual approach, within 10 miles and below the clouds; your "yes" goes to approach, which clears the visual. "Minimums, approach lights in sight" only when the weather makes it plausible.
- **Autobrake and reversers**: the autobrake setting confirmed before landing (a warning when it's off on a short runway), then "reversers" (or "no reversers") and "autobrake engaged" / "autobrake off" on the rollout, for aircraft whose autobrake positions are known (the stock A320 family).
- **Off the taxi route**: "We're on C, cleared via B B1" when you leave the route ground gave, and a turn that leaves it.
- **Where to divert**: on an emergency, an engine failure or fuel below the reserve, the nearest suitable airports with their distance, runway, ILS and weather where it's known: "Want me to ask for it?"
- **ATC's instruction said back to you** before your readback (Quick Settings → Copilot; chatty only, off by default).
- **Wrapped goes back in time**: the arrows step through every week, month or year back to your first flight, on the website, in the app and on the phone.
- **The copilot answers questions and understands you better**: "how much fuel do we have", "how far to go", "what did ATC say", the weather at the destination, the time, the runway and gate come straight from the flight's data; anything else goes to the language model, which only answers from what the copilot knows (Quick Settings → Copilot → "Language model on the intercom"). Commands in your own words ("drop the gear for me") are read back for your "confirm" first. Filler words no longer stop a command ("set the altimeter to 30.10").
- **Themes** for the app (Settings (the gear) → Appearance: Radio panel, Midnight blue, Black OLED, Amber avionics, Slate, Daylight) and the companion (Settings → Appearance, the same, or following the phone).
- **Replay speeds from 0.5× to 1024×** on the website, in the app and on the phone.
- **Taxiway names from OpenStreetMap** where the scenery has none, so ground gives a real route to a gate; and the tower says which way to vacate ("vacate right onto E4").
- **The copilot on the intercom, as Pilot Monitoring**: a second key (Right Alt by default, or a yoke button) talks to the copilot instead of ATC, and it answers in a dry headset voice. Say "flaps two", "gear down", "landing lights on", "autopilot on", "set heading 270", "flight level 240", "squawk 4521", "tune 121.9", "QNH 1013" and more: it does it in the sim and says so once the sim shows it, or that it didn't take. It refuses what isn't safe, with the reason (flaps above their speed, gear up without a positive rate, speedbrakes low), and asks you to confirm an emergency squawk, a squawk or altitude other than ATC's, or the autopilot off near the ground. A radio call said on the intercom by mistake is offered to be sent. Aircraft profiles name the flap settings and limits (the stock A320neo first).
- **The copilot's voice: female or male**, eight voices each, the same one on the intercom and for its readbacks on the radio (Quick Settings → Copilot).
- **Real gate names and international gates**: ground sends you to the airport's real gates ("Gate E9", not the scenery's "Gate 88"), international arrivals to the gates that take them, and finds the gate you ask for by its real name. From OpenStreetMap, fetched once per airport and kept; on by default (Quick Settings → ATC → "Real gate names").
- **Language model timing in the app** (Quick Settings → ATC): how long ATC waits for the model's answer, for all its tries, and for the second, patient try.
- **The app tells you whenever the language model times out**: a notice on screen, a line in the radio log and an alert, saying whether it's being asked again or ATC answered without it.
- **Every kind of instrument approach** the sim's airport data lists: ILS, localizer, LDA and SDF, localizer back course, RNAV (GPS) with its minima lines (LPV, LNAV/VNAV, LP, LNAV), RNAV (RNP) for aircraft that can fly RNP AR, VOR and VOR/DME, NDB and NDB/DME, and circling-only procedures (VOR-A). Each is named the way ATC says it ("cleared localizer back course runway 26 approach", "cleared RNAV Yankee runway 16R approach") and joined the right way: "until established on the localizer" or "on the final approach course".
- **Minima decide the approach**: ATC gives the one with the lowest minima your aircraft can fly among those the weather allows. A GA navigator flies the LPV, an airliner the LNAV/VNAV; the RNP AR approaches are for airliners only.
- **Circle to land**: with no instrument approach to the runway in use and weather too poor for a visual, an approach to another runway and a circle: "cleared VOR runway 16 approach, circle west of the airport for a left downwind to runway 34". Circling minima and the circling area grow with the aircraft's approach category.
- Ask for any approach by name: the VOR, the NDB, the localizer, the back course, the RNAV Yankee.
- **A new ATIS**, built to the FAA's format in the US and Canada and ICAO's elsewhere (or as the phraseology setting says), from everything the sim's weather gives: variable winds and gusts, visibility in miles with fractions or in metres, RVR in low visibility, rain and snow by intensity, freezing rain and fog, thunderstorms, mist, haze and smoke, the clouds the aircraft flew through near the airport (few, scattered, broken, overcast, the ceiling, a sky obscured by fog, CAVOK), temperature and dew point, altimeter or QNH, the transition level, density altitude and a rapid pressure change.
- **The ATIS carries the airport's operations**: the approaches and runways in use, simultaneous approaches to parallel runways, a runway change in progress, low visibility procedures, wind shear, runway condition codes and braking action, de-icing, bird activity, and "read back all runway hold short instructions".
- **Notices on the ATIS** (`[atc] notams`, on by default): a few ordinary ones per airport and session, which ATC works to. A closed runway is never used and asking for it gets "unable, runway 16R is closed"; taxi routes go round a closed taxiway; an ILS out is no approach, and a glideslope out makes it the localizer approach; approach lights out raise the visibility needed.
- **Separate arrival and departure ATIS** where a US airport has two ATIS frequencies, each with its own letters.
- **Script or model** (Quick Settings → ATC): how much ATC leans on the language model, for understanding you and for the words of its replies.
  - **Mostly LLM** (the default): the model reads most calls and words the replies to them. The script answers on its own only a call it's sure is routine (a clear "ready to taxi", a correct readback).
  - **Fully LLM**: the model reads every call and words every reply, routine ones included.
  - **Semi script/LLM**: the script for calls it clearly recognises, the model for anything ambiguous, compound or off the script, and for wording what has no template.
  - **Fully scripted**: standard phraseology throughout. The model is asked only about a call the script can't read, and what it makes of it goes back through the script.
  - Whatever the model says is checked before it's on the air. A reworded clearance must keep every number, runway, flight level, taxiway (in order), fix and instruction the script decided, and add none. Anything that fails is said in the script's words. The readback ATC expects is always the script's.
  - The old setting carries over: "the model reads every call" is Fully LLM, "the grammar first" is Semi.
- **Let the model answer beyond the sim's data** (Quick Settings → ATC, `[llm] beyond_facts`, off by default): the model's answers may use what it knows itself, not only what the sim tells it, and a reply saying something the facts don't (a number, a closure, a runway in use) goes out instead of being turned away. It still never gives an instruction, an answer the sim's data has exactly (a runway's length) must still match it, and a clearance it rewords is still checked against the script. When the setting is off and an answer is turned away for going past the facts, the notice says this setting would let it through.
- **Stop the flight at the gate** (Quick Settings → ATC, on by default): parked at a gate or stand at the destination after landing (stopped, off the runway, no taxi instruction still going), the flight ends as if you'd pressed Stop, a few seconds after ATC's last words. Not before departure, not at another airport, and not in a replay unless `[session] auto_stop_in_replay` says so. `[session] gate_radius_m` sets how close counts as at the gate.
- **A record of how ATC reached each answer** in the recording and the flight report (`atc_decision`): what the grammar read, what the model read after the checks, which reading ATC acted on, what it decided, who worded the reply, and why anything of the model's wasn't used. Each ATC transmission says whether the model or the template worded it.
- **Runway lengths and the field elevation** are among what the model is told, and "how long is runway 24R?" is answered from the sim's airport data.
- **Talk to ATC from the phone or the website, anywhere**: a call typed in the companion app's Comms tab away from the PC's Wi-Fi, or in the website's Flight Tracker (a new box under its radio log), goes through the account to LocalTC, which transmits it on COM1 as if typed in the app; ATC's answer comes back in the radio log. The account holds a call for a minute at most, in memory only. A call that can't go out (no flight running) says so in the radio log.
- **The runway in use follows the sim's own traffic** (Quick Settings → ATC, `[atc] traffic_runways`, on by default): ATC watches which way the AI aircraft take off and land at your airports and, when the wind allows, sends you the same way instead of head-on into their stream. Fewer conflicting finals and go-arounds.
- **Go around when you never switched to tower**: on short final, still on approach's frequency and without a landing clearance, approach sends you around ("go around, you're not cleared to land"), once.
- **"Check heading"**: a heading ATC gave and you're not flying (30° off for 20 s, after time to turn) gets "check heading, fly heading 100", twice at most for one heading.
- **Approach answers your check-in after a go-around**: "radar contact, maintain 2,200, expect vectors for the ILS runway 25R approach", and the copilot checks in with "going around".
- **Ask for a gate**: "we'd like gate Echo 9" gets that gate when the scenery has one by that name; when it doesn't, ground sends you to parking rather than making up a gate number. "Negative, we'd like gate E9" to a taxi instruction asks for that gate instead.
- **"Disregard the request"** after asking for a climb or descent takes it back: "maintain FL360", and whatever else you asked is answered. "Disregard" on its own gets "roger".
- **The model knows the time** (the sim's, in Zulu), your filed cruise altitude and your cleared altitude, and, when you ask about them, the traffic taxiing near you and which way the pushback will turn.
- **The Flight Tracker and the companion app show everything the Live Map does**: the ATC zones (the centres on the route, the departure and approach areas, the stretch of final, each tower's control zone), the flight plan route and its fixes, the runways, the taxi route ground gave, the gate, each airport's controllers with the one you're tuned to and the next one marked, and the airspace classes on the VFR map, along with the path flown. The website's tracker also gets the app's IFR/VFR switch, the zones on/off, Route and Follow buttons, and the map key; the companion app gets a zones button and a key.

### Changed
- **The ATIS letter advances with every hourly observation**, as well as with a change in the weather, the runways, the approaches or the notices. Its time is the observation's.
- **ATC and the ATIS agree**: the approach ATC tells you to expect is the one the ATIS advertises for your runway, unless your aircraft can't fly it or you asked for another.
- **The ATIS loop is read a little differently each time round**, the same information in slightly different words, like a controller's recording.
- **The model reads calls; the controller decides.** The model fills in a small form (what kind of call, which request, which values), and ATC acts on that exactly as on the grammar's reading. The model never picks an instruction. "Say again" comes only once the model couldn't make the call out either: a model that runs out of time gets a second, longer try while the app shows the controller working on it.
- **What makes the grammar's reading not enough** (in Semi, every one of these goes to the model; in Fully scripted, only those where the grammar can't read the call): nothing matched, two requests that don't go together, a readback that isn't right, a request riding along with a readback ("cleared to land, and can we make it a low approach?"), the pilot correcting themselves or hesitating, the callsign missing or one digit off, an altimeter given as "standard", a call that makes no sense to this controller now (a pushback request to a tower), or speech-to-text unsure of the words or of the numbers in them.
- **The model may only answer with calls that fit the controller and the phase**: on approach, "cleared ILS 34R" can't come back as a request for an IFR clearance. It's shown the moment in fixed order: the callsign, the phase, who it's talking to, what's cleared (altitude, heading, squawk, runway, approach), traffic called, the last few exchanges on the frequency, and the readback expected.
- **The language model is built for a PC that has little to spare**: its prompt is a third smaller and the same for every call (readbacks, requests and questions alike), so Ollama reads it once and only reads each call's own few lines after that. Its working memory is a quarter smaller (a 3,072-token context instead of 4,096). After a call that ran out of time or a phrased reply, it's read again in the background, so the next call doesn't start from nothing and time out too. Before, once Ollama had lost it, every call could time out in a row.
- **ATC's wait follows how fast the model really is on your PC while you fly**: the flight's warm-up times an ordinary call, and if the model is slower than the timing setting allows, ATC waits longer for it (up to the "second try" time) and the radio log says so, with what to change for quicker answers.
- **Faster answers from the model**: it writes only the fields the pilot said instead of a dozen empty ones. On a CPU, the median call went from 2.8 to 1.7 seconds in the test set, with more of it right.
- **Readbacks with a number one slip off** (a digit wrong, two swapped, one dropped or added): when speech-to-text wasn't sure of what it heard, ATC asks "confirm squawk 5015" instead of "negative"; heard clearly, it's "negative" with the right value, as before.
- A request or question along with a readback is answered too: the readback is taken, then the request.
- **The Flight Tracker shows the path flown before it was opened**: the app keeps the flight's path and hands it over when the website (or the companion app) starts watching mid-flight; the relay keeps it in memory only, like the position.
- **One language model: Llama 3.2 3B**, the one LocalTC's prompts and checks are built and tested around. The others are gone from Quick Settings → Models and the setup profiles.
- **Other aircraft are named as controllers say them**: "Boeing 737", "Airbus A321", "Embraer 170", "regional jet", never the type code spelled out ("bravo seven three seven", "echo one seven zero").
- **Giving way on the ground only when there's something to give way to**: never to an aircraft on a runway (lining up, taking off or landing), never while you're turning, and only when its way and yours really meet close ahead; once for each aircraft. An aircraft taxiing to the same runway ahead of you gets "give way to the Boeing 737, then follow it", once, not a caution for every aircraft in the line. "Crossing left to right" is said only when it clearly is.
- **The ATIS letter changes less often**: a special between the hourly observations at most every 30 minutes (a runway change sooner), and only for a real change (the wind by 10 kt or 60°, the altimeter by 0.03). ATC no longer announces each new letter on its own; the next clearance mentions it, or your check-in with the old letter gets the new one.
- **The ATIS names the instrument approach in visual weather**: "ILS runway 08 and visual approaches in use", not just "visual approaches in use".
- **No more levels offered for no reason**: the centre no longer asks if you can accept a higher level in the middle of the cruise. Ask, and it's given as before.
- **"Stand by for your clearance" means a while**: the clearance comes 40 seconds to a minute and a half later, not a dozen seconds.
- **The initial altitude isn't always 5,000**: it's set by the departure airport's elevation and the SID, the same every time for the same airport and SID, between 4,000 and 10,000 ft above most fields.
- **The model's answers stay on what you asked**: it's given the facts that matter to the call (who's talking, the time, the weather and runway where you are or the approach where you're going), and runway lengths, closures, the runways in use or the field elevation only when your words are about them. It's told to use only what answers the call. (Given everything, it recited "parallel landings are not available" and runway closures to remarks that had nothing to do with them.) Parallel landings are no longer among the facts at all.
- **The model rewords a clearance more reliably**: it's shown exactly what it must keep (the numbers, levels, frequencies, taxiways and fixes), and no example level it could copy (it wrote "FL240" for FL360, over and over). "Radar contact" isn't the instruction "contact" (a dropped "radar contact" was turned away, an added "contact approach" got through). "Readback correct" must be kept, the same thing mustn't be said twice, and "pushback" is the "push" of "push and start approved".
- **One stray value no longer loses the model's reading of a call**: a value it copied from the context ("Looking" with the cleared altitude, a readback with the expected runway) or wrote wrongly ("expect 390, 25 minutes" for a cruise level) is left out and the rest kept. Only a made-up value for the very thing a request is about (the level of a climb request) still has the call read again. A flight level said as three digits ("climb and maintain 390") counts as said.
- **A reading of your call that the checks turned away, with the grammar reading it instead, is no longer an alert**: it's in the radio log and the decision record, and the model still words the reply. The "turned away" notice is for when you hear the script instead of the model.
- **The installer carries only what LocalTC runs**: the release is an allowlist (the app, its settings and its setup), so the website, the server, the iOS app, the tests and anything new in the repository stay out of it.

### Fixed
- Replays across the date line (New York to Tokyo): the track, the route and the airports are drawn the short way, in the logbook's player, the shared page's short replay and the phone's replay, instead of a line across the whole world.
- The logbook's map of every flight puts each airport on the same side of the date line as its routes, and leaves out a name that would sit on another until you zoom in.
- The copilot no longer shouts "Speed, speed!" in the climb out of an A320: the sim's clean stall speed for it is its green dot, and the warning now comes from the sim's own stall warning, backed up only well below a plausible stall speed.
- Fuel: no "below final reserve" or "45 minutes left" just after takeoff; the copilot projects the landing fuel from the burn measured over minutes of level cruise, against the plan's reserve.
- The copilot settles in before it talks: the greeting, the ATIS, the briefing and clearance prompts come one at a time with room between them, never right after something on the radio, and a new ATIS letter is mentioned only when the runway, approach or altimeter changed. "Waiting for a readback" waits long enough to write a clearance down; checklist prompts wait until after it.
- The copilot doesn't set the standby frequency on the pilot's radio, sets only its own altimeter, says "approaching FL280" instead of "one thousand to go", doesn't call altitude deviations while descending via an arrival, and says a short word at the gate instead of reading out statistics.
- The radio copilot checks in "descending via the ANJLL4" (not "climbing" to an old altitude), and doesn't make a call the pilot already made.
- ATC: the model can't turn "tail right" into "tailwind right" (phrases like that, "hold short" and "radar contact" are kept word for word), a number said digit by digit counts as said, "Los Angeles altimeter", not "Los altimeter", and runways in a model's words are said "two five right".
- ATC answers a callsign one digit off ("Frontier 1649" for 1629) when no other aircraft around flies that number, instead of "say again your callsign".
- Ground checks a gate you ask for ("can we get gate 148 instead?") and the one it gave: an occupied one is said so and another given; "there's an aircraft at our gate" gets a new one.
- Tower sends you off the runway toward your gate (or the terminal), not across to the far side.
- Departure hands you to centre while still climbing to its top altitude, instead of leaving you level at 17,000 waiting.
- Approach keeps you on the STAR you were cleared to descend via instead of a new altitude and a vector.
- The radio log on the app, the phone and the website no longer fills with the sim's own hiccups ("SimConnect exception", "Timed out waiting for airport data"); they're in the log file. Behind them: the sim's list of nearby airports was read misaligned when it came with a few bytes of padding, giving idents like "P@" that LocalTC then asked the sim about.
- **The map across the date line**: a flight from New York to Tokyo drew its route the wrong way round the world, lit up every centre from Montreal to Magadan and lined their names up across the map. The route, the path flown, the zones and the traffic now join up across the Pacific, on the website, in the app and on the phone.
- "SimConnect exception" and "Timed out waiting for airport data for J@" in the far north: an airport ident from the sim's list that isn't letters and digits is no longer asked for.
- The website's pages have addresses without `.html` (localtc.tech/dashboard, /tracker); the old ones still work.
- The path flown on the website and the phone lost the taxi a few hours into a flight (it was thinned by dropping every other point) and took a point only every 200 m: now every 10 m on the ground, and simplified by shape, so the gate, the taxi and the turns stay. Around a big airport the path was also refused by the server for coming in one request with all the traffic.
- Fuel on board and fuel flow were never read from the sim, so an emergency never had an endurance estimate.
- Smoke or fire on board is an emergency whatever words come with it.
- A flight level the model wrote as said ("360") was taken as 360 feet.
- **A question the model filed as a request was turned away.** "How long is the 24 right runway?" came back as a runway request, the check wanted a word like "can" or "request", and the retry said the same, so ATC answered from the script with "expect runway 24L for departure". A call that asks something and asks for nothing is now the question.
- **When the model's answer is turned away, ATC no longer answers a different question.** It gives the sim's data only when that answers what was asked; otherwise it says the information isn't available. ("Weather at Quebec" isn't Montreal's wind; "how long is the runway" isn't "which runway".)
- The model's answer must include the data's own answer when there is one: a reply giving another runway's length is turned away.
- **In the model's modes, the script still answered calls the model had read.**
  - One junk value in the model's reading (the ATIS letter filled with "doing well", "none" or the whole sentence) threw the reading away; the value is now left out and the rest kept, and the form allows only a letter there.
  - A question with "can" in it ("can we get a wind report?") filed as another request was turned away; with a topic named, it's the question.
  - Small talk got the template's line, and a remark nothing could place ("would you like a coffee after your shift?", "that's not parallel, you'd need both 28s") got "say again". In Mostly and Fully LLM, any call nothing can classify goes to the model for its reply, however short or unclear, and with a readback still owed (the model is told what readback ATC is waiting for).
- **A turned-away model answer is never replaced silently, or by something unrelated.** What ATC says instead fits the call:
  - the same clearance in the script's words;
  - the sim's data when it answers the question;
  - "unable, that information is not available" to a question;
  - "roger" to a remark;
  - "say again" only when the words were unclear or a readback is still owed.

  The radio log and a notice say each time that the model's answer was turned away, why, and what ATC said instead.
- **The model's answers say only what LocalTC knows.** A reply that calls something closed, restricted, active, delayed or "expected shortly" without the facts saying so is turned away, as is a runway pairing the airport doesn't have or a runway "in use" that isn't. The model is told the runways in use and the ATIS notices when the pilot asks about them.
- The sim's wind and altimeter answer a question only when the pilot's own words are about them, not just because the model labelled it "weather".
- A reply ending with the callsign was turned away for the callsign's digits.
- The warm-up warning said ATC would wait "up to 35 s instead" of a 40 s setting: it only ever waits longer, and only says so then.
- **Mid-conversation, a question about another flight ("what aircraft is United 2117 in?") got "station calling, say again your callsign"**, from the script, before the model ever saw it. A question in the middle of a conversation with that controller is now taken as yours. And when ATC does ask for the callsign and you answer with it, ATC answers the call you made instead of repeating its last line.
- A question the model filed as "say again" got ATC's last transmission repeated: "say again" now needs words that ask for a repeat.
- A question to Clearance was taken as a request for the IFR clearance, because of the station's name, whether the grammar or the model read it.
- "One last thing, how long is runway 19L?" also gave runways 01L and 01R: "one" was taken as runway 1.
- A request with a question in it went to the grammar alone, which answered the question by its keyword.
- A registration said in full ("November one seven two lima tango, IFR to Boeing Field") wasn't recognised as the flight's own when words followed it.
- The path flown before the Flight Tracker was opened never reached it, or a phone away from the PC's network: the app sent it in a form the account connection turned down.
- The Live Map's ATC zones didn't redraw after zooming while the map followed the aircraft.
- Dark lines across the dark maps at low zoom, where the map tiles meet.
- **The flight path lost its start on long flights**: the Live Map, the Flight Tracker, the account's relay and the companion app each kept only the latest stretch (the companion about ten minutes), so the beginning of the green line moved along behind the aircraft. Now the whole path stays, thinned as it grows.
- **Replays of some flights never reached the account**: one long alert in the flight was more than the account takes for a replay's marker, and the whole replay was refused, every time. Long text is now cut short on both sides, and with "upload replays" on, the replays of your last few flights that didn't go up are sent after the next flight.
- **A readback of the taxi to the gate was taken as a request for it**, and ATC said the whole taxi again, to every readback; the flight then never stopped at the gate. A request heard along with a readback now needs words that ask for something, and is never the request the instruction answered.
- **Stop the flight at the gate** waited forever when the taxi-in's readback was still owed: parked at the gate, the taxi is over.
- **A false "go around, traffic on the runway"**: for an aircraft rolling out well down the runway, or beside the pavement at a holding point. Now only for one on the runway in the stretch you'll land on, or stopped on it.
- **"Hold short, traffic landing" for an aircraft that had just taken off**: traffic climbing away low over the runway is a departure; you line up behind it.
- **After a go-around**: "go around" was said again (and "how do you read?") after landing; tower cleared the flight to land right after sending it around; a go-around started from higher up the final wasn't seen as one, so ATC treated the flight as landing for a quarter of an hour; "have a good flight" came with a go-around you'd be back from in minutes.
- **The copilot read back instructions long gone**, half an hour late or on another controller's frequency: a readback is now said only while the controller who gave it is still waiting for it.
- **A handoff to the next centre on the current centre's own frequency**: the pilot "contacted" the new centre, the old one answered, and the handoff went round and round. The next centre is always on another frequency.
- **An approach flown without the vectors was never handed to tower** and landed unannounced: established on the final, the flight is cleared for the approach and sent to tower.
- **A pushback with the tail asked for after a correction** ("tail left, actually, can we get a tail right?") got "unable", then tail left. The last tail asked for after "actually" or "sorry" is the one given, and "can we get a tail right?" at the gate is the pushback. The route's direction behind the stand is read further along when the lane behind the tail doesn't say left or right.
- A call cut off mid-word ("but sh-") got the model's answer to half a sentence; now "say again".
- Saying "negative" to an instruction and asking for something else left that instruction waiting, and ATC asked for it again a minute later.
- "Are we clear to land?" on final read as clear of the runway got "contact ground" in the air.
- "What runway can we expect?" and "what direction will we tail?" read as requests got "unable"; they're questions.
- The model's "question" for a call that asked nothing ("not sure") got the facts recited at it.
- "Expect runway 33R" asked for a readback and then "did you copy?": an expected runway is information, not a clearance.
- After landing, the destination's frequencies were named after the departure airport's controllers.

## [0.3.5] - 2026-09-25

### Added
- **Keep LocalTC above other windows** (Quick Settings → Sim): never, while flying, or always. Above the sim when it runs in a window or borderless full screen.
- **The taxi route on the map**: the route ground gave, to the runway or in to the gate, drawn on the Live Map with its taxiways.

### Changed
- **No more "stand by".** When the language model needs longer for a call, the app shows the controller working on it in the radio log, and the answer follows; nothing is said in between.
- Questions the grammar can place are answered straight away, without the model: the altimeter, the runway (in so many words: "expect runway 36R for departure"), the wind, the ATIS, the squawk. A question asked along with a report ("short final runway 32, and can we get the altimeter?") gets both.
- **The other traffic on the frequency is the sim's own**: the AI aircraft around, by their callsigns, each told what fits what it's doing (the one at a gate pushes back, the one low on final is cleared to land). With nobody around, the frequency is quiet: nobody is made up.
- **Arrivals fly their STAR.** On a STAR that runs onto the final (an RNAV STAR lined up with the ILS), approach leaves the flight on it and clears the approach on the way: no headings. On a STAR that ends off to one side, the vectors start at its end. Without one, vectors as before; an arrival still high 30 miles out is brought down, not sent out on a long downwind. "Vectors for the ILS" is said once, not with every heading.
- **The takeoff clearance fits the SID.** On an RNAV SID in the US: "RNAV to FACTS, runway 36R, cleared for takeoff". Elsewhere (ICAO, Canada) with a SID: "runway 36R, cleared for takeoff". "Fly runway heading" only without one.
- "Line up and wait" read back without the runway is fine.
- Centres no longer ask after the ride.
- The copilot works a handoff at a human pace: the readback once ATC has finished, the new frequency a few seconds later, and a listen before checking in.
- The language model runs on the CPU by default, leaving the graphics card to the sim.

### Fixed
- **Which approach to expect.** It was always the ILS where the runway had one. In the US and Canada, an arrival in good weather (known visibility of 5 miles or more, no rain or snow) now expects the visual approach, as it would there; bad or unknown weather keeps the ILS (or RNAV). ICAO regions keep the instrument approach. Ask for the ILS and you get it. Once given, the approach to expect doesn't change by itself. The visual is worded as ATC says it ("expect visual approach runway 34R", "turn left heading 320, cleared visual approach runway 34R"), without a localizer to be established on.
- "We'd like to get a taxi for the departure" got "contact tower", and after it every call on ground got "contact tower" again, even once ground had given the taxi. A taxi from ground cancels its own handoff now, and "a taxi for the departure" is a taxi request.
- At another runway's hold line (08R, crossed to get to 31), "request to cross runway 8R" got "line up and wait runway 31". Crossing requests are understood, and tower clears a departure only at its runway: from anywhere else it's "continue taxi, hold short runway 31", and the takeoff after a line up and wait waits until the aircraft is lined up.
- "Give us a little more time" is answered "roger, advise when ready".
- Tower cleared the landing and then let an A350 line up and roll in front of it: the go-around check didn't run in the last mile and a half (the landing phase) and waited for a quiet radio. It now sends the flight around, and back to approach. With the flight on final, tower's other traffic isn't cleared onto its runway.
- An airport's altimeter changed with every call on the way in (29.90, 29.95, 29.96, 30.00): it was the pressure wherever the aircraft happened to be. It's now the airport's: estimated once from afar, then measured on arrival.
- Approach answered "descending via the MARNR8" with "descend and maintain 5,000": it now says "descend via the MARNR8 arrival, expect ...". Speed instructions are "reduce speed to 250 knots", never "maintain" a speed the aircraft isn't flying. A centre no longer offers a higher level minutes before clearing the descent.
- "An estimated arrival runway to Seattle?" in the cruise was answered with Vancouver's runway: airborne, it's the arrival runway and approach.
- Gate "B251": that's the sim's name for an extra stand among Seattle's B gates. Stands numbered unlike the gates around them are no longer assigned, and a stand's letter suffix from the sim ("B7A") is read.
- Speech-to-text: "Contact Clearance" (a readback, not an IFR request), "126 decimal, 125", "this on via" (descend via), "cruising at 13,000" (a check-in), "continue approach" (an acknowledgement), "121771" for 121.7 (a "confirm", not a "negative").

- ATC went silent after "stand by" when the model timed out: the departure runway was asked for three times, and "can we get taxi?" and "can we tail left?" went unanswered. The grammar now hears all of them, and a call that nothing understood gets "say again", never silence.
- "Tail right" from a gate whose taxi route leaves to the right: the tail was sent the wrong way (it goes left, so the nose comes round to the route). A pilot who asks for the tail one way gets it.
- The tug taking up the slack (a jerk back at a few knots) was taken for taxiing off: "hold position, taxi clearance required", twice, during the pushback.
- Two position samples a fraction of a millisecond apart were taken for a teleport. At Indianapolis that put the flight back on the taxi out, talking to Orlando Ground 720 miles away; on the approach it flicked to "cruise".
- Parked aircraft ("that 737 is parked") got "stopped on the taxiway ahead" as the taxi swung past them. Aircraft the sim has parked (no flight, never seen moving) only get a caution when the aircraft is really heading into one.
- After a go-around, approach never sent the flight to tower for the second approach, and tower sent it to the departure airport's departure frequency.
- Approach gave "210 knots", then "250 knots", then "180": speeds only come down now.
- A centre's handoff read back on its own frequency went to nobody once the next sector had the flight: the old controller still hears it.
- Speech-to-text: "great for takeoff", "cut to land", "alt-terminator" (altimeter), "BTLR" for BTTLR and "ILS 32R" where there's only a 32 are all understood.
- With CPU only on, Ollama still reports a sliver of the model on the graphics card, and LocalTC reloaded it at every session start (70 s each). Sessions started close together no longer warm the model up twice at once.

From a real Montreal to Los Angeles flight:
- After landing, "request taxi to a gate" was taken as a request to taxi out, and ground gave a taxi to the departure airport's runway. Once landed, a taxi request is always to the gate; "taxi to a gate", "to our gate" and "to the stand" are understood too.
- "Hold position, there's an A320 stopped ahead of you" for an A320 parked at its gate, twice. Crossing the apron to the taxi route, the aircraft's nose sweeps past the gates, and what's parked there isn't in the way. Once on the route, anything stopped on it (or dead ahead) still gets the caution.
- A taxi readback with a correction ("06L via Charlie. Sorry, 06L at Charlie, Golf Charlie") is judged on the corrected part. "06L left" no longer puts a taxiway "L" in the route, the holding point after "at" isn't part of the route, and "a gate" isn't taxiway A.
- "Hold short, Air Canada 779" without the runway: ATC asks for it ("read back hold short runway 06L") instead of "say again".
- The altitude read back on its own ("6500, Air Canada 779") is a readback, when it's the altitude ATC gave.
- Tuning the next centre's frequency as it was given (the copilot does, and so do pilots) made a readback of the handoff go to nobody: "no ATC on this frequency", and the copilot handed itself off again. The frequency ATC just gave belongs to that controller from the moment it's given.
- No traffic calls from a controller who has already handed the flight off (Socal Approach after "contact tower"), and so no second "contact tower".
- Lining up from a holding point well back from the runway no longer flickers the phase to "taxied away from the runway" and back.

## [0.3.2] - 2026-09-25

### Added
- **Enforce FPLN runway assignments** (Quick Settings → ATC, off by default). Off, ATC gives the runways in use from each airport's ATIS (or the best for the wind), whatever the flight plan says. On, it gives the plan's departure and arrival runways (SimBrief's, or typed in), where the airport has them. A runway you ask for still wins either way.
- **Share a flight.** A public card for any flight in the account, at a link like `localtc.tech/f/…`: the route drawn across a dotted globe, the numbers, and one line from the radio you pick (the clearance, by default). Pasted into a chat, it unfurls with its own picture. Nothing is public until you press Share, never your email or the time of day, and Stop sharing, deleting the flight or the account takes it down. From the Logbook in the app, the Dashboard and the phone.
- **The shared flight's page** shows more than the card: the aircraft and livery, the runways, the cruising level, the weather ATC gave at each end and the route filed. With "Put the replay on the page" (on by default when the flight's replay is uploaded, or uploaded for you from the app), a small replay plays under the card by itself: the path drawn as it's flown, the altitude profile, and the radio scrolling alongside.
- **Display name** (Dashboard → Account): shown as "Flown by …" on the flights and Wrapped recaps you share, and in the link's preview. Empty shows nothing.
- **ATC Wrapped.** Your week, month or year of flying as a story: hours, distance put into perspective, your airports and routes, your softest landing, your readbacks against last time, and for a year your busiest month, longest streak, a standout radio moment and your pilot type. Save any slide as a picture, or share the summary as a link. In the Logbook (with an account), on the Dashboard and on the phone. Only the last finished week, month or year can be seen; the one still going is locked, with a countdown to when it unlocks.
- **Other traffic on the frequency.** Now and then, when the frequency is quiet, the controller talks to other flights, and they read back. The calls use the airport's own runway in use, wind and taxi routes, and airlines that fly there. Nothing is simulated behind them and nothing is for you to answer.
- **Radio range.** An airport's frequencies reach only so far, by the radio horizon and FAA service volumes: ground a few miles, tower 20-60 nm, approach 60-110 nm. Out of range, nobody answers, and the log says why. Centres cover their whole airspace.
- **Stepped climbs.** Departure takes you to 17,000 ft (or your cruise, if lower). Each centre then gives its own usual step, and your cruise as you reach it.
- **Callsign checks.** Another flight's callsign gets "station calling ..., say again your callsign". Speech-to-text slips on your own callsign are fine.
- **Controllers with their own style.** Each station has its usual way of wording each instruction, all standard, and its own pace and rhythm of speech: tower quick, centre measured, the ATIS flat like a recording.
- **Stand by, then an answer.** A question or off-script call the language model can't answer in time gets "stand by", then a longer try (`[llm] patience_s`) before ATC replies.
- **Flight replay.** Pick a flight in the Logbook and watch it again: the aircraft moving along its track on
  the map, the whole radio transcript beside it in step (ATC, your calls, and whether each readback was
  right), and a timeline to scrub with the calls, handoffs, takeoff, landing and alerts marked on it. Play at
  1× to 64×, skip the quiet stretches, and jump from call to call (J and K). It plays from the flight's
  recording, so it's there for every recorded flight, older ones included.
- **Replays on localtc.tech and the phone.** Upload a flight's replay from the Logbook (or turn on "upload
  each flight's replay" in Account) and it plays on the Dashboard's Logbook and in the companion app's new
  Logbook tab. Only the track and the transcript go up, never audio; remove it any time.

### Changed
- A handoff taken with the station's name or "good day" is taken, without the frequency. "Readback correct, contact ground when ready" no longer gets "did you copy?".
- Checking in on the way up gets "continue climb"; saying the altitude again after the check-in is just acknowledged.
- Greetings come with a controller's first transmission only. "Say ride conditions" is asked once a flight.
- A one-taxiway route is "runway 06L, taxi via A4", not "at A4, via A4".
- The companion app's EFB preview moved to Settings, so the new Logbook fits on the tab bar.

### Fixed
- Language model timeouts: a model Ollama had unloaded (a quiet cruise longer than the keep-loaded setting, or that setting on "unload after every call") had to load again mid-flight, 10 to 25 seconds, and the call timed out. During a flight LocalTC now keeps it loaded (refreshed every 10 minutes); the setting is for after the flight. The warm-up also reads the phrasing prompt, not just the understanding one, and a call that still finds the model unloaded says so in the log.
- **Run the language model on the CPU only** (Quick Settings → ATC): leaves the graphics card and its memory to the sim; timeouts doubled to match. The model is reloaded where it should be at the next flight. The log says where Ollama put it (all on the graphics card, on the CPU, or split between them, the slowest), and warns if Ollama holds memory for more than the two contexts LocalTC uses (OLLAMA_NUM_PARALLEL above 2).
- `localtc llm check` measures a cold call and warm ones (load, prompt and answer times), says where the model is, tries either way with `--cpu` / `--gpu`, and says whether Ollama keeps the understanding and phrasing prompts both read (with one context slot they push each other out: OLLAMA_NUM_PARALLEL=2).
- What the language model is told about the moment: every call now shows it, in fixed keys and a fixed order, the callsign, the phase, the station and its role, what the flight is cleared for (altitude, heading, squawk, runway in use), traffic ATC called in the last 3 minutes, ATC's last line and the readback expected. ATC's last line is only shown if it's from the last 5 minutes (returning to a Center sector an hour later no longer shows its old words). The phrasing model is told which controller it speaks for, the runway in use (the same one the template answers give) and the ATIS letter. Measured with `localtc llm eval` against the previous prompt: its answer is usable more often (41 of 49 cases against 35) and the slowest calls are faster (p95 2.3 s against 3.3 s); one case, a "ride's smooth" report, is now taken as an acknowledgement.
- A shared flight's page could show an old card for hours after an update (its scripts were cached by browsers and Cloudflare): the page now loads them by their content's hash.
- Flight cards: a landing with no measured rate shows "---" rather than "0 fpm" (and no Butter badge), and the card carries the real LocalTC logo.
- Standard pressure (STD) in the flight levels was an "altitude deviation" when the aircraft's avionics were on STD and the sim's altimeter setting wasn't. Up high ATC now reads the flight level. "We're on standard" is understood.
- Tower cleared a takeoff with a 777 over the threshold about to land. An aircraft low over the runway now holds the departure.
- "Stopped ahead of you on the taxiway" for aircraft parked at their gates. Only aircraft on the route ahead count now.
- Traffic calls for aircraft just off (or onto) a runway near an airport.
- ATC called with the sim paused.
- A pilot's "request climb" below the filed level lowered the cruise.
- Montreal's 06L was taxied "via A4": the sim names the connector to 06L "A4" as well as 06R's real A4. It's now "via G, C" to the hold on C. A numbered taxiway the sim has in two unconnected places leading to different runways is no longer named at all, and `airport_fixes.toml` (in the LocalTC data folder) corrects an airport's taxiway names and holding points.
- The Dashboard could mix a new page with an old script from the browser's cache: Wrapped went to the Flight Tracker, and the logbook's columns slid one to the left. The site's scripts and styles now carry a version stamp.
- A flight's aircraft was missing from the logbook when the sim wrote its type as `ATCCOM.AC_MODEL_A20N` (the A320neo). Lines without one take it from their recording, and sync again. **Rebuild** in the Logbook measures a line again from its recording (times, landing rate, distance, aircraft) when it came out wrong.
- The Dashboard on a phone: the section bar at the top no longer makes the page wider than the screen.

## [0.3.0] - 2026-09-23

### Added
- **VFR.** Pick IFR or VFR in New Flight (a SimBrief plan fills it in). VFR flights get VFR ATC: a way out
  ("southbound departure approved"), "frequency change approved" or flight following with a code, radar
  contact and handoffs, a Class Bravo clearance when you ask (and an alert if you fly into Class B without
  one), "radar service terminated" near the destination, and pattern entry from wherever you are (downwind
  on your side, or straight-in). Pattern work too: closed traffic, touch and go, the option, full stop.
- **A VFR map.** The Live Map has an IFR / VFR switch. VFR shows terrain (OpenTopoMap) and the airspace
  class around every airport in view (Class B shelves, C, D, or an ICAO control zone or traffic zone) with
  its ceiling and floor like a sectional. The map opens on your flight's rules and switches with them; the
  switch works any time.
- **Emergency diversions.** Declare an emergency far from your destination and ATC finds the nearest
  suitable airport (a runway long enough for your aircraft, an ILS and a tower preferred), offers it, and
  vectors you there when you ask ("request vectors to the nearest suitable airport", or "divert to" a place
  you name), with a new heading if you wander off.
- **ICAO phraseology.** Outside the US and Canada, ATC talks ICAO: QNH in hectopascals, "holding point",
  "decimal", "vacate", flight levels above the local transition altitude, circuits instead of patterns.
  Automatic by region (Quick Settings > ATC), or forced to FAA or ICAO.
- **LocalTC Companion for iPhone** (in `ios/`): sign in with the same email, and the phone shows the map,
  the radio and the flight, with alerts for handoffs and clearances. On the same Wi-Fi it talks to the PC
  directly; elsewhere through the account server, which holds position and radio in memory only. The map
  has the same IFR / VFR switch. Cockpit and Flight Bag tabs are previews for now.

- **The website's Dashboard** (was Logbook), behind the sign-in, with a sidebar of sections: a live **Flight
  Tracker** for the flight you're flying (the map, traffic, frequencies and radio, like the companion app), the
  **Logbook** with an interactive map of every flight, **Support**, and the account.
- **A map of your flights** in the app's Logbook tab too: click a route for its flights, a flight for its route.
- **Support**: write to the developer from the Dashboard or the app (Quick Settings > Support & feedback), signed
  in to the account; the answer comes to its address. It's emailed on; nothing is stored.
- **The companion app's new tabs**: My Flight, Comms (with COM1/COM2 and typing a call to ATC on the same
  Wi-Fi), Frequencies, Airports, and EFB (coming soon).
- A **Buy me a coffee** button in the app. One click and it's gone for good.

### Changed
- **Approach vectors you like a real controller**: onto a downwind on your side, a base turn, then a 30 degree
  intercept that carries the clearance ("maintain 4,000 until established on the localizer, cleared ILS runway
  16L"), with step-down altitudes along the way and an extended downwind when you're too high. Then over to
  tower once you're established.
- **Centres hand you on across the country** (Denver, Salt Lake, Seattle), following the real airspace, even
  with the local altimeter left in up high. Centre descends you via your arrival (or to about 10,000 ft above
  the field), "request descent" near the top of descent gets the descent, and checking in on the way down gets
  "continue descent".
- **Controllers with a bit of personality**: some say "good afternoon" on their first call, handoffs end with
  "good day", "have a good one" or nothing, and common calls vary their wording.
- **Clearance delivery sends you to ground** after the readback: "readback correct, contact Denver Ground
  120.15 when ready".
- **The language model reads only what the grammar can't** (the new default): a correct readback never waits
  for it, and the sim keeps its frames.
- **Taxi readbacks are forgiving** on long routes: a letter or a taxiway lost to speech-to-text is fine, a wrong
  taxiway still isn't.
- The account server passes the flight rules and the flight's airports to the phone, handles support
  messages, and lets the Dashboard's tracker connect (redeploy the Worker, and set its SUPPORT_EMAIL secret).

### Fixed
- An airport's ATIS works when another airport's controller shares its frequency (Denver's ATIS on 125.6).
- "Request gate" and "request parking" are understood; stopping on a taxiway after landing is no longer
  "parked", and moving on isn't a taxi out.
- Ground warns about an aircraft stopped on the taxiway ahead of you.
- Aircraft that never report engine combustion (the CS300) are seen running by their N1 or RPM.
- Tower keeps the parallel runway approach cleared you for; "Seattle-Tacoma" is said properly.

## [0.2.0] - 2026-09-22

### Added
- **Gates.** Ground sends airline flights to a free gate at the destination ("taxi to Gate C14 via ..."),
  sized for the aircraft (heavies get heavy gates) and never one an AI aircraft is parked on. The taxi
  route ends at that gate, and the Live Map pins it. GA still taxis to parking.
- **LocalTC-Setup.exe.** A small Windows installer that fetches the latest release from GitHub, checks it
  against the release's SHA256SUMS and sets it up. No git, no administrator rights.
- **Updates.** The app checks GitHub for a new version once a day (Quick Settings > Updates): tell me,
  install by itself when LocalTC closes, or never ask. It never updates during a flight.
- **A logbook** of every flight (the Logbook tab), kept on your computer.
- **An optional account** that copies the logbook to [localtc.tech](https://localtc.tech/dashboard.html) and
  feeds the companion app. No password: you sign in with a code sent to your email.
- **ATC zones on the Live Map**: the real centres and approach areas the handoffs follow, colour coded,
  with who you're talking to and who's next.

### Changed
- Handoffs follow real airspace (VATSpy and SimAware data, CC BY-SA 4.0) instead of fixed distances.
- The IFR clearance's "expect ... minutes after departure" and the descent come from the SimBrief plan's
  top of climb and top of descent.

### Fixed
- Check-ins that speech recognition mangled, approach clearances given on the downwind, landing clearances
  before final, departures cleared onto a runway with traffic on it, and taxi routes across the runway.

## [0.1.0] - 2026-09-19

The first version: deterministic IFR ATC from clearance to parking, Whisper speech recognition, Piper
voices, a local language model, the copilot, SimBrief plans and the LocalTC app.
