"""API xác thực, hồ sơ, tài liệu và lương cho giao diện JavaScript."""

from __future__ import annotations

import os

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ai_client import has_gemini_api_key, has_nvidia_api_key
from api_security import (
    build_user,
    can_salary_management,
    create_access_token,
    get_current_user,
    require_login,
    require_salary_manager,
)
from automation_service import autofill_via_cdp
from config import DON_VI_PHONG_DANH_SACH, SYSTEM_TOOLS
from document_service import process_document
from profile_web_service import (
    can_edit_profile,
    delete_product,
    get_editable_profile,
    get_public_profile,
    list_profile_cards,
    save_avatar,
    update_product,
    update_profile,
)
from salary_service import (
    build_notice,
    create_salary_record,
    delete_salary_history,
    delete_salary_record,
    import_salary_excel,
    load_salary_data,
    salary_summary_rows,
    save_salary_data,
    send_salary_notices,
    smtp_status,
    update_salary_record,
    upsert_salary_history,
)
from security import verify_password
from storage import write_system_log
from user_service import (
    create_user,
    load_auth_config,
    tra_cuu_luong,
    update_user_password,
    validate_username,
)

router = APIRouter(prefix="/api")


class AuthPayload(BaseModel):
    username: str
    password: str


class PasswordPayload(BaseModel):
    current_password: str
    new_password: str


class ProfilePayload(BaseModel):
    data: dict
    overwrite: bool = False


class ProductPayload(BaseModel):
    source_key: str
    item: dict
    index: int | None = None


class DocumentSavePayload(BaseModel):
    profile_key: str
    document_type: str
    data: dict
    overwrite: bool = False


class AutofillPayload(BaseModel):
    profile_key: str
    target_url: str | None = None
    form_data: dict = Field(default_factory=dict)


# ---------- Cấu hình và xác thực ----------
@router.get("/meta")
def get_meta():
    return {
        "app_name": "Hệ Thống Hồ Sơ & AI Agent",
        "version": "3.0.0-local",
        "tools": SYSTEM_TOOLS,
        "units": DON_VI_PHONG_DANH_SACH,
        "ai": {"gemini": has_gemini_api_key(), "nvidia": has_nvidia_api_key()},
        "smtp": smtp_status(),
    }


@router.post("/auth/login")
def login(payload: AuthPayload):
    config = load_auth_config() or {}
    username = payload.username.strip()
    record = config.get("users", {}).get(username)
    if not record or not verify_password(payload.password, record.get("password_hash", "")):
        write_system_log(username or "Ẩn danh", "Đăng nhập", "Thất bại")
        raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu.")
    write_system_log(username, "Đăng nhập", "OK")
    user = build_user(username, record)
    return {"access_token": create_access_token(username, user["role"]), "token_type": "bearer", "user": user}


@router.post("/auth/register")
def register(payload: AuthPayload):
    username = payload.username.strip()
    valid, message = validate_username(username)
    if not valid:
        raise HTTPException(status_code=400, detail=message)
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu phải có ít nhất 6 ký tự.")
    ok, message = create_user(username, payload.password)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    write_system_log(username, "Đăng ký", "OK")
    config = load_auth_config() or {}
    user = build_user(username, config["users"][username])
    return {"access_token": create_access_token(username, user["role"]), "token_type": "bearer", "user": user}


@router.get("/auth/me")
def get_me(user: dict = Depends(get_current_user)):
    return user


@router.post("/auth/change-password")
def change_password(payload: PasswordPayload, user: dict = Depends(require_login)):
    config = load_auth_config() or {}
    record = config.get("users", {}).get(user["username"], {})
    if not verify_password(payload.current_password, record.get("password_hash", "")):
        raise HTTPException(status_code=400, detail="Mật khẩu hiện tại không đúng.")
    if len(payload.new_password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu mới phải có ít nhất 6 ký tự.")
    if not update_user_password(user["username"], payload.new_password):
        raise HTTPException(status_code=500, detail="Không lưu được mật khẩu mới.")
    return {"message": "Đã đổi mật khẩu. Vui lòng đăng nhập lại."}


# ---------- Hồ sơ công khai và cài đặt cá nhân ----------
@router.get("/profiles")
def get_profiles():
    return {"profiles": list_profile_cards()}


@router.get("/profiles/{profile_key}")
def get_profile(profile_key: str):
    result = get_public_profile(profile_key)
    if not result:
        raise HTTPException(status_code=404, detail="Hồ sơ không tồn tại hoặc chưa có nội dung.")
    return result


@router.get("/profiles/{profile_key}/edit")
def get_profile_for_editing(profile_key: str, user: dict = Depends(require_login)):
    result = get_editable_profile(user, profile_key)
    if not result:
        raise HTTPException(status_code=403, detail="Bạn chỉ có thể sửa hồ sơ của chính mình.")
    return result


@router.put("/profiles/{profile_key}")
def save_profile(profile_key: str, payload: ProfilePayload, user: dict = Depends(require_login)):
    final, changes = update_profile(user, profile_key, payload.data, payload.overwrite)
    write_system_log(user["username"], f"Cập nhật hồ sơ {profile_key}", "OK")
    return {"key": profile_key, "data": final, "changes": changes, "message": "Đã lưu hồ sơ."}


@router.post("/profiles/{profile_key}/avatar")
async def upload_avatar(profile_key: str, file: UploadFile = File(...), user: dict = Depends(require_login)):
    content = await file.read()
    if not save_avatar(user, profile_key, content, file.content_type or ""):
        raise HTTPException(status_code=500, detail="Không lưu được ảnh đại diện.")
    return {"message": "Đã cập nhật ảnh đại diện."}


@router.post("/profiles/{profile_key}/products")
def add_product(profile_key: str, payload: ProductPayload, user: dict = Depends(require_login)):
    ok, message = update_product(user, profile_key, payload.source_key, payload.item, payload.index)
    if not ok:
        raise HTTPException(status_code=500, detail="Không lưu được sản phẩm.")
    return {"message": message}


@router.put("/profiles/{profile_key}/products/{index}")
def edit_product(profile_key: str, index: int, payload: ProductPayload, user: dict = Depends(require_login)):
    ok, message = update_product(user, profile_key, payload.source_key, payload.item, index)
    if not ok:
        raise HTTPException(status_code=500, detail="Không lưu được sản phẩm.")
    return {"message": message}


@router.delete("/profiles/{profile_key}/products/{source_key}/{index}")
def remove_product(profile_key: str, source_key: str, index: int, user: dict = Depends(require_login)):
    if not delete_product(user, profile_key, source_key, index):
        raise HTTPException(status_code=400, detail="Không xóa được sản phẩm.")
    return {"message": "Đã xóa sản phẩm."}


# ---------- Tài liệu và Chrome ----------
@router.post("/documents/process")
async def process_uploaded_document(
    file: UploadFile = File(...),
    document_type: str = Form("cv"),
    user: dict = Depends(require_login),
):
    content = await file.read()
    return process_document(content, file.filename or "document", document_type)


@router.post("/documents/save")
def save_extracted_document(payload: DocumentSavePayload, user: dict = Depends(require_login)):
    if payload.document_type == "salary_notice":
        if not can_salary_management(user):
            raise HTTPException(status_code=403, detail="Bạn không có quyền lưu biến động lương.")
        data = load_salary_data()
        ok, message, index = upsert_salary_history(data, payload.profile_key, payload.data)
        if not ok:
            raise HTTPException(status_code=400, detail=message)
        if not save_salary_data(data):
            raise HTTPException(status_code=500, detail="Không lưu được biến động lương.")
        return {"message": message, "index": index}
    if payload.document_type == "degree":
        ok, message = update_product(user, payload.profile_key, "van_bang_shtt", payload.data)
        if not ok:
            raise HTTPException(status_code=500, detail="Không lưu được văn bằng.")
        return {"message": message}
    final, changes = update_profile(user, payload.profile_key, payload.data, payload.overwrite)
    return {"message": "Đã lưu dữ liệu vào hồ sơ.", "data": final, "changes": changes}


@router.post("/autofill")
async def autofill_chrome(payload: AutofillPayload, user: dict = Depends(require_login)):
    if not can_edit_profile(user, payload.profile_key):
        raise HTTPException(status_code=403, detail="Bạn không có quyền dùng hồ sơ này để điền biểu mẫu.")
    form_data = payload.form_data
    if not form_data:
        profile = get_editable_profile(user, payload.profile_key)
        data = profile.get("data", {}) if profile else {}
        form_data = {
            key: data.get(key, "") for key in (
                "ho_va_ten", "email", "so_dien_thoai", "dien_thoai", "don_vi_cong_tac",
                "chuc_vu", "ngay_sinh", "hoc_ham", "hoc_vi",
            )
        }
    return await autofill_via_cdp(form_data, payload.target_url)


# ---------- Lương ----------
def _salary_record_for_user(key: str, user: dict) -> dict:
    if can_salary_management(user) or user.get("role") == "manager":
        data = load_salary_data()
        if key in data:
            return {"key": key, "data": data[key]}
        for candidate, record in data.items():
            if str(record.get("ho_va_ten") or "").casefold() == key.casefold():
                return {"key": candidate, "data": record}
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ lương.")
    result = tra_cuu_luong(key, user["username"], user["role"], user.get("user_record") or {}, preset="all")
    if "error" in result:
        raise HTTPException(status_code=403, detail=result["error"])
    return {"key": key, "data": result}


@router.get("/salary")
def get_salary_overview(user: dict = Depends(require_login)):
    data = load_salary_data()
    if not (can_salary_management(user) or user.get("role") == "manager"):
        own_key = (user.get("user_record") or {}).get("salary_profile_id") or user.get("own_profile") or user["username"]
        data = {own_key: data[own_key]} if own_key in data else {}
    return {"profiles": salary_summary_rows(data), "can_manage": can_salary_management(user)}


@router.get("/salary/{profile_key}")
def get_salary_detail(profile_key: str, user: dict = Depends(require_login)):
    return _salary_record_for_user(profile_key, user)


@router.post("/salary")
def create_salary(payload: dict = Body(...), user: dict = Depends(require_salary_manager)):
    data = load_salary_data()
    ok, message = create_salary_record(
        data,
        str(payload.get("key") or ""),
        str(payload.get("ho_va_ten") or ""),
        str(payload.get("email") or ""),
        str(payload.get("don_vi_cong_tac_phong") or ""),
    )
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    if not save_salary_data(data):
        raise HTTPException(status_code=500, detail="Không lưu được hồ sơ lương.")
    return {"message": message}


@router.put("/salary/{profile_key}")
def update_salary(profile_key: str, payload: dict = Body(...), user: dict = Depends(require_salary_manager)):
    data = load_salary_data()
    ok, message = update_salary_record(data, profile_key, payload)
    if not ok:
        raise HTTPException(status_code=404, detail=message)
    if not save_salary_data(data):
        raise HTTPException(status_code=500, detail="Không lưu được hồ sơ lương.")
    return {"message": message}


@router.delete("/salary/{profile_key}")
def remove_salary(profile_key: str, user: dict = Depends(require_salary_manager)):
    data = load_salary_data()
    if not delete_salary_record(data, profile_key):
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ lương.")
    if not save_salary_data(data):
        raise HTTPException(status_code=500, detail="Không lưu được thay đổi.")
    return {"message": "Đã xóa hồ sơ lương."}


@router.post("/salary/{profile_key}/history")
def add_salary_history(profile_key: str, payload: dict = Body(...), user: dict = Depends(require_salary_manager)):
    data = load_salary_data()
    ok, message, index = upsert_salary_history(data, profile_key, payload)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    if not save_salary_data(data):
        raise HTTPException(status_code=500, detail="Không lưu được biến động.")
    return {"message": message, "index": index}


@router.put("/salary/{profile_key}/history/{index}")
def edit_salary_history(profile_key: str, index: int, payload: dict = Body(...), user: dict = Depends(require_salary_manager)):
    data = load_salary_data()
    ok, message, actual_index = upsert_salary_history(data, profile_key, payload, index)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    if not save_salary_data(data):
        raise HTTPException(status_code=500, detail="Không lưu được biến động.")
    return {"message": message, "index": actual_index}


@router.delete("/salary/{profile_key}/history/{index}")
def remove_salary_history(profile_key: str, index: int, user: dict = Depends(require_salary_manager)):
    data = load_salary_data()
    if not delete_salary_history(data, profile_key, index):
        raise HTTPException(status_code=400, detail="Không xóa được biến động.")
    if not save_salary_data(data):
        raise HTTPException(status_code=500, detail="Không lưu được thay đổi.")
    return {"message": "Đã xóa biến động."}


@router.post("/salary-import")
async def import_salary(
    file: UploadFile = File(...),
    month: int = Form(...),
    year: int = Form(...),
    apply: bool = Form(False),
    user: dict = Depends(require_salary_manager),
):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="File Excel đang rỗng.")
    if not 1 <= month <= 12:
        raise HTTPException(status_code=400, detail="Tháng không hợp lệ.")
    result, updated = import_salary_excel(content, month, year, load_salary_data(), apply=apply)
    if apply and result["change_count"] and not save_salary_data(updated):
        raise HTTPException(status_code=500, detail="Không lưu được dữ liệu sau khi nạp Excel.")
    result["message"] = (
        f"Đã nạp {result['change_count']} thay đổi." if apply
        else f"Tìm thấy {result['change_count']} người có thay đổi. Hãy kiểm tra trước khi lưu."
    )
    return result


@router.post("/salary-notices/preview")
def preview_salary_notice(payload: dict = Body(...), user: dict = Depends(require_salary_manager)):
    key = str(payload.get("key") or "")
    record = _salary_record_for_user(key, user)
    subject, body = build_notice(record["data"], record["key"], str(payload.get("loai") or "Khác"))
    return {"subject": subject, "body": body, "email": record["data"].get("email") or ""}


@router.post("/salary-notices/send")
def send_notices(payload: dict = Body(...), user: dict = Depends(require_salary_manager)):
    recipient_keys = payload.get("recipient_keys") or []
    if not isinstance(recipient_keys, list) or not recipient_keys:
        raise HTTPException(status_code=400, detail="Chưa chọn người nhận.")
    return send_salary_notices(load_salary_data(), recipient_keys, str(payload.get("loai") or "Khác"))
