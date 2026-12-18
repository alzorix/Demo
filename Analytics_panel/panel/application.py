

import json
from dataclasses import dataclass

from .domain import LAYERS


@dataclass
class Reply:

    status: int
    body: bytes
    media_type: str = "application/json"


def read_object(body: bytes) -> dict:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return {}

    if isinstance(data, dict):
        return data

    return {}


def get_content(body: bytes) -> str:
    data = read_object(body)
    content = data.get("content")

    if isinstance(content, str):
        return content

    return ""


def get_result(reply: Reply):
    if reply.status != 200:
        return "error", None

    data = read_object(reply.body)
    verdict = data.get("verdict")
    layer = data.get("layer_level")

    if verdict not in ("allowed", "violation"):
        return "error", None

    if layer not in LAYERS:
        layer = None

    return verdict, layer
