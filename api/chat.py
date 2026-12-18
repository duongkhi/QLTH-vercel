#!/usr/bin/env python3
"""
FastAPI backend for Vercel deployment - Optimized for Vercel limits:
- Timeout: max 55s (under Vercel 60s limit)
- Streaming support via SSE
- No heavy libraries (pandas, streamlit, etc.)
- File processing: small files (<1MB) on server, large files via client-side
- Bundle size < 250MB
"""
import os
import json
import base64
import asyncio
from typing import Optional, List, Dict, Any
from datetime import datetime
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel, Field
from supabase import create_client, Client
import google.generativeai as genai
from google.generativeai import types as genai_types

# ===================== CONFIG =====================
SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://kvymgzfdgotogzlnphfm.supabase.co")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

if not SUPABASE_KEY:
    print("⚠️ SUPABASE_KEY not set")
if not GEMINI_API_KEY:
    print("⚠️ GEMINI_API_KEY not set")

# Vercel timeout limits
MAX_TIMEOUT = 55  # seconds (under Vercel 60s limit)
GEMINI_TIMEOUT = 50  # seconds for Gemini calls

# ===================== INIT =====================
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

genai.configure(api_key=GEMINI_API_KEY)
# Use fast model for chat, pro for file processing
gemini_chat = genai.GenerativeModel(
    "gemini-3.5-flash",
    generation_config=genai_types.GenerationConfig(
        temperature=0.3,
        max_output_tokens=2048,
    )
)
gemini_fast = genai.GenerativeModel(
    "gemini-3.5-flash",
    generation_config=genai_types.GenerationConfig(
        temperature=0.2,
        max_output_tokens=1024,
    )
)

# ===================== MODELS =====================
class ChatRequest(BaseModel):
    message: str
    history: List[Dict[str, str]] = Field(default_factory=list)
    file: Optional[Dict[str, Any]] = None  # For small files only (<1MB)
    stream: bool = False  # Enable SSE streaming

class ChatResponse(BaseModel):
    answer: str
    metadata: Optional[Dict[str, Any]] = None

# ===================== SUPABASE HELPERS =====================
TABLE = "app_data"

async def load_json_from_db(key: str) -> dict:
    try:
        resp = supabase.table(TABLE).select("data").eq("key", key).execute()
        return resp.data[0]["data"] if resp.data else {}
    except Exception as e:
        print(f"Supabase read error for {key}: {e}")
        return {}

async def load_many_profiles(keys: List[str]) -> Dict[str, dict]:
    if not keys:
        return {}
    try:
        resp = supabase.table(TABLE).select("key, data").in_("key", keys).execute()
        return {r["key"]: r["data"] for r in (resp.data or [])}
    except Exception as e:
        print(f"load_many error: {e}")
        return {}

async def get_ai_settings() -> dict:
    default = {"chat_system_prompt": "Bạn là trợ lý AI chuyên nghiệp, thân thiện và chính xác."}
    data = await load_json_from_db("ai_settings")
    return {**default, **data} if data else default

async def get_all_profile_keys() -> List[str]:
    try:
        resp = supabase.table(TABLE).select("key").execute()
        return [r["key"] for r in (resp.data or [])]
    except Exception as e:
        print(f"list keys error: {e}")
        return []

async def load_user_profile(profile_key: str) -> dict:
    return await load_json_from_db(profile_key)

# ===================== GEMINI HELPERS WITH TIMEOUT =====================
async def call_gemini_with_timeout(
    model: genai.GenerativeModel,
    prompt: str,
    system: Optional[str] = None,
    json_mode: bool = False,
    timeout: float = 50
) -> str:
    """Call Gemini with timeout protection."""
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
    """Stream Gemini response via async generator."""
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

# ===================== TOOLS (SIMPLIFIED) =====================
TOOL_SCHEMA = """Các công cụ (trả về JSON action):
- get_profile_data: {"profile_name": "..."} - lấy hồ sơ 1 người
- list_accessible_profiles: {} - liệt kê hồ sơ được phép
- search_profiles: {"field": "ho_va_ten", "operator": "eq|like", "value": "..."} - tìm kiếm

Trả về JSON: {"action": "tool_name", "args": {...}} hoặc {"action": "final", "answer": "..."}"""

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
    return {"profiles": [
        {"profile_key": k, "display_name": v.get("ho_va_ten") or v.get("ho_ten") or v.get("full_name") or k, "has_data": bool(v)}
        for k, v in profiles.items()
    ]}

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
            results.append({"profile_key": k, "ho_va_ten": v.get("ho_ten") or k, "matched_value": field_val})
    return {"results": results}

TOOLS = {
    "get_profile_data": tool_get_profile_data,
    "list_accessible_profiles": tool_list_accessible_profiles,
    "search_profiles": tool_search_profiles,
}

# ===================== INTENT CLASSIFICATION =====================
INTENT_PROMPT = """Phân loại ý định: chat | retrieve | file
- chat: chào hỏi, hỏi chung, không cần dữ liệu
- retrieve: hỏi về người, hồ sơ, cần tra DB
- file: xử lý file CV/PDF/DOCX

Câu hỏi: {question}
Trả về 1 từ: chat, retrieve, file."""

async def classify_intent(question: str) -> str:
    prompt = INTENT_PROMPT.format(question=question)
    try:
        result = await call_gemini_with_timeout(gemini_fast, prompt, timeout=10)
        intent = result.strip().lower()
        if intent in ("chat", "retrieve", "file"):
            return intent
    except Exception as e:
        print(f"Intent error: {e}")
    return "chat"

# ===================== TOOL CALLING =====================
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

# ===================== SYNTHESIS =====================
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

# ===================== FILE PROCESSING (SMALL FILES ONLY) =====================
MAX_FILE_SIZE = 1024 * 1024  # 1MB limit for server-side processing

async def process_small_file(file_data: Dict) -> str:
    """Process files <1MB on server."""
    try:
        file_bytes = base64.b64decode(file_data["data"])
        if len(file_bytes) > MAX_FILE_SIZE:
            return f"File quá lớn ({len(file_bytes)} bytes). Vui lòng upload trực tiếp từ trình duyệt."

        mime_type = file_data.get("type", "application/octet-stream")
        filename = file_data.get("name", "file")

        response = await asyncio.to_thread(
            genai.GenerativeModel("gemini-3.5-flash").generate_content,
            [
                f"""Trích xuất JSON từ '{filename}':
- ho_va_ten, hoc_ham, hoc_vi, chuc_vu, don_vi_cong_tac, ngay_sinh
- cong_bo: [{{\"ten_cong_trinh\", \"nam_cong_bo\", \"noi_cong_bo\", \"phan_loai\", \"vai_tro\", \"doi\"}}]
Chỉ trả JSON.""",
                genai_types.Part.from_bytes(data=file_bytes, mime_type=mime_type)
            ],
            generation_config=genai_types.GenerationConfig(temperature=0.1, max_output_tokens=2048)
        )
        return response.text.strip() if response.text else ""
    except Exception as e:
        print(f"File error: {e}")
        return ""

# ===================== MAIN CHAT FLOW =====================
async def process_chat(message: str, history: List[Dict], file: Optional[Dict], user_context: Dict, stream: bool = False) -> str:
    db_prompt = (await get_ai_settings()).get("chat_system_prompt", "Bạn là trợ lý AI chuyên nghiệp.")
    
    context = {
        "role": user_context.get("role", "user"),
        "own_profile": user_context.get("own_profile"),
        "allowed_profiles": user_context.get("allowed_profiles", []),
        "username": user_context.get("username", ""),
    }

    # Small file handling
    if file and file.get("data"):
        extracted = await process_small_file(file)
        if extracted:
            return f"📄 Đã trích xuất: {extracted[:500]}..."
        return "❌ Không xử lý được file."

    intent = await classify_intent(message)

    if intent == "chat":
        history_text = "\n".join([f"{'User' if m['role']=='user' else 'AI'}: {m['content']}" for m in history[-4:]])
        if stream:
            # For streaming, we handle it in the endpoint by calling the stream generator directly
            # Return a special marker that the endpoint will recognize
            return "__STREAM__"
        return await call_gemini_with_timeout(gemini_chat, message, system=f"{db_prompt}\nLịch sử: {history_text}")

    # Retrieve flow
    tool_result = await call_tools(message, context, (await get_ai_settings()).get("chat_system_prompt", ""))
    if "error" in tool_result:
        return f"❌ Lỗi: {tool_result['error']}"
    if tool_result.get("action") == "final":
        return tool_result.get("answer", "Xin lỗi.")

    return await synthesize_answer(message, tool_result.get("result", {}), context, (await get_ai_settings()).get("chat_system_prompt", ""))

# ===================== FASTAPI APP =====================
@asynccontextmanager
async def lifespan(app: FastAPI):
    yield

app = FastAPI(title="AI Agent API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ===================== API ROUTES =====================
class ChatRequest(BaseModel):
    message: str
    history: List[Dict[str, str]] = Field(default_factory=list)
    file: Optional[Dict[str, Any]] = None
    stream: bool = False

class ChatResponse(BaseModel):
    answer: str
    metadata: Optional[Dict[str, Any]] = None

async def get_current_user(authorization: Optional[str] = Header(None)) -> Dict:
    if not authorization or not authorization.startswith("Bearer "):
        return {"role": "guest", "username": "", "allowed_profiles": [], "own_profile": None}
    token = authorization.replace("Bearer ", "")
    try:
        resp = supabase.auth.get_user(token)
        user = resp.user
        if not user:
            return {"role": "guest", "username": "", "allowed_profiles": [], "own_profile": None}
        profile = await load_json_from_db(f"profile_{user.id}") or {}
        return {
            "role": profile.get("role", "user"),
            "username": user.email,
            "allowed_profiles": profile.get("allowed_profiles", []),
            "own_profile": profile.get("own_profile"),
        }
    except Exception:
        return {"role": "guest", "username": "", "allowed_profiles": [], "own_profile": None}

@app.post("/api/chat")
async def chat_endpoint(request: ChatRequest, user: Dict = Depends(get_current_user)):
    try:
        answer = await process_chat(
            message=request.message,
            history=request.history,
            file=request.file,
            user_context={
                "role": user.get("role", "guest"),
                "username": user.get("username", ""),
                "allowed_profiles": user.get("allowed_profiles", []),
                "own_profile": user.get("own_profile"),
            },
            stream=request.stream
        )

        if request.stream and answer == "__STREAM__":
            # Handle streaming by calling the generator directly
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

@app.get("/api/health")
async def health_check():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)