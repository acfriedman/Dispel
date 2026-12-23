"""Which text Dispel reads from a Markdown file, and which line each block is on."""

import pytest

from dispel import read_blocks


def blocks(source):
    return [(b.kind, b.line, b.text) for b in read_blocks(source)]


def test_paragraphs_are_prose_and_headings_are_not():
    assert blocks("# Title\n\nFirst.\n\nSecond.\n") == [
        ("heading", 1, "Title"), ("prose", 3, "First."), ("prose", 5, "Second.")]


def test_a_wrapped_paragraph_is_one_block_on_its_first_line():
    assert blocks("Intro.\n\nOne line\nand another.\n") == [
        ("prose", 1, "Intro."), ("prose", 3, "One line and another.")]


def test_a_hard_break_becomes_a_space():
    assert blocks("One.  \nTwo.\n") == [("prose", 1, "One. Two.")]


def test_table_cells_are_not_prose():
    source = "| Name | Use |\n| --- | --- |\n| cache | stores pages |\n"
    assert {kind for kind, _, _ in blocks(source)} == {"cell"}


def test_list_items_and_quotes_are_prose():
    assert blocks("- One\n- Two\n\n> Three\n") == [
        ("prose", 1, "One"), ("prose", 2, "Two"), ("prose", 4, "Three")]


@pytest.mark.parametrize("source", [
    "```\nThis is code.\n```\n",
    "    This is indented code.\n",
    "<!-- This is a comment. -->\n",
    "<div>This is HTML.</div>\n",
    "",
])
def test_code_and_html_are_skipped(source):
    assert blocks(source) == []


def test_inline_marks_leave_only_the_words():
    source = "Run `scan` on **every** [file](https://example.com), *slowly*.\n"
    assert blocks(source) == [("prose", 1, "Run scan on every file, slowly.")]


def test_front_matter_is_skipped_and_line_numbers_still_match():
    assert blocks("---\ntitle: This\nsize: L\n---\n\nText.\n") == [("prose", 6, "Text.")]


def test_a_rule_in_the_middle_is_not_front_matter():
    assert blocks("One.\n\n---\n\nTwo.\n\n---\n") == [("prose", 1, "One."), ("prose", 5, "Two.")]
