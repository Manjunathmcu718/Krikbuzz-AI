import { useState } from 'react'
import { Activity, ChartNoAxesColumn, ChevronDown, CircleDot, ClipboardList, ListFilter, Sparkles } from 'lucide-react'
import { Bat, BallBadge, Empty, economy, ordinal, runs, shortName, strikeRate, teamCode } from './ui'

function ScoreTable({ rows, bowling = false }) {
  const stats = bowling ? ['O', 'R', 'W', 'Econ'] : ['R', 'B', '4s', '6s', 'SR']
  return <table className="score-table">
    <thead><tr><th scope="col">{bowling ? 'Bowling' : 'Batting'}</th>
      {stats.map(s => <th key={s} scope="col">{s}</th>)}
    </tr></thead>
    <tbody>
      {Object.entries(rows).map(([name, info]) => <tr key={name}>
        <th scope="row" title={name}><span>{shortName(name)}</span>
          {info.out && <small>out</small>}</th>
        {bowling ? <>
          <td>{info.overs}</td><td>{info.runs}</td><td className="highlight">{info.wickets}</td><td>{economy(info)}</td>
        </> : <>
          <td className="highlight">{info.runs}</td><td>{info.balls}</td><td>{info.fours}</td>
          <td>{info.sixes}</td><td>{strikeRate(info)}</td>
        </>}
      </tr>)}
    </tbody>
  </table>
}

function OverChart({ view, max }) {
  const bars = Array.from({ length: max }, (_, index) => {
    const rows = view.rows.filter(b => b.over_num === index)
    return { number: index + 1, value: rows.length ? rows.reduce((n, b) => n + b.total_runs, 0) : null }
  })
  const peak = Math.max(6, ...bars.map(b => b.value))
  return <div className="over-chart">
    <h3 className="section-title"><ChartNoAxesColumn size={18}/>Runs per over</h3>
    <div className="bars">
      {bars.map(bar => <div key={bar.number} className={'bar-col ' + (view.last?.over_num === bar.number - 1 ? 'active' : '')}>
        <div className="bar" style={{height: (bar.value || 0) * 70 / peak + '%'}}>
          <span>{bar.value ?? '–'}</span>
        </div>
        <small>Ov {bar.number}</small>
      </div>)}
    </div>
  </div>
}

export function Scorecard({ view, match }) {
  const [open, setOpen] = useState(() => window.matchMedia('(min-width: 820px)').matches)
  return <section className="panel player-card">
    <h2><button type="button" className="panel-head w-full" aria-expanded={open} aria-controls="player-stats" onClick={() => setOpen(!open)}>
      <span className="section-title"><ClipboardList size={20}/>Scorecard</span>
      <span className="muted flex items-center gap-2 text-xs font-semibold">
        {teamCode(view.batting)} <ChevronDown size={18} className={open ? 'rotate-180' : ''}/>
      </span>
    </button></h2>
    <div id="player-stats" hidden={!open}>
      {view.rows.length ? <>
        <ScoreTable rows={view.score.batsmen}/>
        <ScoreTable rows={view.score.bowlers} bowling/>
        <OverChart view={view} max={match.max_overs}/>
      </> : <Empty title="Waiting for the first ball" icon={Bat}/>}
    </div>
  </section>
}

export function Summaries({ summaries }) {
  return summaries.map(s => <section className="panel summary" key={s.cycle_id + '-' + s.innings}>
    <h2 className="section-title"><Sparkles size={18}/>{ordinal(s.innings)} innings summary</h2>
    <ol>{s.highlights.map((line, i) => <li key={i}>{line}</li>)}</ol>
  </section>)
}

const filters = {
  'All balls': () => true,
  'Wickets': b => b.is_wicket,
  'Boundaries': b => [4, 6].includes(b.runs_off_bat),
  'Extras': b => b.extra_runs > 0,
}

function Delivery({ ball, latest }) {
  const position = ball.is_legal ? ball.over_num + '.' + ball.ball_in_over : 'Ov ' + (ball.over_num + 1)
  return <div className={'delivery ' + (latest ? 'latest' : '')}>
    <time aria-label={'Over ' + (ball.over_num + 1) + (ball.is_legal ? ', ball ' + ball.ball_in_over : ', extra')}>{position}</time>
    <BallBadge ball={ball}/>
    <div className="delivery-info">
      <p className="delivery-players">{ball.bowler} <span>to</span> {ball.batsman}</p>
      {ball.commentary
        ? <p className="commentary">{ball.commentary}</p>
        : <p className="pending-comment">{ball.is_wicket ? 'Wicket' : runs(ball.total_runs)}<span aria-label="Commentary pending"> ···</span></p>}
    </div>
  </div>
}

export default function Feed({ balls, view, match }) {
  const [filter, setFilter] = useState('All balls')
  const visible = balls.filter(filters[filter]).reverse()
  return <section className="panel timeline">
    <div className="panel-head">
      <h2 className="section-title"><Activity size={20}/>Ball by ball</h2>
      <label className="filter">
        <ListFilter size={15}/>{filter}<ChevronDown size={15}/>
        <select aria-label="Filter deliveries" value={filter} onChange={e => setFilter(e.target.value)}>
          {Object.keys(filters).map(name => <option key={name}>{name}</option>)}
        </select>
      </label>
    </div>
    {!visible.length && <Empty title={balls.length ? 'No ' + filter.toLowerCase() + ' yet' : 'Waiting for the first delivery'} icon={CircleDot}>
      {balls.length ? 'Choose All balls to see the full feed.' : 'New deliveries will appear here.'}
    </Empty>}
    <ol>
      {visible.map((ball, index) => {
        const end = filter === 'All balls' && ball.ball_in_over === 6 && index > 0
        const over = end && balls.filter(b => b.innings === ball.innings && b.over_num === ball.over_num)
        const otherInnings = ball.innings !== (visible[index - 1]?.innings ?? view.innings)
        return <li key={ball.seq}>
          {otherInnings && <div className="innings-divider">{match.team_a} · 1st innings</div>}
          {end && <div className="over-divider"><strong>End of over {ball.over_num + 1}</strong>
            <span>{runs(over.reduce((n,b) => n + b.total_runs, 0))} · {over.filter(b => b.is_wicket).length} wkts</span>
          </div>}
          <Delivery ball={ball} latest={ball.seq === view.last?.seq}/>
        </li>
      })}
    </ol>
  </section>
}
