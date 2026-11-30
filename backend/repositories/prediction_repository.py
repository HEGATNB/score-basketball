from sqlalchemy.orm import Session
from typing import Optional, Dict, Any, List
from repositories.base_repository import BaseRepository
import json


class PredictionRepository(BaseRepository):
    # Репозиторий для работы с таблицей predictions

    def __init__(self, db: Session):
        super().__init__(db)

    # Создание нового предсказания
    def create(self, user_id: int, team1_id: int, team2_id: int,
               prob1: float, prob2: float, score1: int, score2: int,
               confidence: float, model_version: str, features: Dict = None, game_id: str | None = None) -> int:
        features_json = json.dumps(features) if features else None
        query = """
            INSERT INTO predictions 
            (user_id, team1_id, team2_id, probability_team1, probability_team2,
             expected_score_team1, expected_score_team2, confidence, model_version, features, game_id, created_at)
            VALUES (:user_id, :team1_id, :team2_id, :prob1, :prob2, :score1, :score2, 
                    :confidence, :model_version, :features, :game_id, NOW())
            RETURNING id
        """
        params = {
            "user_id": user_id,
            "team1_id": team1_id,
            "team2_id": team2_id,
            "prob1": prob1,
            "prob2": prob2,
            "score1": score1,
            "score2": score2,
            "confidence": confidence,
            "model_version": model_version,
            "features": features_json,
            "game_id": game_id,
        }
        result = self._execute_with_commit(query, params)
        return result.scalar()

    # Получение предсказания по ID
    def get_by_id(self, prediction_id: int) -> Optional[Dict[str, Any]]:
        query = """
            SELECT 
                p.id,
                p.user_id,
                p.team1_id,
                p.team2_id,
                p.probability_team1,
                p.probability_team2,
                p.expected_score_team1,
                p.expected_score_team2,
                p.confidence,
                p.model_version,
                p.created_at,
                t1.full_name as team1_name,
                t1.abbreviation as team1_abbrev,
                t2.full_name as team2_name,
                t2.abbreviation as team2_abbrev
            FROM predictions p
            LEFT JOIN team t1 ON p.team1_id::text = t1.id
            LEFT JOIN team t2 ON p.team2_id::text = t2.id
            WHERE p.id = :id
        """
        return self._fetch_one(query, {"id": prediction_id})

    # Получение предсказаний пользователя
    def get_by_user(self, user_id: int, skip: int = 0, limit: int = 50) -> List[Dict[str, Any]]:
        query = """
            SELECT 
                p.id,
                p.user_id,
                p.team1_id,
                p.team2_id,
                p.probability_team1,
                p.probability_team2,
                p.expected_score_team1,
                p.expected_score_team2,
                p.confidence,
                p.model_version,
                p.created_at,
                t1.full_name as team1_name,
                t1.abbreviation as team1_abbrev,
                t2.full_name as team2_name,
                t2.abbreviation as team2_abbrev
            FROM predictions p
            LEFT JOIN team t1 ON p.team1_id::text = t1.id
            LEFT JOIN team t2 ON p.team2_id::text = t2.id
            WHERE p.user_id = :user_id
            ORDER BY p.created_at DESC
            LIMIT :limit OFFSET :skip
        """
        return self._fetch_all(query, {"user_id": user_id, "limit": limit, "skip": skip})

    # Оценка точности предсказаний на основе завершенных матчей
    def evaluate_accuracy(self) -> Optional[float]:
        query = """
            SELECT 
                COUNT(*) as total,
                SUM(CASE 
                    WHEN (p.probability_team1 >= 50 AND g.pts_home > g.pts_away) OR
                         (p.probability_team1 < 50 AND g.pts_away > g.pts_home)
                    THEN 1 ELSE 0 
                END) as correct
            FROM predictions p
            JOIN game g ON g.game_id = p.game_id
            WHERE g.pts_home > 0 AND g.pts_away > 0 AND g.pts_home <> g.pts_away
              AND p.probability_team1 BETWEEN 0 AND 100
        """
        result = self._fetch_one(query)
        if result and result.get("total", 0) > 0:
            return result["correct"] / result["total"]
        return None

    # Получение статистики по предсказаниям
    def get_stats(self) -> Dict[str, Any]:
        total = self._fetch_scalar("SELECT COUNT(*) FROM predictions") or 0
        users = self._fetch_scalar("SELECT COUNT(DISTINCT user_id) FROM predictions") or 0
        return {"total_predictions": total, "total_users": users}

    # Общее количество предсказаний
    def count(self) -> int:
        return self._fetch_scalar("SELECT COUNT(*) FROM predictions") or 0
