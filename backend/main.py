from controllers import admin
from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import numpy as np
import pandas as pd
import pickle
import os
import asyncio
from datetime import datetime
from typing import Optional
from pathlib import Path
from controllers import auth, teams, matches, predictions, players, home, live
from database import engine, Base, get_db
from sqlalchemy.orm import Session
from scheduler import data_updater
from services.model_metrics_service import ModelMetricsService
from config import config
from middleware.auth import require_admin_or_operator
from services.csv_export import csv_attachment
import atexit

try:
    from tensorflow.keras.models import load_model
except Exception:
    load_model = None

# В production скрываем автоматическую документацию (/docs, /openapi.json),
# чтобы не раскрывать схему API и эндпоинты публично.
_docs_kwargs = {}
if config.is_production:
    _docs_kwargs = {"docs_url": None, "redoc_url": None, "openapi_url": None}

app = FastAPI(
    title="HoopsAI API",
    description="API for basketball match prediction",
    version="1.0.0",
    **_docs_kwargs
)

# CORS

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Переменные для нейросети

model = None
scaler = None              # Устаревший артефакт с одним scaler от прежней версии обучения
scaler_home = None         # Текущая версия: отдельный scaler для признаков хозяев
scaler_away = None         # Текущая версия: отдельный scaler для признаков гостей
team_emas = {}
teams_df = None
STATS = ['pts', 'reb', 'ast', 'stl', 'blk', 'tov', 'pf', 'fg_pct', 'fg3_pct', 'ft_pct']
MODEL_DIR = config.MODEL_DIR



class NeuralPredictionRequest(BaseModel):
    home_team: str
    away_team: str


class NeuralPredictionResponse(BaseModel):
    home_team: str
    away_team: str
    home_win_probability: float


# Загрузка нейросети
@app.on_event("startup")
def load_artifacts():
    global model, scaler, scaler_home, scaler_away, team_emas, teams_df
    model_path = os.path.join(MODEL_DIR, "model.h5")
    scaler_path = os.path.join(MODEL_DIR, "scaler.pkl")
    scaler_home_path = os.path.join(MODEL_DIR, "scaler_home.pkl")
    scaler_away_path = os.path.join(MODEL_DIR, "scaler_away.pkl")
    emas_path = os.path.join(MODEL_DIR, "team_emas.pkl")
    teams_path = os.path.join(MODEL_DIR, "teams.csv")

    if not os.path.exists(model_path):
        print("Neural network not found. Run train_model.py first.")
        return
    if load_model is None:
        print("TensorFlow is not installed. Neural prediction artifacts were not loaded.")
        return

    try:
        model = load_model(model_path, compile=False)

        # Сначала используем пару scaler, созданную текущей версией обучения.
        # Для старых артефактов используем резервный единый scaler.pkl.
        if os.path.exists(scaler_home_path) and os.path.exists(scaler_away_path):
            with open(scaler_home_path, "rb") as f:
                scaler_home = pickle.load(f)
            with open(scaler_away_path, "rb") as f:
                scaler_away = pickle.load(f)
            print("Loaded split scalers (scaler_home + scaler_away)")
        elif os.path.exists(scaler_path):
            with open(scaler_path, "rb") as f:
                scaler = pickle.load(f)
            print("Loaded legacy single scaler.pkl")
        else:
            print("WARNING: No scaler artifact found alongside model.h5")
            return

        with open(emas_path, "rb") as f:
            team_emas = pickle.load(f)

        if os.path.exists(teams_path):
            teams_df = pd.read_csv(teams_path)

        print("Neural network loaded successfully")
    except Exception as e:
        print(f"Error loading neural network: {e}")


@app.on_event("startup")
async def start_scheduler():
    try:
        data_updater.start()
        print("Scheduler started")
    except Exception as e:
        print(f"Error starting scheduler: {e}")


@app.on_event("shutdown")
async def shutdown_scheduler():
    try:
        data_updater.stop()
        print("Scheduler stopped")
    except Exception as e:
        print(f"Error stopping scheduler: {e}")


# Эндпоинты для нейросети

@app.get("/api/neural/teams")
@app.get("/neural/teams")
def get_neural_teams():
    if teams_df is None:
        raise HTTPException(status_code=503, detail="Neural network not loaded")
    return teams_df[['team_abbrev', 'team_name']].drop_duplicates().to_dict(orient='records')


@app.post("/api/neural/predict")
@app.post("/neural/predict")
def neural_predict(request: NeuralPredictionRequest):
    if model is None or teams_df is None or (scaler is None and scaler_home is None):
        raise HTTPException(status_code=503, detail="Neural network not loaded")

    home_row = teams_df[teams_df['team_abbrev'] == request.home_team]
    away_row = teams_df[teams_df['team_abbrev'] == request.away_team]

    if home_row.empty or away_row.empty:
        raise HTTPException(status_code=404, detail="Team not found")

    home_id = str(home_row.iloc[0]['team_id'])
    away_id = str(away_row.iloc[0]['team_id'])

    if home_id not in team_emas or away_id not in team_emas:
        raise HTTPException(status_code=404, detail="Team data not available")

    home_ema = team_emas[home_id]
    away_ema = team_emas[away_id]

    home_feat = np.array([home_ema[s] for s in STATS], dtype=np.float32).reshape(1, -1)
    away_feat = np.array([away_ema[s] for s in STATS], dtype=np.float32).reshape(1, -1)

    if scaler_home is not None and scaler_away is not None:
        # Масштабируем признаки так же, как при обучении модели
        home_scaled = scaler_home.transform(home_feat)
        away_scaled = scaler_away.transform(away_feat)
        feat_scaled = np.hstack([home_scaled, away_scaled])
    else:
        feat_scaled = scaler.transform(np.hstack([home_feat, away_feat]))

    prob = model.predict(feat_scaled, verbose=0)[0][0]

    return NeuralPredictionResponse(
        home_team=request.home_team,
        away_team=request.away_team,
        home_win_probability=float(prob)
    )


@app.post("/api/neural/retrain")
@app.post("/neural/retrain")
async def neural_retrain(request: Request, background_tasks: BackgroundTasks):
    # Тяжёлая операция (импорт ESPN + обучение) — только для администраторов.
    from middleware.auth import require_admin
    await require_admin(request)
    background_tasks.add_task(retrain_task)
    return {"message": "Retraining started in background. This may take several minutes."}


async def retrain_task():
    await data_updater.update_data_daily()
    result = await data_updater.retrain_model_weekly()
    if result["success"]:
        await asyncio.to_thread(load_artifacts)


# Эндпоинты со статистикой модели

@app.get("/api/model/backtest")
def get_model_backtest():
    import json
    report_path = Path(config.MODEL_DIR) / "backtest_metrics.json"
    try:
        return json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"status": "unavailable"}

@app.get("/api/model/metrics/latest")
async def get_latest_model_metrics():
    try:
        from database import SessionLocal
        with SessionLocal() as db:
            metrics = ModelMetricsService(db).get_latest_metrics()

        if metrics:
            return {key: value for key, value in metrics.items() if key not in ("error_message", "metadata")}
        return {"message": "Model metrics not found"}
    except Exception:
        raise HTTPException(status_code=500, detail="Could not load model metrics") from None


@app.get("/api/model/metrics/history")
async def get_model_metrics_history(limit: int = Query(10, ge=1, le=100)):
    try:
        from database import SessionLocal
        with SessionLocal() as db:
            history = ModelMetricsService(db).get_metrics_history(limit)
        return [
            {key: value for key, value in entry.items() if key not in ("error_message", "metadata")}
            for entry in history
        ]
    except Exception:
        raise HTTPException(status_code=500, detail="Could not load model history") from None


@app.get("/api/model/metrics/stats")
async def get_model_stats():
    try:
        from database import SessionLocal
        with SessionLocal() as db:
            return ModelMetricsService(db).get_model_stats()
    except Exception:
        raise HTTPException(status_code=500, detail="Could not load model statistics") from None


# Эндпоинты для администраторов

@app.get("/api/admin/update-status", dependencies=[Depends(require_admin_or_operator)])
def get_update_status():
    return data_updater.get_status()


@app.get("/api/v1/operations/report", dependencies=[Depends(require_admin_or_operator)])
def get_operations_report():
    return data_updater.get_operations_report()


@app.get("/api/v1/operations/report.csv", dependencies=[Depends(require_admin_or_operator)])
def export_operations_report():
    report = data_updater.get_operations_report()
    return csv_attachment("score-operations.csv", report.keys(), [report.values()])


@app.get("/api/v1/operations/metrics", dependencies=[Depends(require_admin_or_operator)])
def get_operations_metrics():
    status = data_updater.get_status()
    rows = ["# TYPE score_import_state gauge"]
    for name in ("fresh", "failed", "stale", "unknown"):
        rows.append(f'score_import_state{{state="{name}"}} {int(status["import_state"] == name)}')
    for short_name, field in (
        ("last_success_timestamp_seconds", "last_successful_import"),
        ("latest_final_game_timestamp_seconds", "latest_game_date"),
    ):
        value = status[field]
        if value:
            metric = f"score_import_{short_name}"
            rows.extend([f"# TYPE {metric} gauge", f"{metric} {datetime.fromisoformat(value).timestamp()}"])
    return Response("\n".join(rows) + "\n", media_type="text/plain; version=0.0.4")


@app.post("/api/admin/force-data-update")
async def force_data_update(request: Request):
    from middleware.auth import require_admin
    await require_admin(request)

    asyncio.create_task(data_updater.update_data_daily())

    return {
        "message": "Data update started",
        "timestamp": datetime.now().isoformat()
    }


@app.post("/api/admin/force-model-retrain")
async def force_model_retrain(request: Request):
    from middleware.auth import require_admin
    await require_admin(request)

    asyncio.create_task(data_updater.retrain_model_weekly())

    return {
        "message": "Model retraining started",
        "timestamp": datetime.now().isoformat()
    }


# Проверка работы API

@app.get("/api/health")
@app.get("/health")
async def health_check():
    # Отдаём только статус; детали исключений БД не раскрываем наружу.
    db_status = "down"
    try:
        from database import SessionLocal
        from sqlalchemy import text
        db = SessionLocal()
        db.execute(text("SELECT 1")).scalar()
        db.close()
        db_status = "ok"
    except Exception:
        db_status = "down"

    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "database": db_status,
        "service": "HoopsAI API",
    }

# ПОДКЛЮЧЕНИЕ КОНТРОЛЛЕРОВ

app.include_router(admin.router, prefix="/api/admin", tags=["admin"])
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(teams.router, prefix="/api/teams", tags=["teams"])
app.include_router(matches.router, prefix="/api/matches", tags=["matches"])
app.include_router(predictions.router, prefix="/api", tags=["predictions"])
app.include_router(players.router, prefix="/api/players", tags=["players"])
app.include_router(home.router, prefix="/api/home", tags=["home"])
app.include_router(live.router, prefix="/api/live", tags=["live"])

# РОУТЫ БЕЗ API
app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(teams.router, prefix="/teams", tags=["teams"])
app.include_router(matches.router, prefix="/matches", tags=["matches"])
app.include_router(predictions.router, prefix="", tags=["predictions"])
app.include_router(players.router, prefix="/players", tags=["players"])


@app.get("/")
async def root():
    return {
        "message": "HoopsAI API is running",
        "version": "1.0.0",
        "database": "PostgreSQL",
        "neural_loaded": model is not None,
        "scheduler": {
            "daily_update": "23:59",
            "weekly_retrain": "Sunday 00:30"
        },
        "endpoints": {
            "health": "/api/health or /health",
            "model_metrics": {
                "latest": "/api/model/metrics/latest",
                "history": "/api/model/metrics/history",
                "stats": "/api/model/metrics/stats"
            },
            "admin": {
                "update_status": "/api/admin/update-status",
                "force_data_update": "POST /api/admin/force-data-update",
                "force_model_retrain": "POST /api/admin/force-model-retrain"
            },
            "neural": {
                "teams": "/api/neural/teams or /neural/teams",
                "predict": "POST /api/neural/predict or /neural/predict",
                "retrain": "POST /api/neural/retrain or /neural/retrain"
            },
            "auth": {
                "register": "POST /api/auth/register or /auth/register",
                "login": "POST /api/auth/login or /auth/login",
                "me": "GET /api/auth/me or /auth/me"
            },
            "teams": {
                "all": "GET /api/teams or /teams",
                "by_id": "GET /api/teams/{id} or /teams/{id}"
            },
            "matches": {
                "all": "GET /api/matches or /matches",
                "by_id": "GET /api/matches/{id} or /matches/{id}"
            },
            "predictions": {
                "predict": "POST /api/predict or /predict",
                "my": "GET /api/predictions/my or /predictions/my",
                "by_id": "GET /api/predictions/{id} or /predictions/{id}",
                "evaluate": "GET /api/predict/evaluate or /predict/evaluate",
                "stats": "GET /api/predict/stats or /predict/stats"
            },
            "players": {
                "all": "GET /api/players or /players",
                "by_id": "GET /api/players/{id} or /players/{id}",
                "by_team": "GET /api/players/team/{team_id} or /players/team/{team_id}"
            }
        },
        "docs": "/docs"
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=False
    )
