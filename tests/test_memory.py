"""What a reader still remembers of a chat, and what Dispel flags once the reader has forgotten."""

import pytest

import dispel

SPAN = dispel.MEMORY_SPAN


def filler(words):
    return "birds " * words


@pytest.fixture
def after(nlp):
    """Checks a reply that follows some messages, and returns the phrases flagged as forgotten."""

    def run(messages, reply, rule="distant-reference"):
        flags = dispel.check_text(reply, "reply", nlp, set(), dispel.Memory(messages))
        return [f.phrase for f in flags if f.rule == rule]

    return run


def test_one_mention_lasts_one_span():
    assert "queue" in dispel.Memory(["A queue.", filler(SPAN - 1)]).remembered
    assert "queue" in dispel.Memory(["A queue.", filler(SPAN)]).faded


def test_mentions_in_more_messages_last_longer():
    messages = ["A queue."] * 3
    assert "queue" in dispel.Memory([*messages, filler(SPAN * 8)]).remembered
    assert "queue" in dispel.Memory([*messages, filler(SPAN * 10)]).faded


def test_repeats_inside_one_message_count_once():
    assert "queue" in dispel.Memory(["A queue. " * 9, filler(SPAN)]).faded


def test_using_a_word_again_refreshes_the_memory():
    assert "queue" in dispel.Memory(["A queue.", filler(SPAN * 5), "The queue."]).remembered


def test_a_forgotten_noun_is_flagged_as_distant_and_not_as_new(after):
    messages = ["A queue.", filler(SPAN * 2)]
    assert after(messages, "The queue is short.") == ["The queue"]
    assert after(messages, "The queue is short.", "no-antecedent") == []


def test_a_plural_or_singular_is_the_same_word(after):
    assert after(["Two queues.", filler(SPAN * 2)], "The queue is short.") == ["The queue"]
    assert after(["Two queues."], "The queue is short.") == []


def test_a_noun_never_mentioned_is_still_new(after):
    assert after([filler(SPAN * 2)], "The queue is short.", "no-antecedent") == ["The queue"]


def test_introducing_a_forgotten_noun_again_is_enough(after):
    assert after(["A queue.", filler(SPAN * 2)], "Dispel has a queue of jobs. The queue is short.") == []


def test_a_forgotten_name_in_code_style_is_flagged_once(nlp):
    memory = dispel.Memory(["Use `LoaderKit` here.", filler(SPAN * 2)])
    flags = dispel.check_text("Dispel runs `LoaderKit`. Now `LoaderKit` is quick.", "reply", nlp, set(), memory)
    assert [(f.rule, dispel.embolden(f)) for f in flags] == [("distant-reference", "Dispel runs **LoaderKit**.")]
    assert "`LoaderKit` was about 601 words ago" in flags[0].note


@pytest.mark.parametrize("messages, reply", [
    (["Use `LoaderKit` here."], "Dispel runs `LoaderKit`."),  # fresh
    ([filler(SPAN * 2)], "Dispel runs `LoaderKit`."),  # new
    (["Open `~/a/kit.json` here.", filler(SPAN * 2)], "Dispel reads `~/a/kit.json`."),  # a path explains itself
])
def test_other_names_in_code_style_are_left_alone(after, messages, reply):
    assert after(messages, reply) == []


def test_a_markdown_file_has_no_memory_to_fade(flags):
    assert flags("Dispel runs `LoaderKit`.") == []
