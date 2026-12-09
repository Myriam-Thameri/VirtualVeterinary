const rawApiUrl = (import.meta.env.VITE_API_URL || '').trim().replace(/\/+$/, '')
const parsedTimeout = Number(import.meta.env.VITE_API_TIMEOUT_MS)

export const API_URL = rawApiUrl
export const FORCE_DEMO = import.meta.env.VITE_USE_DEMO === 'true'
export const API_TIMEOUT_MS =
  Number.isFinite(parsedTimeout) && parsedTimeout >= 5_000 ? parsedTimeout : 90_000

export const ENDPOINTS = {
  chat: `${API_URL}/chat`,
  health: `${API_URL}/health`,
}

export function isDemoMode() {
  return FORCE_DEMO || !API_URL
}
