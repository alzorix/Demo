import json
import re
import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Path, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import settings
from .database import Event, User, get_db, safe_text
from .password import hash_password, matches
from .reports import statistics

templates = Jinja2Templates(directory=settings.ROOT / "templates")
templates.env.globals["verdicts"] = {
    "allowed": "Разрешено",
    "violation": "Нарушение",
    "error": "Ошибка",
    "pending": "В работе",
}
auth = APIRouter()


def page(request, template, status=200, **context):
    return templates.TemplateResponse(
        request,
        template + ".html",
        context,
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


Db = Annotated[Session, Depends(get_db)]
RecordId = Annotated[int, Path(ge=1, le=2147483647)]


class AccessError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def success(request, url, message):
    request.session["success"] = message
    return RedirectResponse(url, 303)


@auth.get("/login")
@auth.get("/register")
def login_page(request: Request):
    return page(request, "login")


def sign_in(request, user):
    request.session.clear()
    request.session.update(user_id=user.id, csrf=secrets.token_urlsafe(24))


@auth.post("/login")
def login(request: Request, db: Db, username: str = Form(""), password: str = Form("")):
    if not 1 <= len(username) <= 64 or not 1 <= len(password) <= 128:
        return page(request, "login", 401, error="Неверный логин или пароль.")
    user = db.scalar(select(User).where(User.username == safe_text(username.strip())))
    if not matches(password, user.password_hash if user else settings.PASSWORD_HASH) or not user:
        return page(request, "login", 401, error="Неверный логин или пароль.")
    sign_in(request, user)
    return RedirectResponse("/", 303)


@auth.post("/register")
def register(request: Request, db: Db, username: str = Form(""), password: str = Form("")):
    username = username.strip()
    if not re.fullmatch(r"[a-zA-Zа-яА-ЯёЁ0-9_.-]{3,32}", username):
        return page(request, "login", 422, error="Логин — 3–32 буквы, цифры или знаки . _ -")
    if not 8 <= len(password) <= 128 or not password.strip():
        return page(request, "login", 422, error="Введите пароль от 8 до 128 символов.")
    user = User(username=username, password_hash=hash_password(password), role="user")
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return page(request, "login", 409, error="Этот логин уже занят.")
    sign_in(request, user)
    return success(request, "/", "Регистрация прошла успешно.")


def current_user(request: Request, db: Db):
    uid = request.session.get("user_id")
    user = db.get(User, uid) if uid else None
    if not user:
        request.session.clear()
        raise AccessError(401, "Войдите в панель.")
    request.state.user = user
    return user


async def require_user(request: Request, user: User = Depends(current_user)):
    if request.method == "POST":
        form = await request.form()
        if not request.session.get("csrf") or form.get("csrf") != request.session["csrf"]:
            raise AccessError(403, "Обновите страницу и повторите действие.")
    return user


def require_admin(user: User = Depends(require_user)):
    if user.role != "admin":
        raise AccessError(403, "Изменять наборы правил может только администратор.")


router = APIRouter(dependencies=[Depends(require_user)])


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", 303)


def get_item(db, model, item_id):
    item = db.get(model, item_id)
    if item is None:
        raise HTTPException(404, "Запись не найдена")
    return item


@router.get("/")
def dashboard(request: Request, db: Db, days: int = 7):
    if days not in (7, 14, 30):
        raise HTTPException(422, "Выберите 7, 14 или 30 дней.")
    stats = statistics(db, days)
    events = db.scalars(select(Event).order_by(Event.id.desc()).limit(5)).all()
    return page(request, "dashboard", events=events, **stats)


@router.get("/history")
def history(
    request: Request,
    db: Db,
    q: str = Query("", max_length=512),
    verdict: Literal["", "allowed", "violation", "pending", "error"] = "",
    source: Literal["", "api", "file"] = "",
    batch: int | None = Query(None, ge=1, le=2147483647),
    p: int = Query(1, ge=1),
):
    query = select(Event)
    if q:
        query = query.where(Event.content.icontains(safe_text(q), autoescape=True))
    if verdict:
        query = query.where(Event.verdict == safe_text(verdict))
    if source == "api":
        query = query.where(Event.batch_id.is_(None))
    if source == "file":
        query = query.where(Event.batch_id.is_not(None))
    if batch is not None:
        query = query.where(Event.batch_id == batch)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    pages = max(1, (total + 19) // 20)
    p = min(p, pages)
    events = db.scalars(query.order_by(Event.id.desc()).offset((p - 1) * 20).limit(20)).all()
    return page(
        request,
        "history",
        events=events,
        q=q,
        verdict=verdict,
        source=source,
        batch=batch,
        total=total,
        p=p,
        pages=pages,
    )


def pretty(body):
    if body is None:
        return "Ответ не получен"
    try:
        return (
            json.dumps(json.loads(body), ensure_ascii=False, indent=2)
            .encode(errors="replace")
            .decode()
        )
    except (ValueError, RecursionError):
        return body.decode(errors="replace")


@router.get("/history/{event_id}")
def detail(request: Request, db: Db, event_id: RecordId):
    event = get_item(db, Event, event_id)
    return page(
        request,
        "detail",
        event=event,
        incoming=pretty(event.request_body),
        outgoing=pretty(event.response_body),
    )
