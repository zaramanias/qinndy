import { AuthDemo } from './components/auth/AuthDemo'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/tokens.css'
import './styles/globals.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {new URLSearchParams(window.location.search).has('auth-demo') ? <AuthDemo /> : <App />}
  </StrictMode>,
)
