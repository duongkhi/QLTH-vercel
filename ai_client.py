import math
import time
import os
import json
import urllib.request
import urllib.error
from functools import lru_cache

import streamlit as st

from config import MAX_RETRIES


# ==========================================
# NVIDIA API (Nemotron) — tất cả hàm gọi AI
# ==========================================

def _get_nvidia_api_key() -> str | None:
    """Lấy NVIDIA_API_KEY từ st.secrets hoặc biến môi trường."""
    try:
        key = st.secrets.get("NVIDIA_API_KEY", "")
    except Exception:
        key = ""
    if not key:
        key = os.environ.get("NVIDIA_API_KEY", "")
    return key or None


def call_nvidia(prompt: str, system: str | None = None, model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b",
                temperature: float = 0.3, max_tokens: int = 1024) -> str | None:
    """
    Gọi NVIDIA API (Nemotron) để sinh văn bản.

    Parameters:
        prompt: Nội dung người dùng (role user).
        system: Hướng dẫn hệ thống (role system), gửi kèm nếu không None.
        model: Model NVIDIA NIM.
        temperature, max_tokens: Tham số sinh văn bản.

    Returns:
        Chuỗi văn bản trả về, hoặc None nếu lỗi.
    """
    api_key = _get_nvidia_api_key()
    if not api_key:
        return None

    url = "https://integrate.api.nvidia.com/v1/chat/completions"

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8")
            result = json.loads(body)
            choices = result.get("choices", [])
            if choices:
                return choices[0].get("message", {}).get("content", "")
            return None
    except urllib.error.HTTPError as e:
        # In mã lỗi HTTP và nội dung chi tiết (ẩn API key) để chẩn đoán nguyên nhân
        err_body = ""
        try:
            err_body = e.read().decode("utf-8")[:1000]
        except Exception:
            err_body = "<không đọc được nội dung lỗi>"
        print(f"❌ NVIDIA HTTP {e.code}: {err_body}")
        return None
    except Exception as e:
        print(f"❌ NVIDIA lỗi kết nối: {type(e).__name__}: {e}")
        return None


def call_nvidia_json(prompt: str, system: str | None = None, model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b",
                     temperature: float = 0.2, max_tokens: int = 2048) -> str | None:
    """
    Gọi NVIDIA API yêu cầu trả về JSON thuần.

    Hàm này chèn hướng dẫn trả về JSON vào đầu prompt để giảm nguy hiểm AI trả markdown.
    """
    json_instruction = (
        "Trả về CHỈ duy nhất một đối tượng JSON thuần khiết, không được kèm markdown, "
        "không được bọc trong ```json ..., không giải thích thêm.\n\n"
    )
    full_prompt = json_instruction + prompt
    return call_nvidia(full_prompt, system=system, model=model, temperature=temperature, max_tokens=max_tokens)


def call_nvidia_text(prompt: str, system: str | None = None, model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b",
                     temperature: float = 0.3, max_tokens: int = 1024) -> str | None:
    """
    Alias của call_nvidia, giữ tên để tương thích với mã cũ gọi generate_gemini_text.
    """
    return call_nvidia(prompt, system=system, model=model, temperature=temperature, max_tokens=max_tokens)


def call_ai_with_fallback(prompt: str) -> str | None:
    """
    Gọi NVIDIA API (đã là duy nhất sau khi chuyển đổi hoàn toàn).
    Giữ tên hàm để các module cũ vẫn import được.
    """
    return call_nvidia(prompt)


# ==========================================
# STREAM: NVIDIA NIM Lightning (chat thông thường)
# ==========================================

def call_nvidia_stream(
    prompt: str,
    system: str | None = None,
    model: str = "nvidia/nemotron-3.5-lightning-30b-a3b",
    temperature: float = 0.3,
    max_tokens: int = 1024,
):
    """
    Generator gọi NVIDIA NIM với stream=True, yield từng đoạn văn bản ngay khi nhận được.
    Dùng cho khung chat thông thường để người dùng thấy chữ hiện ra ngay lập tức.

    Parameters:
        prompt: Nội dung người dùng (role user).
        system: Hướng dẫn hệ thống (role system), gửi kèm nếu không None.
        model: Model NVIDIA NIM.
        temperature, max_tokens: Tham số sinh văn bản.

    Yields:
        Chuỗi văn bản partial (delta) từ NVIDIA NIM.
    """
    api_key = _get_nvidia_api_key()
    if not api_key:
        return

    url = "https://integrate.api.nvidia.com/v1/chat/completions"

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Cache-Control": "no-cache",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            for raw_line in resp:
                try:
                    line = raw_line.decode("utf-8").strip()
                except Exception:
                    continue
                if not line:
                    continue
                if line.startswith("data: "):
                    content = line[6:]
                    if content == "[DONE]":
                        break
                    try:
                        chunk = json.loads(content)
                        delta = chunk.get("choices", [{}])[0].get("delta", {})
                        text = delta.get("content", "")
                        if text:
                            yield text
                    except Exception:
                        continue
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8")[:1000]
        except Exception:
            err_body = "<không đọc được nội dung lỗi>"
        print(f"❌ NVIDIA Stream HTTP {e.code}: {err_body}")
        return
    except Exception as e:
        print(f"❌ NVIDIA Stream lỗi kết nối: {type(e).__name__}: {e}")
        return


# --- Gemini (giữ lại cho trích xuất CV/tài liệu và fallback khi NVIDIA lỗi) ---
try:
    from google import genai
    from google.genai import types as genai_types
    from google.genai.errors import APIError as GeminiAPIError
    _GEMINI_AVAILABLE = True
except Exception:
    _GEMINI_AVAILABLE = False


@lru_cache(maxsize=1)
def get_client():
    """Trả về cấu hình NVIDIA cho các luồng chat đang dùng Nemotron."""
    api_key = _get_nvidia_api_key()
    return {"api_key": api_key} if api_key else None


def _get_gemini_api_key() -> str | None:
    """Lấy khóa Gemini độc lập với khóa NVIDIA."""
    try:
        key = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        key = ""
    if not key:
        key = os.environ.get("GEMINI_API_KEY", "")
    return key or None


@lru_cache(maxsize=1)
def get_gemini_client():
    """Tạo Gemini client khi có GEMINI_API_KEY, không yêu cầu NVIDIA_API_KEY."""
    if not _GEMINI_AVAILABLE:
        return None
    api_key = _get_gemini_api_key()
    if not api_key:
        return None
    try:
        return genai.Client(api_key=api_key)
    except Exception as e:
        print(f"❌ Không khởi tạo được Gemini client: {e}")
        return None


def has_gemini_api_key() -> bool:
    """Cho UI kiểm tra khả năng dùng Gemini mà không phụ thuộc cấu hình NVIDIA."""
    return bool(_get_gemini_api_key() and _GEMINI_AVAILABLE)


def _build_config(thinking, json_mode):
    """Giữ lại để tương thích, không dùng nữa khi chuyển sang NVIDIA."""
    return {"thinking": thinking, "json_mode": json_mode}


def call_model_json(prompt, progress, start=20, end=95, label="🤖 AI"):
    """
    Gọi NVIDIA API để sinh JSON. Nếu NVIDIA lỗi, tự động fallback sang Gemini thật
    (dùng cho trích xuất CV/tài liệu). Giữ tham số progress để không破坏 các giao diện cũ.
    """
    client = get_client()
    if not client:
        # Không có NVIDIA_API_KEY, thử Gemini thật ngay
        real, model_name = generate_gemini_text_real(prompt)
        if real:
            return real
        raise RuntimeError("Chưa cấu hình NVIDIA_API_KEY và không có GEMINI_API_KEY.")

    last_err = None
    for att in range(MAX_RETRIES + 1):
        try:
            progress.progress(start, text=f"{label} (NVIDIA)...")
            text = call_nvidia_json(prompt)
            if text:
                return text
            raise RuntimeError("NVIDIA trả về trống.")
        except Exception as e:
            last_err = e
            if att < MAX_RETRIES:
                time.sleep(2 ** att)
                continue
            break

    # Hết lượt thử NVIDIA → fallback Gemini thật
    real, model_name = generate_gemini_text_real(prompt)
    if real:
        return real

    raise RuntimeError(f"NVIDIA quá tải hoặc lỗi. Last error: {last_err!r}") from last_err


def generate_gemini_text(prompt: str, system: str | None = None) -> str | None:
    """
    Gọi NVIDIA API trả về văn bản thuần (mặc định).
    Giữ tên generate_gemini_text để các module cũ import mà không lỗi.
    """
    client = get_client()
    if not client:
        return None

    last_err = None
    for att in range(MAX_RETRIES + 1):
        try:
            text = call_nvidia_text(prompt, system=system)
            if text:
                return text
            raise RuntimeError("NVIDIA trả về trống.")
        except Exception as e:
            last_err = e
            if att < MAX_RETRIES:
                time.sleep(2 ** att)
                continue
            break
    return None


def generate_gemini_text_real(prompt: str) -> tuple[str | None, str | None]:
    """
    Gọi Gemini API thật (Google GenAI) để dùng cho trích xuất CV/tài liệu
    hoặc làm nguồn dự phòng khi NVIDIA NIM gặp lỗi.
    Yêu cầu GEMINI_API_KEY trong st.secrets hoặc biến môi trường.

    Returns:
        Tuple (text, model_name) hoac (None, None) neu that bai.
    """
    if not _GEMINI_AVAILABLE:
        print("[DEBUG Gemini] _GEMINI_AVAILABLE = False")
        return None, None

    client = get_gemini_client()
    if not client:
        print("[DEBUG Gemini] Khong khoi tao duoc client, tra ve None")
        return None, None

    try:
        # Danh sách model fallback, sap xep theo uu tien cao nhat truoc:
        # gemini-2.0-flash-exp, gemini-1.5-flash, gemini-1.5-flash-8b
        fallback_models = [
            "gemini-2.0-flash-exp",
            "gemini-1.5-flash",
            "gemini-1.5-flash-8b",
        ]
        MAX_ATTEMPTS_PER_MODEL = 3
        RETRY_WAIT_SECONDS = 10
        last_error = None
        for model_name in fallback_models:
            for attempt in range(1, MAX_ATTEMPTS_PER_MODEL + 1):
                try:
                    # gemini-2.0-flash-exp khong ho tro ThinkingLevel.MINIMAL -> dung LOW
                    thinking = (
                        genai_types.ThinkingLevel.LOW
                        if "2.0" in model_name
                        else genai_types.ThinkingLevel.MINIMAL
                    )
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=genai_types.GenerateContentConfig(
                            thinking_config=genai_types.ThinkingConfig(
                                thinking_level=thinking
                            )
                        ),
                    )
                    if resp.text:
                        print(f"[DEBUG Gemini] Goi Gemini thanh cong voi model {model_name}")
                        return resp.text, model_name
                except Exception as e:
                    last_error = e
                    err_str = str(e).lower()
                    # Neu la loi auth (401/403) khong can thu model tiep theo
                    if "401" in err_str or "403" in err_str or "unauthorized" in err_str or "forbidden" in err_str:
                        print(f"[DEBUG Gemini] Model {model_name} loi auth: {e}, bo qua fallback")
                        raise
                    # Het token (429) -> chuyen model ngay, khong retry
                    if "429" in err_str or "quota" in err_str or "rate limit" in err_str:
                        print(f"[DEBUG Gemini] Model {model_name} het token, chuyen model ngay: {e}")
                        break
                    # Loi 5xx (ban) -> cho phep retry neu chua het lan
                    if attempt < MAX_ATTEMPTS_PER_MODEL:
                        print(f"[DEBUG Gemini] Model {model_name} loi lan {attempt}/{MAX_ATTEMPTS_PER_MODEL}, doi {RETRY_WAIT_SECONDS}s...: {e}")
                        time.sleep(RETRY_WAIT_SECONDS)
                        continue
                    print(f"[DEBUG Gemini] Model {model_name} het {MAX_ATTEMPTS_PER_MODEL} lan, chuyen model tiep theo: {e}")
                    break
        print(f"[DEBUG Gemini] Het tat ca model fallback, loi cuoi cung: {last_error}")
    except Exception as e:
        print(f"[DEBUG Gemini] Loi ngoai le: {e}")
        return None, None
    print("[DEBUG Gemini] Khong co model nao tra ve ket qua")
    return None, None


def generate_gemini_with_file_real(
    prompt: str,
    file_bytes: bytes,
    mime_type: str,
) -> tuple[str | None, str | None]:
    """
    Gửi kèm file nhị phân (PDF, ảnh PNG/JPG...) trực tiếp lên Gemini multimodal.
    Gemini tự đọc và trích xuất thông tin từ file, không cần trích xuất văn bản cục bộ trước.

    Returns:
        Tuple (text, model_name) hoac (None, None) neu that bai.
    """
    if not _GEMINI_AVAILABLE:
        print("[DEBUG Gemini] _GEMINI_AVAILABLE = False")
        return None, None

    client = get_gemini_client()
    if not client:
        print("[DEBUG Gemini File] Khong khoi tao duoc client, tra ve None")
        return None, None

    try:
        # Danh sách model fallback, sap xep theo uu tien cao nhat truoc:
        # gemini-2.0-flash-exp, gemini-1.5-flash, gemini-1.5-flash-8b
        fallback_models = [
            "gemini-2.0-flash-exp",
            "gemini-1.5-flash",
            "gemini-1.5-flash-8b",
        ]
        MAX_ATTEMPTS_PER_MODEL = 3
        RETRY_WAIT_SECONDS = 10
        last_error = None
        for model_name in fallback_models:
            for attempt in range(1, MAX_ATTEMPTS_PER_MODEL + 1):
                try:
                    thinking = (
                        genai_types.ThinkingLevel.LOW
                        if "2.0" in model_name
                        else genai_types.ThinkingLevel.MINIMAL
                    )
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=[
                            prompt,
                            genai_types.Part.from_bytes(data=file_bytes, mime_type=mime_type),
                        ],
                        config=genai_types.GenerateContentConfig(
                            thinking_config=genai_types.ThinkingConfig(
                                thinking_level=thinking
                            )
                        ),
                    )
                    if resp.text:
                        print(f"[DEBUG Gemini File] Goi Gemini thanh cong voi model {model_name}")
                        return resp.text, model_name
                except Exception as e:
                    last_error = e
                    err_str = str(e).lower()
                    if "401" in err_str or "403" in err_str or "unauthorized" in err_str or "forbidden" in err_str:
                        print(f"[DEBUG Gemini File] Model {model_name} loi auth: {e}, bo qua fallback")
                        raise
                    if "429" in err_str or "quota" in err_str or "rate limit" in err_str:
                        print(f"[DEBUG Gemini File] Model {model_name} het token, chuyen model ngay: {e}")
                        break
                    if attempt < MAX_ATTEMPTS_PER_MODEL:
                        print(f"[DEBUG Gemini File] Model {model_name} loi lan {attempt}/{MAX_ATTEMPTS_PER_MODEL}, doi {RETRY_WAIT_SECONDS}s...: {e}")
                        time.sleep(RETRY_WAIT_SECONDS)
                        continue
                    print(f"[DEBUG Gemini File] Model {model_name} het {MAX_ATTEMPTS_PER_MODEL} lan, chuyen model tiep theo: {e}")
                    break
        print(f"[DEBUG Gemini File] Het tat ca model fallback, loi cuoi cung: {last_error}")
    except Exception as e:
        print(f"[DEBUG Gemini File] Loi ngoai le: {e}")
        return None, None
    print("[DEBUG Gemini File] Khong co model nao tra ve ket qua")
    return None, None


def _generate_with_retry(prompt: str, max_retries=1, system: str | None = None):
    """
    Gọi NVIDIA API với văn bản thuần (thay thế cho Gemini function calling).
    Trả về chuỗi text hoặc None nếu lỗi.

    max_retries=1: chỉ thử lại 1 lần (2 giây) nếu lỗi tạm thời (5xx/timeout).
    Lỗi 400/401/404 (sai key, sai model, sai payload) sẽ không retry để tránh đơ ứng dụng.

    system: Hướng dẫn hệ thống (role system), gửi kèm nếu không None.
    """
    client = get_client()
    if not client:
        raise RuntimeError("Chưa cấu hình NVIDIA_API_KEY.")

    last_err = None
    for att in range(max_retries + 1):
        try:
            text = call_nvidia_text(prompt, system=system)
            if text:
                return text
            raise RuntimeError("NVIDIA trả về trống.")
        except Exception as e:
            last_err = e
            msg = str(e)
            # Lỗi 400/401/404 là lỗi cấu hình, không nên retry
            if any(code in msg for code in ("HTTP 400", "HTTP 401", "HTTP 404")):
                break
            if att < max_retries:
                wait_time = 2  # chỉ đợi 2 giây
                print(f"⚠️ Gặp lỗi từ NVIDIA, thử lại sau {wait_time} giây...")
                time.sleep(wait_time)
                continue
            break
    raise last_err if last_err else RuntimeError("NVIDIA quá tải hoặc lỗi.")