# config.py
import os
from dataclasses import dataclass, field
try:
    from google.genai import types
    _GEN_AI_TYPES_AVAILABLE = True
except Exception:
    types = None
    _GEN_AI_TYPES_AVAILABLE = False

MAX_CHARS = 25000
MAX_RETRIES = 2

MODELS_TO_TRY = [
    {"name": "gemini-2.0-flash-exp", "thinking": types.ThinkingLevel.LOW if _GEN_AI_TYPES_AVAILABLE else None},
    {"name": "gemini-1.5-flash", "thinking": types.ThinkingLevel.MINIMAL if _GEN_AI_TYPES_AVAILABLE else None},
    {"name": "gemini-1.5-flash-8b", "thinking": types.ThinkingLevel.MINIMAL if _GEN_AI_TYPES_AVAILABLE else None},
]
CHAT_MODELS_TO_TRY = ["gemini-2.0-flash-exp", "gemini-1.5-flash", "gemini-1.5-flash-8b"]

FORM_TEMPLATE_PREFIX = "_form_template_"
FORM_TEMPLATE_INDEX = "_form_template_index"
META_KEYS = {"auth_config", "name_mapping", FORM_TEMPLATE_INDEX, "ai_settings", "hermes_skills_registry", "journal_quality_catalog", "publications_index"}

# Các tiền tố key hệ thống trên Supabase (không phải hồ sơ cá nhân)
SYSTEM_KEY_PREFIXES = (
    "_",
    FORM_TEMPLATE_PREFIX,
    "chat_history_",
    "finance_",
    "kb_",
    "salary_",
    "skill_tree_",
    "journal_quality_catalog_",
)
SYSTEM_EXACT_KEYS = META_KEYS | {
    "admin_rules",
    "other_rules",
    "finance_rules",
    "finance_projects",
    "finance_disbursements",
    "finance_transactions",
    "journal_quality_catalog_Scimago_2025_index",
    "smtp_config",
    "notifications",
    "form_templates",
    "catalog_display_names",
    "uploaded_catalog_files",
}

# Danh sách công cụ nghiệp vụ có thể cấp quyền cho User / Manager
# PHẢI đồng bộ với các nút trong ui/sidebar.py (admin_buttons) và routing trong main.py
SYSTEM_TOOLS = {
    "workspace": "💰 Quản lý tài chính",
    "salary": "💰 Quản trị lương",
    "journal_admin": "📦 Sản phẩm khoa học",
    "data_management": "🗄️ Quản lý dữ liệu",
    "skill_admin": "🛠️ Quản trị Skill",
    "user_admin": "🛡️ Quản trị người dùng",
    "knowledge": "📚 Tra cứu Tri thức / Văn bản (Acknowledge)",
    "form_batch": "📝 Quản lý Thư viện Biểu mẫu",
}

DEFAULTS = {
    "logged_in": False,
    "username": "",
    "last_username": "",
    "chat_history": [],
    "finance_chat": [],
    "show_change_pw": False,
    "show_manage_users": False,
    "dark_mode": False,
    "auth_mode": "login",
    "pending_toast": None,
    "pw_change_success": False,
    "upload_stage": None,
    "upload_extracted": None,
    "upload_detected_name": None,
    "upload_detected_dob": None,
    # --- Trạng thái điều hướng Version 2 ---
    "view_mode": "institute_home",   # institute_home | public_profile | settings | workspace | user_admin
    "viewing_profile": "",           # Profile key đang xem ở chế độ Public (VD: VuDuong)
    "show_login_panel": False,       # Bật/tắt khung đăng nhập trên sidebar
}

# ============================================================
# DON VI CONG TAC - Thong nhat cho toan he thong
# don_vi_cong_tac (vien + tong): cung cho tat ca user, luu o 1 bien duoi day
# don_vi_phong: list cứng, khac nhau giua cac user, dung de selectbox/hien thi
# Khi can autofill van ban: ghep 2 gia tri vao sau (vi don vi + phong)
# ============================================================
DON_VI_CONG_TAC_VIEN = "Viện Vật lý"
DON_VI_CONG_TAC_TONG = "Viện Hàn lâm KH&CN Việt Nam"

DON_VI_PHONG_DANH_SACH = [
    "Trung tâm Vật lý Hạt nhân",
    "Trung tâm Vật lý kỹ thuật",
    "Trung tâm Vật lý lý thuyết",
    "Trung tâm Vật lý tính toán",
    "Trung tâm Điện tử lượng tử",
    "Phòng tự động hóa",
    "Trung tâm Vật lý ứng dụng và Thiết bị khoa học",
    "Phòng quản lý tổng hợp",
]


@dataclass
class UserContext:
    username: str
    record: dict
    role: str
    own_profile: str | None
    allowed_profiles: list = field(default_factory=list)
    allowed_tools: list = field(default_factory=list)
    is_power: bool = False


def init_session_state():
    """Placeholder for Streamlit session state initialization."""
    pass


# ============================================================
# PHÂN QUYỀN TRANG: role -> danh sách trang được xem
# ============================================================
PAGE_PERMISSIONS = {
    "admin": [
        "profile", "salary", "finance",
        "user_admin", "workspace", "journal_admin", "data_management",
        "settings",
    ],
    "manager": [
        "profile", "settings", "journal_admin",
    ],
    "ke_toan": [
        "salary",
    ],
    "user": [
        "profile", "settings",
    ],
    "guest": [
        "institute_home", "profile",
    ],
}

# Trang mặc định theo role (khi đăng nhập xong)
DEFAULT_PAGE_BY_ROLE = {
    "admin": "profile",
    "manager": "profile",
    "ke_toan": "salary",
    "user": "profile",
    "guest": "institute_home",
}

# ============================================================
# NHÓM CHAT: LLM phân loại ý định rồi chọn nhóm xử lý
# ============================================================
CHAT_GROUPS = {
    "general": {
        "label": "Trả lời chung",
        "description": "Chào hỏi, hỏi về hệ thống, không cần tra cứu dữ liệu cá nhân.",
    },
    "profile": {
        "label": "Hồ sơ cá nhân",
        "description": "Tra cứu thông tin một cán bộ, hồ sơ khoa học.",
    },
    "salary": {
        "label": "Lương",
        "description": "Tra cứu lương, biến động lương, thông báo lương.",
    },
    "finance": {
        "label": "Tài chính",
        "description": "Tra cứu đề tài, kinh phí, sổ chứng từ.",
    },
    "knowledge": {
        "label": "Tri thức nội bộ",
        "description": "Tra cứu quy chế, thông tư, định mức chi tiêu.",
    },
    "file": {
        "label": "Xử lý file",
        "description": "Đính kèm CV/PDF, trích xuất thông tin, cập nhật hồ sơ.",
    },
}

# ============================================================
# NHÓM SKILL: phân theo nhóm nghiệp vụ
# ============================================================
SKILL_GROUPS = {
    "accounting": {
        "label": "Kế toán",
        "description": "Tổng hợp chi phí, xuất báo cáo kế toán, đối soát.",
    },
    "salary": {
        "label": "Lương",
        "description": "Tạo bảng lương M20, biến động lương, tính thuế BHXH.",
    },
    "insurance": {
        "label": "Bảo hiểm",
        "description": "Tính BHXH, BHYT, BHTN, quyết toán bảo hiểm.",
    },
    "document": {
        "label": "Hoàn thành văn bản",
        "description": "Điền mẫu biểu mẫu, soạn thảo đơn đề nghị, bản khai.",
    },
}