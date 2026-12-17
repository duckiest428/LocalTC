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

from localtc.tts.library import alike, parts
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


CHATTER_KEPT = 6  # other flights' pilots that keep the voice they were given (the ones heard last)


class Casting:
    """A provider's voices handed out to the people of a flight: each person keeps theirs, and no two share one while
    the provider has another free. Each person's first choice is decided by their name, the next free one after it
    when taken, so a flight (and its replay, the stations met in the same order) is cast the same every time.

    The crew's voices (the copilot's, the cabin crew's, the ramp's) are theirs alone (``locks``, shared by every
    casting of a ``VoiceChain``): no controller, ATIS or other flight's pilot is ever given one, nor a blend with it
    in, even with every other voice taken. Among the others, a voice unlike everyone's already speaking comes first."""

    def __init__(self, locks: set[str] | None = None) -> None:
        self.given: dict[str, str] = {}  # person -> voice
        self.taken: dict[str, str] = {}  # voice -> person
        self.roles: dict[str, str] = {}  # person -> role
        self.before: dict[str, str] = {}  # person -> the voice they had on the last flights (``remember``)
        self.locks: set[str] = locks if locks is not None else set()  # the crew's voices
        self._path: Any = None
        self._chatter: list[str] = []  # other flights' pilots holding a voice, oldest first (CHATTER_KEPT of them)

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

    def release(self, key: str) -> None:
        """``key`` no longer has their voice (the copilot's chosen anew): free for the next, and unlocked."""
        voice = self.given.pop(key, None)
        self.roles.pop(key, None)
        if voice is None:
            return
        if self.taken.get(voice) == key:
            self.taken.pop(voice)
        self.locks.discard(_bare(voice))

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

    def crews(self, voice: str) -> bool:
        """``voice`` is (or has in it) one of the crew's."""
        bare = _bare(voice)
        return any(alike(bare, locked) for locked in self.locks)

    def _speaking(self, voice: str, pilots: bool = False) -> bool:
        """Someone not just another flight's pilot (``pilots``: or one of them too) already speaks with a voice like
        ``voice``."""
        bare = _bare(voice)
        return any((pilots or self.roles.get(who) != "chatter") and alike(bare, _bare(v)) for v, who in self.taken.items())

    def _likeness(self, voice: str) -> float:
        """How like ``voice`` is to the voices speaking: a controller's counts most, then the other flights' pilots, the
        last heard most (the share of a voice they have in common, 0 to 1 each)."""
        mine = dict(parts(_bare(voice)))
        controllers = [v for v, who in self.taken.items() if self.roles.get(who) != "chatter"]
        score = 3.0 * max((_overlap(mine, v) for v in controllers), default=0.0)
        recent = [self.given[k] for k in self._chatter if k in self.given]
        for age, v in enumerate(reversed(recent)):
            score += _overlap(mine, v) * (1.0 - age / (len(recent) + 1))
        return score

    def _chatter_heard(self, key: str) -> None:
        """Another flight's pilot given a voice: the ones heard longest ago give theirs back (they've gone on), so the
        pool isn't used up. Over a long flight every voice had gone to a pilot met once, and Helsinki's tower had three
        pilots in a row with one voice and its blends ("hearing multiple of the same voices, it's rough")."""
        if key in self._chatter:
            self._chatter.remove(key)
        self._chatter.append(key)
        while len(self._chatter) > CHATTER_KEPT:
            old = self._chatter.pop(0)
            if self.roles.get(old) == "chatter":
                voice = self.given.pop(old, None)
                self.roles.pop(old, None)
                if voice is not None and self.taken.get(voice) == old:
                    self.taken.pop(voice)

    def cast(self, persona: Persona, pool: list[str], first: int | None = None) -> str:
        """``persona``'s voice from ``pool``; its first choice by its name among the first ``first`` (all: None)."""
        if persona.key in self.given:
            held = self.given[persona.key]
            if not (persona.crew and persona.pick is not None and pool and held != pool[persona.pick % (first or len(pool))]):
                if persona.role == "chatter":
                    self._chatter_heard(persona.key)  # (heard again: one of the last few still)
                return held
            self.release(persona.key)  # the copilot's voice was chosen anew
        if not pool:
            raise ValueError("no voices to cast from")
        if not persona.crew:  # never the crew's: the copilot's own voice from a controller was one person twice
            pool = [v for v in pool if not self.crews(v)] or [v for v in pool if _bare(v) not in self.locks] or pool
            first = None
        span = min(first or len(pool), len(pool))
        start = persona.pick % span if persona.pick is not None else _hash(persona.key) % span
        had = self.before.get(persona.key) if persona.role != "chatter" else None
        again = persona.pick is None and had in pool and self.roles.get(self.taken.get(had, ""), "chatter") == "chatter"
        if again:
            start = pool.index(had)  # theirs last time, nobody else's now but another flight's pilot
        voice = pool[start]
        if persona.pick is None and not again:  # the pilot's own pick stands (a controller never has it: ``locks``)
            order = [pool[(start + i) % len(pool)] for i in range(len(pool))]
            free = [v for v in order if v not in self.taken]
            if not free and not persona.crew and persona.role != "chatter":
                # Every one of the region's voices taken: a new blend of them for this controller, the least like
                # everyone on the air (Spain's men are two Kokoro voices: Barajas Tower and Madrid Departure were one
                # man, "can't this program create blends for the voices?")
                free = [v for v in _new_blends(pool) if v not in self.taken and not self.crews(v)]
            if free:
                # The one least like the controllers', then least like the pilots' heard last: a region's pool is
                # blends of a few voices (Finland's 24 of nine), so nothing is unlike everyone on the air
                voice = min(free, key=lambda v: (self._likeness(v), free.index(v)))
            else:
                voice = next((v for v in order if self.roles.get(self.taken[v]) == "chatter"), voice)
            # (None free: shared with another flight's pilot, then with a controller, never with the crew: the purser
            # and Zurich Ground were one voice; Roma Radar and the pilot of KNE 660 too)
        self.given[persona.key] = voice
        self.roles[persona.key] = persona.role
        if persona.role != "chatter" and self.roles.get(self.taken.get(voice, "")) == "chatter":
            self.taken[voice] = persona.key  # it's this one's now: the next controller doesn't take it too
        self.taken.setdefault(voice, persona.key)
        if persona.crew:
            self.locks.add(_bare(voice))
        if persona.role == "chatter":
            self._chatter_heard(persona.key)
        self._keep(persona, voice)
        return voice

    def reserve(self, persona: Persona, pool: list[str], first: int | None = None) -> str:
        """The copilot's voice first, before any controller can take it."""
        return self.cast(persona, pool, first)


BLEND_SHARES = (75, 60)  # the shares (percent of the first) a new blend of a region's voices is made at


def _new_blends(pool: list[str]) -> list[str]:
    """Blends of the voices a pool is made of that aren't in it: one of its leading voices (the region's accent) the
    larger part, with each other voice in the pool, at each of ``BLEND_SHARES``. (Two voices Whisper hears well through
    the radio make one it hears well too.)"""
    prefix = "kokoro:" if pool and pool[0].startswith("kokoro:") else ""
    names: list[str] = []
    leading: list[str] = []
    for voice in pool:
        made = parts(_bare(voice))
        if made[0][0] not in leading:
            leading.append(made[0][0])
        for name, _ in made:
            if name not in names:
                names.append(name)
    have = {_bare(v) for v in pool}
    out = []
    for share in BLEND_SHARES:
        for a in leading:
            for b in names:
                blend = f"{a}+{b}" if share == 60 else f"{a}+{b}@{share}"
                if a != b and blend not in have:
                    out.append(prefix + blend)
    return out


def _overlap(mine: dict[str, float], voice: str) -> float:
    return sum(min(share, mine.get(name, 0.0)) for name, share in parts(_bare(voice)))


def _bare(voice: str) -> str:
    """A voice as the voice library names it ("kokoro:ff_siwis" is ff_siwis)."""
    return voice.removeprefix("kokoro:")
