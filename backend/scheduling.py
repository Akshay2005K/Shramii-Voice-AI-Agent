"""Shared scheduling policy for the in-memory simulator and PostgreSQL transaction."""
from datetime import date, datetime, timedelta
import re

from .data import TECHNICIANS, VISITS, WAITING
from .dialogue import DIGITS, IST, NEXT_DAY, day_name
from .models import Assignment, Call, Plan, Visit

WINDOWS = (9, 11, 14, 16)
MOST_OFFERS = 4  # Lists of free slots read out in one call before a human takes over.
BOOKING_REVIEWS = {"No suitable slot", "Requested slot full", "No matching service window",
                   "No active reservation", "No answer", "Details incomplete", "Repeated unclear replies"}


def hindi_part(minutes: int) -> str:
    """Write a time such as "साढ़े चार बजे" as a clock time. Visits run from morning to evening."""
    hour, minute = divmod(minutes, 60)
    return f"{hour}:{minute:02} {'am' if 7 <= hour <= 11 else 'pm'}"


def requested_minutes(text: str) -> list[int]:
    """Parse the requested start and optional end without rounding to a service slot."""
    value = NEXT_DAY.sub(" ", text.casefold().translate(DIGITS)).replace(".", "").strip()
    if re.search(r"\b(?:maybe|around|instead|except|not|or|today)\b|शायद", value):
        return []
    for hour, names in enumerate(("ek एक", "do दो", "teen तीन", "char chaar चार", "paanch पाँच पांच",
                                  "chhe छह", "saat सात", "aath आठ", "nau नौ", "das दस",
                                  "gyarah ग्यारह", "barah बारह"), 1):
        for word in names.split():
            value = re.sub(r"(?<!\w)" + word + r"(?=\s*(?:baje|बजे|(?:se|से)\s+\S+\s+(?:baje|बजे)))", str(hour), value)
    value = re.sub(r"\bnoon\b", "12 pm", value)
    for word, shift in (("साढ़े", 30), ("साढे", 30), ("सवा", 15), ("पौने", -15)):  # Half past, quarter past, quarter to.
        value = re.sub(word + r"\s+(\d{1,2})\s*बजे", lambda m: hindi_part(int(m[1]) * 60 + shift), value)
    value = re.sub("डेढ़ बजे", hindi_part(90), re.sub("ढाई बजे", hindi_part(150), value))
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
        elif 7 <= hour <= 11 and re.search(r"शाम|रात|\b(?:shaam|raat|evening|night)\b", value):
            hour += 12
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


class ScheduleChanged(Exception):
    """The board moved on after a plan was made. Run the graph again on fresh data."""


def window(hour: int) -> str:
    return f"{hour:02}:00–{hour+2:02}:00"


class Board:
    """Tomorrow's schedule, plus the day after it for customers whom tomorrow doesn't suit."""

    def __repr__(self):  # Shown in LangSmith traces.
        return f"Board({len(self.slots)} reservations, {len(self.waiting)} waiting)"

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

    @property
    def days(self) -> list[date]:
        first = min(s.service_date for s in self.slots.values())
        return [first, first + timedelta(days=1)]

    def occupied(self, call: Call, day: date) -> set[tuple[int, str]]:
        return {(s.hour, s.technician_id) for s in self.slots.values()
                if s.service_date == day and s.visit_id != call.visit_id}

    def options(self, call: Call, day: date | None = None) -> list[int]:
        old = self.slots.get(call.visit_id)
        if not old:
            return []
        day = day or old.service_date
        busy = self.occupied(call, day)
        return [h for h in WINDOWS
                if (call.choice != "reschedule" or (day, h) != (old.service_date, old.hour))
                and any((h, t) not in busy for t in self.technicians)]

    def plan(self, call: Call, refused: bool = False) -> Plan:
        """Decide the outcome of a call without changing the board. A full slot leads to an offer."""
        old = self.slots.get(call.visit_id)
        hindi = call.language == "Hindi"
        if call.step == "cancelled":
            if not old:
                return Plan(visit_id=call.visit_id, decision="Cancelled by customer")
            return self.fill(Plan(visit_id=call.visit_id, before=old, decision="Cancelled by customer"))
        if not old:
            return self.review(call, "No active reservation")
        if refused:
            return self.review(call, "No suitable slot", old)
        day = call.offer_date or old.service_date
        same_day = day == old.service_date
        hours = preferred_windows(call.details.get("time", ""))
        if call.offers and same_day and hours == [old.hour]:
            pass  # They heard what is free and would rather keep their booking.
        elif same_day and call.choice == "reschedule":
            hours = [h for h in hours if h != old.hour]
        elif same_day and old.hour in hours:
            hours = [old.hour]
        occupied = self.occupied(call, day)
        techs = sorted(self.technicians, key=lambda t: t != old.technician_id)
        match = next(((h, t) for h in hours for t in techs if (h, t) not in occupied), None)
        if not match:
            return self.offer(call, old, day, hours)
        hour, tech = match
        kept = same_day and hour == old.hour
        decision = ("Confirmed original slot" if kept else "Moved to preferred time" if same_day
                    else f"Moved to {day_name(day, 'English')}")
        time = window(hour) + " IST"
        if day != self.days[0]:
            time = f"{day_name(day, call.language)}, {time}"
        plan = Plan(visit_id=call.visit_id, before=old, decision=decision,
                    after=old.model_copy(update=dict(technician_id=tech, hour=hour, service_date=day,
                                                     finalized=True, reason=decision)),
                    reply=f"आपकी विज़िट {time} के लिए तय हो गई है।" if hindi
                    else f"Your visit is confirmed for {time}.")
        return plan if kept else self.fill(plan)

    def offer(self, call: Call, old: Assignment, day: date, wanted: list[int]) -> Plan:
        """List the free slots on this day, or on the next one if this day has none."""
        hindi = call.language == "Hindi"
        when = self.when(day, call.language)
        if len(wanted) == 1:
            lead = f"{window(wanted[0])} का स्लॉट {when} भर चुका है।" if hindi else f"{window(wanted[0])} is full {when}."
        elif call.details.get("time"):
            lead = f"यह समय {when} खाली नहीं है।" if hindi else f"That time isn't available {when}."
        else:
            lead = "कोई बात नहीं।" if hindi else "No problem."
        why = "Requested slot full" if wanted else "No matching service window" if call.details.get("time") else "Asked for other slots"
        for choice in [d for d in self.days if d >= day]:
            hours = self.options(call, choice)
            if hours and call.offers < MOST_OFFERS:
                if choice != day:
                    lead += f" {when} कोई स्लॉट खाली नहीं है।" if hindi else f" Nothing else is free {when}."
                return Plan(visit_id=call.visit_id, offer_hours=hours, offer_date=choice,
                            decision=f"{why}. Offered {len(hours)} free on {day_name(choice, 'English')}",
                            reply=f"{lead} {self.listing(call, hours, choice)}")
        return self.review(call, "No suitable slot", old)

    def when(self, day: date, language) -> str:
        if day == self.days[0]:
            return "कल" if language == "Hindi" else "tomorrow"
        return day_name(day, language) + " को" if language == "Hindi" else "on " + day_name(day, language)

    def listing(self, call: Call, hours: list[int], day: date) -> str:
        """Number the slots, so that a key press or a typed digit can choose one."""
        old, last = self.slots[call.visit_id], day == self.days[1]
        hindi = call.language == "Hindi"
        names = [window(h) + ((" (मौजूदा बुकिंग)" if hindi else " (your current booking)")
                              if (day, h) == (old.service_date, old.hour) else "") for h in hours]
        other = len(hours) + 1
        if hindi:
            heading = (day_name(day, "Hindi") if last else "कल") + " के खाली स्लॉट: "
            return (heading + ", ".join(f"{name} के लिए {i}" for i, name in enumerate(names, 1))
                    + (f", या कोई ठीक न हो तो {other} दबाएँ।" if last else f", या अगले दिन के लिए {other} दबाएँ।"))
        return (f"Free slots {self.when(day, 'English')}: press "
                + ", ".join(f"{i} for {name}" for i, name in enumerate(names, 1))
                + (f", or {other} if none of these suit you." if last else f", or {other} for the next day."))

    def fill(self, plan: Plan) -> Plan:
        """Offer the freed slot to the first waiting customer. They are waiting for tomorrow only."""
        if not self.waiting or plan.before.service_date != self.days[0]:
            return plan
        row, old = self.waiting[0], plan.before
        plan.promoted = Visit(id=f"SR-{2000+row['position']}", customer_id=row["customer_id"],
                              customer=row["customer"], area=row["area"], appliance=row["appliance"],
                              hour=old.hour, service_date=old.service_date, language=row.get("language"))
        plan.offered = old.model_copy(update=dict(
            visit_id=plan.promoted.id, finalized=False,
            reason=f"Waitlist #{row['position']} filled {plan.visit_id} vacancy"))
        plan.decision += f". Slot offered to {plan.promoted.id}"
        return plan

    def commit(self, plan: Plan) -> None:
        """Apply a plan only if the slots and the waiting list still match it."""
        if not plan.before:  # A handoff or an offer books nothing.
            return
        if self.slots.get(plan.visit_id) != plan.before:
            raise ScheduleChanged
        if plan.after and any(
            (s.service_date, s.hour, s.technician_id) ==
            (plan.after.service_date, plan.after.hour, plan.after.technician_id)
            for s in self.slots.values() if s.visit_id != plan.visit_id
        ):
            raise ScheduleChanged
        if plan.promoted and (not self.waiting or self.waiting[0]["customer_id"] != plan.promoted.customer_id):
            raise ScheduleChanged
        if plan.after:
            self.slots[plan.visit_id] = plan.after
        else:
            del self.slots[plan.visit_id]
        if plan.promoted:
            self.waiting.pop(0)
            self.slots[plan.promoted.id] = plan.offered

    def review(self, call: Call, reason: str, old: Assignment | None = None) -> Plan:
        """Ask a human, and leave the booking as it is."""
        if old:
            slot = f"{self.when(old.service_date, call.language)} {window(old.hour)}"
            reply = (f"मैंने मानव समीक्षा का अनुरोध किया है। आपकी मौजूदा बुकिंग {slot} IST बनी रहेगी।"
                     if call.language == "Hindi" else
                     f"I've requested human review to find you a time. Your current booking, {slot} IST, stays as it is.")
        else:
            reply = ("आपकी कोई सक्रिय बुकिंग नहीं मिली। समीक्षा के लिए भेजा गया है।" if call.language == "Hindi"
                     else "I couldn't find an active booking. I've requested human review.")
        return Plan(visit_id=call.visit_id, handoff=reason, reply=reply)
