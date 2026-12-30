"""PostgreSQL owns live state. MongoDB receives immutable, replayable call snapshots."""
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path

from psycopg2.extras import Json
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from sqlalchemy import create_engine, text

from .data import CUSTOMERS, TECHNICIANS, VISITS, WAITING
from .models import Assignment, Call, Plan
from .reviews import Review, validate_change
from .scheduling import BOOKING_REVIEWS, IST, Board

logger = logging.getLogger("uvicorn.error.shramii.storage")
QUERIES = {
    "customers": "SELECT * FROM customers ORDER BY id",
    "technicians": "SELECT * FROM technicians ORDER BY id",
    "visits": """SELECT v.*, c.name AS customer, c.area, c.language FROM visits v
                 JOIN customers c ON c.id=v.customer_id ORDER BY v.hour,v.id""",
    "schedule": "SELECT * FROM schedule ORDER BY service_date, hour, technician_id",
    "escalations": "SELECT * FROM escalations ORDER BY visit_id",
    "waitlist": "SELECT w.*, c.name AS customer,c.area,c.language FROM waiting_list w JOIN customers c ON c.id=w.customer_id WHERE NOT c.opted_out ORDER BY position",
}


def seed(conn):
    for customer in CUSTOMERS:
        conn.execute(text("INSERT INTO customers(id,name,area,language) VALUES (:id,:name,:area,:language)"),
                     customer.model_dump())
    for position, (name, area, appliance) in enumerate(WAITING, 1):
        row = dict(id=f"W-{position}", position=position, name=name, area=area, appliance=appliance)
        conn.execute(text("INSERT INTO customers(id,name,area) VALUES (:id,:name,:area)"), row)
        conn.execute(text("INSERT INTO waiting_list VALUES (:position,:id,:appliance)"), row)
    for tech in TECHNICIANS:
        conn.execute(text("INSERT INTO technicians VALUES (:id,:name)"), tech.model_dump())
    for i, visit in enumerate(VISITS.values()):
        row = dict(**visit.model_dump(), tech=TECHNICIANS[i % len(TECHNICIANS)].id)
        conn.execute(text("""INSERT INTO visits VALUES
            (:id,:customer_id,:appliance,:hour,CAST(now() AT TIME ZONE 'Asia/Kolkata' AS date)+1)"""), row)
        conn.execute(text("""INSERT INTO schedule(visit_id,service_date,technician_id,hour,reason)
            SELECT id,service_date,:tech,hour,'Original booking' FROM visits WHERE id=:id"""), row)


class Storage:
    def __init__(self):
        self.engine = create_engine(os.getenv("DATABASE_URL",
            "postgresql+psycopg2://shramii:local_demo@127.0.0.1:55432/shramii"),
            pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 5})
        self.mongo = MongoClient(os.getenv("MONGODB_URI", "mongodb://127.0.0.1:57017/shramii"),
                                 serverSelectionTimeoutMS=2500, socketTimeoutMS=5000)
        self.events = self.mongo.get_default_database().call_events

    def initialize(self):
        with self.engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(184032)"))
            conn.execute(text("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)"))
            environment = os.getenv("SHRAMII_ENV", "demo")
            conn.execute(text("""CREATE TABLE IF NOT EXISTS deployment_environment (
                singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton), mode text NOT NULL)"""))
            recorded = conn.scalar(text("SELECT mode FROM deployment_environment"))
            if recorded is None:
                if environment == "production" and conn.scalar(text("SELECT count(*) FROM migrations")):
                    raise RuntimeError("Production requires a dedicated empty database")
                conn.execute(text("INSERT INTO deployment_environment(mode) VALUES (:mode)"), {"mode": environment})
            elif recorded != environment:
                raise RuntimeError("Database belongs to a different deployment environment")
            for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
                if conn.scalar(text("SELECT 1 FROM migrations WHERE name=:name"), {"name": path.name}):
                    continue
                conn.exec_driver_sql(path.read_text(encoding="utf-8"))
                if path.name == "001_visits.sql" and os.getenv("SHRAMII_ENV", "demo") == "demo":
                    seed(conn)
                conn.execute(text("INSERT INTO migrations VALUES (:name)"), {"name": path.name})
            if os.getenv("SHRAMII_ROLL_DEMO_DATE") == "1":
                self.roll_demo_date(conn)
        self.events.create_index([("human_handoff", 1), ("visit_id", 1)])
        self.flush()

    @staticmethod
    def roll_demo_date(conn):
        """Move the simulator's two days together. Preserve all call history."""
        days = conn.execute(text("SELECT id, service_date FROM visits FOR UPDATE")).all()
        conn.execute(text("SELECT pg_advisory_xact_lock(184033)"))
        ids = {row.id for row in days}
        if not set(VISITS) <= ids <= set(VISITS) | {f"SR-{2000+i}" for i in range(1, len(WAITING)+1)}:
            return
        dates = sorted({row.service_date for row in days}, reverse=True)
        shift = (datetime.now(IST).date() + timedelta(days=1) - dates[-1]).days
        if shift <= 0 or (dates[0] - dates[-1]).days > 1:
            return
        for day in dates:  # Later day first, so that no slot is taken twice on the way.
            conn.execute(text("UPDATE visits SET service_date = service_date + :shift WHERE service_date=:day"),
                         {"shift": shift, "day": day})

    def close(self):
        self.mongo.close()
        self.engine.dispose()

    def rows(self, key):
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(text(QUERIES[key])).mappings()]

    def snapshots(self):
        with self.engine.connect() as conn:
            return {row.visit_id: Call.model_validate(row.snapshot)
                    for row in conn.execute(text("SELECT visit_id,snapshot FROM call_sessions"))}

    def readiness(self):
        with self.engine.connect() as conn:
            pending = conn.scalar(text("SELECT count(*) FROM mongo_outbox"))
        self.mongo.admin.command("ping")
        return pending

    def review_history(self, visit_id):
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(text(
                "SELECT * FROM review_events WHERE visit_id=:id ORDER BY id DESC LIMIT 100"
            ), {"id": visit_id}).mappings()]

    @staticmethod
    def record_review(conn, visit_id, reason, action, actor="system", note=None):
        args = dict(id=visit_id, reason=reason, actor=actor, action=action, note=note)
        args["revision"] = conn.scalar(text("""INSERT INTO review_events(visit_id,actor,action,reason,note)
            VALUES (:id,:actor,:action,:reason,:note) RETURNING id"""), args)
        if action == "opened":
            conn.execute(text("""INSERT INTO escalations(visit_id,reason,revision) VALUES (:id,:reason,:revision)
                ON CONFLICT (visit_id) DO UPDATE SET reason=:reason, revision=:revision,
                opened_at=now(), owner_id=NULL"""), args)
        elif action in {"resolved", "booking_updated"}:
            conn.execute(text("DELETE FROM escalations WHERE visit_id=:id"), args)
        else:
            args["owner"] = actor if action == "claimed" else None
            conn.execute(text("UPDATE escalations SET revision=:revision,owner_id=:owner WHERE visit_id=:id"), args)

    def change_review(self, change, actor):
        with self.engine.begin() as conn:
            row = conn.execute(text("SELECT * FROM escalations WHERE visit_id=:id FOR UPDATE"),
                               {"id": change.visit_id}).mappings().first()
            validate_change(Review.model_validate(row) if row else None, change, actor)
            self.record_review(conn, change.visit_id, row["reason"], change.action, actor, change.note.strip() or None)

    def board(self):
        """Read-only copy of the current board for the graph's decision agent."""
        with self.engine.connect() as conn:
            return self.read_board(conn)

    @staticmethod
    def read_board(conn, lock=""):
        rows = [Assignment.model_validate(dict(r)) for r in conn.execute(text(QUERIES["schedule"])).mappings()]
        waiting = [dict(r) for r in conn.execute(text(QUERIES["waitlist"] + lock)).mappings()]
        techs = [r.id for r in conn.execute(text(QUERIES["technicians"]))]
        return Board(rows, waiting, techs)

    @classmethod
    def schedule(cls, conn, plan: Plan):
        # Serialize the capacity read, reservation update and FIFO promotion together.
        conn.execute(text("SELECT pg_advisory_xact_lock(184033)"))
        cls.read_board(conn, " FOR UPDATE OF w").commit(plan)
        # Replace the row. Changing the date first would briefly clash with the old hour on the new day.
        conn.execute(text("DELETE FROM schedule WHERE visit_id=:id"), {"id": plan.visit_id})
        if plan.after:
            slot = plan.after.model_dump()
            conn.execute(text("UPDATE visits SET hour=:hour, service_date=:service_date WHERE id=:visit_id"), slot)
            conn.execute(text("""INSERT INTO schedule(visit_id,service_date,technician_id,hour,reason,finalized)
                VALUES (:visit_id,:service_date,:technician_id,:hour,:reason,true)"""), slot)
        if plan.promoted:
            args = {**plan.promoted.model_dump(), **plan.offered.model_dump()}
            conn.execute(text("DELETE FROM waiting_list WHERE customer_id=:customer_id"), args)
            conn.execute(text("""INSERT INTO visits(id,customer_id,appliance,hour,service_date)
                VALUES (:id,:customer_id,:appliance,:hour,:service_date)"""), args)
            conn.execute(text("""INSERT INTO schedule(visit_id,technician_id,hour,service_date,reason)
                VALUES (:id,:technician_id,:hour,:service_date,:reason)"""), args)

    def save(self, call, reply, actor="demo-operator", plan=None):
        with self.engine.begin() as conn:
            args = {"id": call.visit_id, "version": call.version}
            customer = conn.scalar(text("SELECT customer_id FROM visits WHERE id=:id FOR UPDATE"), args)
            version = conn.scalar(text("SELECT version FROM call_sessions WHERE visit_id=:id"), args)
            if (version or 0) != call.version - 1:
                return False
            if os.getenv("SHRAMII_ENV") == "production":
                valid = conn.scalar(text("""SELECT service_date = (now() AT TIME ZONE 'Asia/Kolkata')::date + 1
                    FROM visits WHERE id=:id"""), args)
                if not valid:
                    from fastapi import HTTPException
                    raise HTTPException(409, "Visit is outside tomorrow's dispatch day.")
            conn.execute(text("""INSERT INTO operator_actions(visit_id,version,actor,action)
                VALUES (:id,:version,:actor,:action)"""), dict(**args, actor=actor,
                action="respond" if reply else "restart" if version else "start"))
            if plan and plan.before:
                self.schedule(conn, plan)
            reason = call.handoff
            snapshot = call.model_dump(mode="json")
            event = {
                "_id": f"{call.visit_id}:{call.version}", **snapshot,
                "extracted": {"choice": call.choice, **call.details},
                "human_handoff": bool(reason),
                "decision": reason or call.decision or (plan and plan.decision) or ("start" if reply is None else call.step),
            }
            args.update(customer=customer, snapshot=Json(snapshot), event=Json(event),
                        reply=reply, choice=call.choice, reason=reason, language=call.language)
            conn.execute(text("""INSERT INTO call_sessions VALUES (:id,:version,:snapshot)
                ON CONFLICT (visit_id) DO UPDATE SET version=:version,snapshot=:snapshot"""), args)
            if reply is not None:
                conn.execute(text("""INSERT INTO call_responses(visit_id,version,reply,decision)
                    VALUES (:id,:version,:reply,:choice)"""), args)
            if call.source == "Requested":
                conn.execute(text("UPDATE customers SET language=:language WHERE id=:customer"), args)
            if reason == "Opt-out":
                conn.execute(text("UPDATE customers SET opted_out=true WHERE id=:customer"), args)
            if reason:
                self.record_review(conn, call.visit_id, reason, "opened")
            elif call.decision:
                prior = conn.scalar(text("SELECT reason FROM escalations WHERE visit_id=:id FOR UPDATE"), args)
                if prior in BOOKING_REVIEWS:
                    self.record_review(conn, call.visit_id, prior, "booking_updated")
            conn.execute(text("INSERT INTO mongo_outbox VALUES (:id,:version,:event)"), args)
        return True

    def flush(self):
        with self.engine.connect() as conn:
            pending = conn.execute(text("SELECT * FROM mongo_outbox ORDER BY visit_id,version LIMIT 100")).all()
        for row in pending:
            try:
                self.events.replace_one({"_id": row.document["_id"]}, row.document, upsert=True)
            except PyMongoError:
                logger.warning("MongoDB unavailable. Retaining events for retry.")
                return
            with self.engine.begin() as conn:
                conn.execute(text("DELETE FROM mongo_outbox WHERE visit_id=:id AND version=:v"),
                             {"id": row.visit_id, "v": row.version})
