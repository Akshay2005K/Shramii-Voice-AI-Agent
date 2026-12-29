CREATE TABLE customers (
    id text PRIMARY KEY,
    name text NOT NULL,
    area text NOT NULL,
    language text CHECK (language IN ('English','Hindi')),
    opted_out boolean NOT NULL DEFAULT false
);
CREATE TABLE technicians (id text PRIMARY KEY, name text NOT NULL);
CREATE TABLE visits (
    id text PRIMARY KEY,
    customer_id text NOT NULL REFERENCES customers,
    appliance text NOT NULL,
    hour smallint NOT NULL CHECK (hour BETWEEN 0 AND 22),
    service_date date NOT NULL,
    UNIQUE (id, service_date)
);
CREATE TABLE waiting_list (
    position integer PRIMARY KEY CHECK (position > 0),
    customer_id text UNIQUE NOT NULL REFERENCES customers,
    appliance text NOT NULL
);
-- Fixed, disjoint two-hour windows in Bengaluru local time.
CREATE TABLE schedule (
    visit_id text PRIMARY KEY,
    service_date date NOT NULL,
    technician_id text NOT NULL REFERENCES technicians,
    hour smallint NOT NULL CHECK (hour IN (9,11,14,16)),
    reason text NOT NULL,
    finalized boolean NOT NULL DEFAULT false,
    FOREIGN KEY (visit_id, service_date) REFERENCES visits(id, service_date),
    UNIQUE (technician_id, service_date, hour)
);
CREATE TABLE call_sessions (
    visit_id text PRIMARY KEY REFERENCES visits,
    version integer NOT NULL CHECK (version > 0),
    snapshot jsonb NOT NULL
);
CREATE TABLE call_responses (
    visit_id text REFERENCES visits,
    version integer NOT NULL,
    reply text NOT NULL,
    decision text,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (visit_id, version)
);
CREATE TABLE escalations (
    visit_id text PRIMARY KEY REFERENCES visits,
    reason text NOT NULL
);
CREATE TABLE mongo_outbox (
    visit_id text REFERENCES visits,
    version integer NOT NULL,
    document jsonb NOT NULL,
    PRIMARY KEY (visit_id, version)
);
