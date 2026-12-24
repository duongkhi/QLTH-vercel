"""Xác thực JWT và kiểm tra quyền cho API local."""

from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Header, HTTPException

from user_service import compute_allowed_profiles, get_own_profile, load_auth_config

JWT_ALGORITHM = "HS256"
JWT_SECRET = os.environ.get("JWT_SECRET", "").strip() or secrets.token_urlsafe(32)
JWT_EXPIRE_HOURS = int(os.environ.get("JWT_EXPIRE_HOURS", "12"))


def create_access_token(username: str, role: str) -> str:
    expires = datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRE_HOURS)
    return jwt.encode({"sub": username, "role": role, "exp": expires}, JWT_SECRET, algorithm=JWT_ALGORITHM)


def guest_user() -> dict:
    return {
        "role": "guest", "username": "", "allowed_profiles": [], "own_profile": None,
        "user_record": {}, "allowed_tools": [],
    }


def build_user(username: str, record: dict) -> dict:
    safe_record = {key: value for key, value in record.items() if key != "password_hash"}
    return {
        "role": record.get("role", "user"),
        "username": username,
        "allowed_profiles": compute_allowed_profiles(record),
        "own_profile": get_own_profile(record, username),
        "user_record": safe_record,
        "allowed_tools": record.get("allowed_tools") or [],
    }


def get_current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        return guest_user()
    token = authorization.removeprefix("Bearer ").strip()
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return guest_user()
    username = payload.get("sub")
    if not username:
        return guest_user()
    try:
        config = load_auth_config() or {}
    except Exception:
        return guest_user()
    record = config.get("users", {}).get(username)
    return build_user(username, record) if record else guest_user()


def require_login(user: dict = Depends(get_current_user)) -> dict:
    if not user.get("username"):
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để tiếp tục.")
    return user


def require_admin(user: dict = Depends(require_login)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Chỉ quản trị viên mới có quyền thực hiện thao tác này.")
    return user


def has_tool(user: dict, *tools: str) -> bool:
    return user.get("role") == "admin" or bool(set(user.get("allowed_tools") or []).intersection(tools))


def can_salary_management(user: dict) -> bool:
    return user.get("role") in ("admin", "ke_toan") or has_tool(user, "salary")


def can_finance(user: dict) -> bool:
    return user.get("role") in ("admin", "manager") or has_tool(user, "workspace", "finance")


def can_knowledge(user: dict) -> bool:
    return user.get("role") in ("admin", "manager") or has_tool(user, "knowledge")


def can_journal_management(user: dict) -> bool:
    return user.get("role") == "admin" or has_tool(user, "journal_admin")


def require_salary_manager(user: dict = Depends(require_login)) -> dict:
    if not can_salary_management(user):
        raise HTTPException(status_code=403, detail="Bạn không có quyền quản lý dữ liệu lương.")
    return user


def require_finance(user: dict = Depends(require_login)) -> dict:
    if not can_finance(user):
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập tài chính.")
    return user


def require_knowledge(user: dict = Depends(require_login)) -> dict:
    if not can_knowledge(user):
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập tri thức nội bộ.")
    return user


def require_journal_manager(user: dict = Depends(require_login)) -> dict:
    if not can_journal_management(user):
        raise HTTPException(status_code=403, detail="Bạn không có quyền quản lý danh mục khoa học.")
    return user
