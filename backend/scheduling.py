"""Shared scheduling policy for the in-memory simulator and PostgreSQL transaction."""
from datetime import datetime, timedelta, timezone
import re

from .data import TECHNICIANS, VISITS, WAITING
from .dialogue import DIGITS
from .models import Assignment, Call, Visit

WINDOWS = (9, 11, 14, 16)
BOOKING_REVIEWS = {"Requested slot full", "No matching service window",
                   "No active reservation", "No answer", "Repeated unclear replies"}
IST = timezone(timedelta(hours=5, minutes=30))


def requested_minutes(text: str) -> list[int]:
    """Parse the requested start and optional end without rounding to a service slot."""
    value = text.casefold().translate(DIGITS).replace(".", "").strip()
    if re.search(r"\b(?:maybe|around|instead|except|not|or|today|day after tomorrow)\b|शायद|परसों", value):
        return []
    for hour, names in enumerate(("ek एक", "do दो", "teen तीन", "char chaar चार", "paanch पाँच पांच",
                                  "chhe छह", "saat सात", "aath आठ", "nau नौ", "das दस",
                                  "gyarah ग्यारह", "barah बारह"), 1):
        for word in names.split():
            value = re.sub(r"(?<!\w)" + word + r"(?=\s*(?:baje|बजे))", str(hour), value)
    value = re.sub(r"\bnoon\b", "12 pm", value)
    times = re.findall(r"(?<!\d)(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?!\d)", value)
    if not 1 <= len(times) <= 2:
        return []
    minutes = []
    for h, m, suffix in times:
        hour = int(h)
        if (suffix and not 1 <= hour <= 12) or hour > 23 or int(m or 0) > 59:
            return []
        if suffix:
            hour = hour % 12 + (12 if suffix == "pm" else 0)
        elif 1 <= hour <= 6 and not m and not re.search("सुबह|subah|morning", value):
            hour += 12
        minutes.append(hour * 60 + int(m or 0))
    return minutes


def preferred_windows(text: str) -> list[int]:
    """Accept only windows that satisfy the requested start or whole interval."""
    minutes = requested_minutes(text)
    if not minutes:
        return []
    value = text.casefold()
    start = minutes[0]
    if len(minutes) == 2:
        if not re.search(r"[-–—]|\b(?:to|se|and)\b|से", value):
            return []
        return [h for h in WINDOWS if start <= h*60 and (h+2)*60 <= minutes[1]]
    if re.search(r"\b(?:before|pehle|by)\b|पहले", value):
        return [h for h in WINDOWS if (h+2)*60 <= start]
    if re.search(r"\b(?:after|baad|from)\b|बाद|से", value):
        return [h for h in WINDOWS if h*60 >= start]
    return [h for h in WINDOWS if h*60 == start]


def nearest_window(request: str, available: list[int], current: int) -> int | None:
    minutes = requested_minutes(request)
    if not available or not minutes or (len(minutes) == 2 and minutes[0] >= minutes[1]):
        return None
    return min(available, key=lambda hour: (abs(hour * 60 - minutes[0]), hour != current, hour))


class Board:
    def __init__(self, rows, waiting, technicians):
        self.slots = {row.visit_id: row for row in rows}
        self.waiting = waiting
        self.technicians = technicians

    @classmethod
    def demo(cls):
        day = datetime.now(IST).date() + timedelta(days=1)
        techs = [t.id for t in TECHNICIANS]
        rows = [Assignment(visit_id=v.id, technician_id=techs[i % len(techs)], hour=v.hour,
                           service_date=day, reason="Original booking") for i, v in enumerate(VISITS.values())]
        waiting = [dict(position=i, customer_id=f"W-{i}", customer=name, area=area, appliance=appliance)
                   for i, (name, area, appliance) in enumerate(WAITING, 1)]
        return cls(rows, waiting, techs)

    def options(self, call: Call) -> list[int]:
        old = self.slots.get(call.visit_id)
        if not old:
            return []
        busy = {(s.hour, s.technician_id) for s in self.slots.values()
                if s.service_date == old.service_date and s.visit_id != call.visit_id}
        return [h for h in WINDOWS if (call.choice != "reschedule" or h != old.hour)
                and any((h, t) not in busy for t in self.technicians)]

    def apply(self, call: Call) -> Visit | None:
        """Apply a terminal decision once, returning any promoted customer."""
        old = self.slots.get(call.visit_id)
        if call.handoff or call.step not in {"cancelled", "done"}:
            return None
        if call.step == "cancelled":
            call.decision = "Cancelled by customer"
            if not old:
                return None
            del self.slots[call.visit_id]
        else:
            if not old:
                self.review(call, "No active reservation")
                return None
            hours = preferred_windows(call.details.get("time", ""))
            if call.choice == "reschedule":
                hours = [h for h in hours if h != old.hour]
            elif old.hour in hours:
                hours = [old.hour]
            occupied = {(s.hour, s.technician_id) for s in self.slots.values()
                        if s.service_date == old.service_date and s.visit_id != call.visit_id}
            techs = sorted(self.technicians, key=lambda t: t != old.technician_id)
            match = next(((h, t) for h in hours for t in techs if (h, t) not in occupied), None)
            if not match:
                self.review(call, "Requested slot full" if hours else "No matching service window")
                alternatives = [f"{h:02}:00–{h+2:02}:00" for h in WINDOWS if h != old.hour
                                and any((h, t) not in occupied for t in techs)]
                if alternatives:
                    label = " अभी खाली समय: " if call.language == "Hindi" else " Currently open windows: "
                    call.turns[-1].text += label + ", ".join(alternatives) + " IST."
                return None
            hour, tech = match
            call.decision = "Confirmed original slot" if hour == old.hour else "Moved to preferred time"
            self.slots[call.visit_id] = old.model_copy(update=dict(
                technician_id=tech, hour=hour, finalized=True, reason=call.decision))
            window = f"{hour:02}:00–{hour+2:02}:00 IST"
            call.turns[-1].text = (f"आपकी विज़िट {window} के लिए तय हो गई है।" if call.language == "Hindi"
                                   else f"Your simulated visit is confirmed for {window}.")
            if hour == old.hour:
                return None
        if not self.waiting:
            return None
        row = self.waiting.pop(0)
        promoted = Visit(id=f"SR-{2000+row['position']}", customer_id=row["customer_id"],
                         customer=row["customer"], area=row["area"], appliance=row["appliance"],
                         hour=old.hour, language=row.get("language"))
        self.slots[promoted.id] = old.model_copy(update=dict(
            visit_id=promoted.id, finalized=False, reason=f"Waitlist #{row['position']} filled {call.visit_id} vacancy"))
        call.decision += f". Slot offered to {promoted.id}"
        return promoted

    @staticmethod
    def review(call, reason):
        call.handoff = reason
        call.turns[-1].text = (
            "यह समय तय नहीं हो सका। समीक्षा के लिए भेजा गया है।" if call.language == "Hindi"
            else "I couldn't confirm that time. I've requested human review without changing the schedule."
        )

