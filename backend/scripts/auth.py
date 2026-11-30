from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any
import jwt
import uuid
import bcrypt

# Единый источник JWT-секрета и срока жизни токена — config.py (только окружение, fail-closed).
from config import config

JWT_SECRET = config.JWT_SECRET

def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode('utf-8'), salt)
    return hashed.decode('utf-8')

def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(
            plain_password.encode('utf-8'),
            hashed_password.encode('utf-8')
        )
    except Exception as e:
        print(f"Ошибка проверки пароля: {e}")
        return False

# Парсинг данных из базы

class TokenPayload:
    def __init__(self, user_id: int, email: str, role: str):
        self.user_id = user_id
        self.email = email
        self.role = role

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sub": str(self.user_id),
            "email": self.email,
            "role": self.role
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'TokenPayload':
        return cls(
            user_id=int(data.get("sub", 0)),
            email=data.get("email", ""),
            role=data.get("role", "user")
        )

# Генерация JWT

def generate_token(payload: TokenPayload) -> str:

    to_encode = payload.to_dict()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=config.JWT_TTL_MINUTES)
    # iat нужен для отзыва всех токенов пользователя (/logout-all);
    # jti — уникальный идентификатор токена для точечного отзыва.
    to_encode.update({
        "exp": expire,
        "iat": now,
        "jti": str(uuid.uuid4()),
    })
    encoded_jwt = jwt.encode(to_encode, JWT_SECRET, algorithm="HS256")
    return encoded_jwt

# Проверка JWT

def verify_token(token: str) -> Optional[TokenPayload]:
    try:
        payload = jwt.decode(
            token, JWT_SECRET, algorithms=["HS256"], options={"require": ["sub", "iat", "exp"]},
        )
        if not 0 < int(payload["exp"]) - int(payload["iat"]) <= 86400:
            return None
        return TokenPayload.from_dict(payload)
    except (jwt.PyJWTError, TypeError, ValueError):
        return None
