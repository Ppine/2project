import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './clay.css'
import App from './App.jsx'
import VersionTag from './VersionTag.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
    <VersionTag />
  </StrictMode>,
)
