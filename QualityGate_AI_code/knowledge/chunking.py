"""Cuts documents into numbered sections (across page breaks) and sentence-bounded passages."""
import re

import config


def split_sections(document):
    heading = re.compile(config.SECTION_HEADING_PATTERN) if isinstance(
        config.SECTION_HEADING_PATTERN, str) else config.SECTION_HEADING_PATTERN
    name = document["document_name"]
    sections, current = [], None
    for page_number, page in enumerate(document["pages"], start=1):
        for line in page.splitlines():
            match = heading.match(line.strip())
            if match:
                current = {"document_name": name, "section_number": int(match.group(1)),
                           "section_title": match.group(2).strip(), "page_number": page_number,
                           "lines": []}
                sections.append(current)
            elif current is not None:
                current["lines"].append(line)
    numbers = [section["section_number"] for section in sections]
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(f"{name} sections are not numbered from 1: "
                         f"{', '.join(str(number) for number in numbers)}")
    result = []
    for section in sections:
        text = re.sub(r"\s+", " ", " ".join(section["lines"])).strip()
        result.append({"document_name": section["document_name"],
                       "section_number": section["section_number"],
                       "section_title": section["section_title"],
                       "page_number": section["page_number"],
                       "text": text})
    return result


def _passages(text, chunk_size, chunk_overlap):
    sentences = [s.strip() for s in re.split(config.SENTENCE_SPLIT_PATTERN, text) if s.strip()]
    passages, current = [], []
    for sentence in sentences:
        if current and len(" ".join(current + [sentence])) > chunk_size:
            passages.append(" ".join(current))
            last = current[-1]
            if len(last) <= chunk_overlap and len(last + " " + sentence) <= chunk_size:
                current = [last]
            else:
                current = []
        current.append(sentence)
    if current:
        passages.append(" ".join(current))
    return passages


def chunk_sections(sections, chunk_size, chunk_overlap):
    chunks = []
    for section in sections:
        stem = section["document_name"]
        if stem.lower().endswith(".pdf"):
            stem = stem[:-4]
        for index, passage in enumerate(_passages(section["text"], chunk_size, chunk_overlap), start=1):
            chunks.append({
                "chunk_id": f"{stem}-{section['section_number']:02d}-{index:02d}",
                "document_name": section["document_name"],
                "section_title": section["section_title"],
                "page_number": section["page_number"],
                "chunk_text": passage,
            })
    return chunks
