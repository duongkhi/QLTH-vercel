"""Điểm khởi chạy ứng dụng QLTH Local: FastAPI + JavaScript, không Streamlit."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=False)

from api_admin_routes import router as admin_router
from api_routes import router as main_router
from skill_manager import (
    ensure_quan_ly_lich_lam_viec_skill,
    ensure_quan_ly_tai_lieu_bien_dong_skill,
    ensure_statistics_skill,
    ensure_tao_bang_luong_thang_m20_skill,
)
from supabase_adapter import SupabaseReadError

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("qlth")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Kiểm thử và chạy không có cơ sở dữ liệu có thể tắt ghi khởi động bằng biến này.
    if os.environ.get("QLTH_SKIP_STARTUP_WRITES") != "1":
        try:
            await asyncio.to_thread(
                lambda: (
                    ensure_statistics_skill(),
                    ensure_quan_ly_lich_lam_viec_skill(),
                    ensure_tao_bang_luong_thang_m20_skill(),
                    ensure_quan_ly_tai_lieu_bien_dong_skill(),
                )
            )
        except Exception as exc:
            logger.warning("Chưa đồng bộ được Skill mặc định khi khởi động: %s", exc)
    yield


app = FastAPI(
    title="QLTH Local Web App",
    description="Hệ thống hồ sơ và AI Agent dùng JavaScript thuần, không Streamlit.",
    version="3.0.0",
    lifespan=lifespan,
)
app.include_router(main_router)
app.include_router(admin_router)
app.mount("/static", StaticFiles(directory=BASE_DIR / "public"), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(BASE_DIR / "public" / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "mode": "local-javascript",
        "streamlit": False,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.exception_handler(SupabaseReadError)
def supabase_error_handler(_: Request, exc: SupabaseReadError):
    logger.error("Lỗi dữ liệu bắt buộc: %s", exc)
    return JSONResponse(status_code=503, content={"detail": "Không đọc được dữ liệu bắt buộc từ Supabase. Hãy kiểm tra kết nối."})


@app.exception_handler(ValueError)
def value_error_handler(_: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(PermissionError)
def permission_error_handler(_: Request, exc: PermissionError):
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(Exception)
def unhandled_error_handler(_: Request, exc: Exception):
    logger.exception("Lỗi chưa xử lý: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Có lỗi xảy ra trong máy chủ. Vui lòng thử lại hoặc xem nhật ký chạy."})


def main():
    import uvicorn

    host = os.environ.get("QLTH_HOST", "127.0.0.1")
    port = int(os.environ.get("QLTH_PORT", "8000"))
    print(f"QLTH Local đang chạy tại http://{host}:{port}")
    print("Giao diện: JavaScript thuần | Không cần Streamlit")
    uvicorn.run(app, host=host, port=port, log_level=os.environ.get("QLTH_LOG_LEVEL", "info"))


if __name__ == "__main__":
    main()
