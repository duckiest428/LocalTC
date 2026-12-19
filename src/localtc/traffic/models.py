"""Which installed model an aircraft is drawn with: FSLTL's for its type and airline when FSLTL is installed, else
FSLTL's unpainted one for the type (its "ZZZZ"), else one of the sim's own of the same size.

FSLTL names its models a few ways: "FSLTL_A359_DAL-Delta", "FSLTL_FAIB_B738_UAL-United_NC" (a painter's prefix),
"FSLTL_CRJ7_SKW_DAL" (SkyWest flying for Delta), "FSLTL A321 DAL Delta"; "-STUB" ones are placeholders its own
injector fills in, never used here.
"""

import re
import zlib
from dataclasses import dataclass, field

from localtc.atc_core.airlines import named

# Types the sim's names and FSLTL's treat as one ("A20N" is drawn as an A320 if that's all there is).
FAMILY = {"A19N": "A319", "A20N": "A320", "A21N": "A321", "B38M": "B738", "B39M": "B739", "B37M": "B737",
          "B3XM": "B739", "A359": "A350", "A35K": "A350", "B788": "B787", "B789": "B787", "B78X": "B787",
          "B77W": "B777", "B77L": "B777", "B772": "B777", "B773": "B777", "B744": "B747", "B748": "B747",
          "A332": "A330", "A333": "A330", "A339": "A330", "A343": "A340", "A346": "A340", "E75L": "E170",
          "E75S": "E170", "E175": "E170", "E170": "E170", "E190": "E190", "E195": "E190", "E290": "E190",
          "CRJ9": "CRJ7", "CRJ7": "CRJ7", "CRJ2": "CRJ7", "BCS1": "BCS3", "BCS3": "BCS3", "DH8D": "DH8D",
          "AT76": "AT76", "AT75": "AT76", "AT45": "AT76", "B752": "B757", "B753": "B757", "B762": "B767",
          "B763": "B767", "B764": "B767"}
# When the type isn't known: by its ADS-B category (A1 light ... A5 heavy).
BY_CATEGORY = {"A1": "C172", "A2": "CRJ9", "A3": "A320", "A4": "B752", "A5": "B77W", "A7": "R44"}
# The sim's own aircraft, by size, when FSLTL has nothing of the type: MSFS 2024's, then 2020's.
STOCK = (("A320", ("A320neo V2", "Airbus A320 Neo Asobo")), ("A321", ("A321",)), ("B738", ("737 Max 8 Passengers",)),
         ("B777", ("777-300ER",)), ("B747", ("747-8i", "Boeing 747-8i Asobo")),
         ("A350", ("A350-900 (No Cabin)", "A350-900 (Default Cabin)")),
         ("A330", ("A330-300 (GE)",)), ("C172", ("Cessna 172 Skyhawk", "Cessna Skyhawk G1000 Asobo")))
# The sim's own AI models ("passive aircraft": MSFS 2024 ships some 250 of them, each in a few liveries; its own traffic
# is drawn with them), by ICAO type, and MSFS 2020's own where it has one. Business jets, turboprops and light aircraft
# come from here first: FSLTL has a handful (a TBM, a CJ4, a DA62), and every GA ramp was the same black and red TBM.
# Airliners only when FSLTL has nothing of the size. A title not installed is skipped.
PASSIVE = {
    "C25C": ("Asobo PassiveAircraft Citation CJ4", "Cessna Citation CJ4", "Cessna CJ4 Citation Asobo"),
    "C25B": ("Asobo PassiveAircraft Citation CJ3", "Asobo PassiveAircraft Citation CJ3 Plus"),
    "C25A": ("Asobo PassiveAircraft Citation CJ2", "Asobo PassiveAircraft Citation CJ2 Plus"),
    "C525": ("Asobo PassiveAircraft Citation CJ1", "Asobo PassiveAircraft Citation CJ1 Plus"),
    "C25M": ("Asobo PassiveAircraft Citation M2",),
    "C510": ("Asobo PassiveAircraft Citation Mustang",),
    "C560": ("Asobo PassiveAircraft Citation V",),
    "C56X": ("Asobo PassiveAircraft Citation XLS", "Asobo PassiveAircraft Citation XLS Plus"),
    "C680": ("Asobo PassiveAircraft Citation Sovereign", "Asobo PassiveAircraft Citation Sovereign Plus"),
    "C68A": ("Asobo PassiveAircraft Citation Latitude",),
    "C700": ("Asobo PassiveAircraft Citation Longitude",),
    "C750": ("Asobo PassiveAircraft Citation X", "Asobo PassiveAircraft Citation X Plus"),
    "E50P": ("Asobo PassiveAircraft Phenom 100",),
    "E55P": ("Asobo PassiveAircraft Phenom 300",),
    "E545": ("Asobo PassiveAircraft Praetor 500", "Asobo PassiveAircraft Legacy 500"),
    "E550": ("Asobo PassiveAircraft Praetor 600",),
    "PC24": ("Asobo PassiveAircraft PC24",),
    "SF50": ("Asobo PassiveAircraft SF50",),
    "B350": ("Asobo PassiveAircraft King Air 350i", "Asobo PassiveAircraft King Air 360", "Beechcraft King Air 350i Asobo"),
    "BE20": ("Asobo PassiveAircraft King Air 200", "Asobo PassiveAircraft King Air 260"),
    "PC12": ("Asobo PassiveAircraft PC12",),
    "TBM9": ("Asobo PassiveAircraft TBM930", "TBM 930 Asobo"),
    "C208": ("Asobo PassiveAircraft C208B", "Asobo PassiveAircraft C208", "Cessna Grand Caravan EX Asobo"),
    "KODI": ("Asobo PassiveAircraft Kodiak",),
    "BE58": ("Asobo PassiveAircraft Baron G58", "Beechcraft Baron G58 Asobo"),
    "BE36": ("Asobo PassiveAircraft Bonanza G36", "Beechcraft Bonanza G36 Asobo"),
    "C172": ("Asobo PassiveAircraft C172", "Cessna Skyhawk G1000 Asobo"),
    "C182": ("Asobo PassiveAircraft C182",),
    "SR22": ("Asobo PassiveAircraft SR22", "Asobo PassiveAircraft SR22T"),
    "SR20": ("Asobo PassiveAircraft SR20",),
    "DA40": ("Asobo PassiveAircraft DA40 NG", "DA40 NG Asobo"),
    "DA42": ("Asobo PassiveAircraft DA42",),
    "DA62": ("Asobo PassiveAircraft DA62", "DA62 Asobo"),
    "C310": ("Asobo PassiveAircraft C310R",),
    "C414": ("Asobo PassiveAircraft C414",),
    "A319": ("Asobo PassiveAircraft A319 CEO",),
    "A320": ("Asobo PassiveAircraft A320 CEO",),
    "A20N": ("Asobo PassiveAircraft A320 NEO",),
    "A321": ("Asobo PassiveAircraft A321 CEO",),
    "A21N": ("Asobo PassiveAircraft A321 NEO",),
    "BCS1": ("Asobo PassiveAircraft A220-100",),
    "BCS3": ("Asobo PassiveAircraft A220-300",),
    "B737": ("Asobo PassiveAircraft B737-700",),
    "B738": ("Asobo PassiveAircraft B737-800",),
    "B739": ("Asobo PassiveAircraft B737-900ER",),
    "B38M": ("Asobo PassiveAircraft B737-Max8",),
    "B39M": ("Asobo PassiveAircraft B737-Max9",),
    "B752": ("Asobo PassiveAircraft B757-200",),
    "B763": ("Asobo PassiveAircraft B767-300ER",),
    "B772": ("Asobo PassiveAircraft B777-200ER",),
    "B77W": ("Asobo PassiveAircraft B777-300ER",),
    "B788": ("Asobo PassiveAircraft B787-08",),
    "B789": ("Asobo PassiveAircraft B787-09",),
    "B744": ("Asobo PassiveAircraft B747-400",),
    "B748": ("Asobo PassiveAircraft B747-8i",),
    "A332": ("Asobo PassiveAircraft A330-200",),
    "A333": ("Asobo PassiveAircraft A330-300",),
    "A359": ("Asobo PassiveAircraft A350-900",),
    "A35K": ("Asobo PassiveAircraft A350-1000",),
    "A388": ("Asobo PassiveAircraft A380-800",),
    "E170": ("Asobo PassiveAircraft E170",),
    "E75L": ("Asobo PassiveAircraft E175",),
    "E190": ("Asobo PassiveAircraft E190",),
    "E195": ("Asobo PassiveAircraft E195",),
    "DH8D": ("Asobo PassiveAircraft DHC-8 400",),
    "AT76": ("Asobo PassiveAircraft ATR72-600",),
    "AT45": ("Asobo PassiveAircraft ATR42-500",),
    "MD11": ("Asobo PassiveAircraft MD11F",),
    "B77L": ("Asobo PassiveAircraft B777-F",),
}
VENDORS = {"FSLTL", "FAIB", "TFS", "FSPXAI", "AIG", "GA"}
# An airline flying in its parent's colours (or close to them) when FSLTL has none of its own: Air Canada Rouge was
# drawn unpainted.
PARENT = {"ROU": "ACA", "JZA": "ACA", "EDV": "DAL", "ENY": "AAL", "PDT": "AAL", "JIA": "AAL", "GJS": "UAL",
          "ASH": "UAL", "AWI": "UAL", "QXE": "ASA", "CFE": "BAW", "SHT": "BAW", "EFW": "BAW", "CLH": "DLH",
          "DLA": "DLH", "KLC": "KLM", "HOP": "AFR", "IBS": "IBE", "ANE": "IBE", "JTA": "JAL", "JAC": "JAL",
          "AKX": "ANA", "QLK": "QFA", "QJE": "QFA", "NZM": "ANZ", "HDA": "CPA", "EZS": "EZY", "EJU": "EZY",
          "BCS": "DHK", "TAM": "LAN", "LPE": "LAN"}
TYPE = re.compile(r"[A-Z][A-Z0-9]{2,3}")
# The first word of a model's airline name that's no airline on its own ("Air" of "Air-Arabia" was Northern Thunderbird).
GENERIC_WORDS = {"air", "aero", "fly", "sky", "jet", "trans", "royal", "star", "sun", "blue", "global", "international",
                 "national", "regional", "express", "atlantic", "pacific", "first", "new", "united states"}


def family(code: str) -> str:
    code = (code or "").upper()
    return FAMILY.get(code, code)


def size_of(code: str) -> str:
    """"heavy", "medium" or "small" (a parking spot's size)."""
    f = family(code)
    if f in ("B777", "B747", "A350", "A330", "A340", "A380", "A388", "B787", "B767", "MD11", "A306", "A30B", "B757"):
        return "heavy"
    if f in ("A320", "A321", "A319", "B738", "B739", "B737", "B733", "B734", "BCS3", "E190", "B752"):
        return "medium"
    return "small"


# Words that make a livery a special scheme, not the airline's everyday colours: Southwest's state "...One"s, retros,
# anniversaries, teams, causes. Every Southwest 737-800 at Las Vegas came out in "Tennessee One".
SPECIAL_WORDS = frozenset({"ONE", "SPECIAL", "RETRO", "HERITAGE", "PRIDE", "CELEBRATION", "ANNIVERSARY", "DISNEY",
                           "STARWARS", "OLYMPIC", "OLYMPICS", "CHRISTMAS", "XMAS", "PINK", "FIFA", "WORLDCUP", "EXPO",
                           "JUBILEE", "LEGACY", "TEAM", "CENTENARY", "CENTENNIAL", "HISTORIC", "HISTORICAL", "MUSEUM",
                           "LOGOJET", "LIVERY", "MARVEL", "POKEMON", "UNICEF", "BREAST", "CANCER", "AWARENESS"})
SPECIAL_SHARE = 0.12  # how often one of an airline's aircraft is in a special scheme, when it has everyday ones too


@dataclass(frozen=True)
class Model:
    title: str
    livery: str
    type: str  # FSLTL's type code ("B738"); "" for the sim's own
    airlines: tuple[str, ...]  # the ICAO codes in its name ("SKW", "DAL")
    generic: bool = False  # FSLTL's unpainted one ("ZZZZ"), or the sim's own in its plain house colours
    special: bool = False  # a special scheme ("..._Southwest_TENNESSEE_ONE", a retro, a team's): now and then, not always


def parse(title: str, livery: str = "") -> Model | None:
    """An FSLTL model's type and airlines from its name; None for anything else (and for its stubs)."""
    both = f"{title} {livery}"
    if "FSLTL" not in both.upper() or "STUB" in both.upper():
        return None
    tokens = [t for t in re.split(r"[_\s]+", title) if t]
    kind = next((t.upper() for t in tokens if t.upper() not in VENDORS and TYPE.fullmatch(t.upper())
                 and re.search(r"\d", t)), "")
    if not kind:
        return None
    after = tokens[[t.upper() for t in tokens].index(kind) + 1:]
    codes = tuple(c for t in after if (c := t.split("-")[0]).isupper() and re.fullmatch(r"[A-Z]{3}", c))
    generic = any(t.upper().startswith("ZZZ") for t in after)
    lead = after[0].split("-")[0] if after else ""
    if not generic and after and not re.fullmatch(r"[A-Z]{3}", lead):
        # Named for the airline, not its code: "FSLTL_B738_Southwest", "FSLTL_FAIB_B737_Southwest-Airlines_FloridaOne"
        # (and "..._Southwest_TENNESSEE_ONE", whose "ONE" is no airline). Every Southwest 737 had been drawn unpainted.
        words = after[0].replace("-", " ")
        first = words.split()[0]
        found = named(words) or (named(f"{after[0]} {after[1]}") if len(after) > 1 else None) \
            or (named(first) if first.lower() not in GENERIC_WORDS else None)
        if found:
            codes = (found,)
    special = bool({w.upper() for t in after[1:] for w in re.split(r"[-\s]+", t)} & SPECIAL_WORDS)
    return Model(title, livery, kind, codes, generic, special)


@dataclass
class ModelPicker:
    """The installed models (MSFS 2024 lists them; 2020's are read from its packages), and the best one for a type
    and airline."""

    models: list[tuple[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._fsltl = [m for t, liv in self.models if (m := parse(t, liv)) is not None]
        self._titles = {t for t, _ in self.models}
        # The sim's own AI models installed, by type: one Model per livery
        liveries: dict[str, list[str]] = {}
        for t, liv in self.models:
            liveries.setdefault(t, []).append(liv)
        self._passive: dict[str, list[Model]] = {}
        for code, titles in PASSIVE.items():
            for title in titles:
                for liv in sorted(set(liveries.get(title, ()))):
                    plain = not liv or liv.upper().endswith(("_0", "_OFFICIAL"))
                    self._passive.setdefault(code, []).append(Model(title, liv, code, (), generic=plain))
        self._cache: dict[tuple[str, str], list[Model]] = {}
        self._light: list[str] | None = None

    @property
    def fsltl(self) -> bool:
        return bool(self._fsltl)

    def has(self, type_code: str) -> bool:
        """Something installed draws this type (FSLTL's, or the sim's own)."""
        return bool(self._pick((type_code or "").upper(), ""))

    def light_ones(self) -> list[str]:
        """The light aircraft, turboprop and business jet types anything installed draws (for the Settings note)."""
        if self._light is None:
            from localtc.traffic.manager import BIZJET_TYPES, GA_TYPES, TURBOPROP_TYPES

            self._light = sorted({t for t in (*BIZJET_TYPES, *TURBOPROP_TYPES, *GA_TYPES) if self.has(t)})
        return self._light

    def pick(self, type_code: str, airline: str = "", category: str = "", seed: str = "") -> tuple[str, str] | None:
        """(title, livery) to create it with, or None when nothing installed fits. ``seed`` (its callsign): which of an
        airline's liveries of the type this one wears, the same each time; mostly its everyday colours, a special
        scheme now and then."""
        code = (type_code or BY_CATEGORY.get(category, "")).upper()
        key = (code, (airline or "").upper())
        if key not in self._cache:
            self._cache[key] = self._pick(*key)
        found = self._cache[key]
        if not found:
            return None
        everyday = [m for m in found if not m.special] or found
        special = [m for m in found if m.special and m not in everyday]
        roll = zlib.crc32(f"{seed}|{code}".encode()) / 0xFFFFFFFF
        pool = special if special and seed and roll < SPECIAL_SHARE else everyday
        m = pool[zlib.crc32(f"{seed}|{key}".encode()) % len(pool)] if seed else pool[0]
        return m.title, m.livery

    def airlines(self) -> set[str]:
        """The airlines anything installed is painted for."""
        return {a for m in self._fsltl if not m.generic for a in m.airlines}

    def fleet(self, airline: str) -> list[str]:
        """The types installed in an airline's everyday colours (its special schemes and its history's aside)."""
        airline = (airline or "").upper()
        return sorted({m.type for m in self._fsltl if airline and airline in m.airlines and not m.generic and not m.special})

    def fleet_type(self, airline: str) -> str:
        """The type an airline has most of among the installed models (its own colours), "" when it has none: what a
        flight of its, of an aircraft nobody could say the type of, most likely is."""
        airline = (airline or "").upper()
        counts: dict[str, int] = {}
        for m in self._fsltl:
            if airline and airline in m.airlines:
                counts[m.type] = counts.get(m.type, 0) + 1 + (m.airlines[0] == airline)
        return max(sorted(counts), key=lambda t: counts[t], default="")

    def painted(self, code: str, rng) -> tuple[str, str] | None:
        """One of the type in an airline's colours, any airline's (a parked one never stands there unpainted)."""
        kin = [m for m in self._fsltl if family(m.type) == family(code.upper()) and not m.generic and m.airlines]
        if not kin:
            return None
        m = rng.choice(sorted(kin, key=lambda m: (m.title, m.livery)))
        return m.title, m.livery

    def _pick(self, code: str, airline: str) -> list[Model]:
        """The models that fit best, all of them (an airline's several liveries of the type), [] for none."""
        if not code:
            return []
        if airline in PARENT and not any(airline in m.airlines and family(m.type) == family(code) for m in self._fsltl):
            airline = PARENT[airline]  # its parent's colours, not none
        best: tuple[float, list[Model]] | None = None
        for m in self._fsltl:
            same, kin = m.type == code, family(m.type) == family(code)
            if not kin:
                if airline and airline in m.airlines and not m.generic and size_of(m.type) == size_of(code):
                    # Its airline's colours on another type of its size (Endeavor's E175 as Delta's CRJ-900) before
                    # the type unpainted: FSLTL has no livery of every airline's every type, and blank ones stood out
                    # all over Minneapolis ("a lot of blank liveries").
                    score = 3.5 + (m.airlines[0] == airline) * 0.25
                    if best is None or score > best[0]:
                        best = (score, [m])
                    elif score == best[0]:
                        best[1].append(m)
                continue
            if airline and airline in m.airlines:
                score = 4.0 + same + (m.airlines[0] == airline) * 0.5  # its own colours (operator first: SkyWest's)
            elif m.generic:
                score = 2.0 + same
            elif not airline:
                score = 1.0 + same  # no airline known (a GA or a private jet): any of the type
            else:
                continue  # another airline's colours would be another flight
            if best is None or score > best[0]:
                best = (score, [m])
            elif score == best[0]:
                best[1].append(m)
        passive = self._passive.get(code) or next((ms for c, ms in self._passive.items() if family(c) == family(code)
                                                   and size_of(c) == size_of(code) and c in FAMILY), [])
        if size_of(code) == "small" and not airline and code not in ("CRJ9", "CRJ7", "CRJ2", "E75L", "E170", "DH8D",
                                                                     "AT76", "AT75", "AT45"):
            # A light aircraft or a business jet: the sim's own in their liveries along with FSLTL's of the type, so a
            # ramp isn't one model in one livery
            found = (best[1] if best is not None else []) + passive
            painted = [m for m in found if not m.generic] or found
            return sorted(painted, key=lambda m: (m.title, m.livery))
        if best is not None:
            return sorted(best[1], key=lambda m: (m.title, m.livery))
        if passive:
            painted = [m for m in passive if not m.generic] or passive
            return sorted(painted, key=lambda m: (m.title, m.livery))
        for kind, titles in STOCK:
            if family(kind) == family(code) or size_of(kind) == size_of(code) and kind != "C172" and size_of(code) != "small":
                for title in titles:
                    if title in self._titles:
                        return [Model(title, "", "", ())]
        return []
