"""A read-only Model Context Protocol server over the QualityGate tools."""
from mcp.server.fastmcp import FastMCP

import config
from db import repository
from knowledge.vector_store import search
from responsible_ai.guardrails import redact_pii
from tools.ncr_store import check_ncr, ncr_queue
from tools.status_tools import status_line


def build_mcp_server(dependencies):
    connection = dependencies["connection"]
    embedder = dependencies["embedder"]
    index = dependencies["index"]
    server = FastMCP(config.MCP_SERVER_NAME)

    @server.tool()
    def list_ncr_queue(limit: int = 10) -> list:
        """List the NCRs waiting for review, oldest raised first."""
        count = max(0, min(int(limit), config.MCP_QUEUE_LIMIT))
        keys = ("ncr_id", "supplier_id", "lot_id", "raised_date", "lot_value", "primary_exception", "rule_action")
        return [{key: row[key] for key in keys} for row in ncr_queue(connection)[:count]]

    @server.tool()
    def get_ncr_evaluation(ncr_id: str) -> dict:
        """Return the deterministic conformance evaluation of one NCR."""
        ncr = repository.get_ncr(connection, ncr_id)
        if ncr is None:
            return {"error": config.UNKNOWN_NCR_MESSAGE.format(ncr_id=ncr_id)}
        return check_ncr(connection, ncr)

    @server.tool()
    def get_lot_history(lot_id: str) -> dict:
        """Return a lot, its part and the NCRs raised on it."""
        lot = repository.get_lot(connection, lot_id)
        if lot is None:
            return {"error": config.UNKNOWN_LOT_MESSAGE.format(lot_id=lot_id)}
        ncrs = [{"ncr_id": row["ncr_id"], "raised_date": row["raised_date"], "status": row["status"],
                 "disposition_cost": row["disposition_cost"]}
                for row in repository.list_lot_ncrs(connection, lot_id)]
        return {"lot": lot, "part": repository.get_part(connection, lot["part_no"]), "ncrs": ncrs}

    @server.tool()
    def get_ncr_status(ncr_id: str) -> str:
        """Return the plain-language status of one NCR."""
        return status_line(ncr_id, repository.get_ncr(connection, ncr_id))

    @server.tool()
    def search_policy(question: str) -> list:
        """Search the quality manual for passages that answer a question."""
        masked = redact_pii(question)["text"]
        hits = search(index, masked, embedder, config.TOP_K, config.MIN_SCORE)
        return [{"chunk_id": hit["chunk_id"], "document_name": hit["document_name"],
                 "page_number": hit["page_number"], "score": hit["score"], "chunk_text": hit["chunk_text"]}
                for hit in hits]

    return server
