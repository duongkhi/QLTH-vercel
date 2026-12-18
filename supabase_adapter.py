"""
supabase_adapter.py
Adapter key-value trên Supabase, table `app_data`.

Public API:
  - get_supabase_client()  / get_client()   → Client
  - load_json_from_db(key)                  → dict
  - save_json_to_db(key, data)              → bool
  - delete_key_from_db(key)                 → bool
  - list_all_keys()                         → list[str]
  - list_keys_with_prefix(prefix)           → list[str]
  - exists_key(key)                         → bool
  - load_many(keys)                         → dict[key, data]
  - filter_profiles_in_db(op, field, value) → list[{'key', 'data'}]
"""
import logging
import os
from typing import Any
from functools import lru_cache

from supabase import Client, create_client

logger = logging.getLogger(__name__)

TABLE = "app_data"

# TTL cache đọc Supabase (giây). Giảm xuống 30s để dữ liệu mới ghi luôn được phản ánh
# nhanh, đồng thời vẫn giảm số lần gọi API cho các đọc lặp lại trong cùng phiên.
CACHE_TTL = 30


# ============================================================
# CLIENT
# ============================================================
@lru_cache(maxsize=1)
def get_supabase_client() -> Client:
    """
    Singleton Supabase client.
    Thứ tự đọc config: env vars.
    """
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")

    if not url or not key:
        raise RuntimeError(
            "Thiếu SUPABASE_URL / SUPABASE_KEY. "
            "Thêm vào biến môi trường."
        )
    return create_client(url, key)


# Alias tương thích với form_templates.py
get_client = get_supabase_client


# ============================================================
# ERROR HELPER
# ============================================================
def _notify(prefix: str, e: Exception) -> None:
    """Log lỗi."""
    logger.error("%s: %s", prefix, e, exc_info=True)


def _clear_read_caches() -> None:
    """Xóa toàn bộ cache đọc để dữ liệu luôn mới ngay sau khi ghi/xóa."""
    try:
        load_json_from_db.cache_clear()
    except Exception:
        pass
    try:
        load_json_from_db_strict.cache_clear()
    except Exception:
        pass
    try:
        list_all_keys.cache_clear()
    except Exception:
        pass
    try:
        list_keys_with_prefix.cache_clear()
    except Exception:
        pass
    try:
        exists_key.cache_clear()
    except Exception:
        pass


# ============================================================
# CRUD key-value
# ============================================================
class SupabaseReadError(RuntimeError):
    """Lỗi đọc Supabase; khác với trường hợp khóa chưa tồn tại."""


def _get_client():
    """Lazy client getter for cached functions."""
    return get_supabase_client()


@lru_cache(maxsize=256)
def load_json_from_db(key: str) -> dict:
    if not key:
        return {}
    try:
        resp = (
            _get_client()
            .table(TABLE)
            .select("data")
            .eq("key", key)
            .execute()
        )
        return resp.data[0]["data"] if resp.data else {}
    except Exception as e:
        _notify(f"Lỗi đọc Supabase key='{key}'", e)
        return {}


@lru_cache(maxsize=256)
def load_json_from_db_strict(key: str) -> dict:
    """Đọc dữ liệu và phát sinh lỗi rõ ràng khi truy vấn thất bại.

    Chỉ trả về {} khi khóa thật sự chưa có bản ghi. Dùng cho các dữ liệu
    không được phép ghi đè khi trạng thái đọc chưa chắc chắn, ví dụ auth_config.
    """
    if not key:
        raise ValueError("Khóa dữ liệu không được để trống.")
    try:
        resp = (
            _get_client()
            .table(TABLE)
            .select("data")
            .eq("key", key)
            .execute()
        )
        return resp.data[0]["data"] if resp.data else {}
    except Exception as e:
        _notify(f"Lỗi đọc nghiêm ngặt Supabase key='{key}'", e)
        raise SupabaseReadError(
            f"Không đọc được dữ liệu bắt buộc từ Supabase: {key}"
        ) from e


def save_json_to_db(key: str, data: dict) -> bool:
    if not key:
        return False
    try:
        (
            _get_client()
            .table(TABLE)
            .upsert({"key": key, "data": data})
            .execute()
        )
        _clear_read_caches()
        return True
    except Exception as e:
        _notify(f"Lỗi ghi Supabase key='{key}'", e)
        return False


def delete_key_from_db(key: str) -> bool:
    if not key:
        return False
    try:
        (
            _get_client()
            .table(TABLE)
            .delete()
            .eq("key", key)
            .execute()
        )
        _clear_read_caches()
        return True
    except Exception as e:
        _notify(f"Lỗi xóa Supabase key='{key}'", e)
        return False


@lru_cache(maxsize=1)
def list_all_keys() -> list:
    try:
        resp = _get_client().table(TABLE).select("key").execute()
        return [r["key"] for r in (resp.data or [])]
    except Exception as e:
        _notify("Lỗi list keys", e)
        return []


@lru_cache(maxsize=128)
def list_keys_with_prefix(prefix: str) -> list:
    """Liệt kê key bắt đầu bằng prefix (dùng LIKE 'prefix%')."""
    if not prefix:
        return list_all_keys()
    try:
        resp = (
            _get_client()
            .table(TABLE)
            .select("key")
            .like("key", f"{prefix}%")
            .execute()
        )
        return [r["key"] for r in (resp.data or [])]
    except Exception as e:
        _notify(f"Lỗi list keys prefix='{prefix}'", e)
        return []


@lru_cache(maxsize=256)
def exists_key(key: str) -> bool:
    if not key:
        return False
    try:
        resp = (
            _get_client()
            .table(TABLE)
            .select("key")
            .eq("key", key)
            .limit(1)
            .execute()
        )
        return bool(resp.data)
    except Exception:
        return False


def load_many(keys: list) -> dict:
    """Load nhiều key trong 1 query. Trả về {key: data}."""
    if not keys:
        return {}
    try:
        resp = (
            _get_client()
            .table(TABLE)
            .select("key, data")
            .in_("key", list(keys))
            .execute()
        )
        return {r["key"]: r["data"] for r in (resp.data or [])}
    except Exception as e:
        _notify("Lỗi load_many", e)
        return {}


# ============================================================
# DYNAMIC FILTER (chat search)
# ============================================================
_ALLOWED_OPS = {
    "eq", "neq", "gt", "gte", "lt", "lte",
    "like", "ilike",
}


def filter_profiles_in_db(operator: str, field: str, value: Any) -> list:
    """
    Truy vấn động trên bảng app_data.

    Args:
        operator: 'eq'|'neq'|'gt'|'gte'|'lt'|'lte'|'like'|'ilike'|'in'|'cs'|'cd'
        field:    JSON path, vd 'data->>ngay_sinh'
        value:    str | number | list

    Returns:
        list[{'key': str, 'data': dict}]  — [] nếu lỗi/rỗng.
    """
    if not operator or not field:
        return []

    op = operator.lower().strip()
    ALLOWED_FIELDS = {"data->>ho_ten", "data->>ngay_sinh", "data->>role"}

    if op in ("cs", "contains") and field not in ALLOWED_FIELDS:
        _notify("Field không hợp lệ", ValueError(field))
        return []

    try:
        client = _get_client()
        query = client.table(TABLE).select("key, data")

        if op == "in":
            vals = value if isinstance(value, (list, tuple)) else [value]
            query = query.in_(field, list(vals))

        elif op in ("cs", "contains"):
            # Whitelist field validation to prevent injection
            if field not in ALLOWED_FIELDS:
                _notify("Field không hợp lệ", ValueError(field))
                return []
            # Nếu là text (->>) → dùng ilike thay vì contains
            # Nếu là mảng/jsonb → giữ nguyên contains
            if "->>" in field:
                query = query.ilike(field, f"%{value}%")
            else:
                query = query.contains(field, value)
        elif op in ("cd", "contained_by"):
            query = query.contained_by(field, value)
        elif op in _ALLOWED_OPS:
            query = getattr(query, op)(field, value)
        else:
            _notify("Toán tử không hỗ trợ", ValueError(op))
            return []

        resp = query.execute()
        return resp.data or []
    except Exception as e:
        _notify(f"Lỗi filter {op} {field}={value!r}", e)
        return []


# ============================================================
# AI SETTINGS
# ============================================================
def get_ai_settings() -> dict:
    """Lấy cấu hình bộ não AI (System Prompt toàn cục)."""
    default = {
        "chat_system_prompt": "Bạn là trợ lý AI chuyên nghiệp, thân thiện và chính xác.",
    }
    data = load_json_from_db("ai_settings")
    return {**default, **data} if data else default


def save_ai_settings(data: dict) -> bool:
    """Lưu cấu hình bộ não AI."""
    return save_json_to_db("ai_settings", data)