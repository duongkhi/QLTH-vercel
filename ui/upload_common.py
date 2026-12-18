# ui/upload_common.py
# Hàm dùng chung cho xử lý upload file (PDF/DOCX/ảnh) và parse JSON từ AI.

import json
import re


def _parse_json_from_ai(raw: str) -> dict | list | None:
    """Parse JSON từ response AI, xử lý các trường hợp bao markdown, text thừa."""
    if not raw:
        return None
    s = raw.strip()

    # Bóc markdown ```json ... ```
    if s.startswith("```json"):
        s = s[7:]
    elif s.startswith("```"):
        s = s[3:]
    if s.endswith("```"):
        s = s[:-3]
    s = s.strip()

    # Tìm JSON object/array đầu tiên trong chuỗi
    # Thử parse trực tiếp trước
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass

    # Tìm cặp ngoặc {} hoặc [] bao quanh JSON
    # Thử tìm object
    obj_match = re.search(r"\{.*\}", s, re.DOTALL)
    if obj_match:
        try:
            return json.loads(obj_match.group(0))
        except json.JSONDecodeError:
            pass

    # Thử tìm array
    arr_match = re.search(r"\[.*\]", s, re.DOTALL)
    if arr_match:
        try:
            return json.loads(arr_match.group(0))
        except json.JSONDecodeError:
            pass

    return None