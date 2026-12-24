"""Dispel flags references in Markdown that a reader cannot follow without the writer's context.

    dispel check FILE_OR_FOLDER...     print every flag, with the sentence the flag is in
    dispel hook                        Claude Code PostToolUse hook: check what an edit wrote
    dispel reply                       Claude Code UserPromptSubmit hook: check the agent's last reply
    dispel draft                       check a reply the person has not seen yet; reads and writes JSON
    dispel chat                        print the last part of a chat, as the person saw the chat; reads and writes JSON
    dispel sheet FOLDER...             write marks.md, a sample of flags to mark by hand
    dispel tally                       count the marks in marks.md, per rule

A folder means the Markdown files git tracks in that folder.
"""

import argparse
import json
import os
import random
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path

from markdown_it import MarkdownIt

HERE = Path(__file__).parent
SHEET = Path("marks.md")  # in the folder `dispel` runs from
GLOSSARY = HERE / "glossary.txt"

RULES = {
    "bare-demonstrative": "level 1: `this`/`that`/`these`/`those` standing alone, with no noun",
    "ambiguous-pronoun": "level 1: a pronoun with two or more nouns nearby that it could mean, or none before it",
    "distant-reference": "level 2: `the X`, where X was last mentioned several sentences ago",
    "unseen-name": "level 3: a name from a file or a tool's output that the person in the chat never saw",
    "no-antecedent": "level 3: `the X`, where X was never introduced in the document",
    "missing-context": "level 3: `the earlier X`, `the original X`, with no X in the last few sentences",
    "no-baseline": "level 3: a comparison that never says compared with what",
}

FIXES = {
    "bare-demonstrative": "put a noun after the demonstrative, or name the thing",
    "ambiguous-pronoun": "repeat the noun the pronoun stands for",
    "distant-reference": "say again, in a few words, what the thing is",
    "unseen-name": "say in a few words what the name stands for, unless the reply already does",
    "no-antecedent": "introduce the thing before using `the`, or say which one",
    "missing-context": "say what the earlier thing was; the reader never saw it",
    "no-baseline": "say what the comparison is against",
}

HOOK_LIMIT = 40  # flags shown to the agent after one edit
REPLY_LIMIT = 5  # flags shown to the agent about its last reply
DRAFT_LIMIT = 10  # flags sent back for rewriting before a reply is shown
REPLY_ORDER = ("unseen-name", "missing-context", "distant-reference", "bare-demonstrative", "ambiguous-pronoun",
               "no-antecedent", "no-baseline")
CHAT_WORDS = 600  # words of chat that `dispel chat` prints, for a second model to read
MEMORY_SPAN = 50  # words of chat a reader remembers a word for, after one mention
DISTANCE = 4  # sentences since the last mention before `the X` counts as distant
TOPIC = 4  # mentions after which a noun is one of the document's topics, and never distant
NEARBY = 3  # sentences within which `the earlier X` counts as explained
MARKS = ("real", "fine", "noise")


@dataclass
class Flag:
    rule: str
    path: str
    line: int
    phrase: str
    note: str
    before: str
    sentence: str
    offset: int  # where the phrase starts in the sentence


# --- Reading Markdown -------------------------------------------------------------------------------


@dataclass
class Block:
    text: str
    line: int
    kind: str  # "prose" is checked; "heading" and "cell" only introduce nouns
    names: tuple = ()  # what the block writes in code style, such as `MessageDisplay`


def read_blocks(source):
    """Yields the prose of a Markdown file, with inline code kept as its bare text."""
    front = re.match(r"---\n.*?\n---\n", source, re.S)
    if front:
        source = "\n" * front.group().count("\n") + source[front.end():]
    parents = []
    for token in MarkdownIt("commonmark").enable("table").parse(source):
        if token.nesting == 1:
            parents.append(token.type)
        elif token.nesting == -1:
            parents.pop()
        elif token.type == "inline":
            text = "".join(inline_text(child) for child in token.children or [])
            text = re.sub(r"\s+", " ", text).strip()
            if text:
                kind = "prose"
                if "heading_open" in parents:
                    kind = "heading"
                elif "table_open" in parents:
                    kind = "cell"
                names = tuple(c.content for c in token.children or [] if c.type == "code_inline")
                yield Block(text, (token.map or [0])[0] + 1, kind, names)


def inline_text(token):
    if token.type in ("text", "code_inline"):
        return token.content
    return " " if token.type in ("softbreak", "hardbreak") else ""


# A name in code style: one word, and not a path, a flag, a number, a commit hash or a value such as `true`.
NAME = re.compile(r"(?!(?:true|false|null|none|nil)$)(?!(?=[a-f]*\d)[\da-f]{7,40}$)[A-Za-z_][\w.-]*(?:\(\))?", re.I)
# A name that code style is not needed to spot: `RowReconciler`, `rowCount` or `row_count`.
IDENTIFIER = re.compile(r"(?<![\w./-])(?:[A-Za-z]*[a-z][A-Z]\w*|[A-Za-z]+_\w+)(?![\w/])")

# --- Rules ------------------------------------------------------------------------------------------

PRONOUNS = {"it": "Sing", "its": "Sing", "itself": "Sing",
            "they": "Plur", "them": "Plur", "their": "Plur", "themselves": "Plur"}
DEMONSTRATIVES = {"this", "that", "these", "those"}
DURATIONS = {"second", "minute", "hour", "day", "week", "month", "year", "moment", "while", "time", "effort"}
CONTEXT_WORDS = {"earlier", "previous", "original", "prior", "old", "former", "latter", "initial"}
# Nouns that point at the document, at time, or at a part of something just named.
SELF_EVIDENT = {"way", "time", "end", "start", "beginning", "rest", "point", "case", "reason", "day",
                "same", "thing", "one", "world", "reader", "top", "bottom", "middle", "left", "right",
                "first", "second", "last", "next", "hand", "whole", "moment", "meantime", "number",
                "kind", "fact", "idea", "goal", "question", "answer", "problem", "difference", "result"}
NOT_COMPARISONS = {"later", "further", "rather", "former", "latter", "upper", "lower", "inner",
                   "outer", "other", "sooner", "longer", "earlier"}


def check_file(path, nlp, glossary):
    return check_text(path.read_text(errors="replace"), str(path), nlp, glossary)


def check_text(source, path, nlp, glossary, memory=None):
    """Flags the references in some Markdown. In a chat, `memory` holds what the reader met before the text."""
    blocks = list(read_blocks(source))
    docs = nlp.pipe(((b.text, b) for b in blocks), as_tuples=True, batch_size=128)
    last_seen = {}  # noun lemma -> index of the sentence that last mentioned the noun
    mentions = Counter()
    index = 0
    words_before = 0  # words in the blocks before this one
    flags = []
    previous = None  # the sentence or heading before, even in an earlier paragraph; a table is skipped over
    for doc, block in docs:
        quotes = [match.span() for match in re.finditer(r'"[^"]*"|“[^”]*”', block.text)]
        for sent in doc.sents:
            index += 1
            found = []
            if block.kind == "prose":
                # A chat goes by the reader's memory, so there every `the X` is a question for `memory`.
                found = check_sentence(sent, previous, {} if memory else last_seen, mentions, index, glossary)
                found = [(rule, phrase, note, token.idx, token.head) for rule, token, phrase, note in found]
                if memory:
                    found = list(recall(found, block, sent, memory, words_before, glossary))
            for rule, phrase, note, start, _ in found:
                if any(opening < start < closing for opening, closing in quotes):
                    continue  # a writer cannot reword a quotation
                offset = start - sent.start_char
                assert sent.text.startswith(phrase, offset), (phrase, sent.text)
                flags.append(Flag(rule, path, block.line, phrase, note, previous.text if previous else "",
                                  sent.text, offset))
            for word in set(mentioned(sent)):
                last_seen[word] = index
                mentions[word] += 1
            if memory:
                memory.read(sent.text, block.names, words_before + len(block.text[:sent.start_char].split()))
            if block.kind != "cell":
                previous = sent
        words_before += len(block.text.split())
    return flags


def recall(found, block, sent, memory, words_before, glossary):
    """Drops the nouns the reader remembers, and marks the nouns and names the reader has lost or never saw."""
    def words_at(start):
        return words_before + len(block.text[:start].split())

    for rule, phrase, note, start, head in found:
        if rule in ("no-antecedent", "missing-context"):
            ago, is_remembered = memory.recall((head.lemma_.lower(), head.lower_), words_at(start))
            if is_remembered:
                continue
            if ago and rule == "no-antecedent":
                rule, note = "distant-reference", since(head.text, ago)
        yield rule, phrase, note, start, head
    for name in dict.fromkeys(block.names):
        if name in sent.text and "/" not in name:  # a path says where the file is
            start = sent.start_char + sent.text.index(name)
            ago, is_remembered = memory.recall((name,), words_at(start))
            if ago and not is_remembered:
                yield "distant-reference", name, since(name, ago), start, None
    plain = sent.text
    for name in block.names:
        plain = plain.replace(name, " ")  # so `Loader.rowCount` is one name, and not also `rowCount`
    for name in dict.fromkeys([*block.names, *IDENTIFIER.findall(plain)]):
        if name in sent.text and name.lower() not in glossary and memory.is_unseen(name):
            start = sent.start_char + sent.text.index(name)
            yield "unseen-name", name, f"`{name}` is in a file or a tool's output, and never came up in the chat", start, None


def since(name, ago):
    return f"last mention of `{name}` was about {ago} words ago"


class Memory:
    """What a reader still remembers of a chat, given its messages, oldest first.

    A word fades as the reader reads on, and lasts longer each time another message uses the word again. Each
    message leaves a trace that weakens with the square root of the words read since, and the traces add up. So one
    mention lasts MEMORY_SPAN words, and mentions in n messages last about n squared times as long. Repeats inside
    one message count once, because a crammed word is soon forgotten.
    """

    def __init__(self, messages, behind=""):
        self.chat = "\n".join(messages)  # everything the reader has read
        self.behind = behind  # files and tool output, which only the agent has read
        self.traces = defaultdict(list)  # word or name -> words read between each message's mention and now
        self.said = {}  # word or name -> where the text being checked last used the word
        left = sum(len(text.split()) for text in messages)
        for text in messages:
            for term, at in places(text).items():
                self.traces[term].append(left - at)
            left -= len(text.split())

    def read(self, text, names, start):
        """Remembers a sentence of the text being checked, which begins `start` words into that text."""
        self.chat += "\n" + text
        for term, at in places(text).items():
            self.said[term] = start + at
        for name in names:
            if name in text:
                self.said[name] = start + len(text[:text.rindex(name)].split())

    def is_unseen(self, name):
        """Whether the agent met a name in a file or a tool's output, and the reader never met the name at all."""
        if not NAME.fullmatch(name):
            return False
        whole = rf"(?<!\w){re.escape(name)}(?!\w)"
        return bool(re.search(whole, self.behind)) and not re.search(whole, self.chat, re.I)

    def recall(self, terms, at):
        """The words read since the last mention of any of the terms, or None, and whether the reader remembers."""
        term = next((t for t in terms if t in self.traces or t in self.said), None)
        agos = [ago + at for ago in self.traces.get(term, [])]
        if term in self.said:
            agos.append(at - self.said[term])
        if not agos:
            return None, False
        return min(agos), sum(max(ago, 1) ** -0.5 for ago in agos) >= MEMORY_SPAN ** -0.5


def places(text):
    """Where a text last uses each word, and each name in code style, counted in words from the text's start."""
    found = {}
    for at, piece in enumerate(text.split()):
        for word in words_in(piece):
            found[word] = at
    for match in re.finditer(r"`([^`\n]+)`", text):
        found[match[1]] = len(text[:match.start()].split())
    return found


def mentioned(sent):
    """Every word a sentence introduces. A verb counts, so `scan` introduces `the scan`."""
    for token in sent:
        if token.is_alpha and not token.is_stop:
            yield token.lemma_.lower()
        for part in re.findall(r"[A-Z]?[a-z]{3,}", token.text):  # camelCase and kebab-case names
            yield part.lower()


def check_sentence(sent, previous, last_seen, mentions, index, glossary):
    for token in sent:
        word = token.lower_
        if word in DEMONSTRATIVES and is_bare_demonstrative(token):
            yield "bare-demonstrative", token, token.text, "no noun after the demonstrative"
        elif word in PRONOUNS and token.pos_ == "PRON" and not is_pleonastic(token):
            candidates = pronoun_candidates(token, sent, previous)
            if len(candidates) >= 2:
                yield "ambiguous-pronoun", token, token.text, "could be: " + ", ".join(candidates)
            elif not candidates and sent.start == 0 and is_unexplained(token, sent, previous):
                number = "plural" if PRONOUNS[word] == "Plur" else "singular"
                yield "ambiguous-pronoun", token, token.text, f"no {number} noun before the pronoun"
        elif word == "the" and token.dep_ == "det" and token.head.pos_ == "NOUN":
            yield from check_definite(token, sent, last_seen, mentions, index, glossary)
        elif token.tag_ in ("JJR", "RBR") and lacks_baseline(token, sent):
            yield "no-baseline", token, comparison_phrase(token), "compared with what?"


def is_bare_demonstrative(token):
    if token.pos_ != "PRON" or token.tag_ != "DT":
        return False  # a relative pronoun is WDT, a conjunction is IN
    if token.dep_ == "det" or any(c.dep_ in ("relcl", "prep", "acl") for c in token.children):
        return False  # `those of`, `those who` say what they mean
    return token.dep_ in ("nsubj", "nsubjpass", "dobj", "pobj", "attr", "conj")


def is_pleonastic(token):
    """`It is clear that`, `it takes a minute to`: an `it` that refers to nothing."""
    if token.lower_ != "it":
        return False
    if token.dep_ == "expl":
        return True
    if token.dep_ not in ("nsubj", "nsubjpass"):
        return False
    verb = token.head
    objects = {c.lemma_.lower() for c in verb.children if c.dep_ in ("dobj", "npadvmod")}
    if verb.lemma_ == "make":  # `it makes sense to`, but not `it makes startup slow`
        return "sense" in objects
    if verb.lemma_ == "take":  # `it takes a minute to`, but not `it takes a list to sort`
        return bool(objects & DURATIONS)
    if verb.lemma_ == "help":  # `it helps to`, but not `it helps when`
        return any(is_infinitive(c) for c in verb.children)
    if verb.lemma_ in ("be", "seem", "appear", "look", "matter", "turn"):
        near = [c for c in verb.children] + [g for c in verb.children if c.dep_ == "acomp" for g in c.children]
        return any(c.i > verb.i and (c.dep_ in ("ccomp", "csubj") or is_infinitive(c)) for c in near)
    return False


def is_infinitive(token):
    return any(c.tag_ == "TO" and c.dep_ == "aux" for c in token.children)


def pronoun_candidates(token, sent, previous):
    """Every noun the pronoun could mean: nouns before the pronoun in its sentence, or in the sentence before.

    A paragraph break weakens the link, so the sentence before the break counts only when the pronoun's own
    sentence has no candidate.
    """
    number = PRONOUNS[token.lower_]
    pool = [t for t in sent if t.i < token.i]
    if previous and (sent.start > 0 or not any(agrees(t, number) for t in pool)):
        pool = list(previous) + pool
    seen = {}
    for noun in pool:
        if agrees(noun, number) and noun.dep_ not in ("compound", "npadvmod") and noun.ent_type_ not in ("DATE", "TIME"):
            seen.setdefault(noun.text.lower(), noun.text)
    return list(seen.values())


def is_unexplained(token, sent, previous):
    """Whether a pronoun in a paragraph's first sentence, with no noun that agrees, really has nothing to mean."""
    before = [*(previous or []), *(t for t in sent if t.i < token.i)]
    if any(agrees(t, PRONOUNS[token.lower_]) for t in before):
        return False  # a noun that is no candidate, often because spaCy misread `each row folds on its own`
    clause = next((t for t in [token, *token.ancestors] if t.dep_ == "advcl"), None)
    if clause is not None and any(t.pos_ in ("NOUN", "PROPN") and t.i > clause.i for t in clause.head.children):
        return False  # `when it starts, the loader waits`
    if PRONOUNS[token.lower_] == "Plur":
        if any(t.pos_ in ("NOUN", "PROPN", "PRON") for t in sent if t.i < token.i):
            return False  # `each reader loses their place`
        if previous and any(t.dep_ == "conj" and t.pos_ in ("NOUN", "PROPN") for t in previous):
            return False  # `the loader and the cache` make a plural
    return True


def agrees(token, number):
    return token.pos_ in ("NOUN", "PROPN") and token.text[0].isalpha() and (token.morph.get("Number") or ["Sing"])[0] == number


def check_definite(the, sent, last_seen, mentions, index, glossary):
    head = the.head
    if head.i < the.i:
        return  # a misparse: `the` comes before its noun
    lemma = head.lemma_.lower()
    if lemma in SELF_EVIDENT or lemma in glossary or head.ent_type_ in ("DATE", "TIME", "ORDINAL"):
        return
    modifiers = [t for t in head.lefts if t.i > the.i]
    if any(t.tag_ in ("JJS", "RBS") or t.lower_ in ("only", "same", "whole", "first", "last") for t in modifiers):
        return  # `the largest file` picks out its own referent
    if any(c.dep_ in ("prep", "relcl", "acl", "appos") and c.i > head.i for c in head.children):
        return  # `the file you opened` says which file
    phrase = head.doc[the.i:head.i + 1].text
    names = {lemma, head.lower_}
    if f"{head.nbor(-1).lower_} {lemma}" in glossary:
        return
    earlier_here = {w for w in mentioned(head.doc[sent.start:the.i])} if the.i > sent.start else set()
    seen_at = index if names & earlier_here else max((last_seen.get(n, 0) for n in names), default=0)

    pointers = [t.lower_ for t in modifiers if t.lower_ in CONTEXT_WORDS]
    if pointers:
        if index - seen_at > NEARBY or not seen_at:
            yield "missing-context", the, phrase, f"`{pointers[0]}` points back, with no `{head.text}` nearby"
    elif not seen_at:
        yield "no-antecedent", the, phrase, f"first mention of `{head.text}` in the document"
    elif index - seen_at > DISTANCE and max(mentions[n] for n in names) < TOPIC:
        yield "distant-reference", the, phrase, f"last mention of `{head.text}` was {index - seen_at} sentences ago"


def lacks_baseline(token, sent):
    if token.lower_ in NOT_COMPARISONS or not token.text.isalpha():
        return False
    if token.text[0].isupper() and token.i > sent.start:
        return False  # `Hides More` names a button
    if token.i + 1 < sent.end and token.nbor().text == "-":
        return False  # `faster-whisper` is a name
    if sum(t.tag_ in ("JJR", "RBR") and t.i > sent.start and t.nbor(-1).lower_ == "the" for t in sent) >= 2:
        return False  # `the more files, the slower the scan`
    text = sent.text.lower()
    if re.search(r"\bthan\b|\bcompared\b|\brelative to\b", text):
        return False
    if re.search(r"\b(no|any|once|or|even|one|two|three|many|some|\d+) " + re.escape(token.lower_) + r"\b", text):
        return False  # `no more`, `two or more`, `one more`
    if token.lower_ in ("more", "less", "fewer") and token.head.pos_ in ("NOUN", "PROPN"):
        return token.head.i > token.i
    return True


def comparison_phrase(token):
    if token.lower_ in ("more", "less") and token.head.i > token.i:
        return token.doc[token.i:token.head.i + 1].text
    if token.head.pos_ == "NOUN" and token.head.i > token.i:
        return token.doc[token.i:token.head.i + 1].text
    return token.text


# --- Commands ---------------------------------------------------------------------------------------


def markdown_files(targets):
    for target in map(Path, targets):
        if target.is_file():
            yield target
            continue
        if not target.is_dir():
            raise SystemExit(f"dispel: no file or folder at {target}")
        listed = subprocess.run(["git", "-C", target, "ls-files", "-z", "*.md"], capture_output=True, text=True)
        if listed.returncode:
            raise SystemExit(f"dispel: {target} is not in a git repository, so name its files instead")
        for name in sorted(filter(None, listed.stdout.split("\0"))):
            if (target / name).is_file():
                yield target / name


def collect(targets):
    files = list(markdown_files(targets))
    if len(files) < 8:  # starting other processes takes longer than checking a few files
        load_model()
        return files, [flag for path in files for flag in check_one(path)]
    with ProcessPoolExecutor(max_workers=4, initializer=load_model) as pool:
        return files, [flag for flags in pool.map(check_one, files, chunksize=4) for flag in flags]


def load_model():
    import spacy  # here, because loading spaCy is slow and `dispel chat` does without

    global NLP, KNOWN
    NLP = spacy.load("en_core_web_md")
    KNOWN = {w.strip().lower() for w in GLOSSARY.read_text().splitlines() if w.strip() and w[0] != "#"}


def check_one(path):
    return check_file(path, NLP, KNOWN)


def check(targets):
    files, flags = collect(targets)
    for f in flags:
        print(f"{f.path}:{f.line}: {f.rule}: `{f.phrase}` ({f.note})\n    {f.sentence}")
    summarize(files, flags)


def hook():
    """Reports flags only in sentences the edit wrote, so each flag reaches the agent once."""
    event = json.load(sys.stdin)
    tool_input = event.get("tool_input") or {}
    path = Path(tool_input.get("file_path") or "")
    if path.suffix.lower() != ".md" or not path.is_file():
        return
    before = " ".join(b.text for b in read_blocks(text_before(event, path)))
    load_model()
    flags = [f for f in check_one(path) if f.sentence not in before]
    if not flags:
        return
    print(f"dispel: {plural(len(flags), 'phrase')} in the text you just wrote to {path} may stop a reader who has "
          "only the page, and not your context. Prefer being too explicit: rewrite each one so the sentence "
          "names the thing, restructuring the sentence where repeating the noun reads badly. Leave a phrase "
          "alone only when the flag misreads the sentence. Do not mention this check in the document.\n",
          file=sys.stderr)
    by_rule = defaultdict(list)
    for f in flags[:HOOK_LIMIT]:
        by_rule[f.rule].append(f)
    for rule, group in by_rule.items():
        print(f"{rule}: {FIXES[rule]}", file=sys.stderr)
        for f in group:
            print(f"  line {f.line}: {embolden(f)} ({f.note})", file=sys.stderr)
    if len(flags) > HOOK_LIMIT:
        print(f"\n{len(flags) - HOOK_LIMIT} more are not shown. After fixing these, run: "
              f"{sys.argv[0]} check '{path}'", file=sys.stderr)
    raise SystemExit(2)  # exit code 2 is what sends stderr to the agent


def text_before(event, path):
    """The file as it was before the edit, or an empty string for a new file."""
    response, tool_input = event.get("tool_response"), event["tool_input"]
    if isinstance(response, dict) and response.get("originalFile") is not None:
        return response["originalFile"]
    if "old_string" not in tool_input:
        return ""
    # An Edit result can leave the original out, so undo the edit instead.
    text = path.read_text(errors="replace")
    old, new = tool_input["old_string"], tool_input.get("new_string")
    if not new:
        return text  # a deletion writes nothing to check
    return text.replace(new, old, -1 if tool_input.get("replace_all") else 1)


def reply():
    """Tells the agent about vague phrases in the reply before this prompt.

    A reply cannot be fixed once the person has read it, so the flags only steer the next reply. Nothing here may
    exit with code 2, which would block the person's prompt.
    """
    event = json.load(sys.stdin)
    path = Path(event.get("transcript_path") or "")
    if not path.is_file():
        return
    earlier, last = split_transcript(path)
    if not last:
        return
    load_model()
    flags = worst(check_text(last, "reply", NLP, KNOWN, Memory(earlier, behind_the_chat(path))), REPLY_LIMIT)
    if not flags:
        return
    lines = "\n".join(f"- {embolden(f)} ({FIXES[f.rule]})" for f in flags)
    context = ("dispel: these phrases in your last reply may have stopped the person, who has only the words on "
               f"screen and not your context:\n{lines}\nWrite your next reply so that each sentence names the "
               "thing. Do not mention this note, apologize, or restate the last reply. Some flags are misreads; "
               "ignore those.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}))


def draft():
    """Checks `{"text", "transcript_path"}` from standard input, and prints `{"flags": [...]}`, the worst first."""
    request = json.load(sys.stdin)
    path = Path(request.get("transcript_path") or "")
    is_session = path.is_file()
    seen = [text for _, text in seen_in(path)] if is_session else []
    behind = behind_the_chat(path) if is_session else ""
    load_model()
    flags = worst(check_text(request["text"], "draft", NLP, KNOWN, Memory(seen, behind)), DRAFT_LIMIT)
    print(json.dumps({"flags": [
        {"rule": f.rule, "phrase": f.phrase, "sentence": embolden(f), "note": f.note, "fix": FIXES[f.rule]}
        for f in flags]}))


def chat():
    """Reads `{"transcript_path"}` from standard input, and prints `{"chat"}`: the last CHAT_WORDS words of the chat."""
    path = Path(json.load(sys.stdin).get("transcript_path") or "")
    text = "\n\n".join(f"[{role}] {text}" for role, text in seen_in(path) if text.strip()) if path.is_file() else ""
    words = list(re.finditer(r"\S+", text))
    if len(words) > CHAT_WORDS:
        text = text[words[-CHAT_WORDS].start():]
    print(json.dumps({"chat": text}))


def split_transcript(path):
    """The messages the person has seen in a Claude Code session before the last reply, and the last reply."""
    seen = list(seen_in(path))
    last = max((i for i, (role, _) in enumerate(seen) if role == "assistant"), default=None)
    if last is None:
        return [], ""
    return [text for _, text in seen[:last]], seen[last][1]


def seen_in(path):
    """Yields the role and text of each message the person has seen in a Claude Code session, oldest first."""
    for entry in entries_in(path):
        if entry.get("isMeta") or entry.get("isCompactSummary"):
            continue
        content = (entry.get("message") or {}).get("content")
        if entry.get("type") == "assistant" and isinstance(content, list):
            text = "\n\n".join(b["text"] for b in content if b.get("type") == "text")
            if text.strip():
                yield "assistant", text
        elif entry.get("type") == "user" and (entry.get("origin") or {}).get("kind", "human") == "human":
            if isinstance(content, list):  # tool results are lists too, but hold no text blocks
                content = "\n\n".join(b["text"] for b in content if b.get("type") == "text")
            yield "user", content or ""


def behind_the_chat(path):
    """What the agent's tools were given and gave back in a session, as one text. The person may have seen none."""
    pieces = []
    for entry in entries_in(path):
        content = (entry.get("message") or {}).get("content")
        if entry.get("type") not in ("assistant", "user") or not isinstance(content, list):
            continue
        for block in content:
            if block.get("type") == "tool_use":
                pieces += strings_in(block.get("input"))
            elif block.get("type") == "tool_result":
                pieces += strings_in(block.get("content"))
    return "\n".join(pieces)


def strings_in(value):
    """Every string inside some JSON, but not the bytes of an image."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from strings_in(item)
    elif isinstance(value, dict) and value.get("type") != "image":
        for item in value.values():
            yield from strings_in(item)


def entries_in(path):
    """Yields each entry of a Claude Code session, except what a subagent did."""
    for line in path.read_text(errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # the last line may be half written
        if isinstance(entry, dict) and not entry.get("isSidechain"):
            yield entry


def words_in(text):
    """Every word in the text, with a plural also counted as its singular."""
    words = {w.lower() for w in re.findall(r"[A-Z]?[a-z]{2,}|[A-Z]{2,}", text)}
    return words | {w[:-1] for w in words if w.endswith("s")}


def worst(flags, limit):
    """The first flag of each rule, then the second of each, up to the limit, so no one rule fills the note."""
    by_rule = {rule: [f for f in flags if f.rule == rule] for rule in REPLY_ORDER}
    rounds = zip_longest(*by_rule.values())
    return [f for group in rounds for f in group if f][:limit]


def plural(number, noun):
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def summarize(files, flags):
    words = sum(len(p.read_text(errors="replace").split()) for p in files)
    print(f"\n{plural(len(flags), 'flag')} in {plural(len(files), 'file')}, {plural(words, 'word')}")
    for rule, count in Counter(f.rule for f in flags).most_common():
        print(f"  {count:5}  {rule}")


def sheet(targets, per_rule, seed):
    if SHEET.exists() and re.search(r"^mark: *\w", SHEET.read_text(), re.M):
        raise SystemExit(f"{SHEET} already holds marks. Move the file away first.")
    files, flags = collect(targets)
    by_rule = defaultdict(list)
    for f in flags:
        by_rule[f.rule].append(f)
    picker = random.Random(seed)
    out = [HEADER.format(files=len(files), flags=len(flags))]
    number = 0
    for rule, meaning in RULES.items():
        found = by_rule[rule]
        sample = sample_across_targets(found, targets, per_rule, picker)
        out.append(f"## {rule}\n\n{meaning[0].upper()}{meaning[1:]}. {len(found)} found, {len(sample)} shown.\n")
        for f in sample:
            number += 1
            context = (f.before + " " if f.before else "") + embolden(f)
            out.append(f"### {number}. `{f.phrase}`\n\n> {context}\n\n{f.note} · "
                       f"[{Path(f.path).name}:{f.line}]({link(f.path)})\n\nmark: \n")
    SHEET.write_text("\n".join(out))
    summarize(files, flags)
    print(f"\nwrote {SHEET} with {number} flags")


def sample_across_targets(flags, targets, size, picker):
    """Takes one flag per target in turn, so one large repository cannot fill the sheet."""
    piles = defaultdict(list)
    for f in flags:
        piles[next(t for t in targets if Path(f.path).is_relative_to(t))].append(f)
    for pile in piles.values():
        picker.shuffle(pile)
    order = sorted(piles)
    picker.shuffle(order)
    picked = []
    while len(picked) < size and any(piles.values()):
        for target in order:
            if piles[target] and len(picked) < size:
                picked.append(piles[target].pop())
    return picked


def embolden(flag):
    end = flag.offset + len(flag.phrase)
    return f"{flag.sentence[:flag.offset]}**{flag.phrase}**{flag.sentence[end:]}"


def link(path):
    return os.path.relpath(Path(path).resolve(), SHEET.parent.resolve()).replace(" ", "%20")


def tally():
    counts = defaultdict(Counter)
    rule = None
    for line in SHEET.read_text().splitlines():
        if line.startswith("## "):
            rule = line[3:].strip()
        elif line.startswith("mark:"):
            mark = line[5:].strip().lower()
            if mark and mark not in MARKS:
                print(f"unknown mark `{mark}` under {rule}")
            counts[rule][mark if mark in MARKS else "unmarked"] += 1
    print(f"{'rule':20}{'real':>6}{'fine':>6}{'noise':>7}{'unmarked':>10}   real, of marked")
    for rule, c in counts.items():
        marked = sum(c[m] for m in MARKS)
        share = f"{100 * c['real'] // marked}%" if marked else "-"
        print(f"{rule:20}{c['real']:6}{c['fine']:6}{c['noise']:7}{c['unmarked']:10}   {share}")


HEADER = """# Marks

A sample from {flags} flags in {files} files. After each `mark:`, write one word:

- **real**: the phrase made you stop, or would make a reader new to the document stop
- **fine**: the linter read the grammar correctly, but the phrase is easy to follow
- **noise**: the linter misread the sentence

Then run `dispel tally`.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").add_argument("targets", nargs="+")
    sheet_parser = commands.add_parser("sheet")
    sheet_parser.add_argument("targets", nargs="+")
    sheet_parser.add_argument("--per-rule", type=int, default=10)
    sheet_parser.add_argument("--seed", type=int, default=1)
    commands.add_parser("tally")
    commands.add_parser("hook")
    commands.add_parser("reply")
    commands.add_parser("draft")
    commands.add_parser("chat")
    args = parser.parse_args()
    if args.command == "check":
        check(args.targets)
    elif args.command == "sheet":
        sheet(args.targets, args.per_rule, args.seed)
    elif args.command == "hook":
        hook()
    elif args.command == "reply":
        reply()
    elif args.command == "draft":
        draft()
    elif args.command == "chat":
        chat()
    else:
        tally()


if __name__ == "__main__":
    main()
