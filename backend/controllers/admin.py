# backend/controllers/admin.py
from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.orm import Session
from sqlalchemy import text
from datetime import datetime
from uuid import uuid4
from typing import List

from database import get_db
from services.audit_service import AuditService
from services.redis_service import redis_service
from middleware.auth import require_admin
import schemas

router = APIRouter()

# Блокировка/Разблокировка пользователя
@router.put("/users/{user_id}/block")
async def toggle_user_block(
        user_id: int,
        request: Request,
        db: Session = Depends(get_db)
):
    await require_admin(request)

    try:
        body = await request.json()
        is_blocked = bool(body.get("isBlocked", body.get("is_blocked", False)))

        current_user = await require_admin(request)
        if current_user.user_id == user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot block your own account"
            )

        target = db.execute(
            text("SELECT id, email, name, username, role, is_blocked, created_at FROM users WHERE id = :user_id"),
            {"user_id": user_id}
        ).fetchone()

        if not target:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User was not found"
            )

        target_data = dict(target._mapping)
        if target_data.get("role") == "admin" and is_blocked:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="An administrator cannot block another administrator"
            )

        # Обновляем статус в БД
        db.execute(
            text("UPDATE users SET is_blocked = :is_blocked WHERE id = :user_id"),
            {"is_blocked": is_blocked, "user_id": user_id}
        )
        db.commit()

        # Если пользователь заблокирован - отзываем все его токены
        if is_blocked and redis_service.is_available():
            redis_service.revoke_all_user_tokens(user_id)
            print(f"✅ Все токены пользователя {user_id} отозваны")

        # Получаем обновленного пользователя
        result = db.execute(
            text("SELECT id, email, name, username, role, is_blocked, created_at FROM users WHERE id = :user_id"),
            {"user_id": user_id}
        ).fetchone()

        if not result:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User was not found"
            )

        user_data = dict(result._mapping)

        # Логируем действие
        audit = AuditService(db)
        audit.log(
            user_id=current_user.user_id,
            action="BLOCK_USER" if is_blocked else "UNBLOCK_USER",
            entity="User",
            entity_id=user_id,
            details={"user_id": user_id, "email": user_data["email"], "tokens_revoked": is_blocked},
            ip_address=request.client.host if request.client else None
        )

        return schemas.UserResponse(
            id=user_data["id"],
            email=user_data["email"],
            name=user_data.get("name") or user_data.get("username") or user_data["email"],
            role=user_data["role"],
            created_at=user_data["created_at"],
            is_blocked=user_data["is_blocked"]
        )

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error toggling user block: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error updating user: {str(e)}"
        )


# Получение статистики админ панели
@router.get("/stats")
async def get_admin_stats(
        request: Request,
        db: Session = Depends(get_db)
):
    await require_admin(request)

    try:
        total_users = db.execute(text("SELECT COUNT(*) FROM users")).scalar()
        total_teams = db.execute(text("SELECT COUNT(*) FROM team")).scalar()
        total_players = db.execute(text("SELECT COUNT(*) FROM players")).scalar()
        total_matches = db.execute(text("SELECT COUNT(*) FROM game")).scalar()
        total_predictions = db.execute(text("SELECT COUNT(*) FROM predictions")).scalar()

        def check_table_exists(table_name: str) -> bool:
            try:
                result = db.execute(
                    text("SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = :table_name)"),
                    {"table_name": table_name}
                ).scalar()
                return result
            except:
                return False

        total_backups = db.execute(text("SELECT COUNT(*) FROM backups")).scalar() if check_table_exists("backups") else 0

        accuracy = None
        try:
            from services.ai_service import AIService
            model_stats = await AIService(db).get_model_stats()
            accuracy = model_stats.get("accuracy")
        except Exception as e:
            print(f"Error getting live model accuracy for admin stats: {e}")

        last_backup_at = None
        if check_table_exists("backups"):
            result = db.execute(text("""
                SELECT created_at FROM backups 
                ORDER BY created_at DESC 
                LIMIT 1
            """)).fetchone()
            if result:
                last_backup_at = result[0].isoformat() if result[0] else None

        return {
            "totalUsers": total_users or 0,
            "totalTeams": total_teams or 0,
            "totalPlayers": total_players or 0,
            "totalMatches": total_matches or 0,
            "totalPredictions": total_predictions or 0,
            "totalBackups": total_backups or 0,
            "accuracy": accuracy,
            "lastBackupAt": last_backup_at
        }

    except Exception as e:
        print(f"Error getting admin stats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error getting stats: {str(e)}"
        )


@router.get("/users", response_model=List[schemas.UserResponse])
async def get_all_users(
        request: Request,
        db: Session = Depends(get_db)
):
    await require_admin(request)

    try:
        result = db.execute(text("""
            SELECT id, email, name, username, role, is_blocked, created_at 
            FROM users 
            ORDER BY id
        """)).fetchall()

        users = []
        for row in result:
            user_data = dict(row._mapping)
            users.append(schemas.UserResponse(
                id=user_data["id"],
                email=user_data["email"],
                name=user_data.get("name") or user_data.get("username") or user_data["email"],
                role=user_data["role"],
                created_at=user_data["created_at"],
                is_blocked=user_data["is_blocked"]
            ))

        return users

    except Exception as e:
        print(f"Error getting users: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error getting users: {str(e)}"
        )


# Получение логов аудита
@router.get("/logs", response_model=List[schemas.AuditLogResponse])
async def get_audit_logs(
        request: Request,
        limit: int = 100,
        db: Session = Depends(get_db)
):
    await require_admin(request)

    try:
        audit = AuditService(db)
        logs = audit.get_all_logs(limit=limit)
        return logs

    except Exception as e:
        print(f"Error getting audit logs: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error getting logs: {str(e)}"
        )


@router.post("/backup")
async def create_backup(
        request: Request,
        db: Session = Depends(get_db)
):
    admin = await require_admin(request)

    try:
        def check_table_exists(table_name: str) -> bool:
            try:
                result = db.execute(
                    text("SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = :table_name)"),
                    {"table_name": table_name}
                ).scalar()
                return result
            except:
                return False

        if not check_table_exists("backups"):
            db.execute(text("""
                CREATE TABLE IF NOT EXISTS backups (
                    id SERIAL PRIMARY KEY,
                    filename VARCHAR(255) NOT NULL,
                    size INTEGER,
                    type VARCHAR(50) DEFAULT 'manual',
                    status VARCHAR(50) DEFAULT 'completed',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """))
            db.commit()

        teams = db.execute(text("SELECT * FROM team")).fetchall()
        matches = db.execute(text("SELECT * FROM game ORDER BY game_date DESC NULLS LAST, game_id LIMIT 1000")).fetchall()

        backup_data = {
            "teams": [dict(row._mapping) for row in teams],
            "matches": [dict(row._mapping) for row in matches],
            "created_at": datetime.now().isoformat(),
            "version": "2.0",
        }

        import json
        import os

        backup_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "backups")
        os.makedirs(backup_dir, exist_ok=True)

        filename = f"backup_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex}.json"
        filepath = os.path.join(backup_dir, filename)

        with open(filepath, 'x', encoding='utf-8') as f:
            json.dump(backup_data, f, ensure_ascii=False, indent=2, default=str)

        file_size = os.path.getsize(filepath)

        result = db.execute(
            text("""
                INSERT INTO backups (filename, size, type, status, created_at)
                VALUES (:filename, :size, :type, :status, :created_at)
                RETURNING id
            """),
            {
                "filename": filename,
                "size": file_size,
                "type": "manual",
                "status": "completed",
                "created_at": datetime.now()
            }
        )
        db.commit()

        backup_id = result.scalar()

        audit = AuditService(db)
        audit.log(
            user_id=admin.user_id,
            action="CREATE_BACKUP",
            entity="Backup",
            entity_id=backup_id,
            details={"filename": filename, "size": file_size},
            ip_address=request.client.host if request.client else None
        )

        return {
            "id": str(backup_id),
            "filename": filename,
            "size": file_size,
            "type": "manual",
            "status": "completed",
            "createdAt": datetime.now().isoformat()
        }

    except Exception as e:
        db.rollback()
        print(f"Error creating backup: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create snapshot"
        )

# Получение списка бэкапов

@router.get("/backups", response_model=List[schemas.BackupResponse])
async def get_backups(
        request: Request,
        db: Session = Depends(get_db)
):
    await require_admin(request)

    try:
        result = db.execute(text("""
            SELECT id, filename, size, type, status, created_at
            FROM backups
            ORDER BY created_at DESC
        """)).fetchall()

        backups = []
        for row in result:
            data = dict(row._mapping)
            backups.append({
                "id": str(data["id"]),
                "filename": data["filename"],
                "size": data["size"],
                "type": data["type"],
                "status": data["status"],
                "createdAt": data["created_at"].isoformat() if data["created_at"] else None
            })

        return backups

    except Exception as e:
        print(f"Error getting backups: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not list snapshots"
        )

@router.post("/restore/{backup_id}")
async def restore_backup(backup_id: int, request: Request):
    await require_admin(request)
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="JSON snapshots are partial. Restore from a PostgreSQL backup on staging.",
    )
