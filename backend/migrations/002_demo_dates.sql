ALTER TABLE schedule DROP CONSTRAINT schedule_visit_id_service_date_fkey;
ALTER TABLE schedule ADD CONSTRAINT schedule_visit_id_service_date_fkey
    FOREIGN KEY (visit_id, service_date) REFERENCES visits(id, service_date) ON UPDATE CASCADE;
