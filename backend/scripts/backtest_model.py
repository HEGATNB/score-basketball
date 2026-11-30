"""Сравнивает текущую архитектуру DNN и резервный метод на последующих сезонах."""

import argparse
from collections import defaultdict, deque
from datetime import datetime, timezone
import json
from math import sqrt
from pathlib import Path

import numpy as np
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss

from config import config
from scripts.train_model import build_model, load_games, normalize_features_separate, preprocess_and_build_dataset
from services.statistical_prediction import statistical_probability


def _fallback_predictions(games):
    teams = defaultdict(lambda: deque(maxlen=30))
    pairs = defaultdict(lambda: deque(maxlen=10))
    forecasts = []
    for game in games:
        home, away = str(game["team_id_home"]), str(game["team_id_away"])
        pair = tuple(sorted((home, away)))
        forecasts.append(statistical_probability(home, away, list(teams[home]), list(teams[away]), list(pairs[pair])))
        teams[home].appendleft(game)
        teams[away].appendleft(game)
        pairs[pair].appendleft(game)
    return np.array(forecasts)


def _scores(outcomes, probabilities):
    return {
        "sampleSize": len(outcomes),
        "accuracy": float(accuracy_score(outcomes, probabilities >= 0.5)),
        "brierScore": float(brier_score_loss(outcomes, probabilities)),
        "logLoss": float(log_loss(outcomes, np.clip(probabilities, 1e-6, 1 - 1e-6), labels=[0, 1])),
    }


def _reliability(outcomes, probabilities):
    bins = []
    for index in range(10):
        lower, upper = index / 10, (index + 1) / 10
        mask = (probabilities >= lower) & ((probabilities < upper) if index < 9 else (probabilities <= upper))
        n = int(mask.sum())
        if n < 30:
            continue
        rate = float(outcomes[mask].mean())
        z = 1.96
        scale = 1 + z ** 2 / n
        center = (rate + z ** 2 / (2 * n)) / scale
        margin = z * sqrt(rate * (1 - rate) / n + z ** 2 / (4 * n ** 2)) / scale
        bins.append({
            "from": lower, "to": upper, "sampleSize": n, "observed": rate,
            "lower95": max(0.0, center - margin), "upper95": min(1.0, center + margin),
        })
    return bins


def evaluate_games(games, epochs=15, min_train=250, min_test=40):
    games = games.sort_values(["game_date", "game_id"]).reset_index(drop=True)
    X, y, weights, _, dates = preprocess_and_build_dataset(games.copy())
    fallback = _fallback_predictions(games.to_dict("records"))
    # Год начала сезона. Переход в октябре соответствует архивному каталогу SCORE.
    seasons = np.array([day.year if day.month >= 10 else day.year - 1 for day in dates])
    folds = []
    totals = {"outcomes": [], "neural": [], "statistical": []}
    for season in sorted(set(seasons)):
        train, test = seasons < season, seasons == season
        if train.sum() < min_train or test.sum() < min_test or len(set(y[train])) < 2:
            continue
        X_train, X_test, _, _ = normalize_features_separate(X[train], X[test])
        model = build_model(X_train.shape[1])
        model.fit(X_train, y[train], sample_weight=weights[train], epochs=epochs, batch_size=64, verbose=0)
        neural = model.predict(X_test, verbose=0).ravel()
        outcomes = y[test]
        totals["outcomes"].extend(outcomes)
        totals["neural"].extend(neural)
        totals["statistical"].extend(fallback[test])
        folds.append({
            "season": int(season), "trainingGames": int(train.sum()),
            "neural": _scores(outcomes, neural), "statistical": _scores(outcomes, fallback[test]),
        })
    if not folds:
        raise ValueError("Need at least two seasons with sufficient completed games")
    outcomes = np.array(totals["outcomes"])
    methods = {}
    for method in ("neural", "statistical"):
        probabilities = np.array(totals[method])
        methods[method] = {**_scores(outcomes, probabilities), "reliability": _reliability(outcomes, probabilities)}
    return {
        "status": "available", "generatedAt": datetime.now(timezone.utc).isoformat(),
        "methodology": "expanding past seasons, one subsequent season per test fold",
        "folds": folds, "methods": methods,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=15)
    args = parser.parse_args()
    if args.epochs < 1:
        parser.error("--epochs must be positive")
    games = load_games()
    if games.empty:
        parser.exit(1, "No finished games in the database.\n")
    try:
        report = evaluate_games(games, epochs=args.epochs)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    output = Path(config.MODEL_DIR) / "backtest_metrics.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(output)
    print(f"Retrospective comparison saved to {output}")


if __name__ == "__main__":
    main()
