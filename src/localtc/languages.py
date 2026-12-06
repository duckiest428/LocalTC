"""The languages LocalTC's window comes in, and the copilot can talk with you in.

The window's words are translated from English (``ui/static/i18n/<code>.json``, made with ``tools/i18n.py``). ATC
always speaks aviation English, as it does on the real radio, and so do the copilot's callouts, its checklists and its
radio calls: what the copilot says to you in conversation is in your language (``[crew] language``), heard with a
speech-to-text model that knows it and spoken by a voice of that language. ATC answers in it too where the pilot
chooses (``[atc] language``), and the cabin crew and the ramp speak it.

Each language has its own voices, a woman's and a man's, best first (``women``, ``men``): the copilot speaks with the
first of its sex, and the controllers, the cabin crew and the ramp are cast from the rest (``tts.providers``), so no two
of them share a voice while another is free. A voice is ``"kokoro:<voice>"`` (the voice library reading the
language) or a Piper voice native to it (rhasspy/piper-voices: ``"<voice>"``, ``"<voice>#<speaker>"`` for one of a
voice's speakers), downloaded together once as the language's voice pack (Settings, or when one is first
needed). Every voice here was chosen by Whisper small reading it back through the radio (the words it got, and how
sure it was of the language) and by its pitch (a woman's voice is a woman's). Mandarin has only huayan of Piper's:
its other Mandarin voices need a Chinese pronunciation model (g2pW, with PyTorch's tokenizers) far bigger than the
voice.
"""

from dataclasses import dataclass

KOKORO = "kokoro:"
# A Piper voice's download, in MB: by its quality, and the few that differ.
QUALITY_MB = {"x_low": 26, "low": 60, "medium": 60, "high": 108}
VOICE_MB = {"es_MX-claude-high": 60, "de_DE-mls-medium": 73, "fr_FR-mls-medium": 73, "nl_NL-mls-medium": 73,
            "es_ES-sharvard-medium": 73, "fr_FR-upmc-medium": 73}


def piper_voice(spec: str) -> tuple[str, int | None]:
    """A Piper voice's file and speaker ("es_ES-sharvard-medium#1" -> ("es_ES-sharvard-medium", 1))."""
    name, _, speaker = spec.partition("#")
    return name, int(speaker) if speaker else None


def voice_mb(name: str) -> int:
    return VOICE_MB.get(name, QUALITY_MB.get(name.rsplit("-", 1)[-1], 60))


@dataclass(frozen=True)
class Language:
    code: str  # ISO 639-1, as Whisper takes it ("de")
    native: str  # its own name ("Deutsch")
    english: str  # its English name, for the copilot's language model ("German")
    locale: str = ""  # its region ("de-DE")
    espeak: str = ""  # espeak's name for it, for the voice library reading it ("fr-fr")
    women: tuple[str, ...] = ()  # its voices, best first: "kokoro:<voice>" or a Piper "<voice>[#speaker]"
    men: tuple[str, ...] = ()
    sample: str = ""  # what the copilot says in it for a preview

    def pool(self, sex: str) -> tuple[str, ...]:
        """Its voices of ``sex`` ("F"/"M"), best first (none of that sex: the other's)."""
        return (self.women if sex == "F" else self.men) or self.men or self.women

    def piper_pool(self, sex: str) -> tuple[str, ...]:
        """Its Piper voices of ``sex``, best first (none of that sex: the other's): who stands in for the voice
        library's when it can't speak."""
        own = tuple(v for v in (self.women if sex == "F" else self.men) if not v.startswith(KOKORO))
        return own or tuple(v for v in (*self.men, *self.women) if not v.startswith(KOKORO))

    @property
    def voices(self) -> tuple[str, ...]:
        """The pack's Piper voice files (each once), the copilot's first."""
        first = [s[0] for s in (self.piper_pool("F"), self.piper_pool("M")) if s]
        return tuple(dict.fromkeys(piper_voice(v)[0] for v in (*first, *self.women, *self.men)
                                   if not v.startswith(KOKORO)))

    @property
    def kokoro(self) -> bool:
        """The voice library speaks it (some of its voices are Kokoro's)."""
        return any(v.startswith(KOKORO) for v in (*self.women, *self.men))

    @property
    def size_mb(self) -> int:
        return sum(voice_mb(v) for v in self.voices)

    def voice_for(self, sex: str) -> tuple[str, int | None]:
        """The pack's first Piper voice of ``sex``, and its speaker (None: a voice of one)."""
        return piper_voice(self.piper_pool(sex)[0])


LANGUAGES: dict[str, Language] = {lang.code: lang for lang in (
    Language("en", "English", "English", "en-US"),
    # (Whisper small's error per word through the radio, and the voices left out, in docs/voices.md.)
    Language("de", "Deutsch", "German", "de-DE", "de",
             ("de_DE-kerstin-medium", "kokoro:ff_siwis+if_sara", "kokoro:if_sara"),
             ("de_DE-thorsten-medium", "de_DE-pavoque-low", "de_DE-karlsson-low"),
             "Hallo, ich bin heute dein Copilot. Sag mir Bescheid, wenn du bereit bist."),
    Language("fr", "Français", "French", "fr-FR", "fr-fr",
             ("kokoro:ff_siwis", "fr_FR-upmc-medium#0"),
             ("fr_FR-tom-medium", "fr_FR-upmc-medium#1", "fr_FR-gilles-low", "kokoro:em_alex"),
             "Bonjour, je suis ton copilote aujourd'hui. Dis-moi quand tu es prêt."),
    Language("es", "Español", "Spanish", "es-ES", "es",
             ("kokoro:ef_dora", "es_MX-claude-high", "kokoro:pf_dora", "es_ES-sharvard-medium#1"),
             ("kokoro:em_alex", "kokoro:em_santa", "es_ES-sharvard-medium#0"),
             "Hola, hoy soy tu copiloto. Avísame cuando estés listo."),
    Language("it", "Italiano", "Italian", "it-IT", "it",
             ("kokoro:if_sara", "it_IT-serena-medium", "it_IT-paola-medium"),
             ("kokoro:im_nicola", "kokoro:em_alex", "it_IT-riccardo-x_low"),
             "Ciao, oggi sono il tuo copilota. Dimmi quando sei pronto."),
    Language("pt", "Português", "Portuguese", "pt-PT", "pt",
             ("kokoro:pf_dora", "kokoro:ef_dora"),
             ("pt_BR-cadu-medium", "kokoro:pm_alex", "pt_BR-faber-medium", "kokoro:pm_santa"),
             "Olá, hoje sou o teu copiloto. Diz-me quando estiveres pronto."),
    Language("nl", "Nederlands", "Dutch", "nl-NL", "nl",
             ("nl_BE-nathalie-medium",),
             ("nl_NL-pim-medium", "nl_NL-ronnie-medium", "nl_BE-flemishguy-medium"),
             "Hallo, ik ben vandaag je copiloot. Laat me weten wanneer je klaar bent."),
    Language("pl", "Polski", "Polish", "pl-PL", "pl",
             ("pl_PL-gosia-medium", "kokoro:ef_dora"),
             ("pl_PL-mc_speech-medium", "pl_PL-darkman-medium", "kokoro:em_alex"),
             "Cześć, jestem dziś twoim drugim pilotem. Daj znać, kiedy będziesz gotowy."),
    Language("sv", "Svenska", "Swedish", "sv-SE", "sv",
             ("sv_SE-lisa-medium", "sv_SE-alma-medium"), ("sv_SE-nst-medium",),
             "Hej, jag är din andrepilot i dag. Säg till när du är redo."),
    Language("ru", "Русский", "Russian", "ru-RU", "ru",
             ("ru_RU-irina-medium",), ("ru_RU-ruslan-medium", "ru_RU-denis-medium"),
             "Привет, сегодня я твой второй пилот. Скажи, когда будешь готов."),
    Language("zh", "中文 (普通话)", "Mandarin Chinese (Simplified)", "zh-CN", "cmn",
             ("zh_CN-huayan-medium",), ("kokoro:zm_yunjian", "kokoro:zm_yunxi"),
             "你好，今天我是你的副驾驶。准备好了就告诉我。"),
)}


def language(code: str) -> Language | None:
    """The language ``code`` names (None for English or one LocalTC hasn't): what the copilot talks in."""
    lang = LANGUAGES.get((code or "").split("-")[0].lower())
    return None if lang is None or lang.code == "en" else lang


_LATIN = {"a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х", "i": "и", "j": "дж",
          "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т",
          "u": "у", "v": "в", "w": "в", "x": "кс", "y": "й", "z": "з"}
_PAIRS = {"sh": "ш", "ch": "ч", "zh": "ж", "kh": "х", "ts": "ц", "ya": "я", "yu": "ю", "yo": "ё", "ye": "е",
          "oo": "у", "ee": "и"}


def cyrillic(word: str) -> str:
    """A Latin name as a Russian voice reads it (the radio's Russian: atc_core/phraseology/tongues/ru.py) ("Aeroflot" -> "аерофлот", "Sheremetyevo" -> "шереметиево")."""
    out, i, low = [], 0, word.lower()
    while i < len(low):
        pair = low[i:i + 2]
        if pair in _PAIRS:
            out.append(_PAIRS[pair])
            i += 2
            continue
        out.append(_LATIN.get(low[i], low[i]))
        i += 1
    return "".join(out)


def radio_language(cfg) -> str:
    """The language ATC answers in when the pilot calls in it (``[atc] language``): "auto" the language the pilot
    picked for LocalTC (the window's), else the copilot's; "" when it's English only."""
    choice = (getattr(cfg.atc, "language", "") or "").lower()
    if choice in ("", "en", "off", "english"):
        return ""
    if choice == "auto":
        for code in (cfg.ui.language, cfg.crew.language):
            if (lang := language(code)) is not None:
                return lang.code
        return ""
    lang = language(choice)
    return lang.code if lang is not None else ""


def listing() -> list[dict[str, str]]:
    """For the window: each language's code and names."""
    return [{"code": lang.code, "native": lang.native, "english": lang.english} for lang in LANGUAGES.values()]
