"""A word in the crew's own language: European controllers often greet and sign off a crew from home, or one whose
language they speak, in that language. "Lufthansa 400, contact Rhein 120.92, tschüss"; "Alitalia 401, buongiorno,
radar contact". In about 15,800 European controllers' lines (ATCOSIM, UWB-ATCC) "tschüss" was said 309 times, "bonjour"
212, "guten Tag" 109, "au revoir" 81, "ciao" 29, each to a crew of that language (Lufthansa, LTU and Aero Lloyd the
tschüss; Air France and Crossair the au revoir; Alitalia the ciao; Iberia the adios). Only the greeting and the sign-off:
every instruction stays in English.

Each word has its spoken form for the English voices (a respelling: "tschüss" said as written was read letter by
letter, "au revoir" as "aw reh-voyer").
"""

import random

from localtc.atc_core import airlines

# A country's language by its location indicator's prefix (longest first). Switzerland and Belgium speak more than one:
# the airport's own (LSGG French, LSZH German) is picked by ``AIRPORT_LANGUAGE``.
LANGUAGE: dict[str, str] = {
    "ED": "de", "ET": "de", "LO": "de-at", "LS": "de-ch", "LF": "fr", "EB": "nl", "EL": "fr", "LN": "fr",
    "LI": "it", "LE": "es", "GC": "es", "LP": "pt", "SB": "pt-br", "EH": "nl", "EP": "pl", "LK": "cs",
    "ES": "sv", "EK": "da", "EN": "no", "MM": "es", "SK": "es", "SC": "es", "SA": "es", "SP": "es", "SE": "es",
}
AIRPORT_LANGUAGE = {"LSGG": "fr", "LSGS": "fr", "LSGC": "fr", "LSZA": "it", "LSZL": "it", "EBLG": "fr", "EBCI": "fr",
                    "LFSB": "fr"}
# Where the controllers speak more than one language as a matter of course (and the corpus's own sector: Geneva,
# Zurich, Reims, Milan, Rhein were heard giving each crew its own): a crew of another of these languages is more
# often given its own word there.
MULTILINGUAL = ("LS", "EB", "EL")

# The words, (written, spoken). "bye": a sign-off; "hello": a greeting at any time; "morning"/"evening": by the time.
WORDS: dict[str, dict[str, tuple[tuple[str, str], ...]]] = {
    "de": {"bye": (("tschüss", "chooss"), ("tschüss", "chooss"), ("auf Wiederhören", "owf veeder-hurren")),
           "hello": (("guten Tag", "gooten tahk"),), "morning": (("guten Morgen", "gooten morgan"),),
           "evening": (("guten Abend", "gooten ahbent"),)},
    "de-at": {"bye": (("servus", "zair-voos"), ("tschüss", "chooss"), ("auf Wiederhören", "owf veeder-hurren")),
              "hello": (("servus", "zair-voos"), ("grüß Gott", "grooss got")), "morning": (("guten Morgen", "gooten morgan"),),
              "evening": (("guten Abend", "gooten ahbent"),)},
    "de-ch": {"bye": (("tschüss", "chooss"), ("adieu", "ah-dyuh"), ("ciao", "chow")),
              "hello": (("grüezi", "grew-etsee"), ("guten Tag", "gooten tahk")), "morning": (("guten Morgen", "gooten morgan"),),
              "evening": (("guten Abend", "gooten ahbent"),)},
    "fr": {"bye": (("au revoir", "oh ruh-vwar"), ("au revoir", "oh ruh-vwar"), ("bonne journée", "bun zhoor-nay")),
           "hello": (("bonjour", "bon-zhoor"),), "evening": (("bonsoir", "bon-swar"),)},
    "it": {"bye": (("ciao", "chow"), ("arrivederci", "ah-ree-veh-dair-chee"), ("ciao ciao", "chow chow")),
           "hello": (("buongiorno", "bwon-jor-no"), ("ciao", "chow")), "evening": (("buonasera", "bwona-saira"),)},
    "es": {"bye": (("adiós", "ah-dyoss"), ("hasta luego", "ahsta lwego")),
           "hello": (("hola", "ola"),), "morning": (("buenos días", "bwenos dee-ahs"),),
           "afternoon": (("buenas tardes", "bwenas tar-des"),), "evening": (("buenas tardes", "bwenas tar-des"),)},
    "pt": {"bye": (("adeus", "ah-deh-oosh"), ("até logo", "ah-teh law-goo")),
           "hello": (("olá", "oh-lah"),), "morning": (("bom dia", "bom dee-ah"),), "afternoon": (("boa tarde", "boah tard"),),
           "evening": (("boa noite", "boah noyt"),)},
    "pt-br": {"bye": (("tchau", "chow"), ("até logo", "ah-teh law-goo")),
              "hello": (("olá", "oh-lah"),), "morning": (("bom dia", "bong jee-ah"),),
              "afternoon": (("boa tarde", "boah tar-jee"),), "evening": (("boa noite", "boah noy-chee"),)},
    "nl": {"bye": (("dag", "dahk"), ("goeiedag", "khoo-yeh-dahk")), "hello": (("goeiedag", "khoo-yeh-dahk"),),
           "morning": (("goedemorgen", "khoo-deh-mor-khen"),)},
    "pl": {"bye": (("do widzenia", "doh vee-dzen-ya"),), "hello": (("dzień dobry", "jen dob-ry"),)},
    "cs": {"bye": (("na shledanou", "nah skhleh-dah-noh"), ("ahoj", "ah-hoy")), "hello": (("dobrý den", "dob-ree den"),
                                                                                         ("ahoj", "ah-hoy"))},
    "sv": {"bye": (("hej då", "hey doh"), ("hej hej", "hey hey")), "hello": (("hej", "hey"), ("god dag", "goo dahg"))},
    "da": {"bye": (("farvel", "far-vel"), ("hej hej", "hi hi")), "hello": (("goddag", "go-day"), ("hej", "hi"))},
    "no": {"bye": (("ha det", "hah deh"),), "hello": (("god dag", "goo dahg"), ("hei", "hey"))},
}

SAME_LANGUAGE = 0.35  # how often a sign-off or greeting is in the crew's own language when it's the controller's too
MULTILINGUAL_OTHER = 0.2  # ... a crew of another language at a multilingual centre
OTHER = 0.06  # ... and elsewhere in Europe, a controller who happens to speak it


def _by_prefix(code: str) -> str:
    code = (code or "").upper()
    if code in AIRPORT_LANGUAGE:
        return AIRPORT_LANGUAGE[code]
    for size in (2, 1):
        if code[:size] in LANGUAGE:
            return LANGUAGE[code[:size]]
    return ""


def _base(language: str) -> str:
    return language.split("-")[0]


def place_language(code: str) -> str:
    """The language spoken where a controller is (an airport or FIR's identifier); "" English or unknown."""
    return _by_prefix(code)


def crew_language(ident: str) -> str:
    """The language of the airline flying ``ident`` ("DLH400": "de"), from its home country; "" unknown."""
    parts = airlines.split(ident.replace(" ", "").upper())
    known = airlines.known(parts[0]) if parts is not None else None
    return _by_prefix(known.home) if known is not None and known.home else ""


def chance(place: str, ident: str) -> float:
    """How often a controller at ``place`` greets or signs off the crew of ``ident`` in the crew's language."""
    crew, here = crew_language(ident), place_language(place)
    if not crew or not (place or "").upper().startswith(("E", "L", "G", "M", "S")):
        return 0.0
    if here and _base(crew) == _base(here):
        return SAME_LANGUAGE
    if (place or "").upper().startswith(MULTILINGUAL) or (place or "").upper() in AIRPORT_LANGUAGE:
        return MULTILINGUAL_OTHER
    here_code = (place or "").upper()
    return OTHER if here_code.startswith(("E", "L")) and not here_code.startswith(("EG", "EI")) else 0.0


def _words_for(place: str, ident: str) -> dict[str, tuple[tuple[str, str], ...]]:
    """The crew's words: Austrian crews in Austria get "servus", a Swiss crew in Switzerland "grüezi"; a German
    crew elsewhere the plain German ones."""
    crew, here = crew_language(ident), place_language(place)
    if here and _base(here) == _base(crew) and here in WORDS:
        return WORDS[here]
    return WORDS.get(crew) or WORDS.get(_base(crew), {})


def goodbye(place: str, ident: str, rng: random.Random) -> tuple[str, str] | None:
    """A sign-off in the crew's language, (written, spoken), now and then; None the rest of the time. (Nothing drawn
    from ``rng`` where it's never so: a flight in the US hears the same as it always did.)"""
    if (odds := chance(place, ident)) <= 0 or rng.random() >= odds:
        return None
    words = _words_for(place, ident).get("bye")
    return rng.choice(words) if words else None


def greeting(place: str, ident: str, when: str, rng: random.Random) -> tuple[str, str] | None:
    """A greeting in the crew's language for the part of the day (``when``: morning, afternoon or evening)."""
    if (odds := chance(place, ident)) <= 0 or rng.random() >= odds:
        return None
    words = _words_for(place, ident)
    pool = (*words.get(when, ()), *words.get("hello", ()))
    return rng.choice(pool) if pool else None


SIGN_OFFS = ("goodbye", "good bye", "bye bye", "bye", "good day", "have a good one", "have a good flight", "good night",
             "see ya", "enjoy the flight")


def with_sign_off(text: str, word: str) -> str:
    """``text`` ending with ``word`` in place of its English sign-off ("..., 120.92, goodbye." -> "..., 120.92,
    tschüss."), or with it added."""
    body = text.rstrip().rstrip(".")
    lowered = body.lower()
    for off in sorted(SIGN_OFFS, key=len, reverse=True):
        if lowered.endswith(", " + off):
            body = body[: -len(off) - 2]
            break
    return f"{body}, {word}."
