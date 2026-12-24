/** One rewording: `old` is copied from the reply, and `new` takes the place of `old`. */
export type Patch = { old: string; new: string }

/** Reads the model's answer, a JSON array of patches with perhaps some words around the array. */
export function parsePatches(answer: string): Patch[] {
  const start = answer.indexOf('[')
  const end = answer.lastIndexOf(']')
  if (start < 0 || end < start) return []
  try {
    const list: unknown = JSON.parse(answer.slice(start, end + 1))
    return Array.isArray(list) ? list.filter(isPatch) : []
  } catch {
    return []
  }
}

function isPatch(value: unknown): value is Patch {
  const patch = value as Patch | null
  return typeof patch?.old === 'string' && typeof patch.new === 'string'
}

/** Applies each patch that is safe to apply, and leaves the text alone for the others. */
export function applyPatches(text: string, patches: readonly Patch[]): { text: string; applied: Patch[] } {
  const applied: Patch[] = []
  for (const patch of patches) {
    if (!isSafe(text, patch)) continue
    const at = text.indexOf(patch.old)
    text = text.slice(0, at) + patch.new + text.slice(at + patch.old.length)
    applied.push(patch)
  }
  return { text, applied }
}

/** A rewording may change words only: never code, a link, a number, or the shape of the Markdown. */
function isSafe(text: string, patch: Patch): boolean {
  const at = text.indexOf(patch.old)
  if (!patch.old.trim() || !patch.new.trim() || patch.old === patch.new) return false
  if (at < 0 || text.indexOf(patch.old, at + 1) >= 0) return false
  if (patch.new.length > patch.old.length * 2 + 200) return false
  if (count(patch.old, '\n') !== count(patch.new, '\n')) return false
  if (count(patch.old, '**') !== count(patch.new, '**')) return false
  if (count(text.slice(0, at), '```') % 2 === 1 || patch.old.includes('```')) return false
  const fixed = patch.old.match(/`[^`]+`|\]\([^)]+\)|https?:\/\/\S+|\d+(?:[.,]\d+)*/g) ?? []
  return fixed.every(piece => patch.new.includes(piece))
}

function count(text: string, piece: string): number {
  return text.split(piece).length - 1
}
