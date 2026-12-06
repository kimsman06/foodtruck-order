import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { loadConfig } from './config'
import './index.css'

// config.json을 먼저 읽어야 api·auth·ws가 모드(실제/모의)를 안다.
loadConfig().then(() => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
})
