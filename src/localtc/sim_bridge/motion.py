"""LocalTC's own aircraft moving smoothly in the sim (its traffic, ``AiTrack``).

The traffic knows where each aircraft is a second or so at a time (live positions every few seconds, carried on in
between); the sim draws them every frame. So the bridge carries each one on from its last update by dead reckoning
(its speed, climb and turn), writes it to the sim as often as it can be seen to matter (many times a second close
by, less far away), and when an update lands somewhere else than it was being shown, eases the difference out over a
few seconds instead of jumping.

It's flown as a crew flies it: the nose points the way it's going (on a taxiway too, never sideways), it rolls into a
turn and out of it at an airliner's roll rate and banks as far as the turn takes (``Track.at``), and the pitch changes
gently. Turning on the heading alone, wings level, then snapping to a bank, looked robotic.
"""

import math
from dataclasses import dataclass, field

from localtc.sim_api.geo import advance, bearing_deg

M_PER_NM = 1852.0
M_PER_DEG = 111_320.0
HORIZON_S = 60.0  # carried on this long past its last update at most, then held where it got to (a few missed
# reports must never stop one in mid-air)
HORIZON_GROUND_S = 8.0  # on the ground: a few seconds at most (one driving on past its last report ran into a terminal)
GROUND_WAIT_S = 8.0  # on the ground, shown ahead of the real one: slowed so it's caught up in about this long
ROLL_DPS = 5.0  # how quickly it rolls into a turn and out (an airliner: a few degrees a second)
MAX_BANK = 25.0
# The most its nose swings a second (on the ground the traffic steers itself: traffic/ground.py, 15 at most)
YAW_DPS_AIR, YAW_DPS_GROUND = 4.0, 20.0
PITCH_DPS = 2.0
# On the ground, its height follows the ground under it no quicker than this: the sim's ground is asked every second
# or two, and each answer snapped it up or down a few feet ("the traffic twitches up and down", landed ones "have a
# tough time sticking to the ground").
GROUND_FT_S = 4.0
LOOK_S = 1.0  # the way it's going: from where it is to where it is this much later
# How often it's written to the sim, by its distance from the user: every frame or so while it can be seen moving
# (traffic called at five miles in the cruise stepped along twice a second, 100 m a step at the speeds up there),
# far away once a second is plenty.
RATES = ((15.0, 1 / 30), (30.0, 1 / 15), (60.0, 1 / 4), (math.inf, 1.0))


def _wrap(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


@dataclass
class Track:
    """One aircraft as the bridge is moving it."""

    object_id: int
    lat: float
    lon: float
    alt_ft: float
    hdg: float
    gs_kt: float
    vs_fpm: float
    turn_dps: float
    on_ground: bool
    pitch: float
    bank: float
    t0: float  # when this was where it is (monotonic)
    blend_s: float = 3.0
    # The difference from where it was shown when this update came, eased out over blend_s.
    off: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    ground_ft: float | None = None  # the ground under it plus its own height off it (from the sim)
    sunk_ft: float = 0.0  # shown this far under where it is (a copy not to be seen yet)
    ground_at: tuple[float, float] | None = None  # ... where that was asked for
    ground_asked_nm: float = 0.0  # ... and how far the user was then (the sim's ground is coarse far from them)
    ground_next: float = 0.0  # ... and when it's asked for next
    next_write: float = 0.0
    frozen: bool = False
    steer_sent: float | None = None  # the nose wheel's angle last sent to the sim
    lights: tuple = field(default_factory=tuple)
    # What's being shown (the nose, the wings, the pitch), changed gently from one write to the next.
    shown: tuple[float, float, float, float] | None = None  # (when, heading, bank, pitch)
    ground_shown: tuple[float, float] | None = None  # (when, the height shown on the ground)

    def raw(self, now: float) -> tuple[float, float, float, float]:
        """Lat, lon, altitude and heading on its own reckoning, without the easing."""
        dt = min(max(0.0, now - self.t0), HORIZON_GROUND_S if self.on_ground else HORIZON_S)
        lat, lon, hdg = advance(self.lat, self.lon, self.hdg, self.gs_kt, self.turn_dps, dt)
        alt = self.alt_ft + self.vs_fpm * dt / 60.0
        return lat, lon, alt, hdg

    def position(self, now: float) -> tuple[float, float, float, float]:
        """Lat, lon, altitude and heading with the easing, before the attitude is smoothed."""
        lat, lon, alt, hdg = self.raw(now)
        k = max(0.0, 1.0 - (now - self.t0) / self.blend_s) if self.blend_s > 0 else 0.0
        k = k * k * (3 - 2 * k)  # eased: no sudden stop at the end
        lat, lon = lat + self.off[0] * k, lon + self.off[1] * k
        alt, hdg = alt + self.off[2] * k, (hdg + self.off[3] * k) % 360
        if self.on_ground and self.ground_ft is not None:
            alt = self.ground_ft
        return lat, lon, alt, hdg

    def at(self, now: float) -> tuple[float, float, float, float, float, float]:
        """Lat, lon, altitude, heading, pitch and bank to show now (``sunk_ft`` under it, one not to be seen yet)."""
        lat, lon, alt, hdg, pitch, bank = self._at(now)
        return lat, lon, alt - self.sunk_ft, hdg, pitch, bank

    def _at(self, now: float) -> tuple[float, float, float, float, float, float]:
        """Where it is: the nose the way it's going, the wings rolled into the turn it's making."""
        lat, lon, alt, hdg = self.position(now)
        if self.on_ground and self.ground_ft is not None:
            g = self.ground_shown
            if g is not None and 0 < now - g[0] < 5:
                step = GROUND_FT_S * (now - g[0])
                alt = g[1] + max(-step, min(step, alt - g[1]))
            self.ground_shown = (now, alt)
        else:
            self.ground_shown = None
        ahead = self.position(now + LOOK_S)
        moved = math.hypot((ahead[0] - lat) * M_PER_DEG, (ahead[1] - lon) * M_PER_DEG * math.cos(math.radians(lat)))
        if moved > 1.5 * LOOK_S and not self.on_ground:  # flying: the nose along the path
            hdg = bearing_deg(lat, lon, ahead[0], ahead[1])
        # On the ground the nose is the heading sent (its track, or the way it points being pushed back): the path
        # through a correction swung it left and right, and backwards on a push it turned round.
        if self.shown is None or not 0 < now - self.shown[0] < 5:
            bank = 0.0 if self.on_ground else self.bank
            self.shown = (now, hdg, bank, self.pitch)
            return lat, lon, alt, hdg, self.pitch, bank
        then, was_hdg, was_bank, was_pitch = self.shown
        dt = now - then
        yaw = YAW_DPS_GROUND if self.on_ground else YAW_DPS_AIR
        turn = max(-yaw * dt, min(yaw * dt, _wrap(hdg - was_hdg)))
        hdg = (was_hdg + turn) % 360
        if self.on_ground:
            want = 0.0
        else:  # the bank that turn takes at this speed (rate one at 250 kt: about 25 degrees)
            v = max(self.gs_kt, 100.0) * M_PER_NM / 3600.0
            want = max(-MAX_BANK, min(MAX_BANK, math.degrees(math.atan(v * math.radians(turn / dt) / 9.81))))
        bank = was_bank + max(-ROLL_DPS * dt, min(ROLL_DPS * dt, want - was_bank))
        pitch = was_pitch + max(-PITCH_DPS * dt, min(PITCH_DPS * dt, self.pitch - was_pitch))
        self.shown = (now, hdg, bank, pitch)
        return lat, lon, alt, hdg, pitch, bank

    def update(self, new: "Track", now: float) -> None:
        """A new state: the difference from what's being shown now is eased out from here."""
        shown = self.position(now)
        self.lat, self.lon, self.alt_ft, self.hdg = new.lat, new.lon, new.alt_ft, new.hdg
        self.gs_kt, self.vs_fpm, self.turn_dps = new.gs_kt, new.vs_fpm, new.turn_dps
        self.pitch, self.bank, self.blend_s, self.t0 = new.pitch, new.bank, new.blend_s, now
        if self.on_ground != new.on_ground:
            self.on_ground = new.on_ground
        if self.sunk_ft != new.sunk_ft:
            # Up into sight: at the ground's height at once, asked again there (not eased up to it)
            self.sunk_ft, self.ground_shown, self.ground_next, self.ground_at = new.sunk_ft, None, 0.0, None
        lat, lon, alt, hdg = self.raw(now)
        if self.on_ground and self.gs_kt > 0:
            # Shown ahead of where it really is (the reports lag): eased backwards it reversed down the taxiway. It
            # carries on from where it's shown, slower, or waits, until the real one has caught up.
            u = math.radians(self.hdg)
            ahead_m = (shown[0] - lat) * M_PER_DEG * math.cos(u) \
                + (shown[1] - lon) * M_PER_DEG * math.cos(math.radians(lat)) * math.sin(u)
            if ahead_m > 1.0:
                self.lat += ahead_m * math.cos(u) / M_PER_DEG
                self.lon += ahead_m * math.sin(u) / (M_PER_DEG * math.cos(math.radians(lat)))
                speed = self.gs_kt * M_PER_NM / 3600.0
                self.gs_kt = max(0.0, speed - ahead_m / max(self.blend_s, GROUND_WAIT_S)) * 3600.0 / M_PER_NM
                lat, lon, alt, hdg = self.raw(now)
        alt_shown = shown[2] if not (new.on_ground and self.ground_ft is not None) else alt
        self.off = (shown[0] - lat, shown[1] - lon, alt_shown - alt, _wrap(shown[3] - hdg))

    def interval(self, user: tuple[float, float] | None, lat: float, lon: float) -> float:
        if user is None:
            return RATES[1][1]
        nm = math.hypot((lat - user[0]) * M_PER_DEG, (lon - user[1]) * M_PER_DEG * math.cos(math.radians(lat))) / M_PER_NM
        return next(every for within, every in RATES if nm <= within)
