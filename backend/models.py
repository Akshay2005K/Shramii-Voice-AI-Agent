from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Language = Literal["English", "Hindi"]
Step = Literal["menu", "problem", "landmark", "time", "cancelled", "done"]


MOST_QUESTIONS = 3


class Customer(BaseModel):
    id: str
    name: str
    area: str
    language: Language | None = None
    opted_out: bool = False


class Visit(BaseModel):
    id: str
    customer_id: str
    customer: str
    area: str
    language: Language | None
    appliance: str
    hour: int = Field(ge=0, le=22)
    service_date: date | None = None


class Technician(BaseModel):
    id: str
    name: str


class Assignment(BaseModel):
    visit_id: str
    technician_id: str
    hour: int
    reason: str
    service_date: date | None = None
    finalized: bool = False


class Plan(BaseModel):
    """What the decision agent wants to do. Storage applies it only if the board is unchanged."""
    visit_id: str
    before: Assignment | None = None
    after: Assignment | None = None
    promoted: Visit | None = None
    offered: Assignment | None = None
    decision: str | None = None
    handoff: str | None = None
    reply: str | None = None
    offer_hours: list[int] = Field(default_factory=list)
    offer_date: date | None = None


class Escalation(BaseModel):
    visit_id: str
    reason: str


class VisitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    visit_id: str = Field(pattern=r"^SR-[0-9]{4}$")


class StartRequest(VisitRequest):
    # Omit to start or resume. Supply the version being replaced for a restart.
    restart_version: int | None = Field(default=None, ge=1)


class ReplyRequest(VisitRequest):
    version: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=500)
    phone: bool = False  # On the phone, only a clear request changes the language, not a stray word.

    @field_validator("text")
    @classmethod
    def nonblank(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("Enter a non-empty reply.")
        return text.strip()


class Turn(BaseModel):
    role: Literal["agent", "customer"]
    text: str
    language: Language | None


class Call(BaseModel):
    visit_id: str
    version: int = 0
    language: Language | None
    source: Literal["Booking", "Awaiting choice", "Requested", "Detected"]
    step: Step = "menu"
    choice: Literal["confirm", "cancel", "reschedule"] | None = None
    details: dict[Literal["problem", "landmark", "time"], str] = Field(default_factory=dict)
    turns: list[Turn]
    handoff: str | None = None
    clarification_count: int = 0
    suggested_hour: Literal[9, 11, 14, 16] | None = None
    # The free slots last read out, and the day under discussion. No day means the booked one.
    offer_hours: list[Literal[9, 11, 14, 16]] = Field(default_factory=list)
    offer_date: date | None = None
    offers: int = 0
    understanding: Literal["rules", "model", "fallback"] = "rules"
    provider: str | None = None  # Preserve historical snapshot labels.
    decision: str | None = None
    reason: str | None = None  # One line on why the agent gave its latest reply, for the decision log.
    faq_source: str | None = None
    questions: int = 0  # Asked after the booking, at most MOST_QUESTIONS.

    @property
    def takes_questions(self) -> bool:
        """The visit is booked and nobody has been asked to follow up."""
        return self.step == "done" and bool(self.decision) and not self.handoff and self.questions < MOST_QUESTIONS
