#!/usr/bin/env python3
"""
QLTH Local Server - FastAPI backend serving frontend + document processing + Chrome automation
Runs locally, connects directly to Supabase & Gemini API (no Vercel limits)
"""

import os
import json
import base64
import asyncio
import tempfile
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Depends, Header, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from supabase import create_client, Client
import google.generativeai as genai
from google.generativeai import types as genai_types
from jose import jwt, JWTError
from passlib.context import CryptContext

# Local business logic modules
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (
    MAX_RETRIES, MODELS_TO_TRY, CHAT_MODELS_TO_TRY,
    SYSTEM_TOOLS, PAGE_PERMISSIONS, DEFAULT_PAGE_BY_ROLE,
    CHAT_GROUPS, SKILL_GROUPS,
    DON_VI_CONG_TAC_VIEN, DON_VI_CONG_TAC_TONG,
    UserContext, SYSTEM_KEY_PREFIXES, SYSTEM_EXACT_KEYS
)
from supabase_adapter import (
    get_supabase_client, load_json_from_db, save_json_to_db,
    delete_key_from_db, list_all_keys, list_keys_with_prefix,
    exists_key, load_many, filter_profiles_in_db,
    get_ai_settings, save_ai_settings, SupabaseReadError
)
from storage import (
    load_user_profile, save_user_profile,
    load_name_mapping, save_name_mapping,
    get_all_existing_profiles, write_system_log
)
from security import (
    hash_password, verify_password, _norm, _strip_diacritics,
    _name_matches_query, _extract_date_parts, _dob_match,
    detect_name_from_data, detect_name_en_from_data,
    normalize_author_role, detect_dob_from_data,
    get_identity, identity_matches,
    NAME_FIELDS, NAME_FIELDS_EN, DOB_FIELDS
)
from profile_service import (
    sync_publications_index, _classify_publication,
    _lookup_phan_loai_from_catalog, _normalize_one_publication,
    _collect_raw_publications, sync_bai_bao_cong_bo,
    merge_and_save, resolve_profile, find_profile_in_text,
    suggest_profile_key, find_identity_matches,
    resync_publications_classification
)
from finance_service import (
    load_finance_data, save_finance_data, format_currency,
    get_project_metrics, validate_and_import_excel,
    add_single_project, delete_single_project, update_single_project,
    add_transaction, delete_transaction, get_transactions_by_project,
    get_visible_project_ids
)
from journal_service import (
    load_journal_catalog, save_journal_catalog, list_journals,
    upsert_journal_catalog, delete_journal,
    search_journal_by_doi_issn, read_uploaded_file,
    query_crossref, normalize_publication, normalize_publication_list,
    reclassify_existing_catalog
)
from skill_manager import (
    load_skills_registry, save_skills_registry, list_skills,
    get_skill, skill_exists, create_skill, update_skill, delete_skill,
    add_allowed_user, remove_allowed_user, can_use_skill,
    generate_skill_from_request, ensure_statistics_skill,
    ensure_quan_ly_lich_lam_viec_skill, ensure_tao_bang_luong_thang_m20_skill,
    ensure_quan_ly_tai_lieu_bien_dong_skill,
    get_skill_tree_config, save_skill_tree_config,
    add_skill_to_user_tree, remove_skill_from_user_tree,
    get_user_skill_tree, run_skill
)
from user_service import (
    load_auth_config, save_auth_config, get_own_profile,
    compute_allowed_profiles, validate_username,
    create_user, admin_create_user, admin_update_user,
    admin_reset_password, admin_delete_user, update_user_password,
    get_salary_profiles, _normalize_key, _resolve_salary_key,
    tra_cuu_luong, lay_luong_theo_thang,
    lay_ds_nhan_vien_co_luong, lay_ds_key_co_luong,
    get_username_from_salary_key, sync_user_to_salary
)
from name_mapping import (
    update_name_mapping_from_profile, sync_name_mapping,
    load_name_mapping as nm_load, get_display_name, get_display_name_en
)
from tool_registry import TOOL_REGISTRY
from finance_agent import (
    query_finance_data_tool, query_transactions_tool, search_knowledge_base
)
from chat.router import classify_intent
from chat.prompt_builder import build_prompt
from docx_utils import extract_profile_document, smart_truncate
from ui.upload_common import _parse_json_from_ai


# ===================== CONFIG =====================
SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://kvymgzfdgotogzlnphfm.supabase.co")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
JWT_SECRET = os.environ.get("JWT_SECRET", "your-super-secret-jwt-key-change-in-production")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days

# Chrome CDP port
CHROME_CDP_PORT = 9222
CHROME_CDP_URL = f"http://localhost:{CHROME_CDP_PORT}"

if not SUPABASE_KEY:
    print("⚠️ SUPABASE_KEY not set in .env")
if not GEMINI_API_KEY:
    print("⚠️ GEMINI_API_KEY not set in .env")

# ===================== INIT =====================
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

genai.configure(api_key=GEMINI_API_KEY)
gemini_chat = genai.GenerativeModel(
    "gemini-1.5-flash",
    generation_config=genai_types.GenerationConfig(
        temperature=0.3,
        max_output_tokens=2048,
    )
)
gemini_fast = genai.GenerativeModel(
    "gemini-1.5-flash",
    generation_config=genai_types.GenerationConfig(
        temperature=0.2,
        max_output_tokens=1024,
    )
)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Cache for profile data
_profiles_cache: Dict[str, Dict] = {}


def _load_many_cached(keys: List[str]) -> Dict[str, Dict]:
    if not keys:
        return {}
    missing = [k for k in keys if k not in _profiles_cache]
    if missing:
        fresh = load_many(missing)
        _profiles_cache.update(fresh)
    return {k: _profiles_cache.get(k, {}) for k in keys}


def _clear_profile_cache():
    _profiles_cache.clear()


# ===================== MODELS =====================
class ChatRequest(BaseModel):
    message: str
    history: List[Dict[str, str]] = Field(default_factory=list)
    stream: bool = False


class ChatResponse(BaseModel):
    answer: str
    metadata: Optional[Dict[str, Any]] = None


class ProcessDocumentRequest(BaseModel):
    filename: str
    content_base64: str
    mime_type: str


class ProcessDocumentResponse(BaseModel):
    document_type: str  # "cv", "salary_notice", "form", "unknown"
    extracted_data: Dict[str, Any]
    confidence: float
    raw_text_preview: str


class AutofillRequest(BaseModel):
    profile_key: str
    target_url: Optional[str] = None  # URL of the form page in Chrome
    form_data: Dict[str, Any]  # Data to autofill


class AutofillResponse(BaseModel):
    success: bool
    message: str
    filled_fields: List[str] = []


# ===================== SUPABASE HELPERS =====================
TABLE = "app_data"


async def get_all_profile_keys() -> List[str]:
    try:
        resp = supabase.table(TABLE).select("key").execute()
        return [r["key"] for r in (resp.data or [])]
    except Exception as e:
        print(f"list keys error: {e}")
        return []


# ===================== AUTH HELPERS =====================
def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=JWT_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALGORITHM)


async def get_current_user(authorization: Optional[str] = Header(None)) -> Dict:
    if not authorization or not authorization.startswith("Bearer "):
        return {"role": "guest", "username": "", "allowed_profiles": [], "own_profile": None, "user_record": {}, "allowed_tools": []}
    token = authorization.replace("Bearer ", "")
    try:
        # First try Supabase JWT
        resp = supabase.auth.get_user(token)
        user = resp.user
        if user:
            profile = await load_json_from_db(f"profile_{user.id}") or {}
            return {
                "role": profile.get("role", "user"),
                "username": user.email,
                "allowed_profiles": profile.get("allowed_profiles", []),
                "own_profile": profile.get("own_profile"),
                "user_record": profile,
                "allowed_tools": profile.get("allowed_tools", []),
            }
    except Exception:
        pass
    
    # Fallback: try local JWT
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        username = payload.get("sub")
        if username:
            auth_cfg = load_auth_config() or {}
            user_rec = auth_cfg.get("users", {}).get(username, {})
            return {
                "role": user_rec.get("role", "user"),
                "username": username,
                "allowed_profiles": compute_allowed_profiles(user_rec),
                "own_profile": get_own_profile(user_rec, username),
                "user_record": user_rec,
                "allowed_tools": user_rec.get("allowed_tools", []),
            }
    except JWTError:
        pass
    
    return {"role": "guest", "username": "", "allowed_profiles": [], "own_profile": None, "user_record": {}, "allowed_tools": []}


# ===================== GEMINI HELPERS =====================
async def call_gemini_with_timeout(
    model: genai.GenerativeModel,
    prompt: str,
    system: Optional[str] = None,
    json_mode: bool = False,
    timeout: float = 50
) -> str:
    try:
        contents = []
        if system:
            contents.append({"role": "user", "parts": [system]})
            contents.append({"role": "model", "parts": ["Đã hiểu."]})
        contents.append({"role": "user", "parts": [prompt]})

        config = genai_types.GenerationConfig(
            temperature=0.2 if json_mode else 0.3,
            max_output_tokens=2048,
            response_mime_type="application/json" if json_mode else "text/plain",
        )

        async def _call():
            response = await asyncio.to_thread(
                model.generate_content,
                contents,
                generation_config=config
            )
            return response.text.strip() if response.text else ""

        return await asyncio.wait_for(_call(), timeout=timeout)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="Gemini timeout")
    except Exception as e:
        print(f"Gemini error: {e}")
        raise HTTPException(status_code=502, detail=f"Gemini error: {str(e)}")


async def call_gemini_stream(
    model: genai.GenerativeModel,
    prompt: str,
    system: Optional[str] = None,
    timeout: float = 50
):
    try:
        contents = []
        if system:
            contents.append({"role": "user", "parts": [system]})
            contents.append({"role": "model", "parts": ["Đã hiểu."]})
        contents.append({"role": "user", "parts": [prompt]})

        config = genai_types.GenerationConfig(
            temperature=0.3,
            max_output_tokens=2048,
        )

        def _stream():
            return model.generate_content(contents, generation_config=config, stream=True)

        stream = await asyncio.to_thread(_stream)
        for chunk in stream:
            if chunk.text:
                yield chunk.text
    except asyncio.CancelledError:
        return
    except Exception as e:
        print(f"Stream error: {e}")
        yield f"\n[Error: {str(e)}]"


async def process_document_with_gemini(file_bytes: bytes, mime_type: str, filename: str) -> Dict:
    """Process uploaded document with Gemini to extract structured data."""
    
    # Extract raw text first
    raw_text = ""
    try:
        if mime_type == "application/pdf":
            import pypdf
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                tmp.write(file_bytes)
                tmp_path = tmp.name
            try:
                reader = pypdf.PdfReader(tmp_path)
                for page in reader.pages:
                    raw_text += page.extract_text() or ""
            finally:
                os.unlink(tmp_path)
        elif mime_type in ["application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/msword"]:
            import docx
            with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
                tmp.write(file_bytes)
                tmp_path = tmp.name
            try:
                doc = docx.Document(tmp_path)
                for para in doc.paragraphs:
                    raw_text += para.text + "\n"
                for table in doc.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            raw_text += cell.text + "\n"
            finally:
                os.unlink(tmp_path)
        elif mime_type in ["application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/vnd.ms-excel"]:
            import openpyxl
            with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
                tmp.write(file_bytes)
                tmp_path = tmp.name
            try:
                wb = openpyxl.load_workbook(tmp_path, data_only=True)
                for sheet_name in wb.sheetnames:
                    ws = wb[sheet_name]
                    raw_text += f"=== Sheet: {sheet_name} ===\n"
                    for row in ws.iter_rows(values_only=True):
                        raw_text += "\t".join(str(c) if c else "" for c in row) + "\n"
            finally:
                os.unlink(tmp_path)
        else:
            raw_text = file_bytes.decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"Text extraction error: {e}")
        raw_text = f"[Lỗi trích xuất text: {e}]"

    # Classify document type and extract with Gemini
    classification_prompt = f"""Phân loại loại tài liệu sau và trích xuất dữ liệu cấu trúc JSON.
Tên file: {filename}
Loại MIME: {mime_type}

Nội dung tài liệu (đã trích xuất text):
---
{raw_text[:8000]}
---

Hãy trả về JSON với cấu trúc:
{{
  "document_type": "cv|salary_notice|form|unknown",
  "confidence": 0.95,
  "extracted_data": {{ ... dữ liệu tùy loại tài liệu ... }}
}}

Các loại tài liệu:
1. cv: Sơ yếu lý lịch, CV cán bộ - trích xuất: ho_va_ten, hoc_ham, hoc_vi, chuc_vu, don_vi_cong_tac, ngay_sinh, email, dien_thoai, bai_bao_cong_bo[], de_tai[], ...
2. salary_notice: Thông báo lương, biến động lương - trích xuất: ho_va_ten, thang, nam, he_so_luong, tien_luong, tong_cong, phu_cap, ly_do_bien_dong, ...
3. form: Biểu mẫu Word/Excel cần điền - trích xuất: ten_bieu_mau, cac_truong_can_dien[], ...
4. unknown: Không xác định được

Chỉ trả về JSON thuần, không markdown."""

    try:
        result = await call_gemini_with_timeout(gemini_fast, classification_prompt, json_mode=True, timeout=30)
        parsed = json.loads(result)
        
        # If document_type detected, do detailed extraction
        if parsed.get("document_type") in ["cv", "salary_notice", "form"]:
            detail_prompt = build_detail_prompt(parsed["document_type"], raw_text)
            detail_result = await call_gemini_with_timeout(gemini_chat, detail_prompt, json_mode=True, timeout=45)
            try:
                detail_data = json.loads(detail_result)
                parsed["extracted_data"] = detail_data
            except:
                pass
        
        return parsed
    except Exception as e:
        print(f"Document processing error: {e}")
        return {
            "document_type": "unknown",
            "confidence": 0.0,
            "extracted_data": {},
            "error": str(e)
        }


def build_detail_prompt(doc_type: str, raw_text: str) -> str:
    """Build detailed extraction prompt based on document type."""
    base = f"Nội dung tài liệu:\n---\n{raw_text[:10000]}\n---\n\nTrích xuất JSON chi tiết, chỉ trả JSON thuần:"
    
    if doc_type == "cv":
        return base + """
Cấu trúc JSON cho CV:
{
  "ho_va_ten": "",
  "hoc_ham": "",
  "hoc_vi": "",
  "chuc_vu": "",
  "don_vi_cong_tac": "",
  "don_vi_cong_tac_con": "",
  "ngay_sinh": "DD/MM/YYYY",
  "email": "",
  "dien_thoai": "",
  "huong_nghien_cuu": "",
  "linh_vuc": [],
  "bai_bao_cong_bo": [
    {"ten_cong_trinh": "", "nam_cong_bo": "", "noi_cong_bo": "", "phan_loai": "", "vai_tro": "", "doi": "", "issn": ""}
  ],
  "de_tai": [
    {"ten_de_tai": "", "ma_so": "", "vai_tro": "", "thoi_gian": "", "trang_thai": ""}
  ],
  "gia_thuong": [],
  "cong_tac_khac": ""
}"""
    elif doc_type == "salary_notice":
        return base + """
Cấu trúc JSON cho Thông báo lương:
{
  "ho_va_ten": "",
  "thang": 1,
  "nam": 2026,
  "he_so_luong": "",
  "tien_luong": "",
  "tong_cong": "",
  "phu_cap": "",
  "pc_ld": "",
  "ly_do_bien_dong": "",
  "ngay_co_hieu_luc": "DD/MM/YYYY",
  "ngay_ky": "DD/MM/YYYY",
  "so_quyet_dinh": "",
  "don_vi_cong_tac_phong": ""
}"""
    elif doc_type == "form":
        return base + """
Cấu trúc JSON cho Biểu mẫu:
{
  "ten_bieu_mau": "",
  "mo_ta": "",
  "cac_truong_can_dien": [
    {"ten_truong": "", "loai_du_lieu": "text|number|date|select", "bat_buoc": true, "gia_tri_mau": ""}
  ]
}"""
    return base + "\nTrích xuất tất cả thông tin có thể."


# ===================== TOOLS (for chat) =====================
TOOL_SCHEMA = """Các công cụ (trả về JSON action):
- get_profile_data: {"profile_name": "..."} - lấy hồ sơ 1 người
- list_accessible_profiles: {} - liệt kê hồ sơ được phép
- search_profiles: {"field": "ho_va_ten", "operator": "eq|like", "value": "..."} - tìm kiếm
- get_salary: {"profile_name": "...", "fields": [...], "preset": "all|tao bang luong|bien dong luong|lan len luong gan nhat"} - tra cứu lương
- query_finance_data: {"field": "...", "operator": "...", "value": "...", "action": "list|sum|count"} - tra cứu tài chính
- query_transactions: {"project_id": "...", "action": "list|sum|count"} - tra cứu sổ chứng từ
- search_knowledge: {"query": "..."} - tra cứu quy định

Trả về JSON: {"action": "tool_name", "args": {...}} hoặc {"action": "final", "answer": "..."}"""


async def load_many_profiles(keys: List[str]) -> Dict[str, Dict]:
    if not keys:
        return {}
    try:
        resp = supabase.table(TABLE).select("key, data").in_("key", keys).execute()
        return {r["key"]: r["data"] for r in (resp.data or [])}
    except Exception as e:
        print(f"load_many error: {e}")
        return {}


# Tool implementations (similar to api/chat.py but adapted)
async def tool_get_profile_data(args: Dict, ctx: Dict) -> Dict:
    profile_name = (args.get("profile_name") or args.get("name") or args.get("ho_ten") or args.get("ho_va_ten") or "").strip()
    if not profile_name:
        return {"error": "Thiếu tên hồ sơ"}
    all_keys = await get_all_profile_keys()
    matched = None
    for k in all_keys:
        if profile_name.lower() in k.lower() or k.lower() in profile_name.lower():
            matched = k
            break
    if not matched:
        all_profiles = await load_many_profiles(all_keys)
        for k, v in all_profiles.items():
            name = v.get("ho_va_ten") or v.get("ho_ten") or v.get("full_name") or ""
            if profile_name.lower() == name.lower():
                matched = k
                break
    if not matched:
        return {"error": f"Không tìm thấy '{profile_name}'"}
    data = await load_user_profile(matched)
    if not data:
        return {"error": f"Hồ sơ '{matched}' trống"}
    is_admin = ctx.get("role") in ("admin", "manager")
    own_profile = ctx.get("own_profile")
    if not is_admin and own_profile != matched:
        public_fields = {"ho_va_ten", "ho_ten", "full_name", "hoc_ham", "hoc_vi", "chuc_vu", "don_vi", "don_vi_cong_tac", "email", "huong_nghien_cuu", "linh_vuc", "de_tai", "cong_bo", "giai_thuong"}
        safe_data = {k: v for k, v in data.items() if k in public_fields}
        return {"data": safe_data, "profile_used": matched, "note": "Chỉ thông tin công khai"}
    return {"data": data, "profile_used": matched}


async def tool_list_accessible_profiles(args: Dict, ctx: Dict) -> Dict:
    allowed = ctx.get("allowed_profiles", [])
    profiles = await load_many_profiles(allowed)
    return {"profiles": [{"profile_key": k, "display_name": v.get("ho_va_ten") or v.get("ho_ten") or v.get("full_name") or k, "has_data": bool(v)} for k, v in profiles.items()]}


async def tool_search_profiles(args: Dict, ctx: Dict) -> Dict:
    field = args.get("field", "ho_va_ten")
    operator = args.get("operator", "eq")
    value = args.get("value", "")
    allowed = ctx.get("allowed_profiles", [])
    profiles = await load_many_profiles(allowed)
    results = []
    for k, v in profiles.items():
        field_val = v.get(field, "")
        if operator == "eq" and value.lower() == str(field_val).lower():
            results.append({"profile_key": k, "ho_va_ten": v.get("ho_va_ten") or k, "matched_value": field_val})
        elif operator == "like" and value.lower() in str(field_val).lower():
            results.append({"profile_key": k, "ho_ten": v.get("ho_ten") or k, "matched_value": field_val})
    return {"results": results}


async def tool_get_salary(args: Dict, ctx: Dict) -> Dict:
    target_name = str(args.get("profile_name", "") or args.get("name", "") or "").strip()
    if not target_name:
        return {"error": "Chưa tên người cần tra cứu lương."}
    fields = args.get("fields", None)
    preset = args.get("preset", None)
    username = ctx.get("username", "")
    role = ctx.get("role", "user")
    user_record = ctx.get("user_record", {})
    result = tra_cuu_luong(target_name, username, role, user_record, fields=fields, preset=preset)
    return result


async def tool_query_finance_data(args: Dict, ctx: Dict) -> Dict:
    field = str(args.get("field", ""))
    operator = str(args.get("operator", "all"))
    value = str(args.get("value", ""))
    action_val = str(args.get("action", "list"))
    role = ctx.get("role", "user")
    own_profile = ctx.get("own_profile", "")
    allowed_tools = set(ctx.get("allowed_tools", []))
    can_finance = role in ("admin", "manager") or bool(allowed_tools.intersection({"workspace", "finance"}))
    if not can_finance:
        return {"error": "Bạn không có quyền truy cập dữ liệu tài chính."}
    visible_pids = None if role in ("admin", "manager") else get_visible_project_ids(
        type("Obj", (), {"role": "user", "own_profile": own_profile})(), load_finance_data()[0]
    )
    result = query_finance_data_tool(field, operator, value, action_val, allowed_projects=visible_pids)
    return {"projects": result} if isinstance(result, list) else result


async def tool_query_transactions(args: Dict, ctx: Dict) -> Dict:
    project_id = str(args.get("project_id", ""))
    action_val = str(args.get("action", "list"))
    role = ctx.get("role", "user")
    own_profile = ctx.get("own_profile", "")
    allowed_tools = set(ctx.get("allowed_tools", []))
    can_finance = role in ("admin", "manager") or bool(allowed_tools.intersection({"workspace", "finance"}))
    if not can_finance:
        return {"error": "Bạn không có quyền truy cập sổ chứng từ."}
    visible_pids = None if role in ("admin", "manager") else get_visible_project_ids(
        type("Obj", (), {"role": "user", "own_profile": own_profile})(), load_finance_data()[0]
    )
    result = query_transactions_tool(project_id, action_val, allowed_projects=visible_pids)
    return {"transactions": result} if isinstance(result, list) else result


async def tool_search_knowledge(args: Dict, ctx: Dict) -> Dict:
    query = str(args.get("query", ""))
    role = ctx.get("role", "user")
    allowed_tools = set(ctx.get("allowed_tools", []))
    if role not in ("admin", "manager") and "knowledge" not in allowed_tools:
        return {"error": "Bạn không có quyền tra cứu tri thức nội bộ."}
    result = search_knowledge_base(query, module="finance")
    return result


TOOLS = {
    "get_profile_data": tool_get_profile_data,
    "list_accessible_profiles": tool_list_accessible_profiles,
    "search_profiles": tool_search_profiles,
    "get_salary": tool_get_salary,
    "query_finance_data": tool_query_finance_data,
    "query_transactions": tool_query_transactions,
    "search_knowledge": tool_search_knowledge,
}


# ===================== CHAT FLOW =====================
async def classify_intent_ai(question: str) -> str:
    prompt = f"""Phân loại ý định: chat | retrieve | file
- chat: chào hỏi, hỏi chung, không cần dữ liệu
- retrieve: hỏi về người, hồ sơ, cần tra DB
- file: xử lý file CV/PDF/DOCX

Câu hỏi: {question}
Trả về 1 từ: chat, retrieve, file."""
    try:
        result = await call_gemini_with_timeout(gemini_fast, prompt, timeout=10)
        intent = result.strip().lower()
        if intent in ("chat", "retrieve", "file"):
            return intent
    except Exception as e:
        print(f"Intent error: {e}")
    return "chat"


async def call_tools(question: str, context: Dict, db_prompt: str) -> Dict:
    system_prompt = f"""{db_prompt}

{TOOL_SCHEMA}

Bối cảnh: {context.get('role', 'user')}. Profile: {context.get('own_profile', '(chưa có)')}. Số hồ sơ: {len(context.get('allowed_profiles', []))}."""
    prompt = f"Câu hỏi: {question}\n\nTrả về JSON action:"
    for attempt in range(2):
        try:
            response = await call_gemini_with_timeout(gemini_fast, prompt, system=system_prompt, json_mode=True, timeout=15)
            data = json.loads(response)
            action = data.get("action")
            args = data.get("args", {})
            if action == "final":
                return {"action": "final", "answer": data.get("answer", "")}
            if action in TOOLS:
                result = await TOOLS[action](data.get("args", {}), context)
                return {"action": action, "result": result}
        except Exception as e:
            print(f"Tool error: {e}")
            if attempt == 1:
                return {"error": str(e)}
    return {"error": "Không xử lý được"}


async def synthesize_answer(question: str, tool_result: Dict, context: Dict, db_prompt: str) -> str:
    prompt = f"""Kết quả công cụ: {json.dumps(tool_result, ensure_ascii=False)}
Câu hỏi: {question}

Viết câu trả lời tiếng Việt tự nhiên. JSON: {{"answer": "..."}}"""
    try:
        result = await call_gemini_with_timeout(gemini_chat, prompt, system=db_prompt, json_mode=True, timeout=20)
        data = json.loads(result)
        return data.get("answer", "").strip()
    except Exception as e:
        print(f"Synthesis error: {e}")
        return "Không thể tổng hợp câu trả lời."


async def process_chat(message: str, history: List[Dict], user_context: Dict, stream: bool = False) -> str:
    db_prompt = (await get_ai_settings()).get("chat_system_prompt", "Bạn là trợ lý AI chuyên nghiệp.")
    context = {
        "role": user_context.get("role", "user"),
        "own_profile": user_context.get("own_profile"),
        "allowed_profiles": user_context.get("allowed_profiles", []),
        "username": user_context.get("username", ""),
        "user_record": user_context.get("user_record", {}),
        "allowed_tools": user_context.get("allowed_tools", []),
    }
    intent = await classify_intent_ai(message)
    if intent == "chat":
        history_text = "\n".join([f"{'User' if m['role']=='user' else 'AI'}: {m['content']}" for m in history[-4:]])
        if stream:
            return "__STREAM__"
        return await call_gemini_with_timeout(gemini_chat, message, system=f"{db_prompt}\nLịch sử: {history_text}")
    tool_result = await call_tools(message, context, db_prompt)
    if "error" in tool_result:
        return f"❌ Lỗi: {tool_result['error']}"
    if tool_result.get("action") == "final":
        return tool_result.get("answer", "Xin lỗi.")
    return await synthesize_answer(message, tool_result.get("result", {}), context, db_prompt)


# ===================== CHROME AUTOFILL =====================
async def autofill_via_cdp(profile_key: str, form_data: Dict[str, Any], target_url: Optional[str] = None) -> Dict:
    """Autofill form in Chrome via CDP (Playwright)."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return {"success": False, "message": "Playwright not installed. Run: playwright install chromium", "filled_fields": []}
    
    try:
        async with async_playwright() as p:
            # Connect to existing Chrome instance via CDP
            browser = await p.chromium.connect_over_cdp(CHROME_CDP_URL)
            
            # Get the first context and page, or create new
            contexts = browser.contexts
            if contexts:
                context = contexts[0]
            else:
                context = await browser.new_context()
            
            pages = context.pages
            target_page = None
            
            if target_url:
                # Find page with matching URL
                for page in pages:
                    if target_url in page.url:
                        target_page = page
                        break
            
            if not target_page and pages:
                target_page = pages[0]
            
            if not target_page:
                target_page = await context.new_page()
                if target_url:
                    await target_page.goto(target_url)
            
            # Bring page to front
            await target_page.bring_to_front()
            
            # Fill form fields
            filled_fields = []
            for field_name, field_value in form_data.items():
                if not field_value:
                    continue
                try:
                    # Try multiple selector strategies
                    selectors = [
                        f'input[name="{field_name}"]',
                        f'input[id="{field_name}"]',
                        f'textarea[name="{field_name}"]',
                        f'textarea[id="{field_name}"]',
                        f'select[name="{field_name}"]',
                        f'select[id="{field_name}"]',
                        f'[data-field="{field_name}"]',
                        f'input[placeholder*="{field_name}" i]',
                    ]
                    
                    for selector in selectors:
                        try:
                            element = await target_page.wait_for_selector(selector, timeout=1000)
                            if element:
                                tag = await element.evaluate("el => el.tagName.toLowerCase()")
                                if tag == "select":
                                    await element.select_option(value=str(field_value))
                                elif tag == "input":
                                    input_type = await element.get_attribute("type")
                                    if input_type in ["checkbox", "radio"]:
                                        if str(field_value).lower() in ["true", "1", "yes", "on"]:
                                            await element.check()
                                        else:
                                            await element.uncheck()
                                    else:
                                        await element.fill(str(field_value))
                                elif tag == "textarea":
                                    await element.fill(str(field_value))
                                filled_fields.append(field_name)
                                break
                        except:
                            continue
                except Exception as e:
                    print(f"Error filling field {field_name}: {e}")
            
            return {
                "success": len(filled_fields) > 0,
                "message": f"Đã điền {len(filled_fields)} trường" if filled_fields else "Không tìm thấy trường nào khớp",
                "filled_fields": filled_fields
            }
    except Exception as e:
        print(f"CDP autofill error: {e}")
        return {"success": False, "message": f"Lỗi CDP: {str(e)}", "filled_fields": []}


# ===================== FASTAPI APP =====================
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize default skills
    try:
        ensure_statistics_skill()
        ensure_quan_ly_lich_lam_viec_skill()
        ensure_tao_bang_luong_thang_m20_skill()
        ensure_quan_ly_tai_lieu_bien_dong_skill()
    except Exception as e:
        print(f"Skill init error: {e}")
    yield


app = FastAPI(title="QLTH Local Server", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static files from public/
app.mount("/static", StaticFiles(directory="public"), name="static")


# ===================== ROUTES =====================

@app.get("/")
async def root():
    return FileResponse("public/index.html")


@app.get("/health")
async def health_check():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat(), "mode": "local"}


# ---- AUTH ----
@app.post("/api/auth/login")
async def login(username: str = Form(...), password: str = Form(...)):
    auth_cfg = load_auth_config() or {}
    user_rec = auth_cfg.get("users", {}).get(username)
    if not user_rec or not verify_password(password, user_rec.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu")
    
    token = create_access_token({"sub": username, "role": user_rec.get("role", "user")})
    return {"access_token": token, "token_type": "bearer", "user": {
        "username": username,
        "role": user_rec.get("role"),
        "allowed_profiles": compute_allowed_profiles(user_rec),
        "own_profile": get_own_profile(user_rec, username),
    }}


@app.get("/api/auth/me")
async def get_me(user: Dict = Depends(get_current_user)):
    return user


# ---- CHAT ----
@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest, user: Dict = Depends(get_current_user)):
    try:
        answer = await process_chat(
            message=request.message,
            history=request.history,
            user_context={
                "role": user.get("role", "guest"),
                "username": user.get("username", ""),
                "allowed_profiles": user.get("allowed_profiles", []),
                "own_profile": user.get("own_profile"),
                "user_record": user.get("user_record", {}),
                "allowed_tools": user.get("allowed_tools", []),
            },
            stream=request.stream
        )

        if request.stream and answer == "__STREAM__":
            history_text = "\n".join([f"{'User' if m['role']=='user' else 'AI'}: {m['content']}" for m in request.history[-4:]])
            db_prompt = (await get_ai_settings()).get("chat_system_prompt", "Bạn là trợ lý AI chuyên nghiệp.")
            
            async def event_generator():
                async for chunk in call_gemini_stream(gemini_chat, request.message, system=f"{db_prompt}\nLịch sử: {history_text}"):
                    yield f"data: {json.dumps({'chunk': chunk})}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(event_generator(), media_type="text/event-stream")

        return ChatResponse(answer=answer)
    except HTTPException:
        raise
    except Exception as e:
        print(f"Chat error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---- DOCUMENT PROCESSING ----
@app.post("/api/process-document", response_model=ProcessDocumentResponse)
async def process_document(
    file: UploadFile = File(...),
    user: Dict = Depends(get_current_user)
):
    """Upload and process document (CV, salary notice, form) with Gemini."""
    if user.get("role") == "guest":
        raise HTTPException(status_code=401, detail="Cần đăng nhập")
    
    # Read file
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:  # 20MB limit
        raise HTTPException(status_code=413, detail="File quá lớn (tối đa 20MB)")
    
    # Process with Gemini
    result = await process_document_with_gemini(content, file.content_type, file.filename)
    
    # Extract raw text for preview
    raw_preview = ""
    try:
        if file.content_type == "application/pdf":
            import pypdf
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                tmp.write(content)
                tmp_path = tmp.name
            try:
                reader = pypdf.PdfReader(tmp_path)
                for page in reader.pages[:3]:  # First 3 pages
                    raw_preview += page.extract_text() or ""
            finally:
                os.unlink(tmp_path)
        elif file.content_type in ["application/vnd.openxmlformats-officedocument.wordprocessingml.document"]:
            import docx
            with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
                tmp.write(content)
                tmp_path = tmp.name
            try:
                doc = docx.Document(tmp_path)
                for para in doc.paragraphs[:50]:
                    raw_preview += para.text + "\n"
            finally:
                os.unlink(tmp_path)
        else:
            raw_preview = content[:2000].decode("utf-8", errors="ignore")
    except:
        raw_preview = "[Không thể hiển thị xem trước]"
    
    return ProcessDocumentResponse(
        document_type=result.get("document_type", "unknown"),
        extracted_data=result.get("extracted_data", {}),
        confidence=result.get("confidence", 0.0),
        raw_text_preview=smart_truncate(raw_preview, 1000)
    )


@app.post("/api/save-extracted-data")
async def save_extracted_data(
    profile_key: str = Form(...),
    extracted_data: str = Form(...),  # JSON string
    document_type: str = Form(...),
    user: Dict = Depends(get_current_user)
):
    """Save extracted document data to Supabase profile."""
    if user.get("role") == "guest":
        raise HTTPException(status_code=401, detail="Cần đăng nhập")
    
    allowed = user.get("allowed_profiles", [])
    if profile_key not in allowed and user.get("role") not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Không có quyền ghi hồ sơ này")
    
    try:
        data = json.loads(extracted_data)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Dữ liệu JSON không hợp lệ")
    
    # Merge with existing profile
    if document_type == "cv":
        final, changes = merge_and_save(profile_key, data, overwrite=False)
    elif document_type == "salary_notice":
        # Handle salary data - append to lich_su_bien_dong_luong
        profile = load_user_profile(profile_key) or {}
        lich_su = profile.get("lich_su_bien_dong_luong", [])
        if not isinstance(lich_su, list):
            lich_su = []
        lich_su.append(data)
        profile["lich_su_bien_dong_luong"] = lich_su
        profile["cap_nhat_luc"] = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        save_user_profile(profile_key, profile)
        sync_user_to_salary(profile_key, user.get("user_record", {}))
        final = profile
        changes = {"appended": {"lich_su_bien_dong_luong": [data]}}
    else:
        final, changes = merge_and_save(profile_key, data, overwrite=False)
    
    return {
        "success": True,
        "message": "Đã lưu dữ liệu lên Supabase",
        "profile_key": profile_key,
        "changes": changes
    }


# ---- AUTO-FILL CHROME ----
@app.post("/api/autofill", response_model=AutofillResponse)
async def autofill_chrome(
    request: AutofillRequest,
    user: Dict = Depends(get_current_user)
):
    """Trigger autofill in Chrome via CDP."""
    if user.get("role") == "guest":
        raise HTTPException(status_code=401, detail="Cần đăng nhập")
    
    # Verify access to profile
    allowed = user.get("allowed_profiles", [])
    if request.profile_key not in allowed and user.get("role") not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Không có quyền truy cập hồ sơ này")
    
    # Get profile data if form_data not fully provided
    form_data = request.form_data
    if not form_data:
        profile = load_user_profile(request.profile_key) or {}
        form_data = {
            "ho_va_ten": profile.get("ho_va_ten", ""),
            "email": profile.get("email", ""),
            "dien_thoai": profile.get("dien_thoai", ""),
            "don_vi_cong_tac": profile.get("don_vi_cong_tac", ""),
            "chuc_vu": profile.get("chuc_vu", ""),
            "ngay_sinh": profile.get("ngay_sinh", ""),
            "hoc_ham": profile.get("hoc_ham", ""),
            "hoc_vi": profile.get("hoc_vi", ""),
        }
    
    result = await autofill_via_cdp(request.profile_key, form_data, request.target_url)
    return AutofillResponse(**result)


# ---- PROFILES & SALARY API ----
@app.get("/api/profiles")
async def list_profiles(user: Dict = Depends(get_current_user)):
    allowed = user.get("allowed_profiles", [])
    profiles = await load_many_profiles(allowed)
    return {"profiles": [
        {"profile_key": k, "display_name": v.get("ho_va_ten") or v.get("ho_ten") or v.get("full_name") or k, "has_data": bool(v)}
        for k, v in profiles.items()
    ]}


@app.get("/api/profile/{profile_key}")
async def get_profile(profile_key: str, user: Dict = Depends(get_current_user)):
    allowed = user.get("allowed_profiles", [])
    if profile_key not in allowed and user.get("role") not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Không có quyền truy cập hồ sơ này")
    data = await load_user_profile(profile_key)
    if not data:
        raise HTTPException(status_code=404, detail="Hồ sơ không tồn tại")
    return {"data": data, "profile_key": profile_key}


@app.get("/api/salary/{name}")
async def get_salary(name: str, user: Dict = Depends(get_current_user)):
    role = user.get("role", "user")
    username = user.get("username", "")
    user_record = user.get("user_record", {})
    result = tra_cuu_luong(name, username, role, user_record, preset="all")
    if "error" in result:
        raise HTTPException(status_code=403, detail=result["error"])
    return result


@app.get("/api/skills")
async def list_skills_api(user: Dict = Depends(get_current_user)):
    username = user.get("username", "")
    if not username:
        return {"skills": []}
    tree = get_user_skill_tree(username)
    return {"skills": tree}


@app.post("/api/skills/run")
async def run_skill_api(skill_name: str, args: Dict, user: Dict = Depends(get_current_user)):
    username = user.get("username", "")
    allowed_profiles = user.get("allowed_profiles", [])
    result = run_skill(skill_name, args, username, allowed_profiles)
    return result


@app.get("/api/finance/projects")
async def list_finance_projects(user: Dict = Depends(get_current_user)):
    role = user.get("role", "user")
    own_profile = user.get("own_profile", "")
    allowed_tools = set(user.get("allowed_tools", []))
    can_finance = role in ("admin", "manager") or bool(allowed_tools.intersection({"workspace", "finance"}))
    if not can_finance:
        raise HTTPException(status_code=403, detail="Không có quyền truy cập tài chính")
    visible_pids = None if role in ("admin", "manager") else get_visible_project_ids(
        type("Obj", (), {"role": "user", "own_profile": own_profile})(), load_finance_data()[0]
    )
    projects, _, _ = load_finance_data()
    if visible_pids is not None:
        projects = {pid: p for pid, p in projects.items() if pid in visible_pids}
    return {"projects": projects}


# ===================== MAIN =====================
if __name__ == "__main__":
    import uvicorn
    print("🚀 Starting QLTH Local Server...")
    print(f"📍 Frontend: http://localhost:8000")
    print(f"📍 API Docs: http://localhost:8000/docs")
    print(f"📍 Chrome CDP: {CHROME_CDP_URL}")
    uvicorn.run(app, host="0.0.0.0", port=8000)