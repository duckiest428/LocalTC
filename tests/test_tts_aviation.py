"""What every voice is given (tts/aviation.py): aircraft types as they're said, and nothing a voice reads wrongly."""

from localtc.tts.aviation import digits_in, plain_words, speakable, tidy


def test_aircraft_types_are_said_as_pilots_and_crews_say_them():
    """The copilot's "in the A350" was "in the alpha three five zero" ("Alpha 350"), the cabin's "A350-1000" Kokoro's
    "A three hundred fifty dash one thousand"."""
    assert speakable("Emirates 168, Vantaa to Dubai International, in the A350.").endswith("in the A-three fifty.")
    assert plain_words("this A350-1000") == "this A-three fifty one thousand"
    assert plain_words("an A321neo, the A20N, an A359, the A388") == \
        "an A-three twenty-one neo, the A-three twenty neo, an A-three fifty, the A-three eighty"
    assert plain_words("a Boeing 737-800, the B38M, a B77W, the B789") == \
        "a Boeing seven thirty-seven eight hundred, the seven thirty-seven MAX eight, a triple seven, the seven eighty-seven"
    assert plain_words("the E175, a CRJ900, the ATR 72, a DH8D, the C172") == \
        "the E-one seventy-five, a C-R-J nine hundred, the A-T-R seventy-two, a Dash eight, the Cessna one seventy-two"
    assert "charlie romeo" not in speakable("the CRJ900")  # (the letters of a type aren't taxiways)


def test_numbers_that_arent_types_are_left_alone():
    assert speakable("Delta 737, taxi via A3, runway 27L") == "Delta seven three seven, taxi via alpha three, runway two seven left"
    assert digits_in(speakable("squawk 4521, FL350")) == list("4521350")


def test_symbols_quotes_and_emphasis_never_reach_a_voice():
    gsx = "Select Position at CYUL/Montreal? 3: ❄ Request De-icing service here, 4: Change Facility [Gate A3] | Gate 4"
    assert tidy(gsx) == "Select Position at CYUL, Montreal? 3: Request De-icing service here, 4: Change Facility Gate A3, Gate 4"
    assert tidy("It’s *huge*, Miles & More, 20% less, 66°F") == \
        "It's huge, Miles and More, 20 percent less, 66 degrees Fahrenheit"
    assert tidy("wind 250@4, TA/RA, Ft Lauderdale, Denver Int’l") == \
        "wind 250 at 4, TA RA, Fort Lauderdale, Denver International"


def test_times_and_flaps_are_said_as_words():
    assert tidy("It's 8:47 pm, at 20:00, at 9:05") == "It's eight forty-seven pm, at twenty hundred, at nine oh five"
    assert speakable("Flaps 1+F.") == "Flaps one plus eff."
