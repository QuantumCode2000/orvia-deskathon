import { createRoot } from 'react-dom/client'
import { IconContext } from '@phosphor-icons/react'
import './styles.css'
import App from './App'
import './typography.css'

createRoot(document.getElementById('root')!).render(
  <IconContext.Provider value={{ 'aria-hidden': true, focusable: false, size: 24 }}>
    <App />
  </IconContext.Provider>,
)
