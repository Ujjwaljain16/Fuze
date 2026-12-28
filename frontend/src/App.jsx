import React, { useState, useEffect, useRef, Suspense, lazy } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useLocation, useSearchParams } from 'react-router';
import { useAuth } from './contexts/AuthContext';
import Landing from './pages/Landing';
import Login from './pages/Login';
import Sidebar from './components/Sidebar';
import { SidebarProvider, useSidebar } from './contexts/SidebarContext';
import ProtectedRoute from './components/ProtectedRoute';
import OnboardingModal from './components/OnboardingModal';
import Loader from './components/Loader';
import OAuthCallback from './pages/OAuthCallback';
import ResetPassword from './pages/ResetPassword';
import { hasOAuthRedirect } from './services/oauth';
import './App.css';
import * as Sentry from "@sentry/react";
import { isMobileWidth } from './utils/breakpoints';
import { getSafeInternalRedirect } from './utils/urlSafety';
import NotFound from './pages/NotFound';

// Lazy load routes for code splitting
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Profile = lazy(() => import('./pages/Profile'));
const Projects = lazy(() => import('./pages/Projects'));
const ProjectDetail = lazy(() => import('./pages/ProjectDetail'));
const Recommendations = lazy(() => import('./pages/Recommendations'));
const Bookmarks = lazy(() => import('./pages/Bookmarks'));
const Ask = lazy(() => import('./pages/Ask'));
const SaveContent = lazy(() => import('./pages/SaveContent'));
const ShareHandler = lazy(() => import('./pages/ShareHandler'));
const ExtensionDownload = lazy(() => import('./pages/ExtensionDownload'));
const Privacy = lazy(() => import('./pages/Legal').then((m) => ({ default: m.Privacy })));
const Terms = lazy(() => import('./pages/Legal').then((m) => ({ default: m.Terms })));

// Public pages that keep their own layout for someone who is signed in too.
const PAGES_WITHOUT_SIDEBAR = ['/', '/login', '/reset-password', '/privacy', '/terms'];

function AppContent() {
  const { user, loading, isAuthenticated } = useAuth();
  const { isOpen, isCollapsed, setOpen, setCollapsed } = useSidebar();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const [isMobile, setIsMobile] = useState(isMobileWidth());
  const [showOnboarding, setShowOnboarding] = useState(false);
  const [keyStatus, setKeyStatus] = useState(null);
  const onboardingClosed = useRef(false); // closed once: not again on every visit to the dashboard

  // Mobile/PWA flows can land on any route with the OAuth fragment; finish them on the callback page.
  useEffect(() => {
    if (location.pathname !== '/oauth/callback' && hasOAuthRedirect()) {
      window.location.replace('/oauth/callback' + window.location.hash);
    }
  }, [location.pathname, location.hash]);
  
  const showSidebar = user && !PAGES_WITHOUT_SIDEBAR.includes(location.pathname);

  // Debug: Log initial state (development only)
  // Logging removed for production

  useEffect(() => {
    const handleResize = () => {
      const mobile = isMobileWidth();
      setIsMobile(mobile);
      if (!mobile) {
        setOpen(false);
        setCollapsed(false); // Keep expanded on desktop
      }
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, [setOpen, setCollapsed]);

  // Check if onboarding should be shown - listen for API key status from dashboard
  useEffect(() => {
    if (isAuthenticated && !loading) {
      const handleApiKeyStatus = (event) => {
        const hasApiKey = event.detail?.has_api_key || false;
        
        // Show it when asked for, or to a user without a key of their own who hasn't said "don't show again".
        const explicitRequest = localStorage.getItem('show_onboarding') === 'true';
        const notCompleted = localStorage.getItem('onboarding_completed') !== 'true';
        
        const shouldShow = explicitRequest || (!hasApiKey && notCompleted && !onboardingClosed.current);
        setKeyStatus(hasApiKey); // the modal opens after this event, too late to hear it itself
        setShowOnboarding(shouldShow);
      };
      
      // Listen for API key status event from dashboard
      window.addEventListener('apiKeyStatus', handleApiKeyStatus);
      
      // Also check initial state from localStorage
      const explicitRequest = localStorage.getItem('show_onboarding') === 'true';
      const notCompleted = localStorage.getItem('onboarding_completed') !== 'true';
      if (explicitRequest && notCompleted) {
        setShowOnboarding(true);
      }
      
      return () => window.removeEventListener('apiKeyStatus', handleApiKeyStatus);
    }
  }, [isAuthenticated, loading]);

  // Listen for API key added event and showOnboarding event
  useEffect(() => {
    const handleApiKeyAdded = async () => {
      if (isAuthenticated && !loading) {
        // When API key is added, keep showing onboarding so user can continue to extension step
        // The modal will handle progression to step 2 automatically
        const explicitRequest = localStorage.getItem('show_onboarding') === 'true';
        if (explicitRequest) {
          setShowOnboarding(true);
        }
      }
    };
    
    const handleShowOnboarding = () => {
      if (isAuthenticated && !loading) {
        localStorage.setItem('show_onboarding', 'true');
        localStorage.removeItem('onboarding_completed');
        setShowOnboarding(true);
      }
    };
    
    window.addEventListener('apiKeyAdded', handleApiKeyAdded);
    window.addEventListener('showOnboarding', handleShowOnboarding);
    return () => {
      window.removeEventListener('apiKeyAdded', handleApiKeyAdded);
      window.removeEventListener('showOnboarding', handleShowOnboarding);
    };
  }, [isAuthenticated, loading]);


  const handleOnboardingComplete = () => {
    onboardingClosed.current = true;
    setShowOnboarding(false);
    localStorage.removeItem('show_onboarding');
  };

  return (
    <div 
      className="App"
      data-sidebar={showSidebar ? (isOpen ? 'open' : 'closed') : undefined}
      data-sidebar-collapsed={showSidebar ? (isCollapsed ? 'true' : 'false') : undefined}
      data-mobile={isMobile ? 'true' : 'false'}
    >
      {/* Onboarding Modal */}
      {showOnboarding && (
        <OnboardingModal onComplete={handleOnboardingComplete} keyStatus={keyStatus} />
      )}
      <div className="app-container">
        {showSidebar && (
          <Sidebar
            isMobile={isMobile}
          />
        )}
        <main className="main-content">
          <Sentry.ErrorBoundary fallback={<div className="p-8 text-center bg-white rounded-lg shadow"><h2 className="text-xl font-bold text-red-600">Something went wrong</h2><p className="mt-2 text-gray-600">An unexpected error occurred. Please refresh the page.</p></div>}>
            <Suspense fallback={<div className="page flex min-h-screen items-center justify-center"><Loader message="Loading..." /></div>}>
            <Routes>
              <Route 
                path="/" 
                element={<Landing />} 
              />
              <Route 
                path="/login" 
                element={isAuthenticated ? <Navigate to={getSafeInternalRedirect(searchParams.get('redirect'))} replace /> : <Login />} 
              />
              <Route 
                path="/dashboard" 
                element={
                  <ProtectedRoute>
                    <Dashboard />
                  </ProtectedRoute>
                } 
              />
              <Route 
                path="/profile" 
                element={
                  <ProtectedRoute>
                    <Profile />
                  </ProtectedRoute>
                } 
              />
              <Route 
                path="/projects" 
                element={
                  <ProtectedRoute>
                    <Projects />
                  </ProtectedRoute>
                } 
              />
              <Route 
                path="/projects/:id" 
                element={
                  <ProtectedRoute>
                    <ProjectDetail />
                  </ProtectedRoute>
                } 
              />
              <Route 
                path="/recommendations" 
                element={
                  <ProtectedRoute>
                    <Recommendations />
                  </ProtectedRoute>
                } 
              />
              <Route 
                path="/bookmarks" 
                element={
                  <ProtectedRoute>
                    <Bookmarks />
                  </ProtectedRoute>
                } 
              />
              <Route
                path="/ask"
                element={
                  <ProtectedRoute>
                    <Ask />
                  </ProtectedRoute>
                }
              />
              <Route 
                path="/save-content" 
                element={
                  <ProtectedRoute>
                    <SaveContent />
                  </ProtectedRoute>
                } 
              />
              <Route 
                path="/share" 
                element={<ShareHandler />} 
              />
              <Route 
                path="/extension/download" 
                element={<ExtensionDownload />} 
              />
              <Route 
                path="/oauth/callback" 
                element={<OAuthCallback />} 
              />
              <Route path="/reset-password" element={<ResetPassword />} />
              <Route path="/privacy" element={<Privacy />} />
              <Route path="/terms" element={<Terms />} />

              {/* The extension's "Create an account" link */}
              <Route path="/signup" element={<Navigate to="/login?mode=signup" replace />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </Suspense>
          </Sentry.ErrorBoundary>
        </main>
      </div>
    </div>
  );
}

function App() {
  return (
    <Router>
      <SidebarProvider>
        <AppContent />
      </SidebarProvider>
    </Router>
  );
}

export default App;
