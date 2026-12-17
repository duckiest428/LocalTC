"""What the ground crew says, several ways each so it's never one canned line. The headset's words on the push (``FIXED``)
are the standard ones, the same every time and never put in a language model's words: on a real ramp a brake call misheard
is an aircraft rolling with a tug under it.
"""

import random

from localtc.ground.words import LINES as FOREIGN
from localtc.ground.words_more import ENGLISH, MORE

# How each service is spoken of.
SPOKEN = {"GPU": "the GPU", "OperateJetways": "the jetway", "OperateStairs": "the stairs", "Deboarding": "deboarding",
          "Boarding": "boarding", "Cleaning": "the cleaners", "Catering": "catering", "Refueling": "the fuel truck",
          "Water": "the water truck", "Lavatory": "the lav truck", "DeIce": "de-icing", "Departure": "the tug"}

# Each said several ways (the same words every push sounded canned), every way with the same instruction in it, word for
# word: "release parking brake", "set parking brake", "cleared to start", "hand signal".
FIXED = {
    "brakes_set_first": ("Set parking brake before we connect.", "Before we connect: Set parking brake, please.",
                         "Set parking brake please, then we'll connect."),
    "engines_off_first": ("Shut down the engines first: we don't connect to a running aircraft.",
                          "Engines off first, please: we don't connect to a running aircraft."),
    "stopped_first": ("Come to a full stop on the stand first.", "Full stop on the stand first, please."),
    "release_brakes": ("Tug connected. Release parking brake.", "Tow bar's on, tug connected. Release parking brake.",
                       "Tug connected, bypass pin in. Release parking brake.", "We're connected. Release parking brake, please."),
    "pushing": ("Brakes released, pushing back.", "Brakes released, here we go, pushing back.",
                "Brakes released, we're pushing back now.", "Copy brakes released, pushing back."),
    "cleared_start": ("Cleared to start engines.", "Area's clear. Cleared to start engines.",
                      "Cleared to start engines when you're ready.", "All clear below. Cleared to start engines."),
    "start_later": ("Start engines after the pushback is complete.", "Hold the engines: start up once the pushback's complete.",
                    "Engine start after the push is complete, please."),
    "set_brake": ("Pushback complete. Set parking brake.", "That's the push complete. Set parking brake.",
                  "Pushback complete, we're stopped. Set parking brake, please.", "Push complete. Set parking brake."),
    "brake_again": ("Set parking brake, please confirm when set.", "Set parking brake, and confirm when it's set."),
    "confirm_start": ("Confirm good engine start?", "Good engine start up there? Confirm.", "Confirm good engine start, please."),
    "good_start": ("Good start, I see the engines running.", "Good start, engines look good from here.",
                   "Good start, both running from what I can see."),
    "start_in_gsx": ("GSX is waiting on the good engine start: confirm it in its menu.",),
    "release_again": ("Tug's not moving us: set the parking brake, then release it again.",
                      "We're not moving: set the parking brake, then release it again."),
    "disconnecting": ("Disconnecting. Watch for my hand signal on the {side}.",
                      "Disconnecting now. Watch for my hand signal on the {side}.",
                      "Tug's coming off, pin's out. Watch for my hand signal on the {side}."),
    "disconnecting_no_side": ("Disconnecting. Watch for my hand signal.", "Disconnecting now. Watch for my hand signal.",
                              "Tug's coming off. Watch for my hand signal."),
    "stopping": ("Stopping the push. Set parking brake.", "Holding the push here. Set parking brake."),
}

LINES = {
    "deice_pad_brake": ("De-icing crew at the pad. Set parking brake and we'll start spraying.",
                        "We're at the pad with the trucks: set parking brake, then we'll start."),
    "deice_pad_start": ("Brake's set, starting the de-icing now.", "Thanks, brake set. Spraying now, I'll tell you when you're clean."),
    "deice_pad_own": ("GSX can't de-ice you here: our own trucks are doing it, a few minutes.",
                      "Our own trucks are on it, GSX can't de-ice here. A few minutes."),
    "deice_pad_done": ("De-icing complete, you're clean. Call ground when you're ready to taxi.",
                       "All done, de-icing complete. Contact ground for your taxi."),
    "ack": ("Copy, {list} coming up.", "No problem: {list}. On the way.", "Sure, I'll get {list} moving.",
            "You got it, {list}.", "{List}, on it."),
    "fuel_level": ("Fuel truck's in position. How much do you want? {low} to {high} percent.",
                   "Truck's connected. How much fuel, {low} to {high} percent?"),
    "fuel_loading": ("Copy, {percent} percent.", "{percent} percent it is, loading now."),
    "fuel_noted": ("{percent} percent, got it. I'll tell the truck.",),
    "already": ("{Name}'s already on it.", "{Name} is under way already.", "Already sorted, {name} is working."),
    "already_done": ("{Name} is done already.", "That's finished: {name}."),
    "already_on": ("{Name}'s connected already.", "{Name} is on already."),
    "not_here": ("I can't get you {name} here.", "{Name} isn't available right now."),
    "no_gsx": ("We've got no ground handling set up here: without GSX running I can't get you {name}.",
               "No GSX running, so no {name}, I'm afraid."),
    "gsx_says": ("They say: {message}", "Word from the ramp: {message}"),
    "cleaning_after": ("The cleaners can't start with passengers on board. I'll get them on as soon as everyone's off.",),
    "no_take": ("I've called for {name}, nothing from GSX yet. If nothing turns up, ask me again.",
                "No sign of {name} yet. If nothing turns up, ask me again."),
    "on_stand_first": ("Call us once you're stopped on the stand.", "Not until you're parked on the stand."),
    "fuel_engines": ("No fuel truck with an engine running: shut down first.",),
    "parked_at": ("You're on {parked}.", "We've got you on {parked}."),
    "parked_unknown": ("I can't see which stand you're on from here.",),
    "brake_for_bridge": ("Parking brake first, then I'll bring that up.",),
    "armed": ("Tug's standing by. Call ground for your push, and I'll connect as soon as you're cleared.",
              "Tug's ready when you are. We just need you cleared by ground first."),
    "cleared_push": ("You're cleared, connecting the tug now.", "Ground's cleared you, tug's coming on."),
    "warn_push": ("{List} still going. Push anyway?", "We've still got {list} on. Do you want to push regardless?"),
    "ask_direction": ("Which way do you want it: {choices}?", "Which way on the push? I can do {choices}."),
    "direction": ("Copy, {direction}.", "{Direction}, got it."),
    "push_ack": ("Copy, tug's on its way.", "Roger, getting the tug over to you.", "Copy that, the tug's coming."),
    "no_direction": ("I can't push {direction} from this stand: only {choices}.",),
    "push_under_way": ("Tug's on it already.", "We're on the push already."),
    "no_push": ("There's no push going on.",),
    "cancelled": ("Okay, {name} cancelled.", "No problem, I've called off {name}.", "{Name} stood down."),
    "cancel_nothing": ("{Name} isn't running, nothing to cancel.", "Nothing to call off: {name} isn't on."),
    "cancel_failed": ("I couldn't call off {name}: {why}", "{Name} won't stand down: {why}"),
    "finished": ("Okay, {name} wrapped up now.", "Finishing {name} now."),
    "finish_failed": ("I couldn't finish {name} early: {why}",),
    "off": ("Okay, taking away {name}.", "{Name} coming off now."),
    "off_nothing": ("{Name} isn't on.", "{Name} isn't connected."),
    "off_failed": ("I couldn't take off {name}: {why}",),
    "slot": ("{why} I'll call them as soon as they can come.",),
    "hurrying": ("Copy, I've told them to get a move on with {name}.", "Will do, we'll move {name} along."),
    "cant_hurry": ("They're going as fast as they can, I can't hurry them from here. Want me to finish {name} now instead?",
                   "No way to speed up {name} from here. Shall I wrap it up early?"),
    "ok": ("Okay.", "Fine, leaving it.", "Understood."),
    "say_again": ("Say again?", "Didn't catch that, say again?", "Sorry, say again? I can do fuel, catering, water, lavatory, "
                  "cleaning, de-icing, the GPU, the jetway, stairs and the push."),
    "not_understood_llm": ("Sorry, I lost that one. Say again?",),
    "question": ("GSX is asking: {title}? {choices}.", "{title}? {choices}."),
    "not_parked": ("Not parked as far as GSX knows yet. Once you're stopped on the stand, engines off, ask again.",
                   "GSX doesn't have you parked yet: stop on the stand, engines off, and ask again."),
    "picked": ("Okay: {choice}.", "{Choice}, done."),
    "menu_failed": ("Trouble with GSX on that one: {why}", "GSX won't play on that: {why}"),
    "gate_ok": ("{why}", "Copy. {why}"),
    "gate_refused": ("Can't do that one: {why}", "Unable: {why}"),
    "gate_told": ("I've got you down for that, but this GSX can't follow gate changes from here until it's updated.",),
    "gate_differs": ("You're on {parked}, ATC has you down for {gate}. We'll work you here.",
                     "We've got you at {parked}, not {gate}. Services will come here."),
    "status_none": ("Nothing on the go. Tell me what you need.", "All quiet here, nothing running."),
    "status": ("{report}",),
    "door": ("They're waiting on you: {door}.", "Holding for you: {door}."),
    # Done
    "done_GPU": ("GPU's connected, you've got power.", "Ground power's on."),
    "done_Refueling": ("Fuel's done{fuel}, truck's clear.", "Fuelling complete{fuel}.", "That's the fuel on{fuel}."),
    "done_Catering": ("Catering's finished.", "Catering's done, doors are yours.", "Catering all loaded."),
    "done_Water": ("Water's topped up.", "Potable water's done."),
    "done_Lavatory": ("Lavs are serviced.", "Lavatory service is done."),
    "done_Cleaning": ("Cleaners are finished.", "Cabin's clean, crew's off."),
    "done_DeIce": ("De-icing's complete.", "You're de-iced."),
    "done_OperateJetways": ("Jetway's done.", "That's the jetway moved."),
    "done_OperateStairs": ("Stairs are done.", "That's the stairs sorted."),
    "done_Boarding": ("Boarding's complete.",),
    "done_Deboarding": ("Everyone's off.", "Deboarding's complete."),
    "farewell": ("Have a nice trip to {place}!", "Have a good one, enjoy {place}.", "Safe trip to {place}, see you next time.",
                 "Enjoy {place}, have a good flight."),
    "farewell_no_place": ("Have a nice trip!", "Have a good flight, see you next time.", "Safe trip, have a good one."),
    "done_Departure": ("All clear on the ramp, have a good flight.", "That's you clear, have a good one."),
    "relay_boarding": ("That's one for the cabin crew, I'll pass it on.", "Cabin crew handle that, I'll let them know."),
}


class Words:
    def __init__(self, seed: int = 0, language: str = "") -> None:
        self.rng = random.Random(seed)
        self.language = language
        self.last: dict[str, str] = {}

    def in_language(self, key: str) -> bool:
        """Whether this line is said in the pilot's language: the headset's calls stay in aviation English."""
        return key in FOREIGN.get(self.language, {}) and key not in FIXED

    def line(self, key: str, **values: str) -> str:
        options = FIXED.get(key) or ((FOREIGN[self.language][key], *MORE.get(self.language, {}).get(key, ()))
                                     if self.in_language(key) else (*LINES[key], *ENGLISH.get(key, ())))
        pick = options[0] if len(options) == 1 else self.rng.choice([o for o in options if o != self.last.get(key)])
        self.last[key] = pick
        capitalised = {k[0].upper() + k[1:]: v[0].upper() + v[1:] if v else v for k, v in values.items()}
        return pick.format(**values, **capitalised)


def is_fixed(key: str) -> bool:
    return key in FIXED


def spoken_list(names: list[str]) -> str:
    if len(names) < 2:
        return names[0] if names else ""
    return ", ".join(names[:-1]) + " and " + names[-1]
