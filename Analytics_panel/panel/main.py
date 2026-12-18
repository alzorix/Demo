from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import database, manage, proxy, settings, web


@asynccontextmanager
async def lifespan(app):
    if not settings.PASSWORD_HASH:
        raise RuntimeError("Задайте пароль командой python -m panel.password")
    if len(settings.SESSION_SECRET) < 32:
        raise RuntimeError("Задайте PANEL_SESSION_SECRET командой python -m panel.password")
    database.init_db()
    yield
    database.engine.dispose()


app = FastAPI(title="ModService Analytics", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SESSION_SECRET,
    session_cookie="panel",
    max_age=28800,
    same_site="strict",
    https_only=settings.HTTPS,
)
app.mount("/static", StaticFiles(directory=settings.ROOT / "static"), name="static")
app.include_router(proxy.router)
app.include_router(web.auth)
app.include_router(web.router)
app.include_router(manage.router)


@app.exception_handler(web.AccessError)
async def access_error(request: Request, exc: web.AccessError):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": exc.message}, status_code=exc.status)
    if exc.status == 401:
        return RedirectResponse("/login", 303)
    return web.page(request, "denied", exc.status, error=exc.message)
