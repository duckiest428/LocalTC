# VFR phraseology: what LocalTC says and understands

Sources: the FAA's controller handbook, **JO 7110.65** (3-8 sequencing, 3-9 departures, 3-10 arrivals, 4-2-8 and
4-2-10 IFR/VFR changes and cancelling IFR, 7-3 VFR-on-top, 7-5 Special VFR, 7-6 radar service to VFR aircraft, 7-8
Class C, 7-9 Class B) for the FAA words; the UK CAA's **CAP 413** Radiotelephony Manual (chapters 3, 4, 5 and 6) for
the ICAO/European words. LocalTC uses the FAA's in the US and Canada and ICAO's elsewhere (`templates/icao/`), and
says the same in the ten other languages (`templates/lang/`).

"✓" is done; "–" is not, and why.

## Before departure

| Situation | Pilot | ATC | |
|---|---|---|---|
| VFR departure, no clearance needed (Class C/D/E/G) | "request taxi, VFR to the north" | taxi route to the runway | ✓ |
| Out of Class B / an ICAO control zone | "request VFR departure to the north" | FAA "cleared out of the Class Bravo airspace northbound, maintain VFR at or below 4,500, departure frequency …, squawk …"; ICAO "after departure cleared to zone boundary via …, climb to altitude …, squawk …" | ✓ |
| Flight following asked on the ground | "request flight following" | "squawk …, departure frequency …" | ✓ |
| Pattern work from the ramp | "we'd like to do some touch and goes" | taxi, then "make left closed traffic, cleared for takeoff" | ✓ |
| Special VFR out of the zone | "request Special VFR out of the zone" | FAA "cleared out of the (airport) surface area, maintain special VFR conditions at or below …"; ICAO "cleared to the zone boundary, Special VFR not above …" | ✓ new |
| Takeoff with the way out | "ready, northbound departure" | "runway 34, northbound departure approved, cleared for takeoff" (7110.65 3-9-10) | ✓ |
| Line up and wait / cancel takeoff | | "runway 34, line up and wait", "cancel takeoff clearance" | ✓ (shared with IFR) |

## Departing and en route

| Situation | Pilot | ATC | |
|---|---|---|---|
| Leaving the tower's area | "request frequency change" | "frequency change approved" (7110.65 7-6-11) | ✓ |
| Flight following in the air | "request flight following" (or just calling approach/centre) | "squawk …", then "radar contact, 12 miles south of …, maintain VFR" | ✓ |
| Class B entry | "request Class Bravo clearance" | "cleared into/through the Class Bravo airspace, maintain VFR at or below …" (7-9-2); without it an alert | ✓ |
| Remain outside | | "remain outside Bravo airspace" / "remain outside Charlie airspace and standby" (7-8-4, 7-9-2) | – LocalTC always clears a flight that asks; entering without asking is an alert |
| Zone transit (tower) | "request transition through the zone northbound" | "transition approved northbound, maintain VFR at or below …, report leaving the zone", then "frequency change approved" | ✓ |
| Traffic advisories | "traffic in sight" / "negative contact" / "looking" | "traffic, 2 o'clock, 3 miles, …" | ✓ (shared) |
| Cancel flight following | "cancel flight following", "terminate radar services", "cancel VFR" | FAA "radar service terminated, squawk VFR, frequency change approved"; ICAO "radar service terminated, squawk 7000, frequency change approved" | ✓ new |
| Near a towered destination | | "radar service terminated, squawk VFR, contact (tower) …" | ✓ |
| UK Basic / Traffic Service | "request Basic Service" | taken as flight following ("Basic Service", "Traffic Service" are heard) | ✓ heard; – ATC still words it as US flight following |
| Pop-up IFR in the air | "request IFR to Boeing Field" | "cleared to (airport) via direct, maintain (altitude), squawk …" (an IFR altitude above the minimum there); IFR from then on | ✓ new |
| VFR-on-top (IFR flights) | | "climb to and report reaching VFR-on-top" (7-3-1) | – rarely flown in a sim, not done |

## The airspace

LocalTC's shapes are simplified (`atc_core/airport/classes.py`): Class B a three-step wedding cake to 10,000 ft, Class C
the surface to 4,000 ft above the field within 5 nm and from 1,200 ft out to 10 nm, Class D 4 nm to 2,500 ft, an ICAO
control zone 10 nm to 2,500 ft, a traffic zone 2.5 nm to 2,000 ft.

| Rule | What happens | |
|---|---|---|
| Class B needs a clearance (91.131) | entering without one: the copilot says so | ✓ |
| Class C needs two-way contact with approach (91.130) | 2.5 nm before it, no contact yet: the copilot says who to call and on what; gone in without it: said | ✓ new |
| Class D needs two-way contact with the tower (91.129) | the same, with the tower | ✓ new |
| An ICAO control zone needs a clearance | calling approach outside the destination's: "cleared to enter the control zone VFR, not above 2,500 feet, report aerodrome in sight" (CAP 413 6.14); the same warnings | ✓ new |
| Two-way contact | the controller there answering you (their callsign back) | ✓ new |
| Class A is IFR only (US from 18,000 ft; SERA: VFR not above FL195) | VFR up there: the copilot says to get lower | ✓ new |
| VFR cruising altitudes (91.159; SERA 5005) | level above 3,000 ft AGL for a minute at the wrong one: "VFR eastbound is odd thousands plus five hundred: 3,500 or 5,500" | ✓ new |
| Mode C veil (91.215: 30 nm of Class B) | transponder not on ALT inside it: the copilot says so | ✓ new |
| VFR clear of cloud | in cloud: the copilot says so | ✓ new |
| 200 knots below Class B / in Class C and D | | – not yet |
| Restricted areas and TFRs | known from the ops data and kept out of directs; no warning yet when VFR heads into one | – not yet |

## Other flights on the frequency

ATC talks to the other aircraft the sim has within about 27 nm, whoever made them (MSFS's own, or another injector's:
FSLTL, AIG): what each one's doing is worked out from where it is and how it's moving (at a gate, taxiing, holding
short, on final, climbing, level), and the calls and readbacks are made for it. It's always on while LocalTC's own
traffic is off; with LocalTC's traffic on, Settings, ATC, "Other traffic on the frequency" says.

## Cancelling and closing

| Situation | Pilot | ATC | |
|---|---|---|---|
| Cancel IFR in the air | "cancel IFR", "cancelling my IFR flight, proceeding VFR" | FAA "IFR cancellation received" (4-2-10); ICAO "roger, IFR flight cancelled at 1432" (CAP 413 3.37). The flight is VFR from then on; with a radar controller the advisories go on | ✓ new |
| … close to an airport with no tower | | FAA "IFR cancellation received, radar service terminated, squawk VFR, frequency change approved" | ✓ new |
| Close the flight plan | "close my flight plan", "cancel our VFR flight plan" | "roger, flight plan closed" (in the air on an IFR plan it's cancelling IFR) | ✓ new |

## Arriving and the pattern

| Situation | Pilot | ATC | |
|---|---|---|---|
| Inbound to a tower | "Paine Tower, N172LT, 10 miles south, inbound for landing with Bravo" | "enter left downwind runway 34, report midfield" / "make straight-in runway 34, report three mile final" (3-10-1); ICAO "join righthand downwind runway 27", "make straight in approach runway 34, report final" | ✓ |
| Special VFR into the zone | "request Special VFR into the zone" | FAA "cleared to enter the (airport) surface area, maintain special VFR conditions at or below …"; ICAO "cleared to enter the control zone, Special VFR not above …" | ✓ new |
| Reporting in the pattern | "midfield downwind", "base", "final" | landing clearance with the wind (3-10-5) | ✓ |
| Traffic on final ahead, you on the downwind | "downwind" | FAA "extend downwind, number two, traffic is a Cessna 172 on final, I'll call your base", then "turn base now"; ICAO "extend downwind, number 2, number 1 is a Cessna 172 on final" (3-8-1; CAP 413 4.46) | ✓ new |
| … you on the base | "base" | FAA "make a left three-sixty for spacing"; ICAO "for spacing orbit left, number 2" (3-8-1; CAP 413 4.48) | ✓ new |
| … you on the final | "final" | "number two, follow the Cessna on final" | ✓ new (and the IFR sequencing on final as before) |
| Touch and go | "request touch and go" | "runway 34, cleared touch and go" | ✓ |
| The option | "request the option" | "runway 34, cleared for the option" | ✓ |
| Stop and go | "request stop and go" | "runway 34, wind …, cleared stop and go" | ✓ new |
| Low approach | "request low approach" | "runway 34, cleared low approach" (3-10-10; CAP 413 4.60) | ✓ new |
| Full stop | "full stop" | "cleared to land" | ✓ |
| Closed traffic in the air | "request closed traffic" | "make left closed traffic runway 34, report midfield downwind" (3-10-11) | ✓ |
| Go-around in the pattern | "going around" | back into closed traffic | ✓ |
| Wrong runway / taxiway lined up | | "go around, you appear to be aligned with the wrong runway" (3-10-5) | – (IFR's go-around only) |
| Overhead join, report initial/break | "request overhead join" | "join overhead runway 20 at 2000 feet", "report initial", "break at midfield" (3-10-12; CAP 413 4.43) | – military and UK-local; not done yet |
| Visual holding at a point | | "hold at Easton" (CAP 413 6.15) | – not done yet |
| UK ATZ at an uncontrolled field | "request join" | "runway 23 left hand, QFE 1021" (CAP 413 4, FISO/AGCS) | – LocalTC treats fields with no tower as untowered (self-announce) |

## Where it lives

- Pilot words: `atc_core/readback/intents.py` (`cancel_ifr`, `cancel_following`, `close_flight_plan`,
  `request_special_vfr`, `request_option` with `low_approach` / `stop_and_go`), and the language model's list
  (`atc_core/llm/understand.py`) for anything said another way or in another language.
- ATC's side: `atc_core/vfr.py` (`_cancel_ifr`, `_vfr_service_ended`, `_close_flight_plan`, `_special_vfr`,
  `_popup_ifr`, `_vfr_spacing`, `_vfr_call_base`).
- Words: `templates/vfr.toml` and `templates/common.toml` (FAA), `templates/icao/` (ICAO), `templates/lang/` (the ten
  languages). Tests: `tests/test_vfr.py`, `tests/test_vfr_more.py`.
