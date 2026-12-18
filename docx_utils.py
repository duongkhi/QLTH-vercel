# docx_utils.py
# Trích xuất văn bản từ file DOCX/XLSX/PDF và cắt gọn nội dung cho prompt AI.

import io
import re


def extract_profile_document(file_bytes: bytes, filename: str) -> str:
    """Trích xuất toàn bộ văn bản từ file docx/xlsx/pdf."""
    name = filename.lower()
    try:
        if name.endswith(".docx"):
            from docx import Document
            doc = Document(io.BytesIO(file_bytes))
            parts = []
            for p in doc.paragraphs:
                t = p.text.strip()
                if t:
                    parts.append(t)
            for tbl in doc.tables:
                for row in tbl.rows:
                    for cell in row.cells:
                        t = cell.text.strip()
                        if t:
                            parts.append(t)
            return "\n".join(parts)

        elif name.endswith((".xlsx", ".xls")):
            import pandas as pd
            xls = pd.ExcelFile(io.BytesIO(file_bytes))
            parts = []
            for sheet in xls.sheet_names:
                df = pd.read_excel(xls, sheet_name=sheet, dtype=str).fillna("")
                parts.append(f"=== Sheet: {sheet} ===")
                parts.append(df.to_string(index=False))
            return "\n".join(parts)

        elif name.endswith(".pdf"):
            import pymupdf
            with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
                return "\n".join(page.get_text() for page in doc)

    except Exception as e:
        return f"[Lỗi đọc file: {e}]"

    return ""


def smart_truncate(text: str, max_chars: int = 8000) -> str:
    """Cắt văn bản dài, ưu tiên giữ phần đầu và cuối."""
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    return text[:half] + "\n\n... [đã cắt bỏ phần giữa] ...\n\n" + text[-half:]