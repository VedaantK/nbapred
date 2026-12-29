"""Features for a game may only depend on what was known before that game."""

import pytest

from features.engineer import build_features_for_player, build_training_dataset

PLAYER, STAR = 1, 2
GAME_DAY = "2025-01-20"


@pytest.fixture
def add_game(run):
    def _add_game(day, points, player_id=PLAYER):
        run(
            """INSERT INTO player_game_logs (player_id, player_name, team_abbreviation, game_id,
               game_date, season, matchup, is_home, minutes, points, fgm, fga, fg_pct, fg3m, fg3a,
               ftm, fta, plus_minus)
               VALUES (?,?,'LAL',?,?,'2024-25','LAL vs. GSW',1,30,?,8,16,0.5,2,5,4,5,3)""",
            (player_id, f"Player {player_id}", day, day, points),
        )
    return _add_game


@pytest.fixture
def add_team_stats(run):
    def _add_team_stats(day, rating):
        run(
            """INSERT INTO team_stats (team_id, team_abbreviation, season, game_date,
               defensive_rating, pace, opp_points_allowed) VALUES (1,'GSW','x',?,?,100,110)""",
            (day, rating),
        )
    return _add_team_stats


@pytest.fixture
def history(run, add_game, add_team_stats):
    """Ten games scoring 10..19, an injured 25-point teammate, last season's team stats."""
    for i in range(10):
        add_game(f"2025-01-{i + 1:02d}", 10 + i)
        add_game(f"2025-01-{i + 1:02d}", 25, player_id=STAR)
    add_team_stats("2024-06-30", 112.0)
    run("""INSERT INTO injury_status (player_id, player_name, team_abbreviation, status, fetched_date)
           VALUES (?, 'Player 2', 'LAL', 'Out', ?)""", (STAR, GAME_DAY))


def _features(db):
    return build_features_for_player(PLAYER, GAME_DAY, "GSW", 1, db)


def test_rolling_features_match_hand_worked_values(db, history):
    f = _features(db)
    assert f["avg_points_last_3"] == pytest.approx(18.0)    # 17, 18, 19
    assert f["avg_points_last_5"] == pytest.approx(17.0)
    assert f["avg_points_last_10"] == pytest.approx(14.5)
    assert f["points_trend"] == pytest.approx(1.0)
    assert f["rest_days"] == 9
    assert f["opp_defensive_rating"] == 112.0
    assert f["star_pts_missing"] == 25.0


def test_game_day_and_later_data_change_nothing(db, history, add_game, add_team_stats):
    before = _features(db)
    for player in (PLAYER, STAR):
        add_game(GAME_DAY, 70, player)       # the game being predicted
        add_game("2025-01-22", 80, player)   # a later game
    add_team_stats(GAME_DAY, 90.0)
    add_team_stats("2025-06-30", 90.0)
    assert _features(db) == before


def test_target_score_does_not_reach_its_own_training_row(db, run, history):
    def last_row():
        df = build_training_dataset(db)
        return df[(df["player_id"] == PLAYER) & (df["game_date"] == "2025-01-10")].iloc[0]

    before = last_row()
    run("UPDATE player_game_logs SET points = 60 WHERE player_id = ? AND game_date = '2025-01-10'",
        (PLAYER,))
    after = last_row()
    assert (before["target_points"], after["target_points"]) == (19, 60)
    assert after.drop("target_points").equals(before.drop("target_points"))
