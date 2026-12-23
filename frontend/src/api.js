export const matchId = 'demo'
export const matchPath = '/api/matches/' + matchId

export function readSaved(key) {
  try { return JSON.parse(localStorage.getItem(key)) } catch { return null }
}

export function save(key, value) {
  try {
    if (value == null) localStorage.removeItem(key)
    else localStorage.setItem(key, JSON.stringify(value))
  } catch { /* Private browsing or storage quota. The live app still works. */ }
}

export async function api(path, { body, token, signal } = {}) {
  const headers = {}
  if (token) headers.Authorization = 'Bearer ' + token
  if (body) headers['Content-Type'] = 'application/json'
  const controller = new AbortController()
  const cancel = () => controller.abort()
  const timer = setTimeout(cancel, body ? 18000 : 9000)
  signal?.addEventListener('abort', cancel)
  try {
    const response = await fetch(path, {
      headers, method: body ? 'POST' : 'GET', cache: 'no-store',
      body: body && JSON.stringify(body), signal: controller.signal,
    })
    const data = await response.json().catch(() => null)
    if (!response.ok) {
      const detail = data?.detail
      const message = typeof detail === 'string' ? detail : detail?.[0]?.msg
      throw Object.assign(new Error(message || 'Request failed. Please try again.'), {
        status: response.status, reason: data?.reason,
        retryAfter: Number(response.headers.get('Retry-After')),
      })
    }
    if (data == null) throw new Error('No data returned.')
    return data
  } catch (error) {
    if (error.status) throw error
    throw Object.assign(new Error('Could not reach the match server.'), { network: true })
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', cancel)
  }
}
