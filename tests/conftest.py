import pytest
import spacy

import dispel


@pytest.fixture(scope="session")
def nlp():
    return spacy.load("en_core_web_md")


@pytest.fixture
def flags(nlp, tmp_path):
    """Checks a Markdown string, and returns the flags."""

    def run(text, glossary=()):
        path = tmp_path / "doc.md"
        path.write_text(text)
        return dispel.check_file(path, nlp, set(glossary))

    return run


@pytest.fixture
def phrases(flags):
    """Checks a Markdown string, and returns the phrases one rule flagged."""

    def run(rule, text, glossary=()):
        assert rule in dispel.RULES
        return [f.phrase for f in flags(text, glossary) if f.rule == rule]

    return run
