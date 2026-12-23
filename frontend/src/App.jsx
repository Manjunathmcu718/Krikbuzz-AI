import { useEffect, useState } from 'react'
import { Activity, Crosshair, Download, LogOut, MessagesSquare, Radio, Sparkles, WifiOff } from 'lucide-react'
import { api, matchPath, readSaved, save } from './api'
import { useMatchSocket } from './hooks/useMatchSocket'
import { matchView } from './match'
import { Bat, Empty, ErrorBanner, Skeleton, Spinner } from './ui'
import Scoreboard from './Scoreboard'
import Feed, { Scorecard, Summaries } from './Feed'
import Chat from './Chat'
import Predict from './Predict'
import Ask from './Ask'
import Auth from './Auth'

const sessionKey = 'krikbuzz.session'
const tabs = [['Feed', Activity], ['Predict', Crosshair], ['Chat', MessagesSquare], ['Ask AI', Sparkles]]

function Header({ session, onAuth, logout, disabled, expired }) {
  const [install, setInstall] = useState(null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const user = session?.user
  useEffect(() => {
    function offer(e) { e.preventDefault(); setInstall(e) }
    const done = () => setInstall(null)
    window.addEventListener('beforeinstallprompt', offer)
    window.addEventListener('appinstalled', done)
    return () => {
      window.removeEventListener('beforeinstallprompt', offer)
      window.removeEventListener('appinstalled', done)
    }
  }, [])

  async function bowl() {
    setError('')
    setSending(true)
    try {
      await api(matchPath + '/simulate', { body: {}, token: session.token })
    } catch (e) {
      if (e.status === 401) expired()
      else setError(e)
    } finally { setSending(false) }
  }
  return <header>
    <div className="frame topbar">
      <a href="/" className="brand" aria-label="Krikbuzz Live">
        <svg width="46" height="36" viewBox="0 0 48 36" aria-hidden="true">
          <g fill="currentColor">
            <path d="M5 9h13l-3 4H3zM2 16h11l-1 4H0zM6 23h7l2 4H4z"/>
            <circle cx="30" cy="18" r="16"/>
          </g>
          <g transform="rotate(-42 30 18)" stroke="var(--bg)" fill="none">
            <path d="M14 18Q30 10 46 18" strokeWidth="2.6"/>
            <path d="M15 14Q30 6 45 14M14 22Q30 14 46 22" strokeWidth="1.5" strokeDasharray="1.5 1.7"/>
          </g>
        </svg>
        Krikbuzz<span>Live</span>
      </a>
      <div className="account">
        {install && <button className="icon-button install" title="Install app" aria-label="Install app"
          onClick={() => { install.prompt(); setInstall(null) }}><Download size={18}/></button>}
        {user ? <>
          {user.role === 'admin' && <button className="primary bowl" onClick={bowl} disabled={sending || disabled}>
            {sending ? <Spinner/> : <Bat/>} Bowl Next Ball
          </button>}
          <span className="username">{user.name}</span>
          <button className="icon-button" aria-label="Log out" title="Log out" onClick={logout}><LogOut size={18}/></button>
        </> : <>
          <button className="login" onClick={() => onAuth('login')}>Log in</button>
          <button className="primary" onClick={() => onAuth('signup')}>Sign up</button>
        </>}
      </div>
    </div>
    {user?.role === 'admin' && error && <div className="frame"><ErrorBanner error={error} retry={bowl}/></div>}
  </header>
}

function Tabs({ current, select }) {
  function navigate(event) {
    const n = tabs.length
    const next = { ArrowLeft: (current+n-1)%n, ArrowRight: (current+1)%n, Home: 0, End: n-1 }[event.key]
    if (next == null) return
    event.preventDefault()
    select(next)
    event.currentTarget.children[next].focus({ preventScroll: true })
  }
  return <nav className="tabs" role="tablist" aria-label="Match centre" onKeyDown={navigate}>
    {tabs.map(([name, Icon], i) =>
      <button role="tab" key={name} id={'tab-' + i} aria-controls={'panel-' + i}
        aria-selected={current === i} tabIndex={current === i ? 0 : -1} onClick={() => select(i)}>
        <Icon size={19}/>{name}
      </button>)}
  </nav>
}

export default function App() {
  const stream = useMatchSocket()
  const { data, status, error, retry } = stream
  const { match, balls, summaries } = data
  const view = matchView(data)
  const [tab, setTab] = useState(0)
  const [visited, setVisited] = useState([0])
  const [auth, setAuth] = useState(null)
  const [session, setSession] = useState(() => {
    const saved = readSaved(sessionKey)
    return saved?.user?.id && saved.token ? saved : null
  })
  const offline = status === 'Offline'
  function changeSession(next) {
    setSession(next)
    save(sessionKey, next)
    setAuth(null)
  }
  const expired = () => { changeSession(null); setAuth('expired') }
  const account = { session, onAuth: setAuth, expired }
  function select(i) {
    if (!visited.includes(i)) setVisited([...visited, i])
    setTab(i)
    window.scrollTo(0, 0)
  }
  const panels = [
    <Feed balls={balls} view={view} match={match}/>,
    <Predict key={session?.user.id} stream={stream} view={view} {...account}/>,
    <Chat key={session?.user.id} stream={stream} active={tab === 2} {...account}/>,
    <Ask active={tab === 3} offline={offline}/>,
  ]
  return <>
    <Header {...account} logout={() => changeSession(null)} disabled={status !== 'Live'}/>
    <main className="frame">
      <div className="sticky-score">
        {offline && <div className="offline-banner" role="status"><WifiOff size={16}/>
          {match ? 'Offline — showing last saved score' : 'Offline — no saved score yet'}
          <button type="button" onClick={retry} className="inline-action">Retry</button>
        </div>}
        <Scoreboard match={match} view={view} status={status}/>
        <Tabs current={tab} select={select}/>
      </div>
      {!offline && <ErrorBanner error={error} retry={retry}/>}
      <div className={tab !== 1 ? 'columns' : ''}>
        <div className="panels">
          {tabs.map(([name], i) =>
            <div role="tabpanel" key={name} id={'panel-' + i} aria-labelledby={'tab-' + i} hidden={tab !== i} tabIndex={0}>
              {!match ? <section className="panel">
                {offline || error ? <Empty icon={Radio} title="Waiting for match data">Reconnect to load the scorecard.</Empty> :
                  <Skeleton lines={6} label={'Loading ' + name}/>}
              </section> : visited.includes(i) && panels[i]}
            </div>)}
        </div>
        {match && tab !== 1 && <aside className={'stack feed-side ' + (tab ? 'desktop-only' : '')}>
          <Scorecard view={view} match={match}/>
          <Summaries summaries={summaries}/>
        </aside>}
      </div>
    </main>
    {auth && <Auth initial={auth} onClose={() => setAuth(null)} onSuccess={changeSession}/>}
  </>
}
