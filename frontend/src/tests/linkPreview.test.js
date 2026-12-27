import { describe, it, expect } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'

const root = path.resolve(__dirname, '..', '..')
const head = fs.readFileSync(path.join(root, 'index.html'), 'utf8')
const meta = (name) => head.match(new RegExp(`(?:property|name)="${name}" content="([^"]*)"`))?.[1]

describe('link preview', () => {
  it('has a title, a description and an image of the size it says', () => {
    expect(meta('og:title')).toBeTruthy()
    expect(meta('og:description')).toBeTruthy()
    expect(meta('twitter:card')).toBe('summary_large_image')
    // Apps that show previews don't resolve relative addresses.
    expect(meta('og:image')).toMatch(/^https:\/\//)
    const png = fs.readFileSync(path.join(root, 'public', path.basename(meta('og:image'))))
    expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([Number(meta('og:image:width')), Number(meta('og:image:height'))])
  })
})
