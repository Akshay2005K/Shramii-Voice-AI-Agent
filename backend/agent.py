"""One graph run per customer reply. The versioned Call is the durable state."""
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .dialogue import DIGITS, GREETING, PROMPTS, detect_language, has_time, question_answer
from .models import Call, Language, Turn, Visit
from .understanding import FAQAnswer, Interpretation, interpret, invoke
from .faq import retrieve

HANDOFF = {
    "unknown": ("Unanswered question", "I don't have that information. I've requested human review.",
                "मेरे पास यह जानकारी नहीं है। मैंने मानव समीक्षा का अनुरोध किया है।"),
    "opt_out": ("Opt-out", "We will not call you again.", "हम आपको दोबारा कॉल नहीं करेंगे।"),
    "human": ("Human requested", "Your request is queued for human review.",
              "आपका अनुरोध मानव समीक्षा के लिए दर्ज किया गया है।"),
    "urgent": ("Urgent appliance issue", "This sounds urgent. I've flagged it for human review.",
               "यह गंभीर समस्या लगती है। इसे तुरंत मानव समीक्षा के लिए दर्ज किया गया है।"),
    "unclear": ("Repeated unclear replies", "I couldn't confirm that. I've requested human review.",
                "मैं इसकी पुष्टि नहीं कर पाया। मानव समीक्षा का अनुरोध किया गया है।"),
    "cost": ("Unknown repair price", "I don't have a repair estimate. I've requested human review.",
             "मेरे पास मरम्मत की कीमत नहीं है। मानव समीक्षा का अनुरोध किया गया है।"),
    "no_answer": ("No answer", "No answer recorded. Follow-up requested.",
                  "जवाब नहीं मिला। दोबारा संपर्क का अनुरोध दर्ज किया गया है।"),
}


class State(TypedDict, total=False):
    call: Call
    visit: Visit
    text: str
    detected: Language | None
    intent: str
    parsed: Interpretation | None
    prefix: str


def command(text: str) -> str | None:
    value = " ".join(text.casefold().replace("’", "'").translate(DIGITS).split()).strip(" .!?।")
    if re.search(r"\b(?:do not|don't|never) call (?:me|us)\b|\bstop calling\b|"
                 r"\bcall mat (?:karo|karna)\b|कॉल मत (?:करो|करना)|फोन मत करो", value) or value == "opt out":
        return "opt_out"
    if re.search(r"burning (?:smell|odou?r)|smells? (?:like )?(?:burning|burnt)|\b(?:sparks?|sparking|smoke)\b|"
                 r"jalne ki (?:badbu|smell)|जलने की (?:गंध|बदबू)|धुआँ|धुआं|चिंगारी", value):
        return "urgent"
    if value in {"human", "human agent", "talk to a human", "इंसान से बात करनी है", "इंसान से बात करा दो"} or re.search(
        r"\b(?:speak|talk|connect me) (?:to|with) (?:a |an )?(?:person|human|agent)\b", value
    ):
        return "human"
    if value == "[no answer]":
        return "no_answer"
    if re.search(r"\b(?:how much|repair cost|repair price|kitna kharcha)\b|कितना खर्च", value):
        return "cost"
    if re.search(r"\b(?:won't|will not|can't|cannot) be (?:at )?home\b|ghar (?:par |pe )?nahi|घर पर नहीं", value):
        return "unavailable"
    for intent, pattern in (
        ("cancel", r"2|cancel(?: (?:my |the )?(?:booking|appointment|visit))?|cancel kar do|रद्द कर दो"),
        ("confirm", r"1|confirm(?: (?:my |the )?(?:booking|appointment|visit))?|yes|haan|हाँ|पक्का|confirm kar do"),
        ("reschedule", r"3|reschedule(?: (?:my |the )?(?:booking|appointment|visit))?|change (?:the )?time|time badal do|समय बदल दो"),
    ):
        if re.fullmatch(r"(?:please )?(?:" + pattern + r")(?: please)?", value):
            return intent
    return None


def build_agent(provider):
    async def understand(state: State):
        call = state["call"].model_copy(deep=True)
        text = state["text"]
        language, request = detect_language(text)
        intent = command(text)
        parsed = None
        call.understanding = "rules"
        call.provider = None
        call.faq_source = None
        if intent in {None, "cost"} and retrieve(text, language or call.language or "English"):
            intent = "question"
            language = language or call.language or "English"
        if not intent and request:
            intent = "language"
        elif not intent and text.translate(DIGITS).isdigit():
            intent = "unclear"
        elif not intent and ("?" in text or (call.language and question_answer(text, call, state["visit"].area))):
            intent = "question"
        elif not intent and text.casefold().strip(".!?") in {"ok", "maybe", "not sure", "pata nahi", "no", "नहीं पता"}:
            intent = "unclear"
        elif not intent and provider:
            parsed, call.provider = await interpret(provider, call, text)
            call.understanding = "model" if parsed else "fallback"
            if parsed:
                language = language or parsed.language
                intent = parsed.intent
                # Require explicit commands before releasing a reservation or blocking a customer.
                if intent in {"cancel", "opt_out"}:
                    intent = "human"
        if language and (request or language != call.language):
            call.language = language
            call.source = "Requested" if request else "Detected"
        return {"call": call, "intent": intent or "free_text", "parsed": parsed, "detected": language}

    def route(state: State):
        intent = state["intent"]
        if intent in HANDOFF and intent != "unclear":
            return "handoff"
        if intent == "question":
            return "faq"
        if intent in {"language", "unclear"} or not state["call"].language:
            return "decision"
        if state["call"].step == "menu" or intent in {"cancel", "reschedule", "unavailable"}:
            return "calling"
        if intent == "confirm":
            return "decision"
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
        return {"call": call, "prefix": PROMPTS[call.language][intent]}

    def details(state: State):
        call, parsed = state["call"], state["parsed"]
        before = call.details.copy()
        if parsed:
            for key in ("problem", "landmark", "time"):
                value = getattr(parsed, key)
                if value and (key != "time" or has_time(value) and has_time(state["text"])):
                    call.details[key] = value
        elif state["intent"] == "free_text":
            if call.step != "time" or has_time(state["text"]):
                call.details[call.step] = state["text"]
        call.step = next((k for k in ("problem", "landmark", "time") if k not in call.details), "done")
        if call.details != before:
            call.clarification_count = 0
        elif state["intent"] in {"free_text", "details", "unclear"}:
            return {"call": call, "intent": "unclear"}
        return {"call": call}

    async def faq(state: State):
        call = state["call"]
        language = call.language or "English"
        match = retrieve(state["text"], language)
        if match:
            call.faq_source, answer = match
            if provider:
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
        call, intent = state["call"], state["intent"]
        prefix = state.get("prefix", "")
        if call.language and intent == "unclear":
            call.clarification_count += 1
            if call.step == "time":
                prefix = PROMPTS[call.language]["clarify"]
        return {"call": call, "prefix": prefix}

    def handoff(state: State):
        call = state["call"]
        reason, en, hi = HANDOFF[state["intent"]]
        call.handoff, call.step = reason, "done"
        return {"call": call, "prefix": hi if call.language == "Hindi" else en}

    def respond(state: State):
        call = state["call"]
        answer = state.get("prefix", "")
        if not call.handoff:
            prompt = PROMPTS[call.language][call.step] if call.language else GREETING
            answer = (answer + " " + prompt).strip()
        call.version += 1
        call.turns.extend([Turn(role="customer", text=state["text"], language=state["detected"]),
                           Turn(role="agent", text=answer, language=call.language)])
        return {"call": call}

    graph = StateGraph(State)
    for node in (understand, calling, details, faq, decision, handoff, respond):
        graph.add_node(node)
    graph.add_edge(START, "understand")
    graph.add_conditional_edges("understand", route, ["calling", "details", "faq", "decision", "handoff"])
    graph.add_conditional_edges("faq", lambda s: "handoff" if s["intent"] == "unknown" else "respond",
                                ["handoff", "respond"])
    graph.add_conditional_edges("calling", lambda s: "details" if s["call"].choice and
                                s["call"].step != "cancelled" and s["intent"] != "unclear" else "decision",
                                ["details", "decision"])
    graph.add_edge("details", "decision")
    graph.add_conditional_edges("decision", lambda s: "handoff" if s["intent"] == "unclear" and
                                s["call"].clarification_count >= 5 else "respond", ["handoff", "respond"])
    graph.add_edge("handoff", "respond")
    graph.add_edge("respond", END)
    return graph.compile()
