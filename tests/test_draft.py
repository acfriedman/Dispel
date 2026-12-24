"""The draft check: a reply is checked before the person sees the reply."""

import io
import json

import pytest

import dispel

VAGUE = "This makes startup slow."


@pytest.fixture
def draft(monkeypatch, capsys):
    def run(text, **request):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"text": text, **request})))
        dispel.draft()
        return json.loads(capsys.readouterr().out)["flags"]

    return run


@pytest.fixture
def chat(monkeypatch, capsys):
    def run(**request):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(request)))
        dispel.chat()
        return json.loads(capsys.readouterr().out)["chat"]

    return run


def session(tmp_path, *entries, end=""):
    """Writes a session whose entries are a role, some content, and any other fields, and returns the path."""
    path = tmp_path / "session.jsonl"
    lines = [json.dumps({"type": role, "message": {"content": content}, **dict(*extra)}) for role, content, *extra in entries]
    path.write_text("".join(line + "\n" for line in lines) + end)
    return str(path)


def said(text):
    return [{"type": "text", "text": text}]


def returned(content):
    return [{"type": "tool_result", "content": content}]


def test_a_vague_draft_comes_back_with_a_fix(draft):
    assert draft(VAGUE) == [{
        "rule": "bare-demonstrative", "phrase": "This", "sentence": "**This** makes startup slow.",
        "note": "no noun after the demonstrative", "fix": dispel.FIXES["bare-demonstrative"]}]


@pytest.mark.parametrize("text", ["Dispel reads Markdown files.", ""])
def test_a_clear_draft_has_no_flags(draft, text):
    assert draft(text) == []


def test_everything_the_person_has_seen_counts_as_introduced(draft, tmp_path):
    text = "The queue is short. The cache is full. The loader is slow."
    path = session(tmp_path, ("user", "What about a queue?"), ("assistant", [{"type": "text", "text": "A cache."}]),
                   ("user", "And a loader?"))
    assert len(draft(text)) == 3
    assert draft(text, transcript_path=path) == []


@pytest.mark.parametrize("entry", [
    ("user", "What about a queue?"),
    ("user", "What about queues?"),
    ("user", said("What about a queue?")),
    ("assistant", said("Dispel has a queue.")),
])
def test_words_from_the_chat_count_as_introduced(draft, tmp_path, entry):
    assert draft("The queue is short.", transcript_path=session(tmp_path, entry)) == []


@pytest.mark.parametrize("entry", [
    ("user", returned("A queue.")),
    ("user", "A queue.", {"isMeta": True}),
    ("user", "A queue.", {"isCompactSummary": True}),
    ("user", "A queue.", {"origin": {"kind": "task-notification"}}),
    ("assistant", said("A queue."), {"isSidechain": True}),
])
def test_words_only_the_agent_saw_do_not_count_as_introduced(draft, tmp_path, entry):
    path = session(tmp_path, ("user", "Hi"), entry)
    assert [f["phrase"] for f in draft("The queue is short.", transcript_path=path)] == ["The queue"]


@pytest.mark.parametrize("role, content", [
    ("user", returned("class LoaderKit")),
    ("user", returned(said("class LoaderKit"))),
    ("assistant", [{"type": "tool_use", "name": "Write", "input": {"content": "class LoaderKit"}}]),
])
def test_a_name_from_a_tool_is_flagged_until_the_person_uses_the_name(draft, tmp_path, role, content):
    def rules(*entries):
        return [f["rule"] for f in draft("Dispel runs `LoaderKit`.", transcript_path=session(tmp_path, *entries))]

    assert rules(("user", "Hi"), (role, content)) == ["unseen-name"]
    assert rules(("user", "Is LoaderKit slow?"), (role, content)) == []
    assert rules(("user", "Hi"), (role, content, {"isSidechain": True})) == []


def test_the_bytes_of_an_image_are_not_names(draft, tmp_path):
    image = {"type": "image", "source": {"type": "base64", "data": "LoaderKit"}}
    path = session(tmp_path, ("user", "Hi"), ("user", returned([image])))
    assert draft("Dispel runs `LoaderKit`.", transcript_path=path) == []


def test_a_broken_line_is_skipped(draft, tmp_path):
    path = session(tmp_path, ("user", "What about a queue?"), end='{"type": "assis')
    assert draft("The queue is short.", transcript_path=path) == []


def test_a_missing_transcript_still_checks_the_draft(draft):
    assert len(draft(VAGUE, transcript_path="/missing.jsonl")) == 1


def test_flags_are_limited_and_cover_each_rule_first(draft):
    found = draft(f"{VAGUE} " * 30 + "Startup is faster.")
    assert len(found) == dispel.DRAFT_LIMIT
    assert "no-baseline" in [f["rule"] for f in found]


def test_every_rule_has_a_place_in_the_order():
    assert set(dispel.REPLY_ORDER) == set(dispel.RULES)


# --- The chat a second model reads


def test_the_chat_holds_only_what_the_person_saw(chat, tmp_path):
    path = session(tmp_path, ("user", "What about\na queue?"), ("user", [{"type": "tool_result", "content": "LoaderKit"}]),
                   ("assistant", [{"type": "text", "text": "A cache."}]))
    assert chat(transcript_path=path) == "[user] What about\na queue?\n\n[assistant] A cache."


def test_a_long_chat_keeps_the_newest_words(chat, tmp_path):
    path = session(tmp_path, ("user", "old " * dispel.CHAT_WORDS), ("user", "new " * (dispel.CHAT_WORDS - 10)))
    words = chat(transcript_path=path).split()
    assert len(words) == dispel.CHAT_WORDS
    assert (words.count("old"), words.count("new")) == (9, dispel.CHAT_WORDS - 10)


def test_a_missing_transcript_is_an_empty_chat(chat):
    assert chat() == chat(transcript_path="/missing.jsonl") == ""
