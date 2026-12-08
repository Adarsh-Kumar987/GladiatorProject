"""Chooses the manual documents for an NCR's exceptions and retrieves the passages."""
import config
from knowledge.vector_store import search


def _pdf(name):
    return name if str(name).lower().endswith(".pdf") else f"{name}.pdf"


def documents_for_exceptions(exceptions):
    documents = [_pdf(config.CORE_POLICY_DOCUMENT)]
    for name in exceptions:
        document = config.EXCEPTION_DOCUMENTS.get(name)
        if document is not None and _pdf(document) not in documents:
            documents.append(_pdf(document))
    return documents


def policy_query(check):
    exceptions = ", ".join(check["exceptions"]) if check["exceptions"] else "NONE"
    return config.POLICY_QUERY_TEMPLATE.format(exceptions=exceptions, rule_action=check["rule_action"])


def retrieve_policy(index, check, embedder):
    return search(index, policy_query(check), embedder, config.POLICY_TOP_K, config.MIN_SCORE,
                  documents_for_exceptions(check["exceptions"]))
