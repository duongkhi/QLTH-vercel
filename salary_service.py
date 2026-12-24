"""Nghiệp vụ lương dùng chung cho API local, không phụ thuộc giao diện."""

from __future__ import annotations

import copy
import io
import os
import re
import smtplib
import unicodedata
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from openpyxl import load_workbook

from security import _strip_diacritics
from supabase_adapter import load_json_from_db, save_json_to_db

SALARY_KEY = "salary_profiles"
HISTORY_FIELDS = ("lich_su_bien_dong_luong", "lich_su_thang")


def load_salary_data() -> dict:
    data = load_json_from_db(SALARY_KEY) or {}
    return data if isinstance(data, dict) else {}


def save_salary_data(data: dict) -> bool:
    return save_json_to_db(SALARY_KEY, data)


def _history(record: dict) -> list:
    for field in HISTORY_FIELDS:
        value = record.get(field)
        if isinstance(value, list):
            return value
    return []


def _set_history(record: dict, history: list) -> None:
    field = "lich_su_thang" if "lich_su_thang" in record and "lich_su_bien_dong_luong" not in record else "lich_su_bien_dong_luong"
    record[field] = history


def latest_change(record: dict) -> dict:
    def sort_key(item):
        try:
            return int(item.get("nam", 0) or 0), int(item.get("thang", 0) or 0)
        except (AttributeError, TypeError, ValueError):
            return 0, 0

    history = [item for item in _history(record) if isinstance(item, dict)]
    return max(history, key=sort_key) if history else {}


def salary_summary_rows(data: dict) -> list[dict]:
    rows = []
    for key, record in data.items():
        if not isinstance(record, dict):
            continue
        latest = latest_change(record)
        rows.append({
            "key": key,
            "ho_va_ten": record.get("ho_va_ten") or key,
            "email": record.get("email") or "",
            "don_vi": record.get("don_vi_cong_tac_phong") or record.get("don_vi_cong_tac") or "",
            "bac_luong": latest.get("bac_luong") or "",
            "he_so_luong": latest.get("he_so_luong") or latest.get("he_so") or "",
            "tien_luong": latest.get("tien_luong") or "",
            "tong_cong": latest.get("tong_cong") or latest.get("thuc_nhan") or "",
            "thang": latest.get("thang") or "",
            "nam": latest.get("nam") or "",
            "ly_do_bien_dong": latest.get("ly_do_bien_dong") or "",
            "nguon_luong": record.get("nguon_luong") or latest.get("loai") or "",
            "so_bien_dong": len(_history(record)),
        })
    return sorted(rows, key=lambda row: _strip_diacritics(str(row["ho_va_ten"])).lower())


def create_salary_record(data: dict, key: str, fullname: str, email: str = "", unit: str = "") -> tuple[bool, str]:
    key = key.strip()
    if not key or not fullname.strip():
        return False, "Cần nhập mã hồ sơ và họ tên."
    if key in data:
        return False, f"Hồ sơ lương '{key}' đã tồn tại."
    data[key] = {
        "ho_va_ten": fullname.strip(),
        "email": email.strip(),
        "don_vi_cong_tac_phong": unit.strip(),
        "cap_nhat_luc": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "lich_su_bien_dong_luong": [],
    }
    return True, "Đã tạo hồ sơ lương."


def update_salary_record(data: dict, key: str, patch: dict) -> tuple[bool, str]:
    if key not in data:
        return False, "Không tìm thấy hồ sơ lương."
    record = data[key]
    for field in ("ho_va_ten", "email", "don_vi_cong_tac_phong", "don_vi_cong_tac_vien", "don_vi_cong_tac_tong", "nguon_luong"):
        if field in patch:
            record[field] = patch[field]
    record["cap_nhat_luc"] = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    return True, "Đã cập nhật hồ sơ lương."


def delete_salary_record(data: dict, key: str) -> bool:
    return data.pop(key, None) is not None


def upsert_salary_history(data: dict, key: str, item: dict, index: int | None = None) -> tuple[bool, str, int]:
    if key not in data:
        return False, "Không tìm thấy hồ sơ lương.", -1
    if not str(item.get("ly_do_bien_dong") or item.get("ghi_chu") or "").strip():
        return False, "Cần nhập lý do biến động hoặc ghi chú.", -1
    cleaned = {field: value for field, value in item.items() if not field.startswith("_")}
    now = datetime.now()
    cleaned["nam"] = _to_int(cleaned.get("nam"), now.year)
    cleaned["thang"] = _to_int(cleaned.get("thang"), now.month)
    if not 1 <= cleaned["thang"] <= 12:
        return False, "Tháng phải từ 1 đến 12.", -1
    record = data[key]
    history = list(_history(record))
    if index is None:
        history.append(cleaned)
        index = len(history) - 1
    elif 0 <= index < len(history):
        history[index] = {**history[index], **cleaned}
    else:
        return False, "Vị trí biến động không hợp lệ.", -1
    history.sort(key=lambda row: (_to_int(row.get("nam"), 0), _to_int(row.get("thang"), 0)))
    _set_history(record, history)
    record["cap_nhat_luc"] = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    actual_index = history.index(cleaned) if cleaned in history else index
    return True, "Đã lưu biến động lương.", actual_index


def delete_salary_history(data: dict, key: str, index: int) -> bool:
    if key not in data:
        return False
    record = data[key]
    history = list(_history(record))
    if not 0 <= index < len(history):
        return False
    history.pop(index)
    _set_history(record, history)
    record["cap_nhat_luc"] = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    return True


def _to_int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def format_money(value) -> str:
    if value in (None, ""):
        return "—"
    try:
        return f"{float(value):,.0f} đ".replace(",", " ")
    except (TypeError, ValueError):
        return str(value)


def build_notice(record: dict, key: str, loai: str = "Khác") -> tuple[str, str]:
    latest = latest_change(record)
    name = record.get("ho_va_ten") or key
    month = latest.get("thang") or "—"
    year = latest.get("nam") or "—"
    subject = f"[Lương tháng {month}/{year}] Thông báo lương của {name}"
    lines = [
        f"THÔNG BÁO LƯƠNG THÁNG {month}/{year}",
        "",
        f"Kính gửi Ông/Bà: {name},",
        "",
        f"Loại hình lao động: {loai}",
        f"Bậc lương: {latest.get('bac_luong') or '—'}",
        f"Hệ số lương: {latest.get('he_so_luong') or latest.get('he_so') or '—'}",
        f"Hệ số phụ cấp lãnh đạo: {latest.get('pc_ld') or '—'}",
        f"Tiền lương: {format_money(latest.get('tien_luong'))}",
        f"Phụ cấp: {format_money(latest.get('phu_cap'))}",
        f"Tổng thực nhận: {format_money(latest.get('tong_cong') or latest.get('thuc_nhan'))}",
    ]
    if latest.get("ly_do_bien_dong"):
        lines.append(f"Lý do biến động: {latest['ly_do_bien_dong']}")
    if latest.get("ghi_chu"):
        lines.append(f"Ghi chú: {latest['ghi_chu']}")
    lines.extend([
        "",
        "Vui lòng liên hệ Phòng Kế toán nếu cần làm rõ số liệu.",
        "",
        "Trân trọng,",
        "Phòng Kế toán - Viện Vật lý",
    ])
    return subject, "\n".join(lines)


def smtp_status() -> dict:
    configured = all(os.environ.get(name, "").strip() for name in ("SMTP_SERVER", "SMTP_USER", "SMTP_PASSWORD"))
    return {"configured": configured, "server": os.environ.get("SMTP_SERVER", "") if configured else ""}


def send_salary_email(to_email: str, subject: str, body: str) -> tuple[bool, str]:
    server_name = os.environ.get("SMTP_SERVER", "").strip()
    username = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    if not (server_name and username and password):
        return False, "Chưa cấu hình SMTP; email chỉ được xem trước, chưa được gửi."
    port = _to_int(os.environ.get("SMTP_PORT"), 587)
    sender = os.environ.get("SMTP_FROM", username).strip() or username
    message = MIMEMultipart()
    message["From"] = sender
    message["To"] = to_email
    message["Subject"] = subject
    message.attach(MIMEText(body, "plain", "utf-8"))
    try:
        if port == 465:
            with smtplib.SMTP_SSL(server_name, port, timeout=30) as server:
                server.login(username, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(server_name, port, timeout=30) as server:
                if os.environ.get("SMTP_STARTTLS", "true").lower() != "false":
                    server.starttls()
                server.login(username, password)
                server.send_message(message)
        return True, "Đã gửi email."
    except Exception:
        return False, "Không gửi được email. Hãy kiểm tra cấu hình SMTP và thử lại."


def send_salary_notices(data: dict, recipient_keys: list[str], loai: str = "Khác") -> dict:
    results = []
    for key in dict.fromkeys(recipient_keys):
        record = data.get(key)
        if not isinstance(record, dict):
            results.append({"key": key, "ok": False, "message": "Không tìm thấy hồ sơ."})
            continue
        email = str(record.get("email") or "").strip()
        if not email:
            results.append({"key": key, "ok": False, "message": "Chưa có email."})
            continue
        subject, body = build_notice(record, key, loai)
        ok, message = send_salary_email(email, subject, body)
        results.append({"key": key, "email": email, "ok": ok, "message": message})
    return {
        "sent": sum(1 for item in results if item["ok"]),
        "failed": sum(1 for item in results if not item["ok"]),
        "results": results,
    }


def _norm_header(value) -> str:
    text = _strip_diacritics(str(value or "")).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _selected_sheet(name: str) -> bool:
    normalized = _norm_header(name)
    return any(token in normalized for token in ("luong bc kb", "khac", "vlqt", "thuong xuyen"))


def _sheet_source(name: str) -> str:
    normalized = _norm_header(name)
    if "luong bc kb" in normalized:
        return "Biên chế"
    if "vlqt" in normalized or "thuong xuyen" in normalized:
        return "Hợp đồng"
    return "Khác"


def _header_columns(worksheet) -> tuple[int, dict]:
    for row_index in range(1, min(12, worksheet.max_row) + 1):
        columns = {_norm_header(cell.value): cell.column for cell in worksheet[row_index] if cell.value}
        if any("ho va ten" in header or "ho ten" in header for header in columns):
            return row_index, columns
    return 0, {}


def _find_column(columns: dict, *candidates: str):
    for candidate in candidates:
        normalized = _norm_header(candidate)
        for header, index in columns.items():
            if header == normalized:
                return index
    for candidate in candidates:
        normalized = _norm_header(candidate)
        for header, index in columns.items():
            if normalized in header:
                return index
    return None


def _cell_value(worksheet, row: int, column: int | None):
    if not column:
        return ""
    value = worksheet.cell(row=row, column=column).value
    if value is None or (isinstance(value, str) and value.strip().startswith("=")):
        return ""
    return str(value).strip() if value is not None else ""


def _match_salary_key(data: dict, name: str, email: str) -> str | None:
    name_norm = _norm_header(name).replace(" ", "")
    email_norm = email.strip().casefold()
    name_matches = []
    for key, record in data.items():
        record_name = _norm_header(record.get("ho_va_ten", "")).replace(" ", "")
        if name_norm and record_name == name_norm:
            name_matches.append(key)
        if email_norm and str(record.get("email") or "").casefold() == email_norm:
            return key
    return name_matches[0] if len(name_matches) == 1 else None


def import_salary_excel(file_bytes: bytes, month: int, year: int, current_data: dict, apply: bool = False) -> tuple[dict, dict]:
    """Đọc bốn nhóm sheet lương, trả bản xem trước và dữ liệu đã thay đổi."""
    workbook = load_workbook(io.BytesIO(file_bytes), data_only=False)
    updated = copy.deepcopy(current_data)
    changes = []
    missing = []
    selected = [name for name in workbook.sheetnames if _selected_sheet(name)]
    if not selected:
        raise ValueError("Không tìm thấy sheet Luong BC-KB, VLQT, Khac hoặc Thuong xuyen.")

    for sheet_name in selected:
        worksheet = workbook[sheet_name]
        header_row, columns = _header_columns(worksheet)
        if not header_row:
            continue
        mapping = {
            "name": _find_column(columns, "Họ và tên", "Họ tên"),
            "email": _find_column(columns, "Email"),
            "he_so_luong": _find_column(columns, "Hệ số lương", "Hệ số"),
            "tien_luong": _find_column(columns, "Tiền lương"),
            "phu_cap": _find_column(columns, "Phụ cấp"),
            "pc_ld": _find_column(columns, "Hệ số phụ cấp LD", "PC LĐ", "Phụ cấp lãnh đạo"),
            "tong_cong": _find_column(columns, "Tổng cộng", "Tổng thực lĩnh", "Thực nhận"),
            "bac_luong": _find_column(columns, "Bậc lương", "Bậc"),
        }
        for row_index in range(header_row + 1, worksheet.max_row + 1):
            name = _cell_value(worksheet, row_index, mapping["name"])
            if not name or "tong cong" in _norm_header(name):
                continue
            email = _cell_value(worksheet, row_index, mapping["email"])
            key = _match_salary_key(updated, name, email)
            if not key:
                missing.append({"sheet": sheet_name, "row": row_index, "ho_va_ten": name, "email": email})
                continue
            new_values = {
                field: _cell_value(worksheet, row_index, column)
                for field, column in mapping.items()
                if field not in ("name", "email")
            }
            new_values = {field: value for field, value in new_values.items() if value != ""}
            if not new_values:
                continue
            record = updated[key]
            history = list(_history(record))
            target = next((item for item in history if _to_int(item.get("nam")) == year and _to_int(item.get("thang")) == month), None)
            old_values = target or latest_change(record)
            changed_fields = {}
            for field, value in new_values.items():
                old_value = str(old_values.get(field, "") or "").strip()
                if old_value != value:
                    changed_fields[field] = {"old": old_value, "new": value}
            if not changed_fields:
                continue
            changes.append({
                "key": key,
                "ho_va_ten": record.get("ho_va_ten") or name,
                "sheet": sheet_name,
                "row": row_index,
                "fields": changed_fields,
            })
            if target is None:
                target = {"nam": year, "thang": month, "ly_do_bien_dong": "Nạp từ Excel", "loai": _sheet_source(sheet_name)}
                history.append(target)
            target.update(new_values)
            target["nam"] = year
            target["thang"] = month
            target.setdefault("loai", _sheet_source(sheet_name))
            _set_history(record, history)
            record["cap_nhat_luc"] = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    result = {
        "month": month,
        "year": year,
        "sheets": selected,
        "change_count": len(changes),
        "missing_count": len(missing),
        "changes": changes,
        "missing": missing,
        "applied": apply,
    }
    return result, updated
