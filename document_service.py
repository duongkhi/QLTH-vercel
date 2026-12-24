"""Phân tích tài liệu bằng Gemini cho API local."""

from __future__ import annotations

from ai_client import generate_gemini_text_real, generate_gemini_with_file_real
from docx_utils import ScannedPdfError, extract_profile_document, smart_truncate
from ui.upload_common import _parse_json_from_ai

MAX_DOCUMENT_SIZE = 20 * 1024 * 1024
MIME_BY_EXTENSION = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
}


def _document_schema(document_type: str) -> str:
    if document_type == "salary_notice":
        return """{
  "ho_va_ten": "", "thang": 0, "nam": 0, "ngay_hieu_luc": "DD/MM/YYYY",
  "quyet_dinh_so": "", "bac_luong": "", "he_so_luong": "", "luong_co_ban": "",
  "pc_ld": "", "tien_luong": "", "phu_cap": "", "tong_cong": "",
  "ly_do_bien_dong": "", "ghi_chu": "", "don_vi_cong_tac_phong": ""
}"""
    if document_type == "degree":
        return """{
  "loai_van_bang": "", "ten_van_bang": "", "tac_gia_chinh": "", "dong_tac_gia": "",
  "chu_bang": "", "so_don": "", "ngay_nop_don": "DD/MM/YYYY", "so_bang": "",
  "so_quyet_dinh": "", "ngay_quyet_dinh": "DD/MM/YYYY", "ghi_chu": ""
}"""
    if document_type == "contract":
        return """{
  "ma_de_tai": "", "ten_de_tai": "", "chu_nhiem": "", "don_vi_chu_tri": "", "thoi_gian": ""
}"""
    if document_type == "form":
        return """{"ten_bieu_mau": "", "mo_ta": "", "cac_truong_can_dien": []}"""
    return """{
  "ho_va_ten": "", "hoc_ham": "", "hoc_vi": "", "chuc_vu": "",
  "don_vi_cong_tac": "", "don_vi_cong_tac_con": "", "ngay_sinh": "DD/MM/YYYY",
  "email": "", "so_dien_thoai": "", "huong_nghien_cuu": "", "linh_vuc": [],
  "bai_bao_cong_bo": [
    {"ten_cong_trinh": "", "nam_cong_bo": "", "noi_cong_bo": "", "loai_cong_trinh": "",
     "phan_loai": "", "vai_tro": "", "tac_gia_dau": false, "tac_gia_lien_he": false,
     "dong_tac_gia": true, "doi": "", "issn": ""}
  ],
  "de_tai": [{"ten_de_tai": "", "ma_so": "", "vai_tro": "", "thoi_gian": "", "trang_thai": ""}],
  "van_bang_shtt": [], "san_pham_khoa_hoc": [], "giai_thuong": []
}"""


def process_document(file_bytes: bytes, filename: str, document_type: str = "cv") -> dict:
    """Trích xuất dữ liệu có cấu trúc; PDF scan được gửi trực tiếp cho Gemini Vision."""
    if not file_bytes:
        raise ValueError("File tải lên đang rỗng.")
    if len(file_bytes) > MAX_DOCUMENT_SIZE:
        raise ValueError("File vượt quá giới hạn 20 MB.")
    extension = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if extension not in {"pdf", "docx", "xlsx", "xls", "txt", "csv", "json", "png", "jpg", "jpeg"}:
        raise ValueError("Định dạng file chưa được hỗ trợ.")
    if document_type == "auto":
        document_type = "cv"

    raw_text = ""
    extraction_warning = ""
    if extension not in ("png", "jpg", "jpeg"):
        try:
            raw_text = extract_profile_document(file_bytes, filename)
        except ScannedPdfError:
            extraction_warning = "PDF là bản scan; hệ thống đang dùng Gemini Vision để đọc ảnh."
        except Exception as exc:
            raise ValueError(f"Không đọc được nội dung file: {exc}") from exc

    schema = _document_schema(document_type)
    prompt = f"""Bạn là trợ lý trích xuất tài liệu hành chính và khoa học Việt Nam.
Phân tích tài liệu '{filename}' và trả về CHỈ MỘT đối tượng JSON hợp lệ, không markdown.
Cấu trúc bắt buộc:
{{
  "document_type": "{document_type}",
  "confidence": 0.0,
  "extracted_data": {schema}
}}
Chỉ điền thông tin có trong tài liệu, không suy đoán. Trường thiếu để chuỗi rỗng, mảng rỗng hoặc false.
Vai trò bài báo phải chuẩn hóa thành tac_gia_dau/tac_gia_lien_he/dong_tac_gia khi phù hợp."""
    if raw_text:
        prompt += f'\n\nNội dung tài liệu:\n"""\n{smart_truncate(raw_text, 18000)}\n"""'
        response_text, model_name = generate_gemini_text_real(prompt)
    else:
        mime_type = MIME_BY_EXTENSION.get(extension, "application/octet-stream")
        response_text, model_name = generate_gemini_with_file_real(prompt, file_bytes, mime_type)
    if not response_text:
        raise RuntimeError("AI chưa phản hồi. Hãy kiểm tra GEMINI_API_KEY hoặc thử lại sau.")
    parsed = _parse_json_from_ai(response_text)
    if not isinstance(parsed, dict):
        raise RuntimeError("AI trả về dữ liệu không đúng cấu trúc. Vui lòng thử lại.")
    extracted = parsed.get("extracted_data", parsed)
    if not isinstance(extracted, dict):
        raise RuntimeError("Không tìm thấy dữ liệu đã trích xuất trong phản hồi AI.")
    return {
        "document_type": parsed.get("document_type") or document_type,
        "confidence": parsed.get("confidence", 0.0),
        "extracted_data": extracted,
        "raw_text_preview": smart_truncate(raw_text, 1200),
        "model": model_name,
        "warning": extraction_warning,
    }
