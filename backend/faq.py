"""Small fictional service catalogue. Retrieve only unambiguous, approved answers."""
import re

from .models import Language


# Each entry contains search phrases and approved English and Hindi copy.
CATALOGUE = {
    "inspection": (
        ("inspection fee", "inspection charge", "visit fee", "visiting charge", "visit charge",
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
         "accept upi", "upi se", "भुगतान कैसे", "यूपीआई से"),
        "We accept UPI or cash after the visit.",
        "विज़िट के बाद आप यूपीआई या नकद भुगतान कर सकते हैं।",
    ),
    "slots": (
        ("have a slot", "slot available", "available slots", "time slots", "slot milega", "स्लॉट उपलब्ध"),
        "I can record a preferred time. Availability still needs confirmation.",
        "मैं आपकी पसंद का समय लिख सकता हूँ। उपलब्धता की पुष्टि बाकी है।",
    ),
}


def retrieve(text: str, language: Language) -> tuple[str, str] | None:
    value = " ".join(text.casefold().split())
    matches = []
    for source, (phrases, english, hindi) in CATALOGUE.items():
        if any(re.search(r"(?<!\w)" + re.escape(phrase) + r"s?(?!\w)", value) for phrase in phrases):
            matches.append((source, hindi if language == "Hindi" else english))
    return matches[0] if len(matches) == 1 else None
