from datetime import datetime, timedelta, timezone
import json

from sqlalchemy import text


def build_report(db, import_status):
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=7)
    report = {
        "schemaVersion": 1,
        "source": "ESPN",
        "windowStart": start.isoformat(),
        "windowEnd": now.isoformat(),
        "importState": import_status["import_state"],
        "lastSuccessfulImport": import_status["last_successful_import"],
        "latestFinalGame": import_status["latest_game_date"],
        "finishedGames": None,
        "successfulImports": None,
        "failedImports": None,
        "rejectedGameRows": None,
        "modelVersion": None,
        "modelTrainingGames": None,
        "modelValidationAccuracy": None,
    }
    report["finishedGames"] = db.execute(text("""
        SELECT COUNT(*) FROM game
        WHERE CAST(NULLIF(CAST(game_date AS TEXT), '') AS timestamp) >= :date
          AND pts_home > 0 AND pts_away > 0 AND pts_home <> pts_away
    """), {"date": start.replace(tzinfo=None)}).scalar()

    if db.execute(text("SELECT to_regclass('audit_logs')")).scalar():
        rows = db.execute(text("""
            SELECT action, details FROM audit_logs
            WHERE entity = 'System' AND action IN ('DATA_UPDATE', 'DATA_UPDATE_FAILED') AND created_at >= :date
        """), {"date": start.replace(tzinfo=None)}).mappings().all()
        report["successfulImports"] = sum(row["action"] == "DATA_UPDATE" for row in rows)
        report["failedImports"] = len(rows) - report["successfulImports"]
        report["rejectedGameRows"] = sum(
            int(json.loads(row["details"] or "{}").get("failed", 0))
            for row in rows if row["action"] == "DATA_UPDATE"
        )
    if db.execute(text("SELECT to_regclass('model_metrics')")).scalar():
        model = db.execute(text("""
            SELECT model_version, training_games_count, validation_accuracy
            FROM model_metrics WHERE status = 'completed' ORDER BY training_date DESC, id DESC LIMIT 1
        """)).mappings().first()
        if model:
            report["modelVersion"] = model["model_version"]
            report["modelTrainingGames"] = model["training_games_count"]
            report["modelValidationAccuracy"] = model["validation_accuracy"]
    return report
