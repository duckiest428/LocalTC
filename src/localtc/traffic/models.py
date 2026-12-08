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
    generic: bool = False  # FSLTL's unpainted one ("ZZZZ")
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
        self._cache: dict[tuple[str, str], list[Model]] = {}

    @property
    def fsltl(self) -> bool:
        return bool(self._fsltl)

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
        if best is not None:
            return sorted(best[1], key=lambda m: (m.title, m.livery))
        for kind, titles in STOCK:
            if family(kind) == family(code) or size_of(kind) == size_of(code) and kind != "C172" and size_of(code) != "small":
                for title in titles:
                    if title in self._titles:
                        return [Model(title, "", "", ())]
        return []
