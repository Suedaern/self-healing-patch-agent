from games.leaderboard import top_players


def test_top_players():
    scores = {"ann": 30, "bob": 90, "cy": 60, "di": 10}
    assert top_players(scores, 2) == ["bob", "cy"]
