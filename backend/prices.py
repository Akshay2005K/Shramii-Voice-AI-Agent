"""Made-up repair prices for common problems. Anything not on the list goes to a person."""
import json
import re
from pathlib import Path

from .models import Language

LIST = json.loads(Path(__file__).with_name("prices.json").read_text(encoding="utf8"))
APPLIANCES, PROBLEMS = LIST["appliances"], LIST["problems"]


def has(words: str, text: str) -> bool:
    return bool(re.search(r"(?<![\w\u0900-\u097f])(?:" + words + r")(?![\w\u0900-\u097f])", text))


# "AC is leaking" reports a problem. "How much to fix a leaking AC?" asks for a price.
ASKS_PRICE = (r"how much(?! (?:time|longer|water|noise|gas|ice))|(?:cost|costs|price|prices|charges?|rate) (?:of|for|to)"
              r"|what .*(?:cost|costs|price|prices|charge|charges|rate)|(?:costs?|prices?|charges|rate)\\?"
              r"|kitn[aei] (?:kharch\w*|pais[ae]|lageg[ai]|lagenge|charge|ka|ki)|kya (?:price|rate|charge)"
              r"|कितन[ाेी] (?:का |की |के )?(?:खर्च|खर्चा|पैसा|पैसे|रुपये|रुपए|लगेगा|लगेंगे|लगेगी|चार्ज)|(?:क्या )?(?:कीमत|दाम|रेट)")
# Parts and other appliances are not on the list, even if a listed problem is mentioned too.
NOT_LISTED = (r"replac\w*|new|compressor|spare|parts?|pcb|circuit board|warranty|refund|insurance|insured|discount|guarantee"
              r"|free|tv|television|laptop|geyser|heater|fan|cooler|dishwasher|chimney|stove|hob|mixer|computer|phone"
              r"|वारंटी|रिफंड|पुर्जे|पुर्ज़े|कंप्रेसर|बदलन[ाेी]|बदलवान[ाेी]|मुफ्त|मुफ़्त|गीज़र|गीजर|पंखा|कूलर|टीवी|लैपटॉप")
# A question made only of these words doesn't name a problem, an appliance or a repair.
GENERAL = set((
    "how much does do did it this that the is will would be cost costs price prices charge charges fee fees rate rates pay "
    "i we you your have has to need what what's whats are total in all for and please can tell me ok okay so sir money rupees "
    "kitna kitne kitni paisa paise kharcha kharch lagega lagenge lagegi hai hoga honge aayega ayega ka ki ke kya mujhe dena padega "
    "कितना कितने कितनी पैसा पैसे खर्च खर्चा लगेगा लगेंगे लगेगी लगता लगते आएगा आयेगा होगा होगी होंगे है हैं देना देने पड़ेगा पड़ेंगे मुझे इसका "
    "इसकी इसके इसमें कुल रुपये रुपए कीमत दाम रेट चार्ज क्या का की के तो जी और").split())


def price_answer(text: str, language: Language, appliance: str | None) -> tuple[str, str] | None:
    """Answer a price question from the list, using the booked appliance unless the customer names one."""
    value = " ".join(text.casefold().replace("’", "'").split())
    if not has(ASKS_PRICE, value) or has(NOT_LISTED, value):
        return None
    hindi = language == "Hindi"
    words = re.findall(r"[a-z']+|[\u0900-\u0963]+|\d+", value)
    if set(words) <= GENERAL:
        return "general price", ("जाँच शुल्क ₹199 है। मरम्मत की कीमत समस्या पर निर्भर है।" if hindi
                                 else "The inspection fee is ₹199. The repair price depends on the problem.")
    named = [name for name, item in APPLIANCES.items() if has(item["words"], value)] or [appliance]
    problems = [key for key, item in PROBLEMS.items() if has(item["words"], value)]
    if len(named) != 1 or named[0] not in APPLIANCES or len(problems) != 1:
        return None
    item, problem = APPLIANCES[named[0]], PROBLEMS[problems[0]]
    price = item["prices"].get(problems[0])
    if not price:
        return None
    return "repair price list", (
        f"{item['hindi']} में {problem['hindi']}: मरम्मत की कीमत ₹{price} है। पुर्ज़ों का खर्च अलग है।" if hindi
        else f"Repairing {item['english']} that is {problem['english']} costs ₹{price}. Spare parts are extra.")
