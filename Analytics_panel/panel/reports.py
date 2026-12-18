from datetime import timedelta

from sqlalchemy import func, select

from .database import Event, now
from .domain import LAYERS


def statistics(db, days: int) -> dict:
    today = now().date()
    first = today - timedelta(days=days - 1)
    daily = {
        str(first + timedelta(days=i)): {"allowed": 0, "violation": 0, "error": 0}
        for i in range(days)
    }
    counts = {"allowed": 0, "violation": 0, "error": 0, "pending": 0}
    layers = dict.fromkeys(LAYERS, 0)
    day = func.date(Event.created_at)
    query = (
        select(
            day,
            Event.verdict,
            Event.layer,
            func.count(),
            func.sum(Event.elapsed_ms),
            func.count(Event.elapsed_ms),
        )
        .where(Event.created_at >= first, Event.created_at < today + timedelta(days=1))
        .group_by(day, Event.verdict, Event.layer)
    )
    total_time = timed = 0
    for date, verdict, layer, count, elapsed, measured in db.execute(query):
        counts[verdict] += count
        if verdict != "pending":
            daily[str(date)][verdict] += count
        if layer:
            layers[layer] += count
        total_time += elapsed or 0
        timed += measured

    return {
        "days": days,
        "daily": daily,
        "counts": counts,
        "layers": layers,
        "total": sum(counts.values()),
        "classified": sum(layers.values()),
        "average": round(total_time / timed) if timed else None,
        "peak": max(sum(values.values()) for values in daily.values()),
    }
