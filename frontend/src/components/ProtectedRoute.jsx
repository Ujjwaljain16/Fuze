import { Navigate, useLocation } from 'react-router'
import { useAuth } from '../contexts/AuthContext'
import Loader from './Loader'

const ProtectedRoute = ({ children }) => {
  const { isAuthenticated, loading } = useAuth()
  const { pathname, search } = useLocation()

  // Don't show fullScreen loader here - let individual pages handle their own loading states
  if (loading) {
    return <Loader fullScreen={true} message="Checking your session..." size="large" variant="full" />
  }

  if (!isAuthenticated) {
    // Come back here after logging in; the dashboard is where login goes anyway.
    const back = pathname === '/dashboard' ? '' : `?redirect=${encodeURIComponent(pathname + search)}`
    return <Navigate to={`/login${back}`} replace />
  }

  return children
}

export default ProtectedRoute
