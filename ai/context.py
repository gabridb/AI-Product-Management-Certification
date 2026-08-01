"""4.1 Bounded context — the window Agent 2 is handed instead of the whole document.

This is what makes `search_in_document` mean anything: an agent given the entire file
has no reason to ask for more, and §T.8's anti-theater guard measures the length of
this window to prove it was not.
"""

from __future__ import annotations

import re

from ai.config import CONTEXT_CHARS, HEADER_THRESHOLD, SIGNATURES_THRESHOLD

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


def paragraph_bounds(document: str) -> list[tuple[int, int]]:
    """(start, end) of each paragraph, blank-line separated."""

    bounds, cursor = [], 0
    for match in _PARAGRAPH_BREAK.finditer(document):
        bounds.append((cursor, match.start()))
        cursor = match.end()
    bounds.append((cursor, len(document)))
    return [(start, end) for start, end in bounds if end > start]


def surrounding_paragraph(document: str, position: int, context_chars: int = CONTEXT_CHARS) -> str:
    """The text around `position`: ± `context_chars`, cut back to paragraph boundaries.

    Whole paragraphs when they fit inside the window, a hard character window when
    they do not — a single paragraph longer than the window must not drag the whole
    document into the prompt. That is the §T.8 anti-theater guard's real content:
    `search_in_document` only means something if the agent was not handed the whole
    file to begin with, so on any document longer than 2 x `context_chars` this must
    return less than the document.
    """

    if not document:
        return ""
    position = max(0, min(position, len(document)))
    window_start = max(0, position - context_chars)
    window_end = min(len(document), position + context_chars)

    start, end = window_start, window_end
    for para_start, para_end in paragraph_bounds(document):
        if para_start <= position < para_end or para_start == position:
            start = para_start if para_start >= window_start else window_start
            end = para_end if para_end <= window_end else window_end
            break
    # Pull in whole neighbouring paragraphs while they still fit in the window.
    for para_start, para_end in paragraph_bounds(document):
        if para_end <= start and para_start >= window_start:
            start = min(start, para_start)
        if para_start >= end and para_end <= window_end:
            end = max(end, para_end)
    return document[start:end].strip("\n")


def zone_label(position: int, document_length: int) -> str:
    """`header` / `body` / `signatures` for a first-mention offset (§2 thresholds).

    Cheap, and exactly the signal case 4 turns on: a name that appears only in the
    closing block is the judge who signed, not a party.
    """

    if document_length <= 0:
        return "body"
    ratio = position / document_length
    if ratio < HEADER_THRESHOLD:
        return "header"
    if ratio > SIGNATURES_THRESHOLD:
        return "signatures"
    return "body"
