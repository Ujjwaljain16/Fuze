import { useId } from 'react'
import { Plus, X } from 'lucide-react'
import { Button, IconButton } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { FormField, TextAreaField, TextField } from '../ui/Field'

/**
 * The create and edit project form: title, description, technologies, and tasks to add with it.
 * The page owns the state, so closing the dialog resets everything the same way it always did.
 */
export default function ProjectFormDialog({
  open,
  mode,
  formData,
  onFormChange,
  tasks,
  newTask,
  onNewTaskChange,
  onAddTask,
  onRemoveTask,
  showTasks,
  onToggleTasks,
  busy,
  onSubmit,
  onClose,
}) {
  const id = useId()
  const formId = `${id}-form`
  const editing = mode === 'edit'
  const set = (field) => (e) => onFormChange({ ...formData, [field]: e.target.value })

  return (
    <Dialog
      open={open}
      onClose={busy ? () => {} : onClose}
      size="md"
      labelledBy={`${id}-title`}
      title={editing ? 'Edit project' : 'New project'}
      actions={(
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="submit" form={formId} variant="primary" disabled={busy}>
            {editing ? (busy ? 'Saving…' : 'Save changes') : (busy ? 'Creating…' : 'Create project')}
          </Button>
        </>
      )}
    >
      <form id={formId} onSubmit={onSubmit} className="mt-2 space-y-4">
        <p className="text-small text-muted">
          Fuze uses the description and technologies to pick saved pages that help with this project.
        </p>
        <FormField label="Title" htmlFor={`${id}-title-input`}>
          <TextField id={`${id}-title-input`} value={formData.title} onChange={set('title')} required placeholder="Offline notes app" />
        </FormField>
        <FormField label="Description" htmlFor={`${id}-description`}>
          <TextAreaField
            id={`${id}-description`}
            rows={3}
            value={formData.description}
            onChange={set('description')}
            required
            placeholder="What you are building and what you need to learn for it"
          />
        </FormField>
        <FormField label="Technologies" htmlFor={`${id}-technologies`} optional hint="Separate them with commas.">
          <TextField id={`${id}-technologies`} value={formData.technologies} onChange={set('technologies')} placeholder="React, Python, PostgreSQL" />
        </FormField>

        <div className="border-t border-rule pt-4">
          <div className="flex items-center justify-between gap-4">
            <h3 className="text-small font-medium text-ink">
              {editing ? 'Add tasks' : 'Tasks'} <span className="font-normal text-faint">(optional)</span>
            </h3>
            <Button size="sm" variant="ghost" onClick={onToggleTasks} aria-expanded={showTasks}>
              {showTasks ? 'Hide' : 'Add tasks'}
            </Button>
          </div>

          {showTasks && (
            <div className="mt-3 space-y-2">
              <div className="flex gap-2">
                <TextField
                  aria-label="Task title"
                  value={newTask.title}
                  onChange={(e) => onNewTaskChange({ ...newTask, title: e.target.value })}
                  placeholder="Task title"
                  className="flex-1"
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault()
                      onAddTask()
                    }
                  }}
                />
                <IconButton icon={Plus} label="Add task" variant="secondary" onClick={onAddTask} disabled={!newTask.title.trim()} />
              </div>
              <TextAreaField
                aria-label="Task description"
                rows={2}
                value={newTask.description}
                onChange={(e) => onNewTaskChange({ ...newTask, description: e.target.value })}
                placeholder="Task description (optional)"
              />

              {tasks.length > 0 && (
                <ul className="max-h-48 overflow-y-auto border-t border-rule">
                  {tasks.map((task, index) => (
                    <li key={index} className="flex items-start gap-2 border-b border-rule py-2 pl-1">
                      <div className="min-w-0 flex-1">
                        <p className="text-body text-ink">{task.title}</p>
                        {task.description && <p className="text-small text-muted">{task.description}</p>}
                      </div>
                      <IconButton icon={X} label={`Remove ${task.title}`} size="sm" onClick={() => onRemoveTask(index)} />
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      </form>
    </Dialog>
  )
}
