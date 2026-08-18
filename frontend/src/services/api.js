const TOKEN_KEY = 'dq_device_token'

function getDeviceToken() {
  let token = localStorage.getItem(TOKEN_KEY)
  if (!token) {
    token = crypto.randomUUID()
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
