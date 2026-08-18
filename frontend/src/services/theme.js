const THEME_KEY = 'dq_theme'

// 'system' means no explicit preference: follow the OS via prefers-color-scheme.
export function getTheme() {
  return localStorage.getItem(THEME_KEY) || 'system'
}

export function setTheme(theme) {
  if (theme === 'system') {
    localStorage.removeItem(THEME_KEY)
    document.documentElement.removeAttribute('data-theme')
  } else {
    localStorage.setItem(THEME_KEY, theme)
    document.documentElement.setAttribute('data-theme', theme)
  }
}

export function applyStoredTheme() {
  const theme = localStorage.getItem(THEME_KEY)
  if (theme) document.documentElement.setAttribute('data-theme', theme)
}
