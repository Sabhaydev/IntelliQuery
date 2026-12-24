import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

from .api import router
from .config import get_settings
from .executor import DatabaseUnavailable
from .own_data import ConnectionProblem, NoOwnData

log = logging.getLogger("intelliquery")
settings = get_settings()
app = FastAPI(title="IntelliQuery API", version="1.0.0")
app.add_middleware(
    CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
)


@app.middleware("http")
async def limit_body(request: Request, call_next):
    if request.method == "POST":
        upload = request.url.path == "/api/data/tables"
        size = request.headers.get("content-length")
        if size is None or not size.isdigit():
            return JSONResponse({"detail": "The request must state its size."}, 411)
        if int(size) > (settings.max_upload_bytes if upload else settings.max_body_bytes):
            return JSONResponse({"detail": f"The file is too large. The limit is {settings.max_upload_bytes // 1_000_000} MB."
                                 if upload else "The request is too large."}, 413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, e: RequestValidationError):
    first = e.errors()[0]
    where = str(first["loc"][-1]).replace("_", " ") if first.get("loc") else "request"
    text = first["msg"].removeprefix("Value error, ")
    detail = text if first["type"] == "value_error" else f"{where}: {text}"
    return JSONResponse({"detail": detail}, 422)


@app.exception_handler(DatabaseUnavailable)
@app.exception_handler(SQLAlchemyError)
async def no_database(_: Request, e: Exception):
    log.error("Database problem: %s", type(e).__name__)
    own = str(e) if isinstance(e, DatabaseUnavailable) else ""
    return JSONResponse({"detail": own or "The sample database is not running. Start it with: npm run db"}, 503)


@app.exception_handler(NoOwnData)
async def nothing_added(_: Request, e: NoOwnData):
    return JSONResponse({"detail": str(e)}, 404)


@app.exception_handler(ConnectionProblem)
async def not_connected(_: Request, e: ConnectionProblem):
    return JSONResponse({"detail": str(e)}, 503)


@app.exception_handler(Exception)
async def unexpected(_: Request, e: Exception):
    log.exception("Unexpected error", exc_info=e)
    return JSONResponse({"detail": "Something went wrong on the server. Please try again."}, 500)


app.include_router(router)

# After `npm run build`, the API also serves the finished web app.
_web = Path(__file__).resolve().parents[2] / "frontend" / "dist" / "frontend" / "browser"
if _web.is_dir():
    app.mount("/", StaticFiles(directory=_web, html=True), name="web")
