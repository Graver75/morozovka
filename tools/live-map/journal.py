"""Журнал живой карты. Один jsonl на работника, файл только дописывается.

Вызов из кода (каталог tools/live-map должен быть в sys.path):

    from journal import append
    append(
        worker="roads",
        name="Дороги",
        task="deck",
        title="Полотно",
        state="check",
        message="Короткий русский текст без имён файлов.",
        target="models",
        ids=["g0001-g0352"],
        done=352,
        total=352,
        detail="имена файлов только сюда",
    )

state: started, working, check, done, error, stopped, heartbeat, quiet.
target: road, house, models, file, none.
Каждая запись — одна строка JSON, сброс на диск сразу. Чужой файл не переписывается.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
JOURNAL = HERE / "journal"
STATES = {"started", "working", "check", "done", "error", "stopped", "heartbeat", "quiet"}
TARGETS = {"road", "house", "models", "file", "none"}
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _worker_id(value: str) -> str:
    text = re.sub(r"[^a-z0-9_-]+", "-", str(value or "").strip().lower()).strip("-")
    if not text:
        raise ValueError("нужен идентификатор работника")
    return text[:48]


def _lock(worker: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(worker)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[worker] = lock
        return lock


def append(
    worker: str,
    name: str,
    task: str,
    title: str,
    state: str,
    message: str,
    target: str = "none",
    ids: list | tuple | None = None,
    done: int | None = None,
    total: int | None = None,
    detail: str = "",
) -> Path:
    worker_id = _worker_id(worker)
    mark = str(state or "").strip().lower()
    if mark not in STATES:
        raise ValueError("неизвестное состояние")
    kind = str(target or "none").strip().lower()
    if kind not in TARGETS:
        raise ValueError("неизвестная цель")
    text = str(message or "").strip()
    if not text:
        raise ValueError("нужно короткое сообщение")
    record = {
        "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
        "worker": worker_id,
        "name": str(name or worker_id).strip() or worker_id,
        "task": str(task or "").strip() or "task",
        "title": str(title or "").strip() or "Задача",
        "state": mark,
        "target": {"type": kind, "ids": [str(item) for item in (ids or [])]},
        "progress": {
            "done": None if done is None else int(done),
            "total": None if total is None else int(total),
        },
        "message": text,
    }
    extra = str(detail or "").strip()
    if extra:
        record["detail"] = extra
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    JOURNAL.mkdir(parents=True, exist_ok=True)
    path = JOURNAL / f"{worker_id}.jsonl"
    with _lock(worker_id):
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
    return path


def read_entries() -> list[dict]:
    if not JOURNAL.is_dir():
        return []
    rows: list[dict] = []
    for path in sorted(JOURNAL.glob("*.jsonl")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        number = 0
        for raw in text.splitlines():
            raw = raw.strip()
            if not raw:
                continue
            number += 1
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            obj["id"] = f"{path.stem}:{number}"
            rows.append(obj)
    rows.sort(key=lambda item: (str(item.get("time") or ""), str(item.get("id") or "")))
    return rows
