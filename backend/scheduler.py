import asyncio
from contextlib import contextmanager
import json
import logging
from datetime import datetime, timezone
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import sys
import os
from pathlib import Path

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.update_data import update_db_with_new_games
from config import config
from database import SessionLocal, engine
from sqlalchemy import text
from services.audit_service import AuditService
from services.import_alerts import send_import_alert
from services.operations_report import build_report
import traceback

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('scheduler.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)
DAILY_IMPORT_TIME_UTC = "10:00"
WEEKLY_RETRAIN_TIME_UTC = "10:30"


@contextmanager
def job_lease(key):
    with engine.begin() as conn:
        yield conn.execute(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": key}).scalar()


def daily_trigger():
    hour, minute = map(int, DAILY_IMPORT_TIME_UTC.split(":"))
    return CronTrigger(hour=hour, minute=minute, timezone="UTC")


def retrain_trigger():
    hour, minute = map(int, WEEKLY_RETRAIN_TIME_UTC.split(":"))
    return CronTrigger(day_of_week="sun", hour=hour, minute=minute, timezone="UTC")

# Обновление данных и переобучение модели

class DataUpdater:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()
        self.last_update_status = None
        self.last_successful_import = None
        self.last_retrain_status = None
        self._import_lock = asyncio.Lock()
        self._retrain_lock = asyncio.Lock()
        self._last_alert_ids = {}

    # Ежедневное обновление данных
    async def update_data_daily(self):
        if self._import_lock.locked():
            return {"success": False, "status": "already_running"}
        async with self._import_lock:
            with job_lease(72619101) as acquired:
                if not acquired:
                    return {"success": False, "status": "already_running"}
                return await self._update_data()

    async def _update_data(self):
        logger.info("=" * 60)
        logger.info("START DAILY DATA UPDATE")
        logger.info(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

        try:
            logger.info("Loading new games and updating results from ESPN...")
            # days_back=2 = проверяет вчера и сегодня.
            # Синхронный импорт ESPN выполняется в отдельном потоке, чтобы не блокировать event loop.
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, update_db_with_new_games, None, 2)
            completed_at = datetime.now(timezone.utc).isoformat()

            logger.info(f"Updated results (scheduled -> finished): {result.get('updated_results', 0)}")
            logger.info(f"New games added: {result.get('new_games', 0)}")

            # Логирование обновления
            try:
                with SessionLocal() as db:
                    AuditService(db).log(
                        user_id=None,
                        action="DATA_UPDATE",
                        entity="System",
                        details={
                            "updated_results": result.get("updated_results", 0),
                            "new_games": result.get("new_games", 0),
                            "failed": result.get("failed", 0),
                            "update_type": "daily",
                            "timestamp": completed_at,
                        },
                    )
            except Exception as e:
                logger.error(f"Audit logging error: {e}")

            self.last_update_status = {
                "success": True,
                "timestamp": completed_at,
                "updated_results": result.get('updated_results', 0),
                "new_games": result.get('new_games', 0),
                "failed": result.get("failed", 0),
            }
            self.last_successful_import = completed_at

            logger.info(f"DAILY DATA UPDATE COMPLETED")
            logger.info(f"Updated results: {result.get('updated_results', 0)}")
            logger.info(f"New games: {result.get('new_games', 0)}")
            logger.info("=" * 60)

            return result

        except Exception as e:
            logger.error(f"DATA UPDATE ERROR: {e}")
            traceback.print_exc()

            self.last_update_status = {
                "success": False,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            try:
                with SessionLocal() as db:
                    AuditService(db).log(
                        user_id=None,
                        action="DATA_UPDATE_FAILED",
                        entity="System",
                        details={"timestamp": self.last_update_status["timestamp"]},
                    )
            except Exception:
                logger.exception("Could not record failed import")

            await self._notify("import_failed", self.last_update_status["timestamp"][:10])
            return self.last_update_status

    async def _notify(self, event, period, fields=None):
        if not os.getenv("SCORE_ALERT_WEBHOOK_URL"):
            return
        alert_id = f"{event}:{period}"
        if self._last_alert_ids.get(event) == alert_id:
            return
        data = fields if fields is not None else await asyncio.to_thread(self.get_status)
        if await asyncio.to_thread(send_import_alert, event, alert_id, data):
            self._last_alert_ids[event] = alert_id

    async def check_stale_import(self):
        if not os.getenv("SCORE_ALERT_WEBHOOK_URL"):
            return
        status = await asyncio.to_thread(self.get_status)
        if status["import_state"] == "stale":
            await self._notify("import_stale", status["last_successful_import"], status)

    def get_operations_report(self):
        status = self.get_status()
        with SessionLocal() as db:
            return build_report(db, status)

    async def send_weekly_report(self):
        if not os.getenv("SCORE_ALERT_WEBHOOK_URL"):
            return
        report = await asyncio.to_thread(self.get_operations_report)
        week = datetime.now(timezone.utc).isocalendar()
        await self._notify("weekly_report", f"{week.year}-W{week.week:02d}", report)

    async def retrain_model_weekly(self):
        if self._retrain_lock.locked():
            return {"success": False, "status": "already_running"}
        async with self._retrain_lock:
            with job_lease(72619102) as acquired:
                if not acquired:
                    return {"success": False, "status": "already_running"}
                return await self._retrain_model()

    async def _retrain_model(self):
        try:
            from scripts.train_model import train_model
            from services.ai_service import reload_prediction_artifacts

            model, _, _ = await asyncio.to_thread(train_model)
            if model is None:
                raise RuntimeError("Training produced no model")
            version = await asyncio.to_thread(reload_prediction_artifacts)
            self.last_retrain_status = {
                "success": True, "timestamp": datetime.now(timezone.utc).isoformat(), "model_version": version,
            }
        except Exception:
            logger.exception("Could not retrain the model")
            self.last_retrain_status = {"success": False, "timestamp": datetime.now(timezone.utc).isoformat()}
        return self.last_retrain_status

    # Запуск планировщика

    def start(self):
        # Время задано в UTC: матчи восточного побережья США заканчиваются к ~05:00 UTC,
        # поэтому импорт в 10:00 UTC уже содержит финальные счета.
        self.scheduler.add_job(
            self.update_data_daily,
            trigger=daily_trigger(),
            id="daily_data_update",
            name="Daily data update",
            replace_existing=True
        )

        self.scheduler.add_job(
            self.check_stale_import, "interval", hours=1, id="check_stale_import", replace_existing=True,
        )
        self.scheduler.add_job(
            self.send_weekly_report,
            trigger=CronTrigger(day_of_week="mon", hour=11, timezone="UTC"),
            id="weekly_import_report",
            replace_existing=True,
        )

        self.scheduler.add_job(
            self.retrain_model_weekly,
            trigger=retrain_trigger(),
            id="weekly_model_retrain",
            name="Weekly model retraining",
            replace_existing=True
        )

        self.scheduler.start()
        logger.info("Scheduler started")
        logger.info("Daily data update scheduled at 10:00 UTC")
        logger.info("Weekly model retraining scheduled at Sunday 10:30 UTC")

        for job in self.scheduler.get_jobs():
            logger.info(f"Job: {job.name} (ID: {job.id}) - next run: {job.next_run_time}")

    # Остановка планировщика

    def stop(self):
        self.scheduler.shutdown()
        logger.info("Scheduler stopped")

    # Получение статуса последних операций

    def get_status(self):
        freshness = self._get_freshness()
        retrain = self.last_retrain_status
        now = datetime.now(timezone.utc)
        return {
            "last_data_update": self.last_update_status,
            "last_model_retrain": {key: value for key, value in retrain.items() if key != "error"} if retrain else None,
            "next_data_update": daily_trigger().get_next_fire_time(None, now),
            "next_model_retrain": retrain_trigger().get_next_fire_time(None, now),
            "is_running": self.scheduler.running,
            "scheduler_mode": "embedded" if config.RUN_SCHEDULER else "external",
            **freshness,
        }

    def _get_freshness(self):
        """Время последнего успешного импорта, последняя дата матча и отставание в днях.

        Используется freshness-панелью администратора, чтобы заметить устаревание
        данных до обращения пользователя.
        """
        latest_game_date = None
        games_lag_days = None
        try:
            from sqlalchemy import text
            with SessionLocal() as db:
                latest = db.execute(text("""
                    SELECT MAX(game_date) FROM game WHERE pts_home IS NOT NULL AND pts_away IS NOT NULL
                """)).scalar()
            if latest is not None:
                parsed = datetime.fromisoformat(str(latest).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                latest_game_date = parsed.isoformat()
                games_lag_days = max(0, (datetime.now(timezone.utc) - parsed).days)
        except Exception as e:
            logger.warning(f"Freshness query failed: {e}")

        if self.last_successful_import is None or not self.scheduler.running:
            self._load_import_status()

        import_state = "unknown"
        if self.last_update_status and not self.last_update_status["success"]:
            import_state = "failed"
        elif self.last_successful_import:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(self.last_successful_import)
            import_state = "stale" if age.total_seconds() > 26 * 3600 else "fresh"
        return {
            "import_state": import_state,
            "last_successful_import": self.last_successful_import,
            "latest_game_date": latest_game_date,
            "games_lag_days": games_lag_days,
        }

    def _load_import_status(self):
        """Восстанавливает статус планировщика из аудита после перезапуска."""
        from sqlalchemy import text

        try:
            with SessionLocal() as db:
                rows = db.execute(text("""
                    SELECT DISTINCT ON (action) id, action, details
                    FROM audit_logs
                    WHERE entity = 'System' AND action IN ('DATA_UPDATE', 'DATA_UPDATE_FAILED')
                    ORDER BY action, id DESC
                """)).all()
            for row in sorted(rows, key=lambda item: item.id):
                details = json.loads(row.details or "{}")
                timestamp = details.get("timestamp")
                if not timestamp or datetime.fromisoformat(timestamp).tzinfo is None:
                    continue
                success = row.action == "DATA_UPDATE"
                if success:
                    self.last_successful_import = timestamp
                if not self.last_update_status or timestamp > self.last_update_status["timestamp"]:
                    self.last_update_status = {
                        "success": success,
                        "timestamp": timestamp,
                        **{key: details[key] for key in ("updated_results", "new_games", "failed") if key in details},
                    }
        except Exception:
            logger.debug("Could not read previous import status", exc_info=True)

data_updater = DataUpdater()
