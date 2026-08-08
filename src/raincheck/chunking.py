import html
import re

MIN_SECTION_CHARS = 200
MAX_CHUNK_CHARS = 1200
OVERLAP_CHARS = 150

# Dropped by title, along with anything nested under them. These carry citation
# scaffolding rather than anything a traveller asked about, and they otherwise
# dominate the index because they are long and full of proper nouns.
BOILERPLATE_TITLES = {
    "references",
    "external links",
    "see also",
    "further reading",
    "notes",
    "bibliography",
    "gallery",
}

HEADING = re.compile(r"^(={2,6})\s*(.+?)\s*=*\s*$", re.MULTILINE)
REF_TAG = re.compile(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", re.DOTALL | re.IGNORECASE)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
HTML_TAG = re.compile(r"<[^>]+>")
DROPPED_LINK_PREFIX = re.compile(r"^\s*(file|image|category)\s*:", re.IGNORECASE)
BOLD_ITALIC = re.compile(r"'{2,5}")
LIST_MARKER = re.compile(r"^[*#:;]+\s*", re.MULTILINE)
BLANK_LINES = re.compile(r"\n{3,}")
SPACES = re.compile(r"[ \t]{2,}")


def _remove_balanced(text: str, opener: str, closer: str) -> str:
    """Drop opener/closer regions including nested ones, which regex cannot do."""
    out = []
    depth = 0
    i = 0
    while i < len(text):
        if text.startswith(opener, i):
            depth += 1
            i += len(opener)
        elif depth and text.startswith(closer, i):
            depth -= 1
            i += len(closer)
        elif depth:
            i += 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _resolve_links(text: str) -> str:
    """Keep the display text of wikilinks, drop file, image and category links."""
    out = []
    i = 0
    while i < len(text):
        if not text.startswith("[[", i):
            out.append(text[i])
            i += 1
            continue
        depth = 0
        j = i
        while j < len(text):
            if text.startswith("[[", j):
                depth += 1
                j += 2
            elif text.startswith("]]", j):
                depth -= 1
                j += 2
                if depth == 0:
                    break
            else:
                j += 1
        inner = text[i + 2 : j - 2]
        if not DROPPED_LINK_PREFIX.match(inner):
            out.append(_resolve_links(inner).split("|")[-1])
        i = j
    return "".join(out)


def strip_markup(text: str) -> str:
    text = REF_TAG.sub(" ", text)
    text = COMMENT.sub(" ", text)
    text = _remove_balanced(text, "{{", "}}")
    text = _remove_balanced(text, "{|", "|}")
    text = _resolve_links(text)
    text = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\]", "", text)
    text = HTML_TAG.sub(" ", text)
    # Wikitext carries &nbsp; and friends through verbatim, and an embedding of
    # "130&nbsp;km" is not an embedding of "130 km".
    text = html.unescape(text).replace("\xa0", " ")
    text = BOLD_ITALIC.sub("", text)
    text = LIST_MARKER.sub("", text)
    text = SPACES.sub(" ", text)
    text = BLANK_LINES.sub("\n\n", text)
    return text.strip()


def split_sections(wikitext: str) -> list[tuple[str, str]]:
    """Section path and raw body for each heading, lead section included."""
    sections = []
    stack = []
    matches = list(HEADING.finditer(wikitext))

    lead = wikitext[: matches[0].start()] if matches else wikitext
    if lead.strip():
        sections.append(("Introduction", lead))

    for index, match in enumerate(matches):
        level = len(match.group(1))
        title = match.group(2).strip()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(wikitext)
        body = wikitext[match.end() : end]

        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        sections.append((" > ".join(t for _, t in stack), body))
    return sections


def _is_boilerplate(path: str) -> bool:
    # Prefix rather than exact match: "Gallery of places of interest to tourism"
    # is the same boilerplate as "Gallery".
    parts = [part.strip().lower() for part in path.split(">")]
    return any(part.startswith(title) for part in parts for title in BOILERPLATE_TITLES)


def _merge_short(sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Fold a section under the minimum into the one after it.

    A heading with two lines under it is not worth its own embedding, and on
    Wikivoyage those are usually a parent like "Do" sitting above the real
    content.
    """
    merged = []
    carried = ""
    for path, body in sections:
        body = f"{carried}\n\n{body}".strip() if carried else body
        carried = ""
        if len(body) < MIN_SECTION_CHARS:
            carried = body
            continue
        merged.append((path, body))
    if carried and merged:
        path, body = merged[-1]
        merged[-1] = (path, f"{body}\n\n{carried}".strip())
    elif carried:
        merged.append((sections[-1][0], carried))
    return merged


def _split_paragraph(paragraph: str) -> list[str]:
    """Hard split for a single paragraph longer than the chunk cap."""
    pieces = []
    start = 0
    while start < len(paragraph):
        end = start + MAX_CHUNK_CHARS
        if len(paragraph) - end < MIN_SECTION_CHARS:
            # Pull the final window back to the end instead of leaving a sliver
            # behind it. Two characters of trailing text is not worth embedding.
            pieces.append(paragraph[max(0, len(paragraph) - MAX_CHUNK_CHARS) :])
            break
        pieces.append(paragraph[start:end])
        start += MAX_CHUNK_CHARS - OVERLAP_CHARS
    return pieces


def _absorb_small(pieces: list[str]) -> list[str]:
    out = []
    for piece in pieces:
        fits = out and len(out[-1]) + len(piece) + 2 <= MAX_CHUNK_CHARS
        if fits and len(piece) < MIN_SECTION_CHARS:
            out[-1] = f"{out[-1]}\n\n{piece}"
        else:
            out.append(piece)
    return out


def split_long(body: str) -> list[str]:
    if len(body) <= MAX_CHUNK_CHARS:
        return [body]
    chunks = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", body):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) > MAX_CHUNK_CHARS:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_split_paragraph(paragraph))
            continue
        if current and len(current) + len(paragraph) + 2 > MAX_CHUNK_CHARS:
            chunks.append(current)
            # Carry overlap only when it still fits, otherwise the prefix pushes
            # the next chunk past the cap it was just split to respect.
            overlap = current[-OVERLAP_CHARS:]
            fits = len(overlap) + len(paragraph) + 2 <= MAX_CHUNK_CHARS
            current = f"{overlap}\n\n{paragraph}" if fits else paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph
    if current:
        chunks.append(current)
    return _absorb_small(chunks)


def chunk_page(page: dict) -> list[dict]:
    """Section aware chunks for one wiki page, ready for the index."""
    rows = []
    # Comments go first. A heading written "== History ==<!-- note -->" otherwise
    # carries the comment into the section title.
    wikitext = COMMENT.sub(" ", page["wikitext"])
    kept = [
        (path, strip_markup(body))
        for path, body in split_sections(wikitext)
        if not _is_boilerplate(path)
    ]
    for path, body in _merge_short([(p, b) for p, b in kept if b.strip()]):
        for piece in split_long(body):
            piece = piece.strip()
            if not piece:
                continue
            index = len(rows)
            rows.append(
                {
                    "chunk_id": f"{page['destination_slug']}-{page['source']}-{index:04d}",
                    "destination_slug": page["destination_slug"],
                    "source": page["source"],
                    "page_title": page["page_title"],
                    "section_path": path,
                    "chunk_index": index,
                    "body": piece,
                    "char_count": len(piece),
                }
            )
    return rows
