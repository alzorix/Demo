
from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, ForeignKey, select, LargeBinary, Text, create_engine, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from . import settings

engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)


def now():
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('admin', 'user')"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(default="user")


def get_db():
    with Session() as db:
        yield db


def ensure_admin(db):
    admin = db.scalar(select(User).where(User.username == settings.LOGIN))
    if admin is None:
        db.add(User(username=settings.LOGIN, password_hash=settings.PASSWORD_HASH, role="admin"))
    elif admin.password_hash != settings.PASSWORD_HASH:
        admin.password_hash = settings.PASSWORD_HASH


class SavedRuleset(Base):
    __tablename__ = "rulesets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    version: Mapped[str]
    rule_count: Mapped[int]
    source: Mapped[str] = mapped_column(Text, deferred=True)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class Batch(Base):
    __tablename__ = "batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str]
    ruleset_name: Mapped[str]
    total: Mapped[int]
    state: Mapped[str] = mapped_column(default="running")
    created_at: Mapped[datetime] = mapped_column(default=now)


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=now, index=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id"), index=True)
    position: Mapped[int | None]
    content: Mapped[str] = mapped_column(Text)
    request_body: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    response_body: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    status: Mapped[int | None]
    elapsed_ms: Mapped[int | None]
    verdict: Mapped[str] = mapped_column(default="pending")
    layer: Mapped[str | None]


def init_db():
    Base.metadata.create_all(engine)
    with Session.begin() as db:
        ensure_admin(db)
        db.execute(update(Batch).where(Batch.state == "running").values(state="failed"))
        db.execute(update(Event).where(Event.verdict == "pending").values(verdict="error"))


def safe_text(value: str) -> str:
    return value.replace("\0", "\ufffd").encode(errors="replace").decode()


def save_request(body: bytes, content: str, batch_id, position) -> int:
    with Session.begin() as db:
        event = Event(
            request_body=body, content=safe_text(content), batch_id=batch_id, position=position
        )
        db.add(event)
        db.flush()
        return event.id


def save_response(event_id, reply, elapsed, verdict, layer):
    with Session.begin() as db:
        event = db.get(Event, event_id)
        event.status = reply.status
        event.response_body = reply.body
        event.elapsed_ms = elapsed
        event.verdict = verdict
        event.layer = layer
