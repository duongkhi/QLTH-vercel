"""API tài chính, khoa học, tri thức, quản trị và chat."""

from __future__ import annotations

import base64
import re
from types import SimpleNamespace

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api_security import (
    get_current_user,
    has_tool,
    require_admin,
    require_finance,
    require_journal_manager,
    require_knowledge,
    require_login,
)
from chat_service import chat_with_ai, load_chat_history, save_chat_history
from config import SYSTEM_TOOLS, UserContext
from finance_service import (
    add_single_project,
    add_transaction,
    delete_single_project,
    delete_transaction,
    get_project_metrics,
    get_visible_project_ids,
    load_finance_data,
    update_single_project,
    validate_and_import_excel,
)
from form_templates import (
    delete_form_template,
    get_template_docx_bytes,
    list_form_templates,
    save_form_template,
)
from journal_service import delete_journal, load_journal_catalog, read_uploaded_file, upsert_journal_catalog
from knowledge_service import extract_all_rules_from_pdf
from name_mapping import get_display_name
from security import _strip_diacritics
from skill_manager import (
    create_skill,
    delete_skill,
    ensure_quan_ly_lich_lam_viec_skill,
    ensure_quan_ly_tai_lieu_bien_dong_skill,
    ensure_statistics_skill,
    ensure_tao_bang_luong_thang_m20_skill,
    generate_skill_from_request,
    get_user_skill_tree,
    load_skills_registry,
    run_skill,
    update_skill,
)
from storage import get_all_existing_profiles, load_user_profile, save_user_profile
from supabase_adapter import (
    delete_key_from_db,
    get_ai_settings,
    list_all_keys,
    list_keys_with_prefix,
    load_json_from_db,
    save_ai_settings,
    save_json_to_db,
)
from tool_registry import _thong_ke_bai_bao_impl
from user_service import (
    admin_create_user,
    admin_delete_user,
    admin_reset_password,
    admin_update_user,
    load_auth_config,
    validate_username,
)

router = APIRouter(prefix="/api")


class ChatPayload(BaseModel):
    message: str
    history: list[dict] = Field(default_factory=list)


# ---------- Tài chính ----------
def _finance_context(user: dict) -> UserContext:
    return UserContext(
        username=user.get("username", ""), record=user.get("user_record") or {},
        role=user.get("role", "guest"), own_profile=user.get("own_profile"),
        allowed_profiles=user.get("allowed_profiles") or [], allowed_tools=user.get("allowed_tools") or [],
        is_power=user.get("role") in ("admin", "manager"),
    )


def _visible_finance(user: dict) -> tuple[dict, dict, list]:
    projects, disbursements, transactions = load_finance_data()
    visible = get_visible_project_ids(_finance_context(user), projects)
    if visible is None:
        return projects, disbursements, transactions
    allowed = set(visible)
    return (
        {key: value for key, value in projects.items() if key in allowed},
        {key: value for key, value in disbursements.items() if key in allowed},
        [item for item in transactions if item.get("project_id") in allowed],
    )


@router.get("/finance")
def get_finance(user: dict = Depends(require_finance)):
    projects, disbursements, transactions = _visible_finance(user)
    metrics = {key: get_project_metrics(key, project, disbursements.get(key, {})) for key, project in projects.items()}
    return {
        "projects": projects, "disbursements": disbursements, "transactions": transactions,
        "metrics": metrics, "can_manage": user.get("role") in ("admin", "manager"),
    }


@router.post("/finance/projects")
def create_project(payload: dict = Body(...), user: dict = Depends(require_finance)):
    if user.get("role") not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Chỉ Admin/Quản lý mới được thêm đề tài.")
    ok, message = add_single_project(
        str(payload.get("id") or ""), str(payload.get("name") or ""), str(payload.get("pi") or ""),
        str(payload.get("group") or ""), payload.get("total_budget") or 0,
        unit=str(payload.get("unit") or "Viện Vật lý"), duration=str(payload.get("duration") or ""),
        task_type=str(payload.get("task_type") or ""), allocated_budget=payload.get("allocated_budget") or 0,
        actual_budget=payload.get("actual_budget") or 0,
        budget_file_name=str(payload.get("budget_file_name") or ""),
        budget_file_b64=str(payload.get("budget_file_b64") or ""),
    )
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message}


@router.put("/finance/projects/{project_id}")
def edit_project(project_id: str, payload: dict = Body(...), user: dict = Depends(require_finance)):
    if user.get("role") not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Chỉ Admin/Quản lý mới được sửa đề tài.")
    ok, message = update_single_project(project_id, payload)
    if not ok:
        raise HTTPException(status_code=404, detail=message)
    return {"message": message}


@router.delete("/finance/projects/{project_id}")
def remove_project(project_id: str, user: dict = Depends(require_finance)):
    if user.get("role") not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Chỉ Admin/Quản lý mới được xóa đề tài.")
    if not delete_single_project(project_id):
        raise HTTPException(status_code=400, detail="Không xóa được đề tài.")
    return {"message": "Đã xóa đề tài."}


@router.post("/finance/import")
async def import_finance(file: UploadFile = File(...), user: dict = Depends(require_finance)):
    if user.get("role") not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Chỉ Admin/Quản lý mới được nạp Excel.")
    ok, message = validate_and_import_excel(await file.read(), file.filename or "")
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message}


@router.post("/finance/transactions")
def create_transaction(payload: dict = Body(...), user: dict = Depends(require_finance)):
    projects, _, _ = _visible_finance(user)
    if payload.get("project_id") not in projects:
        raise HTTPException(status_code=403, detail="Bạn không có quyền thêm chứng từ cho đề tài này.")
    ok, message = add_transaction(payload)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message}


@router.delete("/finance/transactions/{transaction_id}")
def remove_transaction(transaction_id: str, user: dict = Depends(require_finance)):
    if user.get("role") not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Chỉ Admin/Quản lý mới được xóa chứng từ.")
    if not delete_transaction(transaction_id):
        raise HTTPException(status_code=400, detail="Không xóa được chứng từ.")
    return {"message": "Đã xóa chứng từ."}


@router.get("/finance/budget/{project_id}")
def download_budget(project_id: str, user: dict = Depends(require_finance)):
    projects, _, _ = _visible_finance(user)
    project = projects.get(project_id)
    if not project or not project.get("budget_file_b64"):
        raise HTTPException(status_code=404, detail="Không có file dự toán cho đề tài này.")
    try:
        content = base64.b64decode(project["budget_file_b64"], validate=True)
    except Exception:
        raise HTTPException(status_code=500, detail="File dự toán đã lưu bị lỗi mã hóa.")
    filename = project.get("budget_file_name") or f"du_toan_{project_id}.bin"
    media_type = "application/pdf" if filename.lower().endswith(".pdf") else "application/octet-stream"
    return Response(content=content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---------- Công bố và danh mục khoa học ----------
@router.get("/journal/publications")
def get_publications(from_year: int | None = None, to_year: int | None = None, unit: str = "", person: str = "", export_excel: bool = False):
    profiles = get_all_existing_profiles()
    context = {
        "load_profile": load_user_profile,
        "get_name": lambda key: get_display_name(key) or key,
        "allowed_profiles": profiles,
    }
    result = _thong_ke_bai_bao_impl(
        {"from_year": from_year, "to_year": to_year, "unit": unit, "person": person, "export_excel": export_excel},
        context,
    )
    excel = result.pop("_excel_bytes", None)
    if excel:
        result["excel_base64"] = base64.b64encode(excel).decode("ascii")
        result["filename"] = f"{result.get('download_token', 'thong_ke_bai_bao')}.xlsx"
    return result


@router.get("/journal/catalog")
def search_catalog(q: str = "", limit: int = 50, user: dict = Depends(require_journal_manager)):
    query = _strip_diacritics(q.strip()).casefold()
    if len(query) < 2:
        return {"results": [], "message": "Nhập ít nhất 2 ký tự để tìm kiếm."}
    limit = max(1, min(limit, 100))
    results = []
    for entry_id, entry in load_journal_catalog().items():
        if not isinstance(entry, dict):
            continue
        haystack = _strip_diacritics(" ".join(str(entry.get(field) or "") for field in ("journal_name", "source_title", "issn", "isbn", "doi"))).casefold()
        if query in haystack:
            results.append({**entry, "_id": entry_id})
            if len(results) >= limit:
                break
    return {"results": results, "count": len(results)}


@router.post("/journal/catalog")
def add_catalog_entries(payload: dict = Body(...), user: dict = Depends(require_journal_manager)):
    entries = payload.get("entries") or []
    if not isinstance(entries, list) or not entries:
        raise HTTPException(status_code=400, detail="Không có dữ liệu danh mục để lưu.")
    added, updated = upsert_journal_catalog(entries)
    if not added and not updated:
        raise HTTPException(status_code=500, detail="Không lưu được danh mục.")
    return {"added": added, "updated": updated, "message": "Đã lưu danh mục."}


@router.post("/journal/catalog/upload")
async def upload_catalog(file: UploadFile = File(...), user: dict = Depends(require_journal_manager)):
    content = await file.read()
    filename = file.filename or "catalog"
    if not filename.lower().endswith((".csv", ".xlsx", ".xls", ".docx")):
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ CSV, XLSX, XLS hoặc DOCX.")
    uploaded = SimpleNamespace(name=filename, getvalue=lambda: content)
    frame = read_uploaded_file(uploaded)
    entries = frame.fillna("").to_dict(orient="records")
    added, updated = upsert_journal_catalog(entries)
    files = load_json_from_db("uploaded_catalog_files") or []
    if filename not in files:
        files.append(filename)
        save_json_to_db("uploaded_catalog_files", files)
    return {"added": added, "updated": updated, "rows": len(entries), "message": "Đã nạp danh mục."}


@router.delete("/journal/catalog/{entry_id:path}")
def remove_catalog_entry(entry_id: str, user: dict = Depends(require_journal_manager)):
    if not delete_journal(entry_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy mục danh mục.")
    return {"message": "Đã xóa mục danh mục."}


# ---------- Tri thức nội bộ ----------
@router.get("/knowledge")
def get_knowledge(user: dict = Depends(require_knowledge)):
    documents = []
    for key in list_keys_with_prefix("kb_"):
        data = load_json_from_db(key) or {}
        rules = data.get("rules") or []
        documents.append({"key": key, "document_name": data.get("document_name") or key, "rule_count": len(rules), "rules": rules})
    return {"documents": documents}


@router.post("/knowledge/upload")
async def upload_knowledge(
    file: UploadFile = File(...), module: str = Form("finance"),
    user: dict = Depends(require_knowledge),
):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ file PDF.")
    result = extract_all_rules_from_pdf(await file.read())
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    safe_module = re.sub(r"[^a-z0-9_]", "_", module.lower())
    safe_name = re.sub(r"[^a-z0-9_]", "_", _strip_diacritics(file.filename.rsplit(".", 1)[0]).lower())
    key = f"kb_{safe_module}_{safe_name}"
    data = {"document_name": file.filename, "rules": result["rules"], "total_pages": result["total_pages"]}
    if not save_json_to_db(key, data):
        raise HTTPException(status_code=500, detail="Không lưu được tri thức.")
    return {"key": key, "rule_count": len(result["rules"]), "total_pages": result["total_pages"], "message": "Đã lưu tri thức."}


@router.delete("/knowledge/{document_key}")
def remove_knowledge(document_key: str, user: dict = Depends(require_knowledge)):
    if not document_key.startswith("kb_"):
        raise HTTPException(status_code=400, detail="Khóa tri thức không hợp lệ.")
    if not delete_key_from_db(document_key):
        raise HTTPException(status_code=400, detail="Không xóa được văn bản.")
    return {"message": "Đã xóa văn bản."}


# ---------- Quản trị người dùng ----------
def _safe_users() -> list[dict]:
    config = load_auth_config() or {}
    users = []
    for username, record in config.get("users", {}).items():
        profile = load_user_profile(record.get("own_profile") or username) or {}
        users.append({
            "username": username, "role": record.get("role", "user"),
            "own_profile": record.get("own_profile"), "salary_profile_id": record.get("salary_profile_id"),
            "allowed_tools": record.get("allowed_tools") or [],
            "ho_va_ten": profile.get("ho_va_ten") or profile.get("ho_ten") or username,
            "email": profile.get("email") or "",
        })
    return users


@router.get("/users")
def get_users(user: dict = Depends(require_admin)):
    return {"users": _safe_users(), "tools": SYSTEM_TOOLS, "profiles": get_all_existing_profiles()}


@router.post("/users")
def create_user_admin(payload: dict = Body(...), user: dict = Depends(require_admin)):
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    role = str(payload.get("role") or "user")
    valid, message = validate_username(username)
    if not valid:
        raise HTTPException(status_code=400, detail=message)
    if len(password) < 6 or role not in ("admin", "manager", "ke_toan", "user", "guest"):
        raise HTTPException(status_code=400, detail="Mật khẩu hoặc vai trò không hợp lệ.")
    ok, message = admin_create_user(
        username, password, role, payload.get("own_profile"), payload.get("allowed_tools") or [],
        payload.get("salary_profile_id"),
    )
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    profile_data = payload.get("profile") or {}
    own_profile = payload.get("own_profile") or (username if role == "user" else None)
    if own_profile and profile_data:
        existing = load_user_profile(own_profile) or {}
        existing.update(profile_data)
        existing.setdefault("_public_fields", ["ho_va_ten"] if profile_data.get("ho_va_ten") else [])
        if not save_user_profile(own_profile, existing):
            raise HTTPException(status_code=500, detail="Tài khoản đã tạo nhưng không lưu được hồ sơ.")
    return {"message": message}


@router.put("/users/{username}")
def update_user_admin(username: str, payload: dict = Body(...), user: dict = Depends(require_admin)):
    role = str(payload.get("role") or "user")
    if role not in ("admin", "manager", "ke_toan", "user", "guest"):
        raise HTTPException(status_code=400, detail="Vai trò không hợp lệ.")
    ok, message = admin_update_user(
        username, role, payload.get("own_profile"), payload.get("allowed_tools") or [],
        payload.get("salary_profile_id"),
    )
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    profile_data = payload.get("profile") or {}
    own_profile = payload.get("own_profile")
    if own_profile and profile_data:
        existing = load_user_profile(own_profile) or {}
        existing.update(profile_data)
        if not save_user_profile(own_profile, existing):
            raise HTTPException(status_code=500, detail="Quyền đã lưu nhưng hồ sơ chưa cập nhật được.")
    return {"message": message}


@router.post("/users/{username}/password")
def reset_user_password(username: str, payload: dict = Body(...), user: dict = Depends(require_admin)):
    password = str(payload.get("password") or "")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu mới phải có ít nhất 6 ký tự.")
    ok, message = admin_reset_password(username, password)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message}


@router.delete("/users/{username}")
def delete_user_admin(username: str, user: dict = Depends(require_admin)):
    ok, message = admin_delete_user(username, user["username"])
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message}


# ---------- Skill ----------
@router.get("/skills")
def get_skills(user: dict = Depends(require_login)):
    registry = load_skills_registry()
    skills = []
    for name, skill in registry.items():
        item = {
            "skill_name": name, "description": skill.get("description") or "",
            "creator": skill.get("creator") or "", "allowed_users": skill.get("allowed_users") or [],
            "can_use": user["username"] in (skill.get("allowed_users") or []),
        }
        if user.get("role") == "admin":
            item["code"] = skill.get("code") or ""
        skills.append(item)
    return {"skills": skills, "tree": get_user_skill_tree(user["username"])}


@router.post("/skills/run")
def run_skill_endpoint(payload: dict = Body(...), user: dict = Depends(require_login)):
    result = run_skill(
        str(payload.get("skill_name") or ""), payload.get("args") or {},
        user["username"], user.get("allowed_profiles") or [],
    )
    excel = result.pop("_excel_bytes", None)
    if excel:
        result["excel_base64"] = base64.b64encode(excel).decode("ascii")
        result["filename"] = f"{result.get('download_token', 'skill_result')}.xlsx"
    return result


@router.post("/skills")
def create_skill_admin(payload: dict = Body(...), user: dict = Depends(require_admin)):
    ok = create_skill(
        str(payload.get("skill_name") or ""), user["username"], str(payload.get("description") or ""),
        str(payload.get("code") or ""), payload.get("allowed_users") or [user["username"]],
    )
    if not ok:
        raise HTTPException(status_code=400, detail="Tên Skill không hợp lệ hoặc đã tồn tại.")
    return {"message": "Đã tạo Skill."}


@router.post("/skills/generate")
def generate_skill_admin(payload: dict = Body(...), user: dict = Depends(require_admin)):
    result = generate_skill_from_request(str(payload.get("request") or ""))
    if not result:
        raise HTTPException(status_code=503, detail="AI chưa tạo được Skill. Vui lòng thử lại.")
    return result


@router.post("/skills/initialize")
def initialize_skills(user: dict = Depends(require_admin)):
    results = [
        ensure_statistics_skill(), ensure_quan_ly_lich_lam_viec_skill(),
        ensure_tao_bang_luong_thang_m20_skill(), ensure_quan_ly_tai_lieu_bien_dong_skill(),
    ]
    return {"message": "Đã đồng bộ Skill mặc định.", "ok": all(results)}


@router.put("/skills/{skill_name}")
def update_skill_admin(skill_name: str, payload: dict = Body(...), user: dict = Depends(require_admin)):
    fields = {key: payload[key] for key in ("description", "code", "allowed_users") if key in payload}
    if not update_skill(skill_name, fields):
        raise HTTPException(status_code=404, detail="Không tìm thấy Skill.")
    return {"message": "Đã cập nhật Skill."}


@router.delete("/skills/{skill_name}")
def delete_skill_admin(skill_name: str, user: dict = Depends(require_admin)):
    if not delete_skill(skill_name):
        raise HTTPException(status_code=404, detail="Không tìm thấy Skill.")
    return {"message": "Đã xóa Skill."}


# ---------- Biểu mẫu ----------
@router.get("/templates")
def get_templates(user: dict = Depends(require_login)):
    return {"templates": list_form_templates()}


@router.post("/templates")
async def upload_template(
    file: UploadFile = File(...), name: str = Form(...), category: str = Form(""),
    description: str = Form(""), user: dict = Depends(require_login),
):
    if not has_tool(user, "form_batch"):
        raise HTTPException(status_code=403, detail="Bạn không có quyền quản lý biểu mẫu.")
    if not (file.filename or "").lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ biểu mẫu DOCX.")
    ok, result = save_form_template(name, category, description, await file.read())
    if not ok:
        raise HTTPException(status_code=500, detail=result)
    return {"message": "Đã lưu biểu mẫu.", "id": result}


@router.get("/templates/{template_id}/download")
def download_template(template_id: str, user: dict = Depends(require_login)):
    content = get_template_docx_bytes(template_id)
    if not content:
        raise HTTPException(status_code=404, detail="Không tìm thấy biểu mẫu.")
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{template_id}.docx"'},
    )


@router.delete("/templates/{template_id}")
def remove_template(template_id: str, user: dict = Depends(require_login)):
    if not has_tool(user, "form_batch"):
        raise HTTPException(status_code=403, detail="Bạn không có quyền xóa biểu mẫu.")
    if not delete_form_template(template_id):
        raise HTTPException(status_code=400, detail="Không xóa được biểu mẫu.")
    return {"message": "Đã xóa biểu mẫu."}


# ---------- Chat và cấu hình dữ liệu ----------
@router.post("/chat")
def chat(payload: ChatPayload, user: dict = Depends(get_current_user)):
    history = payload.history or (load_chat_history(user["username"]) if user.get("username") else [])
    result = chat_with_ai(payload.message, history, user)
    if user.get("username"):
        history = history + [{"role": "user", "content": payload.message}, {"role": "assistant", "content": result["answer"]}]
        save_chat_history(user["username"], history)
    return result


@router.get("/settings/ai")
def get_ai_config(user: dict = Depends(require_admin)):
    return get_ai_settings()


@router.put("/settings/ai")
def save_ai_config(payload: dict = Body(...), user: dict = Depends(require_admin)):
    if not save_ai_settings(payload):
        raise HTTPException(status_code=500, detail="Không lưu được cấu hình AI.")
    return {"message": "Đã lưu cấu hình AI."}


@router.get("/data/keys")
def get_data_keys(user: dict = Depends(require_admin)):
    return {"keys": sorted(list_all_keys())}


@router.get("/data/{key}")
def get_data_value(key: str, user: dict = Depends(require_admin)):
    data = load_json_from_db(key)
    if key == "auth_config" and isinstance(data, dict):
        data = {
            **data,
            "users": {
                username: {field: value for field, value in record.items() if field != "password_hash"}
                for username, record in data.get("users", {}).items()
            },
        }
    return {"key": key, "data": data}


@router.put("/data/{key}")
def save_data_value(key: str, payload: dict = Body(...), user: dict = Depends(require_admin)):
    if key == "auth_config":
        raise HTTPException(status_code=400, detail="Hãy dùng trang Quản trị người dùng để sửa tài khoản.")
    if not save_json_to_db(key, payload.get("data")):
        raise HTTPException(status_code=500, detail="Không lưu được dữ liệu.")
    return {"message": "Đã lưu dữ liệu."}


@router.delete("/data/{key}")
def delete_data_value(key: str, user: dict = Depends(require_admin)):
    if key == "auth_config":
        raise HTTPException(status_code=400, detail="Không thể xóa cấu hình tài khoản.")
    if not delete_key_from_db(key):
        raise HTTPException(status_code=400, detail="Không xóa được dữ liệu.")
    return {"message": "Đã xóa dữ liệu."}
