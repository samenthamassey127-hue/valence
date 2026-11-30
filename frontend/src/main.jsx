import { Component, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'

class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { hasError: false, message: '' }
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message || 'Unexpected error' }
  }
  render() {
    if (this.state.hasError) {
      return (
        <div style={{ padding: 40, color: '#F4EDE0', background: '#14213D', minHeight: '100vh', fontFamily: 'sans-serif' }}>
          <h2>VALENCE recovered from a display error</h2>
          <p style={{ opacity: 0.8 }}>{this.state.message}</p>
          <button
            onClick={() => window.location.reload()}
            style={{ marginTop: 16, padding: '10px 20px', borderRadius: 999, border: 'none', background: '#E09F3E', color: '#0D162B', fontWeight: 600, cursor: 'pointer' }}
          >
            Reload App
          </button>
        </div>
      )
    }
    return this.props.children
  }
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </StrictMode>,
)
