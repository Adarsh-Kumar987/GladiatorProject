"""Every read and write the application makes, as named functions with bind parameters.

Each function takes the connection first, runs parameterised SQL, commits after any write
and returns plain Python values (dicts, lists of dicts, JSON columns decoded).
No function here applies a business rule.
"""
import json
from datetime import datetime, timezone


# ---------------------------------------------------------------- helpers
def _row(row):
    return dict(row) if row is not None else None


def _rows(rows):
    return [dict(row) for row in rows]


def _empty(value):
    return value is None or (isinstance(value, str) and value.strip() == "")


def _text(value):
    return None if _empty(value) else str(value).strip()


def _float(value):
    return None if _empty(value) else float(value)


def _int(value):
    return None if _empty(value) else int(float(value))


def _insert_ignore(connection, table, columns, values):
    placeholders = ", ".join("?" for _ in columns)
    column_list = ", ".join(f'"{column}"' for column in columns)
    cursor = connection.execute(
        f"INSERT OR IGNORE INTO {table} ({column_list}) VALUES ({placeholders})", values)
    return cursor.rowcount


def now_iso():
    """The current UTC time as YYYY-MM-DDTHH:MM:SS."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------- users and sessions
def insert_user(connection, username, full_name, role, password_hash, supplier_id=None):
    existing = connection.execute(
        "SELECT user_id FROM users WHERE username = ?", (username,)).fetchone()
    if existing is not None:
        return existing["user_id"]
    cursor = connection.execute(
        "INSERT INTO users (username, full_name, password_hash, role, supplier_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (username, full_name, password_hash, role, supplier_id, now_iso()))
    connection.commit()
    return cursor.lastrowid


def get_user_by_username(connection, username):
    return _row(connection.execute(
        "SELECT * FROM users WHERE username = ?", (username,)).fetchone())


def get_user(connection, user_id):
    return _row(connection.execute(
        "SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone())


def create_session(connection, token, user_id, created_at, expires_at):
    connection.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token, user_id, created_at, expires_at))
    connection.commit()


def get_active_session(connection, token, now):
    return _row(connection.execute(
        "SELECT s.token, s.expires_at, u.user_id, u.username, u.full_name, u.role, u.supplier_id "
        "  FROM sessions s JOIN users u ON u.user_id = s.user_id "
        " WHERE s.token = ? AND s.signed_out_at IS NULL AND s.expires_at > ?",
        (token, now)).fetchone())


def end_session(connection, token, now):
    cursor = connection.execute(
        "UPDATE sessions SET signed_out_at = ? WHERE token = ? AND signed_out_at IS NULL",
        (now, token))
    connection.commit()
    return cursor.rowcount > 0


# ---------------------------------------------------------------- loading the input files
def load_reference_data(connection, suppliers, parts, characteristics, concessions):
    counts = {"suppliers_inserted": 0, "parts_inserted": 0,
              "characteristics_inserted": 0, "concessions_inserted": 0}
    for row in suppliers:
        counts["suppliers_inserted"] += _insert_ignore(
            connection, "suppliers",
            ["supplier_id", "supplier_name", "plant", "approved", "ppm_6m", "rating"],
            (_text(row.get("supplier_id")), _text(row.get("supplier_name")), _text(row.get("plant")),
             _int(row.get("approved")), _int(row.get("ppm_6m")), _text(row.get("rating"))))
    for row in parts:
        counts["parts_inserted"] += _insert_ignore(
            connection, "parts",
            ["part_no", "description", "part_family", "unit_cost", "rework_minutes"],
            (_text(row.get("part_no")), _text(row.get("description")), _text(row.get("part_family")),
             _float(row.get("unit_cost")), _float(row.get("rework_minutes"))))
    for row in characteristics:
        counts["characteristics_inserted"] += _insert_ignore(
            connection, "characteristics",
            ["char_id", "part_no", "name", "char_type", "lsl", "usl", "criticality", "rework_side"],
            (_text(row.get("char_id")), _text(row.get("part_no")), _text(row.get("name")),
             _text(row.get("char_type")), _float(row.get("lsl")), _float(row.get("usl")),
             _text(row.get("criticality")), _text(row.get("rework_side"))))
    for row in concessions:
        counts["concessions_inserted"] += _insert_ignore(
            connection, "concessions",
            ["concession_id", "part_no", "char_id", "lower", "upper", "valid_from", "valid_to"],
            (_text(row.get("concession_id")), _text(row.get("part_no")), _text(row.get("char_id")),
             _float(row.get("lower")), _float(row.get("upper")),
             _text(row.get("valid_from")), _text(row.get("valid_to"))))
    connection.commit()
    return counts


def load_ncrs(connection, lots, ncrs, measurements):
    counts = {"lots_inserted": 0, "ncrs_inserted": 0, "lines_inserted": 0}
    updated_at = now_iso()
    for row in lots:
        counts["lots_inserted"] += _insert_ignore(
            connection, "lots",
            ["lot_id", "supplier_id", "part_no", "plant", "received_date", "quantity"],
            (_text(row.get("lot_id")), _text(row.get("supplier_id")), _text(row.get("part_no")),
             _text(row.get("plant")), _text(row.get("received_date")), _int(row.get("quantity"))))
    for row in ncrs:
        counts["ncrs_inserted"] += _insert_ignore(
            connection, "ncrs",
            ["ncr_id", "lot_id", "raised_date", "sample_size", "description", "status",
             "disposition_cost", "updated_at"],
            (_text(row.get("ncr_id")), _text(row.get("lot_id")), _text(row.get("raised_date")),
             _int(row.get("sample_size")), _text(row.get("description")), _text(row.get("status")),
             _float(row.get("disposition_cost")), updated_at))
    for row in measurements:
        counts["lines_inserted"] += _insert_ignore(
            connection, "measurements",
            ["ncr_id", "line_number", "char_id", "measured_value", "defect_count"],
            (_text(row.get("ncr_id")), _int(row.get("line_number")), _text(row.get("char_id")),
             _float(row.get("measured_value")), _int(row.get("defect_count"))))
    connection.commit()
    return counts


# ---------------------------------------------------------------- reference reads
def get_supplier(connection, supplier_id):
    return _row(connection.execute(
        "SELECT * FROM suppliers WHERE supplier_id = ?", (supplier_id,)).fetchone())


def get_part(connection, part_no):
    return _row(connection.execute(
        "SELECT * FROM parts WHERE part_no = ?", (part_no,)).fetchone())


def get_characteristic(connection, char_id):
    return _row(connection.execute(
        "SELECT * FROM characteristics WHERE char_id = ?", (char_id,)).fetchone())


def get_lot(connection, lot_id):
    return _row(connection.execute(
        "SELECT * FROM lots WHERE lot_id = ?", (lot_id,)).fetchone())


def characteristics_catalogue(connection):
    rows = connection.execute("SELECT * FROM characteristics ORDER BY char_id").fetchall()
    return {row["char_id"]: dict(row) for row in rows}


def list_concessions(connection):
    return _rows(connection.execute(
        "SELECT * FROM concessions ORDER BY concession_id").fetchall())


# ---------------------------------------------------------------- NCR reads
def _lines(connection, ncr_id):
    return _rows(connection.execute(
        "SELECT * FROM measurements WHERE ncr_id = ? ORDER BY line_number", (ncr_id,)).fetchall())


def get_ncr(connection, ncr_id):
    row = connection.execute(
        "SELECT n.*, l.supplier_id, l.part_no FROM ncrs n JOIN lots l ON l.lot_id = n.lot_id "
        " WHERE n.ncr_id = ?", (ncr_id,)).fetchone()
    if row is None:
        return None
    ncr = dict(row)
    ncr["lines"] = _lines(connection, ncr_id)
    return ncr


def list_lot_ncrs(connection, lot_id):
    return _rows(connection.execute(
        "SELECT * FROM ncrs WHERE lot_id = ? ORDER BY raised_date, ncr_id", (lot_id,)).fetchall())


def list_supplier_part_ncrs(connection, supplier_id, part_no):
    rows = _rows(connection.execute(
        "SELECT n.*, l.supplier_id, l.part_no FROM ncrs n JOIN lots l ON l.lot_id = n.lot_id "
        " WHERE l.supplier_id = ? AND l.part_no = ? ORDER BY n.raised_date, n.ncr_id",
        (supplier_id, part_no)).fetchall())
    for row in rows:
        row["lines"] = _lines(connection, row["ncr_id"])
    return rows


def list_ncrs_by_status(connection, status):
    return _rows(connection.execute(
        "SELECT * FROM ncrs WHERE status = ? ORDER BY ncr_id", (status,)).fetchall())


def list_supplier_ncrs(connection, supplier_id):
    return _rows(connection.execute(
        "SELECT n.ncr_id, n.lot_id, l.part_no, n.raised_date, n.status, n.disposition_cost "
        "  FROM ncrs n JOIN lots l ON l.lot_id = n.lot_id "
        " WHERE l.supplier_id = ? ORDER BY n.ncr_id", (supplier_id,)).fetchall())


def list_queue(connection):
    return _rows(connection.execute("SELECT * FROM v_ncr_queue ORDER BY ncr_id").fetchall())


def get_supplier_summary(connection, supplier_id):
    return _row(connection.execute(
        "SELECT * FROM v_supplier_summary WHERE supplier_id = ?", (supplier_id,)).fetchone())


# ---------------------------------------------------------------- NCR writes
def set_ncr_status(connection, ncr_id, status, now, disposition_cost=None):
    cursor = connection.execute(
        "UPDATE ncrs SET status = ?, updated_at = ?, "
        "       disposition_cost = COALESCE(?, disposition_cost) "
        " WHERE ncr_id = ?", (status, now, disposition_cost, ncr_id))
    if cursor.rowcount == 0:
        connection.rollback()
        raise ValueError(f"Unknown NCR: {ncr_id}")
    connection.commit()


def get_status_history(connection, ncr_id):
    return _rows(connection.execute(
        "SELECT * FROM ncr_status_history WHERE ncr_id = ? ORDER BY history_id", (ncr_id,)).fetchall())


def next_ncr_id(connection, prefix):
    largest = 0
    for row in connection.execute("SELECT ncr_id FROM ncrs").fetchall():
        digits = "".join(ch for ch in row["ncr_id"] if ch.isdigit())
        if digits:
            largest = max(largest, int(digits))
    return f"{prefix}{largest + 1:06d}"


def insert_ncr(connection, ncr, lines, now):
    try:
        connection.execute(
            "INSERT INTO ncrs (ncr_id, lot_id, raised_date, sample_size, description, status, "
            "                  disposition_cost, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (ncr.get("ncr_id"), ncr.get("lot_id"), ncr.get("raised_date"), ncr.get("sample_size"),
             ncr.get("description"), ncr.get("status"), ncr.get("disposition_cost"), now))
        for line in lines:
            connection.execute(
                "INSERT INTO measurements (ncr_id, line_number, char_id, measured_value, defect_count) "
                "VALUES (?, ?, ?, ?, ?)",
                (line["ncr_id"], line["line_number"], line["char_id"],
                 line["measured_value"], line["defect_count"]))
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def insert_supplier_response(connection, ncr_id, supplier_id, root_cause, corrective_action, now):
    try:
        cursor = connection.execute(
            "INSERT INTO supplier_responses (ncr_id, supplier_id, root_cause, corrective_action, submitted_at) "
            "VALUES (?, ?, ?, ?, ?)", (ncr_id, supplier_id, root_cause, corrective_action, now))
    except Exception:
        connection.rollback()
        raise
    connection.commit()
    return cursor.lastrowid


def get_supplier_response(connection, ncr_id):
    return _row(connection.execute(
        "SELECT * FROM supplier_responses WHERE ncr_id = ?", (ncr_id,)).fetchone())


# ---------------------------------------------------------------- assessments and decisions
ASSESSMENT_COLUMNS = [
    "assessment_id", "ncr_id", "opened_by", "opened_at", "status", "exceptions", "rule_action",
    "defective_quantity", "disposition_costs", "risk_band", "predicted_minutes", "note_type",
    "model_disposition", "model_confidence", "recommended_action", "recommendation_source",
    "recommendation_reason", "evidence_summary", "risk_summary", "policy_summary", "cited_chunks",
]
JSON_ASSESSMENT_COLUMNS = ("exceptions", "disposition_costs", "cited_chunks")
DECISION_COLUMNS = [
    "assessment_id", "decided_by", "decided_at", "final_action", "agreed_with_recommendation",
    "comment", "disposition_cost", "supplier_notice",
]


def _decode_assessment(connection, row):
    if row is None:
        return None
    record = dict(row)
    for column in JSON_ASSESSMENT_COLUMNS:
        record[column] = json.loads(record[column]) if record[column] is not None else None
    record["decision"] = _row(connection.execute(
        "SELECT * FROM decisions WHERE assessment_id = ?", (record["assessment_id"],)).fetchone())
    return record


def insert_assessment(connection, record):
    values = []
    for column in ASSESSMENT_COLUMNS:
        value = record.get(column)
        if column in JSON_ASSESSMENT_COLUMNS:
            value = json.dumps(value)
        values.append(value)
    placeholders = ", ".join("?" for _ in ASSESSMENT_COLUMNS)
    try:
        connection.execute(
            f"INSERT INTO assessments ({', '.join(ASSESSMENT_COLUMNS)}) VALUES ({placeholders})", values)
    except Exception:
        connection.rollback()
        raise
    connection.commit()


def get_assessment(connection, assessment_id):
    row = connection.execute(
        "SELECT * FROM assessments WHERE assessment_id = ?", (assessment_id,)).fetchone()
    return _decode_assessment(connection, row)


def list_assessments(connection, status=None):
    if status is None:
        rows = connection.execute(
            "SELECT * FROM assessments ORDER BY opened_at, assessment_id").fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM assessments WHERE status = ? ORDER BY opened_at, assessment_id",
            (status,)).fetchall()
    return [_decode_assessment(connection, row) for row in rows]


def set_assessment_status(connection, assessment_id, status):
    connection.execute(
        "UPDATE assessments SET status = ? WHERE assessment_id = ?", (status, assessment_id))
    connection.commit()


def delete_assessment(connection, assessment_id):
    """Removes a half-stored assessment and its model calls (used when a run fails)."""
    connection.execute("DELETE FROM decisions WHERE assessment_id = ?", (assessment_id,))
    connection.execute(
        "DELETE FROM llm_calls WHERE context_type = 'assessment' AND context_id = ?", (assessment_id,))
    connection.execute("DELETE FROM assessments WHERE assessment_id = ?", (assessment_id,))
    connection.commit()


def insert_decision(connection, record):
    placeholders = ", ".join("?" for _ in DECISION_COLUMNS)
    try:
        cursor = connection.execute(
            f"INSERT INTO decisions ({', '.join(DECISION_COLUMNS)}) VALUES ({placeholders})",
            [record.get(column) for column in DECISION_COLUMNS])
    except Exception:
        connection.rollback()
        raise
    connection.commit()
    return cursor.lastrowid


# ---------------------------------------------------------------- model calls and chat
def insert_llm_calls(connection, context_type, context_id, calls):
    count = 0
    for call in calls:
        connection.execute(
            "INSERT INTO llm_calls (context_type, context_id, purpose, prompt_characters, "
            "                       reply_characters, estimated_tokens, seconds, called_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (context_type, context_id, call["purpose"], call["prompt_characters"],
             call["reply_characters"], call["estimated_tokens"], call["seconds"], call["called_at"]))
        count += 1
    connection.commit()
    return count


def list_llm_calls(connection, context_type=None, context_id=None):
    sql = "SELECT * FROM llm_calls"
    conditions, params = [], []
    if context_type is not None:
        conditions.append("context_type = ?")
        params.append(context_type)
    if context_id is not None:
        conditions.append("context_id = ?")
        params.append(context_id)
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY call_id"
    return _rows(connection.execute(sql, params).fetchall())


def insert_chat_turn(connection, user_id, question, answer, answer_type, cited_chunks):
    cursor = connection.execute(
        "INSERT INTO chat_turns (user_id, asked_at, question, answer, answer_type, cited_chunks) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, now_iso(), question, answer, answer_type, json.dumps(list(cited_chunks))))
    connection.commit()
    return cursor.lastrowid


def list_chat_turns(connection, user_id=None, limit=None):
    sql = "SELECT * FROM chat_turns"
    params = []
    if user_id is not None:
        sql += " WHERE user_id = ?"
        params.append(user_id)
    sql += " ORDER BY turn_id DESC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    rows = _rows(connection.execute(sql, params).fetchall())
    for row in rows:
        row["cited_chunks"] = json.loads(row["cited_chunks"])
    return rows


# ---------------------------------------------------------------- knowledge base
def replace_knowledge_chunks(connection, records):
    try:
        connection.execute("DELETE FROM knowledge_chunks")
        for record in records:
            connection.execute(
                "INSERT INTO knowledge_chunks (chunk_id, document_name, section_title, page_number, "
                "                              chunk_text, embedding) VALUES (?, ?, ?, ?, ?, ?)",
                (record["chunk_id"], record["document_name"], record["section_title"],
                 int(record["page_number"]), record["chunk_text"],
                 json.dumps([float(value) for value in record["vector"]])))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return len(records)


def load_knowledge_chunks(connection):
    rows = connection.execute(
        "SELECT chunk_id, document_name, section_title, page_number, chunk_text, embedding "
        "  FROM knowledge_chunks ORDER BY chunk_id").fetchall()
    chunks = []
    for row in rows:
        chunks.append({
            "chunk_id": row["chunk_id"],
            "document_name": row["document_name"],
            "section_title": row["section_title"],
            "page_number": row["page_number"],
            "chunk_text": row["chunk_text"],
            "vector": json.loads(row["embedding"]),
        })
    return chunks
