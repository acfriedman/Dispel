"""The commands, run as a person runs them."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

import dispel

VAGUE = "This makes startup slow.\n"


def run(folder, *args, stdin=""):
    command = [sys.executable, str(Path(dispel.__file__)), *map(str, args)]
    return subprocess.run(command, cwd=folder, input=stdin, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    """A git repository with two tracked Markdown files and one untracked."""

    def make(name="repo", files=2):
        folder = tmp_path / name
        (folder / "docs").mkdir(parents=True)
        for number in range(files):
            (folder / "docs" / f"page {number}.md").write_text(VAGUE)
        (folder / "code.py").write_text("this = 1\n")
        subprocess.run(["git", "init", "-q", folder], check=True)
        subprocess.run(["git", "-C", folder, "add", "."], check=True)
        (folder / "untracked.md").write_text(VAGUE)
        return folder

    return make


def test_check_prints_each_flag_and_a_summary(tmp_path):
    (tmp_path / "doc.md").write_text("# Title\n\n" + VAGUE)
    result = run(tmp_path, "check", "doc.md")
    assert result.returncode == 0
    assert "doc.md:3: bare-demonstrative: `This`" in result.stdout
    assert "1 flag in 1 file, 6 words" in result.stdout


def test_check_reads_the_markdown_git_tracks(repo):
    result = run(repo(), "check", ".")
    assert "2 flags in 2 files" in result.stdout
    assert "untracked.md" not in result.stdout


def test_check_accepts_an_untracked_file_by_name(repo):
    assert "1 flag in 1 file" in run(repo(), "check", "untracked.md").stdout


def test_check_of_a_repository_without_markdown(repo):
    assert "0 flags in 0 files" in run(repo(files=0), "check", ".").stdout


@pytest.mark.parametrize("target, message", [("missing.md", "no file or folder"), (".", "not in a git repository")])
def test_check_explains_a_bad_target(tmp_path, target, message):
    result = run(tmp_path, "check", target)
    assert result.returncode == 1
    assert message in result.stderr and "Traceback" not in result.stderr


def test_hook_exits_2_so_that_the_agent_sees_the_message(tmp_path):
    path = tmp_path / "doc.md"
    path.write_text(VAGUE)
    result = run(tmp_path, "hook", stdin=f'{{"tool_input": {{"file_path": "{path}"}}}}')
    assert result.returncode == 2
    assert "**This**" in result.stderr


def test_sheet_then_tally(repo, tmp_path):
    big, small = repo("big", files=6), repo("small", files=1)
    result = run(tmp_path, "sheet", big, small, "--per-rule", 3)
    assert result.returncode == 0, result.stderr
    sheet = tmp_path / "marks.md"
    text = sheet.read_text()
    assert text.count("\nmark:") == 3
    assert "small/docs" in text  # the big repository leaves room for the small one
    for target in re.findall(r"\]\((.+?)\)", text):
        assert (tmp_path / target.replace("%20", " ")).is_file()

    for mark in ("real", "Fine", "typo"):
        text = text.replace("\nmark: \n", f"\nmark: {mark}\n", 1)
    sheet.write_text(text)
    result = run(tmp_path, "tally")
    assert "unknown mark `typo`" in result.stdout
    row = next(line for line in result.stdout.splitlines() if line.startswith("bare-demonstrative"))
    assert row.split() == ["bare-demonstrative", "1", "1", "0", "1", "50%"]

    result = run(tmp_path, "sheet", big)
    assert result.returncode == 1 and "already holds marks" in result.stderr
    assert sheet.read_text() == text


def test_sheet_picks_the_same_sample_for_the_same_seed(repo, tmp_path):
    folder = repo(files=8)
    samples = []
    for _ in range(2):
        run(tmp_path, "sheet", folder, "--per-rule", 3, "--seed", 7)
        samples.append((tmp_path / "marks.md").read_text())
    assert samples[0] == samples[1]


def test_the_glossary_file_loads():
    dispel.load_model()
    assert {"compiler", "pull request"} <= dispel.KNOWN
    assert not any(word.startswith("#") for word in dispel.KNOWN)


def test_the_readme_examples_trigger_their_rules(flags, nlp):
    readme = (dispel.HERE / "README.md").read_text()
    rows = re.findall(r'^\| `([a-z-]+)` \|.*\| "(.+)" \|$', readme, re.M)
    assert [rule for rule, _ in rows] == list(dispel.RULES)
    for rule, example in rows:
        if rule == "distant-reference":
            example = "Dispel runs an export.\n\n" + "Birds sing.\n\n" * dispel.DISTANCE + example
        found = flags(example)
        if rule == "unseen-name":  # only a chat has things the reader never saw
            found = dispel.check_text(example, "reply", nlp, set(), dispel.Memory([], behind=example))
        assert rule in {f.rule for f in found}, example
