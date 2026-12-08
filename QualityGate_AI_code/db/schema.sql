-- QualityGate AI - the complete schema: sixteen tables, two views and one trigger.
-- Every statement uses IF NOT EXISTS, so running the file twice changes nothing.

CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id   TEXT PRIMARY KEY,
    supplier_name TEXT NOT NULL,
    plant         TEXT NOT NULL CHECK (plant IN ('Pune', 'Chennai', 'Manesar')),
    approved      INTEGER NOT NULL CHECK (approved IN (0, 1)),
    ppm_6m        INTEGER NOT NULL CHECK (ppm_6m >= 0),
    rating        TEXT NOT NULL CHECK (rating IN ('A', 'B', 'C'))
);

CREATE TABLE IF NOT EXISTS users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    full_name     TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('QUALITY_INSPECTOR', 'QUALITY_MANAGER', 'SUPPLIER')),
    supplier_id   TEXT REFERENCES suppliers(supplier_id),
    created_at    TEXT NOT NULL,
    CHECK ((role = 'SUPPLIER') = (supplier_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS sessions (
    token         TEXT PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(user_id),
    created_at    TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    signed_out_at TEXT
);

CREATE TABLE IF NOT EXISTS parts (
    part_no        TEXT PRIMARY KEY,
    description    TEXT NOT NULL,
    part_family    TEXT NOT NULL CHECK (part_family IN ('SHAFT', 'GEAR', 'HOUSING', 'BRACKET', 'FASTENER', 'BUSH')),
    unit_cost      REAL NOT NULL CHECK (unit_cost > 0),
    rework_minutes REAL NOT NULL CHECK (rework_minutes > 0)
);

CREATE TABLE IF NOT EXISTS characteristics (
    char_id     TEXT PRIMARY KEY,
    part_no     TEXT NOT NULL REFERENCES parts(part_no),
    name        TEXT NOT NULL,
    char_type   TEXT NOT NULL CHECK (char_type IN ('DIMENSIONAL', 'SURFACE', 'MATERIAL', 'THREAD', 'WELD', 'PACKAGING')),
    lsl         REAL NOT NULL,
    usl         REAL NOT NULL,
    criticality TEXT NOT NULL CHECK (criticality IN ('CRITICAL', 'MAJOR', 'MINOR')),
    rework_side TEXT NOT NULL CHECK (rework_side IN ('UPPER', 'LOWER', 'NONE')),
    CHECK (lsl < usl)
);

CREATE TABLE IF NOT EXISTS concessions (
    concession_id TEXT PRIMARY KEY,
    part_no       TEXT NOT NULL REFERENCES parts(part_no),
    char_id       TEXT NOT NULL REFERENCES characteristics(char_id),
    "lower"       REAL NOT NULL,
    "upper"       REAL NOT NULL,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT NOT NULL,
    CHECK ("lower" < "upper" AND valid_from <= valid_to)
);

CREATE TABLE IF NOT EXISTS lots (
    lot_id        TEXT PRIMARY KEY,
    supplier_id   TEXT NOT NULL REFERENCES suppliers(supplier_id),
    part_no       TEXT NOT NULL REFERENCES parts(part_no),
    plant         TEXT NOT NULL CHECK (plant IN ('Pune', 'Chennai', 'Manesar')),
    received_date TEXT NOT NULL,
    quantity      INTEGER NOT NULL CHECK (quantity > 0)
);

CREATE TABLE IF NOT EXISTS ncrs (
    ncr_id           TEXT PRIMARY KEY,
    lot_id           TEXT NOT NULL REFERENCES lots(lot_id),
    raised_date      TEXT NOT NULL,
    sample_size      INTEGER NOT NULL CHECK (sample_size > 0),
    description      TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'OPEN'
                     CHECK (status IN ('OPEN', 'UNDER_REVIEW', 'AUTO_ACCEPTED', 'ACCEPTED',
                                       'REWORK_ORDERED', 'RETURNED', 'SCRAPPED', 'REINSPECTION')),
    disposition_cost REAL CHECK (disposition_cost IS NULL OR disposition_cost >= 0),
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS measurements (
    ncr_id         TEXT NOT NULL REFERENCES ncrs(ncr_id),
    line_number    INTEGER NOT NULL,
    char_id        TEXT NOT NULL REFERENCES characteristics(char_id),
    measured_value REAL NOT NULL,
    defect_count   INTEGER NOT NULL CHECK (defect_count >= 0),
    PRIMARY KEY (ncr_id, line_number),
    UNIQUE (ncr_id, char_id)
);

CREATE TABLE IF NOT EXISTS ncr_status_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ncr_id     TEXT NOT NULL REFERENCES ncrs(ncr_id),
    old_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supplier_responses (
    response_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ncr_id            TEXT NOT NULL UNIQUE REFERENCES ncrs(ncr_id),
    supplier_id       TEXT NOT NULL REFERENCES suppliers(supplier_id),
    root_cause        TEXT NOT NULL,
    corrective_action TEXT NOT NULL,
    submitted_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assessments (
    assessment_id         TEXT PRIMARY KEY,
    ncr_id                TEXT NOT NULL REFERENCES ncrs(ncr_id),
    opened_by             INTEGER NOT NULL REFERENCES users(user_id),
    opened_at             TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('AWAITING_DECISION', 'DECIDED')),
    exceptions            TEXT NOT NULL,
    rule_action           TEXT NOT NULL,
    defective_quantity    INTEGER NOT NULL,
    disposition_costs     TEXT NOT NULL,
    risk_band             TEXT NOT NULL CHECK (risk_band IN ('LOW', 'MEDIUM', 'HIGH')),
    predicted_minutes     REAL NOT NULL,
    note_type             TEXT NOT NULL,
    model_disposition     TEXT NOT NULL,
    model_confidence      REAL NOT NULL,
    recommended_action    TEXT NOT NULL
                          CHECK (recommended_action IN ('USE_AS_IS', 'REWORK', 'RETURN_TO_SUPPLIER', 'SCRAP', 'REINSPECT')),
    recommendation_source TEXT NOT NULL CHECK (recommendation_source IN ('llm', 'rules')),
    recommendation_reason TEXT NOT NULL,
    evidence_summary      TEXT NOT NULL,
    risk_summary          TEXT NOT NULL,
    policy_summary        TEXT NOT NULL,
    cited_chunks          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (
    decision_id                INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id              TEXT NOT NULL UNIQUE REFERENCES assessments(assessment_id),
    decided_by                 INTEGER NOT NULL REFERENCES users(user_id),
    decided_at                 TEXT NOT NULL,
    final_action               TEXT NOT NULL
                               CHECK (final_action IN ('USE_AS_IS', 'REWORK', 'RETURN_TO_SUPPLIER', 'SCRAP', 'REINSPECT')),
    agreed_with_recommendation INTEGER NOT NULL CHECK (agreed_with_recommendation IN (0, 1)),
    comment                    TEXT NOT NULL,
    disposition_cost           REAL NOT NULL CHECK (disposition_cost >= 0),
    supplier_notice            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_calls (
    call_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    context_type      TEXT NOT NULL CHECK (context_type IN ('assessment', 'chat')),
    context_id        TEXT NOT NULL,
    purpose           TEXT NOT NULL,
    prompt_characters INTEGER NOT NULL,
    reply_characters  INTEGER NOT NULL,
    estimated_tokens  INTEGER NOT NULL,
    seconds           REAL NOT NULL,
    called_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_turns (
    turn_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(user_id),
    asked_at     TEXT NOT NULL,
    question     TEXT NOT NULL,
    answer       TEXT NOT NULL,
    answer_type  TEXT NOT NULL CHECK (answer_type IN ('policy', 'status', 'lot', 'refused', 'blocked')),
    cited_chunks TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    chunk_id      TEXT PRIMARY KEY,
    document_name TEXT NOT NULL,
    section_title TEXT NOT NULL,
    page_number   INTEGER NOT NULL CHECK (page_number >= 1),
    chunk_text    TEXT NOT NULL,
    embedding     TEXT NOT NULL
);

-- One row per NCR waiting for review, with its lot, supplier, part and measurement counts.
CREATE VIEW IF NOT EXISTS v_ncr_queue AS
SELECT n.ncr_id,
       l.supplier_id,
       s.supplier_name,
       n.lot_id,
       l.part_no,
       p.description,
       l.quantity,
       ROUND(l.quantity * p.unit_cost, 2) AS lot_value,
       n.raised_date,
       n.status,
       COUNT(m.line_number) AS line_count,
       SUM(CASE WHEN m.measured_value < c.lsl OR m.measured_value > c.usl THEN 1 ELSE 0 END) AS out_of_spec_lines
  FROM ncrs n
  JOIN lots l            ON l.lot_id = n.lot_id
  JOIN suppliers s       ON s.supplier_id = l.supplier_id
  JOIN parts p           ON p.part_no = l.part_no
  JOIN measurements m    ON m.ncr_id = n.ncr_id
  JOIN characteristics c ON c.char_id = m.char_id
 WHERE n.status IN ('OPEN', 'UNDER_REVIEW')
 GROUP BY n.ncr_id, l.supplier_id, s.supplier_name, n.lot_id, l.part_no, p.description,
          l.quantity, p.unit_cost, n.raised_date, n.status;

-- One row per supplier, with correlated sub-queries over the NCRs of its lots.
CREATE VIEW IF NOT EXISTS v_supplier_summary AS
SELECT s.supplier_id,
       s.supplier_name,
       s.plant,
       (SELECT COUNT(*) FROM ncrs n JOIN lots l ON l.lot_id = n.lot_id
         WHERE l.supplier_id = s.supplier_id) AS ncrs,
       (SELECT COUNT(*) FROM ncrs n JOIN lots l ON l.lot_id = n.lot_id
         WHERE l.supplier_id = s.supplier_id
           AND n.status IN ('OPEN', 'UNDER_REVIEW')) AS open_ncrs,
       (SELECT COUNT(*) FROM ncrs n JOIN lots l ON l.lot_id = n.lot_id
         WHERE l.supplier_id = s.supplier_id
           AND n.status = 'RETURNED') AS returned_lots,
       (SELECT ROUND(COALESCE(SUM(n.disposition_cost), 0), 2) FROM ncrs n JOIN lots l ON l.lot_id = n.lot_id
         WHERE l.supplier_id = s.supplier_id
           AND n.status IN ('AUTO_ACCEPTED', 'ACCEPTED', 'REWORK_ORDERED', 'RETURNED', 'SCRAPPED')) AS disposition_cost_total
  FROM suppliers s;

-- Every real status change of an NCR is written to its history.
CREATE TRIGGER IF NOT EXISTS trg_ncr_status_history
AFTER UPDATE OF status ON ncrs
WHEN OLD.status IS NOT NEW.status
BEGIN
    INSERT INTO ncr_status_history (ncr_id, old_status, new_status, changed_at)
    VALUES (NEW.ncr_id, OLD.status, NEW.status, NEW.updated_at);
END;
