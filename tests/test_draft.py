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


def session(tmp_path, *entries):
    path = tmp_path / "session.jsonl"
    path.write_text("".join(json.dumps({"type": role, "message": {"content": content}}) + "\n" for role, content in entries))
    return str(path)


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


def test_a_name_only_the_agent_saw_is_flagged(draft, tmp_path):
    path = session(tmp_path, ("user", "Hi"), ("user", [{"type": "tool_result", "content": "class LoaderKit"}]))
    assert [f["rule"] for f in draft("Dispel runs `LoaderKit`.", transcript_path=path)] == ["unseen-name"]


def test_a_missing_transcript_still_checks_the_draft(draft):
    assert len(draft(VAGUE, transcript_path="/missing.jsonl")) == 1


def test_flags_are_limited(draft):
    assert len(draft(f"{VAGUE} " * 30)) == dispel.DRAFT_LIMIT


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
