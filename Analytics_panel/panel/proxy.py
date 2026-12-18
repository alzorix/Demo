import json
from time import perf_counter

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from . import settings
from .application import Reply, get_content, get_result
from .domain import ModerationRequest
from .database import Batch, Session, save_request, save_response

router = APIRouter()
MAX_BODY = 2 * 1024 * 1024


def moderate(body: bytes, media_type="application/json", batch_id=None, position=None) -> Reply:
    content = get_content(body)
    event_id = save_request(body, content, batch_id, position)

    start = perf_counter()
    if batch_id is None:
        try:
            ModerationRequest.model_validate_json(body)
        except (ValueError, RecursionError):
            reply = Reply(422, b'{"detail":"Invalid moderation request"}')
        else:
            reply = call_service(body, media_type)
    else:
        reply = call_service(body, media_type)

    elapsed = round((perf_counter() - start) * 1000)

    verdict, layer = get_result(reply)
    save_response(event_id, reply, elapsed, verdict, layer)
    return reply


def call_service(body, media_type):
    try:
        response = httpx.post(
            settings.MODSERVICE_URL + "/moderate",
            content=body,
            headers={"Content-Type": media_type},
            timeout=65,
            trust_env=False,
        )

        return Reply(
            status=response.status_code,
            body=response.content,
            media_type=response.headers.get("content-type", "application/json"),
        )
    except httpx.TimeoutException:
        return Reply(504, b'{"detail": "ModService timeout"}')
    except httpx.RequestError:
        return Reply(502, b'{"detail": "ModService unavailable"}')


async def read_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "Request body too large")
        body.extend(chunk)
    return bytes(body)


@router.post("/moderate")
def proxy(request: Request, body: bytes = Depends(read_body)):
    media_type = request.headers.get("content-type", "application/json")
    if media_type.partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Expected application/json")
    reply = moderate(body)

    return Response(
        content=reply.body,
        status_code=reply.status,
        headers={"Content-Type": reply.media_type},
    )


def run_batch(batch_id: int, texts: list[str], options: dict):
    state = "failed"
    try:
        for number, text in enumerate(texts, start=1):
            data = options.copy()
            data["content"] = text
            body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

            moderate(body, batch_id=batch_id, position=number)

        state = "done"
    finally:
        with Session.begin() as db:
            batch = db.get(Batch, batch_id)
            batch.state = state
