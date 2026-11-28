import { useSyncExternalStore } from 'react'
import { Moon, Sun } from 'lucide-react'
import { Icon } from './icons'

type Theme = 'light' | 'dark'

const listeners = new Set<() => void>()

function read(): Theme {
  return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light'
}

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

let fadeTimer: number | undefined

export function toggleTheme() {
  const next: Theme = read() === 'dark' ? 'light' : 'dark'
  const root = document.documentElement
  // Fade colours only while switching; the class is removed afterwards so hover timings stay normal.
  root.classList.add('theme-fade')
  window.clearTimeout(fadeTimer)
  fadeTimer = window.setTimeout(() => root.classList.remove('theme-fade'), 450)
  root.setAttribute('data-theme', next)
  try {
    sessionStorage.setItem('theme', next)
  } catch {
    /* storage unavailable: the choice just lasts until reload */
  }
  listeners.forEach((fn) => fn())
}

export function ThemeToggle() {
  const theme = useSyncExternalStore(subscribe, read)
  const label = theme === 'dark' ? 'Light mode' : 'Dark mode'
  return (
    <button type="button" className="icon-btn" aria-label={label} data-tip={label} onClick={toggleTheme}>
      <Icon as={theme === 'dark' ? Sun : Moon} />
    </button>
  )
}
