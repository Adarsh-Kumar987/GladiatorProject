"""The only module that creates OCI clients; every model call passes through call_model."""
import math
import os
import time

import config
from db.repository import now_iso


def make_client():
    import oci
    oci_config = oci.config.from_file(os.path.expanduser(config.OCI_CONFIG_FILE), config.OCI_PROFILE)
    return oci.generative_ai_inference.GenerativeAiInferenceClient(
        oci_config,
        service_endpoint=config.OCI_ENDPOINT,
        retry_strategy=oci.retry.DEFAULT_RETRY_STRATEGY,
        timeout=config.OCI_TIMEOUT,
    )


def make_chat_model(temperature=None, max_tokens=None):
    from langchain_oci import ChatOCIGenAI
    return ChatOCIGenAI(
        model_id=config.OCI_CHAT_MODEL_ID,
        service_endpoint=config.OCI_ENDPOINT,
        compartment_id=config.OCI_COMPARTMENT_ID,
        client=make_client(),
        model_kwargs={
            "temperature": config.LLM_TEMPERATURE if temperature is None else temperature,
            "max_tokens": config.LLM_MAX_TOKENS if max_tokens is None else max_tokens,
        },
    )


def make_embedder():
    from langchain_oci import OCIGenAIEmbeddings
    return OCIGenAIEmbeddings(
        model_id=config.OCI_EMBED_MODEL_ID,
        service_endpoint=config.OCI_ENDPOINT,
        compartment_id=config.OCI_COMPARTMENT_ID,
        client=make_client(),
    )


def _reply_text(reply):
    content = getattr(reply, "content", reply)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif isinstance(getattr(part, "text", None), str):
                parts.append(part.text)
        return "".join(parts)
    return "" if content is None else str(content)


def call_model(llm, prompt, purpose, call_log):
    """One timed model call, logged to call_log; returns the stripped reply text."""
    if purpose not in config.LLM_PURPOSES:
        raise ValueError(f"Unknown model purpose: {purpose}")
    called_at = now_iso()
    started = time.perf_counter()
    reply = llm.invoke(prompt)
    seconds = round(time.perf_counter() - started, 3)
    text = _reply_text(reply).strip()
    call_log.append({
        "purpose": purpose,
        "prompt_characters": len(prompt),
        "reply_characters": len(text),
        "estimated_tokens": math.ceil((len(prompt) + len(text)) / config.CHARACTERS_PER_TOKEN),
        "seconds": seconds,
        "called_at": called_at,
    })
    return text
