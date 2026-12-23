import { useEffect, useRef, useState } from 'react'
import { api, matchId, matchPath, readSaved, save } from '../api'
import { hydrate, mergeRows, reduceMatch, snapshot } from '../match'

const key = 'krikbuzz.snapshot.v1.' + matchId
const empty = { match: null, balls: [], summaries: [] }

function socketURL(since) {
  const { protocol, host } = window.location
  const base = import.meta.env.VITE_WS_URL || (protocol === 'https:' ? 'wss://' : 'ws://') + host + '/ws'
  const url = new URL(base)
  url.searchParams.set('matchId', matchId)
  url.searchParams.set('since', since)
  return url
}

export function useMatchSocket() {
  const [data, setData] = useState(() => {
    const saved = readSaved(key)
    return saved?.match?.id === matchId && saved.match.scoreboard &&
      Array.isArray(saved.balls) && Array.isArray(saved.summaries) ? saved : empty
  })
  const state = useRef(data)
  const lastSeq = useRef(data.balls.at(-1)?.seq ?? (data.match?.first_seq ?? 1) - 1)
  const [status, setStatus] = useState(navigator.onLine ? 'Connecting' : 'Offline')
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [connected, setConnected] = useState(0)
  const [messages, setMessages] = useState([])
  const [board, setBoard] = useState(null)
  const [scored, setScored] = useState(null)
  const retry = () => setRevision(n => n + 1)

  useEffect(() => {
    let stopped = false, socket, timer, metadataTimer, watchdog, attempts = 0, request = 0
    const controller = new AbortController()
    const get = path => api(path, { signal: controller.signal })
    const commit = next => {
      if (stopped || state.current === next) return
      state.current = next
      setData(next)
      lastSeq.current = next.balls.at(-1)?.seq ?? (next.match.first_seq ?? 1) - 1
      save(key, snapshot(next))
    }

    async function loadMatch() {
      const matches = await get('/api/matches')
      const match = matches.find(m => m.id === matchId)
      if (!match) throw new Error('The demo match is unavailable.')
      return match
    }

    // Replayed balls can cross many over boundaries in one burst. Coalesce
    // prediction-window reads without cancelling a full summary/history sync.
    function updateWindow() {
      clearTimeout(metadataTimer)
      metadataTimer = setTimeout(async () => {
        try {
          const match = await loadMatch()
          const previous = state.current.match
          if (previous.cycle_id === match.cycle_id &&
              match.scoreboard.last_seq >= previous.scoreboard.last_seq) {
            commit({ ...state.current, match })
          }
        } catch (e) { if (!stopped) setError(e.message) }
      }, 100)
    }

    async function refresh() {
      const id = ++request
      const match = await loadMatch()
      if (stopped || id !== request) return
      const since = Math.max(0, (match.first_seq ?? 1) - 1)
      const [history, summaries] = await Promise.all([
        get(matchPath + '/balls?since=' + since), get(matchPath + '/summaries'),
      ])
      if (stopped || id !== request) return
      const next = hydrate(state.current, match, history.balls, summaries.summaries)
      commit(next)
      if (lastSeq.current > next.match.scoreboard.last_seq) updateWindow()
      setError('')
    }

    function receive(event) {
      if (event.matchId && event.matchId !== matchId) return
      const previous = state.current
      const last = previous.balls.at(-1)
      switch (event.type) {
        case 'chat':
          setMessages(items => mergeRows(items, [event.message], 'id').slice(-100))
          return
        case 'leaderboard':
          setBoard(event.leaderboard)
          return
        case 'over_scored':
          if (event.cycle_id === previous.match?.cycle_id) setScored(event)
          return
        case 'match_reset':
          if (event.cycle_id <= previous.match.cycle_id) return
          setScored(null)
          break
        case 'ball':
          if (event.seq <= lastSeq.current || event.cycle_id < previous.match.cycle_id) return
          if (event.seq > lastSeq.current + 1) {
            // Recover a gap using the last contiguous cursor.
            socket.close()
            return
          }
          break
        case 'commentary':
        case 'innings_summary':
          break
        default: return
      }
      const next = reduceMatch(previous, event)
      commit(next)
      if (next !== previous && event.type === 'ball' &&
          (last?.over_num !== event.over_num || last?.innings !== event.innings ||
           last?.cycle_id !== event.cycle_id || event.is_wicket)) {
        updateWindow()
      }
    }

    function reconnect(offline = false) {
      if (stopped) return
      clearTimeout(timer)
      setStatus(offline || !navigator.onLine ? 'Offline' : 'Reconnecting')
      if (!navigator.onLine) return
      const delay = Math.min(15000, 600 * 2 ** attempts++) + Math.random() * 450
      timer = setTimeout(connect, delay)
    }

    async function connect() {
      if (stopped || !navigator.onLine) return
      const hadSnapshot = !!state.current.match
      try {
        if (!hadSnapshot) await refresh()
        else await get('/api/health')
        if (stopped || !navigator.onLine || socket?.readyState < 2) return
        const ws = new WebSocket(socketURL(lastSeq.current))
        socket = ws
        // The demo bowls at least once every three seconds. Detect silent
        // connection losses even when the browser still reports "online".
        function expectTraffic() {
          clearTimeout(watchdog)
          watchdog = setTimeout(() => ws.close(), 15000)
        }
        expectTraffic()
        ws.onopen = () => {
          if (stopped || ws !== socket) return
          setStatus('Live')
          setError('')
          setConnected(n => n + 1)
          if (hadSnapshot) refresh().catch(e => { if (!stopped) setError(e.message) })
        }
        ws.onmessage = ({ data }) => {
          if (stopped || socket !== ws) return
          attempts = 0
          expectTraffic()
          try { receive(JSON.parse(data)) } catch { ws.close() }
        }
        ws.onerror = () => ws.close()
        ws.onclose = () => {
          if (socket !== ws) return
          clearTimeout(watchdog)
          reconnect()
        }
      } catch (e) {
        if (stopped) return
        setError(e.message)
        reconnect(e.network)
      }
    }
    function offline() {
      clearTimeout(timer)
      setStatus('Offline')
      socket?.close()
    }
    function online() {
      clearTimeout(timer)
      setStatus('Reconnecting')
      connect()
    }
    window.addEventListener('offline', offline)
    window.addEventListener('online', online)
    connect()
    return () => {
      stopped = true
      controller.abort()
      clearTimeout(timer)
      clearTimeout(metadataTimer)
      clearTimeout(watchdog)
      socket?.close()
      window.removeEventListener('offline', offline)
      window.removeEventListener('online', online)
    }
  }, [revision])

  return { data, status, error, retry, connected, messages, board, scored }
}
