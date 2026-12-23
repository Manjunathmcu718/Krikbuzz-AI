import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Eye, EyeOff, X } from 'lucide-react'
import { api } from './api'
import { ErrorBanner, Spinner } from './ui'

export default function Auth({ initial, onClose, onSuccess }) {
  const dialog = useRef(null)
  const [signup, setSignup] = useState(initial === 'signup')
  const [error, setError] = useState(initial === 'expired' ? 'Your session expired. Log in again to continue.' : '')
  const [loading, setLoading] = useState(false)
  const [reveal, setReveal] = useState(false)

  useEffect(() => {
    const modal = dialog.current
    modal.showModal()
    return () => modal.close()
  }, [])

  async function submit(e) {
    e.preventDefault()
    const body = Object.fromEntries(new FormData(e.currentTarget))
    setLoading(true)
    setError('')
    try {
      onSuccess(await api('/api/auth/' + (signup ? 'signup' : 'login'), { body }))
    } catch (err) { setError(err) }
    finally { setLoading(false) }
  }
  return <dialog ref={dialog} aria-labelledby="auth-title" className="auth" onCancel={onClose}
    onClick={e => { if (e.target === dialog.current) onClose() }}>
    <form onSubmit={submit}>
      <button type="button" className="icon-button close" aria-label="Close" onClick={onClose}><X size={20}/></button>
      <img src="/icon.svg" width="50" height="50" alt=""/>
      <h2 id="auth-title">{signup ? 'Join Krikbuzz Live' : 'Welcome back'}</h2>
      <p className="muted">{signup ? 'Create an account to chat and predict.' : 'Log in to chat and make your picks.'}</p>
      {signup && <label>Name<input name="name" required autoComplete="name" maxLength="100" placeholder="Your name" /></label>}
      <label>Email<input name="email" type="email" autoComplete="email" required placeholder="you@example.com"/></label>
      <label>Password
        <span className="password">
          <input name="password" type={reveal ? 'text' : 'password'} autoComplete={signup ? 'new-password' : 'current-password'}
            placeholder="Your password" maxLength="1024" required/>
          <button className="icon-button" type="button" onClick={() => setReveal(!reveal)} aria-label={reveal ? 'Hide password' : 'Show password'}>
            {reveal ? <EyeOff size={18}/> : <Eye size={18}/>}
          </button>
        </span>
      </label>
      <ErrorBanner error={error}/>
      <button className="primary w-full" disabled={loading}>
        {signup ? 'Sign up' : 'Log in'} {loading ? <Spinner/> : <ArrowRight size={17}/>}
      </button>
      <p className="text-center muted">{signup ? 'Already a fan?' : 'New here?'}{' '}
        <button type="button" className="accent-link" disabled={loading}
          onClick={() => { setSignup(!signup); setError(''); setReveal(false) }}>
          {signup ? 'Log in' : 'Sign up'}
        </button>
      </p>
    </form>
  </dialog>
}
