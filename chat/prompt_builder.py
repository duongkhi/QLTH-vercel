# chat/prompt_builder.py
# Xây dựng prompt cho từng nhóm chat gửi lên AI

from config import CHAT_GROUPS


def build_prompt(group_key: str, user_input: str, context: dict | None = None) -> str:
    """
    Xây dựng prompt phù hợp với nhóm chat đã chọn.

    - group_key: tên nhóm (general, profile, salary, finance, knowledge, file)
    - user_input: câu hỏi của người dùng
    - context: thêm thông tin ngữ cảnh (username, role, data tra cứu...)
    """
    group = CHAT_GROUPS.get(group_key, CHAT_GROUPS["general"])
    label = group.get("label", group_key)

    ctx = context or {}
    username = ctx.get("username", "")
    role = ctx.get("role", "")

    base_instruction = (
        f"Bạn là trợ lý AI của hệ thống, chuyên về nhóm: {label}.\n"
        f"Người dùng: {username} (vai trò: {role}).\n"
        f"Câu hỏi: {user_input}\n\n"
    )

    if group_key == "file":
        instruction = (
            "Hướng dẫn: Đây là yêu cầu xử lý file đính kèm. "
            "Nếu có file CV/PDF, hãy trích xuất thông tin chi tiết thành JSON và đề xuất cập nhật hồ sơ.\n"
        )
    elif group_key == "salary":
        instruction = (
            "Hướng dẫn: Đây là yêu cầu về lương. Chỉ được tra cứu dữ liệu lương của chính người dùng "
            "trừ khi người dùng có quyền Quản lý hoặc Quản trị.\n"
        )
    elif group_key == "finance":
        instruction = (
            "Hướng dẫn: Đây là yêu cầu về tài chính. Chỉ được tra cứu khi người dùng có quyền Quản lý hoặc Quản trị.\n"
        )
    elif group_key == "profile":
        instruction = (
            "Hướng dẫn: Đây là yêu cầu về hồ sơ cá nhân. Chỉ được xem hồ sơ của chính người dùng "
            "trừ khi người dùng có quyền Quản trị.\n"
        )
    elif group_key == "knowledge":
        instruction = (
            "Hướng dẫn: Đây là yêu cầu tra cứu tri thức nội bộ. Hãy trích xuất từ văn bản quy chế đã lưu.\n"
        )
    else:
        instruction = (
            "Hướng dẫn: Trả lời thân thiện, ngắn gọn, bằng tiếng Việt.\n"
        )

    return base_instruction + instruction + "\nTrả lời:"