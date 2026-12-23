# Dispel

Dispel is a linter for the curse of knowledge: the gap that opens when a writer forgets what the reader doesn't know. Dispel reads Markdown and flags references that a reader cannot follow without the writer's context.

AI agents open that gap easily. An agent writes with a whole session in memory, and a person reads with only a few sentences in mind. Dispel runs after each edit an agent makes, so the agent can name the thing while the agent still knows what the thing is.

## Rules

| Rule | Flags | Example |
| --- | --- | --- |
| `bare-demonstrative` | "this", "that", "these" or "those" with no noun | "This makes startup slow." |
| `ambiguous-pronoun` | a pronoun with two or more nouns nearby that the pronoun could mean | "The loader reads the cache, then clears it." |
| `distant-reference` | "the X", where X was last mentioned more than 30 sentences ago | "Rerun the export." |
| `no-antecedent` | "the X", where the document never introduced X | "The fallback path handles errors." |
| `missing-context` | "the original X" or "the old X", with no X in the last few sentences | "The original approach was dropped." |
| `no-baseline` | a comparison that never says compared with what | "Startup is faster." |

The rules are strict on purpose, and some flags will be wrong. Dispel uses spaCy to read grammar, and grammar alone cannot tell which references a reader finds easy.

## Setup

Dispel needs [uv](https://docs.astral.sh/uv/). From a clone of this repository:

```bash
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

## Pruning

Add a noun to `glossary.txt` when your readers need no introduction to the noun, as with "the compiler". The glossary applies to `no-antecedent`, `distant-reference` and `missing-context`. For the other rules, change the rule in `dispel.py`.
