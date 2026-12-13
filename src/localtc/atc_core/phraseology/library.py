"""Loads, validates and renders the TOML phraseology templates."""

import random
import re
import string
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import msgspec

from localtc.atc_core.phraseology import speech, tongues
from localtc.atc_core.phraseology.slots import SLOT_DEFAULTS, SLOTS
from localtc.atc_core.readback.extract import ELEMENTS
from localtc.atc_core.values import Approach, Phrase


class ReadbackSpec(msgspec.Struct, kw_only=True, forbid_unknown_fields=True):
    required: list[str] = []
    optional: list[str] = []


class Template(msgspec.Struct, kw_only=True, forbid_unknown_fields=True):
    id: str
    controller: str  # clearance, ground, tower, departure, center, approach, or "any"
    text: list[str]
    readback: ReadbackSpec = msgspec.field(default_factory=ReadbackSpec)
    pilot_readback: str = ""  # an ideal pilot readback; used by tests and scripted pilots
    ack: Literal["none", "readback_correct"] = "none"


class TemplateFile(msgspec.Struct, kw_only=True, forbid_unknown_fields=True):
    template: list[Template] = []
    fragments: dict[str, str] = {}


class Rewording(msgspec.Struct, kw_only=True, forbid_unknown_fields=True):
    id: str
    text: list[str] = []  # the wordings, in place of the template's
    more: list[str] = []  # more wordings, after the template's (or ``text``'s): a dialect's own ways of saying it
    pilot_readback: str = ""


class OverlayFile(msgspec.Struct, kw_only=True, forbid_unknown_fields=True):
    template: list[Rewording] = []
    fragments: dict[str, str] = {}


class TemplateError(ValueError):
    pass


@dataclass(frozen=True)
class Rendered:
    instruction_id: str
    controller: str
    text: str
    spoken: str
    expected: dict[str, Any] = field(default_factory=dict)  # readback element -> value
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    ack: str = "none"


_formatter = string.Formatter()


def slot_names(text: str) -> list[str]:
    return [name for _, name, _, _ in _formatter.parse(text) if name]


class TemplateLibrary:
    def __init__(self, templates: dict[str, Template], fragments: dict[str, str], style: str = "faa",
                 language: str = "", untranslated: frozenset[str] = frozenset()) -> None:
        self.templates = templates
        self.fragments = fragments
        self.style = style
        self.language = language  # "" English; else the language every template here is worded in ("fr")
        self.untranslated = untranslated  # template ids (and "fragment:<key>") still in English in that language
        self.validate()

    @classmethod
    def load(cls, *extra_dirs: str | Path, style: str = "faa", language: str = "",
             dialect: str = "") -> "TemplateLibrary":
        """Built-in templates plus any ``*.toml`` in ``extra_dirs`` (later files override ids).

        ``style="icao"`` lays ``templates/icao/*.toml`` over the FAA templates: the same ids, reworded. An
        ICAO template may change ``text`` and ``pilot_readback`` only; what must be read back is the same
        in both, so the engine and the readback checks don't depend on the style.

        ``language`` ("fr"): ``templates/lang/<language>.toml`` laid over them the same way, every template in that
        language (each one rendered in it, its numbers and names as it says them: ``tongues``).

        ``dialect`` ("uk"): ``templates/dialect/<dialect>.toml`` after the ICAO layer, a country's English: its own
        wordings in place of the style's or (``more``) beside them. Never with a ``language``, which words them all."""
        files: list[tuple[str, bytes]] = []
        package = resources.files("localtc.atc_core.phraseology") / "templates"
        for entry in sorted(package.iterdir(), key=lambda e: e.name):
            if entry.name.endswith(".toml"):
                files.append((entry.name, entry.read_bytes()))
        overlay: list[tuple[str, bytes]] = []
        if style == "icao":
            for entry in sorted((package / "icao").iterdir(), key=lambda e: e.name):
                if entry.name.endswith(".toml"):
                    overlay.append((f"icao/{entry.name}", entry.read_bytes()))
        language = language if tongues.tongue(language) is not None else ""
        if dialect and not language and (entry := package / "dialect" / f"{dialect}.toml").is_file():
            overlay.append((f"dialect/{dialect}.toml", entry.read_bytes()))
        if language:
            entry = package / "lang" / f"{language}.toml"
            overlay.append((f"lang/{language}.toml", entry.read_bytes()))
        for directory in extra_dirs:
            for path in sorted(Path(directory).glob("*.toml")):
                files.append((str(path), path.read_bytes()))
        templates: dict[str, Template] = {}
        fragments: dict[str, str] = {}
        reworded: set[str] = set()
        for name, data in files:
            try:
                parsed = msgspec.convert(tomllib.loads(data.decode()), TemplateFile)
            except (tomllib.TOMLDecodeError, msgspec.ValidationError) as exc:
                raise TemplateError(f"{name}: {exc}") from exc
            for template in parsed.template:
                templates[template.id] = template
            fragments.update(parsed.fragments)
        for name, data in overlay:
            try:
                parsed = msgspec.convert(tomllib.loads(data.decode()), OverlayFile)
            except (tomllib.TOMLDecodeError, msgspec.ValidationError) as exc:
                raise TemplateError(f"{name}: {exc}") from exc
            for change in parsed.template:
                if change.id not in templates:
                    raise TemplateError(f"{name}: {change.id} rewords a template that doesn't exist")
                base = templates[change.id]
                templates[change.id] = msgspec.structs.replace(
                    base, text=[*(change.text or base.text), *change.more],
                    pilot_readback=change.pilot_readback or base.pilot_readback)
                if name.startswith("lang/") and change.text:
                    reworded.add(change.id)
            fragments.update(parsed.fragments)
            if name.startswith("lang/"):
                reworded |= {f"fragment:{key}" for key in parsed.fragments}
        untranslated = frozenset({*(t for t in templates if t not in reworded),
                                  *(f"fragment:{k}" for k in fragments if f"fragment:{k}" not in reworded)}) \
            if language else frozenset()
        return cls(templates, fragments, style=style, language=language, untranslated=untranslated)

    def validate(self) -> None:
        problems = []
        for template in self.templates.values():
            texts = [*template.text, template.pilot_readback]
            if not template.text:
                problems.append(f"{template.id}: no text")
            for text in texts:
                for name in slot_names(text):
                    if name not in SLOTS and name != "callsign_short":
                        problems.append(f"{template.id}: unknown slot {{{name}}}")
            for element in (*template.readback.required, *template.readback.optional):
                if element not in ELEMENTS:
                    problems.append(f"{template.id}: no readback extractor for {element!r}")
            if (template.readback.required or template.readback.optional) and not template.pilot_readback:
                problems.append(f"{template.id}: expects a readback but has no pilot_readback example")
        for key, text in self.fragments.items():
            for name in slot_names(text):
                if name not in SLOTS:
                    problems.append(f"fragment {key}: unknown slot {{{name}}}")
        if problems:
            raise TemplateError("invalid templates:\n  " + "\n  ".join(problems))

    def get(self, instruction_id: str) -> Template:
        try:
            return self.templates[instruction_id]
        except KeyError:
            raise TemplateError(f"no template {instruction_id!r}") from None

    def render(
        self,
        instruction_id: str,
        slots: dict[str, Any],
        *,
        rng: random.Random | None = None,
        controller: str | None = None,
        choose: Callable[[int], int] | None = None,
    ) -> Rendered:
        """``choose(n)`` picks one of a template's ``n`` wordings (a controller's habit); else ``rng`` does, else
        the first."""
        with tongues.speaking(self.language or "en"):
            return self._render(instruction_id, slots, rng=rng, controller=controller, choose=choose)

    def _render(self, instruction_id: str, slots: dict[str, Any], *, rng: random.Random | None,
                controller: str | None, choose: Callable[[int], int] | None) -> Rendered:
        template = self.get(instruction_id)
        if len(template.text) == 1:
            text = template.text[0]
        elif choose is not None:
            text = template.text[choose(len(template.text)) % len(template.text)]
        else:
            text = template.text[0] if rng is None else rng.choice(template.text)
        display, spoken = self.fill(text, slots, context=instruction_id)
        elements = (*template.readback.required, *template.readback.optional)
        return Rendered(
            instruction_id=template.id,
            controller=controller or template.controller,
            text=display,
            spoken=spoken,
            expected={e: slots[e] for e in elements if e in slots} | {e: True for e in elements if e not in slots},
            required=tuple(template.readback.required),
            optional=tuple(template.readback.optional),
            ack=template.ack,
        )

    def fragment(self, key: str, slots: dict[str, Any]) -> Phrase:
        if key not in self.fragments:
            raise TemplateError(f"no fragment {key!r}")
        with tongues.speaking(self.language or "en"):
            return Phrase(*self.fill(self.fragments[key], slots, context=f"fragment {key}"))

    def say(self, key: str, **slots: Any) -> Phrase:
        """A fragment by name, its slots given as keywords: ``say("traffic_landing", what=...)``."""
        return self.fragment(key, slots)

    def pilot_readback(self, instruction_id: str, slots: dict[str, Any]) -> str:
        """The template's ideal readback, in spoken words (as a speech recognizer would hear it)."""
        with tongues.speaking(self.language or "en"):
            return self.fill(self.get(instruction_id).pilot_readback, slots, context=instruction_id)[1]

    def pilot_readback_written(self, instruction_id: str, slots: dict[str, Any]) -> str:
        """The template's ideal readback as it's written (figures: as speech-to-text writes it)."""
        with tongues.speaking(self.language or "en"):
            return self.fill(self.get(instruction_id).pilot_readback, slots, context=instruction_id)[0]

    def worded(self, text: str, slots: dict[str, Any], *, context: str = "") -> tuple[str, str]:
        """``fill`` in this library's language."""
        with tongues.speaking(self.language or "en"):
            return self.fill(text, slots, context=context)

    @staticmethod
    def fill(text: str, slots: dict[str, Any], *, context: str = "") -> tuple[str, str]:
        display: dict[str, str] = {}
        spoken: dict[str, str] = {}
        for name in slot_names(text):
            if name == "callsign_short":
                slot_type, value = SLOTS["callsign"], slots.get("callsign")
                value = value.short if value is not None else None
            else:
                slot_type, value = SLOTS[name], slots.get(name, SLOT_DEFAULTS.get(name))
            if value is None:
                raise TemplateError(f"{context}: missing slot {{{name}}}")
            if slot_type.value_type is Phrase and isinstance(value, str):
                value = Phrase(value, value)  # (said as written: a plain "2" for "number 2 for clearance" failed the call)
            if not isinstance(value, slot_type.value_type):
                raise TemplateError(f"{context}: slot {{{name}}} expects {slot_type.value_type}, got {type(value).__name__}")
            display[name] = slot_type.display(value)
            spoken[name] = slot_type.spoken(value)
        shown, said = text.format_map(display), text.format_map(spoken)
        if (tg := tongues.current()) is not None:  # (the fixes below are English's)
            return shown, _spoken_sentence(said)
        approach = slots.get("approach")
        if "approach" in display and isinstance(approach, Approach) and approach.kind == "VISUAL" and not approach.charted:
            # "Cleared visual approach runway 34R", not "cleared VISUAL RWY 34R approach".
            shown = shown.replace(f"{display['approach']} approach", f"visual approach runway {approach.runway}")
            said = said.replace(f"{spoken['approach']} approach", f"visual approach {spoken['approach'][len('visual '):]}")
        if "approach" in display and isinstance(approach, Approach) and approach.circle_to \
                and f"cleared {display['approach']} approach" in shown:
            # "Cleared VOR runway 16 approach, circle west of the airport for a left downwind to runway 34" (4-8-6).
            circle_shown, circle_said = speech.circling(approach)
            shown = shown.replace(f"cleared {display['approach']} approach", f"cleared {display['approach']} approach, {circle_shown}")
            said = said.replace(f"cleared {spoken['approach']} approach", f"cleared {spoken['approach']} approach, {circle_said}")
        if "approach" in display and isinstance(approach, Approach) and " RWY " in display["approach"]:
            shown = shown.replace(display["approach"], display["approach"].replace(" RWY ", " runway "))  # as said
        # "Cleared to Harry Reid International Airport airport": a name that ends as a place already.
        shown, said = (DOUBLED_PLACE.sub(r"\1", x) for x in (shown, said))
        return shown, _spoken_sentence(said)


DOUBLED_PLACE = re.compile(r"\b(airport|field|airfield|airpark|aerodrome|airstrip)\s+airport\b", re.IGNORECASE)


def _spoken_sentence(text: str) -> str:
    return " ".join(text.replace("\n", " ").split())
