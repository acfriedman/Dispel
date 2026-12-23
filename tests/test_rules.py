"""What each rule flags, and what each rule leaves alone."""

import pytest

import dispel

FILLER = "Birds sing.\n\n"


def test_every_rule_has_a_fix():
    assert dispel.RULES.keys() == dispel.FIXES.keys()


@pytest.mark.parametrize("text", [
    "",
    "Dispel reads Markdown files.",
    "A loader fills a cache. The loader then empties the cache.",
    "Startup is faster than last week's build.",
])
def test_explicit_text_has_no_flags(flags, text):
    assert flags(text) == []


# --- bare-demonstrative


@pytest.mark.parametrize("text, phrase", [
    ("This makes startup slow.", "This"),
    ("That is all the module does.", "That"),
    ("These are slow.", "These"),
    ("The loader follows these before merging.", "these"),
    ("Give one of those to each agent.", "those"),
    ("The tests check exactly that.", "that"),
])
def test_bare_demonstrative_flags(phrases, text, phrase):
    assert phrases("bare-demonstrative", text) == [phrase]


@pytest.mark.parametrize("text", [
    "This change makes startup slow.",
    "These two files are slow.",
    "Dispel says that startup is slow.",
    "Dispel flags words that confuse readers.",
    "Those who write often read often.",
    "Costs rose faster than those of last year.",
])
def test_bare_demonstrative_leaves_alone(phrases, text):
    assert phrases("bare-demonstrative", text) == []


# --- ambiguous-pronoun


@pytest.mark.parametrize("text, phrase", [
    ("The loader reads the cache, then clears it.", "it"),
    ("The loader reads the cache. It runs every night.", "It"),
    ("The loader reads the cache. Its limit is small.", "Its"),
    ("The loaders read the caches, then clear them.", "them"),
    ("The loaders read the caches. They run every night.", "They"),
    ("The loader reads the cache. It makes startup faster than before.", "It"),
    ("The loader reads the cache. It helps when the network is down.", "It"),
    ("The loader reads the cache. It takes a list to sort.", "It"),
    ("The loader reads the cache. It is slow when the network is down.", "It"),
])
def test_ambiguous_pronoun_flags(phrases, text, phrase):
    assert phrases("ambiguous-pronoun", text) == [phrase]


@pytest.mark.parametrize("text", [
    "The loader is slow because it waits.",  # one candidate
    "The loader reads pages, then sorts them.",  # one plural noun, one singular noun
    "The loader reads the cache. It is clear that startup is slow.",  # `it` refers to nothing
    "The loader reads the cache. It takes a minute to start.",
    "The loader reads the cache. It makes sense to wait.",
    "The loader reads the cache. It helps to wait.",
    "The loader reads the cache. It is easy to miss a flag.",
    "The loader reads the cache. It turns out that files exist.",
])
def test_ambiguous_pronoun_leaves_alone(phrases, text):
    assert phrases("ambiguous-pronoun", text) == []


def test_ambiguous_pronoun_names_each_candidate_once(flags):
    text = "The cache fills the loader, and the loader fills the cache, then clears it."
    note = next(f.note for f in flags(text) if f.rule == "ambiguous-pronoun")
    assert note == "could be: cache, loader"


def test_ambiguous_pronoun_looks_one_sentence_back_and_no_further(phrases):
    assert phrases("ambiguous-pronoun", "The loader reads the cache. Birds sing. It runs.") == []


@pytest.mark.parametrize("text, note", [
    ("The loader reads the cache.\n\nIt runs every night.", "could be: loader, cache"),
    ("The loader reads the cache.\n\n- It runs every night.", "could be: loader, cache"),
    ("The loader reads the cache.\n\n```\nrun\n```\n\nIt runs every night.", "could be: loader, cache"),
    ("The loader reads the cache.\n\n| Size |\n| --- |\n| 3 |\n\nIt runs every night.", "could be: loader, cache"),
    ("## Why the loader fills the cache\n\nIt runs every night.", "could be: loader, cache"),
    ("It runs every night.", "no singular noun before the pronoun"),
    ("Birds sing.\n\nIts limit is small.", "no singular noun before the pronoun"),
    ("The loader is slow.\n\nThey run every night.", "no plural noun before the pronoun"),
])
def test_a_pronoun_that_opens_a_paragraph_looks_back_across_the_break(flags, text, note):
    assert [f.note for f in flags(text) if f.rule == "ambiguous-pronoun"] == [note]


@pytest.mark.parametrize("text", [
    "The loader is slow.\n\nIt runs every night.",  # one candidate
    "The loader reads the cache.\n\n## Queue\n\nIt runs every night.",  # a heading starts afresh
    "The loader and the cache are slow.\n\nThey run every night.",  # two singular nouns make a plural
    "When it starts, the loader waits.",  # the noun follows the pronoun
    "It is clear that startup is slow.",  # `it` refers to nothing
    "Each row folds on its own, so opening one leaves the rest at a glance.",  # spaCy reads `folds` as a noun
    "Each reader loses their place.",  # `their` for one person
    "## Why the loader fills the cache\n\nThe queue keeps its order.",  # the sentence has its own candidate
])
def test_a_pronoun_that_opens_a_paragraph_is_left_alone(phrases, text):
    assert phrases("ambiguous-pronoun", text) == []


def test_the_text_before_an_opening_pronoun_is_kept_as_context(flags):
    found = flags("The loader reads the cache.\n\nIt runs every night.")
    assert [f.before for f in found if f.rule == "ambiguous-pronoun"] == ["The loader reads the cache."]


# --- no-antecedent


@pytest.mark.parametrize("text, phrase", [
    ("The fallback path handles errors.", "The fallback path"),
    ("Dispel reads the queue.", "the queue"),
])
def test_no_antecedent_flags(phrases, text, phrase):
    assert phrases("no-antecedent", text) == [phrase]


@pytest.mark.parametrize("text", [
    "Dispel has a queue. The queue is short.",
    "Dispel fills queues. The queue is short.",  # a plural introduces the singular
    "Files have names. The name is short.",
    "Dispel scans files. The scan is quick.",  # a verb introduces the noun
    "## Queue\n\nThe queue is short.",  # a heading introduces the noun
    "| Part |\n| --- |\n| queue |\n\nThe queue is short.",  # so does a table
    "`LoaderQueue` is a type. The queue is short.",  # so does a name in code
    "The queue of jobs is short.",  # the phrase says which queue
    "The queue that Dispel fills is short.",
    "The largest queue is short.",
    "The only queue is short.",
    "At the end, Dispel stops.",
])
def test_no_antecedent_leaves_alone(phrases, text):
    assert phrases("no-antecedent", text) == []


def test_only_the_first_mention_is_flagged(phrases):
    assert phrases("no-antecedent", "The queue is short. The queue is fast.") == ["The queue"]


def test_a_later_mention_does_not_introduce(phrases):
    assert phrases("no-antecedent", "The queue is short.\n\nDispel has a queue.") == ["The queue"]


def test_the_glossary_covers_a_noun(phrases):
    text = "The compiler is quick. The compilers agree."
    assert phrases("no-antecedent", text) == ["The compiler"]
    assert phrases("no-antecedent", text, glossary={"compiler"}) == []


def test_the_glossary_covers_a_two_word_term_and_not_its_second_word(phrases):
    glossary = {"pull request"}
    assert phrases("no-antecedent", "The pull request is open.", glossary) == []
    assert phrases("no-antecedent", "The request is open.", glossary) == ["The request"]


# --- distant-reference


def distant(gap, mentions=1):
    return "Dispel runs an export.\n\n" * mentions + FILLER * gap + "Rerun the export."


def test_distant_reference_flags_past_the_limit(flags):
    found = [f for f in flags(distant(dispel.DISTANCE)) if f.rule == "distant-reference"]
    assert [f.phrase for f in found] == ["the export"]
    assert f"{dispel.DISTANCE + 1} sentences ago" in found[0].note


def test_distant_reference_allows_the_limit(phrases):
    assert phrases("distant-reference", distant(dispel.DISTANCE - 1)) == []


def test_a_topic_of_the_document_is_never_distant(phrases):
    assert phrases("distant-reference", distant(50, dispel.TOPIC - 1)) == ["the export"]
    assert phrases("distant-reference", distant(50, dispel.TOPIC)) == []


# --- missing-context


@pytest.mark.parametrize("text, phrase", [
    ("The original approach was dropped.", "The original approach"),
    ("Dispel replaces the old design.", "the old design"),
    ("The previous run failed.", "The previous run"),
])
def test_missing_context_flags(phrases, text, phrase):
    assert phrases("missing-context", text) == [phrase]
    assert phrases("no-antecedent", text) == []  # one phrase, one flag


def test_missing_context_allows_a_nearby_mention(phrases):
    text = "Dispel had a design. "
    end = "The old design was dropped."
    near, far = "Birds sing. " * (dispel.NEARBY - 1), "Birds sing. " * dispel.NEARBY
    assert phrases("missing-context", text + near + end) == []
    assert phrases("missing-context", text + far + end) == ["The old design"]


# --- no-baseline


@pytest.mark.parametrize("text, phrase", [
    ("Startup is faster.", "faster"),
    ("Dispel needs a better map.", "better map"),
    ("Startup is more reliable.", "more reliable"),
    ("Dispel picks the faster loader.", "faster loader"),
    ("A server is faster when a user waits.", "faster"),
    ("The server is faster when the user waits.", "faster"),
])
def test_no_baseline_flags(phrases, text, phrase):
    assert phrases("no-baseline", text) == [phrase]


@pytest.mark.parametrize("text", [
    "Startup is faster than before.",
    "Startup is faster compared with May.",
    "The more files, the slower the scan.",
    "The bigger the file, the slower the scan.",
    "Dispel no longer waits.",
    "Dispel needs two or more files.",
    "Dispel runs once more.",
    "Dispel is explained later.",
    "Press More to unfold a row.",
    "Install faster-whisper first.",
])
def test_no_baseline_leaves_alone(phrases, text):
    assert phrases("no-baseline", text) == []


# --- What a flag carries


def test_a_flag_points_at_the_phrase(flags):
    text = "# Title\n\nThis change is small. Undo this repo's setup for exactly this."
    flag = next(f for f in flags(text) if f.rule == "bare-demonstrative")
    assert flag.line == 3
    assert flag.before == "This change is small."
    assert dispel.embolden(flag) == "Undo this repo's setup for exactly **this**."


@pytest.mark.parametrize("text", [
    'Dispel flags "This is slow" as vague.',
    "Dispel flags “This is slow” as vague.",
    'Dispel flags "The queue is faster. This is slow." as vague.',  # a quotation of two sentences
])
def test_quotations_are_never_flagged(flags, text):
    assert flags(text) == []


@pytest.mark.parametrize("text", [
    'Dispel flags "queue" and "cache" as vague. This is slow.',  # between and after quotations
    'A 27" screen is wide. This is slow.',  # an unpaired mark
])
def test_text_outside_quotations_is_flagged(phrases, text):
    assert phrases("bare-demonstrative", text) == ["This"]


def test_headings_and_cells_are_never_flagged(flags):
    assert flags("# This is faster\n\n| This is faster |\n| --- |\n| The queue |\n") == []
