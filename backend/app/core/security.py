import json
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.tables import AuditLog, User

security_scheme = HTTPBearer(auto_error=False)

ROLE_LABELS = {
    "super_admin": "系统管理员",
    "dean": "院长",
    "ops_manager": "运营主管",
    "dept_director": "科主任",
    "compliance_auditor": "职能核查员",
}

ROLE_PERMISSIONS = {
    "super_admin": [
        "dashboard:read", "drg:read", "data_center:read", "data_center:write",
        "insurance_audit:read", "tcm:read", "settings:read", "settings:write",
        "users:manage", "audit_logs:read",
    ],
    "dean": [
        "dashboard:read", "drg:read", "data_center:read",
        "insurance_audit:read", "tcm:read", "settings:read",
    ],
    "ops_manager": [
        "dashboard:read", "drg:read", "data_center:read", "data_center:write",
        "insurance_audit:read", "tcm:read", "settings:read", "settings:write",
    ],
    "dept_director": [
        "dashboard:read", "drg:read", "insurance_audit:read", "tcm:read",
    ],
    "compliance_auditor": [
        "dashboard:read", "drg:read", "data_center:read",
        "insurance_audit:read", "tcm:read",
    ],
}


def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_token(user: User, token_type: str = "access") -> str:
    now = datetime.now(timezone.utc)
    if token_type == "refresh":
        exp = now + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    else:
        exp = now + timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "department_id": user.department_id,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录会话已过期，请重新登录")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的认证令牌")


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not credentials or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录系统")
    payload = decode_token(credentials.credentials)
    if payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="令牌类型无效")
    user_id = int(payload["sub"])
    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已被停用")
    return user


def require_roles(*allowed_roles: str) -> Callable:
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"当前角色（{ROLE_LABELS.get(user.role, user.role)}）无权执行此操作",
            )
        return user
    return _checker


def resolve_department_scope(user: User, requested_department_id: Optional[int]) -> Optional[int]:
    """Enforce row-level department isolation for dept_director."""
    if user.role == "dept_director":
        if user.department_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="科主任账号未绑定所属科室，请联系系统管理员配置",
            )
        if requested_department_id is not None and requested_department_id != user.department_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="科主任仅可查看所属科室的数据，禁止跨科查询",
            )
        return user.department_id
    return requested_department_id


def write_audit_log(
    db: Session,
    user: Optional[User],
    action: str,
    resource: str,
    detail: Optional[dict] = None,
    username_override: Optional[str] = None,
) -> None:
    log = AuditLog(
        user_id=user.id if user else None,
        username=user.username if user else (username_override or "anonymous"),
        role=user.role if user else "anonymous",
        action=action,
        resource=resource,
        detail_json=json.dumps(detail, ensure_ascii=False) if detail else None,
    )
    db.add(log)
    db.commit()
