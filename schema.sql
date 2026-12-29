CREATE TABLE IF NOT EXISTS customers (
 id int PRIMARY KEY, name text NOT NULL, do_not_call boolean NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS technicians (id int PRIMARY KEY, name text NOT NULL);
CREATE TABLE IF NOT EXISTS visits (
 day date, customer int REFERENCES customers, technician int REFERENCES technicians,
 slot text NOT NULL CHECK(slot IN ('09-11','11-13','14-16','16-18')),
 status text NOT NULL CHECK(status IN ('pending','confirmed','review','released','cancelled','backfill')),
 PRIMARY KEY(day,customer)
);
-- A held visit blocks allocation even if it is absent from dispatch.
CREATE UNIQUE INDEX IF NOT EXISTS one_seat ON visits(day,technician,slot)
 WHERE status NOT IN ('released','cancelled');
CREATE TABLE IF NOT EXISTS waiting_list (
 day date, customer int REFERENCES customers, slot text NOT NULL, priority int NOT NULL,
 assigned boolean NOT NULL DEFAULT false, PRIMARY KEY(day,customer)
);
CREATE TABLE IF NOT EXISTS call_responses (
 event_id text PRIMARY KEY, day date NOT NULL, customer int REFERENCES customers,
 keypress text, reply text, outcome text NOT NULL, reason text NOT NULL,
 recorded_at timestamptz DEFAULT now()
);
CREATE OR REPLACE VIEW final_schedule AS
 SELECT * FROM visits WHERE status IN ('confirmed','backfill');
