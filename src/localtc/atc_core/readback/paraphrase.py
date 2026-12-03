"""A pilot's request said loosely, put into the words the request grammar reads.

"Can I get push?", "any chance of higher?", "is direct BLAKO available?", "permission to take off", "we'd like to go
up to 38,000", "tally ho": what pilots say, and what speech-to-text writes of it ("taxy", "clearence", "request
decent", "push bag"), read as "request pushback", "request higher", "request direct BLAKO", "request takeoff",
"request climb 38000", "traffic in sight". Only for working out what was asked (``intents.match_intents``); a readback
is checked on the words as said. Every language reads through this too: its lexicon puts it into English first
(``translate.to_english``).

    plainly(normalize("uh can we get a shortcut to BLAKO"))  ->  request direct blako
"""

import re
from difflib import get_close_matches

from localtc.atc_core.readback.normalize import Token

HELD = "§"  # stands for a number or a letter while the words are rewritten

# What speech-to-text (or a quick typist) writes for the words a request turns on.
MISHEARD = {
    "taxy": "taxi", "taxie": "taxi", "taxis": "taxi", "taxii": "taxi", "texi": "taxi", "taksi": "taxi",
    "clearence": "clearance", "clearnace": "clearance", "clearanse": "clearance", "clearence's": "clearance",
    "clarence": "clearance", "clearances": "clearance",
    "pushback's": "pushback", "pushbak": "pushback", "pushbach": "pushback", "pushpack": "pushback",
    "pushbag": "pushback", "pushbacks": "pushback", "bushback": "pushback",
    "decent": "descent", "dissent": "descent", "descents": "descent", "decend": "descend", "desend": "descend",
    "climbe": "climb", "clime": "climb",
    "higer": "higher", "hire": "higher", "hier": "higher",
    "localiser": "localizer", "glideslope": "glide slope", "glidepath": "glide slope",
    "takeoffs": "takeoff", "deviate's": "deviate", "diversion's": "diversion",
    "vectored": "vectors", "vectoring": "vectors", "factors": "vectors", "victors": "vectors", "vectros": "vectors",
    "holdings": "holding", "hole": "hold",
    "tallyho": "tally ho", "insight": "in sight",
    "pushing": "pushback",
}
# Words a pilot's request turns on, for a word heard a letter or two off ("deveation", "pushbak", "clearanc").
KEY_WORDS = ("clearance", "pushback", "descent", "descend", "departure", "deviation", "diversion", "vectors",
             "approach", "holding", "takeoff", "emergency", "localizer", "crossing", "frequency", "altitude", "divert",
             "deviate", "higher", "runway", "taxi", "startup", "established", "vacated")
# Words that look like a key word but are words of their own.
OWN_WORDS = {"descending", "departing", "approved", "crossed", "cruising", "clearing", "cleared", "holding", "higher",
             "deviating", "diverting", "approaching", "deviated", "vector", "taxiing", "taxied", "frequent", "attitude",
             "taxiway", "departed", "decently", "runways", "cleaner", "clearly", "establish", "approaches",
             "ascent", "assent", "recent", "descended", "descends", "holder", "folding", "molding", "starting"}

# (pattern, replacement): regular expressions over the call's words, in order. A number or a letter stands as "§n".
ASK = "request"
RULES: tuple[tuple[str, str], ...] = (
    # how a pilot asks
    (r"\b(?:is there )?any chance (?:of|for|we (?:can|could) (?:get|have)|to get|to have|to)\b", ASK),
    (r"\bis there any way (?:we (?:can|could) (?:get|have)|to get)\b", ASK),
    (r"\b(?:can|could|may|might) (?:i|we|you) (?:please )?(?:get|have|grab|give us|get us)\b(?: a| an)?", ASK),
    (r"\b(?:can|could) you (?:please )?(?:give|get) us\b(?: a| an)?", ASK),
    (r"\bpermission (?:to|for)\b", ASK),
    (r"\b(?:we|i) (?:would|d) (?:like|love|prefer|want)(?: to have| to get| to)?\b", ASK),
    (r"\b(?:we|i) (?:want|wanna|wish|need|prefer)(?: to have| to get| to)?\b", ASK),
    (r"\b(?:would|d) (?:like|love|prefer)(?: to have| to get| to)?\b", ASK),
    (r"\bis it possible (?:to get|to have|for us to|to)\b", ASK),
    (r"\b(?:we are|we re|were|i m|i am)(?: just)? (?:looking for|asking for|after|requesting)\b(?! (?:the )?traffic| him| her| them| it\b)", ASK),
    (r"^(?:looking for|after)\b(?! (?:the )?traffic| him| her| them| it\b)", ASK),
    (r"(?<=\d )looking for\b(?! (?:the )?traffic| him| her| them| it\b)", ASK),
    (r"\bhow about\b", ASK),
    (r"\blet us have\b|\blet s have\b|\blets have\b|\blemme get\b|\blet me get\b|\bgimme\b", ASK),
    (r"\b(?:can|could|may) (?:we|i)\b", ASK),  # "can we taxi?", "could we climb?"
    (r"\brequest(?:ing|ed)?\b", ASK),
    (r"\brequest (?:a|an|the|some|for|to|to get|to have|us)\b", ASK),
    (r"\brequest (?:a|an|the|some|for|to)\b", ASK),
    (r"\bis (.+?) (?:available|possible|an option|okay|ok|approved)\b", r"request \1"),
    # "un niveau plus bas serait possible ?", "wäre Flugfläche 380 möglich": what's possible is what's asked for
    (r"^(?!.*\brequest\b)(.*?) ?\b(?:would be |be )?(?:possible|available)\b", r"request \1"),
    (r" (?:if|when) (?:able|possible|available)\b", ""),
    # going up and down
    (r"\b(?:go|move|step|get|climb) up\b", "climb"),
    (r"\b(?:go|move|step|get|come|head|start) down\b", "descent"),
    (r"\b(?:start|begin|commence|initiate)(?: our| the| a)? (?:descent|descend|way down)\b", "descent"),
    (r"\bready (?:for|to) (?:descent|descend|start down|the descent)\b", "request descent"),
    (r"\b(?:go|be|fly) (higher|lower)\b", r"\1"),
    (r"\bclimb (?:to|up to)\b", "climb"),
    (r"\bdescent (?:to|down to)\b", "descent"),
    # the ground
    (r"\b(?:start|begin|commence)(?: to)? (?:taxiing|taxi|taxying|rolling|moving)\b", "taxi"),
    (r"\bgo to (?:the )?runway\b", "taxi to runway"),
    (r"\b(?:push bag|push pack|push buck|push bach|bush back|push back)\b", "pushback"),
    (r"\b(?:start up|startup|start the engines|engine start|engines start)\b", "startup"),
    (r"\bto push\b", "pushback"),
    (r"\b(?:request|ready for|ready to|set for|good for) push\b", "request pushback"),
    (r"(?:^|(?<=\d ))push(?: please| now)?$", "request pushback"),
    (r"\btaxi instructions\b", "taxi"),
    (r"\btaxi clearance\b", "taxi"),
    (r"\b(?:route|routing|departure|startup|flight plan|ifr|our|my|the) clearance\b", "clearance"),
    (r"\brequest (?:clearance|ifr)\b", "request ifr clearance"),
    (r"\btake off\b", "takeoff"),
    (r"\brequest (?:takeoff|departure|take off)\b", "ready for departure"),
    (r"\b(?:ready|set|good) to (?:roll|go)\b", "ready"),
    (r"\bready for (?:the )?(?:immediate|an immediate)(?: departure| takeoff)?\b", "ready for departure"),
    (r"\b(?:is|are|we re|were|fully|all) ready\b", "ready"),
    # the runway
    (r"\b(?:runway )?vacated(?: runway)?\b", "clear of runway"),
    (r"\bclear of (?:the )?active\b", "clear of runway"),
    (r"\b(?:clear|off) (?:at|via|on) (?=" + HELD + r"|\w+ " + HELD + "|" + r"\w+$)", "clear of runway "),
    (r"\bland (?:on|at) (?=" + HELD + ")", "runway "),
    (r"\brequest (?:to )?land(?:ing)? (?:on |at |to |in )?runway\b", "request runway"),
    (r"\btaxi (?:to )?(parking|gate|stand|ramp|apron)\b", r"taxi to \1"),
    # the air
    (r"\bcut (?:the )?corner\b", "shortcut"),
    (r"\b(?:shortcut|short cut|straight|routing direct|routing|proceed direct|proceed|head direct|head) to\b", "direct"),
    (r"\b(?:shortcut|routing direct|proceed direct)\b", "direct"),
    (r"\b(?:enter|join|go into)(?: the| a)? hold(?:ing)?\b", "hold"),
    (r"\b(?:break ?out|get out|come out|exit)(?: of)?(?: this| the)? (?:pattern|hold|holding|racetrack)\b", "leave the hold"),
    (r"\bvector us\b|\bvector\b", "vectors"),
    (r"\bradar vectors\b", "vectors"),
    (r"\bgo(?:ing)? around (?:this|that|the|some)? ?(?:weather|cell|storm|buildup|build up|cloud|clouds)\b", "deviation"),
    (r"\b(?:on|established on|intercepting|captured)(?: the)? glide slope\b", "established"),
    (r"\b(?:on|established on|established|intercepted)(?: the)? localizer\b", "established"),
    (r"(?<=\d )miles? out\b", "mile final"),
    (r"(?:^|(?<=\d ))final (?:to |for )?runway\b", "on final runway"),
    (r"\bon (?:the )?go\b", "going around"),
    (r"\bgo around\b|\bgoing missed\b|\bon the missed\b", "going around"),
    # the radio
    (r"\bhow (?:do )?(?:you )?(?:hear|copy)(?: me| us)?\b|\bcan you (?:hear|read) (?:me|us)\b"
     r"|\bare you (?:reading|hearing|getting) (?:me|us)\b|\bhow do you read\b", "radio check"),
    (r"\bcome again\b|\bdid not catch that\b|\bdidn t catch that\b|\bmissed (?:that|it|the last)\b|\bwhat was that\b"
     r"|\bsay that again\b|\bdidn t get that\b|\bdid not get that\b|\bnot copy that\b|\bonce more\b", "say again"),
    (r"\b(?:we|i) (?:see|have|got|ve got|have got) (?:the )?(?:traffic|him|her|them|it)(?: in sight)?\b"
     r"|\btally ho\b|\b(?:him|her|them|it) in sight\b|\bcontact traffic\b|\btraffic insight\b", "traffic in sight"),
    (r"\b(?:no joy|negative traffic|traffic not insight|do not see (?:the )?traffic|don t see (?:the )?traffic"
     r"|can t see (?:the )?traffic|no contact)\b", "traffic not in sight"),
    # time and trouble
    (r"\b(?:couple|few|couple of|couple more|few more|another|one more)(?: more)? (?:minutes|minute|moments|moment|mins)\b",
     "few more minutes"),
    (r"\b(?:give us |need |wait )?" + HELD + r"\d+(?: more)? (?:minutes|mins)\b", "few more minutes"),
    (r"\b(?:little|bit) more time\b", "few more minutes"),
    (r"\b(?:low on fuel|minimum fuel|fuel critical|running out of fuel|bingo fuel)\b", "low fuel"),
)
COMPILED = tuple((re.compile(pattern), replacement) for pattern, replacement in RULES)


def plainly(tokens: list[Token]) -> list[Token]:
    """``tokens`` with the request in them put in the grammar's words; the numbers and letters untouched."""
    held = {f"{HELD}{i}": token for i, token in enumerate(tokens) if token.kind != "word"}
    words = [_heard(token.text) if token.kind == "word" else f"{HELD}{i}" for i, token in enumerate(tokens)]
    said = " ".join(w for w in words if w)
    for pattern, replacement in COMPILED:
        said = pattern.sub(replacement, said)
    said = re.sub(r"\b(request)(?: request)+\b", r"\1", said)
    return [held.get(word) or Token("word", word) for word in said.split()]


def _heard(word: str) -> str:
    """A word as it was meant: "taxy" is taxi, "deveation" deviation."""
    if word in MISHEARD:
        return MISHEARD[word]
    if len(word) < 6 or word in OWN_WORDS or word in KEY_WORDS:
        return word
    close = get_close_matches(word, KEY_WORDS, n=2, cutoff=0.84)
    if len(close) == 1 or (close and _distance(word, close[0]) < _distance(word, close[1])):
        return close[0] if _distance(word, close[0]) <= (1 if len(word) < 8 else 2) else word
    return word


def _distance(a: str, b: str) -> int:
    """Edits from ``a`` to ``b`` (Levenshtein)."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]
