"""Validate and load one dispatch day into a fresh operator database via stdin."""
import argparse
from datetime import date, datetime, timedelta
import os
import sys
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator
from sqlalchemy import text

from .models import Language
from .scheduling import IST

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Person(Row):
    id: Label
    name: Label


class CustomerRow(Person):
    area: Label
    appliance: Label
    language: Language | None = None
    opted_out: bool = Field(default=False, strict=True)


class Booking(CustomerRow):
    visit_id: str = Field(pattern=r"^SR-1[0-9]{3}$")
    technician_id: Label
    hour: Literal[9, 11, 14, 16]


class Roster(Row):
    service_date: date
    technicians: list[Person] = Field(min_length=1)
    bookings: list[Booking] = Field(min_length=1, max_length=1000)
    waiting: list[CustomerRow] = Field(default_factory=list, max_length=999)

    @model_validator(mode="after")
    def check(self):
        if self.service_date != datetime.now(IST).date() + timedelta(days=1):
            raise ValueError("Service date must be tomorrow in Bengaluru")
        techs = {t.id for t in self.technicians}
        if len(techs) != len(self.technicians) or any(b.technician_id not in techs for b in self.bookings):
            raise ValueError("Duplicate or unknown technician")
        people = self.bookings + self.waiting
        if len({p.id for p in people}) != len(people):
            raise ValueError("Duplicate customer")
        if len({b.visit_id for b in self.bookings}) != len(self.bookings):
            raise ValueError("Duplicate visit")
        if len({(b.technician_id, b.hour) for b in self.bookings}) != len(self.bookings):
            raise ValueError("A technician has overlapping visits")
        if any(p.opted_out for p in self.waiting):
            raise ValueError("An opted-out customer cannot join the waiting list")
        return self


def insert(conn, roster):
    conn.execute(text("SELECT pg_advisory_xact_lock(184032)"))
    if conn.scalar(text("SELECT mode FROM deployment_environment")) != "production":
        raise RuntimeError("This importer requires an initialized operator database")
    if conn.scalar(text("SELECT EXISTS(SELECT 1 FROM visits)")):
        raise RuntimeError("Refusing to overwrite an existing dispatch day")
    conn.execute(text("INSERT INTO technicians(id,name) VALUES (:id,:name)"),
                 [p.model_dump() for p in roster.technicians])
    for customer in roster.bookings + roster.waiting:
        conn.execute(text("""INSERT INTO customers(id,name,area,language,opted_out)
            VALUES (:id,:name,:area,:language,:opted_out)"""), customer.model_dump())
    for b in roster.bookings:
        row = dict(**b.model_dump(), day=roster.service_date)
        conn.execute(text("""INSERT INTO visits(id,customer_id,appliance,hour,service_date)
            VALUES (:visit_id,:id,:appliance,:hour,:day)"""), row)
        conn.execute(text("""INSERT INTO schedule(visit_id,service_date,technician_id,hour,reason)
            VALUES (:visit_id,:day,:technician_id,:hour,'Imported reservation')"""), row)
    for position, p in enumerate(roster.waiting, 1):
        conn.execute(text("""INSERT INTO waiting_list(position,customer_id,appliance)
            VALUES (:position,:id,:appliance)"""), dict(**p.model_dump(), position=position))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the validated roster")
    args = parser.parse_args()
    try:
        roster = Roster.model_validate_json(sys.stdin.buffer.read(4_000_000))
    except ValidationError as error:
        raise SystemExit(str(error)) from None
    print(f"Validated {len(roster.bookings)} visits and {len(roster.waiting)} waiting customers.")
    if args.apply:
        if os.getenv("SHRAMII_ENV") != "production":
            raise SystemExit("Set SHRAMII_ENV=production to import")
        from sqlalchemy import create_engine
        with create_engine(os.environ["DATABASE_URL"], hide_parameters=True).begin() as connection:
            insert(connection, roster)
        print("Import committed. Start the API to load the new roster.")
