import { useEffect, useRef, useState } from 'react'
import { ArrowUp, AudioLines, Mic, Sparkles } from 'lucide-react'
import { api, matchPath } from './api'
import { Empty, ErrorBanner, Skeleton } from './ui'

const suggestions = ['Who is the top scorer?', 'Best bowler so far?', 'What is the current run rate?']
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition

export default function Ask({ active, offline }) {
  const [draft, setDraft] = useState('')
  const [questions, setQuestions] = useState([])
  const [asking, setAsking] = useState('')
  const [error, setError] = useState(null)
  const [listening, setListening] = useState(false)
  const speech = useRef(null)
  const input = useRef(null)
  const list = useRef(null)
  const disabled = !!asking || offline

  useEffect(() => {
    if (active) list.current.scrollTop = list.current.scrollHeight
  }, [questions, asking, active])
  useEffect(() => () => {
    const current = speech.current
    speech.current = null
    current?.abort()
    setListening(false)
  }, [active, offline])

  function listen() {
    if (speech.current) return speech.current.stop()
    setError(null)
    try {
      const mic = new Recognition()
      speech.current = mic
      mic.lang = 'en-IN'
      mic.onresult = event => {
        if (speech.current !== mic) return
        setDraft(event.results[0][0].transcript.trim().slice(0, 300))
        input.current.focus()
      }
      mic.onerror = event => {
        if (speech.current !== mic) return
        const denied = ['not-allowed', 'service-not-allowed'].includes(event.error)
        setError({ voice: true, message: denied ? 'Allow microphone access in your browser or type your question.' :
          'Could not hear your question. Try again or type it below.' })
      }
      mic.onend = () => {
        if (speech.current !== mic) return
        speech.current = null
        setListening(false)
      }
      setListening(true)
      mic.start()
    } catch {
      speech.current = null
      setListening(false)
      setError({ voice: true, message: 'Voice is unavailable. You can type your question.' })
    }
  }

  async function ask(value) {
    const question = value.trim()
    if (disabled || listening || !question) return
    setError(null)
    setAsking(question)
    setDraft('')
    try {
      const { answer } = await api(matchPath + '/ask', { body: { question } })
      setQuestions(all => [...all, { question, answer }])
    } catch (e) {
      setDraft(question)
      setError(e)
    } finally { setAsking('') }
  }

  return <section className="panel ask">
    <div className="panel-head">
      <h2 className="section-title"><Sparkles size={20}/>Ask AI</h2>
      <span className="fine-label">Live match data</span>
    </div>
    <div className="conversation" role="log" aria-label="Match questions and answers" ref={list}>
      {!questions.length && !asking && <Empty icon={Sparkles} title="What do you want to know?">
        Get answers based on this match’s scorecard.
      </Empty>}
      {questions.map(({question, answer}, index) => <div key={index} className="exchange">
        <p className="question">{question}</p>
        <p className="answer"><Sparkles size={16}/>{answer}</p>
      </div>)}
      {asking && <div className="exchange"><p className="question">{asking}</p><Skeleton label="Finding the answer" lines={2}/></div>}
    </div>
    <div className="suggestions">{suggestions.map(q =>
      <button key={q} onClick={() => ask(q)} disabled={disabled || listening}>{q}</button>)}</div>
    <form className="composer" onSubmit={e => { e.preventDefault(); ask(draft) }}>
      <ErrorBanner error={error} retry={disabled ? null : error?.voice ? listen : () => ask(draft)}/>
      {listening && <p className="success" role="status">Listening…</p>}
      <div className="input-row">
        <input aria-label="Ask about the match" ref={input} placeholder="Ask about the match…" value={draft} maxLength={300}
          readOnly={!!asking} onChange={e => { setDraft(e.target.value); setError(null) }}/>
        {Recognition && <button type="button" className={'icon-button mic ' + (listening ? 'listening' : '')}
          aria-label="Voice Ask" title="Voice Ask" disabled={disabled} onClick={listen} aria-pressed={listening}>
          {listening ? <AudioLines size={20}/> : <Mic size={20}/>}
        </button>}
        <button className="primary" aria-label="Submit question" disabled={!draft.trim() || listening || disabled}>
          <ArrowUp size={21}/>
        </button>
      </div>
    </form>
  </section>
}
