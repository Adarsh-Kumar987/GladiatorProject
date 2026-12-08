"""Embeds the passages with the OCI embedding model and searches them by cosine similarity."""
import math

import config
from db import repository


def embed_in_batches(embedder, texts, batch_size):
    vectors = []
    texts = list(texts)
    for start in range(0, len(texts), batch_size):
        batch = texts[start:start + batch_size]
        result = embedder.embed_documents(batch)
        if len(result) != len(batch):
            raise ValueError(f"Embedding returned {len(result)} vectors for {len(batch)} texts")
        vectors.extend([[float(value) for value in vector] for vector in result])
    return vectors


def build_knowledge_index(connection, chunks, embedder):
    vectors = embed_in_batches(embedder, [chunk["chunk_text"] for chunk in chunks], config.EMBED_BATCH_SIZE)
    records = [dict(chunk, vector=vector) for chunk, vector in zip(chunks, vectors)]
    return repository.replace_knowledge_chunks(connection, records)


def cosine_similarity(a, b):
    if len(a) != len(b):
        raise ValueError("Vectors differ in length")
    dot = sum(x * y for x, y in zip(a, b))
    length_a = math.sqrt(sum(x * x for x in a))
    length_b = math.sqrt(sum(y * y for y in b))
    if length_a == 0 or length_b == 0:
        return 0.0
    return dot / (length_a * length_b)


def search(index, question, embedder, top_k, min_score, document_names=None):
    query = embedder.embed_query(question)
    allowed = set(document_names) if document_names is not None else None
    scored = []
    for chunk in index:
        if allowed is not None and chunk["document_name"] not in allowed:
            continue
        score = round(cosine_similarity(query, chunk["vector"]), 4)
        if score >= min_score:
            scored.append({
                "chunk_id": chunk["chunk_id"],
                "document_name": chunk["document_name"],
                "section_title": chunk["section_title"],
                "page_number": chunk["page_number"],
                "chunk_text": chunk["chunk_text"],
                "score": score,
            })
    scored.sort(key=lambda hit: -hit["score"])
    return scored[:top_k]
