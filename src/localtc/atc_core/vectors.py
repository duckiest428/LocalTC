"""Radar vectors onto a final approach: the pattern an approach controller flies an arrival around.

Everything is worked out in the runway's own frame: ``out`` is how far the aircraft is out along the
extended centreline (positive on the approach side), ``side`` how far off it, and on which side.

- **Straight in**: out beyond the base turn and inside a cone around the final, the aircraft is pointed at
  a spot on the centreline it can join at 30 degrees.
- **Downwind**: anywhere else, it joins a downwind leg ``OFFSET_NM`` off the centreline on its own side
  (at 45 degrees from further out), then flies it outbound, parallel to the runway.
- **Base**: abeam a point ``BASE_NM`` out, it turns at right angles towards the centreline.
- **Intercept**: close to the centreline, a 30 degree cut to join the final, about ``GATE_NM`` out.

Too high to make it in from where it is, the aircraft is sent out on a downwind first (``extended``).

Each leg comes with the flying distance still to go, which sets the step-down altitudes: about 250 ft a
mile above the field, never below the altitude the approach starts from.
"""

import math
from dataclasses import dataclass

from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.airport.geometry import RunwayEndGeometry

NM_M = 1852.0
FT_PER_NM = 250  # stepping down: 250 ft for every mile still to fly
GLIDESLOPE_FT_PER_NM = 318  # a three degree glideslope


@dataclass(frozen=True)
class Pattern:
    gate_nm: float  # the final is joined no closer than this
    base_nm: float  # the base leg is this far out
    offset_nm: float  # the downwind is this far from the centreline
    cone_deg: float = 35.0  # within this of the final (seen from the runway), an arrival goes straight in
    lead_nm: float = 2.0  # the base turn is given this much before the base point


JET = Pattern(gate_nm=8.0, base_nm=14.0, offset_nm=5.0)
SLOW = Pattern(gate_nm=5.0, base_nm=10.0, offset_nm=3.5, lead_nm=1.0)
SLOW_KT = 160.0  # flying slower than this, the tighter pattern
# A visual approach's last vector is the final itself ("turn left heading 170, cleared visual approach runway 16L"),
# not a 30 degree cut (heading 203 for Denver's 16L, "that isn't the runway's heading"): given as the turn onto the
# final has to start, a standard rate turn's radius ahead of the centreline (by the angle still to turn), and this
# much more for the call and the pilot.
VISUAL_LEAD_NM = 0.2
# The call and the turn starting take this long (ATC's words, the readback, the heading knob), the aircraft still
# closing on the centreline meanwhile: the turn onto 08L given on a base at 210 knots came with it already through.
VISUAL_LEAD_S = 10.0
AIRLINER_BANK_DEG = 25.0  # the autopilot's bank in a heading turn: the turn's radius at speed is wider than rate one
OUTBOUND_DEG = 135  # further than this off the final's direction, an aircraft is flying away from the runway


def turn_radius_nm(speed_kt: float) -> float:
    """The radius of a turn at ``speed_kt``: rate one where that's a gentle bank, an airliner's 25 degrees above
    (1.4 nm at 210 knots, not rate one's 1.1)."""
    rate_one = speed_kt / 188.5
    banked = speed_kt ** 2 / (11.26 * math.tan(math.radians(AIRLINER_BANK_DEG))) / 6076.1
    return max(rate_one, banked)


@dataclass(frozen=True)
class Vector:
    heading_true: float
    leg: str  # "straight_in", "join" (to the downwind), "downwind", "base", "intercept"
    track_nm: float  # flying distance left to the threshold, this way round
    side: float = 1.0  # which side of the final the pattern is on (+1 right of the landing direction)
    join_nm: float | None = None  # where it meets the final, miles out (straight in, intercept)


CROSSED_NM = 1.5  # a pattern this far over the centreline before its base has changed sides


def _heading(east: float, north: float) -> float:
    return math.degrees(math.atan2(east, north)) % 360


def frame(geo: AirportGeometry, end: RunwayEndGeometry, lat: float, lon: float) -> tuple[float, float]:
    """(out, side) in nm: out along the extended centreline from the threshold, and off it (right of the
    landing direction positive)."""
    x, y = geo.xy(lat, lon)
    c = math.radians(end.heading_true)
    dx, dy = x - end.threshold[0], y - end.threshold[1]
    out = -(dx * math.sin(c) + dy * math.cos(c))
    side = dx * math.cos(c) - dy * math.sin(c)
    return out / NM_M, side / NM_M


def _towards(end: RunwayEndGeometry, out: float, side: float, to_out: float, to_side: float) -> float:
    """The true heading from (out, side) to (to_out, to_side), in the runway frame."""
    c = math.radians(end.heading_true)
    d_out, d_side = to_out - out, to_side - side
    # back to east/north: out is -inbound, side is +right of inbound
    east = -d_out * math.sin(c) + d_side * math.cos(c)
    north = -d_out * math.cos(c) - d_side * math.sin(c)
    return _heading(east, north)


ORDER = {"join": 0, "downwind": 1, "straight_in": 2, "base": 2, "intercept": 3}


def vector(geo: AirportGeometry, end: RunwayEndGeometry, lat: float, lon: float, *, slow: bool = False,
           after: str | None = None, side: float | None = None, heading_true: float | None = None,
           visual: bool = False, speed_kt: float = 0.0) -> Vector:
    """The next leg onto the final. ``after`` is the leg the aircraft was last given and ``side`` the side of
    the final its pattern is on: the pattern only moves on (join, downwind, base, intercept), and stays on its
    side, so an aircraft drifting over a boundary, or across the centreline, isn't turned back."""
    p = SLOW if slow else JET
    out, lateral = frame(geo, end, lat, lon)
    s = side if side is not None and after in ("join", "downwind", "base") else (1.0 if lateral >= 0 else -1.0)
    if after in ("join", "downwind") and side is not None and lateral * side < -CROSSED_NM:
        # Well over on the other side before any base (the turn onto the downwind carried it through the
        # centreline): the pattern's there now. Dubai's downwind ended up 4 miles north of 30L's final with the
        # pattern still taken as south, and the base was "turn left heading 029", away from the final.
        s = 1.0 if lateral >= 0 else -1.0
    off = lateral * s  # towards the pattern's side: negative once across the centreline
    if after not in ("join", "downwind", "base"):
        off = abs(lateral)
    inbound, outbound = end.heading_true % 360, (end.heading_true + 180) % 360
    toward_centreline = (inbound - 90 * s) % 360  # at right angles to the final, towards it
    patterned = after in ("join", "downwind", "base")

    def intercept() -> Vector:
        cut = 1.0 if lateral >= 0 else -1.0  # always from the side it is actually on
        join = out - abs(lateral) * math.sqrt(3)  # a 30 degree cut meets the final here
        return Vector((inbound - 30 * cut) % 360, "intercept", 2 * abs(lateral) + join, cut, join)

    # Flying away from the runway: nearer its reciprocal than a base is. (At 100 degrees, a base on approach's own
    # heading, 108 degrees off the final, counted as flying away: the turn in never came, the flight went through the
    # centreline and was sent back the other way on a base, "turn left heading 306".)
    outbound_now = heading_true is not None and abs(((heading_true - inbound + 540) % 360) - 180) > OUTBOUND_DEG
    crossed = after == "base" and side is not None and lateral * side < 0  # through the final on its base
    if crossed:
        return intercept()  # back to it from the side it's on now, not a base turned round the other way
    if visual and (after == "intercept" or (abs(lateral) <= 3.5 and out >= p.gate_nm - 2 and not outbound_now)):
        cut = 1.0 if lateral >= 0 else -1.0
        to_turn = abs((((heading_true if heading_true is not None else inbound - 90 * cut) - inbound + 540) % 360) - 180)
        speed = max(speed_kt, 120.0)
        # (The whole turn: from a base on 108 degrees off the final, more than a right angle's worth of room; and the
        # call, the readback and the hand on the knob first, closing on the centreline all the while.)
        closing = speed * math.sin(math.radians(min(to_turn, 90.0))) * VISUAL_LEAD_S / 3600.0
        lead = turn_radius_nm(speed) * (1 - math.cos(math.radians(to_turn))) + closing + VISUAL_LEAD_NM
        if after == "intercept" or abs(lateral) <= lead:
            return Vector(inbound, "intercept", out + abs(lateral), cut, out)
        if after == "base" and to_turn >= 60:  # on the base: on it until the turn onto the final
            return Vector((inbound - 90 * cut) % 360, "base", abs(lateral) + out, cut)
        return Vector((inbound - 30 * cut) % 360, "base", 2 * abs(lateral) + out, cut)  # closing in, the final to come
    if after == "intercept" or (abs(lateral) <= 3.5 and out >= p.gate_nm - 2 and not outbound_now):
        return intercept()  # close to the centreline and far enough out: cut in at 30 degrees
    if abs(lateral) <= 3.5 and out >= p.gate_nm - 2:  # flying away from the runway: a base turn first
        cut = 1.0 if lateral >= 0 else -1.0
        return Vector((inbound - 90 * cut) % 360, "base", abs(lateral) + out, cut)
    if after == "base" or (patterned and out >= p.base_nm - p.lead_nm):  # turning takes a mile or two
        return Vector(toward_centreline, "base", abs(off) + max(out, p.gate_nm), s)
    if not patterned and out >= p.base_nm and off <= out * math.tan(math.radians(p.cone_deg)):
        # Out on the approach side, roughly in line: straight at a point it can join at 30 degrees.
        join = max(p.gate_nm, out - off * math.sqrt(3))
        return Vector(_towards(end, out, lateral, join, 0.0), "straight_in", math.hypot(out - join, off) + join, s, join)
    if out >= p.base_nm:
        return Vector(toward_centreline, "base", off + out, s)
    if after == "downwind" or abs(off - p.offset_nm) <= 2.0:
        return Vector(outbound, "downwind", (p.base_nm - out) + abs(off) + p.base_nm, s)
    # Join the downwind at 45 degrees, a little further out than now (from inside it: straight out to it).
    ahead = min(p.base_nm, out + max(2.0, abs(off - p.offset_nm)))
    heading = _towards(end, out, lateral, ahead, s * p.offset_nm)
    track = math.hypot(ahead - out, off - p.offset_nm) + (p.base_nm - ahead) + p.offset_nm + p.base_nm
    return Vector(heading, "join", track, s)


STEEP_FT_PER_NM = 400  # a jet with the speedbrakes out, which has the miles to use them
STEEP_FROM_NM = 15.0  # further than this from the runway, there's room to get down steeper than the glideslope (at 20, an
# A321 at 8,400 ft 19 miles out was sent outbound on a downwind and round, a loop it could have flown straight in from)


def too_high(leg: Vector, altitude_ft: float, elev_ft: float, *, slow: bool = False, margin_ft: float = 0.0) -> bool:
    """Too high to go in this way: more than 1,500 ft above what the miles still to fly can lose (a three degree
    path close in; further out, a steep descent). The miles are the whole way to the threshold, the flying to
    the join included: an arrival 32 miles out at 12,500 ft, joining at 10, has 32 miles to get down in (only
    the 10 had it turned away on a downwind, heading north, from an airport to its south)."""
    miles = leg.track_nm
    rate = STEEP_FT_PER_NM if miles > STEEP_FROM_NM and not slow else GLIDESLOPE_FT_PER_NM  # a light aircraft can't dive
    return altitude_ft - elev_ft > miles * rate + 1500 + margin_ft


LATE_BASE_NM = 3.0  # the base turn can come this much past its point (the gap kept between two vectors)


def turns_ahead(geo: AirportGeometry, end: RunwayEndGeometry, lat: float, lon: float, leg: Vector, *,
                slow: bool = False) -> list[tuple[float, float, float]]:
    """Where the turns still to come after ``leg`` are given, and the true heading of each: (lat, lon, heading)."""
    p = SLOW if slow else JET
    out, lateral = frame(geo, end, lat, lon)
    s, off = leg.side, abs(lateral)
    inbound = end.heading_true % 360
    found: list[tuple[float, float, float]] = []  # (out, off the centreline on the pattern's side, heading)
    if leg.leg == "straight_in" and leg.join_nm is not None and off > 3.5:
        return [(*_at(geo, end, leg.join_nm + (out - leg.join_nm) * 3.5 / off, 3.5 * s), (inbound - 30 * s) % 360)]
    if leg.leg == "join":
        wide = p.offset_nm + math.copysign(min(2.0, abs(off - p.offset_nm)), off - p.offset_nm)
        ahead = min(p.base_nm, out + max(2.0, abs(off - p.offset_nm)))
        done = (off - wide) / (off - p.offset_nm) if off != p.offset_nm else 1.0
        out, off = out + (ahead - out) * done, wide
        found.append((out, off, (inbound + 180) % 360))
    if leg.leg in ("join", "downwind"):
        base = max(out, p.base_nm - p.lead_nm)
        found += [(at, off, (inbound - 90 * s) % 360) for at in (base, base + LATE_BASE_NM)]
        found += [(at, min(off, 3.5), (inbound - 30 * s) % 360) for at in (base, base + LATE_BASE_NM)]
    elif leg.leg == "base":
        found.append((out, min(off, 3.5), (inbound - 30 * s) % 360))
    return [(*_at(geo, end, o, side * s), heading) for o, side, heading in found]


def _at(geo: AirportGeometry, end: RunwayEndGeometry, out: float, side: float) -> tuple[float, float]:
    """The point (out, side) in the runway's frame, as (lat, lon): ``frame`` the other way."""
    c = math.radians(end.heading_true)
    return geo.frame.to_latlon(end.threshold[0] + NM_M * (side * math.cos(c) - out * math.sin(c)),
                               end.threshold[1] - NM_M * (side * math.sin(c) + out * math.cos(c)))


def extended(geo: AirportGeometry, end: RunwayEndGeometry, lat: float, lon: float) -> Vector:
    """Too high to turn in: a downwind outbound on the side the aircraft is on, to make room to get down."""
    out, lateral = frame(geo, end, lat, lon)
    s = 1.0 if lateral >= 0 else -1.0
    return Vector((end.heading_true + 180) % 360, "downwind", out + abs(lateral), s)


def step_altitude(track_nm: float, elev_ft: float, floor_ft: int) -> int:
    """The altitude to be down to with ``track_nm`` still to fly: 250 ft a mile above the field, in whole
    thousands, never below ``floor_ft`` (where the approach itself starts)."""
    wanted = int((elev_ft + track_nm * FT_PER_NM) // 1000 * 1000)
    return max(floor_ft, wanted)
