"""The weather in a real ATIS outside the US, as each country writes it (ATIS.guru's D-ATIS), read for LocalTC's own
ATIS: the wind, visibility, weather, clouds, temperature and dew point, QNH and the transition level.

Zurich's said "WIND 230 DEG, 11 KT. VIS 4000 M, TDZ 10 KM OR MORE. FBL DZ. CLD FEW 1000 FT, SCT 1300 FT, BKN 3000 FT.
T 6. DP 4. QNH 1019 ... TRL 70", and LocalTC's said a METAR's from half an hour before (230 at 5, 10 km, 1018) with a
transition level of its own (80). The same thing elsewhere, in a dozen ways:

    "270/11KT VIS ABV 10KM FEW2000FT BKN3200FT. T9 DP6 QNH 1018HPA. TRL 055"        (Brussels)
    "WIND 290 DEG, 10 KT, VRB BTN 260 AND 320 DEG, 15 KT MAX ... T 8. DP 6"          (Amsterdam)
    "AUTO 26006KT 230V290 9999 NCD 09/05 Q1020. TRANSITION-LEVEL: FL 70"           (Heathrow)
    "RWY01R WIND 030/4KT. CAVOK. TMS12 DPMS13. QNH 1011HPA. TRL FL085"             (Oslo)
    "WIND 360 DEG 4 MPS. CAVOK. T M06 /DP M15. QNH 1042 HPA"                       (Beijing)
    "WND: 180/8. VIS: GREATER THAN 10 KM. CLD: BKN015. TMP: 18. QNH: 1010"          (Melbourne)

What comes after the observation (the trend: "TEMPO VIS 4000 M"; wind shear: "WS, WIND AT 2850 FT QNH 220 DEG 21 KT";
the wind on the final: "WIND FROM 230 DEGREES 19 KT 8 NM ON FINAL") isn't the weather on the field.
"""

import re
from dataclasses import dataclass, replace

from localtc.atc_core.atis.observation import M_PER_SM, Layer, Phenomenon, Weather, metar_weather
from localtc.atc_core.values import Wind

MPS_KT = 1.94384
FT_PER_M = 3.28084
TEN_KM_SM = 10.0  # "10 km or more" (9999, CAVOK): as the METAR's "6+" is read, ten miles

# Where the observation's over: the trend, the remarks
AFTER = re.compile(r"\b(?:TREND|TEMPO|BECMG|BECOMING|NOSIG|RMK|FCST|FORECAST)\b")
# Wind shear reported, the wind higher up or out on the final: not the surface wind
# (looked for before datalink's line ends are taken out: Doha's "RAISED TO 10000 FT. WIND RWY 34R 360 DEG" is its wind)
NOT_SURFACE = re.compile(r"\bWIND\s+AT\s+\d+\s*FT\b.{0,40}?\b\d+\.?\s*(?:KTS?|MPS)\b|"
                         r"\b\d+\s*FT\s+WIND\b.{0,40}?\d+\s*(?:KTS?|MPS)?\b(?=[.\s]|$)|\bWIND\s+FROM\b.{0,60}?\bFINAL\b|\bWS\b,?")
RUNWAY = r"(?:RWY|RUNWAY)\s*\d{1,2}(?!\d)\s*(?:[LRC]\b|LEFT\b|RIGHT\b|CENTER\b|CENTRE\b)?"
# "WIND 230 DEG, 11 KT", "WND TDZ 260 DEG 10 KT", "WIND RWY 16L TDZ 120/6KT", "SFC WIND 040 DEG, 3 KT", "WIND: 170/7KT",
# "WIND VRB, 2 KT", "WIND VRB05KT", "WIND 360 DEG 4 MPS", "WND: 180/8" (Melbourne's knots unsaid)
SPELLED_WIND = re.compile(rf"\bW(?:I)?ND\b\s*:?(?:\s*(?:TDZ|SFC|SURFACE|END|MID|{RUNWAY}))*\s*(\d{{3}}|VRB)\s*(?:DEG(?:REES)?)?"
                          r"\s*,?\s*/?\s*(\d{1,3})\s*(?:G\s*(\d{1,3}))?\s*(KTS?|MPS)?(?![\d/])")
# "WIND VRB BTN 220 AND 320 DEG, 2 KT" (Geneva: the range first, then the speed)
VRB_FIRST = re.compile(r"\bW(?:I)?ND\b\s*:?\s*VRB\s+(?:BTN|BETWEEN)\s+(\d{3})\s*(?:DEG)?\s*(?:AND|-)\s*(\d{3})\s*(?:DEG)?"
                       r"\s*,?\s*(\d{1,3})\s*(KTS?|MPS)")
# The METAR's group: "26006KT", "14008G16KT", "VRB01KT", "36004MPS"
METAR_WIND = re.compile(r"(?<![\w/])(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)\b")
BARE_WIND = re.compile(r"(?<![\w/])(\d{3})\s*/\s*(\d{1,3})\s*(KTS?|MPS)\b")  # Brussels' "270/11KT", no "wind" before it
VARIABLE = re.compile(r"\b(?:VRB|VRBL|VARIABLE|VARYING)\s+(?:BTN|BETWEEN)\s+(\d{3})\s*/?\s*(?:DEG\s*)?(?:AND|-)\s*(\d{3})|"
                      r"(?<![\w/])(\d{3})V(\d{3})\b")
MAX_GUST = re.compile(r"\b(\d{1,3})\s*(KTS?|MPS)\s+MAX\b")  # Amsterdam's "15 KT MAX, 6 KT MNM": the gusts
VISIBILITY = re.compile(rf"\bVIS(?:IBILITY)?\b\s*:?(?:\s*(?:TDZ|{RUNWAY}))*\s*(ABV|ABOVE|GT|GREATER\s+THAN|MORE\s+THAN)?\s*"
                        r"(?:(\d{1,5})\s*(KM|M|SM)\b|(\d{4})\b)\s*(OR\s+MORE)?")  # (a figure alone is metres: "VIS 9999")
METAR_VISIBILITY = re.compile(r"^\s*(?:\d{3}V\d{3}\s+)?(?:(\d{4})(?:NDV)?|(\d{1,2})KM|(\d{1,2})SM)\b")
WEATHER = re.compile(r"(?:(?<=\s)|^)(?:(FBL|MOD|HVY)\s+)?([-+])?((?:TS|FZ|SH|DR|BL)?(?:RA|DZ|SN|SG|FG|BR|HZ|FU|GR|GS|PL)+)(?=\s|$)")
SPELLED_LAYER = re.compile(r"\b(FEW|SCT|BKN|OVC)\s*(?:CB|TCU)?\s*(\d{3,5})\s*(FT|M)\b")
METAR_LAYER = re.compile(r"\b(FEW|SCT|BKN|OVC|VV)(\d{3})(?:CB|TCU|CU|SC|ST|AC|NS)?(?![\d/])(?!\s*(?:FT|M)\b)")
NO_CLOUD = re.compile(r"\b(?:NCD|NSC|SKC|CLR|NIL\s+CLD|CAVOK)\b")
TEMPERATURES = re.compile(r"\b(?:T|TMP|TEMP|TEMPERATURE)\s*:?\s*(MS|M|-|\+)?\s*(\d{1,2})\b"
                          r"(?:\s*[,/]?\s*(?:DP|DEW\s*POINT|DEWPOINT)\s*:?\s*(MS|M|-|\+)?\s*(\d{1,2})\b)?")
METAR_TEMPERATURES = re.compile(r"(?<![\w/])(M?\d{2})/(M?\d{2})?(?![\w/])")
QNH = re.compile(r"\bQNH\s*:?\s*(\d{3,4})(?!\d)|(?<![\w/])Q(\d{4})\b")  # ("QNH 1011HPA")
ALTIMETER = re.compile(r"(?<![\w/])A(\d{4})\b")
TRANSITION = re.compile(r"\b(?:TRL|TL|TRANSITION[\s-]*LEVEL)\s*:?\s*(?:FL\s*)?(\d{2,3})\b")


@dataclass(frozen=True)
class Observed:
    """What a real ATIS says of the weather on the field; None for anything it doesn't say."""

    wind_dir: int | None = None  # degrees; None: variable (or no wind said)
    wind_kt: int | None = None
    gust_kt: int | None = None
    variable: tuple[int, int] | None = None  # the range it varies over
    wind_true: bool = False  # from a METAR's group (true north), not spelled out (magnetic)
    visibility_sm: float | None = None
    cavok: bool = False
    weather: tuple[Phenomenon, ...] | None = None  # None: not read (no observation in it); (): none
    sky: tuple[Layer, ...] | None = None  # (): no cloud
    temperature_c: int | None = None
    dewpoint_c: int | None = None
    qnh_hpa: int | None = None
    altimeter_inhg: float | None = None
    transition_level: int | None = None  # FL

    @property
    def any(self) -> bool:
        return any(v is not None for v in (self.wind_kt, self.visibility_sm, self.sky, self.temperature_c, self.qnh_hpa,
                                           self.altimeter_inhg))

    @property
    def altimeter(self) -> float | None:
        """inHg, from whichever it gives."""
        if self.altimeter_inhg is not None:
            return self.altimeter_inhg
        return round(self.qnh_hpa / 33.8639, 2) if self.qnh_hpa else None


def _flat(upper: str) -> str:
    """One line, datalink's line ends gone: "CLD FEW 1000 FT, BKN. 2600 FT" is one sentence."""
    text = re.sub(r"(?<=\S)\.(?=\s|$)", " ", upper)
    return " ".join(text.replace(",", " , ").split()).replace(" , ", ", ")


def _signed(sign: str | None, value: str) -> int:
    return -int(value) if sign in ("MS", "M", "-") else int(value)


def _metar_celsius(text: str) -> int:
    return -int(text[1:]) if text.startswith("M") else int(text)


def read(text: str) -> Observed:
    """The observation in a real ATIS's text (as published, any case)."""
    upper = " ".join(text.upper().split())
    upper = _flat(NOT_SURFACE.sub(" ", upper))
    level = TRANSITION.search(upper)
    transition = int(level.group(1)) if level else None
    if transition is not None and transition < 10:
        transition = None
    # The weather now: what comes before the trend, without wind shear and the wind aloft
    now = AFTER.split(upper, maxsplit=1)[0]

    wind_dir = wind_kt = gust = None
    variable = None
    wind_true = False
    start = None  # where the observation starts (the weather and temperatures are looked for from here)
    metar_end = None  # just past a METAR's wind group: its visibility follows it
    found = []
    if (m := VRB_FIRST.search(now)) is not None:
        found.append((m.start(), "vrb_first", m))
    if (m := SPELLED_WIND.search(now)) is not None:
        found.append((m.start(), "spelled", m))
    if (m := METAR_WIND.search(now)) is not None:
        found.append((m.start(), "metar", m))
    if not found and (m := BARE_WIND.search(now)) is not None:
        found.append((m.start(), "bare", m))
    if found:
        start, how, m = min(found, key=lambda f: f[0])
        if how == "vrb_first":
            variable = (int(m.group(1)), int(m.group(2)))
            speed, unit = int(m.group(3)), m.group(4)
            wind_kt = round(speed * MPS_KT) if unit == "MPS" else speed
        else:
            direction, speed = m.group(1), int(m.group(2))
            unit = m.group(4) if how in ("spelled", "metar") else m.group(3)
            scale = MPS_KT if unit == "MPS" else 1.0
            wind_kt = round(speed * scale)
            if how in ("spelled", "metar") and m.group(3):
                gust = round(int(m.group(3)) * scale)
            wind_dir = None if direction == "VRB" else int(direction) % 360 or 360
            wind_true = how == "metar"
            if how == "metar":
                metar_end = m.end()
        after = now[m.end():m.end() + 60]
        if variable is None and (v := VARIABLE.search(after)) is not None:
            variable = (int(v.group(1) or v.group(3)), int(v.group(2) or v.group(4)))
        if gust is None and (g := MAX_GUST.search(after)) is not None:
            gust = round(int(g.group(1)) * (MPS_KT if g.group(2) == "MPS" else 1.0))
        if wind_kt == 0:
            wind_dir = 0
    scope = now[start:] if start is not None else now

    cavok = bool(re.search(r"\bCAVOK\b", scope))
    visibility = None
    if cavok:
        visibility = TEN_KM_SM
    elif (v := VISIBILITY.search(scope)) is not None:
        visibility = _visibility(int(v.group(2) or v.group(4)), v.group(3) or "M", bool(v.group(1) or v.group(5)))
    elif metar_end is not None and (v := METAR_VISIBILITY.search(now[metar_end:])) is not None:
        if v.group(1):
            visibility = _visibility(int(v.group(1)), "M", False)
        elif v.group(2):
            visibility = _visibility(int(v.group(2)), "KM", False)
        else:
            visibility = float(v.group(3))

    codes = []
    for strength, sign, code in WEATHER.findall(scope):
        sign = sign or {"FBL": "-", "MOD": "", "HVY": "+"}.get(strength, "")
        # "RADZ" (rain and drizzle) is its first: rain
        code = re.sub(r"^((?:TS|FZ|SH|DR|BL)?(?:RA|DZ|SN|SG|FG|BR|HZ|FU|GR|GS|PL)).*", r"\1", code)
        codes.append(f"{sign}{code}")
    weather = metar_weather(" ".join(codes)) if codes else (() if start is not None else None)

    layers = []
    for m in SPELLED_LAYER.finditer(scope):
        base = int(m.group(2))
        feet = base * FT_PER_M if m.group(3) == "M" else base
        layers.append((m.start(), Layer(m.group(1), int(round(feet / 100.0)) * 100)))
    for m in METAR_LAYER.finditer(scope):
        layers.append((m.start(), Layer(m.group(1), int(m.group(2)) * 100)))
    sky: tuple[Layer, ...] | None = tuple(layer for _, layer in sorted(layers, key=lambda x: x[0])) or None
    if sky is None and NO_CLOUD.search(scope):
        sky = ()

    temperature = dewpoint = None
    if (m := TEMPERATURES.search(scope)) is not None:
        temperature = _signed(m.group(1), m.group(2))
        dewpoint = _signed(m.group(3), m.group(4)) if m.group(4) else None
    elif (m := METAR_TEMPERATURES.search(now[metar_end:] if metar_end is not None else scope)) is not None:
        temperature = _metar_celsius(m.group(1))
        dewpoint = _metar_celsius(m.group(2)) if m.group(2) else None

    qnh = altimeter = None
    if (m := QNH.search(now)) is not None:
        qnh = int(m.group(1) or m.group(2))
        if not 850 <= qnh <= 1090:
            qnh = None
    elif (m := ALTIMETER.search(scope)) is not None:
        altimeter = int(m.group(1)) / 100.0
    return Observed(wind_dir=wind_dir, wind_kt=wind_kt, gust_kt=gust, variable=variable, wind_true=wind_true,
                    visibility_sm=visibility, cavok=cavok, weather=weather, sky=sky, temperature_c=temperature,
                    dewpoint_c=dewpoint, qnh_hpa=qnh, altimeter_inhg=altimeter, transition_level=transition)


def _visibility(value: int, unit: str | None, or_more: bool) -> float:
    """Statute miles: "10 KM OR MORE", "9999" and anything from 10 km up as ten miles (the METAR's "6+")."""
    if unit == "SM":
        return float(value)
    metres = value * 1000 if unit == "KM" or (unit is None and value <= 50) else value
    if metres >= 9999 or (or_more and metres >= 10000):
        return TEN_KM_SM
    return round(metres / M_PER_SM, 2)


def onto(weather: Weather | None, observed: Observed, *, magvar: float) -> Weather | None:
    """``weather`` (the METAR's, or None without one) with everything the real ATIS says of its own in its place.
    ``magvar``: east +. None: neither says enough for an ATIS (no wind, no QNH)."""
    if weather is None:
        if observed.wind_kt is None and observed.altimeter is None:
            return None
        weather = Weather(wind=Wind(direction_mag=0, speed_kt=0))
    if observed.wind_kt is not None:
        direction = observed.wind_dir or 0
        if observed.wind_kt and direction:
            true = direction if observed.wind_true else (direction + magvar) % 360
            mag = int(round((true - magvar) / 10.0) * 10) % 360 or 360 if observed.wind_true else direction
        else:
            true, mag = 0.0, 0
        low, high = observed.variable if observed.variable is not None else (None, None)
        weather = replace(weather, wind=Wind(direction_mag=mag if observed.wind_kt else 0, speed_kt=observed.wind_kt),
                          wind_dir_true=float(true), gust_kt=observed.gust_kt, variable_from=low, variable_to=high)
    if observed.visibility_sm is not None:
        weather = replace(weather, visibility_sm=observed.visibility_sm)
    if observed.weather is not None:
        kinds = {p.kind for p in observed.weather}
        weather = replace(weather, reported=observed.weather,
                          precip="snow" if "SN" in kinds else "rain" if "RA" in kinds else "")
    if observed.sky is not None:
        clear = None if observed.sky else (5000 if observed.cavok else 12000)
        weather = replace(weather, sky=observed.sky, clear_below_ft=clear)
    elif observed.cavok:
        weather = replace(weather, sky=(), clear_below_ft=5000)
    if observed.temperature_c is not None:
        weather = replace(weather, temperature_c=observed.temperature_c, dewpoint_c=observed.dewpoint_c)
    if observed.altimeter is not None:
        weather = replace(weather, altimeter_inhg=observed.altimeter)
    return weather
