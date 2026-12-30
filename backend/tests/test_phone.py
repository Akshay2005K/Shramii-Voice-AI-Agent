"""A simulated Exotel caller talks to the real agent. No network, microphone or Windows voice."""
import array
import asyncio
import base64
import json
import math
from contextlib import suppress
from datetime import date
from random import Random

import httpx
import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from backend import phone
from backend.data import VISITS
from backend.main import create_app

TONE = array.array("h", [int(6000 * math.sin(n / 2)) for n in range(800)]).tobytes()  # 0.1 s of "speech".
QUIET = bytes(1600)


class Voice:
    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)
        return bytes(1600)


class Ears:
    """Returns the scripted words in order, whatever the audio was."""

    def __init__(self, *words):
        self.words, self.steps, self.languages = list(words), [], []

    def warm(self):
        pass

    def hear(self, audio, step, language):
        assert audio
        self.steps.append(step)
        self.languages.append(language)
        words = self.words.pop(0)
        return words if isinstance(words, tuple) else (words, True)


def ring(replies, words=(), caller="+919800000001", app=None, visit="SR-1003", voices=None, first=None):
    """Place one call. A reply is a key, 'speak', 'silence' or 'hang up', which is also the default. Returns what happened.

    The language question is answered with the visit's own language and left out, unless `first` is given."""
    app = app or create_app("memory")
    asked = [phone.HELLO + phone.CHOOSE["English"], phone.CHOOSE["Hindi"]]
    if not voices:
        replies = [first or ("2" if VISITS[visit].language == "Hindi" else "1"), *replies]
    voice, ears = Voice(), Ears(*words)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://app") as http:
            async with phone.phone_server("/secret", "9800000001", lambda: phone.Agent(http, visit),
                                          voices(voice) if voices else {"English": voice, "Hindi": voice}, ears) as server:
                port = server.sockets[0].getsockname()[1]
                async with connect(f"ws://127.0.0.1:{port}/secret", proxy=None) as socket:
                    async def send(event, **body):
                        with suppress(ConnectionClosed):  # The agent may hang up while we talk.
                            await socket.send(json.dumps({"event": event, "stream_sid": "S", **body}))

                    async def sound(audio, times):
                        for _ in range(times):
                            await send("media", media={"payload": base64.b64encode(audio).decode()})

                    await send("connected")
                    await send("start", start={"stream_sid": "S", "call_sid": "C", "from": caller})
                    script = iter(replies)
                    async for raw in socket:
                        message = json.loads(raw)
                        if message["event"] == "media":
                            assert len(base64.b64decode(message["media"]["payload"])) % 320 == 0
                        if message["event"] != "mark":
                            continue
                        await send("mark", mark=message["mark"])  # The caller has heard the prompt.
                        await asyncio.sleep(0.02)
                        reply = next(script, "hang up")
                        if reply == "speak":
                            await sound(TONE, 8)
                            await sound(QUIET, 17)
                        elif reply == "hang up":
                            await send("stop", stop={"reason": "callended"})
                            break
                        elif reply and reply != "silence":
                            await send("dtmf", dtmf={"digit": reply, "duration": "100"})
                await asyncio.sleep(0.2)
            call = (await http.get(f"/api/calls/{visit}")).json()
            reviews = (await http.get("/api/escalations")).json()
            said = voice.said[2:] if not first and voice.said[:2] == asked else voice.said
            return call, said, ears.steps, reviews

    return asyncio.run(asyncio.wait_for(run(), 20))


def test_keys_and_speech_complete_a_booking():
    call, said, steps, _ = ring(["3", "speak", "speak", "speak", "1"],
                                ["Motor noise.", "Near Metro gate.", "Four p.m."])
    assert call["step"] == "done" and call["choice"] == "reschedule" and not call["handoff"]
    assert steps == ["problem", "landmark", "time"]
    assert said[0].startswith("This is the automated assistant") and "Press 1" in said[0]
    assert said.count(phone.WORDS["English"]["moment"]) == 3
    assert "I heard 4 PM. If that's right, press 1." in said[-2]
    assert "4 PM to 6 PM" in said[-1] and all(s.isascii() for s in said)


def test_urgent_reply_goes_to_a_person():
    call, _, _, reviews = ring(["1", "speak"], ["There is a burning smell from the fridge."])
    assert call["handoff"] == "Urgent appliance issue"
    assert {"visit_id": "SR-1003", "reason": "Urgent appliance issue"} in reviews


@pytest.mark.parametrize("replies, reason", [(["1", "hang up"], "Details incomplete"), (["hang up"], "No answer")])
def test_hanging_up_opens_a_follow_up(replies, reason):
    assert ring(replies)[0]["handoff"] == reason


def test_silence_repeats_the_question_then_ends(monkeypatch):
    monkeypatch.setattr(phone, "PATIENCE", 0.1)
    call, said, _, _ = ring(["silence"] * 3)
    assert call["handoff"] == "No answer"
    assert said[1].startswith(phone.WORDS["English"]["unheard"] + "Press 1")


def test_final_full_stop_is_not_repeated():
    call, said, _, _ = ring(["3", "speak", "speak", "hang up"], ["The water is not coming.", "Near Gandhi Bazar."])
    assert call["details"] == {"problem": "The water is not coming", "landmark": "Near Gandhi Bazar"}
    assert not any(".." in line for line in said)


def test_misheard_replies_are_asked_again():
    """These words came from the first live call, where they were saved as answers."""
    call, said, steps, _ = ring(["3", "speak", "speak", "speak", "speak", "speak", "speak", "2", "speak", "1"],
                                ["Motor issue.", "The", ("Metro gate.", False), "Metro gate.", "name.", "9 AM",
                                 "4 PM"])
    assert call["details"] == {"problem": "Motor issue", "landmark": "Metro gate", "time": "4 PM"}
    assert steps == ["problem"] + ["landmark"] * 3 + ["time"] * 3
    assert sum(s.startswith(phone.WORDS["English"]["unheard"]) for s in said) == 3 and call["step"] == "done"


def test_unclear_words_never_hide_a_safety_request():
    assert phone.usable("Smoke.", "time", False) and phone.usable("Stop calling me", "landmark", False)
    assert not phone.usable("already full", "time", True) and not phone.usable("yes", "problem", False)
    assert all(phone.usable(t, "time", True) for t in ("9am", "Yes.", "Sometime after lunch", "cancel"))
    assert phone.usable("Temple", "landmark", True)


@pytest.mark.parametrize("voice, noise", [(3000, 0), (1200, 40), (500, 100), (400, 130)])
def test_whole_reply_is_kept_with_a_pause_and_a_quiet_voice(voice, noise):
    random = Random(1)

    def sound(level, seconds):
        # A sine's average level is 0.7 of its peak.
        return array.array("h", [int(level * 1.4 * math.sin(n / 2) + random.gauss(0, noise))
                                 for n in range(int(8000 * seconds))]).tobytes()

    finder = phone.SpeechFinder()
    finder.background(sound(0, 2))
    line = sound(0, 1) + sound(voice, 0.4) + sound(0, 1.2) + sound(voice, 1) + sound(0, 3)
    ended = next(at for at in range(0, len(line), 1000) if finder.feed(line[at:at + 1000]))
    assert 2.6 + 1.5 <= len(b"".join(finder.reply)) / 16000 <= 2.6 + 0.6 + 1.6
    assert ended < len(line) - 16000
    assert not phone.SpeechFinder().feed(sound(0, 5))


def test_opted_out_customer_is_not_restarted():
    app = create_app("memory")
    assert ring(["speak"], ["Do not call me again."], app=app)[0]["handoff"] == "Opt-out"
    call, said, _, _ = ring([], app=app)
    assert said == [phone.WORDS["English"]["opted_out"]] and call["handoff"] == "Opt-out"


def test_other_callers_and_addresses_are_refused():
    call, said, _, _ = ring([], caller="09800000002")
    assert call["version"] == 0 and not said

    async def wrong_address():
        async with phone.phone_server("/secret", "9800000001", None, None, None) as server:
            port = server.sockets[0].getsockname()[1]
            with pytest.raises(InvalidStatus) as refused:
                async with connect(f"ws://127.0.0.1:{port}/guess", proxy=None):
                    pass
            assert refused.value.response.status_code == 404
    asyncio.run(wrong_address())


def test_caller_numbers_and_spoken_text():
    assert {phone.last_digits(n) for n in ("09800000001", "919800000001", "+91 98000 00001")} == {"9800000001"}
    assert phone.last_digits("") == phone.last_digits(None) == phone.last_digits("12345") == ""
    assert phone.spoken("tomorrow’s visit, 09:00–11:00 IST — or 14:00") == "tomorrow's visit, 9 AM to 11 AM , or 2 PM"
    assert phone.clock_times("Four PM, or two to 4 p.m.") == "4 PM, or 2 to 4 PM"
    assert phone.clock_times("I have one question") == "I have one question"


def test_answer_given_before_a_late_mark_is_kept():
    async def run():
        class Socket:
            async def send(self, raw):
                message = json.loads(raw)
                if message["event"] == "mark":
                    asyncio.get_running_loop().call_later(0.6, arrive, message["mark"]["name"])

        def arrive(name):
            now = phone.time.monotonic()
            line.audio += [(now - 0.55, b"during our sound"), (now - 0.1, TONE)]
            line.played.add(name)
            line.news.set()

        line = phone.PhoneLine(Socket())
        await line.play(bytes(3200))  # Lasts 0.2 s, but the mark takes 0.6 s.
        assert [audio for _, audio in line.audio] == [TONE]
    asyncio.run(run())


def test_groq_confidence_is_read():
    def reply(request):
        body = request.read()
        assert b"whisper-large-v3" in body and b"verbose_json" in body
        return httpx.Response(200, json={"text": " Hello there. ", "language": "en", "duration": 1, "segments": [
            {"id": 0, "start": 0, "end": 1, "text": " Hello there.", "avg_logprob": level, "no_speech_prob": 0.1}]})

    ears = phone.GroqEars("test-only")
    ears.client = ears.client.with_options(http_client=httpx.Client(transport=httpx.MockTransport(reply)))
    level = -0.3
    assert ears.hear(TONE, "problem") == ("Hello there.", True)
    level = -1.4
    assert ears.hear(TONE, "problem") == ("Hello there.", False)


@pytest.mark.parametrize("words, saved, result", [
    ("4 p.m. to 6 p.m.", "4 PM to 6 PM", "Your visit is confirmed for 4 PM to 6 PM."),
    ("4 p.m.", "4 PM", "Your visit is confirmed for 4 PM to 6 PM."),
])
def test_times_as_whisper_writes_them(words, saved, result):
    """On a live call "4 p.m. to 6 p.m." was heard correctly, but the app kept asking for a time."""
    call, said, _, _ = ring(["1", "speak", "speak", "speak", "1"], ["Not heating.", "Gandhi Bazaar.", words],
                            visit="SR-1009")
    assert call["details"]["time"] == saved and call["step"] == "done"
    assert said[-1].startswith(result)


@pytest.mark.parametrize("replies, words, booked", [
    (["3", "2"], [], "11 AM to 1 PM"),                       # Keys: the next day, then its second slot.
    (["speak", "speak", "1"], ["None of these.", "2 p.m."], "2 PM to 4 PM"),
])
def test_full_slot_is_offered_again_by_phone(replies, words, booked):
    call, said, _, _ = ring(["3", "speak", "speak", "speak", "1", *replies],
                            ["Not heating.", "Gandhi Bazaar.", "11 a.m.", *words], visit="SR-1003")
    day = phone.day_name(date.fromisoformat(call["offer_date"]), "English")
    offers = [text for text in said if "press 1 for" in text]
    assert offers[0].startswith("11 AM to 1 PM is full tomorrow. Free slots tomorrow: press 1 for 2 PM to 4 PM, 2 for")
    assert offers[1].startswith(f"No problem. Free slots on {day}: press 1 for 9 AM to 11 AM") and "5 if none" in offers[1]
    if words:
        assert f"I heard 2 PM on {day}. If that's right, press 1. If not, say the time again." in said
    assert said[-1].startswith(f"Your visit is confirmed for {day}, {booked}.")


@pytest.mark.parametrize("text, passes", [("None.", True), ("Next day", True), ("Neither", True), ("name.", False), ("one", False)])
def test_short_replies_to_an_offer(text, passes):
    assert phone.usable(text, "time", True) is passes


@pytest.mark.parametrize("words, most", [(["Sometime after lunch"] * 9, 3), (["2 PM", "4 PM"] * 5, 8)])
def test_one_question_is_never_asked_forever(words, most):
    call, said, steps, _ = ring(["1"] + ["speak"] * 12, ["Motor noise.", "Metro gate."] + words)
    assert call["handoff"] == "Details incomplete"
    assert steps.count("time") <= most
