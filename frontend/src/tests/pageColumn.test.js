/**
 * On a wide screen the signed-in pages' content column sat against the sidebar with empty space to its right.
 * Every column that is the direct child of a full-width `.page` wrapper must be centred (`mx-auto`).
 * Wrappers that centre with flex (sign-in, OAuth, the empty share screen) don't need it.
 */
import { describe, it, expect } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'

const PAGES = path.resolve(__dirname, '..', 'pages')

/** [file, line, className] for each element right inside a block `.page` wrapper that sets a max width. */
const pageColumns = () => {
  const found = []
  for (const file of fs.readdirSync(PAGES).filter((f) => f.endsWith('.jsx'))) {
    const lines = fs.readFileSync(path.join(PAGES, file), 'utf8').split(/\r?\n/)
    lines.forEach((line, i) => {
      const wrapper = line.match(/className="(page[ "][^"]*)"/)
      if (!wrapper || /\bflex\b/.test(wrapper[1])) return
      for (const next of lines.slice(i + 1, i + 4)) {
        const column = next.match(/className="([^"]*\bmax-w-\[[^"]*)"/)
        if (column) {
          found.push([file, i + 2, column[1]])
          break
        }
      }
    })
  }
  return found
}

describe('signed-in page column', () => {
  it('finds the columns it checks', () => {
    const files = new Set(pageColumns().map(([file]) => file))
    for (const page of ['Ask.jsx', 'Bookmarks.jsx', 'Dashboard.jsx', 'Profile.jsx', 'ProjectDetail.jsx',
      'Projects.jsx', 'Recommendations.jsx', 'SaveContent.jsx']) {
      expect(files).toContain(page)
    }
  })

  it('is centred at wide widths on every page', () => {
    const offCentre = pageColumns().filter(([, , cls]) => !/\bmx-auto\b/.test(cls))
    expect(offCentre).toEqual([])
  })
})
