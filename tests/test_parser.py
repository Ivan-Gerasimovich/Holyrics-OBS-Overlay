from __future__ import annotations

from parser_engine import (
    is_header_line,
    parse_bible_raw,
    preprocess_lines,
    smart_format_lyrics,
)


def test_header_exact_and_false_positive() -> None:
    assert is_header_line("Припев:") == (True, "Припев")
    assert is_header_line("[Припев]") == (True, "Припев")
    assert is_header_line("Куплет IV") == (True, "Куплет IV")
    assert is_header_line("2-й куплет") == (True, "2 куплет")

    assert is_header_line("Припев звучит в сердце")[0] is False
    assert is_header_line("Мост над рекой")[0] is False
    assert is_header_line("Он сказал:")[0] is False
    assert is_header_line("Люблю Тебя:")[0] is False


def test_header_modes() -> None:
    raw = ["Припев:", "ДА, ЛЮБИТ ОН! ДА, ЛЮБИТ ОН!", "Я ЗНАЮ, ЛЮБИТ ОН!"]

    top = smart_format_lyrics(raw, header_mode="top_line")
    assert top["top_header"] == "Припев"
    assert top["badge"] is None

    badge = smart_format_lyrics(raw, header_mode="badge")
    assert badge["badge"] == "Припев"
    assert badge["top_header"] is None

    hidden = smart_format_lyrics(raw, header_mode="hide")
    assert hidden["badge"] is None
    assert hidden["top_header"] is None

    inline = smart_format_lyrics(raw, header_mode="inline")
    assert inline["top_header"] is None
    assert any("Припев" in line["text"] for line in inline["lines"])


def test_repeat_markers_do_not_break_words() -> None:
    lines = preprocess_lines(["стих2", "воздух2", "box2", "Люблю Тебя 2 раза"])
    texts = [line["text"] for line in lines]
    assert texts == ["стих2", "воздух2", "box2", "Люблю Тебя 2 раза"]
    assert all(line["repeat"] is None for line in lines)


def test_repeat_modes_and_standalone_marker() -> None:
    text = smart_format_lyrics(
        ["ОН ЛЮБИТ И МЕНЯ. Х2", "Ты надежда", "(x2)"],
        repeat_mode="text",
        header_mode="hide",
    )
    assert any("(x2)" in line["text"] for line in text["lines"])

    badge = smart_format_lyrics(
        ["ОН ЛЮБИТ И МЕНЯ. Х2"],
        repeat_mode="badge",
        header_mode="hide",
    )
    assert badge["lines"][0]["text"] == "ОН ЛЮБИТ И МЕНЯ."
    assert badge["lines"][0]["repeat"] == 2

    hidden = smart_format_lyrics(
        ["ОН ЛЮБИТ И МЕНЯ. Х2"],
        repeat_mode="hide",
        header_mode="hide",
    )
    assert hidden["lines"][0]["text"] == "ОН ЛЮБИТ И МЕНЯ."
    assert hidden["lines"][0]["repeat"] is None


def test_service_lines_are_removed() -> None:
    result = smart_format_lyrics(
        ["Припев:", "Аллилуйя Богу нашему", "(конец песни)"],
        header_mode="top_line",
    )
    assert result["top_header"] == "Припев"
    assert result["lines"] == [{"text": "Аллилуйя Богу нашему", "repeat": None}]


def test_smart_2_merges_two_short_lines() -> None:
    # This is the regression case from the old suite: two short lines should
    # become one wide line instead of failing the test.
    result = smart_format_lyrics(
        ["Припев:", "Аллилуйя Богу нашему", "Аллилуйя вовеки", "(конец песни)"],
        header_mode="top_line",
    )
    assert result["lines"] == [
        {"text": "Аллилуйя Богу нашему Аллилуйя вовеки", "repeat": None}
    ]


def test_smart_2_keeps_two_long_lines() -> None:
    long_a = "Очень длинная строка текста, которая не должна сливаться с соседней"
    long_b = "Ещё одна очень длинная строка, чтобы проверить сохранение двух строк"
    result = smart_format_lyrics([long_a, long_b], header_mode="hide")
    assert len(result["lines"]) == 2


def test_smart_2_balances_four_lines() -> None:
    result = smart_format_lyrics(
        ["а" * 20, "б" * 20, "в" * 20, "г" * 20],
        merge_mode="smart_2",
        header_mode="hide",
    )
    assert len(result["lines"]) == 2
    lengths = [len(line["text"]) for line in result["lines"]]
    assert max(lengths) - min(lengths) <= 1


def test_smart_4_is_at_most_four_lines() -> None:
    lines = [f"строка {index}" for index in range(9)]
    result = smart_format_lyrics(lines, merge_mode="smart_4", header_mode="hide")
    assert 1 <= len(result["lines"]) <= 4


def test_none_does_not_merge() -> None:
    result = smart_format_lyrics(
        ["строка один", "строка два", "строка три"],
        merge_mode="none",
        header_mode="hide",
    )
    assert len(result["lines"]) == 3


def test_dots_mode() -> None:
    hidden = smart_format_lyrics(
        ["Свет во тьме...", "И надежда…", "И любовь . . ."],
        dots_mode="hide",
        header_mode="hide",
        merge_mode="none",
    )
    assert hidden["lines"] == [
        {"text": "Свет во тьме", "repeat": None},
        {"text": "И надежда", "repeat": None},
        {"text": "И любовь", "repeat": None},
    ]

    kept = smart_format_lyrics(
        ["Свет во тьме..."],
        dots_mode="keep",
        header_mode="hide",
        merge_mode="none",
    )
    assert kept["lines"][0]["text"] == "Свет во тьме..."


def test_bible_parsing_preserves_line_breaks() -> None:
    html = (
        '<span class="bible-header">Ин 3:16</span>'
        "Ибо так возлюбил Бог мир...<br>Ибо не послал Бог Сына Своего"
    )
    header, text = parse_bible_raw(html)
    assert header == "Ин 3:16"
    assert "Ибо так возлюбил Бог мир" in text
    assert "Ибо не послал" in text
    assert "\n" in text


def test_bold_highlight_is_not_a_bible_header() -> None:
    header, text = parse_bible_raw("<b>Ибо</b> так возлюбил Бог мир")
    assert header == ""
    assert text == "Ибо так возлюбил Бог мир"


def test_header_with_repeat_marker_still_detected() -> None:
    result = smart_format_lyrics(
        ["Припев (2 раза)", "Аллилуйя Богу"],
        header_mode="top_line",
        repeat_mode="text",
    )
    assert result["top_header"] == "Припев"
    assert result["lines"] == [{"text": "Аллилуйя Богу", "repeat": None}]


def test_standalone_repeat_does_not_attach_to_header() -> None:
    result = smart_format_lyrics(
        ["Припев:", "(х2)", "Аллилуйя Богу"],
        header_mode="top_line",
        repeat_mode="text",
    )
    assert result["top_header"] == "Припев"
    assert result["lines"] == [{"text": "Аллилуйя Богу", "repeat": None}]


def test_roman_numeral_and_lowercase_header() -> None:
    assert is_header_line("II Припев:") == (True, "II Припев")
    assert is_header_line("припев") == (True, "Припев")


def test_spacing_after_repeat_and_dots_removal() -> None:
    result = smart_format_lyrics(
        ["Ты ... мой Бог", "Аллилуйя x2!"],
        dots_mode="hide",
        repeat_mode="hide",
        header_mode="hide",
        merge_mode="none",
    )
    assert [line["text"] for line in result["lines"]] == ["Ты мой Бог", "Аллилуйя!"]


def test_best_partition_long_unequal_input_is_balanced() -> None:
    lines = ["а" * 60] + ["б" * 5] * 15
    result = smart_format_lyrics(lines, merge_mode="smart_4", header_mode="hide")
    lengths = [len(line["text"]) for line in result["lines"]]
    assert lengths == [60, 29, 29, 29]


def test_merge_group_keeps_last_repeat_badge() -> None:
    result = smart_format_lyrics(
        ["Слава Богу (x2)", "Аллилуйя (x3)"],
        merge_mode="pair",
        header_mode="hide",
        repeat_mode="badge",
    )
    assert result["lines"][0]["repeat"] == 3
