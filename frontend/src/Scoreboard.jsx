import { Bat, BallBadge, ordinal, runs, teamCode } from './ui'

function Flag({ name }) {
  if (name === 'India') return <svg viewBox="0 0 90 60" className="flag" aria-hidden="true">
    <path fill="#fff" d="M0 0h90v60H0z"/>
    <path fill="#ff9435" d="M0 0h90v20H0z"/><path fill="#139241" d="M0 40h90v20H0z"/>
    <g stroke="#103285" fill="none"><circle cx="45" cy="30" r="8.7" strokeWidth="1.3"/>
      {Array.from({length:12}, (_, i) => <path key={i} d="M45 21.4v17.2" strokeWidth=".62" transform={'rotate(' + i * 15 + ' 45 30)'}/>)}
    </g>
  </svg>
  if (name === 'Australia') return <svg viewBox="0 0 90 60" className="flag" aria-hidden="true">
    <path fill="#133993" d="M0 0h90v60H0z"/>
    <svg width="45" height="30" viewBox="0 0 45 30">
      <path stroke="white" strokeWidth="6" d="M0 0l45 30M0 30L45 0"/>
      <path stroke="#ef3243" strokeWidth="2.5" d="M0 0l45 30M0 30L45 0"/>
      <path stroke="white" strokeWidth="10" d="M22.5 0v30M0 15h45"/>
      <path stroke="#ef3243" strokeWidth="6" d="M22.5 0v30M0 15h45"/>
    </svg>
    {[[22,45,9],[68,11,5],[57,26,5],[81,22,5],[68,48,5],[74,33,3]].map(([x,y,r]) =>
      <polygon key={y} fill="white" points={Array.from({length:14}, (_, i) => {
        const a = i * Math.PI / 7, radius = i % 2 ? r * .48 : r
        return [x + Math.sin(a) * radius, y - Math.cos(a) * radius].join(',')
      }).join(' ')} />)}
  </svg>
  return <strong className="flag">{teamCode(name)}</strong>
}

function Team({ name, batting, first }) {
  return <div className="team">
    <Flag name={name} />
    <div className="team-name">{name}
      {batting && <span className="batting" title="Batting"><Bat size={18}/><span className="sr-only"> batting</span></span>}
    </div>
    {first && <div className="first-score">{first.runs}/{first.wickets} ({first.overs})</div>}
  </div>
}

export default function Scoreboard({ match, view, status }) {
  if (!view) return <div className="board board-loading" role="status">
    <span className="sr-only">Loading live score</span><div className="score-placeholder" />
  </div>

  const { score, innings, last, over, first, target, complete, remaining, result, batting } = view
  const unbowled = 6 - over.filter(ball => ball.is_legal).length
  const overRuns = over.reduce((n, b) => n + b.total_runs, 0)
  const chase = target && !complete ? 'Need ' + runs(target - score.runs) + ' from ' + remaining + (remaining === 1 ? ' ball' : ' balls') : ''
  return <section className="board" aria-label="Live scoreboard">
    <h1 className="sr-only">{match.title}</h1>
    <div className="stadium">
      <div className="match-meta">
        <span className={'connection ' + status.toLowerCase()}><i/>{status}</span>
        <span className="innings-tag">{ordinal(innings)} innings</span>
        <span>{match.max_overs} overs</span>
      </div>
      <div className="matchup">
        <Team name={match.team_a} batting={innings === 1} first={first}/>
        <div className="score-center">
          <div className="big-score">{score.runs}<span>/</span>{score.wickets}</div>
          <div className="metrics"><span><b>{score.overs}</b> ov</span><i/><span>CRR <b>{score.run_rate_display}</b></span></div>
        </div>
        <Team name={match.team_b} batting={innings === 2}/>
      </div>
      {first && <p className="chase">{result || <><span>Target {target}</span> · {chase}</>}</p>}
      {complete && !first && <p className="chase">Innings complete · Target {score.runs + 1}</p>}
    </div>
    <div className="over-strip">
      <span className="over-label">This over</span>
      <div className="over-balls" key={last?.innings + '-' + last?.over_num} ref={el => { if (el) el.scrollLeft = el.scrollWidth }}>
        {over.map(ball => <BallBadge key={ball.seq} ball={ball} small/>)}
        {Array.from({ length: unbowled }, (_, i) => <span key={'next'+i} className="unbowled"/>)}
      </div>
      <span className="over-total">{runs(overRuns)}</span>
    </div>
    <p className="sr-only" aria-live="polite" aria-atomic="true">
      {last?.is_wicket && 'Wicket! '}{batting} {score.runs} for {score.wickets} after {score.overs} overs. {result || chase}
    </p>
  </section>
}
