"""PostgreSQL owns live state. MongoDB receives immutable, replayable call snapshots."""
import logging
import os
from pathlib import Path

from psycopg2.extras import Json
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from sqlalchemy import create_engine, text

from .data import CUSTOMERS, TECHNICIANS, VISITS
from .models import Call

logger = logging.getLogger("uvicorn.error.shramii.storage")
WAITING = [
    ("Neha Jain", "Malleshwaram", "Microwave"),
    ("Manoj Das", "Hebbal", "Air conditioner"),
    ("Sara Ali", "Domlur", "Refrigerator"),
    ("Kavya Bhat", "Whitefield", "Washing machine"),
]
QUERIES = {
    "customers": "SELECT * FROM customers ORDER BY id",
    "technicians": "SELECT * FROM technicians ORDER BY id",
    "visits": """SELECT v.*, c.name AS customer, c.area, c.language FROM visits v
                 JOIN customers c ON c.id=v.customer_id ORDER BY v.hour,v.id""",
    "schedule": "SELECT * FROM schedule ORDER BY service_date, hour, technician_id",
    "escalations": "SELECT * FROM escalations ORDER BY visit_id",
    "waitlist": "SELECT * FROM waiting_list ORDER BY position",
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
            for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
                if conn.scalar(text("SELECT 1 FROM migrations WHERE name=:name"), {"name": path.name}):
                    continue
                conn.exec_driver_sql(path.read_text(encoding="utf-8"))
                if path.name == "001_visits.sql":
                    seed(conn)
                conn.execute(text("INSERT INTO migrations VALUES (:name)"), {"name": path.name})
        self.events.create_index([("human_handoff", 1), ("visit_id", 1)])
        self.flush()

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

    def save(self, call, reply, reason):
        snapshot = call.model_dump(mode="json")
        event = {
            "_id": f"{call.visit_id}:{call.version}", **snapshot,
            "extracted": {"choice": call.choice, **call.details},
            "human_handoff": bool(reason),
            "decision": reason or ("start" if reply is None else call.step),
        }
        args = dict(id=call.visit_id, version=call.version, snapshot=Json(snapshot), event=Json(event),
                    reply=reply, choice=call.choice, reason=reason, language=call.language)
        with self.engine.begin() as conn:
            # Serialize the first insert too, even if two clients saw version zero.
            customer = conn.scalar(text("SELECT customer_id FROM visits WHERE id=:id FOR UPDATE"), args)
            args["customer"] = customer
            version = conn.scalar(text("SELECT version FROM call_sessions WHERE visit_id=:id"), args)
            if (version or 0) != call.version - 1:
                return False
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
                conn.execute(text("""INSERT INTO escalations VALUES (:id,:reason)
                    ON CONFLICT (visit_id) DO UPDATE SET reason=:reason"""), args)
            if call.choice == "cancel":
                conn.execute(text("DELETE FROM schedule WHERE visit_id=:id"), args)
            conn.execute(text("INSERT INTO mongo_outbox VALUES (:id,:version,:event)"), args)
        return True

    def flush(self):
        with self.engine.connect() as conn:
            pending = conn.execute(text("SELECT * FROM mongo_outbox ORDER BY visit_id,version")).all()
        for row in pending:
            try:
                self.events.replace_one({"_id": row.document["_id"]}, row.document, upsert=True)
            except PyMongoError:
                logger.warning("MongoDB unavailable. Retaining events for retry.")
                return
            with self.engine.begin() as conn:
                conn.execute(text("DELETE FROM mongo_outbox WHERE visit_id=:id AND version=:v"),
                             {"id": row.visit_id, "v": row.version})
