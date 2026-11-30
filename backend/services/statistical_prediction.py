from statistics import mean


def _win(team, game):
    return game["wl_home" if str(game["team_id_home"]) == team else "wl_away"] == "W"


def _win_rate(team, games):
    return sum(_win(team, row) for row in games) / len(games) if games else 0.5


def _form(team, games):
    weights = [1 - index / 10 for index in range(len(games))]
    return sum(weight * _win(team, row) for weight, row in zip(weights, games)) / sum(weights) if games else 0.5


def _scoring(team, games):
    own = [row["pts_home"] if str(row["team_id_home"]) == team else row["pts_away"] for row in games]
    against = [row["pts_away"] if str(row["team_id_home"]) == team else row["pts_home"] for row in games]
    return mean(own), mean(against)


def statistical_probability(team1, team2, home_history, away_history, meetings):
    """Вероятность победы первой команды. История отсортирована от свежих игр к старым."""
    home, away = str(team1), str(team2)
    home_form, away_form = _form(home, home_history[:5]), _form(away, away_history[:5])
    form = home_form / (home_form + away_form) if home_form + away_form else 0.5
    strength = 0.5
    if home_history and away_history:
        home_off, home_def = _scoring(home, home_history[:30])
        _, away_def = _scoring(away, away_history[:30])
        strength = (home_off / (home_off + away_def) + away_def / (home_def + away_def)) / 2
    return (
        _win_rate(home, home_history[:20]) * 0.3
        + 0.55 * 0.2
        + _win_rate(home, meetings[:10]) * 0.15
        + form * 0.2
        + strength * 0.15
    )
