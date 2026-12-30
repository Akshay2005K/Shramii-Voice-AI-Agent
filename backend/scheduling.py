"""Shared scheduling policy for the in-memory simulator and PostgreSQL transaction."""
from datetime import datetime, timedelta, timezone
import re

from .data import TECHNICIANS, VISITS, WAITING
from .dialogue import DIGITS
from .models import Assignment, Call, Plan, Visit

WINDOWS = (9, 11, 14, 16)
BOOKING_REVIEWS = {"Requested slot full", "No matching service window",
                   "No active reservation", "No answer", "Details incomplete", "Repeated unclear replies"}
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


class ScheduleChanged(Exception):
    """The board moved on after a plan was made. Run the graph again on fresh data."""


class Board:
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

    def options(self, call: Call) -> list[int]:
        old = self.slots.get(call.visit_id)
        if not old:
            return []
        busy = {(s.hour, s.technician_id) for s in self.slots.values()
                if s.service_date == old.service_date and s.visit_id != call.visit_id}
        return [h for h in WINDOWS if (call.choice != "reschedule" or h != old.hour)
                and any((h, t) not in busy for t in self.technicians)]

    def plan(self, call: Call) -> Plan:
        """Decide the outcome of a finished call without changing the board."""
        old = self.slots.get(call.visit_id)
        hindi = call.language == "Hindi"
        if call.step == "cancelled":
            if not old:
                return Plan(visit_id=call.visit_id, decision="Cancelled by customer")
            return self.fill(Plan(visit_id=call.visit_id, before=old, decision="Cancelled by customer"))
        if not old:
            return self.review(call, "No active reservation")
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
            alternatives = [f"{h:02}:00–{h+2:02}:00" for h in WINDOWS if h != old.hour
                            and any((h, t) not in occupied for t in techs)]
            return self.review(call, "Requested slot full" if hours else "No matching service window", alternatives)
        hour, tech = match
        decision = "Confirmed original slot" if hour == old.hour else "Moved to preferred time"
        window = f"{hour:02}:00–{hour+2:02}:00 IST"
        plan = Plan(visit_id=call.visit_id, before=old, decision=decision,
                    after=old.model_copy(update=dict(technician_id=tech, hour=hour, finalized=True, reason=decision)),
                    reply=f"आपकी विज़िट {window} के लिए तय हो गई है।" if hindi
                    else f"Your visit is confirmed for {window}.")
        return plan if hour == old.hour else self.fill(plan)

    def fill(self, plan: Plan) -> Plan:
        """Offer the freed slot to the first waiting customer."""
        if not self.waiting:
            return plan
        row, old = self.waiting[0], plan.before
        plan.promoted = Visit(id=f"SR-{2000+row['position']}", customer_id=row["customer_id"],
                              customer=row["customer"], area=row["area"], appliance=row["appliance"],
                              hour=old.hour, language=row.get("language"))
        plan.offered = old.model_copy(update=dict(
            visit_id=plan.promoted.id, finalized=False,
            reason=f"Waitlist #{row['position']} filled {plan.visit_id} vacancy"))
        plan.decision += f". Slot offered to {plan.promoted.id}"
        return plan

    def commit(self, plan: Plan) -> None:
        """Apply a plan only if the slots and the waiting list still match it."""
        if plan.handoff or not plan.before:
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

    @staticmethod
    def review(call: Call, reason: str, alternatives=()) -> Plan:
        hindi = call.language == "Hindi"
        reply = ("यह समय तय नहीं हो सका। समीक्षा के लिए भेजा गया है।" if hindi
                 else "I couldn't confirm that time. I've requested human review without changing the schedule.")
        if alternatives:
            reply += (" अभी खाली समय: " if hindi else " Currently open windows: ") + ", ".join(alternatives) + " IST."
        return Plan(visit_id=call.visit_id, handoff=reason, reply=reply)
