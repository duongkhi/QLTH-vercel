"""Chat AI có kiểm soát quyền cho ứng dụng local."""

from __future__ import annotations

import json

from ai_client import call_ai_with_fallback, call_nvidia_json, generate_gemini_text_real
from chat.router import classify_intent
from config import UserContext
from finance_agent import query_finance_data_tool, query_transactions_tool, search_knowledge_base
from finance_service import get_visible_project_ids, load_finance_data
from profile_service import resolve_profile
from profile_web_service import can_edit_profile, public_profile
from security import detect_name_from_data
from storage import get_all_existing_profiles, load_user_profile
from supabase_adapter import get_ai_settings, load_json_from_db, load_many, save_json_to_db
from ui.upload_common import _parse_json_from_ai
from user_service import tra_cuu_luong

TOOL_SCHEMA = """Các hành động được phép:
- {"action":"list_accessible_profiles","args":{}}: liệt kê cán bộ được xem
- {"action":"get_profile_data","args":{"profile_name":"..."}}: xem hồ sơ một người
- {"action":"search_profiles","args":{"field":"ho_va_ten","operator":"eq|like","value":"..."}}
- {"action":"get_salary","args":{"profile_name":"...","preset":"all|bien dong luong|lan len luong gan nhat"}}
- {"action":"query_finance_data","args":{"field":"name|pi|group|unit|total_budget|actual_budget","operator":"all|eq|like|gt|gte|lt|lte","value":"","action":"list|sum|count"}}
- {"action":"query_transactions","args":{"project_id":"","action":"list|sum|count"}}
- {"action":"search_knowledge","args":{"query":"..."}}
- {"action":"final","args":{"answer":"..."}}: chỉ dùng khi không cần dữ liệu
Chỉ trả một đối tượng JSON hành động, không markdown."""


def load_chat_history(username: str) -> list:
    if not username:
        return []
    data = load_json_from_db(f"chat_history_{username}") or []
    return data[-30:] if isinstance(data, list) else []


def save_chat_history(username: str, history: list) -> bool:
    if not username:
        return False
    return save_json_to_db(f"chat_history_{username}", history[-30:])


def _ai_json(prompt: str) -> dict | None:
    raw = call_nvidia_json(prompt)
    if not raw:
        raw, _ = generate_gemini_text_real(prompt)
    parsed = _parse_json_from_ai(raw or "")
    return parsed if isinstance(parsed, dict) else None


def _allowed_profile_keys(user: dict) -> list[str]:
    if user.get("username"):
        return list(user.get("allowed_profiles") or [])
    return get_all_existing_profiles()


def _profile_tool(args: dict, user: dict) -> dict:
    name = str(args.get("profile_name") or args.get("name") or "").strip()
    allowed = _allowed_profile_keys(user)
    key, candidates, reason, hint = resolve_profile(name, allowed)
    if not key:
        return {"error": hint or "Không tìm thấy hồ sơ.", "candidates": candidates, "reason": reason}
    data = load_user_profile(key) or {}
    if can_edit_profile(user, key):
        return {"profile_key": key, "data": data, "scope": "full"}
    return {"profile_key": key, "data": public_profile(data), "scope": "public"}


def _list_profiles_tool(user: dict) -> dict:
    keys = _allowed_profile_keys(user)
    records = load_many(keys)
    profiles = []
    for key in keys:
        data = records.get(key) or {}
        public = public_profile(data)
        profiles.append({
            "profile_key": key,
            "ho_va_ten": detect_name_from_data(public) or key,
            "chuc_vu": public.get("chuc_vu") or "",
            "don_vi": public.get("don_vi_cong_tac_con") or public.get("don_vi_cong_tac") or public.get("don_vi") or "",
        })
    return {"count": len(profiles), "profiles": profiles}


def _search_profiles_tool(args: dict, user: dict) -> dict:
    field = str(args.get("field") or "ho_va_ten")
    operator = str(args.get("operator") or "like")
    value = str(args.get("value") or "").casefold()
    if field not in {"ho_va_ten", "ho_ten", "full_name", "chuc_vu", "don_vi_cong_tac", "don_vi_cong_tac_con", "email"}:
        return {"error": "Trường tìm kiếm không được hỗ trợ."}
    keys = _allowed_profile_keys(user)
    records = load_many(keys)
    results = []
    for key in keys:
        data = public_profile(records.get(key) or {})
        field_value = str(data.get(field) or "")
        matched = field_value.casefold() == value if operator == "eq" else value in field_value.casefold()
        if matched:
            results.append({"profile_key": key, "ho_va_ten": detect_name_from_data(data) or key, "matched_value": field_value})
    return {"count": len(results), "results": results}


def _finance_allowed(user: dict) -> bool:
    tools = set(user.get("allowed_tools") or [])
    return user.get("role") in ("admin", "manager") or bool(tools.intersection({"workspace", "finance"}))


def _visible_projects(user: dict):
    context = UserContext(
        username=user.get("username", ""), record=user.get("user_record") or {},
        role=user.get("role", "guest"), own_profile=user.get("own_profile"),
        allowed_profiles=user.get("allowed_profiles") or [], allowed_tools=user.get("allowed_tools") or [],
        is_power=user.get("role") in ("admin", "manager"),
    )
    return get_visible_project_ids(context, load_finance_data()[0])


def _execute_tool(action: str, args: dict, user: dict) -> dict:
    if action == "list_accessible_profiles":
        return _list_profiles_tool(user)
    if action == "get_profile_data":
        return _profile_tool(args, user)
    if action == "search_profiles":
        return _search_profiles_tool(args, user)
    if action == "get_salary":
        name = str(args.get("profile_name") or args.get("name") or "").strip()
        if not name:
            return {"error": "Chưa có tên người cần tra cứu lương."}
        return tra_cuu_luong(
            name, user.get("username", ""), user.get("role", "guest"),
            user.get("user_record") or {}, fields=args.get("fields"), preset=args.get("preset") or "all",
        )
    if action == "query_finance_data":
        if not _finance_allowed(user):
            return {"error": "Bạn không có quyền truy cập tài chính."}
        result = query_finance_data_tool(
            str(args.get("field") or "name"), str(args.get("operator") or "all"),
            str(args.get("value") or ""), str(args.get("action") or "list"), _visible_projects(user),
        )
        return {"projects": result} if isinstance(result, list) else {"value": result}
    if action == "query_transactions":
        if not _finance_allowed(user):
            return {"error": "Bạn không có quyền truy cập chứng từ."}
        result = query_transactions_tool(
            str(args.get("project_id") or ""), str(args.get("action") or "list"), _visible_projects(user)
        )
        return {"transactions": result} if isinstance(result, list) else {"value": result}
    if action == "search_knowledge":
        tools = set(user.get("allowed_tools") or [])
        if user.get("role") not in ("admin", "manager") and "knowledge" not in tools:
            return {"error": "Bạn không có quyền tra cứu tri thức nội bộ."}
        return search_knowledge_base(str(args.get("query") or ""), module="finance")
    return {"error": "Hành động không được hỗ trợ."}


def _general_answer(message: str, history: list, system_prompt: str) -> str:
    history_text = "\n".join(
        f"{'Người dùng' if item.get('role') == 'user' else 'Trợ lý'}: {item.get('content', '')}"
        for item in history[-8:]
    )
    prompt = f"Lịch sử trò chuyện:\n{history_text}\n\nCâu hỏi mới: {message}"
    return call_ai_with_fallback(prompt) or ""


def chat_with_ai(message: str, history: list, user: dict) -> dict:
    """Trả lời bằng dữ liệu thật; không tự bịa câu trả lời khi AI không khả dụng."""
    message = (message or "").strip()
    if not message:
        return {"answer": "Vui lòng nhập câu hỏi.", "metadata": {"type": "validation"}}
    settings = get_ai_settings()
    system_prompt = settings.get("chat_system_prompt") or "Bạn là trợ lý AI tiếng Việt, trả lời ngắn gọn và chính xác."
    intent = classify_intent(message)
    if intent == "file":
        return {"answer": "Hãy dùng nút Tải tài liệu trong trang Cài đặt hồ sơ để phân tích file.", "metadata": {"type": "file"}}
    if intent == "general":
        answer = _general_answer(message, history, system_prompt)
        if not answer:
            answer = "Chưa cấu hình NVIDIA_API_KEY hoặc GEMINI_API_KEY nên chưa thể trò chuyện với AI."
        return {"answer": answer, "metadata": {"type": "general"}}

    context_prompt = (
        f"Vai trò: {user.get('role', 'guest')}. Hồ sơ liên kết: {user.get('own_profile') or '(chưa có)'}. "
        f"Số hồ sơ được xem: {len(_allowed_profile_keys(user))}."
    )
    action_data = _ai_json(
        f"{system_prompt}\n{TOOL_SCHEMA}\n{context_prompt}\nCâu hỏi: {message}\nChọn hành động phù hợp."
    )
    if not action_data:
        return {"answer": "AI chưa phản hồi nên chưa thể chọn công cụ tra cứu. Vui lòng thử lại.", "metadata": {"type": "error"}}
    action = str(action_data.get("action") or "final")
    args = action_data.get("args") or {}
    if action == "final":
        return {"answer": str(args.get("answer") or action_data.get("answer") or "Tôi chưa rõ yêu cầu."), "metadata": {"type": "general"}}
    result = _execute_tool(action, args, user)
    if "error" in result:
        return {"answer": result["error"], "metadata": {"type": "tool", "action": action, "result": result}}
    synthesis_prompt = (
        f"{system_prompt}\nCâu hỏi người dùng: {message}\n"
        f"Kết quả dữ liệu thật: {json.dumps(result, ensure_ascii=False)}\n"
        "Hãy trả lời tiếng Việt tự nhiên, ngắn gọn, chỉ dựa vào dữ liệu trên, không bịa thêm."
    )
    answer = call_ai_with_fallback(synthesis_prompt)
    if not answer:
        answer = f"Kết quả tra cứu:\n{json.dumps(result, ensure_ascii=False, indent=2)}"
    return {"answer": answer, "metadata": {"type": "tool", "action": action, "result": result}}
