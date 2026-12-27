from __future__ import annotations

from source_parser import (
    html_to_lines,
    parse_bible_html,
    parse_music_html,
    parse_source_html,
)


def test_music_html_preserves_br_and_drops_hidden_span() -> None:
    html = (
        '<div>Первая строка<br>Вторая строка'
        '<span style="display: none">Скрытый текст</span></div>'
    )
    source = parse_music_html(html)
    assert source.kind == "music"
    assert source.lines == ["Первая строка", "Вторая строка"]


def test_hidden_attribute_and_class() -> None:
    html = '<div>Видно<span hidden>скрыто</span><span class="sr-only">тоже скрыто</span></div>'
    assert parse_music_html(html).lines == ["Видно"]


def test_nested_hidden_element() -> None:
    html = '<div>До<span style="display:none"><b>внутри</b></span>После</div>'
    assert parse_music_html(html).lines == ["ДоПосле"]


def test_bible_header_and_line_breaks() -> None:
    html = (
        '<span class="bible-header">Ин 3:16</span>'
        "Ибо так возлюбил Бог мир,<br>что отдал Сына Своего"
    )
    source = parse_bible_html(html)
    assert source.kind == "bible"
    assert source.header == "Ин 3:16"
    assert source.text == "Ибо так возлюбил Бог мир,\nчто отдал Сына Своего"


def test_bold_reference_fallback() -> None:
    source = parse_bible_html("<b>Ин 3:16</b> Ибо так возлюбил Бог мир")
    assert source.header == "Ин 3:16"
    assert source.text == "Ибо так возлюбил Бог мир"


def test_bold_word_is_not_header() -> None:
    source = parse_bible_html("<b>Ибо</b> так возлюбил Бог мир")
    assert source.header == ""
    assert source.text == "Ибо так возлюбил Бог мир"


def test_parse_source_html_empty() -> None:
    source = parse_source_html("empty", "")
    assert source.kind == "empty"
    assert source.lines == []
    assert source.text == ""


def test_html_to_lines_normalizes_whitespace() -> None:
    assert html_to_lines("<div>  один   два  <br> три </div>") == ["один два", "три"]


def test_malformed_hidden_element_does_not_drop_following_text() -> None:
    html = '<div><span hidden><b>скрыто</span> Видимый текст</div>'
    assert parse_music_html(html).lines == ["Видимый текст"]


def test_script_and_style_tags_are_skipped() -> None:
    html = '<div><style>.x { color: red; }</style><script>alert(1)</script>Аллилуйя</div>'
    assert parse_music_html(html).lines == ["Аллилуйя"]


def test_bible_header_with_nested_span() -> None:
    html = '<span class="bible-header"><span>Ин</span> 3:16</span>Ибо так возлюбил Бог мир'
    source = parse_bible_html(html)
    assert source.header == "Ин 3:16"
    assert source.text == "Ибо так возлюбил Бог мир"


def test_wrapped_bold_bible_reference() -> None:
    html = '<div><b>Ин 3:16</b><br>Ибо так возлюбил Бог мир</div>'
    source = parse_bible_html(html)
    assert source.header == "Ин 3:16"
    assert source.text == "Ибо так возлюбил Бог мир"


def test_nbsp_is_normalized() -> None:
    assert html_to_lines("<div>Припев:\xa0<br>Слава\xa0Богу</div>") == ["Припев:", "Слава Богу"]


def test_bible_trailing_ref_and_rst95_version_extracted() -> None:
    html = (
        "<div>Ибо младенец родился нам — Сын дан нам; владычество на раменах Его, "
        "и нарекут имя Ему: Чудный, Советник, Бог крепкий, Отец вечности, Князь мира. "
        "Ис 9:6<br>(RST95)</div>"
    )
    source = parse_bible_html(html)
    assert source.header == "Ис 9:6"
    assert source.version == "RST95"
    assert "Ис 9:6" not in source.text
    assert "RST95" not in source.text
    assert source.text.endswith("Князь мира.")


def test_bible_trailing_ref_ordinal_and_range() -> None:
    html = "<div>Любовь долготерпит, милосердствует. 1 Кор 13:4-7 (NRT)</div>"
    source = parse_bible_html(html)
    assert source.header == "1 Кор 13:4-7"
    assert source.version == "NRT"
    assert source.text == "Любовь долготерпит, милосердствует."


def test_bible_header_version_tag_split_and_time_not_extracted() -> None:
    with_hdr = parse_bible_html('<span class="bible-header">Ин 3:16 (SYNO)</span>Ибо так возлюбил Бог')
    assert with_hdr.header == "Ин 3:16"
    assert with_hdr.version == "SYNO"

    time_text = parse_bible_html("<div>Мы соберёмся на молитву в 18:30</div>")
    assert time_text.header == ""
    assert "18:30" in time_text.text

    parenthetical = parse_bible_html("<div>Радуйтесь всегда в Господе (аминь)</div>")
    assert parenthetical.version == ""
    assert "(аминь)" in parenthetical.text


def test_bible_sup_verse_numbers_get_spacing() -> None:
    html = (
        '<span class="bible-header">Быт 1:1-2</span>'
        "<sup>1</sup>В начале сотворил Бог небо и землю. "
        "<sup>2</sup>Земля же была безвидна и пуста."
    )
    source = parse_bible_html(html)
    assert source.header == "Быт 1:1-2"
    assert source.text == "1 В начале сотворил Бог небо и землю. 2 Земля же была безвидна и пуста."

    ordinal = parse_bible_html("<div>В 10<sup>й</sup> день месяца</div>")
    assert ordinal.text == "В 10й день месяца"
