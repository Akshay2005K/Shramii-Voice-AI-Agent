"""Small fictional service catalogue. Retrieve only unambiguous, approved answers."""
import re
from math import log

from .models import Language
from .semantic import semantic_scores


# Each entry contains search phrases and approved English and Hindi copy.
CATALOGUE = {
    "inspection": (
        ("visit cost", "visit ka charge", "checking charge", "inspection price", "inspection fee", "inspection charge", "visit fee", "visiting charge", "visit charge",
         "service call fee", "cost of inspection", "inspection cost", "जाँच शुल्क", "विजिट चार्ज"),
        "The inspection fee is ₹199. It excludes parts and repairs.",
        "जाँच शुल्क ₹199 है। इसमें पुर्ज़े और मरम्मत शामिल नहीं हैं।",
    ),
    "rescheduling": (
        ("rescheduling fee", "reschedule fee", "reschedule charge", "reschedule cost",
         "cost to reschedule", "reschedule free", "समय बदलने का शुल्क"),
        "Rescheduling is free. A new time depends on availability.",
        "समय बदलना मुफ़्त है। नया समय उपलब्धता पर निर्भर है।",
    ),
    "payment": (
        ("payment methods", "how can i pay", "how do i pay", "pay by upi", "pay with cash",
         "accept cash", "pay in cash", "accept upi", "upi se", "भुगतान कैसे", "यूपीआई से"),
        "We accept UPI or cash after the visit.",
        "विज़िट के बाद आप यूपीआई या नकद भुगतान कर सकते हैं।",
    ),
    "slots": (
        ("have a slot", "slot available", "available slots", "time slots", "slot milega", "स्लॉट उपलब्ध"),
        "I can record a preferred time. Availability still needs confirmation.",
        "मैं आपकी पसंद का समय लिख सकता हूँ। उपलब्धता की पुष्टि बाकी है।",
    ),
}


# Rank the tiny bilingual corpus in memory. IDF downweights words shared by
# multiple topics. Compare against each alias so short paraphrases still match.
ALIASES = {
    "prices": "fee", "price": "fee", "cost": "fee", "charges": "fee", "charge": "fee",
    "fees": "fee", "costs": "fee", "pricing": "fee", "checking": "inspection",
    "paying": "pay", "rescheduling": "reschedule", "slots": "slot", "payments": "payment",
}
STOP = set("a an the my your to for of can could you i is are what how do does by with please much".split())


def terms(text: str) -> set[str]:
    words = re.findall(r"[a-z]+|[\u0900-\u0963]+", text.casefold())
    return {ALIASES.get(word, word) for word in words if word not in STOP}


INDEX = {topic: [terms(q) for q in phrases] for topic, (phrases, _, _) in CATALOGUE.items()}
DOCS = [set.union(*aliases) for aliases in INDEX.values()]
WEIGHTS = {term: 1 + log((len(DOCS)+1)/(1+sum(term in doc for doc in DOCS)))
           for term in set.union(*DOCS)}


def score(query: set[str], alias: set[str]) -> float:
    overlap = query & alias
    if len(overlap) < 2:
        return 0
    return sum(WEIGHTS[t] for t in overlap) / sum(WEIGHTS.get(t, 1) for t in query | alias)


def retrieve(text: str, language: Language, *, semantic=False) -> tuple[str, str] | None:
    value = " ".join(text.casefold().split())
    if re.search(r"repair (?:cost|price|charge)|cost of (?:the )?repair|warranty|refund|"
                 r"\b(?:parts?|fixing|cancel(?:led|ing|ling|lation)?|insurance|insured|discount|guarantee)\b|"
                 r"वारंटी|पुर्जे|रिफंड|"
                 r"repair.*(?:free|how much)|(?:free|how much).*repair|मरम्मत.*(?:मुफ्त|फ्री|कितन)", value):
        return None
    matches = []
    for source, (phrases, english, hindi) in CATALOGUE.items():
        if any(re.search(r"(?<!\w)" + re.escape(phrase) + r"s?(?!\w)", value) for phrase in phrases):
            matches.append((source, hindi if language == "Hindi" else english))
    # Pair the subject with a pricing signal even when the words are far apart.
    price = re.search(r"\b(?:free|complimentary|pay|paid|costs?|fees?|charges?|charged|how much|"
                      r"muft|kitn[ai]|paisa|paise)\b|मुफ्त|मुफ़्त|फ्री|शुल्क|कितन|पैसे", value)
    if price and not re.search(r"\b(?:free slots?|pay (?:with|via|by|in)|payment methods?)\b", value):
        for source, subject in (
            ("inspection", r"\b(?:inspection|inspecting|checkup|checking|diagnostic)\b|जाँच|जांच|निरीक्षण"),
            ("rescheduling", r"\breschedul(?:e|ing)\b|change (?:the |my )?(?:time|slot|visit)|समय बदल"),
        ):
            if re.search(subject, value) and not any(key == source for key, _ in matches):
                _, english, hindi = CATALOGUE[source]
                matches.append((source, hindi if language == "Hindi" else english))
        if not matches and re.search(r"\b(?:visit|visiting)\b", value):
            _, english, hindi = CATALOGUE["inspection"]
            matches.append(("inspection", hindi if language == "Hindi" else english))
    if matches:
        return matches[0] if len(matches) == 1 else None
    query = terms(value)
    ranked = sorted(((max(score(query, alias) for alias in aliases), topic)
                     for topic, aliases in INDEX.items()), reverse=True)
    best, source = ranked[0]
    if best >= 0.6 and best - ranked[1][0] >= 0.15:
        return source, CATALOGUE[source][2 if language == "Hindi" else 1]
    if not semantic:
        return None
    dense = semantic_scores(value)
    # Require semantic evidence, then use lexical overlap to rerank close candidates.
    fused = sorted(((dense[key] + 0.25 * lexical, key) for lexical, key in ranked), reverse=True)
    best, source = fused[0]
    if dense[source] < 0.72 or best - fused[1][0] < 0.09:
        return None
    return source, CATALOGUE[source][2 if language == "Hindi" else 1]
