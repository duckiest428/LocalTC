"""The same flight carrying on after the sim loads it again.

A crash in the aircraft's own systems ("wasm crash, just restarting"), or of the whole sim: the pilot loads the flight
again in the air, where it left off or a little further on. The sim says "a flight was loaded", as it does for a new one,
and everything LocalTC knew went: the clearances, the controller it was with, the cabin. Half way over the Atlantic:
"even though I didn't disconnect, literally everything in my app besides the history is reset??"

``FlightContinuity`` sits in front of each part that starts over at a load (ATC, the copilots' flight deck, the cabin). The
sim's load events are held back until the aircraft's next position says which it is: in the air again, near where it was in
the air before, the same flight, and the events are dropped; anywhere else, a new one, and they're passed on as they came."""

from typing import Any

from localtc.sim_api.events import ConnectionStatus, OwnshipState, SimLifecycle
from localtc.sim_api.geo import haversine_nm

LOADS = ("sim_stop", "flight_loaded", "aircraft_loaded")
FLYING_AGL_FT = 500.0
RESUME_NM = 500.0  # back in the air this near where it was (picked up a little further along the route) ...
RESUME_S = 3600.0  # ... within this long (the sim started again and loaded)
SETTLE_S = 180.0  # the aircraft's own load event this soon after it was picked up again belongs to it (it comes 15 s later)
STOPPED_S = 120.0  # stopped, and nothing loaded after this long: what it shows is where it is
RADIO_SETTLE_S = 60.0  # the sim and the aircraft set the radios themselves, this long after: not the pilot tuning


def nowhere(own: OwnshipState) -> bool:
    """The sim's placeholder position, not an aircraft: 0 N 0 E while it loads, 0 N 90 E in its menu."""
    return abs(own.lat) < 0.01 and (abs(own.lon) < 0.01 or abs(own.lon - 90.0) < 0.01)


def _flying(own: OwnshipState) -> bool:
    return not own.on_ground and own.alt_agl_ft > FLYING_AGL_FT


class FlightContinuity:
    def __init__(self) -> None:
        self._last: OwnshipState | None = None  # where it was last, flying or not
        self._held: list[Any] = []
        self._connected: bool | None = None
        self.resumed_t: float | None = None  # when the flight was last picked up again

    def settling(self, t: float, within_s: float = RADIO_SETTLE_S) -> bool:
        """The flight picked up again ``within_s`` ago: the radios and the instruments aren't the pilot's word yet."""
        return self.resumed_t is not None and 0.0 <= t - self.resumed_t <= within_s

    def see(self, ev: Any) -> tuple[list[Any], bool]:
        """``ev`` happened: (the events to go by now, in order; the same flight has just carried on)."""
        if isinstance(ev, OwnshipState):
            if self._held and nowhere(ev):
                return [], False  # (the menu: still to be seen what's loaded)
            last, held = self._last, self._held
            self._last = ev
            if not held:
                return [ev], False
            only_stopped = all(isinstance(e, SimLifecycle) and e.kind == "sim_stop" for e in held)
            if only_stopped and not _flying(ev) and ev.t - held[0].t < STOPPED_S:
                self._last = last
                return [], False  # (loading: the aircraft's on no ground it ever landed on)
            self._held = []
            if last is not None and _flying(ev) and 0.0 <= ev.t - last.t <= RESUME_S \
                    and haversine_nm(last.lat, last.lon, ev.lat, ev.lon) <= RESUME_NM:
                if only_stopped:
                    return [ev], False  # (stopped and flying on, nothing loaded: nothing happened)
                self.resumed_t = ev.t
                return [ev], True
            return [*held, ev], False
        if isinstance(ev, ConnectionStatus):
            back = ev.connected and self._connected is False
            self._connected = ev.connected
            if not back:
                return [ev], False
        elif not (isinstance(ev, SimLifecycle) and ev.kind in LOADS):
            return [ev], False
        if self._last is None or not _flying(self._last) or ev.t - self._last.t > RESUME_S:
            return [ev], False
        if isinstance(ev, SimLifecycle) and ev.kind == "aircraft_loaded" and self.settling(ev.t, SETTLE_S):
            return [], False
        self._held.append(ev)
        return [], False


__all__ = ["FlightContinuity", "nowhere"]
