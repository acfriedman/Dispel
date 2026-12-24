# Dispel

Dispel is a linter for the curse of knowledge: the gap that opens when a writer forgets what the reader doesn't know. Dispel reads Markdown and flags references that a reader cannot follow without the writer's context.

AI agents open that gap easily. An agent writes with a whole session in memory, and a person reads with only a few sentences in mind. Dispel runs after each edit an agent makes, so the agent can name the thing while the agent still knows what the thing is.

## Rules

| Rule | Flags | Example |
| --- | --- | --- |
| `bare-demonstrative` | "this", "that", "these" or "those" with no noun | "This makes startup slow." |
| `ambiguous-pronoun` | a pronoun with two or more nouns nearby that the pronoun could mean, or an opening pronoun with no noun before the pronoun | "The loader reads the cache, then clears it." |
| `distant-reference` | "the X", where X was last mentioned more than 4 sentences ago | "Rerun the export." |
| `unseen-name` | in a chat, a name from a file or a tool's output that the reader never saw | "`RowReconciler` drops stale rows." |
| `no-antecedent` | "the X", where the document never introduced X | "The fallback path handles errors." |
| `missing-context` | "the original X" or "the old X", with no X in the last few sentences | "The original approach was dropped." |
| `no-baseline` | a comparison that never says compared with what | "Startup is faster." |

The rules are strict on purpose, and some flags will be wrong. Dispel uses spaCy to read grammar, and grammar alone cannot tell which references a reader finds easy.

When a paragraph opens with a pronoun, Dispel looks for the pronoun's noun in the sentence or heading before the paragraph. Dispel also reads headings and table cells to learn which nouns a document introduces, but never flags a phrase in a heading or a cell. Dispel also skips anything inside double quotation marks, because a writer cannot reword a quotation.

## Setup

Dispel is written for English text and needs [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/acfriedman/Dispel.git
cd Dispel
uv sync
```

Then check a file, or every Markdown file git tracks in a folder:

```bash
.venv/bin/dispel check README.md
```

## Claude Code hook

Add a hook to `~/.claude/settings.json`, with the full path to your clone:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          { "type": "command", "command": "/path/to/Dispel/.venv/bin/dispel hook", "timeout": 30 }
        ]
      }
    ]
  }
}
```

After each Markdown edit, the hook shows the agent the flags in the sentences that edit wrote. Each flag appears once, so an agent can leave a wrong flag alone without being asked again.

## Checking chat replies

A second hook checks the replies an agent writes in chat. Add an entry next to `PostToolUse` in the same `hooks` block:

```json
"UserPromptSubmit": [
  {
    "hooks": [
      { "type": "command", "command": "/path/to/Dispel/.venv/bin/dispel reply || true", "timeout": 10 }
    ]
  }
]
```

Keep the `|| true`: Claude Code blocks your message when this kind of hook exits with code 2, and `|| true` makes sure a broken install never does.

When you send a message, Dispel checks the agent's last reply and gives the agent a note with up to five vague phrases from that reply. The note comes one reply late: the reply you already read stays the same, and only the agent's next reply can improve. Claude Code adds the note to the agent's context without showing the note to you.

A word counts as introduced when you or the agent used the word earlier in the same conversation. A word that appears only in a file or in a tool's output does not count, because you may never have seen the file or the output.

The `unseen-name` rule goes further, and flags the first use of a name that the agent met in a file or a tool's output and that never came up in the conversation. A name here means a word in code style, such as `shared.tsx`, or a word written like `RowReconciler` or `row_count`. Dispel cannot tell whether the reply already explains the name, so the agent leaves the flag alone when the reply does. An ordinary word that only the agent saw, as in "a reconciler", is still missed.

Words also fade. One mention lasts about 50 words of chat, and a word lasts longer each time another message uses the word: a word from three messages lasts about 450 words. A word can even fade inside one long reply. Once a word has faded, Dispel asks the agent to say again what the thing is. The same goes for names in code style, such as `MessageDisplay`. To change the 50, edit `MEMORY_SPAN` in `dispel.py`.

## Fixing replies before you see them

The hooks above tell an agent about vague phrases after the fact. The Dispel mod fixes the phrases first. A mod is a Claude Code plugin that can change what Claude Code shows you.

When a reply is finished, the mod holds the reply back and has the reply checked in two ways at once:

- **Dispel** runs its rules on the reply.
- **A second reader**, the Sonnet model, reads the reply with only the last 600 words of the chat, and never the files or tool output the agent saw. The second reader names up to five phrases that a person could not place. The second reader catches what grammar cannot, such as "Quorum fencing is now on", where nobody has said what quorum fencing is.

If either check finds a phrase, the mod asks the model that wrote the reply, which still has the whole conversation in mind, to reword the sentence. You then see one reply, already reworded.

Install the mod from a terminal, with the full path to your clone:

```bash
claude plugin install dispel --marketplace acfriedman/Dispel --config command=/path/to/Dispel/.venv/bin/dispel
```

What to expect from the mod:

- A reply appears all at once instead of word by word, because Dispel needs the whole reply. In early use, checking and rewording a reply took 2 to 6 seconds.
- Each rewording is an extra request to the model that wrote the reply, so a reworded reply costs more tokens than the same reply without the mod.
- The second reader adds one short Sonnet request to every reply, even a clear one. To switch the second reader off, add `--config reader=false` to the install command.
- If one check fails, the other check still counts. If both checks or the rewording fail, you see the reply as written.
- The mod drops a rewording that loses a number, a link or a piece of code. A rewording could still shift what a sentence means.
- Subagents, and messages before a tool call, are left alone.

To see what the mod changes, add `--config log=/path/to/dispel-log.jsonl` to the install command. The log holds excerpts of your chats, so the log is off unless you set a path.

## Pruning

Add a noun to `glossary.txt` when your readers need no introduction to the noun, as with "the compiler". The glossary applies to `no-antecedent`, `distant-reference`, `missing-context` and `unseen-name`. For the other rules, change the rule in `dispel.py`, then run Dispel's tests:

```bash
uv run pytest -n auto
```

The mod has tests too:

```bash
claude plugin test mod
```

## License

Copyright 2026 Andrew C. Friedman. Licensed under the [MIT License](LICENSE).
