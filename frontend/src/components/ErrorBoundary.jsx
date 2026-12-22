import React from 'react'
import { buttonClass } from './ui/classes'

class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props)
    this.state = { hasError: false, error: null, errorInfo: null }
  }

  static getDerivedStateFromError(_error) {
    // Update state so the next render will show the fallback UI
    return { hasError: true }
  }

  componentDidCatch(error, errorInfo) {
    // Log error to console in development
    if (import.meta.env.DEV) {
      console.error('ErrorBoundary caught an error:', error, errorInfo)
    }
    
    // In production, you might want to log to an error reporting service
    this.setState({
      error,
      errorInfo
    })
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="page flex min-h-screen items-center justify-center px-4">
          <div className="w-full max-w-[480px]" role="alert">
            <h1 className="text-title font-semibold text-ink">This page stopped working</h1>
            <p className="mt-2 text-body text-muted">
              Something in the app failed while showing it. Reload the page, or try showing it again.
            </p>
            <div className="mt-5 flex flex-wrap gap-2">
              <button type="button" onClick={() => window.location.reload()} className={buttonClass({ variant: 'primary' })}>
                Reload the page
              </button>
              <button
                type="button"
                onClick={() => {
                  this.setState({ hasError: false, error: null, errorInfo: null })
                }}
                className={buttonClass({})}
              >
                Try again
              </button>
            </div>
            {import.meta.env.DEV && this.state.error && (
              <details className="mt-6">
                <summary className="cursor-pointer text-small text-muted">Error details (development only)</summary>
                <pre className="mt-2 max-h-64 overflow-auto rounded-md border border-rule bg-field p-3 text-meta text-danger">
                  {this.state.error.toString()}
                  {this.state.errorInfo?.componentStack}
                </pre>
              </details>
            )}
          </div>
        </div>
      )
    }

    return this.props.children
  }
}

export default ErrorBoundary

