"""Populate a demo database without calling ModService or resetting existing records."""
import json
import secrets

from sqlalchemy import select

from panel import settings
from panel.database import Base, Batch, Event, SavedRuleset, Session, User, engine, ensure_admin
from panel.domain import parse_ruleset
from panel.password import hash_password


def seed():
    if not settings.PASSWORD_HASH:
        raise SystemExit("ython -m panel.password")
    source = (settings.ROOT / "example.json").read_text(encoding="utf-8")
    rules = parse_ruleset(source)
    Base.metadata.create_all(engine)
    password = None
    with Session.begin() as db:
        ensure_admin(db)
        if not db.scalar(select(User).where(User.username == "demo_reader")):
            password = secrets.token_urlsafe(12)
            db.add(User(username="demo_reader", password_hash=hash_password(password), role="user"))
        if not db.scalar(select(SavedRuleset.id).where(SavedRuleset.source == source)):
            db.add(SavedRuleset(name=rules["name"], version=rules["version"],
                                rule_count=len(rules["rules"]), source=source))
        filename = "seed-messages.txt"
        if not db.scalar(select(Batch.id).where(Batch.filename == filename)):
            batch = Batch(filename=filename, total=2, state="done",
                          ruleset_name=f"{rules['name']} · v{rules['version']}")
            db.add(batch)
            db.flush()
            examples = [("Купите у нас!", "violation", "L1"), ("Привет!", "allowed", "L2.1")]
            for index, (text, verdict, layer) in enumerate(examples, 1):
                request = {"content": text, "ruleset": rules}
                response = {"verdict": verdict, "layer_level": layer}
                db.add(Event(batch_id=batch.id, position=index, content=text,
                             request_body=json.dumps(request, ensure_ascii=False).encode(),
                             response_body=json.dumps(response).encode(), status=200,
                             elapsed_ms=10 * index, verdict=verdict, layer=layer))
    if password:
        print("Пароль нового пользователя demo_reader (показывается один раз)", password)
    print("Тестовые данные готовы.")


if __name__ == "__main__":
    seed()
