import { LoaderCircle, RotateCcw, CircleAlert } from 'lucide-react'

export function ErrorBanner({ error, retry }) {
  if (!error) return null
  return <div className="error-banner" role="alert">
    <CircleAlert size={17} />
    <span className="flex-1">{error.message || error}</span>
    {retry && <button className="inline-action" onClick={retry} type="button">
      <RotateCcw size={14} /> Retry
    </button>}
  </div>
}

export function Skeleton({ lines = 3, label = 'Loading' }) {
  return <div className="skeleton" role="status">
    <span className="sr-only">{label}</span>
    {Array.from({ length: lines }, (_, i) => <span key={i} />)}
  </div>
}

export function Spinner() {
  return <LoaderCircle size={17} className="animate-spin" aria-label="Loading" />
}

export function Empty({ icon: Icon, title, children }) {
  return <div className="empty">
    <Icon size={26} strokeWidth={1.7} />
    <strong>{title}</strong>
    {children && <p>{children}</p>}
  </div>
}

export function SignInPrompt({ onAuth, children }) {
  return <div className="signin-prompt">
    <button className="accent-link" onClick={() => onAuth('login')}>Log in</button>
    {' or '}<button className="accent-link" onClick={() => onAuth('signup')}>sign up</button> {children}
  </div>
}

export function Bat({ size = 17 }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <g transform="rotate(44 12 12)" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round">
      <path d="M12 0v7" /><rect x="9" y="7" width="6" height="17" rx="1.4" />
      <path d="M10 10h4"/>
    </g>
    <circle cx="19" cy="18" r="2.5" fill="currentColor"/>
  </svg>
}

export function BallBadge({ ball, small = false }) {
  const value = ball.is_wicket ? 'W' : ball.extra_type === 'wide' ? 'WD' :
    ball.extra_type === 'noball' ? 'NB' : ball.runs_off_bat || '•'
  const kind = { W: 'wicket', 4: 'four', 6: 'six', NB: 'extra', WD: 'extra', '•': 'dot' }[value] || 'normal'
  const label = ball.is_wicket ? 'Wicket' : ball.extra_type === 'wide' ? 'Wide' :
    ball.extra_type === 'noball' ? 'No-ball' : ball.total_runs ? ball.total_runs + ' runs' : 'Dot ball'
  return <span className={'ball-badge ' + kind + (small ? ' small' : '')} title={label}>
    <span aria-hidden="true">{value}</span><span className="sr-only">{label}</span>
  </span>
}

export function ordinal(n) { return n === 1 ? '1st' : '2nd' }

export function teamCode(team) { return team.slice(0, 3).toUpperCase() }
export function runs(n) { return n + (n === 1 ? ' run' : ' runs') }
export function shortName(name) {
  const parts = name.split(' ')
  return parts.length === 1 ? name : parts[0][0] + '. ' + parts.slice(1).join(' ')
}
export function strikeRate(bat) { return bat.balls ? (100 * bat.runs / bat.balls).toFixed(1) : '–' }
export function economy(bowl) { return bowl.legal_balls ? (6 * bowl.runs / bowl.legal_balls).toFixed(1) : '–' }
