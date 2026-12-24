import type { EngineInterface, Register, TurnStepChunk } from 'claude-code'

import { applyPatches, parsePatches } from './patch'

type Settings = { command: string; log: string }
type Flag = { phrase: string; sentence: string; note: string; fix: string }

export const register: Register = (on, options) => {
  const settings: Settings = { command: String(options.command), log: String(options.log ?? '') }

  // Holds the text of a finished reply until Dispel has read the reply. Text that leads up to a tool call goes
  // straight through, and so does everything a subagent writes.
  on('turn.step', async function* ($, e, next) {
    const stream = next(e)
    if (e.agentId !== undefined) return yield* stream

    let held: TurnStepChunk[] = []
    let isReply = true
    for await (const chunk of stream) {
      if (chunk.kind === 'tool') {
        isReply = false
        yield* held
        held = []
      }
      if (isReply && (held.length > 0 || chunk.kind === 'text')) held.push(chunk)
      else yield chunk
    }
    const result = await stream.result
    if (held.length === 0) return result

    let reworded = held
    if (result.stopReason === 'end_turn') {
      try {
        reworded = await reword($, settings, held, result.answer, next.signal)
      } catch (error) {
        // Whatever goes wrong, the person gets the reply as written.
        $.ui.log(`dispel: reply left as written: ${String(error)}`)
      }
    }
    yield* reworded
    return { ...result, answer: textOf(reworded) }
  })
}

async function reword(
  $: EngineInterface,
  settings: Settings,
  held: TurnStepChunk[],
  answer: string,
  signal: AbortSignal,
): Promise<TurnStepChunk[]> {
  const draft = textOf(held)
  // A retried request can leave pieces of two attempts here. Only a whole reply is safe to edit.
  if (draft.trim() !== answer.trim()) return held

  const started = await $.clock.now()
  const { transcriptPath } = await $.session.info()
  const checked = await $.process.run([settings.command, 'draft'], {
    stdin: JSON.stringify({ text: draft, transcript_path: transcriptPath }),
    timeoutMs: 8_000,
  })
  if (checked.exitCode !== 0) return held
  const flags = (JSON.parse(checked.stdout) as { flags: Flag[] }).flags
  if (flags.length === 0) return held

  const rewrite = await $.model.complete(
    { from: {}, prompt: request(draft, flags), maxTokens: 4_000, timeoutMs: 30_000 },
    { signal },
  )
  const patches = rewrite.isAnswered ? parsePatches(rewrite.text) : []
  const { chunks, applied } = patchChunks(held, patches)

  if (settings.log === '') return chunks
  const record = {
    at: new Date(started).toISOString(),
    ms: (await $.clock.now()) - started,
    failed: rewrite.isAnswered ? undefined : rewrite.reason,
    flags: flags.map(flag => flag.sentence),
    offered: patches.length,
    applied,
  }
  await $.process.run(['tee', '-a', settings.log], { stdin: `${JSON.stringify(record)}\n` }).catch(() => undefined)
  return chunks
}

function request(draft: string, flags: Flag[]): string {
  const list = flags.map(flag => `- ${flag.sentence} (${flag.note}; ${flag.fix})`).join('\n')
  return `This is your draft of the reply to the message above. The person has not seen the draft yet.

<draft>
${draft}
</draft>

Dispel, a linter, flagged phrases in the draft that may stop a reader who has only the words on screen and not your context:

${list}

Reword the flagged sentences so that each sentence names the thing you meant, in plain words. Where the draft leans on something the person has never been told, or last read about long ago, say what the thing is in a few words, using only what you know from this conversation. Leave out a flag that misreads the sentence or whose fix would read worse. Change wording only: keep every fact, number, code span, link and Markdown mark, and add no new claims.

Answer straight away with only a JSON array, one item for each sentence you reword, or [] for none:
[{"old": "a sentence copied exactly from the draft, Markdown included", "new": "the reworded sentence"}]`
}

/** Puts the reworded text of each block in the block's first piece, and drops the block's other pieces. */
function patchChunks(held: TurnStepChunk[], patches: ReturnType<typeof parsePatches>) {
  const blocks = new Map<number, string>()
  for (const chunk of held) {
    if (chunk.kind === 'text') blocks.set(chunk.index, (blocks.get(chunk.index) ?? '') + chunk.text)
  }
  const applied: typeof patches = []
  for (const [index, text] of blocks) {
    const patched = applyPatches(text, patches)
    blocks.set(index, patched.text)
    applied.push(...patched.applied)
  }
  if (applied.length === 0) return { chunks: held, applied }

  const written = new Set<number>()
  const chunks = held.flatMap((chunk): TurnStepChunk[] => {
    if (chunk.kind !== 'text') return [chunk]
    if (written.has(chunk.index)) return []
    written.add(chunk.index)
    return [{ ...chunk, text: blocks.get(chunk.index) ?? chunk.text }]
  })
  return { chunks, applied }
}

function textOf(chunks: readonly TurnStepChunk[]): string {
  return chunks.map(chunk => (chunk.kind === 'text' ? chunk.text : '')).join('')
}
