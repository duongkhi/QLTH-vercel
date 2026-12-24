"""Quyền riêng tư và thao tác hồ sơ cho giao diện JavaScript."""

from __future__ import annotations

import base64
from datetime import datetime

from profile_service import merge_and_save
from security import detect_name_from_data
from storage import (
    get_all_existing_profiles,
    load_name_mapping,
    load_user_profile,
    save_user_profile,
)
from supabase_adapter import load_many

DEFAULT_PUBLIC_FIELDS = {
    "ho_va_ten", "ho_ten", "full_name", "hoc_ham", "hoc_vi",
    "chuc_vu", "don_vi_cong_tac_con", "don_vi", "don_vi_cong_tac", "email",
    "linh_vuc", "huong_nghien_cuu", "de_tai", "cong_bo", "bai_bao",
    "san_pham_khoa_hoc", "giai_thuong",
}
ALWAYS_PUBLIC_FIELDS = {"ho_va_ten", "ho_ten", "full_name"}


def public_profile(data: dict) -> dict:
    """Chỉ trả các trường được chủ hồ sơ cho phép công khai."""
    configured = data.get("_public_fields")
    public_fields = set(configured) if isinstance(configured, list) else set(DEFAULT_PUBLIC_FIELDS)
    public_fields.update(ALWAYS_PUBLIC_FIELDS)
    result = {key: value for key, value in data.items() if key in public_fields}
    if data.get("_avatar_b64"):
        result["_avatar_b64"] = data["_avatar_b64"]
        result["_avatar_mime"] = data.get("_avatar_mime", "image/png")
    return result


def can_edit_profile(user: dict, profile_key: str) -> bool:
    return user.get("role") == "admin" or bool(
        user.get("username") and user.get("own_profile") == profile_key
    )


def list_profile_cards() -> list[dict]:
    keys = get_all_existing_profiles()
    mapping = load_name_mapping()
    records = load_many(keys)
    cards = []
    for key in keys:
        data = records.get(key) or {}
        if not isinstance(data, dict) or not data:
            continue
        public = public_profile(data)
        name = (
            detect_name_from_data(public)
            or mapping.get(key, {}).get("display_name")
            or key
        )
        cards.append({
            "key": key,
            "ho_va_ten": name,
            "hoc_ham": public.get("hoc_ham") or "",
            "hoc_vi": public.get("hoc_vi") or "",
            "chuc_vu": public.get("chuc_vu") or "",
            "don_vi": public.get("don_vi_cong_tac_con") or public.get("don_vi_cong_tac") or public.get("don_vi") or "",
            "avatar": public.get("_avatar_b64") or "",
            "avatar_mime": public.get("_avatar_mime") or "image/png",
            "so_bai_bao": len(public.get("bai_bao_cong_bo") or public.get("cong_bo") or public.get("bai_bao") or []),
        })
    return sorted(cards, key=lambda item: item["ho_va_ten"].casefold())


def get_public_profile(profile_key: str) -> dict | None:
    data = load_user_profile(profile_key)
    if not data:
        return None
    return {"key": profile_key, "data": public_profile(data), "can_edit": False}


def get_editable_profile(user: dict, profile_key: str) -> dict | None:
    if not can_edit_profile(user, profile_key):
        return None
    data = load_user_profile(profile_key)
    return {"key": profile_key, "data": data, "can_edit": True}


def update_profile(user: dict, profile_key: str, patch: dict, overwrite: bool = False) -> tuple[dict, dict]:
    if not can_edit_profile(user, profile_key):
        raise PermissionError("Bạn không có quyền sửa hồ sơ này.")
    if not isinstance(patch, dict):
        raise ValueError("Dữ liệu hồ sơ phải là một đối tượng JSON.")
    safe_patch = {key: value for key, value in patch.items() if key not in {"password_hash", "role", "allowed_tools"}}
    return merge_and_save(profile_key, safe_patch, overwrite=overwrite)


def save_avatar(user: dict, profile_key: str, content: bytes, mime_type: str) -> bool:
    if not can_edit_profile(user, profile_key):
        raise PermissionError("Bạn không có quyền sửa ảnh hồ sơ này.")
    if len(content) > 5 * 1024 * 1024:
        raise ValueError("Ảnh đại diện không được lớn hơn 5 MB.")
    if mime_type not in ("image/png", "image/jpeg"):
        raise ValueError("Chỉ hỗ trợ ảnh PNG hoặc JPEG.")
    data = load_user_profile(profile_key) or {}
    data["_avatar_b64"] = base64.b64encode(content).decode("ascii")
    data["_avatar_mime"] = mime_type
    data["_updated_at"] = datetime.now().isoformat()
    return save_user_profile(profile_key, data)


def update_product(
    user: dict,
    profile_key: str,
    source_key: str,
    item: dict,
    index: int | None = None,
) -> tuple[bool, str]:
    """Thêm hoặc sửa một sản phẩm trong danh sách thuộc hồ sơ."""
    if not can_edit_profile(user, profile_key):
        raise PermissionError("Bạn không có quyền sửa sản phẩm này.")
    allowed_sources = {
        "de_tai", "bai_bao_cong_bo", "cong_bo", "bai_bao", "cong_trinh",
        "van_bang_shtt", "san_pham_khoa_hoc", "lich_lam_viec",
    }
    if source_key not in allowed_sources or not isinstance(item, dict):
        raise ValueError("Loại sản phẩm hoặc dữ liệu không hợp lệ.")
    data = load_user_profile(profile_key) or {}
    items = data.get(source_key, [])
    if not isinstance(items, list):
        items = []
    if index is None:
        items.append(item)
    elif 0 <= index < len(items):
        items[index] = {**items[index], **item} if isinstance(items[index], dict) else item
    else:
        raise ValueError("Vị trí sản phẩm không hợp lệ.")
    data[source_key] = items
    return save_user_profile(profile_key, data), "Đã lưu sản phẩm."


def delete_product(user: dict, profile_key: str, source_key: str, index: int) -> bool:
    if not can_edit_profile(user, profile_key):
        raise PermissionError("Bạn không có quyền xóa sản phẩm này.")
    data = load_user_profile(profile_key) or {}
    items = data.get(source_key, [])
    if not isinstance(items, list) or not 0 <= index < len(items):
        return False
    items.pop(index)
    data[source_key] = items
    return save_user_profile(profile_key, data)
