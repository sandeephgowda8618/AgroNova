import { describe, expect, it } from 'vitest'
import { focusWords, structureGuidance } from './guidance'

describe('structureGuidance', () => {
  it('turns a table row into a heading with one item per recommendation', () => {
    const text = 'Downy mildew or Crazy top: Peronosclerospora sorghi | • Sow resistant hybrid CO-6 • Rogue out infected plants'
    expect(structureGuidance(text)).toEqual([{
      heading: 'Downy mildew or Crazy top: Peronosclerospora sorghi',
      items: ['Sow resistant hybrid CO-6', 'Rogue out infected plants'], match: false,
    }])
  })

  it('puts the row for the diagnosed disease first and drops the column titles', () => {
    const text = ['Name of the Disease | Recommendations',
      'Post Flowering Stalk rot: Macrophomina phaseolina | • Follow crop rotation',
      'Rust: Puccinia sorghi | CIB recommendation • Spray kresoxim-methyl 44.3% SC @ 1 ml/l of water'].join('\n')
    const blocks = structureGuidance(text, focusWords('MAIZE__COMMON_RUST'))
    expect(blocks.map((b) => b.heading)).toEqual(['Rust: Puccinia sorghi', 'Post Flowering Stalk rot: Macrophomina phaseolina'])
    expect(blocks[0]).toMatchObject({ match: true, items: ['CIB recommendation', 'Spray kresoxim-methyl 44.3% SC @ 1 ml/l of water'] })
    expect(JSON.stringify(blocks)).not.toContain('Name of the Disease')
  })

  it('splits running text and flattened rows into items without losing any', () => {
    const text = '• Azadirachtin 1% EC 20 ml/10 l • Thiodicarb 75 WP 20 g/10 l to control leaf blights | • Flubendiamide 480 SC'
    expect(structureGuidance(text)).toEqual([{ items: ['Azadirachtin 1% EC 20 ml/10 l',
      'Thiodicarb 75 WP 20 g/10 l to control leaf blights', 'Flubendiamide 480 SC'], match: false }])
  })

  it('reads the PDF bullet and keeps plain sentences as one item', () => {
    expect(structureGuidance('\uf0b7 Plough the land.\uf0b7 Form ridges at 45 cm.')[0].items)
      .toEqual(['Plough the land.', 'Form ridges at 45 cm.'])
    expect(structureGuidance('Irrigate at planting and on the third day.')[0].items)
      .toEqual(['Irrigate at planting and on the third day.'])
  })

  it('matches on the specific word of the disease, not generic ones', () => {
    expect(focusWords('TOMATO__LEAF_MOLD')).toEqual(['mold'])
    expect(focusWords('MAIZE__HEALTHY')).toEqual([])
    expect(focusWords(null)).toEqual([])
  })
})
