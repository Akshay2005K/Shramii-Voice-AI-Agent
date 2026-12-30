"""One graph run per customer reply. The versioned Call is the durable state.

Three agents share the graph: `calling` handles the 1, 2, 3 choice, `details` collects the
problem, landmark and time, and `decision` builds the schedule. The other nodes support them.
"""
import asyncio
import re
from unicodedata import normalize
from datetime import datetime, timedelta
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .dialogue import (CLOCK, DIGITS, GREETING, NAMED_NEXT_DAY, NAMED_TOMORROW, NEXT_DAY, PROMPTS, day_name,
                       detect_language, has_time, menu, question_answer, refuses)
from .models import Call, Language, Plan, Turn, Visit
from .understanding import FAQAnswer, Interpretation, interpret, invoke
from .faq import retrieve
from .details import CORRECTION, extract
from .scheduling import IST, Board, nearest_window, preferred_windows

HANDOFF = {
    "unknown": ("Unanswered question", "I don't have that information. I've requested human review.",
                "मेरे पास यह जानकारी नहीं है। मैंने मानव समीक्षा का अनुरोध किया है।"),
    "opt_out": ("Opt-out", "We will not call you again.", "हम आपको दोबारा कॉल नहीं करेंगे।"),
    "human": ("Human requested", "Your request is queued for human review.",
              "आपका अनुरोध मानव समीक्षा के लिए दर्ज किया गया है।"),
    "urgent": ("Urgent appliance issue", "This sounds urgent. Please stop using the appliance. If it's safe, switch it off and unplug it. "
               "I've flagged this for human review.",
               "यह गंभीर समस्या लगती है। कृपया उपकरण का इस्तेमाल बंद करें। अगर सुरक्षित हो, तो उसे बंद करके प्लग निकाल दें। "
               "इसे तुरंत मानव समीक्षा के लिए दर्ज किया गया है।"),
    "unclear": ("Repeated unclear replies", "I couldn't confirm that. I've requested human review.",
                "मैं इसकी पुष्टि नहीं कर पाया। मानव समीक्षा का अनुरोध किया गया है।"),
    "cost": ("Unknown repair price", "I don't have a repair estimate. I've requested human review.",
             "मेरे पास मरम्मत की कीमत नहीं है। मानव समीक्षा का अनुरोध किया गया है।"),
    "no_answer": ("No answer", "No answer recorded. Follow-up requested.",
                  "जवाब नहीं मिला। दोबारा संपर्क का अनुरोध दर्ज किया गया है।"),
    "incomplete": ("Details incomplete", "The call ended before I had all the details. Follow-up requested.",
                   "पूरी जानकारी मिलने से पहले कॉल खत्म हो गई। दोबारा संपर्क का अनुरोध दर्ज किया गया है।"),
}


class State(TypedDict, total=False):
    call: Call
    board: Board
    plan: Plan | None
    unsupported: str
    visit: Visit
    text: str
    detected: Language | None
    intent: str
    parsed: Interpretation | None
    prefix: str
    previous: dict[str, str]
    phone: bool
    slot: bool


# These run before any model call, so safety and consent never depend on Groq.
OPT_OUT = re.compile(
    r"\b(?:do not|don't|dont|never) (?:call|phone|ring|contact) (?:me|us)\b|\bstop (?:calling|phoning)\b"
    r"|\b(?:do not|don't|dont|never|stop) call(?:ing)?(?: (?:here|this number))?(?: (?:again|any ?more|ever))*$"
    r"|\b(?:remove|delete) (?:my|our|this) (?:phone )?number\b|\btake (?:me|my number) off\b"
    r"|\b(?:call|phone) (?:mat|na) (?:karo|karna|karein|kare|kijiye)\b|\b(?:mera )?number hata"
    r"|(?:कॉल|काल|फोन|फ़ोन) (?:मत|न|ना|नहीं) (?:करो|करना|करें|करे|करिए|करिये|कीजिए|कीजिये)|कॉल करना बंद"
    r"|नंबर हटा|डोंट कॉल|^opt out$")
URGENT = re.compile(
    r"\bburning\b|\bburnt (?:smell|odou?r)|\bsmells? (?:like |of )?(?:something )?burnt\b"
    r"|\b(?:sparks?|sparking|smoke|smoking|flames?)\b|\b(?:caught|catching|catches|on) fire\b"
    r"|\belectric(?:al)? shocks?\b|\b(?:got|gets?|gave|gives?|giving|getting) (?:me |us )?(?:an? )?shocks?\b(?! absorber)"
    r"|\belectrocut|\bjal(?:ne|i) ki (?:badbu|smell|boo)|\baag lag|\bdhua?an\b|\b(?:current|karant) (?:lag|maar)"
    r"|जलने की (?:गंध|बदबू|बू)|(?<![\u0900-\u097f])आग(?![\u0900-\u097f])|धुआँ|धुआं|धुँआ|धुंआ|चिंगारी"
    r"|करंट (?:लग|मार|आ)|बिजली का झटका|शॉर्ट सर्किट|जलने जैसी|जल गया है"
    r"|बर्निंग|स्मोक|स्पार्क|(?:शॉक|शाक) (?:लग|मार)")
AWAY = re.compile(
    r"\b(?:won't|wont|will not|can't|cant|cannot|not going to|not gonna|may not|might not) be (?:at |in )?(?:my )?home\b"
    r"|\b(?:nobody|no one|no-one)(?: will| is going to|'ll)? be (?:at )?home\b|\bnot (?:at )?home tomorrow\b"
    r"|\b(?:will|i'll|we'll|going to) be (?:away|out of (?:town|station))\b"
    r"|\bghar (?:par |pe |mein )?(?:koi )?nahi|घर (?:पर|में) (?:कोई )?नहीं")


def command(text: str) -> str | None:
    value = " ".join(normalize("NFC", text).casefold().replace("’", "'").translate(DIGITS).split()).strip(" .!?।")
    if OPT_OUT.search(value):
        return "opt_out"
    if URGENT.search(value):
        return "urgent"
    if value in {"human", "human agent", "talk to a human"} or re.search(
        r"(?:इंसान|व्यक्ति|आदमी|एजेंट|मैनेजर|कर्मचारी|किसी|कस्टमर केयर) से (?:मेरी )?बात|"
        r"\b(?:speak|talk|connect me) (?:to|with) (?:a |an )?(?:person|human|agent)\b", value
    ):
        return "human"
    if value == "[no answer]":
        return "no_answer"
    if re.search(r"\b(?:how much|repair cost|repair price|kitna kharcha|repair\b.*\bkitn[ai])\b|(?:कितना|कितने का) खर्च"
                 r"|(?:मरम्मत|रिपेयर|ठीक करने|ठीक कराने).*(?:कितन|खर्च)", value):
        return "cost"
    if AWAY.search(value):
        return "unavailable"
    for intent, pattern in (
        ("cancel", r"2|cancel(?: (?:my |the )?(?:booking|appointment|visit))?|cancel kar do|(?:(?:बुकिंग|विज़िट|विजिट) )?(?:रद्द|कैंसिल) कर(?: दो| दीजिए| दीजिये| दें|ना है|नी है)"),
        ("confirm", r"1|confirm(?: (?:my |the )?(?:booking|appointment|visit))?|yes|haan|(?:जी )?(?:हाँ|हां)(?: जी)?|पक्का|confirm kar do|(?:पुष्टि|कन्फर्म|कंफर्म) कर(?: दो| दीजिए| दीजिये| दें|ना है|नी है)"),
        ("reschedule", r"3|reschedule(?: (?:my |the )?(?:booking|appointment|visit))?|change (?:the )?time|time badal do|(?:समय|टाइम) बदल(?: दो| दीजिए| दीजिये| दें|ना है|वाना है)|रीशेड्यूल(?: कर(?: दो| दीजिए| दें|ना है))?"),
    ):
        if re.fullmatch(r"(?:please )?(?:" + pattern + r")(?: please)?", value):
            return intent
    return None


UNCERTAIN = re.compile(
    r"\b(?:not sure|no idea|don't know|do not know|dunno|pata nahi|malum nahi)\b"
    r"|पता नहीं|मालूम नहीं|नहीं जानता", re.I)
POWER_NOTE = re.compile(
    r"\b(?:power (?:issue|problem|cut|outage)|electricity (?:issue|problem|outage)|"
    r"no (?:power|electricity)|bijli (?:nahi|ki (?:problem|dikkat)))\b"
    r"|बिजली (?:नहीं|की (?:समस्या|दिक्कत))|पावर कट", re.I)
TOMORROW = re.compile(
    r"(?:can|could|will|would)\s+(?:you|(?:the |a |your )?technician)\s+"
    r"(?:please )?(?:come|visit|come over)(?: by)? tomorrow"
    r"|(?:is (?:my|the) (?:visit|appointment|booking)(?: scheduled)? (?:for )?tomorrow)"
    r"|(?:क्या )?(?:आप |टेक्नीशियन )?कल आ (?:सकते हैं|सकते हो|जाओगे)"
    r"|(?:kya )?(?:aap )?kal aa sakte (?:ho|hain)", re.I)


def tomorrow_question(text: str) -> str | None:
    """Return the separate symptom, or an empty string for a standalone schedule question."""
    match = TOMORROW.search(text.rstrip(" ?. !।"))
    if not match or text[match.end():].strip(" ?. !।"):
        return None
    note = text[:match.start()].strip(" .,!;।")
    if not note:
        return ""
    if POWER_NOTE.search(note) and "?" not in note and not has_time(note):
        return note
    return None


TIME_ONLY = re.compile(
    r"^(?:come |please |sometime |maybe |around |after |before |at |by |tomorrow |in the )*"
    r"(?:morning|afternoon|evening|lunch|noon|\d{1,2}(?::\d\d)?\s*(?:[ap]\.?m|baje|बजे))"
    r"(?:[, ]+(?:please|maybe|tomorrow))?[.! ]*$", re.I)


# "Can I get the 11 AM slot?" asks for a time. "Why did nobody come at 11 AM?" doesn't.
SLOT_WORDS = re.compile(
    r"^(?:(?:what|how) about )?(?:at )?\d{1,2}(?::\d\d)?\s*(?:[ap]\.?m\.?|baje|बजे)(?: slot)?$"
    r"|\b(?:what|how) about\b|\b(?:slot|available|free|vacant|possible|book|get|come|visit|change|move|shift|reschedule)\b"
    r"|\b(?:is|does|will|would) .*\b(?:ok|okay|fine|work)\b"
    r"|\b(?:aa sak|aa jao|mil sak|mileg|ho sak|chaleg|khali)|आ सक|आ जा|आइए|मिल सक|मिलेग|हो सक|चलेग|खाली|उपलब्ध|स्लॉट", re.I)
NOT_SLOT = re.compile(
    r"\b(?:why|who|did|didn't|was|were|came|started|stopped|cost|costs|price|fees?|charges?|pay|refund|kyon|kyun)\b"
    r"|क्यों|किसने|शुल्क|पैसे|आया|आए थे", re.I)
VAGUE_TIME = re.compile(
    r"(?:(?:please|can you|come|visit|sometime|some time|any ?time|maybe|perhaps|around|after|before|at|by|tomorrow|in the|the|"
    r"kal|shayad|कल|शायद|कभी|कभी भी)[, ]+)*"
    r"(?:morning|afternoon|evening|lunch|later|any ?time|sometime|(?:lunch|dopahar|dopeher) ke baad|subah|shaam|dopahar"
    r"|(?:लंच|दोपहर|शाम) के बाद|सुबह|दोपहर|शाम)(?: (?:में|को|mein|ko))?"
    r"(?:[, ]+(?:please|maybe|perhaps|tomorrow|shayad|शायद|कभी भी|आइए|आना|आ जाइए|aana|aaiye))*[.!?। ]*", re.I)


def slot_request(text):
    """Whether a reply asks for a visit at a named time, even when it is worded as a question."""
    value = text.replace("’", "'").strip(" .?？!।")
    return has_time(value) and bool(SLOT_WORDS.search(value)) and not NOT_SLOT.search(value)


def plausible_detail(field, value):
    """Reject non-answers and obvious wrong-field replies, including model output."""
    if UNCERTAIN.search(value.replace("’", "'")):
        return False
    if field == "time":
        return has_time(value)
    if TIME_ONLY.fullmatch(value) or not re.search(r"[^\W\d_]", value):
        return False
    if re.fullmatch(r"(?:hello|thanks?|thank you|hi|ok|okay|yes|yeah|no|anything|whatever|nothing|tomorrow|"
                    r"h+m+|u+h+|u+m+|e+r+|a+h+|acc?hh?a|theek hai|ji|"
                    r"good (?:morning|evening)|ठीक है|नमस्ते)[.! ]*", value, re.I):
        return False
    if field == "problem":
        return not re.search(r"^(?:near|opposite|beside|next to)\s|\b(?:what time|time slot)\b"
                             r"|के पास$|के सामने$", value, re.I)
    return not re.search(r"\b(?:leaking|not cooling|broken|motor noise|not working)\b|खराब है", value, re.I)


def acknowledgement(parsed, details, changed, hindi):
    """Accept only a short acknowledgement of verified fields, never model booking prose."""
    phrase = getattr(parsed, "acknowledgement", None)
    if not phrase or len(phrase) > 150:
        return ""
    keys = re.findall(r"\[(problem|time|landmark)\]", phrase)
    if not keys or sorted(keys) != sorted(changed):
        return ""
    frame = re.sub(r"\[(problem|time|landmark)\]", " ", phrase)
    allowed = ("धन्यवाद मैंने आपका आपकी आपके यह और भी नोट कर लिया ली है समस्या समय लैंडमार्क दर्ज विवरण"
               if hindi else "thanks thank you i i've have noted recorded got it your the and also as for "
               "landmark problem issue preferred time preference that updated details down")
    words = re.sub(r"[.,!।]", " ", frame.casefold().replace("’", "'")).split()
    if not words or not set(words).issubset(allowed.split()):
        return ""
    return re.sub(r"\[(problem|time|landmark)\]", lambda m: details[m[1]], phrase)


def next_day(call, slot, board):
    """Tomorrow doesn't suit. Try the day after, once."""
    if (call.offer_date or slot.service_date) == board.days[1]:
        return "refuse_slots"
    call.offer_date = board.days[1]
    return "list_slots"


def choose_slot(call, text, intent, slot, board):
    """Handle a key press, a refusal or a change of day. Anything else keeps its intent."""
    value = text.translate(DIGITS).strip(" .!।")
    hours = call.offer_hours
    if hours and (value.isdigit() or intent == "confirm"):
        number = int(value) if value.isdigit() else 1 if len(hours) == 1 else 0  # "Yes" needs a single slot.
        if 1 <= number <= len(hours):
            call.suggested_hour = hours[number - 1]
            return "accept_offer"
        return next_day(call, slot, board) if number == len(hours) + 1 else "unclear"
    if intent == "cancel" or CLOCK.search(value):
        return intent
    if intent == "decline_offer":
        return "list_slots"
    if intent == "unavailable":
        call.choice = "reschedule"
        return next_day(call, slot, board)
    if NAMED_NEXT_DAY.search(value) and call.offer_date == board.days[1]:
        return "list_slots"  # Already there, so repeat the list.
    if NEXT_DAY.search(value) or hours and (intent == "reschedule" or refuses(value)):
        return next_day(call, slot, board)
    if hours and NAMED_TOMORROW.search(value):
        call.offer_date = board.days[0]
        return "list_slots"
    return intent


VISIT_TIME = re.compile(r"\b(?:when|what time)\b.*\b(?:visit|appointment|booking|slot|technician|come|coming|arrive)\b"
                        r"|(?:कब|कितने बजे).*(?:आए|आओ|आएँ|आयें|आ रहे|है|होगी)|(?:विज़िट|विजिट|टेक्नीशियन|बुकिंग).*(?:कब|कितने बजे)", re.I)


def after_booking(intent, text):
    """The visit is booked, so only answer questions. Anything that needs a change goes to a person."""
    if intent in {"opt_out", "urgent", "human", "cost"}:
        return intent
    if intent in {"cancel", "reschedule", "unavailable"}:
        return "human"
    return "visit_question" if tomorrow_question(text) is not None or VISIT_TIME.search(text) else "question"


def one_line_reason(state: State) -> str:
    """Say in one line why the agent replied as it did. It is saved as the decision log."""
    call, intent, plan = state["call"], state["intent"], state.get("plan")
    if call.handoff:
        return call.handoff
    if plan and plan.decision:
        return plan.decision
    if not call.language:
        return "No language chosen yet. Asked for English or Hindi"
    asked = {"menu": "Menu repeated", "problem": "Asked for the problem", "landmark": "Asked for a landmark",
             "time": "Asked for a time slot"}.get(call.step, "Asked for more questions")
    if intent == "language":
        return f"Customer chose {call.language}. {asked}"
    if intent == "question":
        source = f"the FAQ ({call.faq_source})" if call.faq_source else "the booking details"
        return f"Answered from {source}"
    if intent == "visit_question":
        return "Answered with the booked visit time"
    if intent == "vague_time" or intent == "unclear" and call.step == "time" and not call.offer_hours:
        return f"No exact time given. {'Asked for a two-hour slot' if call.step == 'time' else asked}"
    if intent == "unclear":
        key = state["text"].translate(DIGITS).strip()
        return (f"Wrong key {key}. {asked}" if key.isdigit() and len(key) <= 4 else f"Unclear reply. {asked}")
    if call.suggested_hour is not None:
        return f"No slot matches the requested time. Offered {call.suggested_hour:02}:00"
    before = state.get("previous") or {}
    new = [k for k in ("problem", "landmark", "time") if k in call.details and call.details[k] != before.get(k)]
    lead = {"confirm": "Customer wants to keep the visit", "reschedule": "Customer wants another time",
            "unavailable": "Customer won't be home, so switched to rescheduling"}.get(intent)
    noted = "Noted the " + " and ".join(new) if new else None
    return ". ".join(filter(None, (lead, noted, asked)))


def build_agent(provider):
    async def understand(state: State):
        call = state["call"].model_copy(deep=True)
        text, appliance = state["text"], state["visit"].appliance
        language, request = detect_language(text)
        intent = command(text)
        if call.questions:
            call.understanding, call.provider, call.faq_source = "rules", None, None
            intent = after_booking(intent, text)
            if intent == "cost" and await asyncio.to_thread(retrieve, text, call.language, semantic=True, appliance=appliance):
                intent = "question"
            return {"call": call, "intent": intent, "parsed": None, "detected": language}
        if intent == "no_answer" and call.choice:
            intent = "incomplete"
        # Only an explicit reply to the immediately preceding offer can accept it.
        if call.suggested_hour is not None:
            if re.fullmatch(r"(?:yes(?: please)?|that works|keep it|haan|(?:जी )?(?:हाँ|हां)(?: जी)?|जी|ठीक है)[.!। ]*", text, re.I):
                intent = "accept_offer"
            elif re.fullmatch(r"(?:no(?: thanks)?|nahi|(?:जी )?नहीं)[.!। ]*", text, re.I):
                intent = "decline_offer"
            if intent != "accept_offer":
                call.suggested_hour = None
        board, slot = state["board"], state["board"].slots.get(call.visit_id)
        if call.offer_date and slot and call.offer_date not in board.days:
            call.offer_date, call.offer_hours = None, []  # The offer is from an earlier day.
        choosing = call.step == "time" and call.choice and slot
        if choosing and intent not in {"opt_out", "urgent", "human", "no_answer", "incomplete", "accept_offer"}:
            intent = choose_slot(call, text, intent, slot, board)
        parsed = None
        call.understanding = "rules"
        call.provider = None
        call.faq_source = None
        if not intent and call.language and tomorrow_question(text) is not None:
            intent = "visit_question"
        if intent == "cost" and await asyncio.to_thread(retrieve, text, language or call.language or "English", semantic=True,
                                                       appliance=appliance):
            intent = "question"
            language = language or call.language or "English"
        slot_asked = not intent and slot_request(text)
        if slot_asked and call.step == "menu" and slot:
            # Naming another time before pressing a key is a request to reschedule.
            same = preferred_windows(re.sub(r"\s+instead\b", "", text.rstrip(" ?？"), flags=re.I)) == [slot.hour] and not NEXT_DAY.search(text)
            intent = "confirm" if same else "reschedule"
        elif not intent and call.step in {"menu", "problem", "landmark"} and VAGUE_TIME.fullmatch(text):
            intent = "vague_time"
        elif not intent and not slot_asked and retrieve(text, language or call.language or "English", appliance=appliance):
            intent = "question"
            language = language or call.language or "English"
        if not intent and request:
            intent = "language"
        elif not intent and text.translate(DIGITS).isdigit():
            intent = "unclear"
        elif not intent and not slot_asked and ("?" in text or (call.language and question_answer(text, call, state["visit"].area))):
            intent = "question"
        elif not intent and text.casefold().strip(".!?") in {"ok", "maybe", "not sure", "pata nahi", "no", "नहीं पता"}:
            intent = "unclear"
        elif not intent and call.step in {"problem", "landmark"} and UNCERTAIN.search(text.replace("’", "'")):
            intent = "unclear"
        elif (not intent and call.step in {"landmark", "time"} and POWER_NOTE.search(text)
              and not re.search(r"[,;]|\b(?:near|opposite|beside)\b|के पास", text, re.I)
              and not has_time(text) and not re.search(r"\b(?:no|not a|without) (?:power|electricity) (?:issue|problem|cut|outage)\b", text, re.I)):
            intent = "power_note"
        elif not intent and call.choice and TIME_ONLY.fullmatch(text) and has_time(text):
            intent = "free_text"
        elif not intent and provider:
            parsed, call.provider = await interpret(provider, call, text)
            call.understanding = "model" if parsed else "fallback"
            if parsed:
                language = language or parsed.language
                intent = parsed.intent
                # Require explicit commands before releasing a reservation or blocking a customer.
                if intent in {"cancel", "opt_out"}:
                    intent = "human"
                elif choosing and call.offer_hours and intent in {"unavailable", "reschedule"} and not has_time(text):
                    intent = next_day(call, slot, board)
                if slot_asked and intent in {"question", "unclear", "confirm", "reschedule"}:
                    intent = "details"
        if state.get("phone") and not request:
            language = call.language
        if language and (request or language != call.language):
            call.language = language
            call.source = "Requested" if request else "Detected"
        return {"call": call, "intent": intent or "free_text", "parsed": parsed, "detected": language,
                "slot": bool(slot_asked)}

    def route(state: State):
        intent = state["intent"]
        if intent in {"list_slots", "refuse_slots"}:
            return "decision"
        if intent == "visit_question":
            return "visit_question"
        if intent in HANDOFF and intent != "unclear":
            return "handoff"
        if intent == "question":
            return "faq"
        if intent in {"language", "unclear", "vague_time"} or not state["call"].language:
            return "clarify"
        if state["call"].step == "menu" or intent in {"cancel", "reschedule", "unavailable"}:
            return "calling"
        if intent == "confirm" and not state.get("parsed"):
            return "clarify"
        return "details"

    def calling(state: State):
        call, intent = state["call"], state["intent"]
        if intent == "unavailable":
            intent = "reschedule"
        if intent not in {"confirm", "cancel", "reschedule"}:
            return {"intent": "unclear"}
        call.choice = intent
        call.clarification_count = 0
        if intent == "cancel":
            call.step = "cancelled"
            return {"call": call}
        if intent == "reschedule":
            call.details.pop("time", None)
        call.step = "problem"
        return {"call": call, "prefix": "" if state.get("slot") else PROMPTS[call.language][intent]}

    def details(state: State):
        call, parsed = state["call"], state["parsed"]
        before = call.details.copy()
        if state["intent"] == "accept_offer":
            hour = call.suggested_hour
            call.suggested_hour = None
            call.details["time"] = f"{hour:02}:00"
            return {"call": call, "previous": before}
        if state["intent"] == "power_note":
            note = state["text"].strip()
            problem = call.details.get("problem", "")
            if note.casefold() not in problem.casefold():
                call.details["problem"] = "; ".join(filter(None, (problem, note)))
            call.clarification_count = 0
            return {"call": call, "previous": before, "prefix": PROMPTS[call.language]["power_note"]}
        text = state["text"]
        prefix = state.get("prefix", "")
        unsupported = ""
        if has_time(text) and state["board"].slots.get(call.visit_id):
            if NEXT_DAY.search(text):
                call.offer_date = state["board"].days[1]
            elif NAMED_TOMORROW.search(text):
                call.offer_date = state["board"].days[0]
        if parsed or state.get("slot") or state["intent"] == "free_text":
            if state.get("slot"):
                text = re.sub(r"\s+instead\b", "", text, flags=re.I).rstrip(" ?？")
            fields = extract(text, parsed, call.step)
            for key, value in fields.items():
                if not plausible_detail(key, value):
                    continue
                if key == "time" and not preferred_windows(value):
                    unsupported = value
                    # An unsupported interval is not permission to book a wider slot.
                    call.details.pop("time", None)
                    prefix = "" if call.offer_hours else PROMPTS[call.language]["clarify"]
                    continue
                if key == "problem" and key in before and not CORRECTION.match(text):
                    if value.casefold() in before[key].casefold():
                        continue
                    value = before[key] + "; " + value
                call.details[key] = value
        return {"call": call, "prefix": prefix, "previous": before, "unsupported": unsupported}

    def next_question(state: State):
        call = state["call"]
        before = state["previous"]
        prefix = state.get("prefix", "")
        call.step = next((k for k in ("problem", "landmark", "time") if k not in call.details), "done")
        slot = state["board"].slots.get(call.visit_id)
        if call.step == "time" and slot and state.get("unsupported") and not call.offer_hours:
            call.suggested_hour = nearest_window(
                state["unsupported"], state["board"].options(call, call.offer_date), slot.hour)
        if call.details != before:
            call.clarification_count = 0
            changed = [k for k in call.details if call.details[k] != before.get(k)]
            if changed and not prefix and call.step != "done":
                hindi = call.language == "Hindi"
                names = ({"problem": "समस्या", "landmark": "लैंडमार्क", "time": "समय"} if hindi else
                         {"problem": "Problem", "landmark": "Landmark", "time": "Preferred time"})
                summary = ", ".join(f"{names[k]} — {call.details[k]}" for k in changed)
                prefix = acknowledgement(state.get("parsed"), call.details, changed, hindi)
                if not prefix:
                    prefix = ("नोट कर लिया। " if hindi else "Noted. ") + summary.rstrip(".।") + ("।" if hindi else ".")
        elif state["intent"] in {"free_text", "details", "unclear"}:
            return {"call": call, "intent": "unclear"}
        return {"call": call, "prefix": prefix}

    def visit_question(state: State):
        call = state["call"]
        slot = state["board"].slots.get(call.visit_id)
        hindi = call.language == "Hindi"
        note = tomorrow_question(state["text"])
        prefix = ""
        if note and call.choice:
            problem = call.details.get("problem", "")
            if note.casefold() not in problem.casefold():
                call.details["problem"] = "; ".join(filter(None, (problem, note)))
            if call.step == "problem":
                call.step = "landmark" if "landmark" not in call.details else "time"
            call.clarification_count = 0
            prefix = "बिजली की समस्या नोट कर ली है। " if hindi else "I've noted the power issue. "
        if not slot or not slot.service_date:
            return {"call": call, "intent": "unknown"}
        tomorrow = datetime.now(IST).date() + timedelta(days=1)
        window = f"{slot.hour:02}:00–{slot.hour+2:02}:00 IST"
        if slot.service_date == tomorrow:
            answer = (f"आपकी विज़िट कल {window} के लिए बुक है।" if hindi else
                      f"Yes, your visit is already scheduled for tomorrow, {window}.")
        else:
            answer = (f"आपकी बुकिंग {slot.service_date}, {window} की है। कल का समय पक्का नहीं है।" if hindi else
                      f"Your booking is for {slot.service_date}, {window}. Tomorrow isn't confirmed.")
        return {"call": call, "prefix": prefix + answer}

    async def faq(state: State):
        call = state["call"]
        language = call.language or "English"
        match = await asyncio.to_thread(retrieve, state["text"], language, semantic=True,
                                        appliance=state["visit"].appliance)
        if match:
            call.faq_source, answer = match
            if provider and call.faq_source not in {"general price", "repair price list"}:  # These match by rule.
                result = await invoke(provider, provider.faq_chain, {"policy": answer, "question": state["text"]})
                if isinstance(result, FAQAnswer) and result.answer is None:
                    return {"intent": "unknown", "call": call}
                # Never introduce prices or drop qualifications from the retrieved policy.
                if isinstance(result, FAQAnswer) and result.answer == answer:
                    call.provider, call.understanding = provider.name, "model"
                    answer = result.answer
                else:
                    call.understanding = "fallback"
            return {"call": call, "prefix": answer}
        if call.language:
            answer = question_answer(state["text"], call, state["visit"].area)
            if answer and answer != PROMPTS[language]["unknown"]:
                return {"prefix": answer}
        return {"intent": "unknown"}

    def decision(state: State):
        """Assign the slot and fill any vacancy, or offer the free slots. Always give one reason."""
        call = state["call"]
        plan = state["board"].plan(call, refused=state["intent"] == "refuse_slots")
        call.offer_hours = plan.offer_hours
        if plan.offer_hours:
            call.step, call.offer_date = "time", plan.offer_date
            call.details.pop("time", None)
            call.offers += 1
            call.clarification_count = 0
        else:
            call.decision = plan.decision
        return {"call": call, "plan": plan}

    def clarify(state: State):
        call, intent = state["call"], state["intent"]
        prefix = state.get("prefix", "")
        if call.language and intent == "unclear":
            call.clarification_count += 1
            if call.step == "time" and not call.offer_hours:
                prefix = PROMPTS[call.language]["clarify"]
        elif call.language and intent == "vague_time":
            call.clarification_count += 1
            prefix = PROMPTS[call.language]["vague_time"]
        return {"call": call, "prefix": prefix}

    def handoff(state: State):
        call = state["call"]
        plan = state.get("plan")
        if plan:  # The decision agent could not place the visit.
            call.handoff, call.step = plan.handoff, "done"
            return {"call": call}
        reason, en, hi = HANDOFF["unclear" if state["intent"] == "vague_time" else state["intent"]]
        call.handoff, call.step = reason, "done"
        if call.questions and state["intent"] != "opt_out":
            en, hi = en + " Your booking stays confirmed.", hi + " आपकी बुकिंग पक्की रहेगी।"
        return {"call": call, "prefix": hi if call.language == "Hindi" else en}

    def respond(state: State):
        call = state["call"]
        answer = state.get("prefix", "")
        plan = state.get("plan")
        if plan and plan.reply:
            answer = plan.reply
        elif call.suggested_hour is not None and not call.handoff:
            hour = call.suggested_hour
            board = state["board"]
            slot = board.slots[call.visit_id]
            day = call.offer_date or slot.service_date
            current = (day, hour) == (slot.service_date, slot.hour)
            window = f"{hour:02}:00–{hour+2:02}:00 IST"
            if day != board.days[0]:
                window = f"{day_name(day, call.language)}, {window}"
            landmark = call.details["landmark"]
            requested = state["unsupported"].strip(" .")
            if call.language == "Hindi":
                offer = f"क्या आप अपनी मौजूदा बुकिंग {window} रखना चाहेंगे?" if current else f"क्या {window} ठीक रहेगा?"
                answer = f"लैंडमार्क नोट कर लिया है — {landmark}। आपके अनुरोध ({requested}) के लिए दो घंटे का स्लॉट नहीं है। {offer}"
            else:
                offer = (f"Would you like to keep your current booking, {window}?" if current
                         else f"Would {window} work instead?")
                intro = acknowledgement(state.get("parsed"), call.details, ["landmark"], False)
                if not intro:
                    intro = f"I've noted the landmark — {landmark}."
                answer = f"{intro} We don't have a two-hour slot matching “{requested}”. {offer}"
        elif not call.handoff and not call.questions:
            if call.offer_hours:
                prompt = state["board"].listing(call, call.offer_hours, call.offer_date)
            elif call.language and call.step == "menu":
                prompt = menu(call.language, state["visit"].service_date)
            else:
                prompt = PROMPTS[call.language][call.step] if call.language else GREETING
            answer = (answer + " " + prompt).strip()
        call.reason = one_line_reason(state)
        call.version += 1
        call.turns.extend([Turn(role="customer", text=state["text"], language=state["detected"]),
                           Turn(role="agent", text=answer, language=call.language)])
        return {"call": call}

    def after_calling(state: State):
        if state["intent"] == "unclear":
            return "clarify"
        return "decision" if state["call"].step == "cancelled" else "details"

    graph = StateGraph(State)
    for node in (understand, calling, details, next_question, visit_question, faq, clarify, decision, handoff, respond):
        graph.add_node(node)
    graph.add_edge(START, "understand")
    graph.add_conditional_edges("understand", route, ["calling", "details", "visit_question", "faq", "clarify", "handoff", "decision"])
    graph.add_conditional_edges("visit_question", lambda s: "handoff" if s["intent"] == "unknown" else "respond",
                                ["handoff", "respond"])
    graph.add_conditional_edges("faq", lambda s: "handoff" if s["intent"] == "unknown" else "respond",
                                ["handoff", "respond"])
    graph.add_conditional_edges("calling", after_calling, ["details", "clarify", "decision"])
    graph.add_edge("details", "next_question")
    graph.add_conditional_edges("next_question", lambda s: "decision" if s["call"].step == "done" else "clarify",
                                ["decision", "clarify"])
    graph.add_conditional_edges("decision", lambda s: "handoff" if s["plan"].handoff else "respond",
                                ["handoff", "respond"])
    graph.add_conditional_edges("clarify", lambda s: "handoff" if s["intent"] in {"unclear", "vague_time"} and
                                s["call"].clarification_count >= 5 else "respond", ["handoff", "respond"])
    graph.add_edge("handoff", "respond")
    graph.add_edge("respond", END)
    return graph.compile()
