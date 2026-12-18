# chat/router.py
# Phân loại ý định chat, chọn nhóm xử lý phù hợp
from config import CHAT_GROUPS


def classify_intent(user_input: str) -> str:
    """
    Phân loại ý định của câu hỏi người dùng thành một nhóm chat.

    Trả về một trong các key của CHAT_GROUPS:
      - general: chào hỏi, hỏi chung về hệ thống
      - profile: tra cứu hồ sơ cá nhân
      - salary: tra cứu lương, biến động lương
      - finance: tra cứu tài chính, đề tài, kinh phí
      - knowledge: tra cứu quy định nội bộ
      - file: xử lý file đính kèm (CV, PDF...)
    """
    text = user_input.lower()

    # Từ khóa xử lý file
    file_keywords = ["file", "đính kèm", "cv", "pdf", "tải lên", "upload", "trích xuất"]
    if any(k in text for k in file_keywords):
        return "file"

    # Từ khóa lương
    salary_keywords = ["lương", "biến động lương", "thông báo lương", "mẫu 20", "bảng lương"]
    if any(k in text for k in salary_keywords):
        return "salary"

    # Từ khóa tài chính
    finance_keywords = ["tài chính", "đề tài", "kinh phí", "giải ngân", "chứng từ", "dự án"]
    if any(k in text for k in finance_keywords):
        return "finance"

    # Từ khóa hồ sơ
    profile_keywords = ["hồ sơ", "cán bộ", "công bố", "bài báo", "sơ yếu lý lịch"]
    if any(k in text for k in profile_keywords):
        return "profile"

    # Từ khóa tri thức
    knowledge_keywords = ["quy chế", "thông tư", "định mức", "văn bản", "quy định"]
    if any(k in text for k in knowledge_keywords):
        return "knowledge"

    # Mặc định: trả lời chung
    return "general"


def get_group_label(group_key: str) -> str:
    """Trả về nhãn hiển thị của nhóm chat."""
    group = CHAT_GROUPS.get(group_key, {})
    return group.get("label", group_key)