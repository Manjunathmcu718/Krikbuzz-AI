import pytest

from app.scoreboard import calculate_scoreboard, format_overs


def ball(seq, bat=0, *, extra=None, wicket=False, cycle=1, innings=1):
    return {
        "seq": seq,
        "cycle_id": cycle,
        "innings": innings,
        "extra_type": extra,
        "is_legal": extra is None,
        "total_runs": bat + (1 if extra else 0),
        "runs_off_bat": bat,
        "is_wicket": wicket,
        "batsman": "Gill",
        "bowler": "Starc",
    }


def score(*balls):
    return calculate_scoreboard(balls, cycle_id=1, innings=1)


def test_empty_innings():
    result = score()
    assert (result["runs"], result["wickets"], result["last_seq"]) == (0, 0, 0)
    assert result["overs"] == "0.0"
    assert result["run_rate"] == 0
    assert result["run_rate_display"] == "0.00"
    assert result["batsmen"] == result["bowlers"] == {}


def test_only_extras_with_no_legal_balls():
    result = score(ball(1, extra="wide"), ball(2, 4, extra="noball"))
    assert result["runs"] == 6
    assert result["legal_balls"] == result["current_over"] == 0
    assert result["overs"] == "0.0"
    assert result["run_rate_display"] == "0.00"
    assert result["last_seq"] == 2


@pytest.mark.parametrize("extra,bat", [("wide", 0), ("noball", 2)])
def test_extras_do_not_advance_over(extra, bat):
    result = score(ball(1, 1), ball(2, bat, extra=extra))
    assert result["runs"] == 2 + bat
    assert result["overs"] == "0.1"
    assert result["legal_balls"] == 1
    assert result["batsmen"]["Gill"]["runs"] == 1 + bat
    assert result["batsmen"]["Gill"]["balls"] == (1 if extra == "wide" else 2)
    assert result["bowlers"]["Starc"]["runs"] == 2 + bat
    assert result["bowlers"]["Starc"]["overs"] == "0.1"


def test_over_rollover_with_intervening_extras():
    balls = [ball(i) for i in range(1, 6)]
    assert score(*balls)["overs"] == "0.5"
    balls.extend([ball(6, extra="wide"), ball(7, extra="noball")])
    assert score(*balls)["overs"] == "0.5"
    result = score(*balls, ball(8))
    assert result["overs"] == "1.0"
    assert result["current_over"] == 1
    assert result["legal_balls"] == 6
    assert [format_overs(n) for n in range(1, 7)] == [
        "0.1", "0.2", "0.3", "0.4", "0.5", "1.0"
    ]


def test_run_rate_uses_six_balls_per_over_and_includes_extras():
    balls = [ball(i, 1) for i in range(1, 8)]
    result = score(*balls, ball(8, extra="wide"))
    assert result["overs"] == "1.1"
    assert result["runs"] == 8
    assert result["run_rate"] == 6.86  # 8 * 6 / 7, rounded to two decimals


def test_batter_boundaries_and_bowler_wickets():
    result = score(ball(1, 4), ball(2, 6, extra="noball"), ball(3, wicket=True))
    assert result["wickets"] == 1
    assert result["batsmen"]["Gill"] == {
        "runs": 10, "balls": 3, "fours": 1, "sixes": 1, "out": True,
    }
    assert result["bowlers"]["Starc"] == {
        "runs": 11, "legal_balls": 2, "overs": "0.2", "wickets": 1,
    }


def test_only_current_innings_and_cycle_contribute_to_score():
    balls = [
        ball(80, 6, cycle=1, innings=2),
        ball(81, 4, cycle=2),
        ball(82, wicket=True, cycle=2),
        ball(83, 2, cycle=2, innings=2),
    ]
    result = calculate_scoreboard(balls, cycle_id=2, innings=2)
    assert (result["runs"], result["wickets"], result["overs"]) == (2, 0, "0.1")
    assert result["last_seq"] == 83
    new_cycle = calculate_scoreboard(balls, cycle_id=3, innings=1)
    assert new_cycle["runs"] == 0
    assert new_cycle["last_seq"] == 83
