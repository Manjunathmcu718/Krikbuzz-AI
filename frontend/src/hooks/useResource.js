import { useEffect, useState } from 'react'
import { api } from '../api'

// Abort obsolete reads when switching users, tabs or connection generations.
export function useResource(path, token, generation) {
  const [response, setResponse] = useState(null)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    const { signal } = controller
    api(path, { token, signal })
      .then(data => { if (!signal.aborted) setResponse({ path, token, data }) })
      .catch(error => { if (!signal.aborted) setResponse({ path, token, error }) })
    return () => controller.abort()
  }, [path, token, generation, revision])
  const current = response?.path === path && response?.token === token ? response : null
  return {
    data: current?.data, error: current?.error, loading: !!path && !current,
    retry: () => { setResponse(null); setRevision(n => n + 1) },
  }
}
