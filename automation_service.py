"""Điền biểu mẫu trên Chrome đang mở qua cổng CDP."""

from __future__ import annotations

import os


def _css_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


async def autofill_via_cdp(form_data: dict, target_url: str | None = None) -> dict:
    """Điền các input/select/textarea có name, id, data-field hoặc placeholder tương ứng."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return {"success": False, "message": "Chưa cài Playwright.", "filled_fields": []}

    cdp_url = os.environ.get("CHROME_CDP_URL", "http://localhost:9222")
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.connect_over_cdp(cdp_url)
            contexts = browser.contexts
            context = contexts[0] if contexts else await browser.new_context()
            pages = context.pages
            target_page = None
            if target_url:
                target_page = next((page for page in pages if target_url in page.url), None)
            if target_page is None and pages:
                target_page = pages[0]
            if target_page is None:
                target_page = await context.new_page()
                if target_url:
                    await target_page.goto(target_url)
            await target_page.bring_to_front()

            filled = []
            skipped = []
            for field_name, field_value in list(form_data.items())[:100]:
                if field_value in (None, "", [], {}):
                    continue
                safe_name = _css_string(str(field_name))
                selectors = [
                    f'input[name="{safe_name}"]', f'input[id="{safe_name}"]',
                    f'textarea[name="{safe_name}"]', f'textarea[id="{safe_name}"]',
                    f'select[name="{safe_name}"]', f'select[id="{safe_name}"]',
                    f'[data-field="{safe_name}"]', f'input[placeholder*="{safe_name}" i]',
                ]
                found = False
                for selector in selectors:
                    try:
                        element = await target_page.wait_for_selector(selector, timeout=700)
                        if not element:
                            continue
                        tag = await element.evaluate("el => el.tagName.toLowerCase()")
                        if tag == "select":
                            await element.select_option(value=str(field_value))
                        elif tag == "input":
                            input_type = (await element.get_attribute("type") or "").lower()
                            if input_type in ("checkbox", "radio"):
                                checked = str(field_value).strip().lower() in ("true", "1", "yes", "on", "checked")
                                if checked:
                                    await element.check()
                                else:
                                    await element.uncheck()
                            else:
                                await element.fill(str(field_value))
                        elif tag == "textarea":
                            await element.fill(str(field_value))
                        else:
                            continue
                        filled.append(str(field_name))
                        found = True
                        break
                    except Exception:
                        continue
                if not found:
                    skipped.append(str(field_name))
            return {
                "success": bool(filled),
                "message": f"Đã điền {len(filled)} trường" if filled else "Không tìm thấy trường phù hợp trên trang hiện tại.",
                "filled_fields": filled,
                "skipped_fields": skipped,
            }
    except Exception:
        return {
            "success": False,
            "message": "Không kết nối được Chrome. Hãy mở Chrome với tùy chọn --remote-debugging-port=9222.",
            "filled_fields": [],
        }
