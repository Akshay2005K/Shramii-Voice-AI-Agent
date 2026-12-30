"""Hindi phone calls. The Windows voice and Whisper are played by stand-ins."""
import io
import re
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import phone, voice
from backend.agent import command
from backend.main import create_app
from backend.scheduling import preferred_windows, requested_minutes
from backend.tests.test_phone import ring

SAY = phone.WORDS["Hindi"]
CHOICE = phone.CHOOSE["Hindi"]
HINDI = "SR-1002"  # Arjun Sharma, 9 AM, whose booking language is Hindi.
DETAILS = ["एसी ठंडा नहीं कर रहा है।", "मेट्रो स्टेशन के पास।"]


def test_a_whole_call_in_hindi():
    call, said, _, reviews = ring(
        ["1", "speak", "speak", "speak", "1", "speak", "speak"],
        [*DETAILS, "सुबह नौ बजे।", "एसी सर्विस कितने की है?", "नहीं, धन्यवाद।"], visit=HINDI)
    assert said[0].startswith(SAY["about"].strip()) and "1 दबाएँ" in said[0]
    assert "मैंने सुना, सुबह नौ बजे। सही है तो 1 दबाएँ। नहीं तो समय फिर से बताएँ।" in said
    assert any(s.startswith("आपकी विज़िट सुबह 9 बजे से सुबह 11 बजे के लिए तय हो गई है।") for s in said)
    assert any(s.startswith("सामान्य एसी सर्विस 599 रुपये है।") for s in said)
    assert said[-1] == "धन्यवाद। नमस्ते।"
    assert call["language"] == "Hindi" and call["decision"] == "Confirmed original slot" and not reviews
    assert call["details"]["landmark"] == "मेट्रो स्टेशन के पास"
    for sentence in said:  # Nothing meant for the screen, and no English, reaches the Hindi voice.
        assert not re.search(r"\d\d:\d\d|IST|₹|[A-Za-z]", sentence), sentence


@pytest.mark.parametrize("replies, words, booked", [
    (["3", "2"], [], "सुबह 11 बजे से दोपहर 1 बजे"),
    (["speak", "speak", "1"], ["इनमें से कोई नहीं।", "दोपहर दो बजे।"], "दोपहर 2 बजे से शाम 4 बजे"),
])
def test_full_slot_and_next_day_in_hindi(replies, words, booked):
    call, said, _, _ = ring(["3", "speak", "speak", "speak", "1", *replies],
                            [*DETAILS, "ग्यारह बजे।", *words], visit=HINDI)
    offers = [s for s in said if "खाली स्लॉट:" in s]
    assert offers[0].startswith("सुबह 11 बजे से दोपहर 1 बजे का स्लॉट कल भर चुका है। कल के खाली स्लॉट: "
                                "दोपहर 2 बजे से शाम 4 बजे के लिए 1, शाम 4 बजे से शाम 6 बजे के लिए 2")
    day = phone.day_name(phone.date.fromisoformat(call["offer_date"]), "Hindi")
    assert offers[1].startswith(f"कोई बात नहीं। {day} के खाली स्लॉट:")
    assert any(s.startswith(f"आपकी विज़िट {day}, {booked} के लिए तय हो गई है।") for s in said)
    if words:
        assert any(f"मैंने सुना, दोपहर दो बजे, {day}। सही है तो 1" in s for s in said)


@pytest.mark.parametrize("words, reason", [
    ("फ्रिज से जलने की बदबू आ रही है", "Urgent appliance issue"), ("मुझे दोबारा कॉल मत करना", "Opt-out"),
    ("मुझे किसी से बात करनी है", "Human requested"), ("burning smell aa rahi hai", "Urgent appliance issue")])
def test_safety_phrases_even_when_whisper_is_unsure(words, reason):
    call, _, _, reviews = ring(["1", "speak"], [(words, False)], visit=HINDI)
    assert call["handoff"] == reason and reviews == [{"visit_id": HINDI, "reason": reason}]


@pytest.mark.parametrize("words, intent", [
    ("मंदिर के आगे", None), ("लाइट नहीं जल रही है", None), ("मशीन से आवाज़ आ रही है", None), ("आग लग गई", "urgent"),
    ("आग!", "urgent"), ("करंट लग रहा है", "urgent"), ("शॉर्ट सर्किट हो गया", "urgent"), ("बर्निंग स्मेल", "urgent"),
    ("कॉल मत कीजिये", "opt_out"), ("कृपया फ़ोन न करें", "opt_out"), ("फ\u093cोन मत करो", "opt_out"),
    ("रद्द कर दीजिए", "cancel"), ("समय बदलना है", "reschedule"), ("जी हाँ", "confirm"), ("हां", "confirm"),
    ("मरम्मत में कितने पैसे लगेंगे", "cost"), ("मैं घर पर नहीं रहूँगा", "unavailable")])
def test_hindi_commands(words, intent):
    assert command(words) == intent


@pytest.mark.parametrize("words, windows", [
    ("सुबह ग्यारह बजे", [11]), ("शाम चार बजे", [16]), ("चार से छह बजे", [16]), ("चार बजे से छह बजे तक", [16]),
    ("३ बजे के बाद", [16]), ("परसों सुबह 9 बजे", [9]),
    ("साढ़े चार बजे", []), ("ढाई बजे", []), ("पौने पाँच बजे", []), ("रात नौ बजे", []), ("9 in the evening", [])])
def test_hindi_times_never_book_a_different_hour(words, windows):
    assert preferred_windows(words) == windows and requested_minutes(words)


@pytest.mark.parametrize("words, step, passes", [
    ("शाम चार बजे", "time", True), ("कोई नहीं", "time", True), ("अगले दिन", "time", True), ("नाम", "time", False),
    ("धन्यवाद", "problem", False), ("देखने के लिए धन्यवाद", "problem", False), ("फ्रिज ठंडा नहीं करता", "problem", True),
    ("जी", "question", True), ("बस इतना ही", "question", True), ("नमस्ते", "question", True), ("कितने", "question", False)])
def test_usable_hindi(words, step, passes):
    assert phone.usable(words, step, True) is passes


def test_yes_and_no_in_hindi():
    assert all(phone.RIGHT.match(w) for w in ("हाँ", "जी हाँ", "सही है", "ठीक है", "जी"))
    assert not any(phone.RIGHT.match(w) for w in ("जी नहीं", "ठीक नहीं है", "नहीं"))
    assert all(phone.WRONG.match(w) for w in ("जी नहीं", "सही नहीं है", "नहीं", "गलत"))
    assert all(phone.THAT_IS_ALL.fullmatch(w) for w in ("नहीं", "जी नहीं, धन्यवाद।", "कुछ नहीं", "बस", "और कुछ नहीं, शुक्रिया"))
    assert not any(phone.THAT_IS_ALL.fullmatch(w) for w in ("जी", "हाँ", "यूपीआई चलेगा?"))


def test_language_changes_only_on_a_clear_request():
    # English words in a Hindi call keep it in Hindi. "English please" changes the voice and the hearing.
    call, said, _, _ = ring(["1", "speak", "speak", "hang up"],
                            ["The fridge is not cooling", "English please"], visit=HINDI)
    assert call["details"]["problem"] == "The fridge is not cooling" and call["language"] == "English"
    assert "लैंडमार्क" in said[2] + said[3] or "मशहूर जगह" in said[2] + said[3]
    assert "Which landmark is near your home?" in said[-1]
    call, said, _, _ = ring(["3", "speak", "speak"], ["Hindi please", DETAILS[0]])  # An English customer.
    assert call["language"] == "Hindi" and "आपके उपकरण में क्या समस्या है?" in " ".join(said)


@pytest.mark.parametrize("visit, first, words, language", [
    ("SR-1003", "2", [], "Hindi"), (HINDI, "1", [], "English"), ("SR-1001", "2", [], "Hindi"),
    ("SR-1003", "speak", ["Hindi, please."], "Hindi"), (HINDI, "speak", ["इंग्लिश"], "English"),
    ("SR-1003", "silence", [], "English"), (HINDI, "silence", [], "Hindi"), ("SR-1001", "silence", [], "English")])
def test_caller_chooses_the_language(monkeypatch, visit, first, words, language):
    monkeypatch.setattr(phone, "LANGUAGE_PATIENCE", 0.3)
    call, said, _, _ = ring(["1", "hang up"], words, visit=visit, first=first)
    assert said[:2] == ["Hello, this is Doorstep AI. For English, press 1.", "हिंदी के लिए 2 दबाएँ।"]
    assert call["language"] == language and call["choice"] == "confirm" and call["handoff"] == "Details incomplete"
    assert said[-2].startswith(phone.WORDS[language]["about"].strip())


def test_other_answers_repeat_the_language_question_once(monkeypatch):
    call, said, _, _ = ring(["speak", "1", "hang up"], ["The fridge is broken."], first="7")
    assert said.count(phone.CHOOSE["Hindi"]) == 2 and call["language"] == "English" and call["choice"] == "confirm"


def test_safety_phrase_instead_of_a_language():
    call, _, _, _ = ring([], ["There is a burning smell"], visit="SR-1001", first="speak")
    assert call["handoff"] == "Urgent appliance issue"


@pytest.mark.parametrize("visit", [HINDI, "SR-1001", "SR-1003"])
def test_without_a_hindi_voice_the_language_is_not_asked(visit):
    call, said, _, _ = ring(["1", "hang up"], visit=visit, voices=lambda english: {"English": english})
    assert said[0].startswith("Hello, this is Doorstep AI. This is the automated assistant")
    assert call["language"] == "English" and call["choice"] == "confirm" and not any(CHOICE in s for s in said)


def test_without_a_hindi_voice_english_calls_still_work():
    call, said, _, _ = ring(["3", "speak", "speak"], ["Hindi please", "Motor noise."],
                            voices=lambda english: {"English": english})
    assert call["language"] == "English" and any(s.startswith(phone.ENGLISH_ONLY) for s in said)
    assert call["details"] == {"problem": "Motor noise"}


def test_text_window_still_follows_the_language_of_the_reply():
    with TestClient(create_app("memory")) as client:
        client.post("/api/calls/start", json={"visit_id": HINDI})
        body = {"visit_id": HINDI, "version": 1, "text": "Please confirm my visit"}
        assert client.post("/api/calls/respond", json=body).json()["language"] == "English"


def test_missing_voice_is_explained(monkeypatch):
    class Installed:
        def __init__(self, voices):
            self.stdout, self.stdin = io.StringIO(voices), io.StringIO()

    listed = "Microsoft Zira en-US\n"
    monkeypatch.setattr(voice.subprocess, "Popen", lambda *a, **k: Installed(listed))
    with pytest.raises(voice.NoVoice, match="Hindi"):
        voice.hindi_voice()
    monkeypatch.setattr(phone, "english_voice", lambda name: type("English", (), {"say": lambda self, text: b"00"})())
    voices, problem = phone.prepare_voices()
    assert list(voices) == ["English"] and problem == voice.INSTALL
    assert voice.english_voice("Zira").installed == "Microsoft Zira en-US"
    with pytest.raises(voice.NoVoice, match="Heera isn't installed"):
        voice.english_voice("Heera")
    with pytest.raises(ValueError):  # The name goes into a script, so only letters are allowed.
        voice.english_voice("x'; exit")
    listed = ""  # PowerShell failed, so don't blame the voice.
    assert "python -m backend.voice" in phone.prepare_voices()[1]


def test_voice_is_converted_for_the_phone():
    def recording(tone, rate, channels):
        sound = (10000 * np.sin(2 * np.pi * tone * np.arange(rate) / rate)).astype("<i2").repeat(channels)
        with wave.open(out := io.BytesIO(), "wb") as file:
            file.setnchannels(channels)
            file.setsampwidth(2)
            file.setframerate(rate)
            file.writeframes(sound.tobytes())
        return np.abs(np.frombuffer(voice.phone_audio(out.getvalue()), "<i2")[200:-200].astype(int))

    for rate, channels in ((16000, 1), (22050, 1), (24000, 2), (8000, 1)):
        assert 7500 < len(recording(1000, rate, channels)) < 7700
        assert 9500 < recording(1000, rate, channels).max() < 10500
    assert recording(6000, 16000, 1).max() < 200  # Too high for a phone, so it must not turn into noise.
