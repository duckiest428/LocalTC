"""The LocalTC voice library: who speaks for each accent (``accents.py``), a woman's voices and a man's, all Kokoro.

Kokoro's own voices of a language speak its accent: French, Spanish, Italian, Brazilian Portuguese, Hindi, Japanese
and Mandarin (a voice of the language speaking English is the most natural accent there is). Where Kokoro has none,
the nearest voices carry the accent's sounds: a blend of two ("a+b", 60 % a) is a voice of its own, and it gives the
regions more people than Kokoro has speakers. Every voice here was heard through the radio by Whisper
(``localtc tts accents``).

Someone talking in another language (the copilot in yours, ATC in it, the cabin crew) speaks it with the voices
``languages.py`` gives it: Kokoro's where Kokoro speaks it well (measured by Whisper small reading it back), else
that language's Piper voices.
"""

from localtc.tts.accents import Accent

# Kokoro's English (the pools before accents, kept for "" and the English-speaking world), best first by Kokoro's own
# grades (D and below left out, but for a blend). Never af_nicole: it whispers, and a pilot whispering on the radio
# sounded awful.
US = {"F": ("af_heart", "af_bella", "af_aoede", "af_kore", "af_sarah", "af_nova", "af_alloy", "af_heart+af_sarah",
            "af_bella+af_kore"),
      "M": ("am_michael", "am_fenrir", "am_puck", "am_michael+am_fenrir", "am_puck+am_michael", "am_fenrir+am_puck",
            "am_michael+am_echo", "am_fenrir+am_onyx", "am_puck+am_eric", "am_michael+am_liam")}
GB = {"F": ("bf_emma", "bf_isabella", "bf_emma+bf_isabella", "bf_isabella+bf_alice", "bf_emma+bf_lily"),
      "M": ("bm_george", "bm_fable", "bm_george+bm_fable", "bm_fable+bm_lewis", "bm_george+bm_daniel", "bm_lewis")}

# Continental Europe without a Kokoro voice of its own: its Romance voices and the British, blended.
# (Four men's voices were too few: at Zurich the purser, ground and two other crews all had em_alex+bm_george.)
EUROPE = {"F": ("ff_siwis+if_sara", "bf_isabella+ff_siwis", "if_sara+bf_emma", "ef_dora+bf_isabella", "bf_emma+ff_siwis",
                "if_sara+bf_alice", "ff_siwis+bf_lily"),
          "M": ("em_alex+bm_george", "bm_george+em_alex", "pm_alex+bm_george", "em_alex+bm_fable", "bm_lewis+em_alex",
                "im_nicola+bm_george", "em_alex+bm_daniel", "bm_daniel+pm_alex", "em_santa+bm_fable",
                "bm_fable+im_nicola", "pm_santa+bm_lewis")}
# Kokoro's Mandarin voices speak English with an accent of their own, its women's hard to follow through the radio
# alone (Whisper lost a third of the words, xiaoyi more): blended with an English voice they keep their timbre and come
# through (a fifth or less).
CHINESE = {"F": ("zf_xiaoxiao+af_kore", "zf_xiaoni+bf_emma", "zf_xiaobei+af_heart", "zf_xiaobei"),
           "M": ("zm_yunjian", "zm_yunjian+zm_yunyang", "zm_yunyang", "zm_yunxi")}
JAPANESE = {"F": ("jf_gongitsune+bf_emma", "jf_nezumi", "jf_gongitsune", "jf_nezumi+af_heart", "jf_tebukuro"),
            "M": ("jm_kumo", "jm_kumo+zm_yunjian", "jm_kumo+zm_yunyang")}
SOUTH_ASIAN = {"F": ("hf_alpha", "hf_beta", "hf_alpha+hf_beta"), "M": ("hm_omega", "hm_psi", "hm_omega+hm_psi")}
EAST_ASIAN = {"F": ("zf_xiaoni+bf_emma", "jf_nezumi+af_kore", "zf_xiaoxiao+af_kore"),
              "M": ("jm_kumo+zm_yunjian", "zm_yunyang+jm_kumo", "zm_yunjian+jm_kumo")}
SOUTHEAST_ASIAN = {"F": ("hf_beta+zf_xiaoni", "hf_alpha+zf_xiaobei", "zf_xiaoni+bf_emma"),
                   "M": ("zm_yunjian+hm_psi", "hm_omega+zm_yunyang", "zm_yunjian+em_alex")}
# (No Hindi voice in them: a controller at Tabriz or Tehran sounded Indian. The accent rules give the region's English.)
MIDDLE_EAST = {"F": ("ef_dora+if_sara", "if_sara+bf_isabella", "ef_dora+bf_emma"),
               "M": ("em_alex+im_nicola", "im_nicola+bm_george", "em_santa+bm_lewis")}
AFRICAN = {"F": ("af_kore+hf_beta", "af_aoede+pf_dora", "bf_alice+hf_alpha"),
           "M": ("am_onyx+hm_omega", "am_echo+pm_alex", "bm_lewis+am_onyx")}

VOICES: dict[str, dict[str, tuple[str, ...]]] = {
    "us": US, "ca": US, "gb": GB, "ie": GB, "au": GB, "za": GB,
    "in": SOUTH_ASIAN,
    "sg": CHINESE, "hk": CHINESE,
    "ph": SOUTHEAST_ASIAN,
    "eaf": AFRICAN, "waf": AFRICAN,
    "fr": {"F": ("ff_siwis", "ff_siwis+bf_isabella", "ff_siwis+if_sara"),
           "M": ("em_alex", "em_alex+bm_george", "pm_alex")},
    "de": EUROPE, "nl": EUROPE, "nordic": EUROPE, "fi": EUROPE, "ru": EUROPE, "cee": EUROPE, "gr": EUROPE,
    "es": {"F": ("ef_dora", "ef_dora+if_sara", "ef_dora+pf_dora"),
           "M": ("em_alex", "em_santa", "em_alex+im_nicola")},
    "latam": {"F": ("ef_dora", "ef_dora+pf_dora", "pf_dora+ef_dora"),
              "M": ("em_alex", "em_alex+pm_alex", "pm_alex+em_alex")},
    "pt": {"F": ("pf_dora", "pf_dora+ef_dora"), "M": ("pm_alex", "pm_santa", "pm_alex+em_alex")},
    "br": {"F": ("pf_dora", "pf_dora+ef_dora", "pf_dora+if_sara"), "M": ("pm_alex", "pm_santa", "pm_alex+em_alex")},
    "it": {"F": ("if_sara", "if_sara+ef_dora", "if_sara+ff_siwis"), "M": ("im_nicola", "im_nicola+em_alex",
                                                                         "im_nicola+pm_alex")},
    "tr": MIDDLE_EAST, "me": MIDDLE_EAST, "fa": MIDDLE_EAST, "il": EUROPE,
    "zh": CHINESE, "ja": JAPANESE, "ko": EAST_ASIAN, "sea": SOUTHEAST_ASIAN, "th": SOUTHEAST_ASIAN, "id": SOUTHEAST_ASIAN,
    # (Three men's voices for San Juan's four stations: Control and Ground were the same man.)
    "carib": {"F": ("ef_dora", "ef_dora+af_kore", "ef_dora+pf_dora", "ef_dora+af_heart", "pf_dora+af_bella"),
              "M": ("em_alex", "em_santa+am_michael", "em_alex+pm_santa", "em_santa", "em_alex+am_eric",
                    "pm_santa+am_puck", "em_alex+am_onyx")},
}

BLEND = 0.6  # a blend "a+b": 60 % a
BLEND_MARK = "@"  # "a+b@75": 75 % a


def parts(voice: str) -> list[tuple[str, float]]:
    """A voice's Kokoro voices and their shares: "af_heart" [(af_heart, 1)], "a+b" 60/40, "a+b@75" 75/25."""
    voice, _, share = voice.partition(BLEND_MARK)
    a, _, b = voice.partition("+")
    if not b:
        return [(a, 1.0)]
    first = int(share) / 100 if share else BLEND
    return [(a, first), (b, 1.0 - first)]


def alike(one: str, other: str) -> bool:
    """Two voices that would sound like the same person: one's main voice is in the other at all (a blend 40 % or
    25 % the copilot's voice still sounds like the copilot)."""
    mine, theirs = parts(one), parts(other)
    return mine[0][0] in {n for n, _ in theirs} or theirs[0][0] in {n for n, _ in mine}


# More voices for the controllers (and the other flights' pilots), each region as many more as it has controllers
# (its large and medium airports and its centres): blends picked farthest first from the voices already there, by
# their style, and each kept only where Whisper heard it through the radio as well as the region's own (docs/voices.md).
# The crew keep the pools above (a copilot's voice is the pick-th of them: it mustn't move).
US_MORE = {
    "F": ("af_sky", "af_alloy+af_jessica", "af_sky+af_jessica", "af_kore+af_jessica", "af_bella+af_jessica",
          "af_alloy+af_bella", "af_nova+af_river"),
    "M": ("am_fenrir+bm_daniel", "am_fenrir+bm_lewis", "am_puck+am_onyx", "am_puck+bm_lewis",
          "am_michael+bm_lewis", "am_fenrir+am_eric", "am_puck+bm_daniel", "am_fenrir+am_echo", "am_puck+am_echo",
          "am_michael+am_onyx", "am_michael+am_eric", "am_fenrir+am_liam", "am_puck+am_liam",
          "am_michael+bm_daniel"),
}
GB_MORE = {
    "F": ("bf_isabella+af_kore", "bf_emma+af_kore", "bf_isabella+af_sarah", "bf_isabella+af_nova",
          "bf_emma+af_nova", "bf_emma+af_sarah", "bf_isabella+af_bella"),
    "M": ("bm_lewis+am_puck", "bm_lewis+bm_george", "bm_fable+bm_daniel", "bm_george+am_fenrir",
          "bm_fable+am_fenrir", "bm_lewis+am_onyx", "bm_george+am_michael", "bm_fable+am_michael",
          "bm_lewis+am_michael", "bm_george+am_echo", "bm_fable+am_echo", "bm_george+am_onyx"),
}
EUROPE_MORE = {
    "F": ("bf_emma+bf_alice", "pf_dora+bf_lily", "bf_isabella+bf_lily", "ff_siwis", "pf_dora+ff_siwis",
          "bf_isabella", "bf_emma"),
    "M": ("im_nicola", "bm_fable+bm_lewis", "pm_santa+im_nicola", "im_nicola+bm_lewis", "bm_fable+bm_george",
          "bm_fable", "em_santa+pm_santa", "bm_george", "bm_lewis", "pm_alex", "bm_lewis+bm_daniel",
          "im_nicola+em_alex", "bm_george+bm_fable@75"),
}
LATAM_MORE = {
    "F": ("if_sara", "if_sara+ff_siwis", "if_sara+af_kore", "if_sara+bf_isabella", "pf_dora+ff_siwis",
          "pf_dora+if_sara", "pf_dora+bf_isabella"),
    "M": ("im_nicola", "im_nicola+bm_lewis", "pm_santa+bm_lewis", "pm_santa+im_nicola", "em_santa+am_puck",
          "pm_santa", "im_nicola+am_puck", "pm_santa+am_echo", "im_nicola+am_echo", "im_nicola+em_alex",
          "pm_alex+am_fenrir", "em_alex+am_echo", "em_alex+bm_lewis"),
}
CHINESE_MORE = {
    "F": ("zf_xiaoyi+bf_isabella", "zf_xiaoxiao+bf_isabella", "zf_xiaoyi+af_kore", "zf_xiaoni+af_kore",
          "zf_xiaobei+af_kore", "zf_xiaoxiao+af_heart"),
    "M": ("zm_yunxia+bm_george@75", "zm_yunyang+bm_george", "zm_yunxi+bm_george", "zm_yunxi+am_echo",
          "zm_yunjian+bm_george", "zm_yunyang+am_fenrir", "zm_yunxia+am_echo", "zm_yunjian+am_echo",
          "zm_yunjian+zm_yunxia", "zm_yunxia+zm_yunyang"),
}
MIDDLE_EAST_MORE = {
    "F": ("pf_dora+ff_siwis", "if_sara+ff_siwis", "if_sara", "pf_dora", "pf_dora+bf_isabella"),
    "M": ("bm_george", "bm_lewis", "im_nicola+bm_fable", "bm_george+bm_fable", "em_santa+bm_fable",
          "bm_lewis+bm_fable", "pm_alex+bm_george", "im_nicola+bm_lewis", "bm_lewis+bm_george", "im_nicola",
          "em_santa+pm_santa", "pm_alex+am_onyx", "em_alex"),
}
SOUTH_ASIAN_MORE = {
    "F": ("hf_alpha+af_kore", "hf_beta+bf_emma", "hf_alpha+bf_isabella", "hf_beta+af_kore"),
    "M": ("hm_omega+am_onyx", "hm_psi+bm_george", "hm_psi+am_echo", "hm_omega+bm_lewis", "hm_psi+bm_lewis",
          "hm_omega+bm_george", "hm_omega+am_echo", "hm_psi+am_onyx"),
}
FR_MORE = {
    "F": ("ff_siwis+bf_alice", "ff_siwis+ef_dora"),
    "M": ("im_nicola", "im_nicola+bm_george", "im_nicola+bm_lewis", "em_alex+bm_fable", "im_nicola+bm_fable",
          "im_nicola+em_santa", "pm_alex+bm_lewis", "pm_alex+im_nicola"),
}
SOUTHEAST_ASIAN_MORE = {
    "F": ("zf_xiaoxiao+bf_emma@75", "hf_alpha", "hf_beta", "hf_beta+bf_emma", "hf_alpha+bf_emma"),
    "M": ("zm_yunyang+zm_yunxia", "hm_psi", "hm_psi+zm_yunxia", "hm_omega", "zm_yunyang+em_alex",
          "hm_psi+em_alex", "zm_yunjian", "zm_yunyang+zm_yunxi", "hm_psi+zm_yunxi"),
}
BR_MORE = {
    "F": ("pf_dora+af_kore", "pf_dora+af_heart"),
    "M": ("pm_santa+im_nicola", "pm_santa+am_echo", "pm_santa+am_fenrir", "pm_alex+im_nicola", "pm_alex+am_echo",
          "pm_alex+am_fenrir"),
}
PT_MORE = {
    "F": ("pf_dora+if_sara", "pf_dora+bf_isabella"),
    "M": ("pm_santa+im_nicola", "pm_santa+bm_lewis", "pm_alex+im_nicola"),
}
ES_MORE = {
    "F": ("ef_dora+ff_siwis", "ef_dora+bf_isabella"),
    "M": ("em_santa+bm_lewis", "em_santa+im_nicola@75", "em_alex+bm_lewis"),
}
IT_MORE = {
    "F": ("if_sara+bf_emma",),
    "M": ("im_nicola+bm_george",),
}
JAPANESE_MORE = {
    "F": ("jf_alpha+bf_emma@75",),
    "M": ("jm_kumo+bm_george", "jm_kumo+zm_yunxia", "jm_kumo+am_echo", "jm_kumo+zm_yunxi"),
}
EAST_ASIAN_MORE = {
    "F": ("jf_nezumi+jf_tebukuro", "zf_xiaoni+jf_tebukuro"),
    "M": ("zm_yunjian+zm_yunxi", "jm_kumo+zm_yunxia", "jm_kumo"),
}
AFRICAN_MORE = {
    "F": ("bf_alice", "af_aoede+hf_alpha", "bf_alice+ef_dora"),
    "M": ("am_onyx", "bm_lewis+hm_omega", "am_echo+hm_psi", "bm_lewis", "am_onyx+pm_alex"),
}
CARIB_MORE = {
    "F": (),
    "M": ("pm_santa+am_eric@75",),
}
MORE: dict[str, dict[str, tuple[str, ...]]] = {
    "us": US_MORE, "ca": US_MORE,
    "gb": GB_MORE, "ie": GB_MORE, "au": GB_MORE, "za": GB_MORE,
    "de": EUROPE_MORE, "nl": EUROPE_MORE, "nordic": EUROPE_MORE, "fi": EUROPE_MORE, "ru": EUROPE_MORE,
    "cee": EUROPE_MORE, "gr": EUROPE_MORE, "il": EUROPE_MORE,
    "latam": LATAM_MORE,
    "zh": CHINESE_MORE, "sg": CHINESE_MORE, "hk": CHINESE_MORE,
    "tr": MIDDLE_EAST_MORE, "me": MIDDLE_EAST_MORE, "fa": MIDDLE_EAST_MORE,
    "in": SOUTH_ASIAN_MORE,
    "fr": FR_MORE,
    "ph": SOUTHEAST_ASIAN_MORE, "sea": SOUTHEAST_ASIAN_MORE, "th": SOUTHEAST_ASIAN_MORE, "id": SOUTHEAST_ASIAN_MORE,
    "br": BR_MORE,
    "pt": PT_MORE,
    "es": ES_MORE,
    "it": IT_MORE,
    "ja": JAPANESE_MORE,
    "ko": EAST_ASIAN_MORE,
    "eaf": AFRICAN_MORE, "waf": AFRICAN_MORE,
    "carib": CARIB_MORE,
}


def voices_for(accent: Accent | None, sex: str, *, crew: bool = False) -> tuple[str, ...]:
    """The voices a person of ``accent`` and ``sex`` ("F"/"M") is cast from; None: Kokoro's American English.
    ``crew``: the copilot's, the cabin's and the ramp's (the first pools alone); else the controllers' (and more)."""
    accent_id = accent.id if accent is not None else "us"
    sex = "F" if sex == "F" else "M"
    base = VOICES.get(accent_id, US)[sex]
    return base if crew else base + MORE.get(accent_id, {}).get(sex, ())


# Each accent heard in the settings: a station of its region, its locale, and the flight it talks to.
SAMPLES: dict[str, tuple[str, str, str]] = {
    "us": ("New York Tower", "en-US", "Delta two three four"), "ca": ("Toronto Tower", "en-CA", "Air Canada eight one two"),
    "gb": ("Heathrow Tower", "en-GB", "Speedbird two seven alpha"), "ie": ("Dublin Tower", "en-IE", "Shamrock one two five"),
    "au": ("Sydney Tower", "en-AU", "Qantas four one"), "za": ("Johannesburg Tower", "en-ZA", "Springbok two zero one"),
    "in": ("Delhi Tower", "en-IN", "Air India one one one"), "sg": ("Changi Tower", "en-SG", "Singapore three two one"),
    "ph": ("Manila Tower", "en-PH", "Philippine five one"), "eaf": ("Nairobi Tower", "en-KE", "Kenya one zero one"),
    "waf": ("Lagos Tower", "en-NG", "Air Peace seven one"), "fr": ("Charles de Gaulle Tower", "fr-FR", "Air France one two three"),
    "de": ("Frankfurt Tower", "de-DE", "Lufthansa four two one"), "nl": ("Schiphol Tower", "nl-NL", "KLM six zero five"),
    "nordic": ("Arlanda Tower", "sv-SE", "Scandinavian nine one"), "fi": ("Helsinki Tower", "fi-FI", "Finnair three one"),
    "es": ("Madrid Tower", "es-ES", "Iberia three one five"), "latam": ("Mexico Tower", "es-MX", "Aeromexico four zero two"),
    "pt": ("Lisbon Tower", "pt-PT", "Air Portugal one three"), "br": ("Guarulhos Tower", "pt-BR", "LATAM three four seven"),
    "it": ("Fiumicino Tower", "it-IT", "Ita Airways six one"), "ru": ("Sheremetyevo Tower", "ru-RU", "Aeroflot two one"),
    "cee": ("Warsaw Tower", "pl-PL", "LOT three eight one"), "gr": ("Athens Tower", "el-GR", "Aegean six zero one"),
    "tr": ("Istanbul Tower", "tr-TR", "Turkish one niner"), "me": ("Dubai Tower", "ar-AE", "Emirates two zero one"),
    "fa": ("Tehran Tower", "fa-IR", "Iran Air seven one"), "il": ("Ben Gurion Tower", "he-IL", "El Al zero one"),
    "hk": ("Hong Kong Tower", "en-HK", "Cathay eight four one"),
    "zh": ("Beijing Tower", "zh-CN", "Air China niner eight one"), "ja": ("Haneda Tower", "ja-JP", "Japan Air one one"),
    "ko": ("Incheon Tower", "ko-KR", "Korean Air zero one seven"), "sea": ("Noi Bai Tower", "vi-VN", "Vietnam Airlines two five four"),
    "th": ("Suvarnabhumi Tower", "th-TH", "Thai six one five"), "carib": ("San Juan Tower", "es-PR", "JetBlue one five one"),
    "id": ("Soekarno-Hatta Tower", "id-ID", "Garuda eight seven"),
}


def sample(accent_id: str) -> tuple[str, str, str]:
    """The station, locale and spoken line of an accent's preview."""
    station, locale, flight = SAMPLES.get(accent_id, SAMPLES["us"])
    return station, locale, f"{flight}, wind two seven zero at eight, runway two seven left, cleared to land."
