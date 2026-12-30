"""An operator closes a review independently of the customer's booking and opt-out."""
from datetime import datetime, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .models import VisitRequest


class Change(VisitRequest):
    revision: int = Field(ge=1)
    action: Literal["claimed", "released", "resolved"]
    note: str = Field(default="", max_length=500)


class Review(BaseModel):
    model_config = ConfigDict(extra="ignore")
    visit_id: str
    reason: str
    revision: int
    owner_id: str | None = None
    opened_at: datetime


def validate_change(review: Review | None, change: Change, actor: str):
    if not review or review.revision != change.revision:
        raise HTTPException(409, "Review changed. Refresh the queue.")
    if change.action == "claimed":
        if review.owner_id:
            raise HTTPException(409, "Review already claimed.")
    elif review.owner_id != actor:
        raise HTTPException(403, "Only the assigned operator can update this review.")
    if change.action == "resolved" and not change.note.strip():
        raise HTTPException(422, "Describe how you resolved this case.")


class MemoryReviews:
    def __init__(self):
        self.open: dict[str, Review] = {}
        self.events = []

    def record(self, visit_id, reason, action, actor="system", note=None):
        revision = len(self.events) + 1
        now = datetime.now(timezone.utc)
        self.events.append(dict(id=revision, visit_id=visit_id, reason=reason, actor=actor,
                                action=action, note=note, recorded_at=now))
        if action == "opened":
            self.open[visit_id] = Review(visit_id=visit_id, reason=reason, opened_at=now, revision=revision)
        elif action in {"resolved", "booking_updated"}:
            del self.open[visit_id]
        else:
            review = self.open[visit_id]
            review.revision = revision
            review.owner_id = actor if action == "claimed" else None

    def change(self, change, actor):
        review = self.open.get(change.visit_id)
        validate_change(review, change, actor)
        self.record(change.visit_id, review.reason, change.action, actor, change.note.strip() or None)
