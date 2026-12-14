import React from 'react'
import ReactDOM from 'react-dom/client'
import SessionApp from './components/SessionApp.jsx'
import ErrorBoundary from './components/ErrorBoundary.jsx'
import './styles.css'

ReactDOM.createRoot(document.getElementById('root')).render(
  <ErrorBoundary>
    <SessionApp />
  </ErrorBoundary>
)
