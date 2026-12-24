"""The reply hook: which text counts as the last reply, and what the agent is told."""

import io
import json

import pytest

import dispel

VAGUE = "This makes startup slow."


def person(text, **extra):
    return {"type": "user", "message": {"content": text}, **extra}


def agent(text, **extra):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}, **extra}


TOOL_CALL = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {}}]}}
TOOL_RESULT = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "A queue."}]}}


@pytest.fixture
def transcript(tmp_path):
    def write(*entries, end=""):
        path = tmp_path / "session.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in entries) + end)
        return path

    return write


@pytest.fixture
def reply(transcript, monkeypatch, capsys):
    """Runs the hook on a session, and returns the note the agent gets, or None."""

    def run(*entries, **options):
        event = {"transcript_path": str(transcript(*entries, **options)), "prompt": "Next"}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
        dispel.reply()
        out = capsys.readouterr().out
        if not out:
            return None
        output = json.loads(out)["hookSpecificOutput"]
        assert output["hookEventName"] == "UserPromptSubmit"
        return output["additionalContext"]

    return run


def test_a_vague_reply_is_reported(reply):
    note = reply(person("Why is startup slow?"), agent(VAGUE))
    assert f"- **This** makes startup slow. ({dispel.FIXES['bare-demonstrative']})" in note


def test_a_clear_reply_is_silent(reply):
    assert reply(person("Hi"), agent("Dispel reads Markdown files.")) is None


def test_a_first_prompt_is_silent(reply):
    assert reply() is None
    assert reply(person("Hi")) is None


def test_only_the_last_reply_is_checked(reply):
    assert reply(person("Hi"), agent(VAGUE), person("And?"), agent("Dispel reads Markdown files.")) is None


def test_the_prompt_being_sent_may_already_be_in_the_transcript(reply):
    assert "**This**" in reply(person("Hi"), agent(VAGUE), person("Next"))


@pytest.mark.parametrize("entries", [
    [person("What about a queue?")],
    [person("What about queues?")],
    [person([{"type": "text", "text": "What about a queue?"}])],
    [agent("Dispel has a queue."), person("Go on")],
])
def test_words_from_earlier_in_the_conversation_count_as_introduced(reply, entries):
    assert reply(*entries, agent("The queue is short.")) is None


@pytest.mark.parametrize("entry", [
    TOOL_RESULT,
    person("A queue.", isMeta=True),
    person("A queue.", isCompactSummary=True),
    person("A queue.", origin={"kind": "task-notification"}),
    agent("A queue.", isSidechain=True),
])
def test_words_only_the_agent_saw_do_not_count_as_introduced(reply, entry):
    assert "**The queue** is short." in reply(person("Hi"), entry, agent("The queue is short."))


@pytest.mark.parametrize("block", [
    {"type": "tool_result", "content": "class LoaderKit"},
    {"type": "tool_result", "content": [{"type": "text", "text": "class LoaderKit"}]},
    {"type": "tool_use", "name": "Write", "input": {"content": "class LoaderKit"}},
])
def test_a_name_from_a_tool_is_reported_as_unseen(reply, block):
    role = "assistant" if block["type"] == "tool_use" else "user"
    tool = {"type": role, "message": {"content": [block]}}
    last = agent("Dispel runs `LoaderKit`.")
    assert f"runs **LoaderKit**. ({dispel.FIXES['unseen-name']})" in reply(person("Hi"), tool, last)
    assert reply(person("Is LoaderKit slow?"), tool, last) is None
    assert reply(person("Hi"), {**tool, "isSidechain": True}, last) is None


def test_the_bytes_of_an_image_are_not_names(reply):
    image = {"type": "image", "source": {"type": "base64", "data": "LoaderKit"}}
    tool = person([{"type": "tool_result", "content": [image]}])
    assert reply(person("Hi"), tool, agent("Dispel runs `LoaderKit`.")) is None


def test_a_subagent_or_tool_call_after_the_reply_is_not_the_reply(reply):
    note = reply(person("Hi"), agent(VAGUE), TOOL_CALL, TOOL_RESULT, agent("These are slow.", isSidechain=True))
    assert "**This**" in note and "These" not in note


def test_a_broken_line_is_skipped(reply):
    assert "**This**" in reply(person("Hi"), agent(VAGUE), end='{"type": "assis')


def test_a_missing_transcript_is_silent(monkeypatch, capsys):
    for event in ({}, {"transcript_path": "/missing.jsonl"}):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
        dispel.reply()
    assert capsys.readouterr().out == ""


def test_the_note_is_short_and_covers_each_rule_first(reply):
    note = reply(person("Hi"), agent(f"{VAGUE} " * 10 + "Startup is faster."))
    assert note.count("\n- ") == dispel.REPLY_LIMIT
    assert "Startup is **faster**." in note


def test_every_rule_has_a_place_in_the_order():
    assert set(dispel.REPLY_ORDER) == set(dispel.RULES)
