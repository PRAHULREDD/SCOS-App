import os
import time
import uuid
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse, HTMLResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api.v1 import auth, citizens, drivers, admin
from app.websocket.manager import manager
from app.core.auth import decode_access_token, consume_ws_ticket
from app.core.limiter import limiter

# Configure basic logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def _bootstrap_demo_accounts():
    """
    Bootstrap demo ADMIN and DRIVER accounts during application startup
    if environment variables are configured (e.g. on Render ephemeral SQLite).
    """
    env_keys = [
        "SCOS_DEMO_ADMIN_EMAIL",
        "SCOS_DEMO_ADMIN_PASSWORD",
        "SCOS_DEMO_DRIVER_EMAIL",
        "SCOS_DEMO_DRIVER_PASSWORD",
    ]
    raw_vals = {k: os.getenv(k) for k in env_keys}
    present = {k: v for k, v in raw_vals.items() if v and v.strip()}

    if not present:
        return

    if len(present) < 4:
        missing = [k for k in env_keys if k not in present]
        logger.warning(
            f"Demo account bootstrap skipped: incomplete configuration. Missing: {', '.join(missing)}"
        )
        return

    from app.db.database import SessionLocal
    from app.repositories.user_repo import user_repo
    from app.core.auth import get_password_hash

    accounts = [
        {
            "role": "ADMIN",
            "name": "SCOS Demo Admin",
            "email": raw_vals["SCOS_DEMO_ADMIN_EMAIL"].strip(),
            "password": raw_vals["SCOS_DEMO_ADMIN_PASSWORD"],
        },
        {
            "role": "DRIVER",
            "name": "SCOS Demo Driver",
            "email": raw_vals["SCOS_DEMO_DRIVER_EMAIL"].strip(),
            "password": raw_vals["SCOS_DEMO_DRIVER_PASSWORD"],
        },
    ]

    async with SessionLocal() as db:
        for acc in accounts:
            try:
                existing_user = await user_repo.get_by_email(db, acc["email"])
                if existing_user:
                    if existing_user.role == acc["role"]:
                        logger.info(
                            f"Demo {acc['role']} account already exists for {acc['email']}; skipping creation."
                        )
                    else:
                        logger.warning(
                            f"Cannot provision demo {acc['role']} account: user with email {acc['email']} "
                            f"already exists with role '{existing_user.role}'. Existing account was not modified."
                        )
                    continue

                hashed_password = get_password_hash(acc["password"])
                await user_repo.create(
                    db,
                    obj_in={
                        "name": acc["name"],
                        "email": acc["email"],
                        "password_hash": hashed_password,
                        "role": acc["role"],
                        "eco_points": 0,
                    },
                )
                logger.info(f"Demo {acc['role']} account provisioned successfully for {acc['email']}.")
            except Exception as ex:
                try:
                    await db.rollback()
                except Exception as rollback_ex:
                    logger.warning(
                        f"Rollback failed for demo {acc['role']} account ({rollback_ex.__class__.__name__})."
                    )
                logger.error(
                    f"Error provisioning demo {acc['role']} account ({ex.__class__.__name__})."
                )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """R6: Modern lifespan replaces deprecated @app.on_event('startup')."""
    from app.db.database import engine, DATABASE_URL
    from app.models.domain import Base
    if "sqlite" in DATABASE_URL:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            from sqlalchemy import text
            for tbl in ["driver_tasks", "complaints"]:
                try:
                    res = await conn.execute(text(f"PRAGMA table_info({tbl})"))
                    cols = [r[1] for r in res.fetchall()]
                    if "proof_photo_url" not in cols:
                        await conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN proof_photo_url VARCHAR"))
                    if tbl == "complaints" and "before_photo_url" not in cols:
                        await conn.execute(text("ALTER TABLE complaints ADD COLUMN before_photo_url VARCHAR"))
                except Exception as ex:
                    logger.warning(f"Could not ensure proof_photo_url on {tbl}: {ex}")
        logger.info("SQLite database tables ensured.")
    await _bootstrap_demo_accounts()
    yield
    # shutdown: nothing to clean up currently


_is_production = os.getenv("ENVIRONMENT") == "production"
app = FastAPI(
    title="SCOS Async Enterprise API",
    version="2.1.0",
    lifespan=lifespan,
    docs_url=None if _is_production else "/docs",
    redoc_url=None if _is_production else "/redoc",
    openapi_url=None if _is_production else "/openapi.json",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# CORS Middleware
# Explicit origin allowlist configurable via CORS_ORIGINS env var (comma-separated).
# Auth uses Authorization: Bearer header (not cookies), so credentials=False is used.
_default_cors_origins = [
    "https://scos-app.onrender.com",
    "http://localhost",
    "http://localhost:3000",
    "http://localhost:8000",
    "http://localhost:8080",
    "http://127.0.0.1:8000",
    "capacitor://localhost",
]
_cors_env = os.getenv("CORS_ORIGINS", "")
_allowed_origins = (
    [o.strip() for o in _cors_env.split(",") if o.strip()]
    if _cors_env.strip()
    else _default_cors_origins
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


# Request Metrics Middleware
@app.middleware("http")
async def add_metrics_and_log(request: Request, call_next):
    request_id = str(uuid.uuid4())
    start_time = time.time()

    response = await call_next(request)

    duration = time.time() - start_time
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time"] = str(duration)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(self), camera=(self), microphone=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://cdn.jsdelivr.net https://unpkg.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://unpkg.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: blob: https://*.tile.openstreetmap.org https://lh3.googleusercontent.com https://unpkg.com; "
        "connect-src 'self' ws: wss: https://scos-app.onrender.com"
    )
    if _is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    logger.info(
        f"Method: {request.method} Path: {request.url.path} "
        f"Status: {response.status_code} Duration: {duration:.4f}s "
        f"ReqID: {request_id}"
    )

    return response


# Include Routers
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(citizens.router, prefix="/api/citizen", tags=["Citizen"])
app.include_router(drivers.router, prefix="/api/driver", tags=["Driver"])
app.include_router(admin.router, prefix="/api/admin", tags=["Admin"])

# Mount static files (Frontend)
static_path = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_path):
    app.mount("/app", StaticFiles(directory=static_path), name="static")
else:
    logger.warning(f"Static directory not found at {static_path}")


@app.get("/health")
async def health_check():
    return {"status": "healthy", "version": "2.1.0"}


@app.get("/", include_in_schema=False)
async def root_redirect():
    """Redirect root to the frontend app."""
    return RedirectResponse(url="/app/index.html")


@app.api_route("/google0b009bd7d4f8feb6.html", methods=["GET", "HEAD"], include_in_schema=False)
async def google_site_verification():
    """Serve Google Search Console verification file at root."""
    return HTMLResponse(content="google-site-verification: google0b009bd7d4f8feb6.html")


@app.websocket("/api/ws/driver/{driver_id}")
async def websocket_driver_endpoint(
    websocket: WebSocket,
    driver_id: int,
    ticket: str = Query(default=None),
    token: str = Query(default=None),
):
    """
    WebSocket endpoint for real-time driver notifications.

    Authentication: prefers single-use ?ticket=<ws_ticket> from POST /api/auth/ws-ticket
    or Authorization: Bearer header; falls back to ?token=<access_token> for non-browser clients.
    The authenticated user must be the same driver as driver_id.
    """
    subject_email = None
    if ticket:
        consumed = consume_ws_ticket(ticket)
        if not consumed:
            await websocket.close(code=4001, reason="Invalid or expired WebSocket ticket")
            return
        _uid, subject_email, _role = consumed
    else:
        auth_header = websocket.headers.get("authorization", "")
        bearer_token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else token
        if not bearer_token:
            await websocket.close(code=4001, reason="Missing authentication token")
            return

        payload = decode_access_token(bearer_token)
        if not payload:
            await websocket.close(code=4001, reason="Invalid or expired token")
            return
        subject_email = payload.get("sub")

    # Verify the user's current role from the database.
    from app.db.database import SessionLocal
    from app.repositories.user_repo import user_repo as _user_repo
    async with SessionLocal() as db:
        user = await _user_repo.get_by_email(db, subject_email)
        if not user or user.role != "DRIVER" or user.id != driver_id:
            await websocket.close(
                code=4003,
                reason="Driver authorization failed"
            )
            return

    await manager.connect(websocket, driver_id)
    logger.info(f"Driver {driver_id} WebSocket connected")

    try:
        while True:
            # Keep connection alive; handle ping/pong or any client messages
            data = await websocket.receive_text()
            # Echo back a pong if client sends "ping"
            if data.strip() == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(driver_id, websocket)
        logger.info(f"Driver {driver_id} WebSocket disconnected")
