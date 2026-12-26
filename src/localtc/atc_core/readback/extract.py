"""Readback element extractors: find values for each element anywhere in a normalized transmission.

Each extractor returns every candidate it finds. The parser then decides:
the expected value among the candidates means correct, other candidates mean
incorrect, and no candidates means missing.
"""

import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any

from localtc.atc_core.readback.normalize import FILLERS, Token, normalize
from localtc.atc_core.values import Approach, Callsign

Extractor = Callable[[list[Token], Any], list[Any]]


@dataclass(frozen=True)
class Unclear:
    """A value that isn't a valid one but is probably the expected one misheard ("12.1" for 120.1)."""

    heard: str

    def __str__(self) -> str:
        return self.heard

SIDE_WORDS = {"left": "L", "right": "R", "center": "C", "centre": "C", "l": "L", "r": "R", "c": "C"}
NOT_CALLSIGN_WORDS = {
    "and", "to", "via", "for", "at", "of", "on", "in", "is", "by", "up", "we", "i", "a", "an", "it", "as", "or", "so",
    "go", "be", "do", "no", "ok", "hi", "my",
}


def _words(tokens: list[Token]) -> list[str]:
    return [t.text for t in tokens]


def _find_phrase(tokens: list[Token], phrase: tuple[str, ...], start: int = 0) -> list[int]:
    """Indices just after each occurrence of ``phrase`` (word tokens).

    Filler words are dropped from the phrase as well as from the tokens: normalize() never keeps
    "the", so a phrase written with it ("get the departure") would otherwise never match at all."""
    words = _words(tokens)
    phrase = tuple(w for w in phrase if w not in FILLERS)
    n = len(phrase)
    return [i + n for i in range(start, len(words) - n + 1) if tuple(words[i : i + n]) == phrase]


def _has_any(tokens: list[Token], *phrases: tuple[str, ...]) -> bool:
    return any(_find_phrase(tokens, p) for p in phrases)


def _number(tokens: list[Token], i: int) -> str | None:
    return tokens[i].text if 0 <= i < len(tokens) and tokens[i].kind == "number" else None


# --- runways ------------------------------------------------------------------------


def _runway_at(tokens: list[Token], i: int) -> tuple[str, int] | None:
    """A runway ident starting at token ``i``: <34> [left|l|L]."""
    num = _number(tokens, i)
    if num is None or not num.isdigit() or not 1 <= int(num) <= 36:
        return None
    ident, used = f"{int(num):02d}", 1
    if i + 1 < len(tokens) and tokens[i + 1].text in SIDE_WORDS:
        ident += SIDE_WORDS[tokens[i + 1].text]
        used = 2
    return ident, used


def runways(tokens: list[Token], expected: Any = None) -> list[str]:
    """Runway assignments; a runway named in "hold short (of) runway X" is a hold-short, not an assignment."""
    words = _words(tokens)
    found = []
    for i in _find_phrase(tokens, ("runway",)):
        before = words[max(0, i - 3) : i - 1]
        if before[-1:] == ["short"] or before[-2:] == ["short", "of"]:
            continue
        if (hit := _runway_at(tokens, i)) is not None:
            found.append(hit[0])
    # A side makes a bare number a runway too: "34 left", or "34L" written (a word "l", not the letter "Lima").
    for i, token in enumerate(tokens):
        if i > 0 and tokens[i - 1].text in ("runway", "short", "of"):
            continue  # handled above, or a hold-short
        side = tokens[i + 1] if i + 1 < len(tokens) else None
        if token.kind == "number" and side is not None and side.kind == "word" and side.text in SIDE_WORDS:
            hit = _runway_at(tokens, i)
            if hit and hit[0] not in found:
                found.append(hit[0])
    # Straight after the clearance, a number is the runway: "cleared to land 06".
    for phrase in (("to", "land"), ("for", "takeoff"), ("for", "take", "off")):
        for i in _find_phrase(tokens, phrase):
            if i < len(tokens) and tokens[i].kind == "number" and (hit := _runway_at(tokens, i)) and hit[0] not in found:
                found.append(hit[0])
    return found


def hold_short(tokens: list[Token], expected: Any = None) -> list[str]:
    found = []
    for i in _find_phrase(tokens, ("hold", "short")) + _find_phrase(tokens, ("holding", "short")):
        j = i
        while j < len(tokens) and tokens[j].text in ("of", "runway"):
            j += 1
        if (hit := _runway_at(tokens, j)) is not None:
            found.append(hit[0])
    if found or expected is None:
        return found
    if _has_any(tokens, *CONTRARY_TO_HOLDING):
        # "Cleared for takeoff runway 27" answering "hold short runway 27" names the right runway and
        # the opposite instruction: the most dangerous readback there is, never a hold short.
        return found
    # "Hold short" is two quiet words that speech-to-text mangles into one ("holshore", "holtoire",
    # even "portrait"), and no list of spellings will cover them all. The runway is the part that
    # matters and it comes through clearly, so naming the one ATC said to hold short of is enough.
    wanted = normalize_runway(str(expected))
    bare = wanted.rstrip("LRC")
    for i, token in enumerate(tokens):
        if token.kind != "number":
            continue
        if i > 0 and tokens[i - 1].kind == "letter" and len(token.text) <= 2:
            continue  # a taxiway's number ("delta eight" is D8), not the runway 08
        hit = _runway_at(tokens, i)
        if hit is None:
            continue
        heard = normalize_runway(hit[0])
        # A runway with no side takes the next letter it hears, and the next letter is often the ATIS
        # ("hold short runway 13 ... Romeo is current" reads as 13R), so compare without one.
        if heard == wanted or (wanted == bare and heard.rstrip("LRC") == bare):
            return [wanted]
    return found


# Words that say the aircraft is going onto the runway, which a hold-short readback can't contain.
CONTRARY_TO_HOLDING = (("takeoff",), ("take", "off"), ("line", "up"), ("lining", "up"), ("cross",), ("crossing",),
                       ("cleared", "to", "land"), ("clear", "to", "land"))


def normalize_runway(ident: str) -> str:
    digits = "".join(c for c in ident if c.isdigit())
    return f"{int(digits):02d}{ident[len(digits):].upper()}" if digits else ident.upper()


# --- numbers ---------------------------------------------------------------------------


MAX_ALTITUDE_FT = 60000


def _altitude_value(tokens: list[Token], i: int) -> int | None:
    # "flight level 350", or "FL350" the way it is written on the screen and typed back.
    spelled = i < len(tokens) and tokens[i].text == "flight" and i + 1 < len(tokens) and tokens[i + 1].text == "level"
    short = i < len(tokens) and tokens[i].text == "fl" and _number(tokens, i + 1) is not None
    if spelled or short:
        num = _number(tokens, i + (2 if spelled else 1))
        if num is None or not num.isdigit():
            return None
        # A flight level is three digits. Words that follow run into it when they are digits too:
        # "flight level three five zero, one zero minutes after departure" is FL350, not FL35010.
        return int(num[:3]) * 100
    num = _number(tokens, i)
    if num is None or not num.isdigit():
        return None
    value = int(num)
    if value < 100:  # "maintain one zero" is not an altitude; "maintain 5" isn't either
        return None
    return value if value <= MAX_ALTITUDE_FT else None


TRANSITION_FT = 18000  # at or above this ATC talks in flight levels, so a bare "350" is one
BARE_LEVEL_FT = 10000  # (Europe's flight levels start far lower: "170" for Zurich's FL170 was "read back the altitude")


def _bare_flight_level(value: int, expected: Any) -> int:
    """ "maintain 350" for FL350: above the transition altitude the words "flight level" get dropped.

    Only when ATC's own value is a flight level, so "maintain 500" for a helicopter at 500 feet keeps
    its meaning and a genuinely wrong number is still wrong.
    """
    try:
        wanted = int(expected)
    except (TypeError, ValueError):
        return value
    return wanted if 100 <= value <= 600 and wanted >= BARE_LEVEL_FT and value * 100 == wanted else value


def altitudes(tokens: list[Token], expected: Any = None) -> list[int]:
    found = []
    starts = _find_phrase(tokens, ("maintain",)) + _find_phrase(tokens, ("maintaining",)) + [
        i for word in ("climb", "descend", "descent")  # "climb to 3,200", "descend 3,000" (not "climbing 5,000": a check-in)
        for i in _find_phrase(tokens, (word, "to")) + _find_phrase(tokens, (word,)) + _find_phrase(tokens, (word, "now", "to"))
        + _find_phrase(tokens, (word, "now"))  # "descend now to FL110", "climb now FL240"
    ] + [  # "climbing to 8,000", "descending to 6,000", "down to 4,000": the readback as pilots say it
        i for phrase in (("climbing", "to"), ("descending", "to"), ("down", "to")) for i in _find_phrase(tokens, phrase)
    ] + [  # VFR limits: "at or below 4,500" (FAA), "not above 3,000 feet" (ICAO); China's "initial altitude 6,000"
        i for phrase in (("at", "or", "below"), ("not", "above"), ("initial", "altitude"))
        for i in _find_phrase(tokens, phrase)
    ]
    if expected is not None:
        # "Descending 6,500", "climbing one two thousand", "out of 4,000 for 8,000": the altitude given, said as
        # the pilot goes for it. Only that one: "climbing 5,000" is otherwise where the aircraft is.
        starts += [i for word in ("climbing", "descending", "for") for i in _find_phrase(tokens, (word,))
                   if _altitude_value(tokens, i) is not None
                   and _bare_flight_level(_altitude_value(tokens, i), expected) == _int(expected)]

    for i in sorted(set(starts)):
        if (value := _altitude_value(tokens, i)) is not None:
            if (value := _bare_flight_level(value, expected)) not in found:
                found.append(value)
    for i, token in enumerate(tokens):  # "5000 feet"
        if token.kind == "number" and i + 1 < len(tokens) and tokens[i + 1].text in ("feet", "ft"):
            if (value := _altitude_value(tokens, i)) is not None and value not in found:
                found.append(value)
    if not found and expected is not None:
        # "Climb and maintain" came out of speech-to-text as "climateane", leaving only "flight level
        # three five zero" to go on. A flight level that is the one ATC gave is the readback, whatever
        # the words before it became. Only ever the expected value, so a wrong level stays wrong, and
        # only a stated flight level, so "up to five thousand" is still too vague to accept.
        levels = [i for i, token in enumerate(tokens) if token.text == "flight" and i + 1 < len(tokens)
                  and tokens[i + 1].text == "level" and (i == 0 or tokens[i - 1].text != "expect")]
        if any((value := _altitude_value(tokens, i)) is not None and _bare_flight_level(value, expected) == int(expected)
               for i in levels):
            found.append(int(expected))
    if not found and expected is not None and not _has_any(tokens, ("expect",), ("climbing",), ("descending",), ("through",),
                                                            ("leaving",), ("out", "of")):
        # "Six thousand five hundred, Air Canada 779": the altitude alone, as pilots read one back. Taken only when
        # it's the altitude ATC gave, and not a report of where the aircraft is ("out of 4,000", "climbing 6,500").
        if any(t.kind == "number" and _altitude_value(tokens, i) == int(expected) for i, t in enumerate(tokens)):
            found.append(int(expected))
        elif tokens and tokens[0].kind == "number" and (value := _altitude_value(tokens, 0)) is not None \
                and _bare_flight_level(value, expected) == int(expected):
            found.append(int(expected))  # "One seven zero, Emirates 86": the level alone, said first (FL170)
    return found


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def cruise_altitudes(tokens: list[Token], expected: Any = None) -> list[int]:
    found = []
    for i in _find_phrase(tokens, ("expect",)) + _find_phrase(tokens, ("expecting",)):
        if (value := _altitude_value(tokens, i)) is not None:
            if 100 <= value < 1000 and _int(expected) == value * 100:
                value = _int(expected)  # "expect 110, 10 minutes after": the hundreds of feet ("11010 minutes")
            elif 1000 <= value < 10000 and _int(expected) == value * 10 and _int(expected) >= TRANSITION_FT:
                # "Expect flight level 39 20 minutes after": FL390's zero run into the "two zero" minutes that follow
                value = _int(expected)
            if (value := _bare_flight_level(value, expected)) not in found:
                found.append(value)
    return found


def _as_frequency(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    if "." not in text and text.isdigit():
        # "1202" / "124675": pilots often drop "point"
        if len(text) in (4, 5, 6) and 118 <= int(text[:3]) <= 136 and not text.endswith("00"):
            value = float(f"{text[:3]}.{text[3:]}")
        else:
            return None
    return round(value, 3) if 118.0 <= value <= 136.975 else None


def _dropped_digit(text: str, expected: Any) -> bool:
    """ "12.1" for 120.1, "119.7" for 119.75: speech-to-text lost one digit of the expected frequency."""
    try:
        want = f"{float(expected):.3f}".rstrip("0").rstrip(".").replace(".", "")
    except (TypeError, ValueError):
        return False
    heard = text.replace(".", "").replace(",", "")
    if not heard.isdigit() or len(heard) != len(want) - 1 or len(heard) < 3:
        return False
    return any(want[:i] + want[i + 1:] == heard for i in range(len(want)))


def _doubled_digit(text: str, expected: Any) -> bool:
    """ "120.555" for 120.55: speech-to-text saying one digit of the expected frequency twice ("O'Hare Tower on 120.555"
    got "switch to 120.55", and the pilot had said it right)."""
    try:
        want = f"{float(expected):.3f}".rstrip("0").rstrip(".").replace(".", "")
    except (TypeError, ValueError):
        return False
    heard = text.replace(".", "").replace(",", "")
    if not heard.isdigit() or len(heard) != len(want) + 1:
        return False
    return any(heard[:i] + heard[i + 1:] == want and heard[i] == heard[i - 1] for i in range(1, len(heard)))


def _point_as_zero(text: str, expected: Any) -> bool:
    """ "132005" for 132.05: the "point" heard as a zero ("tower on 1, 3, 2, 0, 0, 5"), and nothing else different."""
    try:
        want = f"{float(expected):.3f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return False
    whole, _, decimals = want.partition(".")
    return text.isdigit() and len(whole) == 3 and bool(decimals) and text == f"{whole}0{decimals}"


def _with_to(text: str, expected: Any) -> bool:
    """ "121.02" for 121.0: the frequency and the "to" after it ("121.0 to Montreal Ground") run together; "121.01"
    the same with "one" or "on" ("121.0, on ground, ready")."""
    try:
        want = f"{float(expected):.3f}".rstrip("0")
    except (TypeError, ValueError):
        return False
    return "." in text and text in {(want if not want.endswith(".") else want + "0") + d for d in "12"}


def frequencies(tokens: list[Token], expected: Any = None) -> list[float]:
    tokens = _last_decimal_apart(tokens)
    found = []
    for i, token in enumerate(tokens):
        if token.kind != "number":
            continue
        if i > 0 and tokens[i - 1].text in ("squawk", "code", "runway", "maintain", "heading", "expect", "level", "climbing"):
            continue
        if expected is not None and _with_to(token.text, expected):
            found.append(float(expected))
        elif "." in token.text and expected is not None and _doubled_digit(token.text, expected):
            found.append(float(expected))
        elif expected is not None and _point_as_zero(token.text, expected):
            found.append(float(expected))
        elif (value := _as_frequency(token.text)) is not None:
            found.append(value)
        elif token.text.isdigit() and isinstance(expected, float) and expected == int(token.text):
            found.append(expected)  # "tower on 121" for 121.0
        elif "." in token.text and expected is not None and _dropped_digit(token.text, expected):
            # "12.42" for 120.42: speech-to-text losing a digit of the very frequency ATC gave, every time it's said
            # ("confirm 120.42" went round and round). Taken as said.
            found.append(float(expected))
    if not found and expected is not None and _in_pieces(tokens, expected):
        found.append(float(expected))
    return found


# What speech-to-text makes of the digits and the "decimal" between a frequency's numbers: "one to one the small 705"
DIGITS_HEARD = {"to": "2", "too": "2", "for": "4", "ate": "8", "won": "1", "tree": "3", "fife": "5"}
DECIMAL_HEARD = {"decimal", "small", "dismal", "decimals", "decimo", "point", "the", "a", "dec", "this"}
NOT_FREQUENCY = ("squawk", "code", "runway", "maintain", "heading", "expect", "level", "climbing", "gate", "stand")


def _in_pieces(tokens: list[Token], expected: Any) -> bool:
    """The very frequency ATC gave, written down in pieces: "121, 705", "One to one the small 705" for 121.705. Both were
    "read back the frequency". Only with every digit of it there, in order and nothing else between."""
    try:
        want = f"{float(expected):.3f}".replace(".", "")
    except (TypeError, ValueError):
        return False
    bare = want.rstrip("0")
    for i, token in enumerate(tokens):
        if token.kind != "number" or (i > 0 and tokens[i - 1].text in NOT_FREQUENCY):
            continue
        if len(token.text) == len(want) + 1 and token.text.isdigit() \
                and any(token.text[:k] + token.text[k + 1:] == want for k in range(len(token.text))):
            return True  # one digit too many to be any frequency, and this one without it: "1251025" for 121.025
        digits = ""
        for nxt in tokens[i:]:
            text = nxt.text.replace(".", "")
            if nxt.kind == "number" and text.isdigit():
                digits += text
            elif nxt.text in DIGITS_HEARD:
                digits += DIGITS_HEARD[nxt.text]
            elif nxt.text not in DECIMAL_HEARD:
                break
            if len(digits) >= len(bare) and digits.rstrip("0") == bare and len(digits) <= len(want):
                return True
            if not want.startswith(digits):
                break
    return False


EIGHT_HEARD = {"a", "ate", "eight", "hate"}  # "decimal zero eight" written down "0A"


def _last_decimal_apart(tokens: list[Token]) -> list[Token]:
    """A frequency's last decimal written down on its own: "118.0, 8" and "118 decimal 0A" (its "eight" heard as "A")
    are 118.08. (Barajas's tower handoff, read back right twice, was "read back the frequency", then "negative".)"""
    out: list[Token] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if token.kind == "number" and re.fullmatch(r"1\d\d\.0", token.text) and nxt is not None \
                and ((nxt.kind == "number" and re.fullmatch(r"\d", nxt.text)) or (nxt.kind == "word" and nxt.text in EIGHT_HEARD)):
            digit = nxt.text if nxt.kind == "number" else "8"
            out.append(replace(token, text=token.text + digit))
            i += 2
            continue
        out.append(token)
        i += 1
    return out


def squawks(tokens: list[Token], expected: Any = None) -> list[str]:
    found = []
    for i in _find_phrase(tokens, ("squawk",)) + _find_phrase(tokens, ("squawking",)) + _find_phrase(tokens, ("code",)) \
            + _find_phrase(tokens, ("transponder",)):
        num = _number(tokens, i)
        if num and len(num) == 4 and all(c in "01234567" for c in num):
            found.append(num)
    return found


SPEED_WORDS = (("speed",), ("knots",), ("knot",), ("kts",), ("slow",), ("maintain",), ("maintaining",), ("reduce",),
               ("reducing",), ("increase",), ("increasing",), ("slowing",))


def speeds(tokens: list[Token], expected: Any = None) -> list[int]:
    """An assigned airspeed: "reduce speed to 210 knots", "210 knots", "maintain 180"."""
    found = []
    for i, token in enumerate(tokens):
        if token.kind != "number" or not token.text.isdigit():
            continue
        value = int(token.text)
        if not 60 <= value <= 400:
            continue
        near = [tok.text for tok in tokens[max(0, i - 3) : i + 3]]
        if any(word[0] in near for word in SPEED_WORDS) and value not in found:
            found.append(value)
    return found


def headings(tokens: list[Token], expected: Any = None) -> list[int]:
    found = []
    for i in _find_phrase(tokens, ("heading",)):
        num = _number(tokens, i)
        if num and num.isdigit() and len(num) == 4 and num.endswith("0") and 0 < int(num) // 10 <= 360:
            num = num[:-1]  # "heading 3500": speech-to-text's "three fifty zero" for 350
        if num and num.isdigit() and 0 <= int(num) <= 360:
            found.append(int(num) % 360 or 360)
    if not found and expected is not None and _find_phrase(tokens, ("present", "heading")):
        found.append(int(expected))  # "present heading": the one given was the one it's on
    return found


# --- taxi routes, approaches, callsigns -------------------------------------------------------------

# Words that sit between taxiway names without ending the route: "via B, holding point C",
# "via A then B". "hold short runway 25L" ends it anyway, because "runway" is not one of these.
ROUTE_FILLER = ("and", "then", "hold", "holding", "short", "point", "at", "to")


def _split_run_together(tokens: list[Token], expected: Any) -> list[Token]:
    """Taxiways speech-to-text ran together, split again: "via FA, G, Z" for "via F, A, G, Z" (the route given has F
    then A: "FA", one word, matched none of it, and the readback was "negative")."""
    want = [str(n).lower().replace(" ", "") for n in expected] if expected else []
    if len(want) < 2:
        return tokens
    out: list[Token] = []
    for token in tokens:
        if token.kind == "word" and 2 <= len(token.text) <= 6 and token.text not in want:
            split = next((want[i:j] for i in range(len(want)) for j in range(i + 2, len(want) + 1)
                          if "".join(want[i:j]) == token.text), None)
            if split is not None:
                out += [Token("letter" if len(n) == 1 and n.isalpha() else "word", n) for n in split]
                continue
        out.append(token)
    return out


def taxi_routes(tokens: list[Token], expected: Any = None) -> list[tuple[str, ...]]:
    tokens = _split_run_together(tokens, expected)
    names = {str(n).lower() for n in expected} if expected else set()
    names |= {n.split()[0] for n in names if " " in n}  # "link 54": "link" is a taxiway's word (Heathrow's links)
    # "GATE4" said "gate four": its word too, or the route stopped at "gate" (Barajas, a perfect readback "negative").
    names |= {m[1] for n in names if (m := re.fullmatch(r"([a-z]{2,})\s*\d{1,2}", n))}
    found = [route for start in _find_phrase(tokens, ("via",)) if (route := _route_at(tokens, start, names)[0])]
    if not found and expected is not None:
        # "Taxi runway 27, B, B6, C6, C, C1": read back without "via". With a route to compare against, every
        # taxiway name said is the route, in order, skipping the letter of a runway ("25 L") and a callsign
        # ("Delta 2543"); words in between are speech-to-text slips ("Foxtrop") that the comparison forgives.
        skip = _runway_letters(tokens) | _holding_points(tokens) | _gate_names(tokens)
        route: list[str] = []
        i = 0
        while i < len(tokens):
            article = tokens[i].kind == "word" and tokens[i].text in ("a", "i") \
                and not (i + 1 < len(tokens) and tokens[i + 1].kind == "number"
                         and f"{tokens[i].text}{tokens[i + 1].text}" in names)  # "a gate": taxiway A is "alpha";
            # (but "I9" written by speech-to-text is the route's I9: Barajas's readback lost it and was "negative")
            if i not in skip and not article and _is_route_token(tokens[i], names) and not _callsign_letter(tokens, i):
                taken, end = _route_at(tokens, i, names, filler=False)
                if taken:
                    route.extend(taken)
                    i = end
                    continue
            i += 1
        if len(route) >= 2:
            found.append(tuple(route))
    return found


def _is_route_token(token: Token, names: frozenset[str] | set[str] = frozenset()) -> bool:
    # (A number too where the route given has a taxiway of that name: "via C, B, A, 3, 5" at LaGuardia was read back three
    # times, by the copilot as well, and each time was "negative": the route stopped at A.)
    return token.kind == "letter" or (token.kind == "word" and (len(token.text) == 1 or token.text in names)) \
        or (token.kind == "number" and token.text in names)


def _article(tokens: list[Token], i: int, names: set[str] | frozenset[str]) -> bool:
    """An "a" written as a word between taxiways ("K and a H three"), when the route given has no taxiway A or the
    "a" follows "and"/"then": speech, not a name. Taxiway A is said "alpha" (a letter token)."""
    token = tokens[i]
    if token.kind != "word" or token.text not in ("a", "i") or i + 1 >= len(tokens):
        return False
    if not _is_route_token(tokens[i + 1], names):
        return False
    return token.text not in names or (i > 0 and tokens[i - 1].text in ("and", "then"))


def _callsign_letter(tokens: list[Token], i: int) -> bool:
    """ "Delta 2543", "November 172": a letter then a long number is a callsign, not a taxiway."""
    return i + 1 < len(tokens) and tokens[i + 1].kind == "number" and len(tokens[i + 1].text) >= 3


def _runway_letters(tokens: list[Token]) -> set[int]:
    """Indices of the letters that are part of a runway ("runway 25 L", "06 L"), not a taxiway. After "runway",
    or a two-digit number ("zero six left" comes out "06L"): a taxiway puts its letter first ("C6")."""
    skip = set()
    for i, token in enumerate(tokens[:-1]):
        if token.kind == "number" and token.text.isdigit() and 1 <= int(token.text) <= 36 \
                and tokens[i + 1].text in ("l", "r", "c") and ((i > 0 and tokens[i - 1].text == "runway") or len(token.text) == 2):
            skip.add(i + 1)
    return skip


def _gate_names(tokens: list[Token]) -> set[int]:
    """Indices of a gate's name ("to gate B6", "stand 214"): where the taxi ends, not a taxiway ("K8, Kilo Whiskey
    Uniform to gate B6" was "negative" for a taxiway B6 in the route)."""
    out = set()
    for i in range(1, len(tokens)):
        if tokens[i - 1].text in ("gate", "stand", "bay", "parking") and tokens[i].kind in ("letter", "number", "word") \
                and (tokens[i].kind != "word" or len(tokens[i].text) <= 3):
            out.add(i)
            if i + 1 < len(tokens) and tokens[i].kind != "number" and tokens[i + 1].kind == "number":
                out.add(i + 1)
    return out


def _holding_points(tokens: list[Token]) -> set[int]:
    """Indices of a holding point named after a runway ("06L at C", "runway two five right at bravo"): where
    the aircraft stops, not a taxiway of the route."""
    runway_end = _runway_letters(tokens) | {i for i, t in enumerate(tokens) if t.text in ("left", "right", "center")}
    runway_end |= {i for i, t in enumerate(tokens) if t.kind == "number" and t.text.isdigit() and 1 <= int(t.text) <= 36
                   and i > 0 and tokens[i - 1].text == "runway"}
    return {i for i in range(2, len(tokens)) if tokens[i - 1].text == "at" and (i - 2) in runway_end}


def _route_at(tokens: list[Token], start: int, names: set[str] | frozenset[str] = frozenset(), *,
              filler: bool = True) -> tuple[tuple[str, ...], int]:
    """Taxiway names from ``start``: letters, each maybe with a number ("B6"), joined by filler words; and the
    index just past them."""
    route: list[str] = []
    i = start
    while i < len(tokens):
        token = tokens[i]
        if _runway_said_short(tokens, i, names):
            break  # "via A D E, hold short R9": runway 9, where the route ends, never taxiway R9
        if filler and route and _article(tokens, i, names):
            i += 1  # "via K and a H three": the "a" of speech, not taxiway A (that one's "alpha")
            continue
        if not _is_route_token(token, names) or _callsign_letter(tokens, i):
            if filler and token.kind == "word" and token.text in ROUTE_FILLER and route:
                i += 1
                continue
            if filler and route and _garbled(tokens, i, names):
                # A word speech-to-text made of a taxiway ("charlie" heard as "trile") in the middle of a route: a
                # name not understood, not the end of the route ("?", or "?1" for "trile 1").
                name = "?"
                if i + 1 < len(tokens) and tokens[i + 1].kind == "number" and len(tokens[i + 1].text) <= 2:
                    name += tokens[i + 1].text
                    i += 1
                route.append(name)
                i += 1
                continue
            break
        name = token.text.upper()
        # Its number with it ("B6"), unless the route given has the letter alone and not that taxiway ("via Y, B, A,
        # 15" read back "Alpha 15" was taxiway A15, and "negative").
        alone = i + 1 < len(tokens) and token.text in names and tokens[i + 1].text in names \
            and f"{token.text}{tokens[i + 1].text}" not in names
        if i + 1 < len(tokens) and tokens[i + 1].kind == "number" and len(tokens[i + 1].text) <= 2 and not alone:
            name += tokens[i + 1].text
            i += 1
        route.append(name)
        i += 1
        if not filler and i < len(tokens) and not _is_route_token(tokens[i], names):
            break
    return tuple(route), i


# Words that end a route or are never a taxiway heard wrong.
NOT_GARBLED = {"runway", "runways", "hold", "holding", "short", "cross", "crossing", "contact", "monitor", "gate", "stand",
               "parking", "ramp", "apron", "left", "right", "center", "centre", "behind", "follow", "give", "way",
               "expedite", "tower", "ground", "and", "then", "via", "taxi", "to", "for", "information", "with", "the",
               "spot", "pad", "terminal", "position", "line", "up", "wait", "continue", "approach", "departure",
               "frequency", "point", "at", "on", "off", "of", "is", "we", "have", "squawk", "altimeter", "wind"}


def _garbled(tokens: list[Token], i: int, names: set[str] | frozenset[str]) -> bool:
    """``tokens[i]`` is a taxiway name speech-to-text didn't spell: a word that means nothing here, with more of the
    route right after it (a name, or a garbled name and its number then a name)."""
    token = tokens[i]
    if token.kind != "word" or len(token.text) < 3 or token.text in NOT_GARBLED or token.text in names:
        return False
    j = i + 1
    if j < len(tokens) and tokens[j].kind == "number" and len(tokens[j].text) <= 2:
        j += 1
    if j < len(tokens) and tokens[j].kind == "word" and j + 1 < len(tokens) and _garbled(tokens, j, names):
        return True  # two in a row: "trile, trile 1, bravo"
    return j < len(tokens) and _is_route_token(tokens[j], names) and not _callsign_letter(tokens, j) \
        and not _runway_said_short(tokens, j, names)


def _runway_said_short(tokens: list[Token], i: int, names: set[str] | frozenset[str]) -> bool:
    """ "R9", "R 27": a runway as the pilot's writing has it, where the route given has no taxiway of that name."""
    token = tokens[i]
    if token.text != "r" or i + 1 >= len(tokens):
        return False
    number = tokens[i + 1]
    return number.kind == "number" and number.text.isdigit() and 1 <= int(number.text) <= 36 \
        and f"r{number.text}" not in names and "r" not in names


PROCEDURE_END = ("departure", "arrival", "transition")
# Words never in a procedure's name: "expect FL330 26 minutes after departure" names none.
NOT_A_PROCEDURE = {"the", "via", "after", "minutes", "minute", "expect", "maintain", "climb", "then", "as", "filed", "to",
                   "and", "cleared", "clear", "on", "for", "of", "level", "flight", "feet", "thousand", "hundred"}
PROCEDURE_LETTERS = 6  # the most letters a SID's or a STAR's name has (MONTN, OSHNN, LAXX)


def procedures(tokens: list[Token], expected: Any = None) -> list[str]:
    """A SID or STAR read back: "via the montn two departure" -> "MONTN2", "osh, nn 1 departure" -> "OSHNN1".

    Only counted when the naming word follows, so a taxi route ("taxi via bravo, charlie") is never
    mistaken for one: the name, then its number (one digit), right before it. Spelled in pieces, the pieces that
    make the expected one are taken, else as many as a name has letters.
    """
    found = []
    for k, token in enumerate(tokens):
        if token.text not in PROCEDURE_END or k < 2:
            continue
        n = k - 1
        suffix = ""
        if tokens[n].kind == "letter" and len(tokens[n].text) == 1 and n >= 2:  # "laze one alpha": LAZE1A
            suffix, n = tokens[n].text.upper(), n - 1
        number = tokens[n]
        if number.kind != "number" or len(number.text) != 1:
            continue
        pieces: list[str] = []
        for i in range(n - 1, max(-1, n - 5), -1):
            t = tokens[i]
            if t.kind not in ("word", "letter") or not t.text.isalpha() or t.text in NOT_A_PROCEDURE:
                break
            pieces.insert(0, t.text.upper())
        names = [("".join(pieces[j:]) + number.text + suffix) for j in range(len(pieces))]
        if not names:
            continue
        want = str(expected or "")
        like = sorted((n for n in names if want and procedure_matches(n, want)),
                      key=lambda n: -difflib.SequenceMatcher(None, n, want.upper()).ratio())
        name = like[0] if like else next((n for n in names if sum(c.isalpha() for c in n) - len(suffix) <= PROCEDURE_LETTERS),
                                         names[-1])
        if name not in found:
            found.append(name)
    return found


def taxi_route_matches(heard: Any, expected: Any) -> bool:
    """Does the pilot's route agree with the one ATC gave?

    An exact comparison is wrong for one reason: a taxiway whose name is more than one letter is
    spoken letter by letter, so "taxi via delta golf, charlie hotel" comes back as D, G, C, H and
    has to be glued into DG, CH before it can be compared. The route is walked in order, taking as
    many letters as each assigned name needs.
    """
    said = [str(n).upper().replace(" ", "") for n in heard]
    want = [str(n).upper().replace(" ", "") for n in expected]  # "LINK 54" said is LINK54
    if said == want:
        return True
    # Leniency for speech-to-text on a long route: "Alpha November" heard as "off of November", a taxiway
    # swallowed. A letter dropped from a name costs half, a name missing one, a name that isn't in the route
    # one and a half (a wrong taxiway is never forgiven on its own). Short routes must be right.
    allowed = 0.5 if len(want) < 4 else len(want) // 3
    return route_cost(said, want) <= allowed


def route_cost(said: list[str], want: list[str]) -> float:
    """How far a heard route is from the assigned one (see ``taxi_route_matches``); 0 when it spells it."""
    inf = float("inf")
    cost = [[inf] * (len(want) + 1) for _ in range(len(said) + 1)]
    cost[0][0] = 0.0
    for i in range(len(said) + 1):
        for j in range(len(want) + 1):
            here = cost[i][j]
            if here == inf:
                continue
            if j < len(want):
                cost[i][j + 1] = min(cost[i][j + 1], here + 1.0)  # a name not read back
            if i < len(said):
                cost[i + 1][j] = min(cost[i + 1][j], here + 1.5)  # a name that isn't in the route
            if j < len(want):
                name = want[j]
                shorter = {name[:m] + name[m + 1:] for m in range(len(name))} if len(name) > 1 else set()
                if i < len(said) and said[i].startswith("?") and _wildcard(said[i], name):
                    cost[i + 1][j + 1] = min(cost[i + 1][j + 1], here + 0.5)  # a name heard as nothing: half
                for k in range(1, len(name) + 1):  # one entry, or several letters spelling this name
                    if i + k > len(said):
                        break
                    spelled = "".join(said[i : i + k])
                    if spelled == name:
                        cost[i + k][j + 1] = min(cost[i + k][j + 1], here)
                    elif spelled in shorter:
                        cost[i + k][j + 1] = min(cost[i + k][j + 1], here + 0.5)
    return cost[len(said)][len(want)]


def _wildcard(heard: str, name: str) -> bool:
    """ "?" stands for any name, "?1" for one ending in that number ("C1")."""
    digits = heard[1:]
    return not digits or (name.endswith(digits) and name[: -len(digits)].isalpha())


APPROACH_KINDS = {"ils": "ILS", "rnav": "RNAV", "gps": "RNAV", "rnp": "RNP", "visual": "VISUAL", "localizer": "LOC",
                  "loc": "LOC", "vor": "VOR", "ndb": "NDB", "lda": "LDA", "sdf": "SDF"}
# Spelled out, letter by letter ("V O R", "india lima sierra"), and what makes a variant of one ("VOR DME").
SPELLED_KINDS = {("i", "l", "s"): "ILS", ("r", "nav"): "RNAV", ("v", "o", "r"): "VOR", ("n", "d", "b"): "NDB",
                 ("l", "d", "a"): "LDA", ("s", "d", "f"): "SDF", ("r", "n", "p"): "RNP", ("g", "p", "s"): "RNAV",
                 ("l", "o", "c"): "LOC"}
WITH_DME = {"VOR": "VOR/DME", "NDB": "NDB/DME", "LOC": "LOC/DME"}
# Approaches that are the same one read back under another name: an ILS flown without its glideslope is the
# localizer approach; RNAV, RNAV (RNP) and GPS; a VOR approach and a VOR/DME one.
SAME_APPROACH = [{"ILS", "LOC", "LOC/DME"}, {"RNAV", "RNP", "GPS"}, {"VOR", "VOR/DME"}, {"NDB", "NDB/DME"},
                 {"LOC BC", "LOC"}]


def approach_letter(tokens: list[Token]) -> str:
    """The letter of the approach asked for, with or without its runway ("the RNAV Zulu approach", "ILS Yankee 26"):
    "Z"; "" for none."""
    for i, word in enumerate(_words(tokens)):
        if word not in APPROACH_KINDS and word not in ("nav", "s"):  # ("R nav", "I L S")
            continue
        for token in tokens[i + 1:i + 3]:
            if token.text in ("w", "x", "y", "z"):
                return token.text.upper()
            if token.text not in ("approach", "gps", "rnp"):
                break
    return ""


def same_approach(heard: str, expected: str) -> bool:
    return heard == expected or any(heard in group and expected in group for group in SAME_APPROACH)


def approaches(tokens: list[Token], expected: Any = None) -> list[Approach]:
    words = _words(tokens)
    starts: list[tuple[int, str]] = []  # (index just after the approach type, kind)
    for i, word in enumerate(words):
        spelled = next(((len(p), kind) for p, kind in SPELLED_KINDS.items() if tuple(words[i : i + len(p)]) == p), None)
        if word in APPROACH_KINDS and spelled is None:
            starts.append((i + 1, APPROACH_KINDS[word]))
        elif spelled is not None:
            starts.append((i + spelled[0], spelled[1]))
    found = []
    for after, kind in starts:
        j = after
        suffix = ""
        slips = 0  # words speech-to-text put in between ("ILS young Yankee for the runway 26L")
        while j < len(tokens):
            text = tokens[j].text
            if text in ("approach", "runway", "to", "slash", "for", "the", "on"):
                j += 1
            elif text == "dme" and kind in WITH_DME:
                kind, j = WITH_DME[kind], j + 1
            elif text == "back" and j + 1 < len(tokens) and tokens[j + 1].text == "course" and kind == "LOC":
                kind, j = "LOC BC", j + 2
            elif (text in ("y", "z", "x", "w") or tokens[j].kind == "letter" and text in "wxyz") and not suffix:
                suffix, j = text.upper(), j + 1
            elif tokens[j].kind == "word" and slips < 2 and text not in APPROACH_KINDS and _runway_at(tokens, j) is None \
                    and any(_runway_at(tokens, k) is not None or tokens[k].text in ("y", "z", "x", "w")
                            for k in range(j + 1, min(j + 4, len(tokens)))):
                slips, j = slips + 1, j + 1
            else:
                break
        if (hit := _runway_at(tokens, j)) is not None:
            circle = _circle_to(tokens, j + hit[1])
            found.append(Approach(kind=kind, runway=hit[0], suffix=suffix, circle_to=circle or ""))
        elif suffix in ("", "A", "B", "C") and j < len(tokens) and tokens[j].text in ("alpha", "a", "bravo", "b", "charlie", "c"):
            found.append(Approach(kind=kind, runway="", suffix=tokens[j].text[0].upper()))  # "VOR alpha": VOR-A
    return found


def _circle_to(tokens: list[Token], start: int) -> str | None:
    """ "..., circle to (land) runway 34": the runway circled to."""
    for i in _find_phrase(tokens, ("circle",), start):
        j = i
        while j < len(tokens) and tokens[j].text in ("to", "land", "runway", "for"):
            j += 1
        if (hit := _runway_at(tokens, j)) is not None:
            return hit[0]
    return None


def _compact_segments(tokens: list[Token]) -> list[str]:
    """Runs of letters/digits (and short words) glued together: ``N 172 L T`` -> ``n172lt``."""
    segments, current = [], ""
    for token in tokens:
        if token.kind in ("letter", "number") or (
            token.kind == "word" and len(token.text) <= 3 and token.text not in NOT_CALLSIGN_WORDS
        ):
            current += token.text.replace(".", "")
        else:
            if current:
                segments.append(current)
            current = ""
    if current:
        segments.append(current)
    return segments


@lru_cache(maxsize=256)
def _telephony_forms(telephony: str) -> tuple[tuple[str, ...], ...]:
    """The airline's radio name as the tokens may have it: as written, and as normalize() leaves it. "Delta" is a
    letter of the spelling alphabet and comes out "d": no Delta flight's callsign was ever heard."""
    written = tuple(telephony.lower().split())
    heard = tuple(t.text.lower() for t in normalize(telephony))
    return (written, heard) if heard and heard != written else (written,)


def callsigns(tokens: list[Token], expected: Callsign | None = None) -> list[Callsign]:
    if not isinstance(expected, Callsign):
        return []
    words = _words(tokens)
    if expected.is_airline:
        for telephony in _telephony_forms(expected.telephony):
            n = len(telephony)
            for i in range(len(words) - n + 1):
                if tuple(words[i : i + n]) == telephony and (
                        _flight_number_end(tokens, i + n, expected.flight_number) is not None
                        or ((num := _number(tokens, i + n)) and num.lstrip("0") == expected.flight_number.lstrip("0"))):
                    return [expected]
        if _code_and_number(tokens, expected) is not None:
            return [expected]
        return []
    ident = expected.ident.lower().replace("-", "")
    suffix = expected.suffix.lower()
    for segment in _compact_segments(tokens):
        # The whole registration anywhere in a run ("n172lt" glued to the "ifr to" after it); its short form
        # only at either end of one ("2lt" glued to the "4,600" after it).
        if ident in segment or (len(ident) > 4 and ident[1:] in segment) or segment.endswith(suffix) \
                or segment.startswith(suffix):
            return [expected]
    return []


def _flight_number_end(tokens: list[Token], start: int, number: str) -> int | None:
    """Past a flight number at ``start``, spelled in as many pieces as it takes: "98P" said "ninety-eight papa"."""
    want, have = number.lower().lstrip("0"), ""
    for i in range(start, min(len(tokens), start + 8)):
        have += tokens[i].text.lower()
        have = have.lstrip("0")
        if have == want:
            return i + 1
        if not want.startswith(have):
            return None
    return None


VALUE_WORDS = {"runway", "heading", "level", "squawk", "maintain", "speed", "inbound", "radial", "qnh", "altimeter"}


def _code_and_number(tokens: list[Token], callsign: Callsign) -> tuple[int, int] | None:
    """Where the airline's code and the flight's number are said ("alpha zulu victor three five two niner", "AZV3529"):
    (from, to). Ours whatever the radio name: a pilot flying as Azur Air read back the code, "missing" the callsign."""
    code = "".join(c for c in callsign.ident[:3].lower() if c.isalpha())
    if len(code) != 3:
        return None
    for i, token in enumerate(tokens):
        if token.text.lower() == code:
            after = i + 1
        elif i + 3 <= len(tokens) and all(t.kind == "letter" for t in tokens[i:i + 3])                 and "".join(t.text.lower() for t in tokens[i:i + 3]) == code:
            after = i + 3
        else:
            continue
        end = _flight_number_end(tokens, after, callsign.flight_number)
        if end is not None:
            return i, end
    return None


def without_callsign(tokens: list[Token], callsign: Callsign | None) -> list[Token]:
    """The tokens with the callsign taken out, so its letters can't be read as taxiways
    ("taxi via alpha four, delta papa six niner" is route A4 from DP69, not A4, D, P69)."""
    if callsign is None:
        return tokens
    if callsign.is_airline:
        # "Air Canada 216, flight level 350": the flight number is not an altitude, a heading or a speed.
        words = _words(tokens)
        for telephony in _telephony_forms(callsign.telephony):
            for i in range(len(words) - len(telephony)):
                if tuple(words[i : i + len(telephony)]) != telephony:
                    continue
                end = i + len(telephony)
                # (All of it: "via V, D, A, Emirates ninety-eight papa" left "98 P", read as taxiways A98 and P.)
                number_end = _flight_number_end(tokens, end, callsign.flight_number)
                if number_end is None and all(len(name) == 1 for name in telephony):
                    continue  # "via D5": the taxiway, not Delta without its number
                return tokens[:i] + tokens[number_end or end:]
        if (span := _code_and_number(tokens, callsign)) is not None:
            return tokens[:span[0]] + tokens[span[1]:]
        return tokens
    ident = callsign.ident.lower().replace("-", "")
    forms = {ident, callsign.suffix.lower()} | ({ident[1:]} if len(ident) > 4 else set())
    spans: list[tuple[int, int]] = []
    for first in range(len(tokens)):
        if tokens[first].kind not in ("letter", "number") and len(tokens[first].text) > 2:
            continue
        compact = ""
        for last in range(first, min(len(tokens), first + 10)):
            compact += tokens[last].text.replace(".", "")
            if len(compact) > len(ident):
                break
            if compact in forms:
                spans.append((first, last))
    # "Runway 17, 2LT" spells N172LT from the runway's number on: a span that doesn't start with a value's number,
    # when there's one, then the longest (the last one on a tie).
    after_value = [s for s in spans if tokens[s[0]].kind == "number" and s[0] > 0 and tokens[s[0] - 1].text in VALUE_WORDS]
    spans = [s for s in spans if s not in after_value] or spans
    best = max(spans, key=lambda s: (s[1] - s[0], s[0]), default=None)
    return tokens if best is None else tokens[: best[0]] + tokens[best[1] + 1 :]


def phrase(*phrases: tuple[str, ...]) -> Extractor:
    def extract(tokens: list[Token], expected: Any = None) -> list[bool]:
        return [True] if _has_any(tokens, *phrases) else []

    return extract


CLEARED_WORDS = {"clear", "cleared", "clearance", "clearing", "cleard", "clair"}


def clearance(*phrases: tuple[str, ...]) -> Extractor:
    """A takeoff or landing clearance read back. ATC has just given it and is waiting for it, so a "clear" with speech-to-text's
    guess after it is that clearance ("clear photograph runway 10R", "clear the line, runway 22"): it isn't what a pilot
    would say about anything else right then, and it took three tries on the runway and on short final."""
    def extract(tokens: list[Token], expected: Any = None) -> list[bool]:
        return [True] if _has_any(tokens, *phrases) or (expected and CLEARED_WORDS & set(_words(tokens))) else []

    return extract


_LINE_UP = phrase(("line", "up", "and", "wait"), ("line", "up", "wait"), ("lineup", "and", "wait"),
                  ("lining", "up", "and", "wait"), ("lining", "up", "and", "waiting"),
                  ("line", "up", "and", "waiting"), ("lining", "up", "wait"), ("lining", "up"),
                  ("lined", "up", "and", "wait"), ("position", "and", "hold"))


def line_up_and_wait(tokens: list[Token], expected: Any = None) -> list[bool]:
    """ "Line up and wait", and the runway said in the middle of it as European controllers and crews do: "line up
    runway 24 and wait", "lining up 24 and waiting"."""
    if _LINE_UP(tokens, expected):
        return [True]
    words = _words(tokens)
    for i in range(len(words) - 1):
        if words[i] in ("line", "lining", "lined", "lineup") and (words[i + 1] == "up" or words[i] == "lineup"):
            if {"wait", "waiting"} & set(words[i + 2:i + 8]):
                return [True]
    return []


def destination(tokens: list[Token], expected: Any = None) -> list[str]:
    if not isinstance(expected, str):
        return []
    words = set(_words(tokens))
    significant = [w for w in expected.lower().split() if w not in ("field", "airport", "international", "county")]
    return [expected] if significant and all(w in words for w in significant) else []


# Where a fix's name follows: "direct BLAKO", "hold at BLAKO", "cross BLAKO at 10,000".
FIX_STARTS = (("direct",), ("hold", "at"), ("holding", "at"), ("hold", "over"), ("holding", "over"), ("cross",),
              ("crossing",))


def fixes(tokens: list[Token], expected: Any = None) -> list[str]:
    """ "direct BLAKO" (or "hold at", "cross"): the words after it, compared loosely with the fix ATC gave."""
    words = _words(tokens)
    found = []
    for i in sorted({i for start in FIX_STARTS for i in _find_phrase(tokens, start)}):
        rest = [w for w in words[i : i + 4] if w not in ("to", "the")]
        if isinstance(expected, str) and len(expected) >= 3 and expected.isalpha():
            # Spelled out, or broken up by speech-to-text, in any way ("E-B-A-K-E", "E, B, AKE"): the words after it
            # together, as many as make the name. (The callsign's "Delta" after it was the letter D: "EBAKED", and
            # "negative, direct EBAKE" three times.)
            joined, said = "", False
            for w in [w for w in words[i : i + 9] if w not in ("to", "the")]:
                joined += w.upper()
                if not w.isalpha() or len(joined) > len(expected) + 1:
                    break
                if joined[:1] == expected[:1].upper() and abs(len(joined) - len(expected)) <= 1 \
                        and difflib.SequenceMatcher(None, joined, expected.upper()).ratio() >= FIX_LIKENESS:
                    said = True
                    break
            if said:
                found.append(expected)
                continue
        # Spelled out a letter at a time ("direct K, E, B, G, O"): the letters together.
        letters = []
        for w in words[i : i + 8]:
            if w in ("to", "the") and not letters:
                continue
            if len(w) != 1 or not w.isalpha():
                break
            letters.append(w)
        if len(letters) >= 3:
            spelled_out = "".join(letters).upper()
            found.append(expected if isinstance(expected, str) and fix_matches(spelled_out, expected) else spelled_out)
            continue
        if isinstance(expected, str):
            wanted = [w.lower() for w in expected.replace(" airport", "").split()]
            # ... or as the pilot's words come out of normalizing: "direct Quebec" (the airport) reads as the letter Q.
            spelled = _words(normalize(expected.replace(" airport", "")))
            if wanted and (all(w in rest or w in words for w in wanted)
                           or spelled and all(w in rest or w in words for w in spelled)):
                found.append(expected)
                continue
        if rest and isinstance(expected, str) and len(expected) >= 4 and " " not in expected.strip():
            # A five-letter name as speech-to-text breaks it ("direct A&TEG" for ANTEG came back "A TEG"): the
            # letters of the next word or two together, near enough the fix given and starting the same, are it.
            for n in (1, 2):
                joined = "".join(c for c in "".join(rest[:n]).upper() if c.isalpha())
                if joined[:1] == expected[:1].upper() and \
                        difflib.SequenceMatcher(None, joined, expected.upper()).ratio() >= FIX_LIKENESS:
                    found.append(expected)
                    break
            else:
                found.append(" ".join(rest[:2]).upper())
            continue
        if rest:
            found.append(" ".join(rest[:2]).upper())
    return found


FIX_LIKENESS = 0.8  # a fix's name as heard this like the one given (ANTEG, "A TEG": 0.89) is that one


def efc_times(tokens: list[Token], expected: Any = None) -> list[str]:
    """A hold's expected further clearance time: the four digits after "further clearance" (or "EFC")."""
    found = []
    for start in (("further", "clearance"), ("further", "clearance", "at"), ("efc",), ("clearance", "time")):
        for i in _find_phrase(tokens, start):
            for token in tokens[i:i + 3]:
                digits = "".join(c for c in token.text if c.isdigit())
                if token.kind == "number" and len(digits) in (3, 4):
                    found.append(digits.zfill(4))
                    break
    return list(dict.fromkeys(found))


ELEMENTS: dict[str, Extractor] = {
    "runway": runways,
    "hold_short": hold_short,
    "altitude": altitudes,
    "cruise": cruise_altitudes,
    "frequency": frequencies,
    "squawk": squawks,
    "heading": headings,
    "speed": speeds,
    "taxi_route": taxi_routes,
    "approach": approaches,
    "procedure": procedures,
    "destination": destination,
    "fix": fixes,
    "callsign": callsigns,
    # With what speech-to-text makes of "cleared": "great for takeoff", "cut to land", "clean to land".
    "cleared_for_takeoff": clearance(("cleared", "for", "takeoff"), ("cleared", "takeoff"), ("cleared", "for", "take", "off"),
                                 ("clear", "for", "takeoff"), ("clear", "takeoff"), ("clear", "for", "take", "off"),
                                 ("great", "for", "takeoff"), ("clean", "for", "takeoff"), ("cleat", "for", "takeoff"),
                                 ("cleared", "for", "departure")),
    "line_up_and_wait": line_up_and_wait,
    "cleared_to_land": clearance(("cleared", "to", "land"), ("cleared", "land"), ("clear", "to", "land"), ("cut", "to", "land"),
                              ("great", "to", "land"), ("clean", "to", "land"), ("cleat", "to", "land"), ("clear", "land"),
                              ("cleared", "for", "landing"), ("clear", "for", "landing")),
    "hold_position": phrase(("hold", "position"), ("holding", "position")),
    "behind": phrase(("behind",)),  # a conditional clearance is read back with its condition
    "hold": phrase(("hold",), ("holding",)),
    "efc": efc_times,
    "descend_via": phrase(("descend", "via"), ("descending", "via"), ("descent", "via"), ("down", "via"),
                          ("on", "via"), ("send", "via"), ("sent", "via")),  # "this on via", "the send via"
}


CORRECTIONS = (("correction",), ("i", "mean"), ("excuse", "me"), ("sorry",))


def candidates(element: str, tokens: list[Token], expected: Any) -> list[Any]:
    """What the pilot said for ``element``. After "correction" (or "I mean", "excuse me") only the
    corrected part counts: "cleared to land 08 left, correction 08" is runway 08."""
    found = ELEMENTS[element](tokens, expected)
    fixes = [(end - len(phrase), end) for phrase in CORRECTIONS for end in _find_phrase(tokens, phrase)]
    if not found or not fixes:
        return found
    start, end = max(fixes)
    if corrected := ELEMENTS[element](tokens[end:], expected):
        return corrected
    # A bare value after the correction replaces the one before it: "cleared to land 08 left, correction 08".
    last = next((i for i in range(start - 1, -1, -1) if tokens[i].kind == "number"), None)
    if last is not None and end < len(tokens) and tokens[end].kind == "number":
        if corrected := ELEMENTS[element](tokens[:last] + tokens[end:], expected):
            return corrected
    return found


def digits_near(heard: str, expected: str) -> bool:
    """One slip of speech-to-text apart: a digit wrong, two next to each other swapped, or one dropped or
    added ("135105" for 135.05, "5105" for squawk 5015, "020" heard "200"). Not the same digits."""
    a, b = "".join(c for c in heard if c.isdigit()), "".join(c for c in expected if c.isdigit())
    if a == b or min(len(a), len(b)) < 3 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        wrong = [i for i in range(len(a)) if a[i] != b[i]]
        return len(wrong) == 1 or (len(wrong) == 2 and wrong[1] == wrong[0] + 1
                                   and a[wrong[0]] == b[wrong[1]] and a[wrong[1]] == b[wrong[0]])
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def _digits(element: str, value: Any) -> str:
    if element == "frequency":
        return f"{float(value):.3f}".replace(".", "").rstrip("0")
    if element == "heading":
        return f"{int(value):03d}"
    return str(value)


ASR_SURE = 0.85  # speech-to-text this confident heard the digits the pilot said: one off is the pilot's number


def values_close(element: str, heard: Any, expected: Any, confidence: float | None = None) -> bool:
    """Not what ATC said, but probably it, misheard or misspoken: worth a "confirm", not a "negative".

    A number one slip away from the right one (``digits_near``) is that only while speech-to-text wasn't sure
    of what it heard (``confidence`` under ``ASR_SURE``). Heard clearly, or typed (None), it's the pilot's own
    wrong number, and gets "negative" with the right one."""
    if isinstance(heard, Unclear):
        return True
    if element in ("runway", "hold_short"):
        heard, expected = normalize_runway(heard), normalize_runway(expected)
        return expected[-1:].isdigit() and heard != expected and heard.rstrip("LRC") == expected  # "08 left" for 08
    if element in ("altitude", "cruise") and int(heard) % 100 != 0 and abs(int(heard) - int(expected)) < 50:
        return True  # "1508" for 1,500
    if element == "procedure" and procedure_heard_close(str(heard), str(expected)):
        return True
    if element == "frequency":
        # "121771" for 121.7 ("121.7 when ready" run together): worth a "confirm", not a "negative".
        wanted = _digits(element, expected)
        said = str(heard).replace(".", "")
        if len(wanted) >= 4 and said.startswith(wanted) and said != wanted:
            return True
    if element in ("frequency", "squawk", "altitude", "cruise", "heading") and confidence is not None and confidence < ASR_SURE:
        return digits_near(_digits(element, heard), _digits(element, expected))
    return False


def opposite_end(runway: str) -> str:
    """The other end of a runway: "01L" -> "19R", "26" -> "08", "36C" -> "18C"."""
    m = re.fullmatch(r"(\d{1,2})([LRC]?)", runway)
    if m is None:
        return runway
    number = (int(m.group(1)) + 17) % 36 + 1
    return f"{number:02d}{ {'L': 'R', 'R': 'L'}.get(m.group(2), m.group(2)) }".replace(" ", "")


def values_equal(element: str, heard: Any, expected: Any) -> bool:
    if isinstance(heard, Unclear):
        return False
    if element == "frequency":
        if abs(float(heard) - float(expected)) < 0.0005:
            return True
        # "One two four decimal five" written down by speech-to-text as "124.005": the same digits with the decimal's
        # zeros put in front of its one digit (the tester said "decimal five" every time, and was told "negative").
        h, _, h_dec = str(heard).partition(".")
        e, _, e_dec = f"{float(expected):.3f}".rstrip("0").partition(".")
        return h == e and len(e_dec) == 1 and h_dec == "00" + e_dec
    if element in ("hold_short", "runway"):
        # A letter on a runway that has none: "29R" for runway 29, "niner" written down as "9R" (a pilot couldn't
        # say "two niner" without it: "runway 29R" was "unclear" every time). An airport with a 29 has no 29R.
        want = normalize_runway(expected)
        said = normalize_runway(heard)
        if want.endswith("9") and said == want + "R":  # (only the "niner": "08 left" for runway 08 is what was said)
            said = want
        if element == "hold_short":
            # The runway to hold short of or cross, by either end: "19R" for "01L" is the same strip of concrete.
            return said in (want, opposite_end(want))
        return said == want
    if element == "approach":
        if not expected.runway:  # VOR-A: the name is all there is
            return same_approach(heard.kind, expected.kind) and heard.suffix == expected.suffix
        if not heard.runway:
            return False
        wanted = normalize_runway(expected.runway)
        # "ILS 32R" for the ILS 32: an airport with a runway 32 has no 32R, so it's the same approach, the letter
        # added by the pilot or by speech-to-text.
        same_runway = heard.runway == wanted or (wanted[-1:].isdigit() and heard.runway.rstrip("LRC") == wanted)
        return same_runway and same_approach(heard.kind, expected.kind)
    if element == "altitude" or element == "cruise":
        return int(heard) == int(expected)
    if element == "taxi_route":
        return taxi_route_matches(heard, expected)
    if element == "fix":
        # (A five-letter fix is one word: "direct BTLR, Frontier" isn't a fix called "BTLR Frontier".)
        if " " in str(expected) and str(heard).split():
            # A navaid by its name ("Pisa VOR"): its name read back, with or without "VOR".
            return str(heard).split()[0].lower() == str(expected).split()[0].lower()
        return str(heard).lower() == str(expected).lower() or fix_matches(str(heard).split()[0], str(expected))
    if element == "procedure":
        return procedure_matches(str(heard), str(expected))
    return heard == expected


def fix_matches(heard: str, expected: str) -> bool:
    """A five-letter fix as speech-to-text spells it: BTTLR ("Bottler") comes back BTLR. Doubled letters count
    once; otherwise it has to be the same letters."""
    def squeeze(name: str) -> str:
        letters = "".join(c for c in name.upper() if c.isalpha())
        return "".join(c for i, c in enumerate(letters) if i == 0 or c != letters[i - 1])

    return len(expected) >= 4 and squeeze(heard) == squeeze(expected)


def procedure_matches(heard: str, expected: str) -> bool:
    """A SID or STAR as speech-to-text spells it. The five-letter names are made to be said like words
    (HYDRR, "Hydra"; ZZOOO, "Zoo"; HOGGZ, "Hoggs"), so they never come back spelled as charted. The
    number must match; the name only has to sound like it: doubled letters count once and the letters
    left have to be mostly the same, in order."""

    def split(name: str) -> tuple[str, str]:
        letters = "".join(c for c in name.upper() if c.isalpha())
        squeezed = "".join(c for i, c in enumerate(letters) if i == 0 or c != letters[i - 1])
        return squeezed, "".join(c for c in name if c.isdigit())

    (heard_name, heard_number), (name, number) = split(heard), split(expected)
    if heard_number != number:
        return False
    return heard_name == name or difflib.SequenceMatcher(None, heard_name, name).ratio() >= PROCEDURE_LIKENESS


PROCEDURE_LIKENESS = 0.6  # how alike two spellings of a procedure's name must be to be the same one
PROCEDURE_HEARD_CLOSE = 0.35  # ... and with its number and letter, how alike to be a mishearing of it, not another one


def procedure_heard_close(heard: str, expected: str) -> bool:
    """The procedure's number and letter, its name heard in an accent ("Zobuker 1 Golf" for OBOKA1G): no "negative"
    over it (it's read back for good measure only). Another name altogether ("Dork 7" for HAWKZ7) still is one."""
    def split(name: str) -> tuple[str, str]:
        m = re.fullmatch(r"([A-Z]+?)(\d[A-Z]?)", re.sub(r"[^A-Z0-9]", "", name.upper()))
        return (re.sub(r"(.)\1+", r"\1", m.group(1)), m.group(2)) if m else ("", "")

    (heard_name, heard_end), (name, end) = split(heard), split(expected)
    return bool(name) and heard_end == end and len(end) == 2 and \
        difflib.SequenceMatcher(None, heard_name, name).ratio() >= PROCEDURE_HEARD_CLOSE
