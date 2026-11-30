import redis
from collections import OrderedDict
from hashlib import sha256
import json
import logging
from threading import Lock
from time import monotonic
from typing import Optional, Any, Dict, List
from datetime import datetime, timedelta
from config import config

logger = logging.getLogger(__name__)
RATE_WINDOW = """
local attempts = redis.call('INCR', KEYS[1])
local ttl = redis.call('TTL', KEYS[1])
if ttl < 0 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
    ttl = tonumber(ARGV[1])
end
return {attempts, ttl}
"""

class RedisService:

    def __init__(self):
        self.client = None
        self._local_limits = OrderedDict()
        self._rate_lock = Lock()
        self._connect()

    # Подключается к Redis
    def _connect(self):
        try:
            self.client = redis.Redis(
                host=config.REDIS_HOST,
                port=config.REDIS_PORT,
                password=config.REDIS_PASSWORD if config.REDIS_PASSWORD else None,
                db=config.REDIS_DB,
                decode_responses=True,
                socket_connect_timeout=5,
                socket_timeout=5
            )
            self.client.ping()
            logger.info(f" Redis успешно подключен на {config.REDIS_HOST}:{config.REDIS_PORT}")
        except Exception as e:
            logger.warning(f"️ Ошибка подключения Redis {e}. Запуск без Redis.")
            # The connection pool retries on the next request.
            return

    # Проверяет доступность Redis
    def is_available(self) -> bool:
        if not self.client:
            return False
        try:
            self.client.ping()
            return True
        except:
            return False

    # Добавляет токен в черный список
    def blacklist_token(self, token: str, expires_in: int = 604800) -> bool:
        if not self.is_available():
            return False
        try:
            key = f"blacklist:v2:{sha256(token.encode()).hexdigest()}"
            self.client.setex(key, expires_in, "1")
            logger.info("Token blacklisted")
            return True
        except Exception as e:
            logger.error(f"Error blacklisting token: {e}")
            return False

    # Проверяет есть ли токен в черном списке
    def is_token_blacklisted(self, token: str) -> bool:
        if not self.is_available():
            return False
        try:
            key = f"blacklist:v2:{sha256(token.encode()).hexdigest()}"
            return self.client.exists(key, f"blacklist:{token}") > 0
        except Exception as e:
            logger.error(f"Error checking blacklist: {e}")
            return False

    # Отзывает все токены пользователя
    def revoke_all_user_tokens(self, user_id: int, expires_in: int = 604800) -> bool:
        if not self.is_available():
            return False
        try:
            key = f"user_tokens_revoked:{user_id}"
            self.client.setex(key, expires_in, str(datetime.now().timestamp()))
            logger.info(f"All tokens revoked for user {user_id}")
            return True
        except Exception as e:
            logger.error(f"Error revoking user tokens: {e}")
            return False

    # Проверяет не были ли отозваны токены пользователя после выдачи токена
    def is_user_tokens_revoked(self, user_id: int, token_issued_at: float) -> bool:
        if not self.is_available():
            return False
        try:
            key = f"user_tokens_revoked:{user_id}"
            revoked_at = self.client.get(key)
            if revoked_at:
                return token_issued_at < float(revoked_at)
            return False
        except Exception as e:
            logger.error(f"Error checking user tokens revoked: {e}")
            return False

    # Проверяет лимит запросов
    def check_rate_limit(self, key: str, limit: int = 5, period: int = 60) -> tuple:
        if self.client:
            try:
                count, ttl = self.client.eval(RATE_WINDOW, 1, f"rate_limit:{key}", period)
                return count <= limit, max(0, limit - count), ttl
            except redis.RedisError:
                logger.warning("Redis unavailable for rate limiting")
        now = monotonic()
        with self._rate_lock:
            count, expiry = self._local_limits.get(key, (0, now))
            if expiry <= now:
                count, expiry = 0, now + period
            count += 1
            self._local_limits[key] = (count, expiry)
            self._local_limits.move_to_end(key)
            if len(self._local_limits) > 4096:
                self._local_limits.popitem(last=False)
        return count <= limit, max(0, limit - count), max(1, int(expiry - now))

    # Сбрасывает лимит запросов для ключа
    def reset_rate_limit(self, key: str) -> bool:
        with self._rate_lock:
            self._local_limits.pop(key, None)
        if not self.is_available():
            return False
        try:
            redis_key = f"rate_limit:{key}"
            self.client.delete(redis_key)
            return True
        except Exception as e:
            logger.error(f"Error resetting rate limit: {e}")
            return False

    # Получает данные из кеша
    def get(self, key: str) -> Optional[Any]:
        if not self.is_available():
            return None
        try:
            data = self.client.get(key)
            if data:
                return json.loads(data)
            return None
        except Exception as e:
            logger.error(f"Error getting from cache: {e}")
            return None

    # Сохраняет данные в кеш
    def set(self, key: str, value: Any, expire: int = 300) -> bool:
        if not self.is_available():
            return False
        try:
            self.client.setex(key, expire, json.dumps(value, default=str))
            return True
        except Exception as e:
            logger.error(f"Error setting cache: {e}")
            return False

    # Удаляет данные из кеша
    def delete(self, key: str) -> bool:
        if not self.is_available():
            return False
        try:
            self.client.delete(key)
            return True
        except Exception as e:
            logger.error(f"Error deleting from cache: {e}")
            return False

    # Очищает ключи по шаблону
    def clear_pattern(self, pattern: str) -> int:
        if not self.is_available():
            return 0
        try:
            keys = self.client.keys(pattern)
            if keys:
                return self.client.delete(*keys)
            return 0
        except Exception as e:
            logger.error(f"Error clearing pattern: {e}")
            return 0

    # Сохраняет сессию пользователя
    def save_user_session(self, user_id: int, token: str, expires_in: int = 604800) -> bool:
        if not self.is_available():
            return False
        try:
            digest = sha256(token.encode()).hexdigest()
            key = f"session:{user_id}:{digest}"
            self.client.setex(key, expires_in, digest)
            return True
        except Exception as e:
            logger.error(f"Error storing user session: {e}")
            return False

    # Получает все сессии пользователя
    def get_user_sessions(self, user_id: int) -> List[str]:
        if not self.is_available():
            return []
        try:
            keys = self.client.keys(f"session:{user_id}:*")
            sessions = []
            for key in keys:
                token = self.client.get(key)
                if token:
                    sessions.append(token)
            return sessions
        except Exception as e:
            logger.error(f"Error getting user sessions: {e}")
            return []

    # Отзывает сессию пользователя
    def revoke_user_session(self, user_id: int, token_prefix: str) -> bool:
        if not self.is_available():
            return False
        try:
            key = f"session:{user_id}:{token_prefix}"
            self.client.delete(key)
            return True
        except Exception as e:
            logger.error(f"Error revoking user session: {e}")
            return False


# Создает глобальный экземпляр
redis_service = RedisService()
