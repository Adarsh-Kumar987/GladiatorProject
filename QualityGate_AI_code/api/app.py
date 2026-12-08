"""The FastAPI REST service: sign-in, roles, supplier scoping and segregation of duties."""
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException

import config
from agentic.graph import (build_assessment_graph, open_checkpointer, resume_assessment,
                           start_assessment, waiting_for_decision)
from api.schemas import (AssessmentResponse, ChatRequest, ChatResponse, DecisionRequest, LotHistory,
                         NcrDetail, NcrRaise, QueueRow, RaiseResponse, SignInRequest, SignInResponse,
                         SupplierNcr, SupplierResponseIn, SupplierResponseOut)
from api.security import new_token, require, verify_password
from chat.assistant import ChatAssistant
from db import repository
from db.connection import connect
from modeling.registry import load_model
from tools.ncr_store import (check_ncr, ncr_queue, raise_ncr, record_supplier_response)
from tools.prediction_tools import predict_ncr_outcomes

MODEL_NAMES = [config.DISPOSITION_MODEL_NAME, config.REWORK_MODEL_NAME, config.NOTE_MODEL_NAME]


def _missing_prerequisites(database_path):
    problems = []
    database_ready = False
    if not Path(database_path).exists():
        problems.append(f"Database {database_path} not found - run run_setup_database.py")
    else:
        probe = connect(database_path)
        try:
            users = probe.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            database_ready = True
            if users == 0:
                problems.append(f"Database {database_path} has no users - run run_setup_database.py")
        except Exception:
            problems.append(f"Database {database_path} has no users - run run_setup_database.py")
        finally:
            probe.close()
    for name in MODEL_NAMES:
        if not (Path(config.MODEL_DIRECTORY) / f"{name}.joblib").exists():
            problems.append(f"Model {name} not found - run run_model_training.py")
    if database_ready:
        probe = connect(database_path)
        try:
            chunks = probe.execute("SELECT COUNT(*) FROM knowledge_chunks").fetchone()[0]
        except Exception:
            chunks = 0
        finally:
            probe.close()
        if chunks == 0:
            problems.append("The knowledge base is empty - run run_knowledge_indexing.py")
    return problems


def _assessment_response(record):
    return AssessmentResponse(**{key: record.get(key) for key in AssessmentResponse.model_fields
                                 if record.get(key) is not None})


def create_app(llm=None, embedder=None, database_path=None, checkpoint_path=None):
    database_path = database_path or config.DATABASE_PATH
    checkpoint_path = checkpoint_path or config.CHECKPOINT_PATH
    problems = _missing_prerequisites(database_path)
    if problems:
        raise RuntimeError("\n".join(problems))

    if llm is None or embedder is None:
        from llm.oci_models import make_chat_model, make_embedder
        llm = llm if llm is not None else make_chat_model()
        embedder = embedder if embedder is not None else make_embedder()

    connection = connect(database_path)
    disposition_model = load_model(config.DISPOSITION_MODEL_NAME)
    rework_model = load_model(config.REWORK_MODEL_NAME)
    note_model = load_model(config.NOTE_MODEL_NAME)
    index = repository.load_knowledge_chunks(connection)
    dependencies = {
        "connection": connection, "llm": llm, "embedder": embedder, "index": index,
        "disposition_model": disposition_model, "rework_model": rework_model, "note_model": note_model,
    }
    checkpointer = open_checkpointer(checkpoint_path)
    graph = build_assessment_graph(dependencies, checkpointer)
    assistant = ChatAssistant(connection, llm, embedder, index)

    app = FastAPI(title="QualityGate AI", version="1.0",
                  description="Nonconformance disposition on OCI Generative AI")
    app.state.connection = connection
    app.state.graph = graph
    app.state.dependencies = dependencies
    app.state.assistant = assistant

    # ------------------------------------------------------------ health and sessions
    @app.get("/health")
    def health():
        return {"status": "ok", "indexed_chunks": len(index), "models": list(MODEL_NAMES)}

    @app.post("/auth/sign-in", response_model=SignInResponse)
    def sign_in(body: SignInRequest):
        user = repository.get_user_by_username(connection, body.username)
        if user is None or not verify_password(body.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail=config.MSG_BAD_CREDENTIALS)
        now = datetime.now(timezone.utc)
        created_at = now.strftime("%Y-%m-%dT%H:%M:%S")
        expires_at = (now + timedelta(hours=config.SESSION_HOURS)).strftime("%Y-%m-%dT%H:%M:%S")
        token = new_token()
        repository.create_session(connection, token, user["user_id"], created_at, expires_at)
        return SignInResponse(token=token, username=user["username"], full_name=user["full_name"],
                              role=user["role"], supplier_id=user["supplier_id"], expires_at=expires_at)

    @app.post("/auth/sign-out")
    def sign_out(session: dict = Depends(require())):
        repository.end_session(connection, session["token"], repository.now_iso())
        return {"signed_out": True}

    # ------------------------------------------------------------ NCRs and lots
    @app.get("/ncrs/queue", response_model=list[QueueRow])
    def queue(session: dict = Depends(require("queue"))):
        return ncr_queue(connection)

    @app.post("/ncrs", response_model=RaiseResponse, status_code=201)
    def raise_new(body: NcrRaise, session: dict = Depends(require("raise"))):
        try:
            return raise_ncr(connection, body.model_dump(), config.AS_OF_DATE)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))

    @app.get("/ncrs/{ncr_id}", response_model=NcrDetail)
    def ncr_detail(ncr_id: str, session: dict = Depends(require("ncr"))):
        ncr = repository.get_ncr(connection, ncr_id)
        if ncr is None:
            raise HTTPException(status_code=404, detail=config.UNKNOWN_NCR_MESSAGE.format(ncr_id=ncr_id))
        check = check_ncr(connection, ncr)
        supplier = repository.get_supplier(connection, ncr["supplier_id"])
        prediction = predict_ncr_outcomes(disposition_model, rework_model, note_model, ncr, check, supplier)
        return NcrDetail(ncr=ncr, check=check, prediction=prediction,
                         status_history=repository.get_status_history(connection, ncr_id))

    @app.get("/lots/{lot_id}/history", response_model=LotHistory)
    def lot_history(lot_id: str, session: dict = Depends(require("lot"))):
        lot = repository.get_lot(connection, lot_id)
        if lot is None:
            raise HTTPException(status_code=404, detail=config.UNKNOWN_LOT_MESSAGE.format(lot_id=lot_id))
        ncrs = [{"ncr_id": row["ncr_id"], "raised_date": row["raised_date"], "status": row["status"],
                 "disposition_cost": row["disposition_cost"]}
                for row in repository.list_lot_ncrs(connection, lot_id)]
        return LotHistory(lot=lot, part=repository.get_part(connection, lot["part_no"]),
                          supplier=repository.get_supplier(connection, lot["supplier_id"]), ncrs=ncrs)

    # ------------------------------------------------------------ supplier routes
    @app.get("/supplier/ncrs", response_model=list[SupplierNcr])
    def own_ncrs(session: dict = Depends(require("own_ncrs"))):
        return repository.list_supplier_ncrs(connection, session["supplier_id"])

    @app.post("/supplier/ncrs/{ncr_id}/response", response_model=SupplierResponseOut, status_code=201)
    def respond(ncr_id: str, body: SupplierResponseIn, session: dict = Depends(require("respond"))):
        try:
            return record_supplier_response(connection, session["supplier_id"], ncr_id, body.root_cause,
                                            body.corrective_action, repository.now_iso())
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error).strip("'\""))
        except PermissionError as error:
            raise HTTPException(status_code=422, detail=str(error))
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error))

    # ------------------------------------------------------------ assessments
    @app.post("/ncrs/{ncr_id}/assessments", response_model=AssessmentResponse, status_code=201)
    def open_assessment(ncr_id: str, session: dict = Depends(require("assess"))):
        ncr = repository.get_ncr(connection, ncr_id)
        if ncr is None:
            raise HTTPException(status_code=404, detail=config.UNKNOWN_NCR_MESSAGE.format(ncr_id=ncr_id))
        if ncr["status"] != "OPEN":
            raise HTTPException(status_code=409, detail=config.MSG_NOT_OPEN.format(ncr_id=ncr_id))
        assessment_id = config.ASSESSMENT_ID_PREFIX + uuid.uuid4().hex[:8].upper()
        try:
            state = start_assessment(graph, assessment_id, ncr_id, session["user_id"])
        except Exception:
            current = repository.get_ncr(connection, ncr_id)
            if current is not None and current["status"] == "UNDER_REVIEW":
                repository.set_ncr_status(connection, ncr_id, "OPEN", repository.now_iso())
            repository.delete_assessment(connection, assessment_id)
            raise HTTPException(status_code=502, detail=config.MSG_ASSESSMENT_FAILED)
        if state.get("status") == "FAILED":
            return AssessmentResponse(assessment_id=assessment_id, ncr_id=ncr_id, status="FAILED",
                                      opened_by=session["user_id"])
        return _assessment_response(repository.get_assessment(connection, assessment_id))

    @app.get("/assessments", response_model=list[AssessmentResponse])
    def assessments(status: Optional[str] = None, session: dict = Depends(require("decide"))):
        return [_assessment_response(record) for record in repository.list_assessments(connection, status)]

    @app.get("/assessments/{assessment_id}", response_model=AssessmentResponse)
    def assessment(assessment_id: str, session: dict = Depends(require("ncr"))):
        record = repository.get_assessment(connection, assessment_id)
        if record is None:
            raise HTTPException(status_code=404,
                                detail=config.MSG_UNKNOWN_ASSESSMENT.format(assessment_id=assessment_id))
        return _assessment_response(record)

    @app.post("/assessments/{assessment_id}/decision", response_model=AssessmentResponse)
    def decide(assessment_id: str, body: DecisionRequest, session: dict = Depends(require("decide"))):
        record = repository.get_assessment(connection, assessment_id)
        if record is None:
            raise HTTPException(status_code=404,
                                detail=config.MSG_UNKNOWN_ASSESSMENT.format(assessment_id=assessment_id))
        if record["status"] != "AWAITING_DECISION" or not waiting_for_decision(graph, assessment_id):
            raise HTTPException(status_code=409,
                                detail=config.MSG_NOT_AWAITING.format(assessment_id=assessment_id))
        if record["opened_by"] == session["user_id"]:
            raise HTTPException(status_code=403, detail=config.MSG_SAME_PERSON)
        values = graph.get_state({"configurable": {"thread_id": assessment_id}}).values
        allowed = values.get("check", {}).get("allowed_actions", [])
        if body.final_action not in allowed:
            raise HTTPException(status_code=422,
                                detail=config.MSG_ACTION_NOT_ALLOWED.format(final_action=body.final_action))
        try:
            resume_assessment(graph, assessment_id, {"decided_by": session["user_id"],
                                                     "final_action": body.final_action,
                                                     "comment": body.comment})
        except Exception:
            raise HTTPException(status_code=502, detail=config.MSG_ASSESSMENT_FAILED)
        return _assessment_response(repository.get_assessment(connection, assessment_id))

    # ------------------------------------------------------------ chat and audit
    @app.post("/chat", response_model=ChatResponse)
    def chat(body: ChatRequest, session: dict = Depends(require("chat"))):
        return assistant.handle(session, body.message)

    @app.get("/audit/llm-calls")
    def audit(context_type: Optional[str] = None, context_id: Optional[str] = None,
              session: dict = Depends(require("audit"))):
        calls = repository.list_llm_calls(connection, context_type, context_id)
        return {"calls": calls, "total_calls": len(calls),
                "total_estimated_tokens": sum(call["estimated_tokens"] for call in calls)}

    return app
