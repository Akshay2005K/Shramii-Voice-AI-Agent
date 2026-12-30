"""Optional phone line. Exotel's Voicebot applet sends call audio here, and the existing API answers.

    phone <-> Exotel <-> ngrok <-> this program <-> /api/calls/start, /respond and /ask

It also collects requests from the dashboard's Call button and asks Exotel to ring the customer.
The customers are fictional, so it only ever rings PHONE_ALLOWED_CALLER.

Start the app first, then run `python -m backend.phone` from the repository root. This program
holds no booking logic: it turns keys and speech into the text replies the simulator already
sends, and reads the agent's answer aloud. Audio stays in memory.
"""
import argparse
import array
import asyncio
import base64
import io
import json
import math
import os
import re
import secrets
import shutil
import sys
import time
import wave
from collections import deque
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values
from openai import OpenAI, RateLimitError
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from .agent import command
from .dialogue import NEXT_DAY, day_name, detect_language, has_time, refuses
from .exotel import SETTINGS, Exotel, ExotelError, last_digits
from .models import MOST_QUESTIONS
from .speech import SPELLINGS
from .voice import RATE, NoVoice, english_voice, hindi_voice

CHUNK = 3200  # Exotel accepts multiples of 320 bytes, and at least 3,200.
FRAME = 320  # Speech is detected in steps of 20 ms, which is 320 bytes.
END_OF_SPEECH = 1.5  # Seconds of quiet that mean the caller has finished. Allows a pause to think.
MOST_TRIES = 8  # Times one question may be asked, including repeats and read-backs.
PATIENCE = 12  # Seconds to wait for a reply, and the longest reply.
LANGUAGE_PATIENCE = 5  # Seconds to wait for a language before using the customer's saved one.
LANGUAGE_KEYS = {"1": "English", "2": "Hindi"}
SAFETY = {"opt_out", "urgent", "human"}  # These always reach the agent, even when Whisper is unsure.

# The name is spelled "Doorstep AI" here so that the voices read it as two words.
HELLO = "Hello, this is Doorstep AI. "
CHOOSE = {"English": "For English, press 1.", "Hindi": "हिंदी के लिए 2 दबाएँ।"}
# What the phone adds to the agent's own words.
WORDS = {
    "English": dict(
        about="This is the automated assistant for your appliance repair visit. ",
        after_beep=" Please answer after the beep.",
        or_say=" You can also say a time.",
        moment="One moment, please.",
        unheard="Sorry, I didn't catch that. ",
        heard="I heard {time}. If that's right, press 1. If not, say the time again.",
        on=" on ",
        questions=" Do you have any questions? Ask after the beep, or hang up if you're done.",
        more=" Anything else?",
        ask="What is your question?",
        thanks="Thank you.",
        goodbye=" Goodbye.",
        opted_out="This customer asked us not to call again. Goodbye.",
        trouble="Sorry, something went wrong. Please try again later."),
    "Hindi": dict(
        about="नमस्ते, मैं डोरस्टेप ए आई हूँ, आपकी रिपेयर विज़िट का ऑटोमेटेड असिस्टेंट। ",
        after_beep=" कृपया बीप के बाद जवाब दें।",
        or_say=" आप समय बोलकर भी बता सकते हैं।",
        moment="एक क्षण रुकिए।",
        unheard="माफ़ कीजिए, मैं समझ नहीं पाया। ",
        heard="मैंने सुना, {time}। सही है तो 1 दबाएँ। नहीं तो समय फिर से बताएँ।",
        on=", ",
        questions=" क्या आपका कोई सवाल है? बीप के बाद पूछें, या फ़ोन रख दें।",
        more=" और कुछ पूछना है?",
        ask="आपका सवाल क्या है?",
        thanks="धन्यवाद।",
        goodbye=" नमस्ते।",
        opted_out="इस ग्राहक ने दोबारा कॉल न करने को कहा है। नमस्ते।",
        trouble="माफ़ कीजिए, कुछ गड़बड़ हो गई। कृपया बाद में कोशिश करें।"),
}
ENGLISH_ONLY = "Sorry, I can only speak English on this call. "


def log(text):
    print(f"{time.strftime('%H:%M:%S')}  {text}", flush=True)


class GroqEars:
    def __init__(self, key: str):
        # Reconnecting takes seconds, so keep the connection open between replies.
        self.client = OpenAI(api_key=key, base_url="https://api.groq.com/openai/v1", timeout=15, max_retries=1,
                             http_client=httpx.Client(limits=httpx.Limits(keepalive_expiry=600)))

    def warm(self):
        """Reopen the connection if it closed. This doesn't use the speech allowance."""
        self.client.models.list()

    def hear(self, audio: bytes, step: str, language: str = "English") -> tuple[str, bool]:
        """Return the words, and whether Whisper seemed sure of them."""
        sound = io.BytesIO()
        with wave.open(sound, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(louder(audio))
        code = "hi" if language == "Hindi" else "en"
        hint = SPELLINGS.get(step, {}).get(code)
        request = dict(language=code, temperature=0, response_format="verbose_json",
                       file=("reply.wav", sound.getvalue(), "audio/wav"), **({"prompt": hint} if hint else {}))
        create = self.client.audio.transcriptions.create
        try:
            result = create(model="whisper-large-v3", **request)
        except RateLimitError:
            result = create(model="whisper-large-v3-turbo", **request)
        parts = [p if isinstance(p, dict) else p.model_dump() for p in result.segments or []]
        silence = max((p.get("no_speech_prob") or 0 for p in parts), default=1)
        confidence = min((p.get("avg_logprob") or 0 for p in parts), default=-9)
        log(f"  Whisper: confidence {confidence:.2f} (0 is best), chance of no speech {silence:.2f}")
        text = result.text.strip()[:500]
        copied = bool(hint) and len(text.split()) > 4 and text.strip(" .।") in hint
        return text, silence < 0.6 and confidence > -1 and not copied


def spoken_hindi(text: str) -> str:
    """Rewrite screen text for the Hindi voice: '14:00–16:00 IST' becomes 'दोपहर 2 बजे से शाम 4 बजे'."""
    def clock(match):
        hour = int(match[1])
        return f"{'सुबह' if hour < 12 else 'दोपहर' if hour < 16 else 'शाम'} {hour % 12 or 12} बजे"

    text = re.sub(r"₹\s?(\d[\d,]*)", r"\1 रुपये", text)
    text = re.sub(r"\b([01]\d|2[0-3]):00\b", clock, text)
    text = text.replace("–", " से ").replace("—", ", ").replace(" IST", "")
    return " ".join(re.sub("[“”()]", " ", text).split())


def spoken(text: str) -> str:
    """Rewrite screen text for the English voice: '09:00–11:00 IST' becomes '9 AM to 11 AM'."""
    text = re.sub(r"₹\s?(\d[\d,]*)", r"\1 rupees", text)
    text = re.sub(r"\b([01]\d|2[0-3]):00\b",
                  lambda m: f"{int(m[1]) % 12 or 12} {'AM' if int(m[1]) < 12 else 'PM'}", text)
    text = text.replace("–", " to ").replace("—", ", ").replace("’", "'").replace(" IST", "")
    return " ".join(text.encode("ascii", "ignore").decode().split())


HOURS = {word: str(n) for n, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)}


def clock_times(text: str) -> str:
    """Write times as the app reads them: 'Four p.m. to six p.m.' becomes '4 PM to 6 PM'."""
    text = re.sub(r"\b(" + "|".join(HOURS) + r")\b(?=\s*(?:[ap]\.?\s?m\b|o'clock|to\b|and\b))",
                  lambda m: HOURS[m[1].lower()], text, flags=re.I)
    return re.sub(r"(?<=\d)\s*([ap])(?:\.\s?m\b\.?|m\b)", lambda m: f" {m[1].upper()}M", text, flags=re.I)


FILLER = set("a an the is it its and or of to in on at near my name uh um hmm oh so okay ok you thank thanks bye "
             "है हैं और मैं मेरा मेरी मेरे नाम जी का की के को में पर से यह ये वो तो अच्छा ओके ठीक धन्यवाद शुक्रिया नमस्ते हम्म".split())
# Whisper writes these when it hears noise on a Hindi call.
INVENTED = re.compile("सब्सक्राइब|देखने के लिए|प्रस्तुत")
SHORT_TIMES = set("yes yeah no sure morning afternoon evening noon हाँ हां जी नहीं सुबह दोपहर शाम रात".split())
END = r"[\s,.!।]*"
THAT_IS_ALL = re.compile(
    r"(?:(?:no|nope|nah|nothing(?: else)?|not now|that's (?:all|it)|that is all|i'm (?:done|good|fine)|"
    r"i don't(?: have any(?: questions)?)?|no questions?|thanks?|thank you|ok|okay|bye|goodbye|"
    r"(?:जी |और |अभी )?(?:कुछ |कोई सवाल )?नहीं(?: है| पूछना(?: है)?)?|बस(?: इतना ही)?|जी(?=[\s,]+\S)|ठीक है|धन्यवाद(?: जी)?|शुक्रिया|नमस्ते|"
    r"अलविदा|बाय|ओके|थैंक यू|नो)" + END + ")+", re.I)
YES = re.compile(r"(?:(?:yes|yeah|sure|please|i do|i have (?:a|one) question|one question|"
                 r"(?:जी )?(?:हाँ|हां)(?: जी)?|जी|(?:मेरा |एक )?(?:एक )?सवाल(?: पूछना)? है|पूछना है)" + END + ")+", re.I)
RIGHT = re.compile(r"(?!.*नहीं)(?:(?:yes|yeah|right|correct|that's right)\b|(?:जी )?(?:हाँ|हां)|जी|सही|ठीक)", re.I)
WRONG = re.compile(r"(?:no|wrong|nope)\b|.*(?:नहीं|गलत|ग़लत)", re.I)
NAMES_DAY = re.compile(r"\b(?:day|tomorrow)\b|दिन|कल|परसों", re.I)


def usable(text: str, step: str, sure: bool) -> bool:
    """Decide whether to pass words to the agent or ask again. Safety phrases always pass."""
    intent = command(text)
    if intent in SAFETY:
        return True
    words = re.findall(r"[a-z0-9'\u0900-\u0963\u0966-\u096f]+", text.lower())
    if sure and step == "question" and (THAT_IS_ALL.fullmatch(text) or YES.fullmatch(text)):
        return True
    if not sure or not words or set(words) <= FILLER or INVENTED.search(text):
        return False
    if step == "question":
        return bool(intent) or len(words) > 1
    # A short reply with no time in it, such as "name.", is almost always misheard here.
    return step != "time" or bool(intent or refuses(text) or NEXT_DAY.search(text)) or len(words) > 2 or has_time(
        text) or words[0] in SHORT_TIMES


def louder(audio: bytes) -> bytes:
    """Raise a quiet voice to a normal level, at most eight times."""
    samples = array.array("h", audio[:len(audio) // 2 * 2])
    peak = max(map(abs, samples), default=0) or 1
    gain = min(8.0, max(1.0, 20000 / peak))
    return array.array("h", (int(n * gain) for n in samples)).tobytes()


def beep() -> bytes:
    return array.array("h", (int(8000 * math.sin(2 * math.pi * 800 * n / RATE)) for n in range(RATE // 5))).tobytes()


def loudness(audio: bytes) -> float:
    samples = array.array("h", audio[:len(audio) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0


class SpeechFinder:
    """Finds one spoken reply by comparing each 20 ms with the background noise of this call."""

    def __init__(self):
        self.levels = deque(maxlen=150)  # The last three seconds without speech.
        self.reset()

    def reset(self):
        self.rest, self.before, self.recent = b"", deque(maxlen=30), deque(maxlen=8)
        self.reply, self.quiet, self.loudest = [], 0.0, 0.0

    @property
    def noise(self) -> float:
        return sorted(self.levels)[len(self.levels) // 5] if self.levels else 100

    @property
    def threshold(self) -> float:
        return min(max(120, self.noise * 2.5), 900)

    def frames(self, audio: bytes):
        audio = self.rest + audio
        end = len(audio) // FRAME * FRAME
        self.rest = audio[end:]
        return [audio[at:at + FRAME] for at in range(0, end, FRAME)]

    def background(self, audio: bytes):
        """Learn the line's noise while the caller listens to us."""
        self.levels.extend(map(loudness, self.frames(audio)))

    def feed(self, audio: bytes) -> bool:
        """Add call audio. Return True once a reply has started and ended."""
        for frame in self.frames(audio):
            level = loudness(frame)
            self.loudest = max(self.loudest, level)
            if not self.reply:
                self.before.append(frame)
                self.recent.append(level > self.threshold)
                self.levels.append(level)
                if sum(self.recent) >= 5:  # 100 ms of the last 160 ms.
                    self.reply = list(self.before)  # Keep 0.6 s from before the first word.
                continue
            self.reply.append(frame)
            self.quiet = 0 if level > self.threshold * 0.6 else self.quiet + FRAME / 2 / RATE
            if self.quiet >= END_OF_SPEECH:
                return True
        return False


class HungUp(Exception):
    pass


class PhoneLine:
    """One call: Exotel's messages in, audio out."""

    def __init__(self, socket):
        self.socket = socket
        self.stream = self.sid = self.caller = self.called = None
        self.started, self.ended, self.news = asyncio.Event(), asyncio.Event(), asyncio.Event()
        self.audio, self.keys, self.played = [], [], set()  # Audio is kept with its arrival time.
        self.finder, self.playing_until = SpeechFinder(), 0.0

    async def read(self):
        try:
            async for raw in self.socket:
                message = json.loads(raw)
                event = message.get("event")
                if event == "start":
                    start = message["start"]
                    self.stream = message.get("stream_sid") or start.get("stream_sid")
                    self.sid = start.get("call_sid")
                    self.caller, self.called = last_digits(start.get("from")), last_digits(start.get("to"))
                    self.started.set()
                elif event == "media":
                    self.audio.append((time.monotonic(), base64.b64decode(message["media"]["payload"])))
                elif event == "dtmf":
                    digit = str(message["dtmf"].get("digit"))
                    if re.fullmatch(r"[0-9*#]", digit):
                        self.keys.append(digit)
                elif event == "mark":
                    self.played.add(message["mark"].get("name"))
                elif event == "stop":
                    break
                self.news.set()
        except (ConnectionClosed, ValueError, KeyError, TypeError, AttributeError):
            pass
        finally:
            self.ended.set()
            self.news.set()

    async def wait(self, seconds: float):
        """Wait for anything new from Exotel. Raise HungUp when the call is over."""
        if self.ended.is_set():
            raise HungUp
        self.news.clear()
        try:
            await asyncio.wait_for(self.news.wait(), max(seconds, 0))
        except asyncio.TimeoutError:
            pass

    async def send(self, event: str, **body):
        try:
            await self.socket.send(json.dumps({"event": event, "stream_sid": self.stream, **body}))
        except ConnectionClosed:
            raise HungUp from None

    async def play(self, audio: bytes, wait: bool = True):
        """Play audio. Exotel returns our mark once the caller has heard it. A key press skips the rest."""
        audio += bytes(-len(audio) % CHUNK)
        for at in range(0, len(audio), CHUNK):
            await self.send("media", media={"payload": base64.b64encode(audio[at:at + CHUNK]).decode()})
        # Sentences queue at Exotel, so this one ends after any that are still playing.
        self.playing_until = max(self.playing_until, time.monotonic()) + len(audio) / 2 / RATE
        if not wait:
            return
        name = secrets.token_hex(4)
        await self.send("mark", mark={"name": name})
        deadline = self.playing_until + 4
        while name not in self.played and time.monotonic() < deadline:
            if self.keys:
                await self.send("clear")
                self.playing_until = 0.0
                break
            await self.wait(deadline - time.monotonic())
        self.playing_until = min(self.playing_until, time.monotonic())
        # The mark can arrive late. Keep what came after our sound should have ended, so a quick
        # answer isn't cut, unless the line echoes our own voice back.
        ours = [audio for at, audio in self.audio if at < self.playing_until]
        self.finder.background(b"".join(ours))
        levels = sorted(self.finder.levels)
        echo = bool(levels) and levels[len(levels) // 2] > self.finder.threshold
        self.audio = [] if echo else [item for item in self.audio if item[0] >= self.playing_until]

    async def listen(self, patience: float | None = None) -> str | bytes | None:
        """Return the key pressed, one spoken reply as audio, or None after silence."""
        finder = self.finder
        finder.reset()
        deadline = time.monotonic() + (patience or PATIENCE)
        done = False
        while not done and time.monotonic() < deadline:
            if self.keys:
                key, self.keys = self.keys[0], []
                return key
            if not self.audio:
                await self.wait(deadline - time.monotonic())
                continue
            waiting = not finder.reply
            done = finder.feed(self.audio.pop(0)[1])
            if waiting and finder.reply:
                deadline = time.monotonic() + PATIENCE
        reply = b"".join(finder.reply)
        log(f"  Listened: {len(reply) / 2 / RATE:.1f} s of speech, loudest {finder.loudest:.0f}, "
            f"needed {finder.threshold:.0f}, background {finder.noise:.0f}")
        return reply or None


class Agent:
    """The running app, reached through the same requests as the simulator."""

    def __init__(self, http: httpx.AsyncClient, visit_id: str):
        self.http, self.visit_id, self.call = http, visit_id, None

    async def read(self):
        response = await self.http.get(f"/api/calls/{self.visit_id}")
        response.raise_for_status()
        self.call = response.json()

    async def start(self):
        await self.read()
        body = {"visit_id": self.visit_id}
        if self.call["version"]:
            body["restart_version"] = self.call["version"]
        await self.post("start", body)

    async def reply(self, text: str):
        await self.post("respond", {"visit_id": self.visit_id, "version": self.call["version"], "text": text, "phone": True})

    async def ask(self, text: str):
        """Ask something after the booking. The booking can't change."""
        await self.post("ask", {"visit_id": self.visit_id, "version": self.call["version"], "text": text})

    @property
    def booked(self) -> bool:
        return self.call["step"] == "done" and bool(self.call["decision"]) and not self.call["handoff"]

    async def post(self, action: str, body: dict):
        response = await self.http.post(f"/api/calls/{action}", json=body)
        response.raise_for_status()
        self.call = response.json()

    @property
    def finished(self) -> bool:
        return self.call["step"] in {"done", "cancelled"} or bool(self.call["handoff"])

    @property
    def words(self) -> str:
        return next(t["text"] for t in reversed(self.call["turns"]) if t["role"] == "agent")


async def converse(line: PhoneLine, agent: Agent, voices, ears):
    """Hold the call. `voices` has one voice for each language this computer can speak."""
    def language() -> str:
        chosen = agent.call and agent.call["language"]
        return chosen if chosen in voices else "English"

    def words(name) -> str:
        return WORDS[language()][name]

    async def say(text, wait=True, sound=b""):
        ready = spoken_hindi(text) if language() == "Hindi" else spoken(text)
        await line.play(await asyncio.to_thread(voices[language()].say, ready) + sound, wait)

    async def warm():
        try:
            await asyncio.to_thread(ears.warm)
        except Exception as error:
            log(f"Groq did not answer ({type(error).__name__})")

    async def understand(heard, step):
        """Turn a key or a spoken reply into text. Empty text means ask again."""
        if not isinstance(heard, bytes):
            return heard or ""
        await say(words("moment"), wait=False)
        try:
            text, sure = await asyncio.to_thread(ears.hear, heard, step, language())
        except Exception as error:
            log(f"Speech to text failed ({type(error).__name__})")
            return ""
        text = clock_times(text).rstrip(". ।")  # The agent adds its own full stop after a quoted answer.
        if usable(text, step, sure):
            return text
        log("  Unclear, so asking again")
        return ""

    async def choose_language():
        """Ask for a language, in both. Silence keeps the customer's saved one, or English."""
        saved = agent.call["language"]
        chosen, text = saved if saved in voices else "English", ""
        for _ in range(2 if "Hindi" in voices else 0):
            # Each sentence needs its own voice, so this doesn't use say().
            await line.play(await asyncio.to_thread(voices["English"].say, HELLO + CHOOSE["English"])
                            + await asyncio.to_thread(voices["Hindi"].say, spoken_hindi(CHOOSE["Hindi"])))
            heard = await line.listen(LANGUAGE_PATIENCE)
            text = await understand(heard, "language") if isinstance(heard, bytes) else ""
            picked = LANGUAGE_KEYS.get(heard) if isinstance(heard, str) else detect_language(text)[0]
            chosen = picked or chosen
            if heard is None or picked or command(text) in SAFETY:
                break
        log(f"Language: {chosen}")
        if chosen != saved:
            await agent.reply(chosen)
        if command(text) in SAFETY:
            await agent.reply(text)

    async def questions(start):
        """Answer questions once the visit is booked. Silence, a key, "no" or hanging up ends the call."""
        prompt, misses = start + words("questions"), 0
        while misses < 3:
            await say(prompt, sound=beep())
            heard = await line.listen()
            if not isinstance(heard, bytes):
                break
            text = await understand(heard, "question")
            if text and THAT_IS_ALL.fullmatch(text):
                break
            if not text or YES.fullmatch(text):
                misses += 1
                prompt = ("" if text else words("unheard")) + words("ask")
                continue
            misses = 0
            await agent.ask(text)
            log("Question answered" if agent.booked else f"Question passed on: {agent.call['handoff']}")
            if not agent.booked or agent.call["questions"] >= MOST_QUESTIONS:
                await say(agent.words + words("goodbye"))
                return
            prompt = agent.words + words("more")
        await say(words("thanks") + words("goodbye"))

    warming = asyncio.create_task(warm())
    before, misses, proposed = "", 0, ""
    place, asked = None, 0
    try:
        await agent.start()
        await choose_language()
        before = ("" if "Hindi" in voices else HELLO) + words("about")
        while True:
            if agent.call["language"] not in (None, *voices) and not agent.finished:
                await agent.reply("English please")
                before = ENGLISH_ONLY
            # Never ask the same thing forever. The app counts replies it couldn't use.
            here = (agent.call["step"], agent.call["details"], agent.call["offers"])
            asked, place = (asked + 1 if here == place else 1), here
            if not agent.finished and (asked > MOST_TRIES or agent.call["clarification_count"] >= 3):
                log("No progress on this question, so ending the call with a follow-up")
                proposed = ""
                await agent.reply("[no answer]")
            step = agent.call["step"]
            offered = agent.call["offer_date"] if agent.call["offer_hours"] else None
            question = agent.words
            if proposed:
                day = "" if not offered or NAMES_DAY.search(proposed) else (
                    words("on") + day_name(date.fromisoformat(offered), language()))
                question = words("heard").format(time=proposed.strip(" .") + day)
            elif offered:
                question += words("or_say")
            if agent.booked:
                log("Booked, so taking questions")
                await questions(before + question)
                return
            if agent.finished or step == "menu":
                await say(before + question)
            else:
                await say(before + question + (words("after_beep") if step == "problem" else ""), sound=beep())
            if agent.finished:
                log(f"Finished: {agent.call['handoff'] or agent.call['step']}")
                return
            heard = await line.listen()
            began = time.monotonic()
            text = await understand(heard, step)
            middle = time.monotonic()
            before = ""
            if not text:
                misses += 1
                before = words("unheard")
                if misses < 3:
                    continue
                text = "[no answer]"
            elif proposed and (text == "1" or RIGHT.match(text) and not has_time(text)):
                text = proposed
            elif proposed and (isinstance(heard, str) or WRONG.match(text) and not has_time(text)):
                proposed = ""
                continue
            elif step == "time" and isinstance(heard, bytes) and has_time(text) and not command(text):
                proposed = text  # The time decides the booking, so read it back first.
                continue
            misses, proposed = 0, ""
            await agent.reply(text)
            log(f"{'Key' if isinstance(heard, str) else 'Speech' if text != '[no answer]' else 'Silence'}: "
                f"speech to text {middle - began:.1f} s, agent {time.monotonic() - middle:.1f} s")
    except HungUp:
        log("The caller hung up")
        await agent.read()
        if not agent.finished:
            await agent.reply("[no answer]")  # Opens the usual follow-up in Reviews.
    except httpx.HTTPError as error:
        response = getattr(error, "response", None)
        reason = response.json().get("detail") if response is not None and response.status_code == 409 else ""
        log(f"The app refused or did not answer. {reason or type(error).__name__}")
        try:
            await say(words("opted_out" if "opted out" in reason else "trouble"))
        except HungUp:
            pass
    finally:
        warming.cancel()


class Outgoing:
    """Calls the customer when someone presses Call in the dashboard. One call at a time."""

    def __init__(self, http: httpx.AsyncClient, exotel: Exotel | None, problem: str = "", pause: float = 3,
                 hindi_problem: str = ""):
        self.http, self.exotel, self.problem, self.pause = http, exotel, problem, pause
        self.hindi_problem = hindi_problem
        self.busy, self.agent, self.sid = False, None, None
        self.answered, self.over = asyncio.Event(), asyncio.Event()

    def take(self, line: PhoneLine):
        """Return the agent if this connection is the call we placed."""
        # Exotel's documents don't say which side "from" is on an outgoing call, so match its call ID.
        # Without one, accept our own phone on either side while it is ringing.
        ours = self.agent and (self.sid and line.sid == self.sid
                               or self.exotel.phone in {line.caller, line.called})
        if not ours or self.answered.is_set():
            return None
        self.answered.set()
        return self.agent

    async def run(self):
        """Ask the app for work every second. This also tells the dashboard that we are running."""
        calling = None
        while True:
            try:
                response = await self.http.post("/api/phone/next", json={
                    "problem": self.problem, "hindi_problem": self.hindi_problem, "busy": self.busy})
                if response.raise_for_status().json()["id"]:
                    calling = asyncio.create_task(self.call(**response.json()))  # Keep a reference to the task.
            except (httpx.HTTPError, ValueError, KeyError):
                pass  # The app may be restarting.
            await asyncio.sleep(min(self.pause, 1))

    async def call(self, id: int, visit_id: str):
        async def report(status, message=""):
            log(f"Outgoing call: {message or status.replace('_', ' ')}")
            try:
                await self.http.post("/api/phone/progress", json={"id": id, "status": status, "message": message})
            except httpx.HTTPError:
                pass

        self.answered.clear()
        self.over.clear()
        self.sid, self.agent = None, Agent(self.http, visit_id)
        try:
            self.sid = await self.exotel.ring()
            await report("ringing")
            result = await self.wait_for_answer()
            if result == "answered":
                await report("answered")
                await self.over.wait()
                await report("ended")
            elif result in {"busy", "no-answer"}:
                await self.agent.start()
                await self.agent.reply("[no answer]")  # The same follow-up as the No answer button.
                await report("no_answer")
            elif result == "completed":
                await report("failed", "The phone was answered, but Exotel didn't connect the call to this computer. "
                                       "Check the link in the Voicebot applet.")
            else:
                await report("failed", "Exotel couldn't complete the call.")
        except ExotelError as error:
            await report("failed", str(error))
        except httpx.HTTPError as error:
            await report("failed", f"The app didn't save the result ({type(error).__name__}).")
        finally:
            self.agent = self.sid = None

    async def wait_for_answer(self) -> str:
        for _ in range(30):  # A minute and a half, longer than the phone rings.
            try:
                await asyncio.wait_for(self.answered.wait(), self.pause)
            except asyncio.TimeoutError:
                state = await self.exotel.status(self.sid) if self.sid else ""
                if not self.answered.is_set() and state in {"busy", "no-answer", "completed", "failed", "canceled"}:
                    return state
            if self.answered.is_set():
                return "answered"
        return "failed"


def phone_server(path: str, allowed: str, new_agent, voices, ears, outgoing: Outgoing | None = None):
    """Build the public side: one secret address, one allowed phone, one call at a time."""
    busy = asyncio.Lock()

    def screen(connection, request):
        if not secrets.compare_digest(urlsplit(request.path).path.rstrip("/").encode(), path.encode()):
            return connection.respond(404, "Not found\n")

    async def answer(socket):
        line = PhoneLine(socket)
        reader = asyncio.create_task(line.read())
        try:
            await asyncio.wait_for(line.started.wait(), 10)
            if busy.locked():
                return log("Refused a second call while one is active")
            placed = outgoing and outgoing.take(line)
            if not placed and line.caller != allowed:
                return log("Refused a call from a number that isn't allowed")
            async with busy:
                log("Call started")
                if outgoing:
                    outgoing.busy = True
                try:
                    await converse(line, placed or new_agent(), voices, ears)
                finally:
                    if outgoing:
                        outgoing.busy = False
                        outgoing.over.set()
        except asyncio.TimeoutError:
            log("A connection opened, but no call started")
        except Exception as error:
            log(f"The call stopped ({type(error).__name__})")
        finally:
            reader.cancel()  # Returning closes the socket, and Exotel moves on to Hangup.

    return serve(answer, "127.0.0.1", 0, process_request=screen, max_size=2 ** 20)


def settings() -> dict[str, str]:
    values = dotenv_values(Path(__file__).with_name(".env"), interpolate=False)
    names = ("GROQ_API_KEY", "PHONE_ALLOWED_CALLER", "PHONE_LINK_SECRET", "PHONE_ENGLISH_VOICE", *SETTINGS)
    return {name: (values.get(name) or os.getenv(name) or "").strip() for name in names}


async def prepare_calls(values: dict, phone: str) -> tuple[Exotel | None, str]:
    """Check the Exotel settings without ringing anyone. Returns the connection and any problem."""
    if missing := [name for name in SETTINGS if not values[name]]:
        return None, f"Add {', '.join(missing)} to backend/.env, then restart the phone program."
    if not values["EXOTEL_FLOW_ID"].isdigit() or last_digits(values["EXOTEL_NUMBER"]) in {"", phone}:
        return None, "Check EXOTEL_FLOW_ID (digits only) and EXOTEL_NUMBER (not your own phone) in backend/.env."
    exotel = Exotel(values, phone)
    try:
        await exotel.login()
    except ExotelError as error:
        return None, f"{error} Then restart the phone program."
    return exotel, ""


def prepare_voices(name: str = "") -> tuple[dict, str]:
    """Start both voices. English calls work without the Hindi one."""
    voices = {"English": english_voice(name)}
    voices["English"].say("Ready.")
    try:
        hindi = hindi_voice()
        hindi.say("नमस्ते")
    except NoVoice as error:
        return voices, str(error)
    except Exception:
        return voices, "The Hindi voice isn't working. Run python -m backend.voice to see why."
    return {**voices, "Hindi": hindi}, ""


async def main():
    options = argparse.ArgumentParser(description="Answer and place Exotel calls with the running DoorStepAI app.")
    options.add_argument("--visit", default="SR-1008", help="mock visit for calls that you make to the Exotel number")
    options.add_argument("--app", default="http://127.0.0.1:8000", help="address of the running app")
    options = options.parse_args()
    values = settings()
    key, secret = values["GROQ_API_KEY"], values["PHONE_LINK_SECRET"]
    allowed = last_digits(values["PHONE_ALLOWED_CALLER"])
    ngrok = shutil.which("ngrok")
    if not key or not allowed:
        sys.exit("Set GROQ_API_KEY and PHONE_ALLOWED_CALLER in backend/.env first.")
    if not ngrok or not shutil.which("powershell"):
        sys.exit("This needs ngrok and Windows PowerShell.")
    if secret and not re.fullmatch(r"[A-Za-z0-9_-]{20,}", secret):
        sys.exit("PHONE_LINK_SECRET needs at least 20 letters or digits. Leave it empty to get a new one.")

    async with httpx.AsyncClient(base_url=options.app, timeout=30, trust_env=False) as http:
        try:
            visits = (await http.get("/api/visits")).raise_for_status().json()
        except (httpx.HTTPError, ValueError):
            sys.exit(f"The app isn't answering at {options.app}. Start it first with npm.cmd run dev.")
        if options.visit not in {v["id"] for v in visits if v["language"]}:
            sys.exit("Choose a visit that has a booking language, such as SR-1008.")
        print("Preparing the voice and Groq. This can take 20 seconds.", flush=True)
        ears = GroqEars(key)
        try:
            voices, hindi_problem = await asyncio.to_thread(prepare_voices, values["PHONE_ENGLISH_VOICE"])
            sample = await asyncio.to_thread(voices["English"].say, "The motor is noisy.")
            await asyncio.to_thread(ears.hear, sample, "menu")
        except NoVoice as error:
            sys.exit(f"{error}. Check PHONE_ENGLISH_VOICE in backend/.env, or leave it empty.")
        except Exception as error:
            sys.exit(f"The voice or Groq isn't working ({type(error).__name__}).")

        exotel, problem = await prepare_calls(values, allowed)
        print(f"Call button: {problem or 'ready'}", flush=True)
        print(f"Hindi calls: {hindi_problem or 'ready'}", flush=True)
        outgoing = Outgoing(http, exotel, problem, hindi_problem=hindi_problem)
        path = "/" + (secret or secrets.token_hex(16))
        async with phone_server(path, allowed, lambda: Agent(http, options.visit), voices, ears, outgoing) as server:
            port = server.sockets[0].getsockname()[1]
            tunnel = await asyncio.create_subprocess_exec(
                ngrok, "http", f"http://127.0.0.1:{port}", "--log", "stdout", "--log-format", "logfmt",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            asking = None
            try:
                async for raw in tunnel.stdout:  # Keep reading, or ngrok would block.
                    line = raw.decode("utf-8", "replace")
                    if link := re.search(r'msg="started tunnel".*url=https://(\S+)', line):
                        print(f"\nReady to call. URL for Exotel's Voicebot applet:\n\nwss://{link[1]}{path}\n\n"
                              + ("This link stays the same, so paste it into Exotel only once.\n" if secret else
                                 "To keep this link, add this line to backend/.env and never share it:\n"
                                 f"PHONE_LINK_SECRET={path[1:]}\n")
                              + "Keep this window open. Press Ctrl+C to stop.\n", flush=True)
                        asking = asking or asyncio.create_task(outgoing.run())
                    for code in re.findall(r"ERR_NGROK_\d+", line):
                        log(f"ngrok reported {code}")
                print("ngrok stopped, so calls can't arrive.")
            finally:
                if asking:
                    asking.cancel()
                if tunnel.returncode is None:
                    tunnel.terminate()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Stopped. Calls can't connect until you start it again.")
