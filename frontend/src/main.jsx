import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import './index.css'
import { AuthProvider } from './contexts/AuthContext'
import { ToastProvider } from './contexts/ToastContext'
import ErrorBoundary from './components/ErrorBoundary.jsx'
import UpdateNotice from './components/UpdateNotice.jsx'
import * as Sentry from "@sentry/react";
import { Analytics } from '@vercel/analytics/react'
import { pageOnly } from './utils/analytics'

// Initialize Sentry before any other application code
if (import.meta.env.VITE_SENTRY_DSN) {
  Sentry.init({
    dsn: import.meta.env.VITE_SENTRY_DSN,
    environment: import.meta.env.VITE_ENVIRONMENT || "production",
    integrations: [
      Sentry.browserTracingIntegration(),
      Sentry.replayIntegration({
        maskAllText: true,
        blockAllMedia: true,
      }),
    ],
    tracesSampleRate: 0.1,
    replaysSessionSampleRate: 0.01,
    replaysOnErrorSampleRate: 0.5,
    
    beforeSend(event) {
      // Privacy: Filter sensitive headers
      if (event.request?.headers?.Authorization) {
        event.request.headers.Authorization = '[Filtered]';
      }
      return event;
    },
  });
}

// PWA Service Worker Registration
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    // Check if service worker file exists before registering
    fetch('/sw.js')
      .then(response => {
        if (response.ok) {
          return navigator.serviceWorker.register('/sw.js');
        } else {
          throw new Error('Service worker file not found');
        }
      })
      .then((registration) => {
        registration.addEventListener('updatefound', () => {
          const newWorker = registration.installing;
          newWorker.addEventListener('statechange', () => {
            if (newWorker.state === 'installed' && navigator.serviceWorker.controller) {
              // Not reloaded from here: that threw away whatever the user was typing.
              window.dispatchEvent(new Event('fuzeUpdateReady'));
            }
          });
        });
        
        // Check for updates on interval (every 60 seconds)
        setInterval(() => {
          registration.update();
        }, 60000);
      })
      .catch((error) => {
        // Don't show error for missing service worker - it's optional
        if (error.message !== 'Service worker file not found') {
          console.warn('Service Worker not available:', error.message);
        }
      });
  });
}

// A page still running the previous version asks for code files the new one no longer has. Reload to get the
// new version, but not over and over when the file is unreachable for another reason.
window.addEventListener('vite:preloadError', () => {
  const lastReload = Number(sessionStorage.getItem('fuze_chunk_reload_at'));
  if (Date.now() - lastReload < 60000) return;
  sessionStorage.setItem('fuze_chunk_reload_at', String(Date.now()));
  window.location.reload();
});

// PWA Install Prompt
// eslint-disable-next-line no-unused-vars
let deferredPrompt;
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredPrompt = e;
});

// Handle PWA installation
window.addEventListener('appinstalled', () => {
  deferredPrompt = null;
});

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ErrorBoundary>
      <ToastProvider>
        <UpdateNotice />
        <AuthProvider>
          <App />
        </AuthProvider>
      </ToastProvider>
    </ErrorBoundary>
    {import.meta.env.PROD && <Analytics beforeSend={pageOnly} />}
  </React.StrictMode>,
)
