import csv
import json
from typing import Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import Response, StreamingResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import undefer

from .database import Batch, Event, SavedRuleset, safe_text
from .domain import MAX_RULESET, parse_ruleset
from .files import MAX_FILE, export_rows, read_texts
from .proxy import run_batch
from .settings import ROOT
from .web import Db, RecordId, get_item, page, require_admin, require_user, success

router = APIRouter(dependencies=[Depends(require_user)])


@router.get("/rules")
def rules(request: Request, db: Db):
    items = db.scalars(select(SavedRuleset).order_by(SavedRuleset.updated_at.desc())).all()
    return page(request, "rules", items=items)


@router.get("/rules/new", dependencies=[Depends(require_admin)])
def new_rule(request: Request):
    return page(request, "editor", source=(ROOT / "example.json").read_text(encoding="utf-8"))


@router.get("/rules/{rule_id}")
def edit_rule(request: Request, db: Db, rule_id: RecordId):
    item = get_item(db, SavedRuleset, rule_id)
    return page(request, "editor", item=item, source=item.source)


@router.post("/rules", dependencies=[Depends(require_admin)])
def save_rule(
    request: Request,
    db: Db,
    source: str = Form(""),
    rule_id: int | None = Form(None, ge=1, le=2147483647),
    upload: UploadFile | None = None,
):
    item = get_item(db, SavedRuleset, rule_id) if rule_id is not None else SavedRuleset()
    try:
        if upload and upload.filename:
            if not upload.filename.lower().endswith(".json"):
                raise ValueError("Выберите файл JSON.")
            raw = upload.file.read(MAX_RULESET + 1)
            if len(raw) > MAX_RULESET:
                raise ValueError("Размер набора не должен превышать 1 МБ.")
            source = raw.decode("utf-8-sig")
        data = parse_ruleset(source)
    except ValidationError as exc:
        issue = exc.errors(include_input=False)[0]
        path = ".".join(map(str, issue["loc"])) or "Ruleset"
        error = f"{path} — {issue['msg']}"
    except json.JSONDecodeError as exc:
        error = f"Ошибка JSON в строке {exc.lineno}, столбце {exc.colno}."
    except (UnicodeError, RecursionError):
        error = "Нужен корректный JSON в UTF-8."
    except ValueError as exc:
        error = str(exc)
    else:
        item.name = safe_text(data["name"])
        item.version = safe_text(data["version"])
        item.rule_count = len(data["rules"])
        item.source = source
        db.add(item)
        db.commit()
        return success(request, "/rules", "Набор правил сохранён.")
    return page(request, "editor", 422, source=source, item=item, error=error)


@router.get("/rules/{rule_id}/download")
def download_rule(db: Db, rule_id: RecordId):
    item = get_item(db, SavedRuleset, rule_id)
    return Response(
        item.source,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="ruleset-{rule_id}.json"'},
    )


@router.post("/rules/{rule_id}/delete", dependencies=[Depends(require_admin)])
def delete_rule(request: Request, db: Db, rule_id: RecordId):
    db.delete(get_item(db, SavedRuleset, rule_id))
    db.commit()
    return success(request, "/rules", "Набор правил удалён.")


def batch_counts():
    return (
        select(Batch, func.count(Event.id), func.count().filter(Event.verdict == "error"))
        .outerjoin(Event, (Event.batch_id == Batch.id) & Event.response_body.is_not(None))
        .group_by(Batch.id)
        .order_by(Batch.id.desc())
    )


@router.get("/api/files/{batch_id}")
def progress(batch_id: RecordId, db: Db):
    row = db.execute(batch_counts().where(Batch.id == batch_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Файл не найден.")
    batch, done, errors = row
    return {"state": batch.state, "done": done, "total": batch.total, "errors": errors}


def files_page(request, db, error=None):
    items = db.scalars(select(SavedRuleset).order_by(SavedRuleset.name)).all()
    batches = db.execute(batch_counts()).all()
    return page(
        request,
        "files",
        422 if error else 200,
        items=items,
        batches=batches,
        error=error,
        running=any(b.state == "running" for b, _, _ in batches),
    )


@router.get("/files")
def files(request: Request, db: Db):
    return files_page(request, db)


@router.post("/files")
def submit_file(
    request: Request,
    db: Db,
    background: BackgroundTasks,
    upload: UploadFile,
    rule_id: int = Form(ge=1, le=2147483647),
    completion_mode: Literal["first_violation", "all_violations"] = Form("first_violation"),
    call_mode: Literal["batch", "per_rule"] = Form("batch"),
    detail_level: Literal["summary", "detailed"] = Form("summary"),
):
    try:
        texts = read_texts(upload.filename, upload.file.read(MAX_FILE + 1))
    except (UnicodeError, csv.Error):
        return files_page(request, db, "Проверьте кодировку UTF-8 и формат файла.")
    except ValueError as exc:
        return files_page(request, db, str(exc))

    item = get_item(db, SavedRuleset, rule_id)
    options = {
        "ruleset": json.loads(item.source),
        "completion_mode": completion_mode,
        "call_mode": call_mode,
        "detail_level": detail_level,
    }
    batch = Batch(
        filename=safe_text(upload.filename),
        total=len(texts),
        ruleset_name=f"{item.name} · v{item.version}",
    )
    db.add(batch)
    db.commit()
    background.add_task(run_batch, batch.id, texts, options)
    return success(request, "/files", "Файл принят на проверку.")


def stream_results(db, batch_id, extension):
    query = (
        select(Event)
        .where(Event.batch_id == batch_id, Event.response_body.is_not(None))
        .options(undefer(Event.response_body))
        .order_by(Event.position)
        .execution_options(yield_per=10)
    )
    if extension == "jsonl":
        query = query.options(undefer(Event.request_body))
    yield from export_rows(db.scalars(query), extension)


@router.get("/files/{batch_id}.{extension}")
def download_file(db: Db, batch_id: RecordId, extension: Literal["csv", "jsonl"]):
    if get_item(db, Batch, batch_id).state == "running":
        raise HTTPException(409, "Проверка ещё идёт.")
    return StreamingResponse(
        stream_results(db, batch_id, extension),
        media_type="text/csv" if extension == "csv" else "application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="result-{batch_id}.{extension}"'},
    )
