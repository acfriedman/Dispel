import type { On, TurnStepChunk, TurnStepResult } from 'claude-code'
import { expect, test } from 'claude-code/testing'

const OPTIONS = { options: { command: '/clone/dispel' } }
const STEP = { turnId: 't', index: 0, model: 'opus', messageCount: 1 }
const FLAG = { rule: 'bare-demonstrative', phrase: 'This', sentence: '**This** works.', note: 'no noun', fix: 'name it' }
const PATCH = JSON.stringify([{ old: 'This works.', new: 'The hook works.' }])

type World = {
  chunks?: TurnStepChunk[]
  stopReason?: TurnStepResult['stopReason']
  answer?: string
  flags?: unknown[]
  exitCode?: number
  rewrite?: string | 'fails' | 'throws'
}

/** Stands in for the engine: the reply it streams, what Dispel finds, and what the model answers. */
function world(on: On, w: World) {
  const seen = { checks: [] as string[], prompts: [] as string[], commands: [] as string[], log: '' }
  const chunks = w.chunks ?? reply('Done. ', 'This ', 'works.')
  const text = chunks.map(c => (c.kind === 'text' ? c.text : '')).join('')
  on('turn.step', async function* (_, e) {
    yield* chunks
    return {
      turnId: e.turnId, index: e.index, answer: w.answer ?? text, toolUses: [],
      stopReason: w.stopReason ?? 'end_turn', usage: null,
    }
  })
  on('clock.now', () => ({ value: 0 }))
  on('ui.log', () => ({ value: undefined }))
  on('session.info', () => ({ value: { transcriptPath: '/t.jsonl' } }) as never)
  on('process.run', (_, e) => {
    seen.commands.push(e.argv.join(' '))
    if (e.argv[0] === 'tee') seen.log += e.init?.stdin ?? ''
    else seen.checks.push(e.init?.stdin ?? '')
    return {
      value: {
        exitCode: w.exitCode ?? 0, stdout: JSON.stringify({ flags: w.flags ?? [FLAG] }), stderr: '',
        isStdoutTruncated: false, isStderrTruncated: false,
      },
    }
  })
  on('model.complete', (_, e) => {
    seen.prompts.push(String(e.prompt))
    if (w.rewrite === 'throws') throw new Error('refused')
    const usage = { input_tokens: 0, output_tokens: 0, cache_creation_input_tokens: 0, cache_read_input_tokens: 0 }
    return {
      value: w.rewrite === 'fails'
        ? { isAnswered: false, reason: 'aborted', usage }
        : { isAnswered: true, text: w.rewrite ?? PATCH, usage },
    } as never
  })
  return seen
}

function reply(...pieces: string[]): TurnStepChunk[] {
  return [
    { kind: 'thinking', index: 0, text: 'hm' },
    ...pieces.map((text): TurnStepChunk => ({ kind: 'text', index: 1, text })),
    { kind: 'thinking', index: 2, text: 'ok' }, // stands for the engine's own pieces, which a test cannot make
    { kind: 'stop', stopReason: 'end_turn', usage: null },
  ]
}

async function run($: any, extra = {}) {
  const chunks: TurnStepChunk[] = []
  const stream = $.turn.step({ ...STEP, ...extra })
  let step = await stream.next()
  for (; !step.done; step = await stream.next()) chunks.push(step.value)
  const result = step.value
  return { chunks, result, text: chunks.map(c => (c.kind === 'text' ? c.text : '')).join('') }
}

test('a vague reply is reworded before the reply is shown', OPTIONS, async ($, on) => {
  const seen = world(on, {})
  const { chunks, result, text } = await run($)
  expect(text).toBe('Done. The hook works.')
  expect(result.answer).toBe('Done. The hook works.')
  expect(chunks.map(c => c.kind)).toEqual(['thinking', 'text', 'thinking', 'stop'])
  expect(JSON.parse(seen.checks[0]!)).toEqual({ text: 'Done. This works.', transcript_path: '/t.jsonl' })
  expect(seen.prompts[0]).toContain('**This** works.')
})

test('a clear reply is passed on untouched, with no model call', OPTIONS, async ($, on) => {
  const seen = world(on, { flags: [] })
  expect((await run($)).chunks).toEqual(reply('Done. ', 'This ', 'works.'))
  expect(seen.prompts).toEqual([])
})

const FAILURES: Record<string, World> = {
  'Dispel fails': { exitCode: 1 },
  'the model does not answer': { rewrite: 'fails' },
  'the model call is refused': { rewrite: 'throws' },
  'the model answers with prose': { rewrite: 'Looks fine to me.' },
  'the reply was cut off': { stopReason: 'max_tokens' },
  'two attempts are mixed together': { answer: 'works.' },
}
for (const [name, w] of Object.entries(FAILURES)) {
  test(`the reply is shown as written when ${name}`, OPTIONS, async ($, on) => {
    world(on, w)
    expect((await run($)).chunks).toEqual(reply('Done. ', 'This ', 'works.'))
  })
}

test('text before a tool call is never held for a check', OPTIONS, async ($, on) => {
  const chunks: TurnStepChunk[] = [
    { kind: 'text', index: 0, text: 'This works.' },
    { kind: 'tool', index: 1, id: 'x', name: 'Bash' },
    { kind: 'input', index: 1, json: '{}' },
    { kind: 'stop', stopReason: 'tool_use', usage: null },
  ]
  const seen = world(on, { chunks, stopReason: 'tool_use' })
  expect((await run($)).chunks).toEqual(chunks)
  expect(seen.checks).toEqual([])
})

test('a subagent is left alone', OPTIONS, async ($, on) => {
  const seen = world(on, {})
  expect((await run($, { agentId: 'a1' })).text).toBe('Done. This works.')
  expect(seen.checks).toEqual([])
})

test('nothing is logged unless a log file is set', OPTIONS, async ($, on) => {
  const seen = world(on, {})
  await run($)
  expect(seen.commands).toEqual(['/clone/dispel draft'])
})

test('a log file records each rewording', { options: { command: '/clone/dispel', log: '/log.jsonl' } }, async ($, on) => {
  const seen = world(on, {})
  await run($)
  expect(seen.commands).toEqual(['/clone/dispel draft', 'tee -a /log.jsonl'])
  expect(JSON.parse(seen.log)).toMatchObject({
    flags: ['**This** works.'], applied: [{ old: 'This works.', new: 'The hook works.' }],
  })
})
