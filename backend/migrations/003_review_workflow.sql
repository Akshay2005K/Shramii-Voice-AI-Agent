ALTER TABLE escalations ADD COLUMN owner_id text;
CREATE TABLE operator_actions (
    visit_id text NOT NULL REFERENCES visits,
    version integer NOT NULL,
    actor text NOT NULL,
    action text NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (visit_id, version)
);
ALTER TABLE escalations ADD COLUMN revision bigint NOT NULL DEFAULT 1;
ALTER TABLE escalations ADD COLUMN opened_at timestamptz NOT NULL DEFAULT now();

CREATE TABLE review_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    visit_id text NOT NULL REFERENCES visits,
    actor text NOT NULL,
    action text NOT NULL CHECK (action IN ('opened','claimed','released','resolved','booking_updated')),
    reason text NOT NULL,
    note text,
    recorded_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX review_history ON review_events (visit_id, id DESC);
INSERT INTO review_events (visit_id, actor, action, reason)
    SELECT visit_id, 'system', 'opened', reason FROM escalations;
UPDATE escalations e SET revision = r.id FROM review_events r WHERE e.visit_id = r.visit_id;
