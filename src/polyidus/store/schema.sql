-- Times are UTC text in one fixed format, so they sort correctly.

-- Every accepted request. Rows are never changed.
CREATE TABLE IF NOT EXISTS drift_runs (
    id            INTEGER PRIMARY KEY,
    system        TEXT    NOT NULL,
    run_id        TEXT    NOT NULL,
    revision      INTEGER NOT NULL,  -- 1, then 2, 3... when resubmitted with new content
    content_hash  TEXT    NOT NULL,
    tool          TEXT    NOT NULL,
    period_end    TEXT    NOT NULL,  -- end of the data that was checked
    decision      TEXT    NOT NULL,
    received_at   TEXT    NOT NULL,
    request       TEXT    NOT NULL,  -- the original request, as JSON
    UNIQUE (system, run_id, revision)
);

CREATE INDEX IF NOT EXISTS drift_runs_period ON drift_runs (system, period_end);

CREATE TABLE IF NOT EXISTS incidents (
    id         INTEGER PRIMARY KEY,
    system     TEXT    NOT NULL,
    state      TEXT    NOT NULL,     -- progress of the investigation
    opened_by  INTEGER NOT NULL REFERENCES drift_runs (id),
    opened_at  TEXT    NOT NULL,
    closed_at  TEXT                  -- null until every feature has recovered
);

-- One row per feature in each request. Rows are never changed.
CREATE TABLE IF NOT EXISTS drift_run_features (
    drift_run_id  INTEGER NOT NULL REFERENCES drift_runs (id),
    feature       TEXT    NOT NULL,
    outcome       TEXT    NOT NULL,
    method        TEXT,
    score         REAL,
    threshold     REAL,
    incident_id   INTEGER REFERENCES incidents (id),
    PRIMARY KEY (drift_run_id, feature)
);

CREATE INDEX IF NOT EXISTS drift_run_features_incident ON drift_run_features (incident_id);

CREATE TABLE IF NOT EXISTS incident_features (
    incident_id   INTEGER NOT NULL REFERENCES incidents (id),
    system        TEXT    NOT NULL,  -- repeated from incidents for the index below
    feature       TEXT    NOT NULL,
    recovered_at  TEXT,              -- null while the feature is still drifting
    PRIMARY KEY (incident_id, feature)
);

-- The database itself refuses a second open incident for the same feature.
CREATE UNIQUE INDEX IF NOT EXISTS one_open_incident_per_feature
    ON incident_features (system, feature) WHERE recovered_at IS NULL;
