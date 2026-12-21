#!/usr/bin/env node
// Builds src/i18n/locales/en.json from the t('key', 'Default') calls in src (NFR-PLT-USE-001).
// `--check` fails when en.json is stale, a key has two different defaults, a t() call has no default,
// or another locale lacks a key or carries one that no longer exists.
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join, relative } from 'node:path'

const ROOT = new URL('..', import.meta.url).pathname
const SRC = join(ROOT, 'src')
const LOCALES = join(SRC, 'i18n', 'locales')
const OTHER = ['hi', 'kn', 'te', 'ta']
const check = process.argv.includes('--check')

const STR = String.raw`'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"`
const CALL = new RegExp(String.raw`\bt\(\s*'([\w.-]+)'\s*(?:,\s*(?:${STR}))?`, 'g')
// Key/default pairs kept in data, e.g. ['home.morning', 'Good morning'], resolved later with t(key, default).
const PAIR = new RegExp(String.raw`\[\s*'([a-z]+\.[\w.-]+)'\s*,\s*(?:${STR})\s*\]`, 'g')

const unescape = (s) => s.replace(/\\(['"\\])/g, '$1').replace(/\\n/g, '\n')

function* files(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) { if (!['reactbits', 'test'].includes(name)) yield* files(p) }
    else if (/\.(tsx?)$/.test(name) && !/\.test\.tsx?$/.test(name)) yield p
  }
}

const keys = new Map()
const problems = []
for (const file of files(SRC)) {
  const text = readFileSync(file, 'utf8')
  const rel = relative(ROOT, file)
  for (const re of [CALL, PAIR]) {
    for (const m of text.matchAll(re)) {
      const [, key, a, b] = m
      const def = a ?? b
      if (def === undefined) { problems.push(`${rel}: t('${key}') has no default text`); continue }
      const value = unescape(def)
      const seen = keys.get(key)
      if (seen && seen.value !== value) problems.push(`${rel}: '${key}' is "${value}" here but "${seen.value}" in ${seen.file}`)
      else if (!seen) keys.set(key, { value, file: rel })
    }
  }
}

const en = Object.fromEntries([...keys].sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => [k, v.value]))
const enPath = join(LOCALES, 'en.json')
const serialized = JSON.stringify(en, null, 2) + '\n'
if (check) {
  if (readFileSync(enPath, 'utf8') !== serialized) problems.push('en.json is out of date: run npm run i18n:extract')
  for (const lang of OTHER) {
    const loc = JSON.parse(readFileSync(join(LOCALES, `${lang}.json`), 'utf8'))
    const missing = Object.keys(en).filter((k) => !(typeof loc[k] === 'string' && loc[k].trim()))
    const stale = Object.keys(loc).filter((k) => !k.startsWith('_') && !(k in en))
    if (missing.length) problems.push(`${lang}.json is missing ${missing.length} keys, e.g. ${missing.slice(0, 5).join(', ')}`)
    if (stale.length) problems.push(`${lang}.json has ${stale.length} unused keys, e.g. ${stale.slice(0, 5).join(', ')}`)
    for (const k of Object.keys(en)) {
      const vars = (s) => [...(s ?? '').matchAll(/\{\{\s*(\w+)\s*\}\}/g)].map((x) => x[1]).sort().join(',')
      if (typeof loc[k] === 'string' && vars(loc[k]) !== vars(en[k])) problems.push(`${lang}.json '${k}' has placeholders {${vars(loc[k])}} but English has {${vars(en[k])}}`)
    }
  }
} else {
  writeFileSync(enPath, serialized)
  console.log(`en.json: ${Object.keys(en).length} keys`)
}
if (problems.length) {
  console.error(problems.join('\n'))
  process.exit(1)
}
