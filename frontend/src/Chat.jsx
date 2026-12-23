import { useEffect, useRef, useState } from 'react'
import { Clock3, MessageCircle, MessagesSquare, SendHorizontal, ShieldCheck } from 'lucide-react'
import { api, matchPath } from './api'
import { useResource } from './hooks/useResource'
import { mergeRows } from './match'
import { Empty, ErrorBanner, SignInPrompt, Skeleton, Spinner } from './ui'

const clock = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' })

export default function Chat({ stream, session, onAuth, expired, active }) {
  const history = useResource(matchPath + '/chat?limit=50', null, stream.connected)
  const [draft, setDraft] = useState('')
  const [sent, setSent] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [cooldown, setCooldown] = useState(0)
  const [remaining, setRemaining] = useState(0)
  const list = useRef(null)
  const follow = useRef(true)
  const messages = mergeRows(history.data?.messages ?? [], [...sent, ...stream.messages], 'id').slice(-100)
  const latest = messages.at(-1)?.id
  const disabled = busy || remaining > 0 || !draft.trim() || stream.status === 'Offline'

  useEffect(() => {
    if (active && follow.current) list.current.scrollTop = list.current.scrollHeight
  }, [active, latest, messages.length])
  useEffect(() => {
    if (!cooldown) return
    const timer = setInterval(() => {
      const seconds = Math.max(0, Math.ceil((cooldown - Date.now()) / 1000))
      setRemaining(seconds)
      if (!seconds) clearInterval(timer)
    }, 250)
    return () => clearInterval(timer)
  }, [cooldown])

  async function send() {
    if (disabled) return
    setBusy(true)
    setError(null)
    try {
      const message = await api(matchPath + '/chat', { body: { text: draft.trim() }, token: session.token })
      follow.current = true
      setSent(items => [...items, message].slice(-100))
      setDraft('')
    } catch (e) {
      if (e.status === 401) expired()
      else if (e.status === 429) {
        const seconds = e.retryAfter || 10
        setRemaining(seconds)
        setCooldown(Date.now() + seconds * 1000)
      } else setError(e)
    } finally { setBusy(false) }
  }

  return <section className="panel chat">
    <div className="panel-head">
      <h2 className="section-title"><MessagesSquare size={20}/>Fan chat</h2>
      <span className="fine-label"><ShieldCheck size={15}/>Moderated</span>
    </div>
    <ErrorBanner error={history.error} retry={history.retry}/>
    <div className="conversation" role="log" aria-label="Fan messages" ref={list}
      onScroll={({currentTarget: el}) => { follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60 }}>
      {history.loading && !messages.length ? <Skeleton label="Loading messages"/> :
        !messages.length && <Empty icon={MessageCircle} title="Start the conversation">Be the first to share your take on this match.</Empty>}
      {messages.map(m => <article key={m.id} className={'chat-item ' + (m.user_id === session?.user.id ? 'mine' : '')}>
        <div className="avatar" aria-hidden="true">{Array.from(m.user_name)[0]?.toUpperCase()}</div>
        <div><div className="chat-meta"><b>{m.user_name}</b>
          <time dateTime={m.created_at}>{clock.format(new Date(m.created_at))}</time></div>
          <p>{m.text}</p></div>
      </article>)}
    </div>
    {!session ? <SignInPrompt onAuth={onAuth}>to join the chat.</SignInPrompt> :
      <form className="composer" onSubmit={e => { e.preventDefault(); send() }}>
        {remaining > 0 && <div className="cooldown" role="status"><Clock3 size={16}/> Rate limit reached. Try again in {remaining}s.</div>}
        <ErrorBanner error={error?.reason ? error.message + ' · ' + error.reason : error}
          retry={error && !disabled && error.status !== 422 ? send : null}/>
        <div className="input-row">
          <input aria-label="Chat message" value={draft} maxLength={300} readOnly={busy}
            onChange={e => { setDraft(e.target.value); setError(null) }} placeholder="Share your thoughts…"/>
          <button aria-label="Send message" className="primary" disabled={disabled}>{busy ? <Spinner/> : <SendHorizontal size={18}/>}</button>
        </div>
        <div className="input-meta"><span>Keep it friendly.</span><span>{draft.length}/300</span></div>
      </form>}
  </section>
}
