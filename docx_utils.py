"""Đọc tài liệu DOCX/XLSX/PDF cho ứng dụng local, không dùng Streamlit."""

from __future__ import annotations

import io
import re
from functools import lru_cache

import pymupdf
from docx import Document

from config import MAX_CHARS


class ScannedPdfError(Exception):
    """PDF ảnh scan chưa có lớp văn bản."""


TCVN3_MAP = {
    "H·": "Họ", "h·": "họ", "vµ": "và", "tªn": "tên", "Sè": "Số",
    "Tªn": "Tên", "trêng": "trường", "®": "đ", "tõ": "từ", "b³ng": "bằng",
    "cÊp": "cấp", "ngµy": "ngày", "th,ng": "tháng", "n¨m": "năm",
    "n÷": "nữ", "tr×nh": "trình", "chuyªn": "chuyên", "m«n": "môn",
    "c«ng": "công", "t¸c": "tác", "thÓ": "thể", "tØnh": "tỉnh",
    "ng¸ch": "ngách", "nghiÖp": "nghiệp", "chÝnh": "chính", "V¨n": "Văn",
}


def fix_tcvn3_text(text: str) -> str:
    if not text:
        return text or ""
    for old, new in TCVN3_MAP.items():
        text = text.replace(old, new)
    return text


def extract_text_from_docx(source) -> str:
    """Đọc đoạn văn và bảng trong DOCX; nguồn có thể là bytes hoặc file object."""
    if isinstance(source, bytes):
        source = io.BytesIO(source)
    doc = Document(source)
    parts = []
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if text:
            parts.append(fix_tcvn3_text(text))
    for table in doc.tables:
        for row in table.rows:
            cells = [fix_tcvn3_text(cell.text.strip()) for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _extract_pdf_page(page) -> str:
    text = page.get_text("text")
    if len(text.strip()) >= 10:
        return text
    lines = []
    rawdict = page.get_text("rawdict")
    for block in rawdict.get("blocks", []):
        for line in block.get("lines", []):
            chars = [
                char.get("c", "")
                for span in line.get("spans", [])
                for char in span.get("chars", [])
            ]
            lines.append("".join(chars))
    return "\n".join(lines)


@lru_cache(maxsize=12)
def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    """Đọc toàn bộ PDF và báo rõ khi file là ảnh scan chưa OCR."""
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        text = "\n".join(_extract_pdf_page(page) for page in doc).strip()
    text = fix_tcvn3_text(text)
    if len(text) < 50:
        raise ScannedPdfError("File PDF là bản scan và chưa có lớp văn bản.")
    return text


@lru_cache(maxsize=12)
def _cached_docx(file_bytes: bytes) -> str:
    return extract_text_from_docx(file_bytes)


def extract_profile_document(file_bytes: bytes, filename: str) -> str:
    """Trích xuất văn bản từ DOCX, XLSX, PDF hoặc TXT."""
    extension = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if extension == "pdf":
        return extract_text_from_pdf_bytes(file_bytes)
    if extension == "docx":
        return _cached_docx(file_bytes)
    if extension in ("xlsx", "xls"):
        import pandas as pd

        workbook = pd.ExcelFile(io.BytesIO(file_bytes))
        parts = []
        for sheet in workbook.sheet_names:
            frame = pd.read_excel(workbook, sheet_name=sheet, dtype=str).fillna("")
            parts.extend((f"=== Sheet: {sheet} ===", frame.to_string(index=False)))
        return "\n".join(parts)
    if extension in ("txt", "csv", "json"):
        return file_bytes.decode("utf-8", errors="replace")
    raise ValueError("Chỉ hỗ trợ file PDF, DOCX, XLSX, XLS, TXT, CSV hoặc JSON.")


def smart_truncate(text: str, max_chars: int = MAX_CHARS) -> str:
    """Cắt bớt phần giữa nhưng giữ cả đầu và cuối tài liệu."""
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    omitted = len(text) - (half * 2)
    return f"{text[:half]}\n\n... [đã rút gọn {omitted:,} ký tự] ...\n\n{text[-half:]}"


def extract_document_title(docx_bytes: bytes) -> str | None:
    """Lấy dòng tiêu đề hợp lý đầu tiên của biểu mẫu DOCX."""
    try:
        doc = Document(io.BytesIO(docx_bytes))
    except Exception:
        return None
    for paragraph in doc.paragraphs[:20]:
        text = fix_tcvn3_text(paragraph.text.strip())
        if text and len(text) <= 160:
            return text
    return None


def strip_personal_content(docx_bytes: bytes, fields: list[str]) -> bytes:
    """Thay giá trị sau nhãn trường bằng dấu chấm để tạo biểu mẫu dùng chung."""
    doc = Document(io.BytesIO(docx_bytes))

    def clean_paragraph(paragraph):
        for field in fields:
            match = re.match(rf"^(\s*{re.escape(field)}\s*[:：]\s*)(.*)$", paragraph.text)
            if match:
                value = match.group(1) + "...................."
                if paragraph.runs:
                    paragraph.runs[0].text = value
                    for run in paragraph.runs[1:]:
                        run.text = ""
                else:
                    paragraph.text = value
                return

    for paragraph in doc.paragraphs:
        clean_paragraph(paragraph)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    clean_paragraph(paragraph)
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()