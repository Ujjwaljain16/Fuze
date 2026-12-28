import { createContext, useContext, useState, useEffect, useRef } from 'react'
import api, { handleApiError } from '../services/api'
import { forgetContextCache } from '../services/contextCache'
import { useToast } from './ToastContext'
import { realtimeClient } from '../services/realtime'

const AuthContext = createContext()

// eslint-disable-next-line react-refresh/only-export-components
export const useAuth = () => {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}

const SESSION_KEYS = ['token', 'access_token', 'refresh_token']

const sessionTokensOf = (user) =>
  Object.fromEntries(SESSION_KEYS.filter((k) => user?.[k]).map((k) => [k, user[k]]))

const readStoredUser = () => {
  try {
    return JSON.parse(localStorage.getItem('user') || 'null')
  } catch {
    return null
  }
}

const storedSessionTokens = () => sessionTokensOf(readStoredUser())

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(readStoredUser)
  const [loading, setLoading] = useState(true)
  const userRef = useRef(null) // Track user to avoid closure issues
  const { error: showErrorToast } = useToast()

  // Update ref when user changes
  useEffect(() => {
    userRef.current = user
    if (user) {
      realtimeClient.connect()
    } else {
      realtimeClient.signOut()
    }
  }, [user])

  useEffect(() => {
    const initializeAuth = async () => {
      // Nobody in localStorage: only cookies could hold a session. In production the API is on another site
      // and never gets them, so asking would cost every visitor two requests that can only fail.
      if (!userRef.current && !import.meta.env.PROD) {
        await fetchUser({ quiet: true })
      }
      
      setLoading(false)
    }
    
    initializeAuth()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []) // Initialize once on mount

  // Listen for login events to refresh user state
  useEffect(() => {
    const handleUserLoggedIn = (event) => {
      // OAuth callback can provide user directly to avoid redirect races on mobile/PWA.
      if (event?.detail?.user) {
        const mergedUser = { ...event.detail.user, ...storedSessionTokens(), ...sessionTokensOf(event.detail.user) }
        setUser(mergedUser)
        userRef.current = mergedUser
        localStorage.setItem('user', JSON.stringify(mergedUser))
      } else {
        // Otherwise just try to fetch the profile
        fetchUser()
      }
    }

    const handleAuthExpired = () => {
      logout()
    }

    window.addEventListener('userLoggedIn', handleUserLoggedIn)
    window.addEventListener('authExpired', handleAuthExpired)
    return () => {
      window.removeEventListener('userLoggedIn', handleUserLoggedIn)
      window.removeEventListener('authExpired', handleAuthExpired)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Another tab signed out or in. Every tab uses the tokens in localStorage, so a tab that still showed the
  // previous account would save into the new one.
  useEffect(() => {
    const handleStorage = (event) => {
      if (event.key !== 'user' && event.key !== null) return // null: everything was cleared
      const stored = readStoredUser()
      const shown = userRef.current
      if (!stored) {
        if (!shown) return
        setUser(null)
        userRef.current = null
      } else if (!shown) {
        setUser(stored)
        userRef.current = stored
      } else if (stored.id && shown.id && stored.id !== shown.id) {
        // The open page holds the previous account's data. A refreshed token or edited profile keeps the id.
        window.location.reload()
      }
    }

    window.addEventListener('storage', handleStorage)
    return () => window.removeEventListener('storage', handleStorage)
  }, [])

  // quiet: a background check (the app opening signed out) says nothing if it fails: the visitor did not
  // ask for anything, and an unreachable or sleeping API is not their problem. Their own actions still report.
  const fetchUser = async ({ quiet = false } = {}) => {
    try {
      // Profile endpoint is now cached and optimized - should be fast
      const response = await api.get('/api/profile')
      // localStorage holds the latest tokens (refresh rotates them), so take them from there.
      const updatedUser = { ...response.data, ...storedSessionTokens() }
      setUser(updatedUser)
      userRef.current = updatedUser
      localStorage.setItem('user', JSON.stringify(updatedUser))
      return true
    } catch (error) {
      const errorInfo = handleApiError(error, 'fetching user profile')

      // Handle authentication errors
      if (error.response?.status === 401) {
        // 401 means token is invalid/expired - clear stale auth state immediately.
        logout()
        return false
      }

      if (!quiet) {
        showErrorToast(errorInfo.userMessage)
      }

      return false
    }
  }

  const login = async (email, password) => {
    try {
      const response = await api.post('/api/auth/login', { email, password })
      const { user: userData, access_token, refresh_token } = response.data
      
      const fullUser = {
        ...(userData || {}),
        ...(access_token ? { token: access_token, access_token } : {}),
        ...(refresh_token ? { refresh_token } : {})
      }

      // Set state atomically to avoid race conditions
      setUser(fullUser)
      userRef.current = fullUser // Update ref immediately
      localStorage.setItem('user', JSON.stringify(fullUser))
      
      // Verify the user data is valid
      if (!userData || !userData.id) {
        console.error('Invalid user data received from login')
        return { 
          success: false, 
          error: 'Invalid response from server' 
        }
      }
      
      return { success: true }
    } catch (error) {
      const errorInfo = handleApiError(error, 'login')
      return {
        success: false,
        error: errorInfo.userMessage
      }
    }
  }

  const register = async (username, email, password, name) => {
    try {
      const response = await api.post('/api/auth/register', { 
        username, 
        email, 
        password,
        name 
      })
      
      // The register endpoint returns no session: the Login page signs in with the same credentials.
      return { 
        success: true, 
        message: response.data.message || 'Registration successful! Please log in to continue.'
      }
    } catch (error) {
      const errorInfo = handleApiError(error, 'registration')
      return {
        success: false,
        error: errorInfo.userMessage
      }
    }
  }

  const isLoggingOut = useRef(false)

  const logout = () => {
    if (isLoggingOut.current) return
    isLoggingOut.current = true

    // Read before clearing: the request interceptor takes the token from storage, so once it is gone
    // the logout went out with no token and the server never revoked the session. The refresh token
    // still works after the access token has expired.
    const { refresh_token: refreshToken, token, access_token: accessToken } = storedSessionTokens()
    const sessionToken = refreshToken || token || accessToken

    setUser(null)
    userRef.current = null
    localStorage.removeItem('user')
    forgetContextCache() // the next person to sign in here must not see this one's projects

    // Call logout endpoint to clear cookies without triggering recursive retries
    api.post('/api/auth/logout', {}, sessionToken ? { headers: { Authorization: `Bearer ${sessionToken}` } } : undefined)
      .catch(() => {})
      .finally(() => {
        isLoggingOut.current = false
      })
  }

  const value = {
    user,
    loading,
    login,
    register,
    logout,
    refreshUser: fetchUser,
    isAuthenticated: !!user
  }

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  )
} 