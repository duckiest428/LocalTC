"""Grow each region's ATC voice pool (``tts/library.py`` MORE): blends of Kokoro's voices, picked farthest first from
the voices already there (by style vector), each kept only if Whisper (base.en, through the radio) hears it as well as
the pool's own voices. Writes grown.json and grow_log.txt to the folder given (docs/voices.md, "Who has which voice").

    PYTHONPATH=src .venv/Scripts/python tools/voice_pools.py OUT_DIR [POOL ...]

Needs the voice library downloaded and Whisper base.en. Takes about an hour on a 6-core CPU."""
import itertools
import json
import sys
from pathlib import Path

import numpy as np

from localtc.dsp.radio import radio_effect, resample  # noqa: E402
from localtc.stt.whisper import WhisperTranscriber  # noqa: E402
from localtc.tts import library  # noqa: E402
from localtc.tts.accents import ACCENTS, accented  # noqa: E402
from localtc.tts.aviation import speakable  # noqa: E402
from localtc.tts.kokoro import KokoroVoices  # noqa: E402
from localtc.ttsbench import word_error  # noqa: E402
from localtc.tts.voices import default_voices_dir  # noqa: E402

OUT = Path(sys.argv[1])
ONLY = set(sys.argv[2:])
VOICES = default_voices_dir()
LINES = [
    "{cs}, descend flight level one two zero, expect ILS runway two seven.",
    "{cs}, turn left heading two six zero, reduce speed one eight zero knots.",
    "{cs}, contact tower one one eight decimal one, goodbye.",
]
CALLSIGN = "Delta two three four"
DMIN = 0.75  # the least style distance between two voices of a pool

US_M = ["am_fenrir", "am_puck", "am_michael", "am_echo", "am_eric", "am_liam", "am_onyx"]
US_F = ["af_heart", "af_bella", "af_aoede", "af_kore", "af_sarah", "af_nova", "af_alloy", "af_sky", "af_jessica", "af_river"]
GB_M = ["bm_george", "bm_fable", "bm_lewis", "bm_daniel"]
GB_F = ["bf_emma", "bf_isabella", "bf_alice", "bf_lily"]
ROM_M = ["em_alex", "em_santa", "pm_alex", "pm_santa", "im_nicola"]
ROM_F = ["ef_dora", "pf_dora", "if_sara", "ff_siwis"]
ZH_M = ["zm_yunjian", "zm_yunyang", "zm_yunxi", "zm_yunxia"]
ZH_F = ["zf_xiaoxiao", "zf_xiaoni", "zf_xiaobei", "zf_xiaoyi"]
JA_M = ["jm_kumo"]
JA_F = ["jf_gongitsune", "jf_nezumi", "jf_tebukuro", "jf_alpha"]
HI_M = ["hm_omega", "hm_psi"]
HI_F = ["hf_alpha", "hf_beta"]

# pool: (the accents it speaks, the accent tried, sizes {F, M}, dominant voices, second voices) per sex
POOLS = {
    # (Each blend's main voice one of Kokoro's better ones, graded C- and up: the weaker ones only add to it. Picked by
    # distance alone, they came first, being the least like the good ones.)
    "US": (("us", "ca"), "us", {"F": 16, "M": 28},
           {"F": (["af_heart", "af_bella", "af_aoede", "af_kore", "af_sarah", "af_nova", "af_alloy", "af_sky"], US_F),
            "M": (["am_fenrir", "am_puck", "am_michael"],
                  ["am_fenrir", "am_puck", "am_michael", "am_echo", "am_eric", "am_liam", "am_onyx", "bm_lewis", "bm_daniel"])}),
    "GB": (("gb", "ie", "au", "za"), "gb", {"F": 12, "M": 18},
           {"F": (["bf_emma", "bf_isabella"], GB_F + ["af_heart", "af_kore", "af_sarah", "af_aoede", "af_bella", "af_nova"]),
            "M": (["bm_george", "bm_fable", "bm_lewis"], GB_M + ["am_fenrir", "am_puck", "am_echo", "am_onyx", "am_michael"])}),
    "EUROPE": (("de", "nl", "nordic", "fi", "ru", "cee", "gr", "il"), "de", {"F": 14, "M": 24},
               {"F": (ROM_F + GB_F[:2], ROM_F + GB_F), "M": (ROM_M + ["bm_george", "bm_fable", "bm_lewis"], ROM_M + GB_M)}),
    "latam": (("latam",), "latam", {"F": 10, "M": 16},
              {"F": (["ef_dora", "pf_dora", "if_sara"], ROM_F + ["af_kore", "af_heart", "bf_isabella"]),
               "M": (["em_alex", "em_santa", "pm_alex", "pm_santa", "im_nicola"], ROM_M + ["am_echo", "am_fenrir", "bm_lewis", "am_puck"])}),
    "CHINESE": (("zh", "sg"), "zh", {"F": 10, "M": 14},
                {"F": (ZH_F, ["af_kore", "bf_emma", "af_heart", "bf_isabella", "af_aoede"] + ZH_F),
                 "M": (ZH_M, ZH_M + ["am_fenrir", "bm_george", "am_echo"])}),
    "MIDDLE_EAST": (("tr", "me", "fa"), "me", {"F": 10, "M": 16},
                    {"F": (["ef_dora", "if_sara", "pf_dora"], ROM_F + GB_F[:2]),
                     "M": (["em_alex", "im_nicola", "em_santa", "pm_alex", "bm_lewis", "bm_george"], ROM_M + GB_M + ["am_onyx"])}),
    "SOUTH_ASIAN": (("in",), "in", {"F": 8, "M": 12},
                    {"F": (HI_F, HI_F + ["bf_emma", "bf_isabella", "af_kore"]),
                     "M": (HI_M, HI_M + ["bm_george", "bm_lewis", "am_echo", "am_onyx"])}),
    "fr": (("fr",), "fr", {"F": 8, "M": 12},
           {"F": (["ff_siwis"], ["bf_isabella", "if_sara", "bf_emma", "ef_dora", "bf_alice"]),
            "M": (["em_alex", "pm_alex", "im_nicola"], ROM_M + ["bm_george", "bm_lewis", "bm_fable"])}),
    "SOUTHEAST_ASIAN": (("ph", "sea", "th", "id"), "sea", {"F": 8, "M": 12},
                        {"F": (HI_F + ZH_F[:2], HI_F + ZH_F + ["bf_emma"]),
                         "M": (ZH_M[:2] + HI_M, ZH_M + HI_M + ["em_alex"])}),
    "br": (("br",), "br", {"F": 7, "M": 10},
           {"F": (["pf_dora"], ["ef_dora", "if_sara", "af_kore", "af_heart"]),
            "M": (["pm_alex", "pm_santa"], ["em_alex", "em_santa", "im_nicola", "am_echo", "am_fenrir"])}),
    "pt": (("pt",), "pt", {"F": 5, "M": 6},
           {"F": (["pf_dora"], ["ef_dora", "if_sara", "bf_isabella"]),
            "M": (["pm_alex", "pm_santa"], ["em_alex", "im_nicola", "bm_lewis"])}),
    "es": (("es",), "es", {"F": 6, "M": 8},
           {"F": (["ef_dora"], ["if_sara", "pf_dora", "ff_siwis", "bf_isabella"]),
            "M": (["em_alex", "em_santa"], ["im_nicola", "pm_alex", "pm_santa", "bm_lewis"])}),
    "it": (("it",), "it", {"F": 6, "M": 8},
           {"F": (["if_sara"], ["ef_dora", "ff_siwis", "pf_dora", "bf_emma"]),
            "M": (["im_nicola"], ["em_alex", "pm_alex", "em_santa", "bm_george"])}),
    "JAPANESE": (("ja",), "ja", {"F": 6, "M": 8},
                 {"F": (JA_F, JA_F + ["bf_emma", "af_heart"]), "M": (JA_M, ZH_M + ["bm_george", "am_echo"])}),
    "EAST_ASIAN": (("ko",), "ko", {"F": 5, "M": 6},
                   {"F": (["zf_xiaoni", "jf_nezumi", "zf_xiaoxiao"], ZH_F + JA_F + ["bf_emma", "af_kore"]),
                    "M": (["jm_kumo", "zm_yunyang", "zm_yunjian"], ["jm_kumo"] + ZH_M)}),
    "AFRICAN": (("eaf", "waf"), "eaf", {"F": 6, "M": 8},
                {"F": (["af_kore", "af_aoede", "bf_alice"], HI_F + ["pf_dora", "ef_dora"]),
                 "M": (["am_onyx", "am_echo", "bm_lewis"], HI_M + ["pm_alex", "em_alex"])}),
    "carib": (("carib",), "carib", {"F": 6, "M": 8},
              {"F": (["ef_dora", "pf_dora"], ["af_kore", "af_heart", "af_bella", "pf_dora", "ef_dora"]),
               "M": (["em_alex", "em_santa", "pm_santa"], ["am_michael", "am_eric", "am_puck", "am_onyx", "pm_santa", "em_alex"])}),
}

V = np.load(VOICES / "kokoro" / "voices-v1.0.bin")


def style(spec: str) -> np.ndarray:
    return sum(w * V[name].astype(np.float32) for name, w in library.parts(spec))


def vec(spec: str) -> np.ndarray:
    return style(spec)[20:160].reshape(140, -1)


def dist(a: str, b: str) -> float:
    return float(np.linalg.norm(vec(a) - vec(b), axis=1).mean())


def candidates(dominant, second):
    out = list(dominant)
    for a, b in itertools.product(dominant, second):
        if a != b:
            out += [f"{a}+{b}", f"{a}+{b}@75"]
    return out


k = KokoroVoices(VOICES)
k.load()
whisper = WhisperTranscriber("base.en", device="cpu", compute_type="int8")
whisper.warm_up()
heard_cache: dict = {}


def wer(spec: str, accent_id: str) -> float:
    key = (spec, accent_id)
    if key in heard_cache:
        return heard_cache[key]
    accent = ACCENTS[accent_id]
    lang = "en-gb" if accent.english == "gb" else "en-us"
    errors = []
    for i, line in enumerate(LINES):
        text = speakable(line.format(cs=CALLSIGN))
        phon = accented(k.engine.tokenizer.phonemize(text, lang), accent)
        audio, rate = k.engine.create(phon, style(spec), speed=1.15, is_phonemes=True)
        radio = radio_effect(np.asarray(audio, np.float32), rate, static=0.35, seed=i)
        heard = whisper.transcribe(resample(radio, rate, 16000)).text
        errors.append(word_error(text, heard))
    heard_cache[key] = float(np.mean(errors))
    return heard_cache[key]


result: dict = json.loads((OUT / "grown.json").read_text(encoding="utf-8")) if (OUT / "grown.json").exists() else {}
log = open(OUT / "grow_log.txt", "a", encoding="utf-8")
for pool, (accent_ids, tried, sizes, families) in POOLS.items():
    if ONLY and pool not in ONLY:
        continue
    result[pool] = {"accents": accent_ids}
    for sex in ("F", "M"):
        have = list(library.VOICES[accent_ids[0]][sex])
        base = float(np.mean([wer(v, tried) for v in have]))
        limit = max(0.2, base + 0.08)
        dominant, second = families[sex]
        cands = [c for c in candidates(dominant, second) if c not in have and "af_nicole" not in c]
        added, rejected = [], []
        while len(have) + len(added) < sizes[sex] and cands:
            chosen = have + added
            scored = sorted(cands, key=lambda c: -min(dist(c, x) for x in chosen))
            best = scored[0]
            far = min(dist(best, x) for x in chosen)
            if far < DMIN:
                break
            cands.remove(best)
            w = wer(best, tried)
            if w <= limit:
                added.append(best)
                print(f"{pool} {sex}: + {best} (distance {far:.2f}, WER {w:.2f}; pool's {base:.2f})", file=log, flush=True)
            else:
                rejected.append(best)
                print(f"{pool} {sex}: - {best} (distance {far:.2f}, WER {w:.2f} over {limit:.2f})", file=log, flush=True)
        result[pool][sex] = {"have": have, "added": added, "base_wer": base, "rejected": rejected}
        print(f"{pool} {sex}: {len(have)} + {len(added)} (pool WER {base:.2f})", flush=True)
    (OUT / "grown.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
