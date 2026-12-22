import { sentencesToMark } from '../../utils/snippetHighlight'

/**
 * Text with the sentences that share words with `against` marked. Unmarked sentences next to each other stay one
 * run of text, so a passage with nothing marked renders exactly as it came.
 */
export default function MarkedText({ text, against }) {
  const runs = []
  for (const part of sentencesToMark(text, against)) {
    const last = runs[runs.length - 1]
    if (last && last.marked === part.marked) last.text += ` ${part.text}`
    else runs.push({ ...part })
  }
  return runs.map((run, i) => {
    const gap = i > 0 ? ' ' : ''
    return run.marked
      ? <span key={i}>{gap}<mark className="snippet-mark">{run.text}</mark></span>
      : gap + run.text
  })
}
