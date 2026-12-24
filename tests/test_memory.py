"""What a reader still remembers of a chat, and what Dispel flags once the reader has forgotten."""

import pytest

import dispel

SPAN = dispel.MEMORY_SPAN


def filler(words):
    return "birds " * words


def remembers(messages, word="queue", at=0):
    return dispel.Memory(messages).recall((word,), at)[1]


@pytest.fixture
def after(nlp):
    """Checks a reply that follows some messages, and returns the phrases one rule flagged."""

    def run(messages, reply, rule="distant-reference"):
        flags = dispel.check_text(reply, "reply", nlp, set(), dispel.Memory(messages))
        return [f.phrase for f in flags if f.rule == rule]

    return run


# --- How long a memory lasts


def test_one_mention_lasts_one_span():
    assert remembers(["A queue.", filler(SPAN - 1)])
    assert not remembers(["A queue.", filler(SPAN)])


def test_distance_counts_from_the_word_and_not_from_the_end_of_its_message():
    assert not remembers(["A queue. " + filler(SPAN)])
    assert remembers([filler(SPAN) + "A queue."])


def test_the_words_of_the_reply_so_far_count_too():
    assert remembers(["A queue."], at=SPAN - 1)
    assert not remembers(["A queue."], at=SPAN)


def test_mentions_in_more_messages_last_longer():
    messages = ["A queue."] * 3
    assert remembers([*messages, filler(SPAN * 8)])
    assert not remembers([*messages, filler(SPAN * 10)])


def test_repeats_inside_one_message_count_once():
    assert not remembers(["A queue. " * 9, filler(SPAN)])


def test_using_a_word_again_refreshes_the_memory():
    assert remembers(["A queue.", filler(SPAN * 5), "The queue."])


def test_a_word_never_mentioned_has_no_distance():
    assert dispel.Memory([filler(9)]).recall(("queue",), 0) == (None, False)


# --- What gets flagged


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


def test_a_noun_can_fade_inside_one_reply(after):
    near, far = "Birds sing. " * (SPAN // 2 - 3), "Birds sing. " * SPAN
    assert after([], f"Dispel has a queue. {near}The queue is short.") == []
    assert after([], f"Dispel has a queue. {far}The queue is short.") == ["The queue"]
    assert after([], f"Dispel has a queue.\n\n{far}\n\nThe queue is short.") == ["The queue"]


def test_a_remembered_noun_needs_no_context(after):
    assert after(["A design."], "The old design is gone.", "missing-context") == []
    assert after(["A design.", filler(SPAN * 2)], "The old design is gone.", "missing-context") == ["The old design"]


def test_a_forgotten_name_in_code_style_is_flagged_once(nlp):
    memory = dispel.Memory(["Use `LoaderKit` here.", filler(SPAN * 2)])
    flags = dispel.check_text("Dispel runs `LoaderKit`. Now `LoaderKit` is quick.", "reply", nlp, set(), memory)
    assert [(f.rule, dispel.embolden(f)) for f in flags] == [("distant-reference", "Dispel runs **LoaderKit**.")]
    assert f"`LoaderKit` was about {SPAN * 2 + 4} words ago" in flags[0].note


@pytest.mark.parametrize("messages, reply", [
    (["Use `LoaderKit` here."], "Dispel runs `LoaderKit`."),  # fresh
    ([filler(SPAN * 2)], "Dispel runs `LoaderKit`."),  # new
    (["Open `~/a/kit.json` here.", filler(SPAN * 2)], "Dispel reads `~/a/kit.json`."),  # a path explains itself
])
def test_other_names_in_code_style_are_left_alone(after, messages, reply):
    assert after(messages, reply) == []


def test_a_markdown_file_has_no_memory_to_fade(flags):
    far = "Birds sing" + " and sing" * SPAN + ".\n\n"  # many words, but few sentences
    assert flags(f"Dispel has a queue and runs `LoaderKit`.\n\n{far}The queue runs `LoaderKit`.") == []


# --- Names only the agent saw


@pytest.fixture
def unseen(nlp):
    """Checks a reply from an agent that has read some files, and returns the names the person never saw."""

    def run(reply, behind="", messages=(), glossary=()):
        flags = dispel.check_text(reply, "reply", nlp, set(glossary), dispel.Memory(list(messages), behind))
        return [f.phrase for f in flags if f.rule == "unseen-name"]

    return run


@pytest.mark.parametrize("name, reply", [
    ("LoaderKit", "Dispel runs `LoaderKit`."),
    ("LoaderKit", "Dispel runs LoaderKit."),
    ("row_count", "Dispel reads row_count."),
    ("jsonData()", "Dispel calls `jsonData()`."),
    ("shared.tsx", "The blur is in `shared.tsx`."),
    ("Loader.rowCount", "Dispel reads `Loader.rowCount`."),
])
def test_a_name_only_the_agent_saw_is_flagged(unseen, name, reply):
    assert unseen(reply, behind=f"x = {name}") == [name]


def test_only_the_first_use_in_a_reply_is_flagged(unseen):
    assert unseen("Dispel runs `LoaderKit`. Now LoaderKit is quick.\n\n`LoaderKit` ends.", "LoaderKit") == ["LoaderKit"]


@pytest.mark.parametrize("message", ["Use `LoaderKit`.", "Use LoaderKit.", "use loaderkit?"])
def test_a_name_the_person_has_met_is_not_unseen(unseen, message):
    assert unseen("Dispel runs `LoaderKit`.", "LoaderKit", [message, filler(SPAN * 2)]) == []


@pytest.mark.parametrize("behind", ["", "LoaderKitTests"])
def test_a_name_from_nowhere_is_not_unseen(unseen, behind):
    assert unseen("Dispel runs `LoaderKit`.", behind) == []


@pytest.mark.parametrize("text", ["true", "3.12", "--fix", "git status", "~/a/kit.json", "a086c64", "1086c64"])
def test_code_that_is_not_a_name_is_left_alone(unseen, text):
    assert unseen(f"Dispel shows `{text}`.", text) == []


def test_a_word_with_a_hash_length_is_still_a_name(unseen):
    assert unseen("Dispel runs `defaced`.", "defaced") == ["defaced"]


def test_a_name_in_the_glossary_is_known(unseen):
    assert unseen("Dispel is on GitHub.", "GitHub", glossary=["github"]) == []
