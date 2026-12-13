"""The sim's own charts (MSFS 2024's LIDO and FAA ones) in the EFB's Charts tab: chosen there, shown inside the sim.

The sim gives its charts to pages inside it only, and draws them itself (a chart's picture is a live view of the sim's;
its file isn't to be had outside). So the two halves talk through here: the EFB asks for an airport's list and picks a
chart; LocalTC's window in the sim (the toolbar panel, ``LocalTCCharts.js``), while it's open, asks what's wanted
(``wanted``), hands over the lists the sim gives it (``given``) and shows the chart picked.
"""

import re
import time
from collections.abc import Callable
from typing import Any

PROVIDERS = ("LIDO", "FAA")
SEEN_S = 6.0  # the sim's window asked this lately: it's open
ASK_AGAIN_S = 20.0  # a list asked for and not come: asked for once more
KINDS = {  # LIDO's and the FAA's kinds of chart, under the EFB's headings
    "Ground": ("AGC", "APC", "AFC", "AOI", "LVC", "APD", "HOT", "LAH"),
    "SID": ("SID", "SIDPT", "SID Initial Climb", "ObstDep", "DP", "ODP"),
    "STAR": ("STAR",),
    "Approach": ("IAC", "VAC", "IAP", "MIN"),
}
NAMES = {"AGC": "Ground chart", "APC": "Parking chart", "AFC": "Airport facility chart", "AOI": "Airport information",
         "LVC": "Low visibility chart"}  # LIDO names these by their letters
FIRST = {"PARKED": "Ground", "PUSHBACK": "Ground", "TAXI_OUT": "Ground", "RUNWAY_HOLD": "SID", "TAKEOFF": "SID",
         "DEPARTURE": "SID", "CRUISE": "STAR", "ARRIVAL": "STAR", "APPROACH": "Approach", "LANDING": "Approach",
         "TAXI_IN": "Ground"}
NUMBERS = {"ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5", "SIX": "6", "SEVEN": "7", "EIGHT": "8", "NINE": "9"}


def _plain(name: str) -> str:
    """"LUCKI 1 RNAV" and the FAA's "LUCKI ONE (RNAV)" as the plan has it: "LUCKI1"."""
    words = [NUMBERS.get(w, w) for w in re.findall(r"[A-Z0-9]+", name.upper())]
    return "".join(w for w in words if w != "RNAV")


def grouped(charts: list[dict], *, procedure: str = "", runway: str = "") -> dict[str, list[dict]]:
    """The sim's charts under the EFB's headings, the flight's own procedure and its runway's approaches at the top of
    theirs and marked (``mine``)."""
    out: dict[str, list[dict]] = {k: [] for k in (*KINDS, "Other")}
    for c in charts:
        kind = next((k for k, of in KINDS.items() if c.get("kind") in of), "Other")
        name = str(c.get("name") or "")
        mine = (kind in ("SID", "STAR") and bool(procedure) and _plain(procedure) in _plain(name)) or (
            kind == "Approach" and bool(runway) and re.search(rf"(?<![0-9]){re.escape(runway)}(?![0-9LRC])", name) is not None)
        out[kind].append({"id": str(c.get("id") or ""), "name": NAMES.get(name, name), "mine": mine})
    return {k: sorted(v, key=lambda c: not c["mine"]) for k, v in out.items() if v}


def first(groups: dict[str, list[dict]], phase: str, *, arriving: bool) -> list[str]:
    """The charts the phase wants first: the flight's own of that kind, or all of it."""
    kind = FIRST.get(phase, "Ground")
    if arriving and kind == "SID":
        kind = "STAR"
    charts = groups.get(kind, [])
    return [c["id"] for c in charts if c["mine"]] or [c["id"] for c in charts][:1]


class SimCharts:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.seen_t = float("-inf")  # when the sim's window last asked
        self.no_charts = False  # it's a sim without them (MSFS 2020)
        self.lists: dict[tuple[str, str], list[dict] | None] = {}  # what the sim gave; None: none for that airport
        self.asked: dict[tuple[str, str], float | None] = {}  # what the EFB wants, and when the window was last told
        self.picked: dict[str, Any] | None = None  # the chart to show, with its number (a new one for each pick)
        self._n = 0

    @property
    def open(self) -> bool:
        return self.clock() - self.seen_t <= SEEN_S

    # --- the EFB's side ----------------------------------------------------------------------------------------

    def charts(self, icao: str, provider: str) -> tuple[str, list[dict]]:
        """(how it stands, the charts): "ready"; "none" for an airport without; "loading"; "closed", the sim's window
        not open; "unsupported", a sim without charts of its own."""
        key = (icao, provider)
        if key in self.lists:
            got = self.lists[key]
            return ("ready", got) if got else ("none", [])
        if self.open and self.no_charts:
            return "unsupported", []
        self.asked.setdefault(key, None)
        return ("loading" if self.open else "closed"), []

    def pick(self, chart_id: str) -> dict | None:
        """``chart_id`` shown in the sim: the chart, or None for one the sim never gave."""
        for (icao, _), charts in self.lists.items():
            for c in charts or ():
                if c["id"] == chart_id:
                    self._n += 1
                    name = str(c.get("name") or "")
                    self.picked = {"n": self._n, "id": chart_id, "icao": icao, "name": NAMES.get(name, name)}
                    return self.picked
        return None

    # --- the sim's window's side -------------------------------------------------------------------------------

    def wanted(self) -> dict[str, Any]:
        self.seen_t = now = self.clock()
        ask = [k for k, t in self.asked.items() if t is None or now - t >= ASK_AGAIN_S]
        self.asked.update(dict.fromkeys(ask, now))
        return {"ask": [{"icao": i, "provider": p} for i, p in ask], "show": self.picked}

    def given(self, args: dict) -> None:
        if "supported" in args:
            self.no_charts = not args["supported"]
        if args.get("closed") is not None and self.picked is not None and self.picked["n"] == args["closed"]:
            self.picked = None  # put away in the sim
        icao, provider = str(args.get("icao") or "").upper(), str(args.get("provider") or "")
        if not icao or provider not in PROVIDERS:
            return
        self.asked.pop((icao, provider), None)
        if args.get("failed"):  # the sim couldn't just now: asked for again when the EFB looks
            return
        self.lists[(icao, provider)] = [
            {"id": str(c.get("id") or ""), "name": str(c.get("name") or ""), "kind": str(c.get("kind") or "")}
            for c in args.get("charts") or () if isinstance(c, dict) and c.get("id")] or None
