# name_mapping.py
# Đồng bộ tên hiển thị & alias cho tìm kiếm hồ sơ nhanh.
# Lưu trên Supabase key "name_mapping" dưới dạng:
# {profile_key: {"display_name": "...", "display_name_en": "...", "aliases": [...], "aliases_en": [...]}}

from storage import load_json_from_db, save_json_to_db
from security import detect_name_from_data, detect_name_en_from_data, _norm, _strip_diacritics


def _derive_aliases(name: str) -> list[str]:
    """Sinh các alias tìm kiếm từ tên đầy đủ."""
    if not name:
        return []
    aliases = set()
    # Tên gốc
    aliases.add(name.strip())
    # Không dấu
    aliases.add(_strip_diacritics(name))
    # Tách từ, lấy từ đầu + cuối
    parts = name.strip().split()
    if len(parts) >= 2:
        aliases.add(f"{parts[0]} {parts[-1]}")  # Họ + Tên
        aliases.add(f"{parts[-1]} {parts[0]}")  # Tên + Họ
        # Chỉ tên (bỏ họ)
        aliases.add(parts[-1])
    # Viết tắt không dấu
    for a in list(aliases):
        aliases.add(_strip_diacritics(a))
    return list(aliases)


def _build_mapping_for_profile(profile_key: str, profile_data: dict) -> dict:
    """Xây dựng entry mapping cho 1 hồ sơ."""
    vn_name = detect_name_from_data(profile_data) or profile_key
    en_name = detect_name_en_from_data(profile_data) or ""

    return {
        "display_name": vn_name,
        "display_name_en": en_name,
        "aliases": _derive_aliases(vn_name),
        "aliases_en": _derive_aliases(en_name),
    }


def update_name_mapping_from_profile(profile_key: str, profile_data: dict) -> None:
    """Cập nhật mapping cho 1 hồ sơ (gọi khi save hồ sơ)."""
    mapping = load_json_from_db("name_mapping") or {}
    mapping[profile_key] = _build_mapping_for_profile(profile_key, profile_data)
    save_json_to_db("name_mapping", mapping)


def sync_name_mapping(profile_keys: list[str]) -> None:
    """Đồng bộ mapping cho nhiều hồ sơ (dùng khi admin import/batch)."""
    mapping = load_json_from_db("name_mapping") or {}
    for pk in profile_keys:
        data = load_json_from_db(pk) or {}
        if data:
            mapping[pk] = _build_mapping_for_profile(pk, data)
    save_json_to_db("name_mapping", mapping)


def load_name_mapping() -> dict:
    """Lấy toàn bộ mapping từ Supabase."""
    return load_json_from_db("name_mapping") or {}


def get_display_name(profile_key: str, mapping: dict | None = None) -> str | None:
    """Lấy tên hiển thị tiếng Việt của hồ sơ."""
    if mapping is None:
        mapping = load_name_mapping()
    info = mapping.get(profile_key, {})
    return info.get("display_name")


def get_display_name_en(profile_key: str, mapping: dict | None = None) -> str | None:
    """Lấy tên hiển thị tiếng Anh của hồ sơ."""
    if mapping is None:
        mapping = load_name_mapping()
    info = mapping.get(profile_key, {})
    return info.get("display_name_en")