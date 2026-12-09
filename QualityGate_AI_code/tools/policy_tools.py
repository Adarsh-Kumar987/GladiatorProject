"""Chooses the manual documents for an NCR's exceptions and retrieves the passages."""
import config
from knowledge.vector_store import search
 
 
def _pdf(name):
    name = str(name)
    return name if name.lower().endswith(".pdf") else f"{name}.pdf"
 
 
def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]
 
 
def documents_for_exceptions(exceptions):
    documents = []
    for name in _as_list(config.CORE_POLICY_DOCUMENT):
        if _pdf(name) not in documents:
            documents.append(_pdf(name))
    for exception in exceptions:
        for document in _as_list(config.EXCEPTION_DOCUMENTS.get(exception)):
            if _pdf(document) not in documents:
                documents.append(_pdf(document))
    return documents
 
 
def policy_query(check):
    exceptions = ", ".join(check["exceptions"]) if check["exceptions"] else "NONE"
    return config.POLICY_QUERY_TEMPLATE.format(exceptions=exceptions, rule_action=check["rule_action"])
 
 
def retrieve_policy(index, check, embedder):
    return search(index, policy_query(check), embedder, config.POLICY_TOP_K, config.MIN_SCORE,
                  documents_for_exceptions(check["exceptions"]))
