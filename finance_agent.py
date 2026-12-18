# finance_agent.py
# Công cụ tài chính cho AI Agent: tra cứu đề tài, sổ chứng từ, tra cứu tri thức

from finance_service import load_finance_data, get_visible_project_ids
from knowledge_service import search_knowledge_base as kb_search_knowledge_base


def query_finance_data_tool(field: str, operator: str, value: str,
                            action: str, allowed_projects: list | None) -> list | dict | int:
    """
    Tra cứu dữ liệu tài chính (đề tài/kinh phí).
    - field: tên cột (name, pi, group, unit, task_type, total_budget, ...)
    - operator: eq, like, gt, gte, lt, lte, all
    - value: giá trị so sánh
    - action: list | sum | count
    - allowed_projects: None = xem tất cả (admin/manager), list = danh sách PID được phép
    """
    projects, disbursements, _ = load_finance_data()

    # Lọc theo quyền
    if allowed_projects is not None:
        projects = {pid: p for pid, p in projects.items() if pid in allowed_projects}
        disbursements = {pid: d for pid, d in disbursements.items() if pid in allowed_projects}

    # Lọc dữ liệu
    filtered = []
    for pid, p in projects.items():
        if operator == "all":
            match = True
        else:
            field_val = str(p.get(field, ""))
            if operator == "eq":
                match = field_val.lower() == value.lower()
            elif operator == "like":
                match = value.lower() in field_val.lower()
            elif operator in ("gt", "gte", "lt", "lte"):
                try:
                    fv = float(field_val)
                    vv = float(value)
                    if operator == "gt":
                        match = fv > vv
                    elif operator == "gte":
                        match = fv >= vv
                    elif operator == "lt":
                        match = fv < vv
                    else:
                        match = fv <= vv
                except Exception:
                    match = False
            else:
                match = False

        if match:
            filtered.append(pid)

    if action == "count":
        return len(filtered)

    if action == "sum":
        total = 0
        for pid in filtered:
            p = projects[pid]
            total += float(p.get(field, 0) or 0)
        return total

    # action == "list"
    result = []
    for pid in filtered:
        p = projects[pid]
        d = disbursements.get(pid, {})
        result.append({
            "id": pid,
            "name": p.get("name", ""),
            "pi": p.get("pi", ""),
            "group": p.get("group", ""),
            "unit": p.get("unit", ""),
            "task_type": p.get("task_type", ""),
            "duration": p.get("duration", ""),
            "total_budget": p.get("total_budget", 0),
            "allocated_budget": p.get("allocated_budget", 0),
            "actual_budget": p.get("actual_budget", 0),
            "settled_before_2025": d.get("settled_before_2025", 0),
            "saving_2026": d.get("saving_2026", 0),
            "cumulative": d.get("cumulative", {}),
            "settled_2026": d.get("settled_2026", 0),
            "last_settlement_date": d.get("last_settlement_date", ""),
        })
    return result


def query_transactions_tool(project_id: str, action: str, allowed_projects: list | None) -> list | dict | int:
    """
    Tra cứu sổ chứng từ.
    - project_id: mã đề tài (để trống = tất cả)
    - action: list | sum | count
    - allowed_projects: None = xem tất cả, list = danh sách PID được phép
    """
    from storage import load_json_from_db

    transactions = load_json_from_db("finance_transactions") or []

    # Lọc theo quyền
    if allowed_projects is not None:
        transactions = [tx for tx in transactions if tx.get("project_id") in allowed_projects]

    # Lọc theo project_id
    if project_id:
        transactions = [tx for tx in transactions if tx.get("project_id") == project_id]

    if action == "count":
        return len(transactions)

    if action == "sum":
        total = 0
        for tx in transactions:
            try:
                total += float(tx.get("amount", 0) or 0)
            except Exception:
                pass
        return total

    # action == "list"
    return transactions


def search_knowledge_base(query: str, module: str = "finance") -> dict:
    """
    Tra cứu tri thức nội bộ (quy chế, thông tư, định mức).
    Trả về dict: {"rules": [...], "count": N}
    """
    from storage import load_json_from_db

    kb_key = f"kb_{module}"
    data = load_json_from_db(kb_key) or {}
    rules = data.get("rules", [])

    if not query:
        return {"rules": rules, "count": len(rules)}

    q = query.lower()
    matched = []
    for r in rules:
        content = str(r.get("noi_dung", "")).lower()
        dieu = str(r.get("dieu_khoan", "")).lower()
        muc = str(r.get("muc_chi", "")).lower()
        if q in content or q in dieu or q in muc:
            matched.append(r)

    return {"rules": matched, "count": len(matched)}