import { useId } from 'react'
import { ChevronDown, Plus, Trash2, X } from 'lucide-react'
import { Button, IconButton } from '../ui/Button'
import { cx, focusRing } from '../ui/classes'
import { TextAreaField, TextField } from '../ui/Field'

const text = (value) => {
  if (typeof value === 'string' || typeof value === 'number') return String(value)
  if (Array.isArray(value)) return list(value).join(', ')
  return ''
}
const list = (value) => {
  if (Array.isArray(value)) return value.filter((v) => typeof v === 'string' || typeof v === 'number').map(String)
  return typeof value === 'string' && value ? [value] : []
}

// Suggested tasks keep their details as JSON in the description; tasks typed in by hand are plain text.
// Old and imported rows can hold any JSON there, so keep only fields of a shape this page can show.
const parseDetails = (description) => {
  let parsed = description
  if (typeof description === 'string') {
    try {
      parsed = JSON.parse(description)
    } catch {
      parsed = description
    }
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { description: typeof description === 'string' ? description : '' }
  }
  return {
    description: text(parsed.description),
    estimated_time: text(parsed.estimated_time),
    difficulty: text(parsed.difficulty),
    success_criteria: text(parsed.success_criteria),
    key_technologies: list(parsed.key_technologies),
    prerequisites: list(parsed.prerequisites),
  }
}

/** One task: its details, and its subtasks behind a toggle. */
export default function TaskItem({
  task,
  expanded,
  onToggle,
  adding,
  onToggleAdding,
  newSubtask,
  onNewSubtaskChange,
  onCreateSubtask,
  creatingSubtask,
  onToggleSubtask,
  updatingSubtask,
  onDeleteTask,
  onDeleteSubtask,
  deleting,
}) {
  const id = useId()
  const details = parseDetails(task.description)
  const subtasks = task.subtasks || []
  const done = subtasks.filter((s) => s.completed).length
  const meta = [details.estimated_time, details.difficulty].filter(Boolean)
  const subtaskTitleId = `${id}-subtask-title`

  return (
    <li className="border-b border-rule py-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="text-body font-semibold text-ink">{task.title}</h3>
          {meta.length > 0 && <p className="mt-0.5 text-meta text-faint first-letter:uppercase">{meta.join(', ')}</p>}
        </div>
        <IconButton icon={Trash2} label={`Delete ${task.title}`} size="sm" onClick={() => onDeleteTask(task)} disabled={deleting} />
      </div>

      {details.description && <p className="mt-2 max-w-[72ch] text-body text-muted">{details.description}</p>}

      {details.key_technologies?.length > 0 && (
        <p className="mt-2 text-small text-muted">
          <span className="font-medium text-ink">Technologies:</span> {details.key_technologies.join(', ')}
        </p>
      )}
      {details.success_criteria && (
        <p className="mt-1 max-w-[72ch] text-small text-muted">
          <span className="font-medium text-ink">Done when:</span> {details.success_criteria}
        </p>
      )}
      {details.prerequisites?.length > 0 && (
        <div className="mt-1 text-small text-muted">
          <span className="font-medium text-ink">Before you start:</span>
          <ul className="mt-0.5 list-disc pl-5">
            {details.prerequisites.map((item, i) => <li key={i}>{item}</li>)}
          </ul>
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={expanded}
          aria-controls={`${id}-subtasks`}
          className={cx('inline-flex items-center gap-1 rounded-sm text-small font-medium text-muted hover:text-ink', focusRing)}
        >
          <ChevronDown aria-hidden="true" className={cx('size-4 motion-safe:transition-transform', expanded && 'rotate-180')} />
          Subtasks <span className="font-normal tabular-nums">({subtasks.length > 0 ? `${done} of ${subtasks.length} done` : 'none'})</span>
        </button>
        <Button size="sm" variant="ghost" icon={Plus} onClick={onToggleAdding} aria-expanded={adding}>Add subtask</Button>
      </div>

      {(expanded || adding) && (
        <div id={`${id}-subtasks`} className="mt-2 pl-5">
          {adding && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                onCreateSubtask()
              }}
              className="mb-3 space-y-2 rounded-md border border-rule bg-rail/50 p-3"
            >
              <label htmlFor={subtaskTitleId} className="sr-only">Subtask title</label>
              <TextField id={subtaskTitleId} value={newSubtask.title} onChange={(e) => onNewSubtaskChange({ ...newSubtask, title: e.target.value })} placeholder="Subtask title" autoFocus />
              <TextAreaField
                aria-label="Subtask description"
                rows={2}
                value={newSubtask.description}
                onChange={(e) => onNewSubtaskChange({ ...newSubtask, description: e.target.value })}
                placeholder="Subtask description (optional)"
              />
              <div className="flex gap-2">
                <Button type="submit" size="sm" variant="primary" disabled={creatingSubtask}>{creatingSubtask ? 'Adding…' : 'Add subtask'}</Button>
                <Button size="sm" icon={X} onClick={onToggleAdding} disabled={creatingSubtask}>Cancel</Button>
              </div>
            </form>
          )}
          {expanded && (subtasks.length > 0 ? (
            <ul className="space-y-1">
              {subtasks.map((subtask) => (
                <li key={subtask.id} className="group/sub flex items-start gap-3 rounded-sm py-1">
                  <input
                    type="checkbox"
                    id={`${id}-sub-${subtask.id}`}
                    checked={Boolean(subtask.completed)}
                    onChange={(e) => onToggleSubtask(subtask, e.target.checked)}
                    disabled={updatingSubtask}
                    className="mt-0.5 size-4 shrink-0 accent-accent"
                  />
                  <label htmlFor={`${id}-sub-${subtask.id}`} className="min-w-0 flex-1">
                    <span className={cx('block text-body', subtask.completed ? 'text-faint line-through' : 'text-ink')}>{subtask.title}</span>
                    {subtask.description && <span className="block text-small text-muted">{subtask.description}</span>}
                  </label>
                  <IconButton icon={Trash2} label={`Delete ${subtask.title}`} size="sm" onClick={() => onDeleteSubtask(subtask)} disabled={deleting} />
                </li>
              ))}
            </ul>
          ) : (
            !adding && <p className="text-small text-muted">No subtasks yet.</p>
          ))}
        </div>
      )}
    </li>
  )
}
