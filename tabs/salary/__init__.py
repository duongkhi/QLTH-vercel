"""Các hàm lương dùng chung; giao diện được viết bằng JavaScript."""

from salary_service import (
    build_notice,
    latest_change,
    load_salary_data,
    salary_summary_rows,
    save_salary_data,
)

__all__ = [
    "build_notice",
    "latest_change",
    "load_salary_data",
    "salary_summary_rows",
    "save_salary_data",
]