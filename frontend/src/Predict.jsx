import { useEffect, useState } from 'react'
import { Award, Check, Crosshair, History, Lock, Trophy } from 'lucide-react'
import { api, matchPath } from './api'
import { useResource } from './hooks/useResource'
import { Empty, ErrorBanner, ordinal, SignInPrompt, Skeleton, Spinner } from './ui'

function Leaderboard({ user, stream }) {
  const ranking = useResource(matchPath + '/leaderboard', null, stream.connected)
  const [update, setUpdate] = useState(null)
  useEffect(() => { if (stream.board) setUpdate(stream.board) }, [stream.board])
  useEffect(() => { if (ranking.data) setUpdate(ranking.data) }, [ranking.data])
  const rows = update ?? ranking.data ?? []
  return <section className="panel leaderboard">
    <div className="panel-head"><h2 className="section-title"><Trophy size={20}/>Leaderboard</h2>
      <span className="fine-label">All rounds</span>
    </div>
    <ErrorBanner error={ranking.error} retry={ranking.retry}/>
    {ranking.loading && !update ? <Skeleton label="Loading leaderboard"/> :
      !rows.length ? <Empty title="No rankings yet" icon={Award}>Make the first prediction for this match.</Empty> :
        <table className="ranking-table">
          <thead><tr><th>#</th><th>Fan</th><th>Picks</th><th>Exact</th><th>Pts</th></tr></thead>
          <tbody>{rows.map((row, i) => <tr key={row.user_id} className={row.user_id === user?.id ? 'personal' : ''}>
            <td>{i+1}</td><th scope="row">{row.name}{row.user_id === user?.id && ' (you)'}</th>
            <td>{row.predictions_count}</td><td>{row.exact_hits}</td><td>{row.points}</td>
          </tr>)}</tbody>
        </table>}
  </section>
}

function Points({ pick, stale }) {
  if (!pick.scored) return <span className="locked"><Lock size={12}/>{stale ? 'Unscored' : 'Locked'}</span>
  return <span className={'points ' + (pick.points ? 'won' : '')}>
    +{pick.points} {pick.points === 10 ? 'Exact' : pick.points === 3 ? 'Adjacent' : 'Miss'}
  </span>
}

function label(innings, over) {
  return ordinal(innings) + ' innings · Over ' + (over + 1)
}

export default function Predict({ stream, view, session, onAuth, expired }) {
  const match = stream.data.match
  const { next_predictable_over: over, next_predictable_innings: innings } = match
  const token = session?.token
  const refreshKey = [stream.connected, stream.scored?.cycle_id, stream.scored?.innings,
    stream.scored?.over, match.cycle_id, view.innings].join('-')
  const history = useResource(token ? matchPath + '/predictions/me' : null, token, refreshKey)
  const [posted, setPosted] = useState(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [failedBucket, setFailedBucket] = useState(null)
  const picks = [...(history.data?.predictions ?? [])]
  if (posted && !picks.some(p => p.id === posted.id)) picks.push(posted)
  picks.sort((a,b) => b.id - a.id)
  const saved = picks.find(p => p.cycle_id === match.cycle_id && p.innings === innings && p.over === over)
  const closed = over == null || innings == null || view.result
  const updating = match.scoreboard.cycle_id !== match.cycle_id ||
    (innings === view.innings && view.last && view.last.over_num >= over)
  const unavailable = stream.status !== 'Live' || closed || updating || saved || pending || history.loading
  useEffect(() => { setError(''); setFailedBucket(null) }, [over, innings, match.cycle_id])
  useEffect(() => { if (history.error?.status === 401) expired() }, [history.error])

  async function choose(bucket) {
    if (!token) return onAuth('login')
    setPending(true)
    setError('')
    setFailedBucket(null)
    try {
      const result = await api(matchPath + '/predictions', { token, body: { innings, over, bucket } })
      setPosted(result)
    } catch (e) {
      if (e.status === 401) expired()
      else if (e.status === 409) history.retry()
      else setFailedBucket(bucket)
      setError(e)
    } finally { setPending(false) }
  }

  return <div className="columns">
    <div className="stack">
      <section className="panel predict">
        <div className="panel-head">
          <h2 className="section-title"><Crosshair size={20}/>Predict the over</h2>
          {saved && <span className="locked"><Lock size={13}/>Pick locked</span>}
          {pending && <Spinner/>}
        </div>
        <div className="panel-body">
          <span className="fine-label">{closed ? 'Predictions locked' : updating ? 'Updating over…' : label(innings, over)}</span>
          <h3>{closed ? 'All overs have started' : 'How many runs in this over?'}</h3>
          <p className="muted">{closed ? 'Picks reopen when the next match starts.' : 'Extras count. Your pick locks as soon as you submit it.'}</p>
          <div className="buckets">{['0-5', '6-10', '11+'].map(bucket =>
            <button key={bucket} onClick={() => choose(bucket)} disabled={!!unavailable}
              className={bucket === saved?.bucket ? 'picked' : ''}>
              {bucket === saved?.bucket && <Check size={16}/>}{bucket}<span>runs</span>
            </button>)}
          </div>
          {saved && <p className="success" role="status">Your pick is in for {label(innings, over)}.</p>}
          <ErrorBanner error={error} retry={failedBucket && !unavailable ? () => choose(failedBucket) : null}/>
          <p className="muted text-xs"><b>+10</b> exact · <b>+3</b> adjacent · <b>+0</b> miss</p>
          {!token && <SignInPrompt onAuth={onAuth}>to make a prediction.</SignInPrompt>}
        </div>
      </section>
      {token && <section className="panel">
        <div className="panel-head"><h2 className="section-title"><History size={19}/>Your picks</h2></div>
        <ErrorBanner error={history.error} retry={history.retry}/>
        {history.loading ? <Skeleton/> : !picks.length ? <Empty icon={Crosshair} title="No picks yet"/> :
          <ol className="picks" aria-live="polite">{picks.map(p =>
            <li key={p.id}>
              <div><strong>{label(p.innings,p.over)}</strong><small>Round {p.cycle_id} · {p.bucket} runs</small></div>
              <Points pick={p} stale={p.cycle_id !== match.cycle_id || p.innings < view.innings || !!view.result}/>
            </li>
          )}</ol>}
      </section>}
    </div>
    <Leaderboard user={session?.user} stream={stream}/>
  </div>
}
