"""Edge detection, bet placement and settlement on a temporary database."""

import pandas as pd
import pytest

from models import evaluate, market_scanner
from models.paper_trader import (
    generate_paper_bets, get_bankroll, get_trader_performance, reset_bankroll, settle_paper_bets,
)

DAY = "2026-01-15"


@pytest.fixture
def predict(run):
    """Store a prediction priced at `line`, plus a Kalshi quote at `kalshi_line`."""
    def _predict(name, over_prob, kalshi_over, line=19.5, kalshi_line=19.5, player_id=1):
        run(
            """INSERT INTO predictions (player_id, player_name, game_date, predicted_over_prob,
               sportsbook_line, sportsbook_implied_prob, kalshi_prob, model_type, edge, confidence)
               VALUES (?,?,?,?,?,?,?,'linear_regression',?,'high')""",
            (player_id, name, DAY, over_prob, line, kalshi_over, kalshi_over, over_prob - kalshi_over),
        )
        run(
            """INSERT INTO prediction_market_lines (source, player_name, game_date, line, over_prob, under_prob)
               VALUES ('kalshi',?,?,?,?,?)""",
            (name, DAY, kalshi_line, kalshi_over, 1 - kalshi_over),
        )
        run(
            """INSERT INTO kalshi_price_snapshots (market_id, player_name, line, over_prob, under_prob, game_date)
               VALUES ('T',?,?,?,?,?)""",
            (name, kalshi_line, kalshi_over, 1 - kalshi_over, DAY),
        )
    return _predict


@pytest.fixture
def add_bet(run):
    def _add_bet(name, direction, amount=10.0, odds=2.5):
        run(
            """INSERT INTO paper_bets (game_date, player_name, bet_direction, bet_amount,
               odds_source, decimal_odds) VALUES (?,?,?,?,'kalshi',?)""",
            (DAY, name, direction, amount, odds),
        )
    return _add_bet


@pytest.fixture
def add_result(run):
    def _add_result(name, points, line, player_id):
        run(
            """INSERT INTO results (player_id, player_name, game_date, actual_points,
               sportsbook_line, went_over) VALUES (?,?,?,?,?,?)""",
            (player_id, name, DAY, points, line, int(points > line)),
        )
    return _add_result


# ── edge detection ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("model, market, direction, edge, price", [
    (0.60, 0.50, "over", 0.10, 0.50),
    (0.35, 0.55, "under", 0.20, 0.45),
])
def test_scanner_backs_the_underpriced_side(db, predict, model, market, direction, edge, price):
    predict("Test Player", model, market)
    [opp] = market_scanner.find_opportunities(DAY, db)
    assert opp["direction"] == direction
    assert opp["edge"] == pytest.approx(edge)
    assert opp["implied_prob"] == pytest.approx(price)
    assert opp["decimal_odds"] == pytest.approx(1 / price, abs=1e-4)


def test_scanner_ignores_small_edges(db, predict):
    predict("Test Player", 0.53, 0.50)
    assert market_scanner.find_opportunities(DAY, db) == []


def test_no_edge_is_claimed_across_different_lines(db, predict):
    # P(over 24.5) says nothing about the price of over 19.5.
    predict("Test Player", 0.35, 0.55, line=24.5, kalshi_line=19.5)
    assert market_scanner.find_opportunities(DAY, db) == []
    assert generate_paper_bets(DAY, db) == []


# ── bet placement ────────────────────────────────────────────────────────────

def _place(placer, db, monkeypatch):
    if placer == "generate":
        generate_paper_bets(DAY, db)
    else:
        monkeypatch.setattr(market_scanner, "search_nba_player_markets", lambda day: [])
        market_scanner.scan_and_place_bets(DAY, db)


@pytest.mark.parametrize("placer", ["generate", "scanner"])
@pytest.mark.parametrize("model, market, direction, fraction", [
    # Full Kelly on a contract priced c is (p - c) / (1 - c). The base size is
    # half of that and the untrained agent halves it again.
    (0.60, 0.45, "over", 0.0682),    # (0.60 - 0.45) / 0.55 / 4
    (0.35, 0.55, "under", 0.0909),   # (0.65 - 0.45) / 0.55 / 4
])
def test_bet_is_sized_on_the_side_being_bet(db, run, predict, monkeypatch, placer,
                                          model, market, direction, fraction):
    predict("Test Player", model, market)
    _place(placer, db, monkeypatch)
    [(side, amount, frac)] = run("SELECT bet_direction, bet_amount, kelly_fraction FROM paper_bets")
    assert side == direction
    assert frac == pytest.approx(fraction, abs=1e-4)
    assert amount == pytest.approx(30.0 * fraction, abs=0.01)
    assert get_bankroll(db) == pytest.approx(30.0 - amount)


# ── settlement ───────────────────────────────────────────────────────────────

def test_wins_and_losses(db, run, add_bet, add_result):
    reset_bankroll(100.0, db)
    add_bet("Over Winner", "over")
    add_bet("Under Winner", "under", odds=1.8)
    add_bet("Over Loser", "over")
    add_bet("Did Not Play", "over")
    add_result("Over Winner", 25, 19.5, 1)
    add_result("Under Winner", 12, 19.5, 2)
    add_result("Over Loser", 12, 19.5, 3)

    summary = settle_paper_bets(DAY, db)

    assert (summary["settled"], summary["won"], summary["lost"]) == (3, 2, 1)
    assert summary["net_pnl"] == pytest.approx(15.0 + 8.0 - 10.0)
    assert run("SELECT player_name, status, payout, profit_loss FROM paper_bets ORDER BY id") == [
        ("Over Winner", "won", 25.0, 15.0),
        ("Under Winner", "won", 18.0, 8.0),
        ("Over Loser", "lost", 0.0, -10.0),
        ("Did Not Play", "pending", None, None),
    ]
    # Stakes left the bankroll at placement, so settlement credits full payouts.
    assert get_bankroll(db) == pytest.approx(143.0)


@pytest.mark.parametrize("direction", ["over", "under"])
def test_push_refunds_the_stake(db, run, add_bet, add_result, direction):
    reset_bankroll(90.0, db)
    add_bet("Push Player", direction)
    add_result("Push Player", 20, 20.0, 1)

    summary = settle_paper_bets(DAY, db)

    assert (summary["won"], summary["lost"], summary["pushed"]) == (0, 0, 1)
    assert run("SELECT status, payout, profit_loss FROM paper_bets") == [("push", 10.0, 0.0)]
    assert get_bankroll(db) == pytest.approx(100.0)


def test_pushes_do_not_count_as_losses(db, add_bet, add_result):
    add_bet("Winner", "over")
    add_bet("Pusher", "over")
    add_result("Winner", 25, 19.5, 1)
    add_result("Pusher", 20, 20.0, 2)
    settle_paper_bets(DAY, db)

    perf = get_trader_performance(db, days=100_000)
    assert (perf["win_rate"], perf["total_lost"]) == (1.0, 0)
    assert perf["by_source"]["kalshi"]["lost"] == 0


def test_settling_twice_pays_once(db, add_bet, add_result):
    add_bet("Winner", "over")
    add_result("Winner", 25, 19.5, 1)
    settle_paper_bets(DAY, db)
    balance = get_bankroll(db)
    assert settle_paper_bets(DAY, db)["settled"] == 0
    assert get_bankroll(db) == balance


def test_bankroll_is_the_latest_entry_within_one_second(db, run):
    # created_at only has one-second resolution, and bets are placed in bursts.
    for balance in (30.0, 27.0, 25.0):
        run("""INSERT INTO bankroll_history (event_date, action, amount, balance_after, created_at)
               VALUES (?, 'bet_placed', 0, ?, '2026-01-15 12:00:00')""", (DAY, balance))
    assert get_bankroll(db) == 25.0


# ── scoring predictions ──────────────────────────────────────────────────────

def test_scoring_marks_correctness_and_leaves_pushes_out(db, run, predict, monkeypatch):
    predict("Right Player", 0.60, 0.50, player_id=1)
    predict("Wrong Player", 0.60, 0.50, player_id=2)
    predict("Push Player", 0.60, 0.50, line=20.0, player_id=3)
    monkeypatch.setattr(evaluate, "get_yesterdays_results", lambda day: pd.DataFrame({
        "player_id": [1, 2, 3],
        "player_name": ["Right Player", "Wrong Player", "Push Player"],
        "actual_points": [25, 10, 20],
    }))

    assert evaluate.score_past_predictions(db, DAY)["scored"] == 2
    assert run("SELECT went_over, model_was_correct FROM results ORDER BY player_id") == [
        (1, 1), (0, 0), (None, None),
    ]
