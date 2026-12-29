"""Deterministic conversation rules for the mock service, independent of HTTP."""

import re
import unicodedata

from .models import Call, Language, Turn, Visit

GREETING = "Hello! Would you prefer English or Hindi?\nनमस्ते! आप हिंदी में बात करना चाहेंगे या अंग्रेज़ी में?"
PROMPTS = {
    "English": {
        "menu": "Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule.",
        "problem": "What’s wrong with your appliance?",
        "landmark": "Which landmark is near your home?",
        "time": "What time slot would you prefer?",
        "clarify": "Please give a time or range, for example 10 AM to 12 PM.",
        "unknown": "I can’t answer that question from the booking details.",
        "done": "Thank you. I’ve recorded your details for this simulation.",
        "cancelled": "Your simulated visit has been cancelled.",
        "confirm": "Visit confirmed.",
        "reschedule": "I’ll collect the details for your new time.",
  },
    "Hindi": {
        "menu": "कल की विज़िट की पुष्टि के लिए 1 दबाएँ, रद्द करने के लिए 2 या समय बदलने के लिए 3 दबाएँ।",
        "problem": "आपके उपकरण में क्या समस्या है?",
        "landmark": "आपके घर के पास कौन-सी मशहूर जगह है?",
        "time": "आप किस समय विज़िट चाहेंगे?",
        "clarify": "कृपया समय बताइए, जैसे सुबह 10 से दोपहर 12 बजे तक।",
        "unknown": "बुकिंग की जानकारी से मैं इस सवाल का जवाब नहीं दे सकता।",
        "done": "धन्यवाद। इस अभ्यास के लिए आपकी जानकारी दर्ज कर ली गई है।",
        "cancelled": "इस अभ्यास में आपकी विज़िट रद्द कर दी गई है।",
        "confirm": "विज़िट की पुष्टि हो गई है।",
        "reschedule": "समय बदलने के लिए कुछ जानकारी चाहिए।",
  },
}

REQUEST = set((
    "please pls plz in to switch change back speak talk continue use prefer want language "
    "can could we you i would like me only let's lets respond reply rather now from on thanks "
    "mein mai main me se baat bol bolo boliye kijiye kije karo karein kar karna karni sakte hai hain chahiye kripya "
    "में बात बोल बोलो बोलिए कीजिए करो करें कर करनी करना सकते हैं है कृपया मुझे चाहिए भाषा बदल दीजिए"
).split())
HINDI = set((
    "namaste namaskar haan nahi nahin mera meri mere mujhe hum kal aap aapko tumko pata patha kya ghar paas wala wali "
    "mein hai hain hoon ho raha rahi kar kaam kharab paani pani aa rha rhi chahiye "
    "baje subah dopahar shaam aana kijiye karna theek badal"
).split())
ENGLISH = set((
    "hello hi yes please confirm cancel reschedule morning afternoon evening tomorrow today "
    "my our the an is are has have does not isn't doesn't working leaking broken cooling "
    "water making noise near next opposite behind beside after before between come prefer "
    "need want would like speak switch change time visit appointment will home it am pm lunch you know"
).split())
NAMES = {
    **dict.fromkeys(("hindi", "हिंदी", "हिन्दी"), "Hindi"),
    **dict.fromkeys(("english", "inglish", "angrezi", "अंग्रेजी", "अंग्रेज़ी", "इंग्लिश"), "English"),
}
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def detect_language(text: str) -> tuple[Language | None, bool]:
    """Return detected language and whether this turn is only a language request."""
    value = unicodedata.normalize("NFC", text.lower()).replace("’", "'")
    words = set(re.findall(r"[a-z'\u0900-\u0963]+", value))
    choices = {NAMES[w] for w in words if w in NAMES}
    if choices:
        if len(choices) > 1 or words & {"not", "don't", "nahi", "नहीं", "मत"}:
            return None, True
        if all(w in NAMES or w in REQUEST for w in words):
            return choices.pop(), True

    score = len(words & HINDI) - len(words & ENGLISH)
    score += 2 * sum("\u0900" <= w[0] <= "\u0963" for w in words if w not in NAMES)
    if abs(score) >= 2 or (len(words) == 1 and words & {
        "namaste", "namaskar", "hello", "hi", "haan", "yes", "confirm", "cancel", "reschedule",
    }):
        return ("Hindi" if score > 0 else "English"), False
    return None, False


def question_answer(text: str, call: Call, area: str) -> str | None:
    value = text.lower()
    question = re.search(
        r"[?？]|\bkya$|^(?:क्या|कब|कितन|कैसे|कौन|कहाँ)|क्या$|"
        r"^(?:what|when|where|why|how|who|which|can you|could you|do you|did you|will you|"
        r"is there|kya|kab|kitna|kaise)\b", value,
    )
    address = re.search(r"\b(?:address|adress|pata|patha|location)\b|पता|पते|एड्रेस|लोकेशन", value)
    if address and (question or re.search(
        r"\b(?:know|aapko|apko|tumko|tumhe|malum|maalum)\b|आपको|तुम्हें|मालूम", value,
    )):
        landmark = call.details.get("landmark")
        if call.language == "Hindi":
            answer = f"मेरे पास आपका पूरा पता नहीं है। बुकिंग का इलाका {area} है।"
            return answer + (f" आपने पास की जगह बताई थी “{landmark}”।" if landmark else "")
        answer = f"I don’t have your full address. The booking area is {area}."
        return answer + (f" You mentioned “{landmark}” as the landmark." if landmark else "")
    return PROMPTS[call.language]["unknown"] if question else None


def has_time(text: str) -> bool:
    value = text.lower().translate(DIGITS)
    if re.search(r"\b(?:maybe|sometime|unsure|not sure|not available|nahi|nahin|shayad)\b|शायद|नहीं", value):
        return False
    for hour, minute, suffix in re.findall(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m)?\b", value):
        if int(hour) > 23 or int(minute or 0) > 59 or (suffix and not 1 <= int(hour) <= 12):
            return False
    return bool(re.search(
        r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|"
        r"\b(?:[01]?\d|2[0-3])\s*(?:-|–|—|to|se|से|and)\s*(?:[01]?\d|2[0-3])\b|"
        r"(?:\b(?:0?[1-9]|1[0-2]|ek|do|teen|char|chaar|paanch|chhe|saat|aath|nau|das|gyarah|barah)"
        r"|एक|दो|तीन|चार|पाँच|पांच|छह|सात|आठ|नौ|दस|ग्यारह|बारह)\s*(?:[ap]\.?m\b|baje\b|बजे|o['’]clock\b)"
        r"|\bnoon\b|दोपहर बारह", value,
    ))


def opening(visit: Visit, version: int = 0) -> Call:
    language = visit.language
    text = PROMPTS[language]["menu"] if language else GREETING
    return Call(
        visit_id=visit.id, version=version, language=language,
        source="Booking" if language else "Awaiting choice",
        turns=[Turn(role="agent", text=text, language=language)],
    )


def advance(call: Call, text: str, visit: Visit) -> Call:
    """Copy the current snapshot so a subscriber never sees a partially processed reply."""
    new = call.model_copy(deep=True)
    new.version += 1
    language, request = detect_language(text)
    if language and (request or language != call.language):
        new.source = "Requested" if request else "Detected"
        new.language = language

    answer = GREETING
    if new.language:
        messages = PROMPTS[new.language]
        prefix = ""
        if call.language and not request:
            question = question_answer(text, new, visit.area)
            if question:
                prefix = question
            elif call.step == "time" and not has_time(text):
                prefix = messages["clarify"]
            elif call.step == "menu":
                key = text.translate(DIGITS)
                if key == "2":
                    new.choice, new.step = "cancel", "cancelled"
                elif key in ("1", "3"):
                    new.choice = "confirm" if key == "1" else "reschedule"
                    new.step = "problem"
                    prefix = messages[new.choice]
            else:
                new.details[call.step] = text
                new.step = {"problem": "landmark", "landmark": "time", "time": "done"}[call.step]
        answer = (prefix + " " + messages[new.step]).strip()

    new.turns.extend([
        Turn(role="customer", text=text, language=language),
        Turn(role="agent", text=answer, language=new.language),
    ])
    return new
