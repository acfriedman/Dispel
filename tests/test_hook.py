"""The Claude Code hook: which edits reach the agent, and what the agent is told."""

import io
import json

import pytest

import dispel

VAGUE = "This makes startup slow."
CLEAR = "Dispel reads Markdown files."


@pytest.fixture
def hook(tmp_path, monkeypatch, capsys):
    """Runs the hook on a file as an edit left the file. Returns the exit code and the message."""

    def run(text, name="doc.md", response=None, **tool_input):
        path = tmp_path / name
        if text is not None:
            path.write_text(text)
        event = {"tool_input": {"file_path": str(path), **tool_input}, "tool_response": response}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
        code = 0
        try:
            dispel.hook()
        except SystemExit as exit:
            code = exit.code
        out, err = capsys.readouterr()
        assert out == ""  # the agent reads stderr
        return code, err

    return run


def test_a_vague_new_file_is_reported(hook):
    code, message = hook(VAGUE, response={"originalFile": None})
    assert code == 2
    assert "1 phrase in the text" in message
    assert dispel.FIXES["bare-demonstrative"] in message
    assert "line 1: **This** makes startup slow." in message


def test_a_clear_file_is_silent(hook):
    assert hook(CLEAR, response={"originalFile": None}) == (0, "")


def test_only_new_sentences_are_reported(hook):
    old = VAGUE + "\n"
    code, message = hook(old + "\nThese are slow.\n", response={"originalFile": old})
    assert code == 2
    assert "**These** are slow." in message
    assert "This" not in message.split("\n", 1)[1]


def test_a_new_sentence_in_an_old_paragraph_is_reported_alone(hook):
    code, message = hook(f"{VAGUE} These are slow.", response={"originalFile": VAGUE})
    assert "1 phrase" in message and "**These**" in message


def test_moving_a_paragraph_reports_nothing(hook):
    before, after = f"{VAGUE}\n\n{CLEAR}\n", f"{CLEAR}\n\n{VAGUE}\n"
    assert hook(after, response={"originalFile": before}) == (0, "")


@pytest.mark.parametrize("response", [None, {"originalFile": None}, "done", {}])
def test_an_edit_without_the_original_file_is_undone_to_find_it(hook, response):
    text = f"{VAGUE}\n\nThese are slow.\n"
    code, message = hook(text, response=response, old_string="x", new_string="These are slow.")
    assert code == 2
    assert "1 phrase" in message and "**These**" in message


def test_a_deletion_reports_nothing(hook):
    assert hook(VAGUE, response={"originalFile": None}, old_string="Gone.", new_string="") == (0, "")


def test_replace_all_undoes_every_replacement(tmp_path):
    path = tmp_path / "doc.md"
    path.write_text("b and b")
    event = {"tool_input": {"old_string": "a", "new_string": "b", "replace_all": True}}
    assert dispel.text_before(event, path) == "a and a"


def test_an_empty_original_file_is_still_an_original(tmp_path):
    event = {"tool_input": {"old_string": "", "new_string": "x"}, "tool_response": {"originalFile": ""}}
    assert dispel.text_before(event, tmp_path / "missing.md") == ""


@pytest.mark.parametrize("text, name", [(VAGUE, "code.swift"), (VAGUE, "notes.txt"), (None, "missing.md")])
def test_other_files_are_ignored(hook, text, name):
    assert hook(text, name=name) == (0, "")


def test_the_extension_can_be_upper_case(hook):
    assert hook(VAGUE, name="README.MD")[0] == 2


def test_an_event_without_a_file_is_ignored(monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
    assert dispel.hook() is None


def test_a_long_report_is_cut_off_and_says_how_to_see_the_rest(hook):
    total = dispel.HOOK_LIMIT + 5
    code, message = hook("\n\n".join([VAGUE] * total), response={"originalFile": None})
    assert message.count("  line ") == dispel.HOOK_LIMIT
    assert f"{total} phrases" in message
    assert "5 more are not shown" in message and " check '" in message


def test_flags_are_grouped_by_rule(hook):
    _, message = hook(f"{VAGUE}\n\nStartup is faster.\n\nThese are slow.", response={"originalFile": None})
    headings = [line.split(":")[0] for line in message.splitlines() if line.split(":")[0] in dispel.RULES]
    assert headings == ["bare-demonstrative", "no-baseline"]
