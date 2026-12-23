// The active cycle is small. Keep its deliveries sorted so a replay and a REST
// snapshot can overlap without changing the score or replacing newer commentary.
export function mergeRows(rows, incoming, key) {
  const byId = new Map(rows.map(row => [row[key], row]))
  for (const row of incoming) byId.set(row[key], row)
  return [...byId.values()].sort((a, b) => a[key] - b[key])
}

export function hydrate(state, match, history, summaries) {
  const sameMatch = state.match?.created_at === match.created_at
  const cycle = Math.max(match.cycle_id, history.at(-1)?.cycle_id ?? 0,
    sameMatch ? state.match.cycle_id : 0)
  const sameCycle = sameMatch && state.match.cycle_id === cycle
  const newer = sameCycle && state.match.scoreboard?.last_seq > match.scoreboard.last_seq
  const metadata = newer ? state.match : match
  const rows = mergeRows(history, sameCycle ? state.balls : [], 'seq').filter(b => b.cycle_id === cycle)
  const saved = new Map(history.filter(b => b.commentary).map(b => [b.seq, b.commentary]))
  return {
    match: { ...metadata, cycle_id: cycle, first_seq: rows[0]?.seq ?? metadata.first_seq },
    balls: rows.map(b =>
      b.commentary || !saved.has(b.seq) ? b : { ...b, commentary: saved.get(b.seq) }),
    summaries: mergeRows(summaries, sameCycle ? state.summaries : [], 'innings')
      .filter(s => s.cycle_id === cycle),
  }
}

export function reduceMatch(state, event) {
  const { match, balls, summaries } = state
  if (!match || (event.matchId && event.matchId !== match.id)) return state
  const cycle = match.cycle_id
  if (event.type === 'match_reset') {
    if (event.cycle_id <= cycle) return state
    return { match: { ...match, cycle_id: event.cycle_id, first_seq: event.first_seq }, balls: [], summaries: [] }
  }
  if (event.type === 'ball') {
    if (event.match_id !== match.id || event.cycle_id < cycle || event.seq <= (balls.at(-1)?.seq ?? 0)) return state
    // Missed resets are not replayed by the server. A newer ball also starts a cycle.
    if (event.cycle_id > cycle) {
      return { match: { ...match, cycle_id: event.cycle_id, first_seq: event.seq }, balls: [event], summaries: [] }
    }
    return { ...state, balls: [...balls, event] }
  }
  if (event.cycle_id != null && event.cycle_id !== cycle) return state
  if (event.type === 'commentary') {
    // The wire format carries seq but no cycle. Only patch a known active ball.
    const index = balls.findIndex(b => b.seq === event.seq && b.cycle_id === cycle)
    if (index < 0 || balls[index].commentary === event.text) return state
    const updated = balls.slice()
    updated[index] = { ...balls[index], commentary: event.text }
    return { ...state, balls: updated }
  }
  if (event.type === 'innings_summary') {
    return { ...state, summaries: mergeRows(summaries, [event], 'innings') }
  }
  return state
}

export const overs = count => Math.floor(count / 6) + '.' + count % 6
const rate = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2, maximumFractionDigits: 2, roundingMode: 'halfEven', useGrouping: false,
})

// Mirror scoreboard.py between authoritative match snapshots. Wides and
// no-balls add runs, but only legal balls advance the over and run rate.
export function scoreRows(rows) {
  const batsmen = {}, bowlers = {}
  let runs = 0, wickets = 0, legal = 0
  for (const b of rows) {
    runs += b.total_runs
    wickets += Number(b.is_wicket)
    legal += Number(b.is_legal)
    const bat = batsmen[b.batsman] ??= { runs: 0, balls: 0, fours: 0, sixes: 0, out: false }
    bat.runs += b.runs_off_bat
    bat.balls += Number(b.extra_type !== 'wide')
    bat.fours += Number(b.runs_off_bat === 4)
    bat.sixes += Number(b.runs_off_bat === 6)
    bat.out ||= b.is_wicket
    const bowler = bowlers[b.bowler] ??= { legal_balls: 0, runs: 0, wickets: 0 }
    bowler.runs += b.total_runs
    bowler.legal_balls += Number(b.is_legal)
    bowler.overs = overs(bowler.legal_balls)
    bowler.wickets += Number(b.is_wicket)
  }
  const display = rate.format(legal ? runs * 6 / legal : 0)
  return { runs, wickets, legal_balls: legal, overs: overs(legal), batsmen, bowlers,
    current_over: Math.floor(legal / 6), last_seq: rows.at(-1)?.seq || 0,
    run_rate: Number(display), run_rate_display: display }
}

// Persist the live totals even when the last REST snapshot predates a delivery.
export function snapshot(state) {
  const { score, innings } = matchView(state)
  if (score === state.match.scoreboard) return state
  const scoreboard = { ...score, cycle_id: state.match.cycle_id, innings }
  return { ...state, match: { ...state.match, current_innings: innings, scoreboard } }
}

export function matchView({ match, balls }) {
  if (!match) return null
  const last = balls.at(-1)
  const innings = last?.innings ?? 1
  const rows = balls.filter(b => b.innings === innings)
  const current = match.scoreboard
  const score = current.cycle_id === match.cycle_id && current.last_seq === last?.seq
    ? current : scoreRows(rows)
  const first = innings === 2 ? scoreRows(balls.filter(b => b.innings === 1)) : null
  const target = first && first.runs + 1
  const remaining = match.max_overs * 6 - score.legal_balls
  const complete = remaining <= 0 || score.wickets >= 10 || (target && score.runs >= target)
  let result = ''
  if (first && complete) {
    const margin = first.runs - score.runs
    const wickets = 10 - score.wickets
    if (margin === 0) result = 'Match tied'
    else if (margin > 0) result = match.team_a + ' won by ' + margin + (margin === 1 ? ' run' : ' runs')
    else result = match.team_b + ' won by ' + wickets + (wickets === 1 ? ' wicket' : ' wickets')
  }
  const over = rows.filter(b => b.over_num === last?.over_num)
  return { score, innings, first, target, last, rows, over, complete, remaining, result,
    batting: innings === 1 ? match.team_a : match.team_b }
}
