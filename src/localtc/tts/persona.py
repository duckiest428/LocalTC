"""Who is speaking, whichever synthesizer gives them a voice: a ``Persona`` (role, sex, regional English, pace, pitch,
manner), decided from the station's name alone, so the same station is the same person in every flight, every replay
and every provider. Each provider then casts the persona from its own voices (``Casting``), and a substitute (a cloud
voice unavailable, Piper standing in) keeps the person's sex and manner.

Roles: ATC (each station; with ``[atc] personalities``, whoever is on shift there), the ATIS recording, other pilots
on the frequency, the copilot, and the cabin and ground crew (reserved: nothing speaks for them yet).
"""

import json
import zlib
from dataclasses import dataclass
from typing import Any

from localtc.tts.voices import SPEAKERS, delivery_for, sex_of, speaker_for

ROLES = ("atc", "atis", "chatter", "copilot", "cabin", "ground_crew")
# The voice key of a role that isn't a station: one person each.
ROLE_KEYS = {"copilot": "pilot", "cabin": "cabin crew", "ground_crew": "ground crew"}
PITCH_SPAN = 6  # a station's voice up to this many percent higher or lower (where a provider can)
LIBRITTS = 904  # the default Piper voice's speakers, whose sexes are known (voices.SPEAKER_SEX)


@dataclass(frozen=True)
class Persona:
    key: str  # the station ("Phoenix Tower", "Phoenix Tower #2" on a later shift) or role key ("pilot")
    role: str = "atc"
    manner: str = ""  # how they speak, for Piper's knobs ("tower:hurried:busy"; voices.delivery_for)
    sex: str = "M"  # "F" or "M"
    locale: str = ""  # regional English ("en-GB", "en-AU", ...); "" none in particular
    pace: float = 1.0  # times the configured speaking rate
    pitch: int = 0  # percent, where a provider can change it
    pick: int | None = None  # the pilot's own choice among a provider's voices of that sex (the copilot's voice)
    piper_speaker: int | None = None  # the Piper speaker chosen for it (the copilot's, from the settings)
    expressive: float | None = None  # 0 flat to 1 lively where a provider can (a copilot's personality); None: the role's
    language: str = ""  # the copilot talking in the pilot's language ("de"): a voice of that language; "" English
    voice: str = ""  # in another language, the voice of it it was cast (languages.Language.women/men; "" not yet)

    @property
    def foreign(self) -> bool:
        """It speaks a language other than English: no aviation-English spelling out, a voice of its language."""
        return self.language not in ("", "en")

    @property
    def crew(self) -> bool:
        return self.role in ("copilot", "cabin", "ground_crew")


def _hash(text: str) -> int:
    return zlib.crc32(text.lower().encode())


# The share of women among controllers and airline pilots, roughly (the FAA's, NATS's, NAV CANADA's and Europe's
# published figures: about a fifth of controllers; about one airline pilot in twenty). Half the stations had a woman's
# voice: "most ATCs seem to be women, not realistic".
WOMEN_CONTROLLERS = {"en-US": 0.18, "en-CA": 0.22, "en-GB": 0.22, "en-IE": 0.2, "en-AU": 0.2, "en-NZ": 0.2,
                     "en-IN": 0.12, "": 0.2}
WOMEN_PILOTS = 0.06
WEIGHTED = ("atc", "atis", "chatter")  # the roles whose sex goes by these shares


def sex_for(key: str, role: str = "atc", locale: str = "") -> str:
    """The sex of the person at ``key``: by the share of women in the job (controllers by region, pilots on the
    frequency), decided by the name, so a station is the same person every flight; the crew evenly."""
    if role not in WEIGHTED:  # the crew: the sex Piper's default voice gives them (so a substitute keeps it)
        return sex_of(speaker_for(key, LIBRITTS, SPEAKERS)) or ("F" if _hash("sex" + key) % 2 else "M")
    share = WOMEN_CONTROLLERS.get(locale, WOMEN_CONTROLLERS[""]) if role in ("atc", "atis") else WOMEN_PILOTS
    return "F" if _hash("sex" + key) % 1000 < share * 1000 else "M"


def persona_for(key: str, role: str = "atc", *, manner: str = "", locale: str = "", sex: str = "",
                pick: int | None = None, piper_speaker: int | None = None, pace: float | None = None,
                expressive: float | None = None, language: str = "") -> Persona:
    """The person speaking as ``key`` in ``role``. ``manner``: the transmission's ("tower:hurried:busy"); ``locale``:
    the region's English ("" none); ``sex`` "F"/"M" to choose (the copilot's setting), else decided from the key."""
    if role not in ROLES:
        role = "atc"
    key = key or ROLE_KEYS.get(role, role)
    want = sex.upper()[:1] if sex.upper()[:1] in ("F", "M") else ""
    if not want and piper_speaker is not None:
        want = sex_of(piper_speaker)
    kind = "pilot" if role in ("copilot", "cabin", "ground_crew") else "atis" if role == "atis" else \
        "chatter" if role == "chatter" else manner or "atc"
    pace = delivery_for(key, kind).pace if pace is None else pace
    _, _, rest = manner.partition(":")
    pitch = 0 if role in ("atis", "copilot") else _hash("pitch" + key) % (2 * PITCH_SPAN + 1) - PITCH_SPAN
    return Persona(key=key, role=role, manner=kind, sex=want or sex_for(key, role, locale), locale=locale, pace=pace, pitch=pitch,
                   pick=pick, piper_speaker=piper_speaker, expressive=expressive, language=language)


KEPT_PEOPLE = 400  # the people whose voices are kept between flights (the last met)


class Casting:
    """A provider's voices handed out to the people of a flight: each person keeps theirs, and no two share one while
    the provider has another free. Each person's first choice is decided by their name, the next free one after it
    when taken, so a flight (and its replay, the stations met in the same order) is cast the same every time."""

    def __init__(self) -> None:
        self.given: dict[str, str] = {}  # person -> voice
        self.taken: dict[str, str] = {}  # voice -> person
        self.roles: dict[str, str] = {}  # person -> role
        self.before: dict[str, str] = {}  # person -> the voice they had on the last flights (``remember``)
        self._path: Any = None

    def remember(self, path) -> None:
        """Where the voices people had are kept: a controller met again on another flight has the same voice, even
        when someone met before them this time would have taken it ("each person keeps their voice")."""
        self._path = path
        try:
            got = json.loads(path.read_text(encoding="utf-8"))
            self.before = {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}
        except (OSError, ValueError):
            self.before = {}

    def forget(self, key: str) -> None:
        """``key`` was nobody (a warm-up line): not kept."""
        self.before.pop(key, None)
        self.given.pop(key, None)

    def _keep(self, persona: Persona, voice: str) -> None:
        if persona.role == "chatter" or self._path is None or self.before.get(persona.key) == voice:
            return  # (another flight's pilot: met once)
        self.before[persona.key] = voice
        if len(self.before) > KEPT_PEOPLE:
            self.before = dict(list(self.before.items())[-KEPT_PEOPLE:])
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self.before, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def cast(self, persona: Persona, pool: list[str]) -> str:
        if persona.key in self.given:
            return self.given[persona.key]
        if not pool:
            raise ValueError("no voices to cast from")
        start = persona.pick % len(pool) if persona.pick is not None else _hash(persona.key) % len(pool)
        had = self.before.get(persona.key) if persona.role != "chatter" else None
        again = persona.pick is None and had in pool and self.roles.get(self.taken.get(had, ""), "chatter") == "chatter"
        if again:
            start = pool.index(had)  # theirs last time, nobody else's now but another flight's pilot
        voice = pool[start]
        if persona.pick is None and not again:  # the pilot's own pick stands even if a controller has it
            for i in range(len(pool)):
                candidate = pool[(start + i) % len(pool)]
                if candidate not in self.taken:
                    voice = candidate
                    break
            else:
                # None free: shared with another flight's pilot, never with a controller or the crew (the purser and
                # Zurich Ground were one voice; Roma Radar and the pilot of KNE 660 too).
                voice = next((pool[(start + i) % len(pool)] for i in range(len(pool))
                              if self.roles.get(self.taken[pool[(start + i) % len(pool)]]) == "chatter"), voice)
        self.given[persona.key] = voice
        self.roles[persona.key] = persona.role
        if persona.role != "chatter" and self.roles.get(self.taken.get(voice, "")) == "chatter":
            self.taken[voice] = persona.key  # it's this one's now: the next controller doesn't take it too
        self.taken.setdefault(voice, persona.key)
        self._keep(persona, voice)
        return voice

    def reserve(self, persona: Persona, pool: list[str]) -> str:
        """The copilot's voice first, before any controller can take it."""
        return self.cast(persona, pool)
