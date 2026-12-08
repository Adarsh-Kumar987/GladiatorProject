"""The quality chatbot: status and lot answers from the database, policy answers from the manual."""
import re

import config
from db import repository
from knowledge.vector_store import search
from llm.oci_models import call_model
from responsible_ai.guardrails import screen_input, screen_output
from tools.status_tools import lot_line, status_line


class ConversationMemory:
    def __init__(self, max_turns):
        self.max_turns = max_turns
        self._turns = {}

    def add(self, user_id, role, text):
        self._turns.setdefault(user_id, []).append({"role": role, "text": text})

    def recent(self, user_id):
        turns = self._turns.get(user_id, [])
        return [dict(turn) for turn in turns[-self.max_turns:]] if self.max_turns > 0 else []

    def history_text(self, user_id):
        turns = self.recent(user_id)
        if not turns:
            return "(none)"
        return "\n".join(f"{turn['role']}: {turn['text']}" for turn in turns)


def extract_ids(pattern, text):
    found = []
    for match in re.finditer(pattern, text or "", flags=re.IGNORECASE):
        value = match.group(0).upper()
        if value not in found:
            found.append(value)
    return found


class ChatAssistant:
    def __init__(self, connection, llm, embedder, index, memory=None):
        self.connection = connection
        self.llm = llm
        self.embedder = embedder
        self.index = index
        self.memory = memory if memory is not None else ConversationMemory(config.CHAT_MEMORY_TURNS)

    def handle(self, user, message):
        user_id = user["user_id"]
        screened = screen_input(message)
        question = screened["text"]
        if not screened["allowed"]:
            turn_id = repository.insert_chat_turn(self.connection, user_id, question,
                                                  config.BLOCKED_MESSAGE, "blocked", [])
            return {"turn_id": turn_id, "answer": config.BLOCKED_MESSAGE, "answer_type": "blocked",
                    "cited_chunks": [], "redacted": screened["redacted"]}

        supplier_id = user.get("supplier_id") if user.get("role") == "SUPPLIER" else None
        calls, cited = [], []
        ncr_ids = extract_ids(config.NCR_ID_PATTERN, question)
        lot_ids = extract_ids(config.LOT_ID_PATTERN, question)
        if ncr_ids:
            answer = " ".join(status_line(ncr_id, repository.get_ncr(self.connection, ncr_id), supplier_id)
                              for ncr_id in ncr_ids)
            answer_type = "status"
        elif lot_ids:
            lines = []
            for lot_id in lot_ids:
                lot = repository.get_lot(self.connection, lot_id)
                part = repository.get_part(self.connection, lot["part_no"]) if lot else None
                count = len(repository.list_lot_ncrs(self.connection, lot_id)) if lot else 0
                lines.append(lot_line(lot_id, lot, part, count, supplier_id))
            answer = " ".join(lines)
            answer_type = "lot"
        else:
            hits = search(self.index, question, self.embedder, config.TOP_K, config.MIN_SCORE)
            if not hits:
                answer, answer_type = config.CHAT_REFUSAL, "refused"
            else:
                context = "\n".join(f"[{hit['chunk_id']}] (page {hit['page_number']}) {hit['chunk_text']}"
                                    for hit in hits)
                prompt = config.CHAT_PROMPT.format(context=context,
                                                   history=self.memory.history_text(user_id),
                                                   question=question)
                answer = screen_output(call_model(self.llm, prompt, "chat_policy", calls))
                answer_type = "policy"
                cited = [hit["chunk_id"] for hit in hits]

        turn_id = repository.insert_chat_turn(self.connection, user_id, question, answer, answer_type, cited)
        if calls:
            repository.insert_llm_calls(self.connection, "chat", str(turn_id), calls)
        self.memory.add(user_id, "user", question)
        self.memory.add(user_id, "assistant", answer)
        return {"turn_id": turn_id, "answer": answer, "answer_type": answer_type,
                "cited_chunks": cited, "redacted": screened["redacted"]}
