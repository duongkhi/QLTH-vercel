# form_templates.py
# Quản lý thư viện biểu mẫu (docx template) trên Supabase.
# Key index: "_form_template_index" -> list[{id, name, category, description, updated_at, file_b64}]
# Key file: "_form_template_{id}" -> {id, name, category, description, file_b64, updated_at}

import json
import base64
import streamlit as st
from datetime import datetime
from supabase_adapter import get_client, load_json_from_db, save_json_to_db, delete_key_from_db

INDEX_KEY = "_form_template_index"
PREFIX = "_form_template_"


def _read_index() -> list:
    data = load_json_from_db(INDEX_KEY)
    if isinstance(data, list):
        return data
    return []


def _write_index(idx: list) -> bool:
    return save_json_to_db(INDEX_KEY, idx)


def list_form_templates() -> list[dict]:
    """Trả về danh sách template (metadata, không kèm file_b64)."""
    idx = _read_index()
    # Bỏ file_b64 để nhẹ
    return [
        {k: v for k, v in t.items() if k != "file_b64"}
        for t in idx
    ]


def get_form_template(template_id: str) -> dict | None:
    """Lấy full template kèm file_b64 theo ID."""
    key = f"{PREFIX}{template_id}"
    return load_json_from_db(key)


def get_template_docx_bytes(template_id: str) -> bytes | None:
    """Lấy nội dung file docx (bytes) của template."""
    tpl = get_form_template(template_id)
    if not tpl:
        return None
    b64 = tpl.get("file_b64", "")
    if not b64:
        return None
    try:
        return base64.b64decode(b64)
    except Exception:
        return None


def save_form_template(name: str, category: str, description: str, file_bytes: bytes) -> tuple[bool, str]:
    """Lưu template mới. Trả về (ok, template_id_or_error)."""
    idx = _read_index()

    # Tạo ID duy nhất
    base_id = "".join(c.lower() for c in name if c.isalnum() or c in "_-")
    base_id = base_id[:40] if base_id else "template"
    tid = base_id
    i = 1
    while any(t["id"] == tid for t in idx):
        tid = f"{base_id}_{i}"
        i += 1

    file_b64 = base64.b64encode(file_bytes).decode("utf-8")
    now = datetime.now().isoformat()

    record = {
        "id": tid,
        "name": name.strip(),
        "category": category.strip(),
        "description": description.strip(),
        "file_b64": file_b64,
        "updated_at": now,
    }

    # Lưu file riêng
    if not save_json_to_db(f"{PREFIX}{tid}", record):
        return False, "Không lưu được file template."

    # Cập nhật index
    idx.append({
        "id": tid,
        "name": name.strip(),
        "category": category.strip(),
        "description": description.strip(),
        "updated_at": now,
    })
    if not _write_index(idx):
        # Rollback file
        delete_key_from_db(f"{PREFIX}{tid}")
        return False, "Không lưu được index."

    return True, tid


def update_form_template(template_id: str, name: str = None, category: str = None,
                         description: str = None, file_bytes: bytes = None) -> bool:
    """Cập nhật template (metadata và/hoặc file)."""
    key = f"{PREFIX}{template_id}"
    record = load_json_from_db(key)
    if not record:
        return False

    changed = False
    if name is not None:
        record["name"] = name.strip()
        changed = True
    if category is not None:
        record["category"] = category.strip()
        changed = True
    if description is not None:
        record["description"] = description.strip()
        changed = True
    if file_bytes is not None:
        record["file_b64"] = base64.b64encode(file_bytes).decode("utf-8")
        changed = True

    if changed:
        record["updated_at"] = datetime.now().isoformat()
        if not save_json_to_db(key, record):
            return False

        # Cập nhật index
        idx = _read_index()
        for t in idx:
            if t["id"] == template_id:
                t["name"] = record["name"]
                t["category"] = record["category"]
                t["description"] = record["description"]
                t["updated_at"] = record["updated_at"]
                break
        if not _write_index(idx):
            return False

    return True


def delete_form_template(template_id: str) -> bool:
    """Xóa template."""
    key = f"{PREFIX}{template_id}"
    if not delete_key_from_db(key):
        return False

    idx = _read_index()
    idx = [t for t in idx if t["id"] != template_id]
    return _write_index(idx)