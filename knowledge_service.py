"""Trích xuất quy định từ PDF bằng Gemini, không phụ thuộc Streamlit."""

from __future__ import annotations

import json
import logging
import os

import pymupdf

from ai_client import generate_gemini_text_real, generate_gemini_with_file_real

logger = logging.getLogger(__name__)


def _extract_text_from_page(page) -> str:
    """Đọc chữ thường, sau đó thử chữ ẩn hoặc font lỗi qua rawdict."""
    text = page.get_text("text")
    if len(text.strip()) >= 10:
        return text
    raw_lines = []
    rawdict = page.get_text("rawdict")
    for block in rawdict.get("blocks", []):
        for line in block.get("lines", []):
            chars = [
                char.get("c", "")
                for span in line.get("spans", [])
                for char in span.get("chars", [])
            ]
            raw_lines.append("".join(chars))
    return "\n".join(raw_lines)


def _rules_prompt(chunk_text: str, pages_this_run: int, scanned: bool) -> str:
    source = (
        f"{pages_this_run} trang ảnh scan của văn bản pháp luật"
        if scanned
        else f"phần văn bản sau gồm {pages_this_run} trang"
    )
    prompt = f"""Bạn là chuyên gia pháp chế Việt Nam. Đọc kỹ {source}.
Trích xuất các quy định thành MẢNG JSON. Mỗi phần tử có:
- "dieu_khoan": số điều, khoản hoặc mục
- "noi_dung": nội dung đầy đủ của quy định
- "muc_chi": mức chi nếu có, null nếu không có
Chỉ trả về JSON, không bọc markdown và không giải thích thêm."""
    if not scanned:
        prompt += f'\n\nVăn bản:\n"""\n{chunk_text}\n"""'
    return prompt


def _parse_rules(raw_response: str) -> list:
    raw = (raw_response or "").strip()
    if raw.startswith("```json"):
        raw = raw[7:]
    elif raw.startswith("```"):
        raw = raw[3:]
    if raw.endswith("```"):
        raw = raw[:-3]
    parsed = json.loads(raw.strip())
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        for key in ("rules", "quy_dinh", "data", "items"):
            if isinstance(parsed.get(key), list):
                return parsed[key]
        return [parsed]
    return []


def extract_chunk_from_pdf_bytes(
    pdf_bytes: bytes,
    start_page: int = 0,
    max_pages_per_run: int = 10,
):
    """Xử lý một nhóm trang và trả về (tokens, số trang, rules, tổng trang, trạng thái)."""
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            total_pages = len(doc)
            if start_page >= total_pages:
                return 0, 0, [], total_pages, "Đã xử lý xong file."
            end_page = min(start_page + max_pages_per_run, total_pages)
            pages_this_run = end_page - start_page
            chunk_text = "\n".join(
                _extract_text_from_page(doc[index]) for index in range(start_page, end_page)
            )
            is_scanned = len(chunk_text.strip()) < 50
            scan_bytes = None
            if is_scanned:
                with pymupdf.open() as sub_doc:
                    sub_doc.insert_pdf(doc, from_page=start_page, to_page=end_page - 1)
                    scan_bytes = sub_doc.tobytes()

        prompt = _rules_prompt(chunk_text, pages_this_run, is_scanned)
        if is_scanned:
            raw_response, model_name = generate_gemini_with_file_real(
                prompt, scan_bytes, "application/pdf"
            )
        else:
            raw_response, model_name = generate_gemini_text_real(prompt)
        if not raw_response:
            return (
                0,
                pages_this_run,
                [],
                total_pages,
                "AI chưa phản hồi. Hãy kiểm tra GEMINI_API_KEY hoặc thử lại sau.",
            )
        try:
            rules = _parse_rules(raw_response)
        except (ValueError, TypeError) as exc:
            logger.warning("Không đọc được JSON tri thức từ model %s: %s", model_name, exc)
            return (
                0,
                pages_this_run,
                [],
                total_pages,
                "AI trả về dữ liệu không đúng cấu trúc. Vui lòng thử lại.",
            )
        # Hàm AI dùng chung không trả usage_metadata nên không suy diễn số token.
        return 0, pages_this_run, rules, total_pages, "OK"
    except Exception as exc:
        logger.exception("Không xử lý được PDF tri thức: %s", exc)
        return 0, 0, [], 0, "Không đọc được PDF. File có thể bị hỏng hoặc không đúng định dạng."


def extract_chunk_from_pdf(pdf_path, start_page=0, max_pages_per_run=10):
    """Giữ API tương thích với bản cũ nhận đường dẫn file."""
    if not os.path.exists(pdf_path):
        return 0, 0, [], 0, "File PDF không tồn tại."
    try:
        with open(pdf_path, "rb") as file:
            pdf_bytes = file.read()
    except OSError:
        return 0, 0, [], 0, "Không thể đọc file PDF."
    return extract_chunk_from_pdf_bytes(pdf_bytes, start_page, max_pages_per_run)


def extract_all_rules_from_pdf(pdf_bytes: bytes, max_pages_per_run: int = 10) -> dict:
    """Xử lý toàn bộ PDF và trả về rules cùng thông tin tiến trình cho API."""
    all_rules = []
    total_pages = 0
    start_page = 0
    while True:
        _, pages_done, rules, total_pages, message = extract_chunk_from_pdf_bytes(
            pdf_bytes, start_page=start_page, max_pages_per_run=max_pages_per_run
        )
        if message not in ("OK", "Đã xử lý xong file."):
            return {"rules": all_rules, "total_pages": total_pages, "error": message}
        all_rules.extend(rules)
        if pages_done == 0:
            break
        start_page += pages_done
        if start_page >= total_pages:
            break
    return {"rules": all_rules, "total_pages": total_pages, "error": None}
