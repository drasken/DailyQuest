const TOKEN_KEY = 'dq_device_token'

// crypto.randomUUID() is only exposed in secure contexts (HTTPS or localhost).
// Testing over plain HTTP on a LAN IP (e.g. from a phone) is an insecure
// context, so it's undefined there — fall back to crypto.getRandomValues()
// (not similarly restricted), and finally to Math.random() as a last resort.
function generateUUID() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
      const r = crypto.getRandomValues(new Uint8Array(1))[0] & 15
      const v = c === 'x' ? r : (r & 0x3) | 0x8
      return v.toString(16)
    })
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16)
  })
}

function getDeviceToken() {
  let token = localStorage.getItem(TOKEN_KEY)
  if (!token) {
    token = generateUUID()
    localStorage.setItem(TOKEN_KEY, token)
  }
  return token
}

async function request(method, path, body) {
  const response = await fetch(`/api${path}`, {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-Device-Token': getDeviceToken(),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })

  if (!response.ok) {
    const detail = await response.json().catch(() => ({}))
    throw new Error(detail.detail || `Request failed: ${response.status}`)
  }

  if (response.status === 204) return null
  const text = await response.text()
  return text ? JSON.parse(text) : null
}

export const api = {
  getActiveMainQuest: () => request('GET', '/main-quests/active'),
  createMainQuest: (payload) => request('POST', '/main-quests', payload),
  updateTask: (taskId, payload) => request('PATCH', `/tasks/${taskId}`, payload),
  updateDailyQuest: (dailyQuestId, payload) => request('PATCH', `/daily-quests/${dailyQuestId}`, payload),
  closeDailyQuest: (dailyQuestId) => request('POST', `/daily-quests/${dailyQuestId}/close`),
  getLog: () => request('GET', '/log'),
}
