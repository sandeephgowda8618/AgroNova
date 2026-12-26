// Guide passages as structured blocks for the "What to do" card. The knowledge base keeps the guides' own text: a
// table row is "Rust: Puccinia sorghi | • Spray kresoxim-methyl … • …" (cells joined by " | ", RC-049), and older
// passages ran several rows and bullets together on one line. Shown as written, that is a wall of text; here each
// row becomes a heading (the pest or disease) with one item per recommendation. Nothing is reworded or dropped
// except the tables' own column titles.

export interface GuidanceBlock {
  heading?: string
  items: string[]
  /** the block names the diagnosed disease, so it is shown first */
  match: boolean
}

const BULLET = /\s*[•\uf0b7▪●]\s*/ // the guides' bullets, including the PDF private-use bullet U+F0B7
const COLUMN_TITLES = /\bName of the (?:Disease|Pest|Insect|Weed)s?\b\s*\|?\s*(?:Recommendations?)?/gi
const GENERIC = new Set(['leaf', 'leaves', 'plant', 'crop', 'disease', 'spot', 'common', 'healthy'])

function clean(s: string): string {
  return s.replace(/\s+/g, ' ').replace(/^[|:;,\s]+|[|;,\s]+$/g, '').trim()
}

function items(text: string): string[] {
  return text.split(BULLET).map(clean).filter((x) => x.length > 1)
}

/** Words of the diagnosed class worth matching ("MAIZE__COMMON_RUST" gives "rust"). */
export function focusWords(classCode: string | null | undefined): string[] {
  const disease = (classCode ?? '').split('__')[1] ?? ''
  return disease.toLowerCase().split(/[_\s]+/).filter((w) => w.length >= 4 && !GENERIC.has(w))
}

function mentions(text: string, words: string[]): boolean {
  const low = text.toLowerCase()
  return words.some((w) => new RegExp(`\\b${w}`).test(low))
}

export function structureGuidance(text: string, focus: string[] = []): GuidanceBlock[] {
  const blocks: GuidanceBlock[] = []
  for (const raw of text.replace(COLUMN_TITLES, ' ').split('\n')) {
    const line = raw.trim()
    if (!line) continue
    const cells = line.split(/\s+\|\s+/)
    if (cells.length === 2 && clean(cells[0]).length <= 120 && !BULLET.test(cells[0])) {
      // one table row: the pest or disease, then what to do
      const body = items(cells[1])
      blocks.push({ heading: clean(cells[0]).replace(/:$/, ''), items: body.length ? body : [clean(cells[1])], match: false })
    } else {
      // running text, or several rows flattened together: one item per bullet or cell
      const parts = items(cells.join(' • '))
      const prev = blocks[blocks.length - 1]
      if (prev && !prev.heading) prev.items.push(...parts)
      else if (parts.length) blocks.push({ items: parts, match: false })
    }
  }
  for (const b of blocks) b.match = focus.length > 0 && mentions(`${b.heading ?? ''} ${b.heading ? '' : b.items.join(' ')}`, focus)
  return [...blocks.filter((b) => b.match), ...blocks.filter((b) => !b.match)]
}
