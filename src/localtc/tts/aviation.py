"""The words every voice is given, whichever synthesizer speaks them: what's left of digits and codes in the text
turned into spoken aviation English, in one place.

ATC's own words arrive already spoken (``AtcTransmission.spoken``: atc_core's phraseology says "runway three four
left", "flight level three five zero"). What still has digits or codes in it (the copilot's lines, a language model's
wording, a display text) is finished here, the same way for Piper and Kokoro, so no synthesizer reads a number
its own way: "119.2" is never "one hundred nineteen point two", "FL350" never "F L three hundred fifty", "2LT" never
"two L T". Only words leave this module (no digits), so a voice can't change what a number means.
"""

import re

DIGITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "niner")
PHONETIC = {
    "A": "alpha", "B": "bravo", "C": "charlie", "D": "delta", "E": "echo", "F": "foxtrot", "G": "golf",
    "H": "hotel", "I": "india", "J": "juliett", "K": "kilo", "L": "lima", "M": "mike", "N": "november",
    "O": "oscar", "P": "papa", "Q": "quebec", "R": "romeo", "S": "sierra", "T": "tango", "U": "uniform",
    "V": "victor", "W": "whiskey", "X": "x-ray", "Y": "yankee", "Z": "zulu",
}
SIDES = {"L": "left", "R": "right", "C": "center"}

THOUSANDS = re.compile(r"(\d),(\d{3})\b")
FLIGHT_LEVEL = re.compile(r"\bFL\s?(\d{2,3})\b")
RUNWAY = re.compile(r"\b(\d{1,2})([LRC])\b")
# A code of digits and capitals together ("2LT", "N172LT", "A3"): each character on its own.
CODE = re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{2,8}\b")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
# A single capital on its own, as a taxiway or an ATIS letter is written ("via A, B", "information C."): not "I", and
# not "A" starting a sentence's next word ("A Cessna").
# Not a letter of a name with an apostrophe: O'Hare is "O'Hare", never "oscar Hare".
LETTER = re.compile(r"(?<![\w'’-])([B-HJ-Z]|A(?=\s*(?:[,.;]|$|\s+(?:and|then)\b|\s+[A-Z](?:\W|$))))(?![\w'’-])")
# Abbreviations said as letters, written spaced out for the voice ("Q N H", "I L S"): one word again, so the letters
# aren't taken for taxiways and read "quebec november hotel", "I lima sierra".
# R-NAV is "ar-nav". Written "R-NAV" the synthesizers say it alone, but in a sentence spell it ("expect the R, E N, A, V").
RNAV = re.compile(r"\bR[- ]?NAV\b")
ACRONYM = re.compile(r"\b(Q N H|I L S|G P S|V O R|N D B|D M E|A T I S|A T C|I F R|V F R|T C A S|R N P)\b")


_ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
WHOLE_THOUSANDS = re.compile(r"\b(\d{1,2}),(\d)00\b")  # "10,000", "2,500", "13,000"


def _words(n: int) -> str:
    return _ONES[n] if n < 20 else _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")


def said_thousands(text: str) -> str:
    """A crew member's numbers in thousands as said in the cockpit: "10,000 feet set" is "ten thousand feet set",
    "2,500" "two thousand five hundred" (the copilot read "10,000" digit by digit, "one zero zero zero zero"). Not ATC's:
    its own words are already spoken, the controller's way."""
    def one(m: re.Match) -> str:
        hundreds = int(m.group(2))
        return f"{_words(int(m.group(1)))} thousand" + (f" {_ONES[hundreds]} hundred" if hundreds else "")

    text = HOURS_AND.sub(lambda m: f"{_count(m.group(1))} {m.group(2)} {_count(m.group(3))}", tidy(text))
    return WHOLE_THOUSANDS.sub(one, EVERYDAY.sub(lambda m: _count(m.group(1)), text))


# How long, how far, how much, how warm: everyday numbers, not a heading's or a frequency's digits ("13 hours 32" was "one
# three hours three two", "12.8 tonnes" "one two point eight").
EVERYDAY = re.compile(r"(?<![\d.,:])(\d{1,2},\d{3}|\d{1,3}(?:\.\d)?)(?= (?:(?:more |long |nautical )?(?:hours?|minutes?|seconds|tonnes?|tons|kilos|"
                      r"pounds|percent|passengers|people|miles?|metres|meters|gates|times|years?|days?)\b|"
                      r"degrees (?:outside|out\b|Celsius|Fahrenheit|on the ground|there|here|today)))")
HOURS_AND = re.compile(r"\b(\d{1,2}) (hours?) (\d{1,2})\b(?! (?:minutes|miles|knots))")


def _count(number: str) -> str:
    """A number as counted: 32 "thirty-two", 150 "one hundred fifty", 12.8 "twelve point eight"."""
    whole, _, part = number.replace(",", "").partition(".")
    n = int(whole)
    if n >= 1000:
        return f"{_words(n // 1000)} thousand" + (f" {_count(str(n % 1000))}" if n % 1000 else "")
    said = _words(n) if n < 100 else f"{_ONES[n // 100]} hundred" + (f" {_words(n % 100)}" if n % 100 else "")
    return said + (f" point {_ONES[int(part)]}" if part else "")


def spell(code: str) -> str:
    """Each character on its own: digits (niner), letters in the phonetic alphabet, "." as "point"."""
    out = []
    for ch in code.upper():
        if ch.isdigit():
            out.append(DIGITS[int(ch)])
        elif ch == ".":
            out.append("point")
        elif ch in PHONETIC:
            out.append(PHONETIC[ch])
    return " ".join(out)


# --- aircraft types, as pilots and crews say them ---------------------------------------------------------------------
# "A350" is "A-three fifty" (Kokoro wrote "A" alone as "uh", "A-three" as "ay-three"), never "alpha three five zero"
# (the copilot's "in the A350") nor "A three hundred fifty" (the cabin's, read as written); "737-800" is "seven
# thirty-seven eight hundred"; "E175" "E-one seventy-five"; "CRJ900" "C R J nine hundred".
_VARIANT = r"(?:-(\d{1,2}00|1000)(ER|LR|XLR|F|ERF)?)?"
AIRBUS = re.compile(r"\bA([23]\d\d)(?:\s?(neo|NEO|ceo))?" + _VARIANT + r"\b")
AIRBUS_NEO = re.compile(r"\bA(19|20|21)N\b")
AIRBUS_K = re.compile(r"\bA35K\b")
BOEING_CODE = re.compile(r"\bB7([0-8])([0-9LWXR])\b")
BOEING_MAX = re.compile(r"\bB3([789])M\b")
BOEING = re.compile(r"\b(Boeing|the|a|an|our|this|that|in)\s+7([0-8])7\b" + _VARIANT)
EMBRAER = re.compile(r"\bE(1[4-9]\d|2[0-9]\d)\b|\bE(75)[LS]\b")
CESSNA = re.compile(r"\bC(1[5-8]\d|2[0-1]\d)\b")
CRJ = re.compile(r"\bCRJ-?(\d)(00|000)?\b")
ATR = re.compile(r"\b(?:ATR[- ]?|AT)(4[2-5]|7[2-6])\b")
DASH8 = re.compile(r"\bDH8[A-D]\b|\bQ400\b")


def _model(n: int) -> str:
    """320 "three twenty", 321 "three twenty-one", 350 "three fifty", 175 "one seventy-five", 900 "nine hundred"."""
    head, rest = divmod(n, 100)
    if rest == 0:
        return f"{_ONES[head]} hundred"
    return f"{_ONES[head]} oh {_ONES[rest]}" if rest < 10 else f"{_ONES[head]} {_words(rest)}"


def _variant(number: str | None, suffix: str | None) -> str:
    if not number:
        return ""
    said = "one thousand" if number == "1000" else _model(int(number))
    return f" {said}" + (f" {' '.join(suffix)}" if suffix else "")


def _airbus(m: re.Match) -> str:
    n, neo = int(m.group(1)), (m.group(2) or "").lower()
    if not m.group(3) and not neo and n // 10 in (33, 34, 35, 38) and n % 10:
        neo = "neo" if n in (338, 339) else ""
        n = n // 10 * 10  # an ICAO code: A359 is an A350, A333 an A330
    return f"A-{_model(n)}" + (f" {neo}" if neo else "") + _variant(m.group(3), m.group(4))


def said_types(text: str) -> str:
    """Aircraft types in ``text`` as people say them (see above); the rest as it is."""
    if not re.search(r"[ABCEQ]\d|\b7[0-8]7\b|CRJ|ATR|AT[47]|DH8", text):
        return text
    text = AIRBUS_K.sub("A-three fifty one thousand", text)
    text = AIRBUS_NEO.sub(lambda m: f"A-three {_words(int(m.group(1)))} neo", text)
    text = AIRBUS.sub(_airbus, text)
    text = BOEING_MAX.sub(lambda m: f"seven thirty-seven MAX {_ONES[int(m.group(1))]}", text)
    text = BOEING_CODE.sub(lambda m: "triple seven" if m.group(1) == "7" else _model(707 + 10 * int(m.group(1))), text)
    text = BOEING.sub(lambda m: f"{m.group(1)} " + ("triple seven" if m.group(2) == "7" else _model(707 + 10 * int(m.group(2))))
                      + _variant(m.group(3), m.group(4)), text)
    text = EMBRAER.sub(lambda m: f"E-{_model(int(m.group(1) or '175'))}", text)
    text = CESSNA.sub(lambda m: f"Cessna {_model(int(m.group(1)))}", text)
    text = CRJ.sub(lambda m: "C-R-J " + ("one thousand" if m.group(1) == "1" and m.group(2) == "000"
                                         else f"{_ONES[int(m.group(1))]} hundred"), text)
    text = ATR.sub(lambda m: f"A-T-R {_words(int(m.group(1)))}", text)
    return DASH8.sub("Dash eight", text)


# --- what no voice should be given as it is -------------------------------------------------------------------------
QUOTES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'})
EMPHASIS = re.compile(r"(?<!\w)[*_]{1,2}([^*_\n]+?)[*_]{1,2}(?!\w)")  # a model's *huge*
# Anything that isn't a word, a number or punctuation: GSX's "❄ Request De-icing service here", "✈", a model's emoji
SYMBOL = re.compile(r"[^\w\s,.'?!:;\-()\"\u2014\u2013\u2026/&@|+%°\[\]]")
CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})\b")
DEGREES = re.compile(r"(\d)\s?°\s?([CF])\b")


def _clock(m: re.Match) -> str:
    """"8:47" "eight forty-seven", "8:05" "eight oh five", "20:00" "twenty hundred"."""
    hours, minutes = int(m.group(1)), int(m.group(2))
    if hours > 23 or minutes > 59:
        return m.group(0)
    if minutes == 0:
        return f"{_words(hours)} hundred" if hours > 12 else f"{_words(hours)} o'clock"
    return f"{_words(hours)} " + (f"oh {_ONES[minutes]}" if minutes < 10 else _words(minutes))


def tidy(text: str) -> str:
    """``text`` without what a voice reads wrongly or not at all: curly quotes, emphasis marks, symbols and emoji,
    GSX's brackets and bars; "8:47 pm" "8 47 pm", "66°F" "66 degrees Fahrenheit", "R-NAV" "ar-nav", "250@4" "250 at 4", "TA/RA" "TA RA",
    "CYUL/Montreal" "CYUL, Montreal", "&" "and", "+" "plus", "%" "percent", "Ft" "Fort", "Int'l" "International"."""
    text = RNAV.sub("ar-nav", EMPHASIS.sub(r"\1", text.translate(QUOTES)))
    text = SYMBOL.sub("", text)
    text = re.sub(r"\[([^\]]*)\]", r"\1", text).replace("|", ", ")
    text = CLOCK.sub(_clock, text)
    text = DEGREES.sub(lambda m: f"{m.group(1)} degrees {'Celsius' if m.group(2) == 'C' else 'Fahrenheit'}", text)
    text = re.sub(r"(\d)\s?°", r"\1 degrees", text)
    text = re.sub(r"(\d)\s?@\s?(\d)", r"\1 at \2", text)
    text = re.sub(r"\b([A-Z]{1,2})/([A-Z]{1,2})\b", r"\1 \2", text)  # TA/RA
    text = re.sub(r"(\w)\s?/\s?(?=[A-Za-z])", r"\1, ", text)  # CYUL/Montreal, Cincinnati / Covington
    text = re.sub(r"(\d)\s?%", r"\1 percent", text).replace(" & ", " and ")
    text = re.sub(r"\b(\d)\+F\b", r"\1 plus eff", text)  # flaps "1+F" (never "one plus foxtrot")
    text = re.sub(r"(\w)\+(\w)", r"\1 plus \2", text)
    text = re.sub(r"\bFt\.? (?=[A-Z])", "Fort ", text).replace("Int'l", "International")
    return re.sub(r" +([,.?!])", r"\1", re.sub(r"[ \t]{2,}", " ", text)).strip()


def plain_words(text: str) -> str:
    """A crew's or the ramp's free text for a voice that reads numbers itself (the cabin's "140 passengers"): tidied, the
    aircraft types as they're said."""
    return said_types(tidy(text))


def speakable(text: str) -> str:
    """``text`` with nothing left for a synthesizer to read its own way: numbers digit by digit ("one five zero
    zero", "two niner point niner two"), runways ("three four left"), flight levels, codes and lone letters
    phonetically, aircraft types as they're said ("A-three fifty"). Words are left as they are."""
    text = said_types(tidy(text))
    text = THOUSANDS.sub(r"\1\2", text)
    text = ACRONYM.sub(lambda m: m.group(1).replace(" ", ""), text)
    text = FLIGHT_LEVEL.sub(lambda m: "flight level " + spell(m.group(1)), text)
    text = RUNWAY.sub(lambda m: spell(m.group(1)) + " " + SIDES[m.group(2)], text)
    text = CODE.sub(lambda m: spell(m.group()), text)
    text = NUMBER.sub(lambda m: spell(m.group()), text)
    return LETTER.sub(lambda m: PHONETIC[m.group(1)], text)


def digits_in(text: str) -> list[str]:
    """The digits a text says, in order, whether written ("29.92") or spoken ("two niner point niner two"): what
    the tests hold every voice's input to (the meaning of the numbers kept)."""
    words = {w: str(i) for i, w in enumerate(DIGITS)} | {"nine": "9"}
    out = []
    for token in re.findall(r"[A-Za-z]+|\d", THOUSANDS.sub(r"\1\2", text)):
        if token.isdigit():
            out.append(token)
        elif token.lower() in words:
            out.append(words[token.lower()])
    return out
