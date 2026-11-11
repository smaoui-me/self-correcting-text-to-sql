"""Persistent cache for answers explicitly accepted by a user."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypedDict


class AcceptedAnswer(TypedDict):
    question: str
    generated_sql: str
    execution_result: dict[str, Any]
    final_answer: str
    accepted_at: str
    model: str


def normalize_question(question: str) -> str:
    """Normalize Unicode and whitespace while preserving case-sensitive values."""
    return " ".join(unicodedata.normalize("NFKC", question).split())


def database_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as database_file:
        for chunk in iter(lambda: database_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class AcceptedAnswerCache:
    """SQLite-backed exact-question cache isolated by database content hash."""

    def __init__(self, path: Path, database_hash: str):
        self.path = Path(path).resolve()
        self.database_hash = database_hash
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS accepted_answers (
                    cache_key TEXT PRIMARY KEY,
                    normalized_question TEXT NOT NULL,
                    question TEXT NOT NULL,
                    database_sha256 TEXT NOT NULL,
                    generated_sql TEXT NOT NULL,
                    execution_result_json TEXT NOT NULL,
                    final_answer TEXT NOT NULL,
                    accepted_at TEXT NOT NULL,
                    model TEXT NOT NULL
                )
            """)
            connection.commit()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    def _key(self, question: str) -> str:
        material = f"accepted-answer-v1\0{self.database_hash}\0{normalize_question(question)}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def get(self, question: str) -> AcceptedAnswer | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT question, generated_sql, execution_result_json, final_answer, "
                "accepted_at, model FROM accepted_answers WHERE cache_key = ? "
                "AND database_sha256 = ?",
                (self._key(question), self.database_hash),
            ).fetchone()
        if row is None:
            return None
        try:
            result = json.loads(row[2])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Accepted-answer cache contains invalid result JSON") from exc
        return {
            "question": row[0], "generated_sql": row[1], "execution_result": result,
            "final_answer": row[3], "accepted_at": row[4], "model": row[5],
        }

    def accept(self, question: str, state: dict, model: str) -> AcceptedAnswer:
        if state.get("llm_error") or state.get("execution_result") is None:
            raise ValueError("Only successfully executed answers can be accepted")
        if not state.get("generated_sql") or not state.get("final_answer"):
            raise ValueError("Accepted answers require SQL and a final response")
        accepted_at = datetime.now(timezone.utc).isoformat()
        result_json = json.dumps(state["execution_result"], ensure_ascii=False,
                                 separators=(",", ":"))
        with closing(self._connect()) as connection:
            connection.execute("""
                INSERT INTO accepted_answers (
                    cache_key, normalized_question, question, database_sha256,
                    generated_sql, execution_result_json, final_answer, accepted_at, model
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    question=excluded.question,
                    generated_sql=excluded.generated_sql,
                    execution_result_json=excluded.execution_result_json,
                    final_answer=excluded.final_answer,
                    accepted_at=excluded.accepted_at,
                    model=excluded.model
            """, (
                self._key(question), normalize_question(question), question.strip(),
                self.database_hash, state["generated_sql"], result_json,
                state["final_answer"], accepted_at, model,
            ))
            connection.commit()
        return {
            "question": question.strip(), "generated_sql": state["generated_sql"],
            "execution_result": state["execution_result"],
            "final_answer": state["final_answer"], "accepted_at": accepted_at,
            "model": model,
        }
