from __future__ import annotations

import re
from typing import Any

from source_parser import parse_bible_html, strip_tags

BASE_TAG_KEYWORDS = {
    "припев", "куплет", "verse", "chorus", "bridge", "бридж",
    "вступление", "intro", "outro", "кода", "запев",
    "refrain", "tag", "мост", "ending", "окончание", "pre-chorus", "предприпев",
}

TAG_WORDS = (
    r"припев|куплет|verse|chorus|бридж|bridge|вступление|intro|outro|кода|"
    r"запев|refrain|tag|мост|ending|окончание|pre-chorus|предприпев|часть"
)

HEADER_REGEX = re.compile(
    r"^[\[\(]?\s*"
    r"(?:(?P<num>\d+|[ivxlcdm]+)[\s\-_.]*(?:й|ой|ий|ый)?\s+)?"
    r"(?P<tag>" + TAG_WORDS + r")"
    r"\s*(?P<suffix>[ivxlcdm]+|\d+)?"
    r"\s*[\]\)]?[\s:;.,\-—_]*$",
    re.IGNORECASE,
)

REPEAT_TOKEN = r"[xх×]\s*\d+|\d+\s*[xх×]|\d+\s*(?:раза|раз|р\.?)"
BRACKETED_REPEAT_REGEX = re.compile(rf"[\(\[]\s*({REPEAT_TOKEN})\s*[\)\]]", re.IGNORECASE)
STANDALONE_REPEAT_REGEX = re.compile(
    rf"^\s*(?:[\(\[]\s*)?({REPEAT_TOKEN})(?:\s*[\)\]])?\s*$",
    re.IGNORECASE,
)
INLINE_X_REPEAT_REGEX = re.compile(
    r"(?<![\wА-Яа-яЁё])([xх×]\s*\d+|\d+\s*[xх×])(?![\wА-Яа-яЁё])",
    re.IGNORECASE,
)

# Two or more dots, optionally separated by spaces: "...", ". . .", "..", "…"
DOTS_REGEX = re.compile(r"(?:\.\s*){2,}|\u2026")
SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([!?.:;,])")
MULTI_SPACE_RE = re.compile(r"[ \t\r\f\v\xa0]+")
SERVICE_LINE_REGEX = re.compile(
    r"^[\(\[]?\s*(?:конец(?:\s+песни)?|проигрыш(?:\s+\d+)?|соло|solo|пауза|инструментал(?:ьная)?)"
    r"\s*[\)\]]?[\s:;.,\-—_]*$",
    re.IGNORECASE,
)

MERGE_TWO_LINES_MAX_CHARS = 60
MAX_LINE_CHARS = 80

Line = dict[str, Any]


def _clean_text(text: str) -> str:
    return MULTI_SPACE_RE.sub(" ", strip_tags(text)).strip()


def _normalize_spacing(text: str) -> str:
    text = MULTI_SPACE_RE.sub(" ", text)
    text = SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    return text.strip(" \t,;")


def is_header_line(line: str) -> tuple[bool, str]:
    """Return ``(is_header, label)`` using a strict, documented grammar.

    A header must be an exact section tag (optionally with a number/roman
    numeral), not merely a line whose first word happens to be a tag. This
    prevents lyrics such as "Припев звучит в сердце" or "Мост над рекой" from
    disappearing into the header.
    """
    raw = _clean_text(line)
    if not raw:
        return False, ""

    match = HEADER_REGEX.fullmatch(raw)
    if match:
        tag = match.group("tag")
        suffix = match.group("suffix")
        number = match.group("num")
        label = tag
        if number:
            label = f"{number} {tag}"
        elif suffix:
            label = f"{tag} {suffix}"
        label = label.strip()
        # Preserve the author's capitalization for known tags where possible.
        return True, label[:1].upper() + label[1:]

    clean = raw.strip(" \t\r\n:;.,-—_()[]{}")
    if clean.casefold() in BASE_TAG_KEYWORDS:
        return True, clean[:1].upper() + clean[1:]

    numbered = re.fullmatch(r"(\d+)\.", raw)
    if numbered:
        return True, f"Куплет {numbered.group(1)}"

    return False, ""


def extract_repeat_number(token: str) -> int:
    digits = re.findall(r"\d+", token or "")
    return int(digits[0]) if digits else 2


def strip_repeat_markers(text: str) -> tuple[str, int | None]:
    """Remove repeat markers and return the remaining text plus the repeat count.

    Only markers with boundaries are removed: ``стих2`` and ``box2`` must stay
    intact. Standalone ``2 раза`` is handled by ``preprocess_lines``; a phrase
    such as ``Люблю Тебя 2 раза`` is intentionally left as lyric text.
    """
    repeat: int | None = None

    bracketed = list(BRACKETED_REPEAT_REGEX.finditer(text))
    for match in reversed(bracketed):
        repeat = extract_repeat_number(match.group(1))
        text = text[: match.start()] + text[match.end() :]

    inline = list(INLINE_X_REPEAT_REGEX.finditer(text))
    for match in reversed(inline):
        repeat = extract_repeat_number(match.group(1))
        text = text[: match.start()] + text[match.end() :]

    text = _normalize_spacing(text)
    return text, repeat


def apply_repeat_mode(lines: list[Line], repeat_mode: str) -> list[Line]:
    result: list[Line] = []
    for line in lines:
        repeat = line.get("repeat")
        text = line.get("text", "").strip()
        if not text:
            continue
        if repeat is None or repeat_mode == "hide":
            result.append({"text": text, "repeat": None})
        elif repeat_mode == "badge":
            result.append({"text": text, "repeat": repeat})
        else:
            result.append({"text": f"{text} (x{repeat})", "repeat": None})
    return result


def format_repeat_marker(line: str, repeat_mode: str = "text") -> Line:
    """Compatibility helper for a single line."""
    text, repeat = strip_repeat_markers(line)
    return apply_repeat_mode([{"text": text, "repeat": repeat}], repeat_mode)[0]


def _collect_clean_lines(raw_lines: list[str], dots_mode: str = "hide") -> list[Line]:
    cleaned: list[Line] = []
    for raw_line in raw_lines:
        text = _clean_text(raw_line)
        if not text:
            continue
        if SERVICE_LINE_REGEX.match(text):
            continue
        if dots_mode == "hide":
            text = _normalize_spacing(DOTS_REGEX.sub(" ", text))
        if not text:
            continue

        standalone = STANDALONE_REPEAT_REGEX.fullmatch(text)
        if standalone:
            if cleaned and not is_header_line(cleaned[-1]["text"])[0]:
                cleaned[-1]["repeat"] = extract_repeat_number(standalone.group(1))
            continue

        text, repeat = strip_repeat_markers(text)
        if text:
            cleaned.append({"text": text, "repeat": repeat})

    return cleaned


def preprocess_lines(
    raw_lines: list[str],
    dots_mode: str = "hide",
    repeat_mode: str = "text",
) -> list[Line]:
    return apply_repeat_mode(_collect_clean_lines(raw_lines, dots_mode=dots_mode), repeat_mode)


def merge_group(group: list[Line]) -> Line:
    text = " ".join(line.get("text", "").strip() for line in group).strip()
    repeat = next((line.get("repeat") for line in reversed(group) if line.get("repeat")), None)
    return {"text": MULTI_SPACE_RE.sub(" ", text), "repeat": repeat}


def _group_length(group: list[Line]) -> int:
    return len(" ".join(line.get("text", "") for line in group))


def best_partition(lines: list[Line], max_groups: int) -> list[list[Line]]:
    """Partition contiguous lines into at most ``max_groups`` balanced groups.

    Uses exact dynamic programming in O(n^2 * k) so even long verses produce
    optimally balanced lines with minimal overflow past ``MAX_LINE_CHARS``.
    """
    n = len(lines)
    if n == 0:
        return []
    if n <= max_groups:
        return [[line] for line in lines]

    # Prefix sums of line lengths to compute joined length in O(1).
    # Length of lines[i:j] joined by single spaces = (prefix[j] - prefix[i]) + (j - i - 1).
    prefix = [0] * (n + 1)
    for i, line in enumerate(lines):
        prefix[i + 1] = prefix[i] + len(line.get("text", ""))

    def seg_len(i: int, j: int) -> int:
        return (prefix[j] - prefix[i]) + (j - i - 1)

    # dp[g][j] = (overflow, min_len, max_len, prev_split) for g groups covering lines[:j]
    # We minimize (overflow, max_len - min_len).
    dp: list[list[tuple[int, int, int, int] | None]] = [
        [None] * (n + 1) for _ in range(max_groups + 1)
    ]
    for j in range(1, n + 1):
        length = seg_len(0, j)
        overflow = max(0, length - MAX_LINE_CHARS)
        dp[1][j] = (overflow, length, length, 0)

    for g in range(2, max_groups + 1):
        for j in range(g, n + 1):
            best_score: tuple[int, int] | None = None
            best_state: tuple[int, int, int, int] | None = None
            for i in range(g - 1, j):
                prev = dp[g - 1][i]
                if prev is None:
                    continue
                p_ov, p_min, p_max, _ = prev
                length = seg_len(i, j)
                ov = p_ov + max(0, length - MAX_LINE_CHARS)
                lo = min(p_min, length)
                hi = max(p_max, length)
                score = (ov, hi - lo)
                if best_score is None or score < best_score:
                    best_score = score
                    best_state = (ov, lo, hi, i)
            dp[g][j] = best_state

    boundaries: list[int] = [n]
    cur = n
    for g in range(max_groups, 0, -1):
        state = dp[g][cur]
        if state is None:
            return [[line] for line in lines]
        prev_idx = state[3]
        boundaries.append(prev_idx)
        cur = prev_idx
    boundaries.reverse()
    return [lines[boundaries[i] : boundaries[i + 1]] for i in range(max_groups)]


def smart_2_groups(lines: list[Line]) -> list[list[Line]]:
    n = len(lines)
    if n <= 1:
        return [[line] for line in lines]
    if n == 2:
        combined = _group_length(lines)
        if combined <= MERGE_TWO_LINES_MAX_CHARS:
            return [lines]
        return [[lines[0]], [lines[1]]]
    if n <= 8:
        return best_partition(lines, 2)
    # A 9+ line verse would become two giant lines. Use the 4-line layout
    # instead; the UI describes smart_2 as "up to 2 lines, long verses up to 4".
    return best_partition(lines, 4)


def smart_4_groups(lines: list[Line]) -> list[list[Line]]:
    if len(lines) <= 4:
        return [[line] for line in lines]
    return best_partition(lines, 4)


def pair_groups(lines: list[Line]) -> list[list[Line]]:
    groups: list[list[Line]] = []
    for index in range(0, len(lines), 2):
        groups.append(lines[index : index + 2])
    return groups


def smart_format_lyrics(
    lines: list[str],
    merge_mode: str = "smart_2",
    header_mode: str = "top_line",
    repeat_mode: str = "text",
    dots_mode: str = "hide",
) -> dict[str, Any]:
    raw_clean = _collect_clean_lines(lines, dots_mode=dots_mode)
    if not raw_clean:
        return {"badge": None, "top_header": None, "lines": []}

    badge: str | None = None
    top_header: str | None = None

    # Check header BEFORE apply_repeat_mode appends "(x2)" to the line text,
    # otherwise lines like "Припев (2 раза)" fail header detection.
    is_header, tag_text = is_header_line(raw_clean[0]["text"])
    if is_header:
        if header_mode == "badge":
            badge = tag_text
            raw_clean = raw_clean[1:]
        elif header_mode == "top_line":
            top_header = tag_text
            raw_clean = raw_clean[1:]
        elif header_mode == "hide":
            raw_clean = raw_clean[1:]
        # inline keeps the header as a normal line

    clean_lines = apply_repeat_mode(raw_clean, repeat_mode)
    if not clean_lines:
        return {"badge": badge, "top_header": top_header, "lines": []}

    if merge_mode == "none":
        groups = [[line] for line in clean_lines]
    elif merge_mode == "pair":
        groups = pair_groups(clean_lines)
    elif merge_mode == "smart_4":
        groups = smart_4_groups(clean_lines)
    else:
        groups = smart_2_groups(clean_lines)

    return {
        "badge": badge,
        "top_header": top_header,
        "lines": [merge_group(group) for group in groups],
    }


def parse_bible_raw(raw_html: str) -> tuple[str, str]:
    source = parse_bible_html(raw_html)
    return source.header, source.text
