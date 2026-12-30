"""Ground model extractions and recover common multi-detail replies without a provider."""
import re
from collections.abc import Iterator

from .dialogue import has_time
from .understanding import Interpretation


PLACE = re.compile(
    r"\b(?:near|opposite|behind|beside|next to|landmark|ke paas|ke sannidhi)\b"
    r"|\b(?:temple|metro|station|gate|park|hospital|school|mall|mandir)\b"
    r"|के पास|के सामने|मंदिर|मेट्रो|स्टेशन|अस्पताल", re.I)
FAULT = re.compile(
    r"\b(?:noise|noisy|leak(?:s|ing)?|broken|not (?:cooling|working|starting|spinning|heating)"
    r"|won't start|power (?:issue|cut)|cooling nahi|kharab|awaaz)\b"
    r"|खराब|आवाज़|आवाज|नहीं (?:चल|कर|हो)|लीक", re.I)
CORRECTION = re.compile(r"^(?:actually|correction|instead|make it|change (?:it|the time) to|बल्कि)[,: ]+", re.I)
SEPARATOR = re.compile(
    r"[,;।\n]+|(?<=[a-z])(?<!\d [ap]\.m)(?<!\d[ap]\.m)\.\s+|\s+(?:and|aur|और)\s+"
    r"|\s+(?=(?:near|opposite|behind|beside|next to|I prefer|between)\s+)"
    r"|\s+(?=(?:at|after|before|from|by)\s+\d)"
    r"|\s+(?=\d{1,2}\s*(?:am|pm|baje|बजे))", re.I)


def clauses(text: str) -> Iterator[str]:
    # Keep time ranges and qualifiers together, including "between 9 and 11".
    start = 0
    for match in SEPARATOR.finditer(text):
        left = text[start:match.start()].strip()
        right = text[match.end():]
        if re.search(r"(?:\b(?:after|before|at|between|from|to|by|prefer|and|se)|से|बाद|शाम|सुबह)$", left, re.I):
            continue
        if re.search(r"\d(?:\s*(?:am|pm|बजे))?$", left, re.I) and re.match(r"\d", right):
            continue
        if left:
            yield left
        start = match.end()
    if tail := text[start:].strip():
        yield tail


def extract(text: str, parsed: Interpretation | None, step: str) -> dict[str, str]:
    """Only supplement Groq with explicit signals. Bare answers need a pending field."""
    fields = {k: getattr(parsed, k) for k in ("problem", "landmark", "time")
              if parsed and getattr(parsed, k)}
    parts = list(clauses(CORRECTION.sub("", text)))
    times = []
    for index, part in enumerate(parts):
        part = re.sub(r"^(?:and|aur|और)\s+", "", part, flags=re.I)
        if has_time(part):
            # A symptom onset is not a request for a technician at that time.
            if index and re.match(r"at\b", part, re.I) and re.search(
                r"\b(?:started|stopped|broke|failed|began|since)\b", parts[index - 1], re.I
            ):
                fields.setdefault("problem", parts[index - 1] + " " + part)
                continue
            times.append(part)
        elif PLACE.search(part) and not FAULT.search(part):
            fields.setdefault("landmark", part)
        elif FAULT.search(part):
            fields.setdefault("problem", part)
    if not times:
        fields.pop("time", None)
    else:
        # Never turn "after 3 PM" into "3 PM" or select one of competing times.
        if len(times) != 1 or re.search(
            r"\b(?:maybe|sometime|not sure|not available|or|shayad|except|around|today|day after tomorrow)\b"
            r"|\b(?:not|avoid|can't|cannot)\s+(?:(?:at|after|before)\s+)?\d|शायद| या ", text, re.I
        ):
            fields.pop("time", None)
        else:
            fields["time"] = times[0]
    if not fields and not parsed and not times and len(parts) == 1 and not re.search(
        r"\b(?:maybe|sometime|around|after lunch|before lunch)\b|शायद", text, re.I
    ):
        fields[step] = parts[0]
    return fields
