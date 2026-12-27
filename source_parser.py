from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser

from models import Source, utc_now_iso

BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "div", "dl", "fieldset",
    "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5",
    "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section",
    "table", "tr", "ul",
}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
ALWAYS_HIDDEN_TAGS = {"script", "style", "noscript", "template"}
HIDDEN_STYLE_RE = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE)
HIDDEN_CLASS_RE = re.compile(r"\b(?:hidden|hide|sr-only)\b", re.IGNORECASE)
REFERENCE_RE = re.compile(r"\d+\s*[:：]\s*\d+")
TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"[ \t\r\f\v\xa0\u2009\u202f]+")
ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200d\ufeff\u2060]")

KNOWN_BIBLE_VERSIONS = (
    r"RST(?:95|77)?|RSZ|SYNO|SYN|NRT|RBO(?:15)?|RSP|CARS[TA]?|CAS|IBS|BTP|BTI|KAZ|"
    r"UBIO|OGIENKO|UKR|UTP|CUV|"
    r"СПП?|СИНОД|СИН|НРП|РБО|РСП|СДП|ЦСЯ?|БТИ|МБО|ОГИЕНКО|КУЛ|ХОМЕНКО|ПЦЯ|"
    r"KJV|NKJV|NIV|ESV|NASB(?:95)?|NLT|CSB|HCSB|NRSV|RSV|AMP|MSG|ERV|ASV|WEB|YLT|"
    r"DARBY|TLB|CEV|GNT|NET|BBE|LUT|SCH|ELB|LSG|NEG|RVR(?:60|95)?|NVI"
)
# Match a known Bible translation tag in () or [] (at the end or standalone),
# or a short uppercase ASCII code like (RST95) / (ESV20) at the very end.
TRAILING_VERSION_RE = re.compile(
    rf"(?:^|[\s,.;])[\(\[]\s*(?P<ver>(?:{KNOWN_BIBLE_VERSIONS})|[A-Z]{{2,6}}\d{{0,2}})\s*[\)\]]\s*$",
    re.IGNORECASE,
)
# Match a Bible reference at the end of verse text:
# e.g. "Ис 9:6", "(Ин. 3:16)", "1-е Коринфянам 13:4-7", "1 Кор 13:4–8", "Псалом 22:1".
# Requires an uppercase book name (or leading digit ordinal) to avoid matching times like "в 18:30".
_BOOK_ORDINAL = r"(?:[1-3]\s*(?:[-–—]?\s*(?:е|ое|я|ая|st|nd|rd))?\s+|(?:I{1,3}|IV)\s+)?"
_BOOK_NAME = r"[A-ZА-ЯЁ][A-Za-zА-Яа-яЁё.]{1,22}(?:\s+[А-Яа-яЁёA-Za-z]{2,14})?"
_CHAPTER_VERSE = r"\d{1,3}\s*[:：]\s*\d{1,3}(?:\s*[-–—]\s*\d{1,3}(?:\s*[:：]\s*\d{1,3})?|\s*,\s*\d{1,3})*"
TRAILING_BIBLE_REF_RE = re.compile(
    rf"(?:^|(?<=[\s.!?;\n—–]))"
    rf"(?:[\(\[]\s*)?(?P<ref>{_BOOK_ORDINAL}{_BOOK_NAME}\s+{_CHAPTER_VERSE})(?:\s*[\)\]])?"
    rf"[\s.]*$",
)


def _attrs_dict(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
    return {key.lower(): (value or "") for key, value in attrs}


def _is_hidden_node(tag: str, attrs: dict[str, str]) -> bool:
    if tag in ALWAYS_HIDDEN_TAGS:
        return True
    if "hidden" in attrs:
        return True
    if attrs.get("aria-hidden", "").lower() == "true":
        return True
    if HIDDEN_STYLE_RE.search(attrs.get("style", "")):
        return True
    return bool(HIDDEN_CLASS_RE.search(attrs.get("class", "")))


def _normalize_lines(raw: str) -> str:
    cleaned = ZERO_WIDTH_RE.sub("", raw)
    lines = [WHITESPACE_RE.sub(" ", line).strip() for line in cleaned.split("\n")]
    return "\n".join(line for line in lines if line)


class _VisibleTextParser(HTMLParser):
    """Extract visible text, preserving line breaks and dropping hidden nodes.

    Using the stdlib parser instead of regexes avoids the common failures:
    ``display: none`` with a space, ``hidden`` attributes, nested spans,
    malformed closing tags inside hidden elements, ``<script>``/``<style>``,
    and class-based hidden elements.
    """

    def __init__(self, extract_bible_header: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.header_parts: list[str] = []
        self.extract_bible_header = extract_bible_header
        self._header_extracted = False
        # Stack of (tag, is_hidden, is_bible_header)
        self._stack: list[tuple[str, bool, bool]] = []
        self._hidden_depth = 0
        self._header_depth = 0
        self._sup_depth = 0
        self._sup_parts: list[str] = []

    def _has_class(self, attrs: dict[str, str], class_name: str) -> bool:
        return class_name in attrs.get("class", "").lower().split()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        ad = _attrs_dict(attrs)
        if tag in VOID_TAGS:
            if self._hidden_depth:
                return
            if tag in {"br", "hr"}:
                if self._header_depth:
                    self.header_parts.append(" ")
                else:
                    self.parts.append("\n")
            return

        is_hidden = _is_hidden_node(tag, ad)
        is_header = (
            self.extract_bible_header
            and not self._header_extracted
            and not self._hidden_depth
            and not is_hidden
            and not self._header_depth
            and self._has_class(ad, "bible-header")
        )
        if is_header:
            self._header_extracted = True
            self._header_depth += 1
        elif self._header_depth:
            self._header_depth += 1

        if is_hidden:
            self._hidden_depth += 1
        if self.extract_bible_header and not self._hidden_depth and not self._header_depth and tag == "sup":
            self._sup_depth += 1
            if self._sup_depth == 1:
                self._sup_parts = []
        if not self._hidden_depth and not self._header_depth and tag in BLOCK_TAGS:
            self.parts.append("\n")
        self._stack.append((tag, is_hidden, is_header))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self._hidden_depth:
            return
        if tag == "br" or tag in BLOCK_TAGS:
            if self._header_depth:
                self.header_parts.append(" ")
            else:
                self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        # Find the nearest matching open tag so malformed markup inside a hidden
        # element (e.g. <span hidden><b>text</span> after) doesn't hide the rest.
        match_idx = -1
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == tag:
                match_idx = idx
                break
        if match_idx == -1:
            return

        while len(self._stack) > match_idx:
            popped_tag, was_hidden, was_header = self._stack.pop()
            if was_hidden:
                self._hidden_depth = max(0, self._hidden_depth - 1)
            if self._header_depth:
                self._header_depth = max(0, self._header_depth - 1)
            if popped_tag == "sup" and self._sup_depth:
                self._sup_depth -= 1
                if self._sup_depth == 0:
                    sup_text = "".join(self._sup_parts).strip()
                    self._sup_parts = []
                    # Ensure glued Holyrics verse numbers (e.g. <sup>1</sup>В начале) get a space.
                    if sup_text.isdigit() and 1 <= int(sup_text) <= 176:
                        self.parts.append(" ")
            if not self._hidden_depth and not was_header and not self._header_depth and popped_tag in BLOCK_TAGS:
                self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._hidden_depth:
            return
        if self._header_depth:
            self.header_parts.append(data)
        else:
            if self._sup_depth:
                self._sup_parts.append(data)
            self.parts.append(data)

    def text(self) -> str:
        return _normalize_lines("".join(self.parts))

    def header_text(self) -> str:
        return " ".join(_normalize_lines("".join(self.header_parts)).split())


class _LeadingBoldExtractor(HTMLParser):
    """Find the first visible <b>...</b> element if it appears before any text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[tuple[str, bool, bool]] = []
        self._hidden_depth = 0
        self._in_bold = False
        self._done = False
        self.bold_parts: list[str] = []
        self.body_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        ad = _attrs_dict(attrs)
        if tag in VOID_TAGS:
            if not self._hidden_depth and tag in {"br", "hr"}:
                if self._in_bold:
                    self.bold_parts.append(" ")
                else:
                    self.body_parts.append("\n")
            return
        is_hidden = _is_hidden_node(tag, ad)
        is_bold = (
            not self._done
            and not self._hidden_depth
            and not is_hidden
            and not self._in_bold
            and tag in {"b", "strong"}
        )
        if is_hidden:
            self._hidden_depth += 1
        if is_bold:
            self._in_bold = True
        if not self._hidden_depth and not self._in_bold and tag in BLOCK_TAGS:
            self.body_parts.append("\n")
        self._stack.append((tag, is_hidden, is_bold))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        match_idx = -1
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == tag:
                match_idx = idx
                break
        if match_idx == -1:
            return
        while len(self._stack) > match_idx:
            popped_tag, was_hidden, was_bold = self._stack.pop()
            if was_hidden:
                self._hidden_depth = max(0, self._hidden_depth - 1)
            if was_bold:
                self._in_bold = False
                self._done = True
            if not self._hidden_depth and not self._in_bold and popped_tag in BLOCK_TAGS:
                self.body_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._hidden_depth:
            return
        if self._in_bold:
            self.bold_parts.append(data)
            return
        if not self._done and data.strip():
            # Non-empty visible text appeared before any <b> tag.
            self._done = True
        self.body_parts.append(data)

    def result(self) -> tuple[str, str]:
        header = " ".join(_normalize_lines("".join(self.bold_parts)).split())
        body = _normalize_lines("".join(self.body_parts))
        return header, body


def html_to_text(html: str) -> str:
    parser = _VisibleTextParser()
    parser.feed(html or "")
    parser.close()
    return parser.text()


def html_to_lines(html: str) -> list[str]:
    text = html_to_text(html)
    return [line.strip() for line in text.splitlines() if line.strip()]


def plain_text(html: str) -> str:
    return " ".join(html_to_text(html).split())


def parse_music_html(html: str) -> Source:
    return Source(
        kind="music",
        lines=html_to_lines(html),
        raw_html=html or "",
        updated_at=utc_now_iso(),
    )


def strip_bible_version_tag(text: str) -> tuple[str, str]:
    """Extract a trailing Bible translation tag like ``(RST95)`` or ``(NRT)``.

    Returns ``(clean_text, version_label)`` where ``version_label`` is normalized
    without surrounding parentheses (empty string if none found).
    """
    value = (text or "").strip()
    if not value:
        return "", ""
    match = TRAILING_VERSION_RE.search(value)
    if not match:
        return value, ""
    raw_ver = match.group("ver").strip()
    # Preserve leading punctuation/whitespace separation cleanly: drop only from '(' / '['.
    bracket_pos = value.rfind("(", match.start(), match.end())
    alt_pos = value.rfind("[", match.start(), match.end())
    cut = max(bracket_pos, alt_pos)
    if cut == -1:
        return value, ""
    cleaned = value[:cut].rstrip(" \t\r\n")
    return cleaned, raw_ver


def extract_bible_meta(header: str, text: str) -> tuple[str, str, str]:
    """Normalize a Bible slide's ``(header, text, version)``.

    1. Strips trailing translation tags like ``(RST95)`` from ``header`` or ``text``
       (even when wrapped onto their own line at the end).
    2. If ``header`` is empty, extracts a trailing Bible reference such as
       ``Ис 9:6`` or ``1 Кор 13:4-7`` from the end of ``text``.
    """
    clean_header = _normalize_lines(header).replace("\n", " ").strip()
    clean_text = _normalize_lines(text)
    version = ""

    clean_header, header_ver = strip_bible_version_tag(clean_header)
    if header_ver:
        version = header_ver

    clean_text, text_ver = strip_bible_version_tag(clean_text)
    if text_ver and not version:
        version = text_ver

    if not clean_header and clean_text:
        ref_match = TRAILING_BIBLE_REF_RE.search(clean_text)
        if ref_match:
            candidate = WHITESPACE_RE.sub(" ", ref_match.group("ref")).strip()
            before = clean_text[: ref_match.start()].rstrip(" \t\r\n")
            if before:
                clean_header = candidate
                clean_text = before
                # In case another version tag sat immediately before the reference.
                clean_text, extra_ver = strip_bible_version_tag(clean_text)
                if extra_ver and not version:
                    version = extra_ver

    return clean_header, clean_text, version


def parse_bible_html(html: str) -> Source:
    body_html = html or ""
    parser = _VisibleTextParser(extract_bible_header=True)
    parser.feed(body_html)
    parser.close()

    header = parser.header_text()
    text = parser.text()

    if not header:
        # A bold element is only a header when it appears first and looks like
        # a Bible reference (e.g. "Ин 3:16"), even inside a wrapper <div>/<p>.
        bold_parser = _LeadingBoldExtractor()
        bold_parser.feed(body_html)
        bold_parser.close()
        candidate, rest_text = bold_parser.result()
        if candidate and REFERENCE_RE.search(candidate):
            header = candidate
            text = rest_text

    header, text, version = extract_bible_meta(header, text)

    return Source(
        kind="bible",
        header=header,
        text=text,
        version=version,
        raw_html=body_html,
        updated_at=utc_now_iso(),
    )


def parse_source_html(kind: str, html: str) -> Source:
    if kind == "music":
        return parse_music_html(html)
    if kind == "bible":
        return parse_bible_html(html)
    return Source(kind="empty", raw_html=html or "", updated_at=utc_now_iso())


def strip_tags(text: str) -> str:
    return html_lib.unescape(TAG_RE.sub("", text or "")).replace("\xa0", " ")
