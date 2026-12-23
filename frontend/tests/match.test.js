import test from 'node:test'
import assert from 'node:assert/strict'
import { hydrate, matchView, reduceMatch, scoreRows, snapshot } from '../src/match.js'

const match = {
  id: 'test', cycle_id: 1, created_at: '2026-01-01', max_overs: 5,
  team_a: 'A', team_b: 'B', scoreboard: { cycle_id: 1, last_seq: 0 },
}
const initial = { match, balls: [], summaries: [] }

function ball(seq, runs = 1, fields = {}) {
  return {
    type: 'ball', match_id: match.id, cycle_id: 1, innings: 1, seq, over_num: 0,
    batsman: 'Player A', bowler: 'Player B', is_legal: true, is_wicket: false,
    total_runs: runs, runs_off_bat: runs, ...fields,
  }
}

test('extras add runs and preserve legal overs, including before the first ball', () => {
  const extras = [
    ball(1, 0, { extra_type: 'wide', is_legal: false, total_runs: 1 }),
    ball(2, 4, { extra_type: 'noball', is_legal: false, total_runs: 5 }),
  ]
  const start = scoreRows(extras)
  assert.equal(start.overs, '0.0')
  assert.equal(start.run_rate_display, '0.00')
  assert.equal(start.runs, 6)
  assert.equal(start.batsmen['Player A'].balls, 1)
  const rows = extras.concat(Array.from({ length: 6 }, (_, i) => ball(i + 3)))
  assert.equal(scoreRows(rows.slice(0, -1)).overs, '0.5')
  const end = scoreRows(rows)
  assert.equal(end.overs, '1.0')
  assert.equal(end.bowlers['Player B'].runs, 12)
  assert.equal(end.run_rate_display, '12.00')
})

test('late history and a replay merge by seq without erasing live commentary', () => {
  let state = [ball(1), ball(2), ball(2), ball(3)].reduce(reduceMatch, initial)
  const note = { type: 'commentary', seq: 2, text: 'A single.' }
  state = reduceMatch(state, note)
  const synced = hydrate(state, match, [ball(1), ball(2)], [])
  assert.deepEqual(synced.balls.map(b => b.seq), [1, 2, 3])
  assert.equal(synced.balls[1].commentary, note.text)
  assert.equal(snapshot(synced).match.scoreboard.last_seq, 3)
  assert.equal(snapshot(synced).match.scoreboard.runs, 3)
})

test('summary replay survives an over transition while the history request is in flight', () => {
  const summary = { cycle_id: 1, innings: 1, highlights: ['a', 'b', 'c'] }
  const replay = [ball(1), ball(2, 2, { innings: 2 })].reduce(reduceMatch, initial)
  const state = hydrate(replay, match, [ball(1)], [summary])
  assert.deepEqual(state.summaries, [summary])
  assert.equal(matchView(state).target, 2)
  assert.equal(matchView(state).result, 'B won by 10 wickets')
  assert.equal(snapshot(state).match.current_innings, 2)
})

test('reset ignores delayed balls, summaries, commentary and REST responses', () => {
  const summary = { type: 'innings_summary', cycle_id: 1, innings: 1 }
  const state = [ball(1), summary, { type: 'match_reset', cycle_id: 2, first_seq: 2 },
    ball(2, 4, { cycle_id: 2 }), ball(1), summary,
    { type: 'commentary', seq: 1, text: 'Late' },
    { type: 'commentary', seq: 2, cycle_id: 1, text: 'Old cycle' },
  ].reduce(reduceMatch, initial)
  const current = hydrate(state, match, [ball(1)], [summary])
  assert.equal(current.match.cycle_id, 2)
  assert.deepEqual(current.summaries, [])
  assert.deepEqual(current.balls, [ball(2, 4, { cycle_id: 2 })])
})

test('a newer cycle from replay also resets the match without a reset event', () => {
  const state = [ball(1), { type: 'innings_summary', cycle_id: 1, innings: 1 },
    ball(2, 0, { cycle_id: 2, is_wicket: true })].reduce(reduceMatch, initial)
  assert.equal(state.balls.length, 1)
  assert.equal(state.summaries.length, 0)
  assert.equal(state.match.first_seq, 2)
  assert.equal(matchView(state).score.wickets, 1)
})
