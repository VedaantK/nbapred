"""Odds conversion and Kelly sizing, checked against hand-worked values."""

import pytest

from ingestion.kalshi import _parse_market_item
from ingestion.odds_api import american_odds_to_prob
from models.paper_trader import MAX_KELLY_FRACTION, american_to_decimal, kelly_fraction


@pytest.mark.parametrize("american, decimal, prob", [
    (-110, 1.9091, 0.5238),
    (150, 2.5, 0.4),
    (-200, 1.5, 0.6667),
    (100, 2.0, 0.5),
    (-100, 2.0, 0.5),
])
def test_american_odds(american, decimal, prob):
    assert american_to_decimal(american) == pytest.approx(decimal, abs=1e-4)
    assert american_odds_to_prob(american) == pytest.approx(prob, abs=1e-4)
    # The two converters must agree: implied probability = 1 / decimal odds.
    assert american_odds_to_prob(american) == pytest.approx(1 / american_to_decimal(american))


def test_both_sides_of_a_sportsbook_line_include_the_vig():
    assert american_odds_to_prob(-110) * 2 == pytest.approx(1.0476, abs=1e-4)


def test_kelly_is_half_of_full_kelly():
    # Even money, 55% to win: full Kelly = (1 * 0.55 - 0.45) / 1 = 10%.
    assert kelly_fraction(0.55, 2.0) == pytest.approx(0.05)
    # +150, 45% to win: full Kelly = (1.5 * 0.45 - 0.55) / 1.5 = 8.33%.
    assert kelly_fraction(0.45, 2.5) == pytest.approx(0.0417, abs=1e-4)


@pytest.mark.parametrize("prob, odds", [(0.5, 2.0), (0.4, 2.0), (0.52, 1.909), (0.9, 1.0)])
def test_kelly_is_zero_without_an_edge(prob, odds):
    assert kelly_fraction(prob, odds) == 0.0


def test_kelly_is_capped():
    assert kelly_fraction(0.99, 3.0) == MAX_KELLY_FRACTION


def _kalshi_item(bid, ask):
    return {
        "event_ticker": "KXNBAPTS-26NOV09SASPHX", "ticker": "T",
        "title": "Test Player: 20+ points", "strike_type": "greater", "floor_strike": 19.5,
        "yes_bid_dollars": bid, "yes_ask_dollars": ask,
    }


def test_kalshi_probability_is_the_bid_ask_midpoint():
    market = _parse_market_item(_kalshi_item("0.4400", "0.4800"), "2026-11-09")
    assert (market["line"], market["over_prob"], market["under_prob"]) == (19.5, 0.46, 0.54)


@pytest.mark.parametrize("bid, ask", [("0.1900", "0.8200"), ("0", "0.5000")])
def test_kalshi_dead_quotes_are_ignored(bid, ask):
    assert _parse_market_item(_kalshi_item(bid, ask), "2026-11-09") is None
