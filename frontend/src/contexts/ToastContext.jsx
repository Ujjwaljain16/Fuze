import { createContext, useContext, useState, useCallback, useRef } from 'react'
import { CheckCircle, XCircle, AlertCircle, X } from 'lucide-react'

const ToastContext = createContext()

const ICONS = { success: CheckCircle, error: XCircle, warning: AlertCircle, info: AlertCircle }
const TONES = { success: 'text-accent', error: 'text-danger', warning: 'text-warn', info: 'text-muted' }

// eslint-disable-next-line react-refresh/only-export-components
export const useToast = () => {
  const context = useContext(ToastContext)
  if (!context) {
    throw new Error('useToast must be used within a ToastProvider')
  }
  return context
}

export const ToastProvider = ({ children }) => {
  const [toasts, setToasts] = useState([])
  const nextId = useRef(0)

  const removeToast = useCallback((id) => {
    setToasts(prev => prev.filter(toast => toast.id !== id))
  }, [])

  const addToast = useCallback(({ type = 'info', message, duration = 5000, action }) => {
    nextId.current += 1
    const id = nextId.current
    const newToast = { id, type, message, duration, action }

    // The same failure is often reported by more than one caller at once (and twice in development,
    // where effects run twice); one toast per message is enough.
    setToasts(prev => (prev.some(t => t.type === type && t.message === message) ? prev : [...prev, newToast]))

    if (duration > 0) {
      setTimeout(() => {
        removeToast(id)
      }, duration)
    }
  }, [removeToast])

  const success = useCallback((message, duration) => {
    addToast({ type: 'success', message, duration })
  }, [addToast])

  const error = useCallback((message, duration) => {
    addToast({ type: 'error', message, duration })
  }, [addToast])

  const warning = useCallback((message, duration) => {
    addToast({ type: 'warning', message, duration })
  }, [addToast])

  const info = useCallback((message, duration) => {
    addToast({ type: 'info', message, duration })
  }, [addToast])

  const ToastContainer = () => (
    <div className="pointer-events-none fixed inset-x-4 bottom-4 z-[1100] flex flex-col items-stretch gap-2 sm:left-auto sm:right-6 sm:bottom-6 sm:w-[380px]">
      {toasts.map((toast) => {
        const Icon = ICONS[toast.type] || AlertCircle
        return (
          <div
            key={toast.id}
            role={toast.type === 'error' ? 'alert' : 'status'}
            className="pointer-events-auto flex items-start gap-3 rounded-lg border border-rule bg-field p-3 pl-4 text-body text-ink shadow-float"
          >
            <Icon aria-hidden="true" className={`mt-0.5 size-4 shrink-0 ${TONES[toast.type] || 'text-muted'}`} />
            <span className="min-w-0 flex-1">
              {toast.message}
              {toast.action && (
                <button
                  type="button"
                  onClick={toast.action.onClick}
                  className="ml-2 font-semibold text-accent underline focus-visible:outline-2 focus-visible:outline-accent"
                >
                  {toast.action.label}
                </button>
              )}
            </span>
            <button
              type="button"
              aria-label="Dismiss"
              onClick={() => removeToast(toast.id)}
              className="-m-1 grid size-7 shrink-0 place-items-center rounded-sm text-faint hover:text-ink focus-visible:outline-2 focus-visible:outline-accent"
            >
              <X aria-hidden="true" className="size-4" />
            </button>
          </div>
        )
      })}
    </div>
  )

  return (
    <ToastContext.Provider value={{ addToast, removeToast, success, error, warning, info }}>
      {children}
      <ToastContainer />
    </ToastContext.Provider>
  )
} 