import { describe, expect, test } from 'claude-code/testing'

import { applyPatches, parsePatches } from './patch'

const only = (text: string, old: string, reworded: string) => applyPatches(text, [{ old, new: reworded }]).text

describe('reading the answer', () => {
  test('reads an array, with or without words around it', () => {
    const patch = { old: 'a', new: 'b' }
    expect(parsePatches(JSON.stringify([patch]))).toEqual([patch])
    expect(parsePatches('```json\n' + JSON.stringify([patch]) + '\n```')).toEqual([patch])
  })
  test('drops anything that is not a patch', () => {
    expect(parsePatches('[]')).toEqual([])
    expect(parsePatches('no changes')).toEqual([])
    expect(parsePatches('[{"old": "a"')).toEqual([])
    expect(parsePatches('[{"old": 1, "new": "b"}, null, "x"]')).toEqual([])
  })
})

describe('applying a patch', () => {
  test('changes the sentence and nothing else', () => {
    expect(only('One. This works. Two.', 'This works.', 'The hook works.')).toBe('One. The hook works. Two.')
  })
  test('needs exactly one match', () => {
    expect(only('It runs. It runs.', 'It runs.', 'The hook runs.')).toBe('It runs. It runs.')
    expect(only('It runs.', 'It ran.', 'The hook ran.')).toBe('It runs.')
  })
  test('keeps numbers, code, and links', () => {
    for (const old of ['It took 1.5 s.', 'It ran `ls -a`.', 'See [it](https://a.example/b).']) {
      expect(only(old, old, 'The hook ran.')).toBe(old)
    }
    expect(only('It took 1.5 s.', 'It took 1.5 s.', 'The check took 1.5 s.')).toBe('The check took 1.5 s.')
  })
  test('keeps the shape of the Markdown', () => {
    expect(only('**It** runs.', '**It** runs.', 'The hook runs.')).toBe('**It** runs.')
    expect(only('It runs.', 'It runs.', 'The hook\n\nruns.')).toBe('It runs.')
  })
  test('leaves fenced code alone', () => {
    const text = 'Run:\n```\nit runs\n```\nDone.'
    expect(only(text, 'it runs', 'the hook runs')).toBe(text)
  })
  test('refuses an empty or a runaway rewording', () => {
    expect(only('It runs.', 'It runs.', ' ')).toBe('It runs.')
    expect(only('It runs.', 'It runs.', 'x'.repeat(500))).toBe('It runs.')
  })
  test('does not treat a dollar sign as a pattern', () => {
    expect(only('It runs.', 'It runs.', 'The $& hook runs.')).toBe('The $& hook runs.')
  })
})
