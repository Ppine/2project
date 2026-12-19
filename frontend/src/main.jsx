import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './clay.css'
import App from './App.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
