"""The pilot's words as the radio log shows them once ATC has taken the frequency in them: "Tower on 118, Dec. 7, 7, 7,
5" is "Tower on 118.775", "Departure is on 9 decimal 75" is "Departure is on 119.75".

Whisper writes a frequency said digit by digit every way but the right one, and the log showed it that way, though ATC
had heard the right one. Only the log's line changes: the recording keeps what Whisper heard, and nothing here decides
whether the readback was right (a frequency ATC turned down is never rewritten).
"""

import re

_NUMBER_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
                 "eight": "8", "nine": "9", "niner": "9", "tree": "3", "fife": "5"}
_POINT = r"(?:decimal|dec\.?|point|\.)"
_PIECE = rf"(?:\d+(?:[.,]\d+)*|{'|'.join(_NUMBER_WORDS)}|{_POINT})"
# A run of the frequency's pieces: "118, Dec. 7, 7, 7, 5", "9 decimal 75", "1, 2, 1340, 75", "13205"
_RUN = re.compile(rf"(?<![\w.]){_PIECE}(?:[ ,]*{_PIECE})*(?![\w])", re.IGNORECASE)
# What may stand before it, kept or replaced: "on", the station ("Tower 118.7"), "departure is on"
_ANCHOR = re.compile(r"\b(?:on|frequency|tower|ground|departure|approach|cent(?:er|re)|control|radio|clearance|delivery|"
                     r"director|contact)\b[ ,]*$", re.IGNORECASE)
_FILLER = re.compile(r"((?:\b[a-z]+\b[ ,]*){1,2})$", re.IGNORECASE)  # up to two words Whisper made of "one one"


def _digits(run: str) -> tuple[str, bool]:
    """The run's digits, and whether it says where the decimal point is."""
    out, point = [], False
    for piece in re.findall(rf"\d+|[a-z]+|\.", run.lower()):
        if piece.isdigit():
            out.append(piece)
        elif piece in _NUMBER_WORDS:
            out.append(_NUMBER_WORDS[piece])
        elif piece in ("decimal", "dec", "point", "."):
            point = True
    return "".join(out), point


def written(mhz: float) -> str:
    """118.775, 119.75, 121.9, 132.05: as ATC writes it."""
    text = f"{mhz:.3f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def _is_it(digits: str, mhz: float) -> bool:
    want = written(mhz).replace(".", "")
    whole = written(mhz).split(".")[0]
    if not digits or len(digits) < 3:
        return False
    if digits == want or digits.rstrip("0") == want.rstrip("0"):
        return True
    if digits == whole + "0" + written(mhz).split(".")[1]:  # "13205": the point heard as a zero
        return True
    # A digit heard twice ("118, Dec. 7, 7, 7, 5" for 118.775)
    if any(digits[:i] + digits[i + 1:] == want and digits[i] == digits[i - 1] for i in range(1, len(digits))):
        return True
    # Something before it ("1, 2, 1340, 75" for 134.075), or the start lost ("9 decimal 75" for 119.75)
    return (digits.endswith(want) and len(want) >= 4) or (want.endswith(digits) and len(digits) >= len(want) - 2)


def with_frequency(text: str, mhz: float) -> str:
    """``text`` with the run of digits that's ``mhz`` written as ATC writes it, or ``text`` as it was if no run is."""
    best = None
    for m in _RUN.finditer(text):
        digits, _ = _digits(m.group(0))
        if _is_it(digits, mhz):
            best = m
    if best is None:
        return text
    start = best.start()
    before = text[:start]
    if not _ANCHOR.search(before) and (filler := _FILLER.search(before)) and _ANCHOR.search(before[:filler.start()]):
        start = filler.start()  # "on normal normal 9 decimal 75": the words "one one" became
    run = best.group(0)
    end = best.start() + len(run.rstrip(" ,."))
    return text[:start] + written(mhz) + text[end:]


_PHONETIC = {"alpha": "A", "alfa": "A", "bravo": "B", "charlie": "C", "delta": "D", "echo": "E", "foxtrot": "F",
             "golf": "G", "hotel": "H", "india": "I", "juliet": "J", "juliett": "J", "kilo": "K", "lima": "L",
             "mike": "M", "mic": "M", "mick": "M", "november": "N", "oscar": "O", "papa": "P", "quebec": "Q", "romeo": "R", "sierra": "S",
             "tango": "T", "uniform": "U", "victor": "V", "whiskey": "W", "whisky": "W", "x-ray": "X", "xray": "X",
             "yankee": "Y", "zulu": "Z"}
_SPOKEN_TAXIWAY = re.compile(r"\b(" + "|".join(sorted(_PHONETIC, key=len, reverse=True)) + r")(?:[\s-]?(\d{1,2}|"
                             + "|".join(_NUMBER_WORDS) + r"))?\b", re.IGNORECASE)


_SPOKEN_PAIR = re.compile(r"\b(" + "|".join(sorted(_PHONETIC, key=len, reverse=True)) + r")[\s-]+("
                          + "|".join(sorted(_PHONETIC, key=len, reverse=True)) + r")\b(?![\s-]?\d)", re.IGNORECASE)


def with_taxiways(text: str, route) -> str:
    """``text`` with the taxiways of ``route`` said in the phonetic alphabet written as ATC writes them: "K8, Kilo,
    Whiskey, Uniform" is "K8, K, W, U" ("why aren't they switched into the letters"). Only names in the route change."""
    names = {str(n).upper().replace(" ", "") for n in route or () if n}

    def one(m: re.Match) -> str:
        number = m.group(2) or ""
        name = _PHONETIC[m.group(1).lower()] + _NUMBER_WORDS.get(number.lower(), number)
        return name if name in names else m.group(0)

    def pair(m: re.Match) -> str:  # "Alpha Zulu": the route's AZ, two letters said one after the other
        name = _PHONETIC[m.group(1).lower()] + _PHONETIC[m.group(2).lower()]
        return name if name in names else m.group(0)

    if not names:
        return text
    for name in sorted(names, key=len, reverse=True):
        # "A9 Whiskey", "A9, W": the route's one taxiway A9W, never two
        if (m := re.fullmatch(r"([A-Z]{1,2})(\d{1,2})([A-Z])", name)) and name[:-1] not in names:
            letter = "|".join([m[3], *(w for w, x in _PHONETIC.items() if x == m[3])])
            first = "|".join([m[1], *(w for w, x in _PHONETIC.items() if x == m[1])])
            text = re.sub(rf"\b(?:{first})[\s-]?{m[2]}[\s,.-]*(?:{letter})\b", name, text, flags=re.IGNORECASE)
    if any(len(n) == 2 and n.isalpha() for n in names):
        text = _SPOKEN_PAIR.sub(pair, text)
    text = _SPOKEN_TAXIWAY.sub(one, text)
    # "H. B, F, G": the pause between two of them heard as a full stop
    a_name = "|".join(sorted(map(re.escape, names), key=len, reverse=True))
    return re.sub(rf"\b({a_name})\. (?=(?:{a_name})\b)", r"\1, ", text)


# What's said where a SID's or STAR's name goes: "via the DG1 pop-up departure", "Be not for November departure" (never
# "departure frequency", nor what's after an "expect")
_PROCEDURE = re.compile(r"(?:(?<=\bvia )|(?<=\bvia the )|(?:(?<=^)|(?<=[.,] )))(?!via\b|the\b|expect|climb|runway|squawk)"
                        r"([A-Za-z0-9' -]{3,32}?)(?= (?:departure|arrival)\b(?! (?:frequency|on|is)\b))", re.IGNORECASE)


def with_procedure(text: str, name: str) -> str:
    """``text`` with the SID or STAR written as ATC gave it, whatever speech-to-text made of it, once the readback
    was taken as right ("the sid bro": DEGE1P was shown as "the DG1 pop-up departure")."""
    if not name or re.search(rf"\b{re.escape(name)}\b", text, re.IGNORECASE):
        return text

    def named(m: re.Match) -> str:
        kept = re.match(r"(?:(?:cleared?|cleared to|via|the|on|for|and|then)\s+)+", m.group(1), re.IGNORECASE)
        return (kept.group(0) if kept is not None else "") + name

    return _PROCEDURE.sub(named, text, count=1)


_EXPECT = re.compile(r"\bexpect(?:ing)?\b(?P<said>.{1,60}?)\b(?:after\s+)?departure\b", re.IGNORECASE)


def with_expected(text: str, level: str, minutes: int | None) -> str:
    """``text`` with its "expect ... departure" written as ATC gave it ("Expect 5L, 3300, 23M, departure" is "Expect
    FL330 23 minutes after departure"), once the cruise in it was taken; ``text`` as it was without one."""
    m = _EXPECT.search(text)
    if m is None or not re.search(r"\d", m.group("said")) or re.search(r"\b(?:runway|climb|squawk)", m.group("said"), re.I):
        return text  # ("Expect runway 32. Climb maintain 9,000. Departure frequency ...": the runway, not the level)
    word = m.group(0).split()[0]
    after = f" {minutes} minutes after departure" if minutes else " after departure"
    return text[:m.start()] + f"{word} {level}{after}" + text[m.end():]
