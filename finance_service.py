import io
import time
import re as _re
from datetime import datetime
import pandas as pd

from storage import load_json_from_db, save_json_to_db, load_user_profile

from security import detect_name_from_data, _strip_diacritics


_TITLE_PREFIX_PATTERN = _re.compile(
    r"^\s*(PGS\.?\s*TS\.?|TS\.?|ThS\.?|Th\.?\s*s\.?|KS\.?|"
    r"Thạc\s*sĩ|Tiến\s*sĩ|Phó\s*Giáo\s*sư|Giáo\s*sư|Cử\s*nhân)\s*",
    _re.IGNORECASE,
)
KEY_PROJECTS = "finance_projects"
KEY_DISBURSEMENTS = "finance_disbursements"
KEY_TRANSACTIONS = "finance_transactions"

_FILE_NAME_KEYWORDS = ("đề tài", "iop", "de tai")

EDITABLE_FIELDS = {
    "name", "pi", "group", "task_type", "unit", "duration",
    "total_budget", "allocated_budget", "actual_budget",
    "budget_file_name", "budget_file_b64",
}


# =============================================================
# CRUD CƠ BẢN
# =============================================================
def load_finance_data():
    projects = load_json_from_db(KEY_PROJECTS) or {}
    disbursements = load_json_from_db(KEY_DISBURSEMENTS) or {}
    transactions = load_json_from_db(KEY_TRANSACTIONS) or []
    return projects, disbursements, transactions


def save_finance_data(projects=None, disbursements=None, transactions=None) -> bool:
    """Lưu các phần được yêu cầu và trả về False nếu bất kỳ phần nào lỗi."""
    results = []
    if projects is not None:
        results.append(save_json_to_db(KEY_PROJECTS, projects))
    if disbursements is not None:
        results.append(save_json_to_db(KEY_DISBURSEMENTS, disbursements))
    if transactions is not None:
        results.append(save_json_to_db(KEY_TRANSACTIONS, transactions))
    return all(results)


def format_currency(amount):
    if not amount:
        return "0 đ"
    return f"{amount:,.0f} đ".replace(",", ".")


def get_project_metrics(pid, project, disb):
    total_budget = project.get("total_budget", 0)
    actual_budget = project.get("actual_budget", 0)
    cum_dict = disb.get("cumulative", {})
    current_cum = max(cum_dict.values()) if cum_dict else disb.get("settled_before_2025", 0)
    rate = (current_cum / actual_budget * 100) if actual_budget > 0 else 0
    return {
        "total_budget": total_budget,
        "actual_budget": actual_budget,
        "current_cum": current_cum,
        "rate": rate,
    }


# =============================================================
# PARSE HELPERS (dùng khi import Excel)
# =============================================================
def _parse_currency(val):
    if pd.isna(val):
        return 0
    if isinstance(val, (int, float)):
        try:
            return int(val)
        except Exception:
            return 0
    s = str(val).replace(",", "").replace(".", "").replace(" ", "").strip()
    if not s or s.startswith("=") or s.lower() == "nan":
        return 0
    try:
        return int(float(s))
    except Exception:
        return 0


def _format_date(val):
    if pd.isna(val):
        return ""
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return ""
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(s, fmt).strftime("%d/%m/%Y")
            except Exception:
                pass
        return s
    try:
        return val.strftime("%d/%m/%Y")
    except Exception:
        return str(val).strip()


def _find_col(df, *kws):
    for col in df.columns:
        c = str(col).lower()
        for kw in kws:
            if kw.lower() in c:
                return col
    return None


def _read_sheet(xls, sheet_name):
    for h in range(0, 6):
        try:
            df = pd.read_excel(xls, sheet_name=sheet_name, header=h)
            df.columns = [str(c).replace("\n", " ").strip() for c in df.columns]
            if len(df) > 0 and len(df.columns) > 3:
                return df
        except Exception:
            continue
    return None


# =============================================================
# IMPORT EXCEL (GHI ĐÈ)
# =============================================================
def _normalize_project_id(value) -> str:
    """Chuẩn hóa mã để liên kết hai sheet, không phân biệt hoa/thường."""
    if pd.isna(value):
        return ""
    return str(value).strip().casefold()


def validate_and_import_excel(file_bytes, filename):
    name_lower = (filename or "").strip().lower()
    if not any(kw in name_lower for kw in _FILE_NAME_KEYWORDS):
        return False, "Tên file không đúng! Yêu cầu: file Excel có tên chứa 'đề tài' hoặc 'iop' (ví dụ: 'Danh sách đề tài đang thực hiện IOP.xlsx')."

    try:
        xls = pd.ExcelFile(io.BytesIO(file_bytes))
    except Exception as e:
        return False, f"Không đọc được file Excel: {e}"

    if "Danh muc de tai" not in xls.sheet_names:
        return False, "Thiếu sheet 'Danh muc de tai'."
    if "Giai ngan 2026" not in xls.sheet_names:
        return False, "Thiếu sheet 'Giai ngan 2026'."

    try:
        df_dm = _read_sheet(xls, "Danh muc de tai")
        df_gn = _read_sheet(xls, "Giai ngan 2026")
        if df_dm is None:
            return False, "Không đọc được sheet 'Danh muc de tai'."
        if df_gn is None:
            return False, "Không đọc được sheet 'Giai ngan 2026'."

        col_pid = _find_col(df_dm, "ma de tai")
        if not col_pid:
            return False, "Sheet 'Danh muc de tai' không có cột 'Ma de tai'."

        c_name   = _find_col(df_dm, "ten de tai")
        c_pi     = _find_col(df_dm, "chu nhiem")
        c_group  = _find_col(df_dm, "nhom")
        c_task   = _find_col(df_dm, "loai nhiem vu")
        c_unit   = _find_col(df_dm, "don vi")
        c_dur    = _find_col(df_dm, "thoi gian")
        c_total  = _find_col(df_dm, "tong kinh phi de tai")
        c_alloc  = _find_col(df_dm, "giao du toan")
        c_actual = _find_col(df_dm, "su dung thuc te")
        col_pid_gn = _find_col(df_gn, "ma de tai")
        if not col_pid_gn:
            return False, "Sheet 'Giai ngan 2026' không có cột 'Ma de tai' để liên kết dữ liệu."

        gn_by_pid = {}
        for _, gn_row in df_gn.iterrows():
            norm_pid = _normalize_project_id(gn_row.get(col_pid_gn))
            if not norm_pid:
                return False, "Sheet 'Giai ngan 2026' có dòng thiếu mã đề tài."
            if norm_pid in gn_by_pid:
                return False, f"Sheet 'Giai ngan 2026' có mã đề tài trùng: {gn_row.get(col_pid_gn)}"
            gn_by_pid[norm_pid] = gn_row

        cum_cols = {}
        for m in range(1, 13):
            cum_cols[m] = _find_col(
                df_gn,
                f"luy ke kinh phi giai ngan den het thang {m} ",
                f"luy ke kinh phi giai ngan den het thang {m}",
            )

        c_before  = _find_col(df_gn, "kinh phi da giai ngan den het thang 12/2025")
        c_saving  = _find_col(df_gn, "kinh phi tiet kiem nam 2026")
        c_settled = _find_col(df_gn, "kinh phi quyet toan tu thang 1/2026")
        c_date    = _find_col(df_gn, "ngay cap nhat quyet toan")

        projects = {}
        disbursements = {}
        seen_norm_pids = set()

        for _, row in df_dm.iterrows():
            pid_raw = row.get(col_pid)
            if pd.isna(pid_raw):
                return False, "Sheet 'Danh muc de tai' có dòng thiếu mã đề tài."
            pid = str(pid_raw).strip()
            norm_pid = _normalize_project_id(pid)
            if not norm_pid or pid.startswith("="):
                return False, "Sheet 'Danh muc de tai' có mã đề tài không hợp lệ."
            if norm_pid in seen_norm_pids:
                return False, f"Sheet 'Danh muc de tai' có mã đề tài trùng: {pid}"
            seen_norm_pids.add(norm_pid)

            row_gn = gn_by_pid.get(norm_pid)
            if row_gn is None:
                return False, f"Thiếu dữ liệu giải ngân cho đề tài: {pid}"

            projects[pid] = {
                "id": pid,
                "group": str(row.get(c_group, "") or "").strip() if c_group else "",
                "task_type": str(row.get(c_task, "") or "").strip() if c_task else "",
                "name": str(row.get(c_name, "") or "").strip() if c_name else "",
                "pi": str(row.get(c_pi, "") or "").strip() if c_pi else "",
                "unit": str(row.get(c_unit, "") or "").strip() if c_unit else "Viện Vật lý",
                "duration": str(row.get(c_dur, "") or "").strip() if c_dur else "",
                "total_budget": _parse_currency(row.get(c_total)) if c_total else 0,
                "allocated_budget": _parse_currency(row.get(c_alloc)) if c_alloc else 0,
                "actual_budget": _parse_currency(row.get(c_actual)) if c_actual else 0,
            }

            cumulative = {}
            for m in range(1, 13):
                col = cum_cols.get(m)
                if col:
                    cumulative[str(m)] = _parse_currency(row_gn.get(col))

            disbursements[pid] = {
                "settled_before_2025": _parse_currency(row_gn.get(c_before)) if c_before else 0,
                "saving_2026": _parse_currency(row_gn.get(c_saving)) if c_saving else 0,
                "cumulative": cumulative,
                "settled_2026": _parse_currency(row_gn.get(c_settled)) if c_settled else 0,
                "last_settlement_date": _format_date(row_gn.get(c_date)) if c_date else "",
            }

        if not projects:
            return False, "Không tìm thấy đề tài nào trong file Excel."
        unknown_pids = sorted(set(gn_by_pid) - seen_norm_pids)
        if unknown_pids:
            return False, f"Sheet giải ngân có mã không tồn tại trong danh mục: {', '.join(unknown_pids)}"

        if not save_finance_data(projects=projects, disbursements=disbursements):
            return False, "Không thể lưu đủ dữ liệu đề tài/giải ngân. Vui lòng thử lại."
        return True, f"✅ Đã ghi đè thành công {len(projects)} đề tài!"

    except Exception as e:
        return False, f"Lỗi xử lý file: {e}"


# =============================================================
# CRUD ĐỀ TÀI
# =============================================================
def add_single_project(pid, name, pi, group, budget,
                       unit="Viện Vật lý", duration="", task_type="",
                       allocated_budget=0, actual_budget=0,
                       budget_file_name="", budget_file_b64=""):
    projects, disbs, _ = load_finance_data()
    if pid in projects:
        return False, "Mã đề tài đã tồn tại."
    projects[pid] = {
        "id": pid, "name": name, "pi": pi, "group": group,
        "unit": unit, "duration": duration, "task_type": task_type,
        "total_budget": budget, "allocated_budget": allocated_budget,
        "actual_budget": actual_budget,
        "budget_file_name": budget_file_name,
        "budget_file_b64": budget_file_b64,
    }
    disbs[pid] = {
        "settled_before_2025": 0, "saving_2026": 0,
        "cumulative": {}, "settled_2026": 0, "last_settlement_date": "",
    }
    if not save_finance_data(projects=projects, disbursements=disbs):
        return False, "Không thể lưu đề tài mới. Vui lòng thử lại."
    return True, "Đã thêm đề tài."


def delete_single_project(pid):
    projects, disbs, _ = load_finance_data()
    if pid in projects:
        del projects[pid]
        if pid in disbs:
            del disbs[pid]
        return save_finance_data(projects=projects, disbursements=disbs)
    return False


def update_single_project(pid, patch: dict):
    """
    Cập nhật 1 đề tài với dict patch.
    Chỉ các field trong EDITABLE_FIELDS được áp dụng.
    Trả về (ok, msg).
    """
    projects, disbs, _ = load_finance_data()
    if pid not in projects:
        return False, "Không tìm thấy đề tài."

    changed = False
    for k in EDITABLE_FIELDS:
        if k not in patch:
            continue
        v = patch[k]
        if k in ("total_budget", "allocated_budget", "actual_budget"):
            try:
                v = int(v) if v not in (None, "") else 0
            except Exception:
                v = 0
        else:
            v = str(v or "").strip()

        if projects[pid].get(k) != v:
            projects[pid][k] = v
            changed = True

    if changed:
        if not save_finance_data(projects=projects, disbursements=disbs):
            return False, "Không thể lưu thay đổi đề tài. Vui lòng thử lại."
        return True, "✅ Đã cập nhật đề tài."
    return True, "ℹ️ Không có thay đổi nào."


# =============================================================
# CRUD CHỨNG TỪ
# =============================================================
def add_transaction(tx_data):
    _, _, transactions = load_finance_data()
    tx_data["id"] = f"TX_{int(time.time())}"
    transactions.append(tx_data)
    if not save_finance_data(transactions=transactions):
        return False, "Không thể lưu chứng từ. Vui lòng thử lại."
    return True, "Đã lưu chứng từ."


def delete_transaction(tx_id):
    _, _, transactions = load_finance_data()
    new_txs = [tx for tx in transactions if tx["id"] != tx_id]
    return save_finance_data(transactions=new_txs)


def get_transactions_by_project(project_id):
    _, _, transactions = load_finance_data()
    if not project_id:
        return transactions
    return [tx for tx in transactions if tx["project_id"] == project_id]


def _normalize_person_name(s: str) -> str:
    """
    Chuẩn hóa tên người để so khớp:
    - Cắt phần sau dấu phẩy đầu tiên ("TS. A, Viện B, Quỹ C" → "TS. A")
    - Bỏ học hàm đầu chuỗi (TS., PGS.TS., ThS., Th.s, KS., ...)
    - Bỏ dấu tiếng Việt
    - Gộp khoảng trắng, bỏ toàn bộ space để an toàn
    """
    if not s:
        return ""
    s = str(s).strip()
    s = s.split(",")[0]
    s = _TITLE_PREFIX_PATTERN.sub("", s)
    s = _strip_diacritics(s).lower()
    s = " ".join(s.split())
    return s.replace(" ", "")


def get_visible_project_ids(ctx, projects: dict):
    """
    Trả về:
      - None  → user là admin/manager, được xem TẤT CẢ
      - list  → user thường, chỉ xem các mã đề tài mình chủ nhiệm
    """
    role = getattr(ctx, "role", "user")
    if role in ("admin", "manager"):
        return None

    own = getattr(ctx, "own_profile", None)
    if not own:
        return []

    profile = load_user_profile(own) or {}
    user_name = detect_name_from_data(profile) or own
    target = _normalize_person_name(user_name)
    if not target:
        return []

    visible = []
    for pid, p in projects.items():
        if _normalize_person_name(p.get("pi", "")) == target:
            visible.append(pid)
    return visible