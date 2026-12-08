"""Reads the multi-page quality manual: one page at a time, header and footer removed and checked."""
import re
from pathlib import Path

import config


def _compiled(pattern):
    return pattern if hasattr(pattern, "match") else re.compile(pattern)


def clean_page(text, document_name, page_number, page_count):
    footer_pattern = _compiled(config.PAGE_FOOTER_PATTERN)
    header_pattern = _compiled(config.PAGE_HEADER_PATTERN)
    kept, footers = [], []
    for line in (text or "").splitlines():
        stripped = line.strip()
        footer = footer_pattern.match(stripped)
        if footer:
            footers.append((int(footer.group(1)), int(footer.group(2))))
            continue
        if header_pattern.match(stripped):
            continue
        kept.append(line)
    if len(footers) != 1 or footers[0] != (page_number, page_count):
        raise ValueError(f"{document_name} page {page_number} footer does not read "
                         f"Page {page_number} of {page_count}")
    return "\n".join(kept).strip()


def extract_documents(docs_directory, expected_documents):
    from pypdf import PdfReader

    directory = Path(docs_directory)
    found = sorted(path.name for path in directory.glob("*.pdf")) if directory.exists() else []
    expected = set(expected_documents)
    missing = sorted(expected - set(found))
    unexpected = sorted(set(found) - expected)
    if missing or unexpected:
        raise ValueError(f"Documents missing: {', '.join(missing) or 'none'}; "
                         f"unexpected: {', '.join(unexpected) or 'none'}")
    documents = []
    for name in sorted(found):
        reader = PdfReader(str(directory / name))
        page_count = len(reader.pages)
        if page_count < config.MIN_DOCUMENT_PAGES or page_count > config.MAX_DOCUMENT_PAGES:
            raise ValueError(f"{name} has {page_count} pages; expected "
                             f"{config.MIN_DOCUMENT_PAGES} to {config.MAX_DOCUMENT_PAGES}")
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            cleaned = clean_page(page.extract_text() or "", name, index, page_count)
            if not cleaned:
                raise ValueError(f"{name} has a page with no text")
            pages.append(cleaned)
        documents.append({"document_name": name, "pages": pages, "text": "\n".join(pages)})
    return documents
