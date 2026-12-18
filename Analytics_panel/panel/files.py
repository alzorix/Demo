
import csv
import io
import json
from pathlib import Path

from .application import read_object

MAX_FILE = 2 * 1024 * 1024
MAX_ROWS = 500


def read_texts(filename: str, data: bytes) -> list[str]:
    if not filename or len(filename) > 255 or "\0" in filename:
        raise ValueError("Проверьте имя файла.")
    if len(data) > MAX_FILE:
        raise ValueError("Файл превышает 2 МБ.")
    text = data.decode("utf-8-sig")
    if "\0" in text:
        raise ValueError("Файл содержит нулевые байты.")
    suffix = Path(filename).suffix.lower()
    if suffix == ".txt":
        values = text.splitlines()
    elif suffix == ".csv":
        header = text.partition("\n")[0]
        delimiter = ";" if header.count(";") > header.count(",") else ","
        rows = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        if not rows.fieldnames or rows.fieldnames.count("content") != 1:
            raise ValueError("В CSV нужна одна колонка с именем content.")
        values = []
        for row in rows:
            if None in row or row["content"] is None:
                raise ValueError(f"Проверьте разделители в строке {rows.line_num}")
            values.append(row["content"])
    else:
        raise ValueError("Выберите файл TXT или CSV.")
    texts = [value for value in values if value.strip()]
    if not texts or len(texts) > MAX_ROWS:
        raise ValueError(f"Нужно от 1 до {MAX_ROWS} непустых текстов.")
    if any(len(value) > 32768 for value in texts):
        raise ValueError("Один из текстов длиннее 32 768 символов.")
    return texts


def csv_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export_rows(events, extension: str):
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";")
    if extension == "csv":
        output.write("\ufeff")
        writer.writerow(
            [
                "number",
                "content",
                "http_status",
                "verdict",
                "layer_level",
                "explanation",
                "quote",
                "confidence",
                "score",
                "violations",
                "error",
            ]
        )
        yield output.getvalue()

    for event in events:
        response = read_object(event.response_body)
        if extension == "jsonl":
            row = {
                "number": event.position,
                "request": read_object(event.request_body),
                "http_status": event.status,
                "response": response or event.response_body.decode(errors="replace"),
            }
            yield json.dumps(row, ensure_ascii=False) + "\n"
            continue

        error = ""
        if event.verdict == "error":
            error = response.get("detail", event.response_body.decode(errors="replace"))
            if not isinstance(error, str):
                error = json.dumps(error, ensure_ascii=False)
        row = [
            event.position,
            event.content,
            event.status,
            event.verdict,
            event.layer,
            response.get("explanation"),
            response.get("quote"),
            response.get("confidence"),
            response.get("score"),
            json.dumps(response.get("violations", []), ensure_ascii=False),
            error,
        ]
        output.seek(0)
        output.truncate()
        writer.writerow([csv_cell(value) for value in row])
        yield output.getvalue()
