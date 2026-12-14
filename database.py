"""SQLite persistence layer for AliyanGPT conversations and messages."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _make_title(first_message: str, max_len: int = 48) -> str:
    cleaned = " ".join(first_message.strip().split())
    if not cleaned:
        return "New Chat"
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


class ChatDatabase:
    """Thread-safe SQLite store for conversations and chat messages."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_conversation_created
                ON messages (conversation_id, created_at);
                """
            )

    def list_conversations(self) -> list[dict[str, Any]]:
        """Return all conversations ordered by most recently updated."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.title, c.created_at, c.updated_at,
                       COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                GROUP BY c.id
                ORDER BY c.updated_at DESC
                """
            ).fetchall()
            return [dict(row) for row in rows]

    def create_conversation(self, title: str = "New Chat") -> dict[str, Any]:
        """Create and return a new empty conversation."""
        conv_id = str(uuid.uuid4())
        now = utc_now_iso()
        clean_title = title.strip() or "New Chat"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversations (id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (conv_id, clean_title, now, now),
            )
        return {
            "id": conv_id,
            "title": clean_title,
            "created_at": now,
            "updated_at": now,
            "message_count": 0,
            "messages": [],
        }

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        """Return a conversation with all its messages, or None if missing."""
        with self._connect() as conn:
            conv = conn.execute(
                "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conv is None:
                return None

            msgs = conn.execute(
                """
                SELECT id, conversation_id, role, content, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY rowid ASC
                """,
                (conversation_id,),
            ).fetchall()

            result = dict(conv)
            result["messages"] = [dict(m) for m in msgs]
            result["message_count"] = len(result["messages"])
            return result

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
    ) -> dict[str, Any]:
        """Insert a message into an existing conversation and update timestamps/title."""
        msg_id = str(uuid.uuid4())
        now = utc_now_iso()
        with self._connect() as conn:
            conv = conn.execute(
                "SELECT id, title FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conv is None:
                raise KeyError(f"Conversation '{conversation_id}' not found.")

            conn.execute(
                """
                INSERT INTO messages (id, conversation_id, role, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (msg_id, conversation_id, role, content, now),
            )

            new_title = conv["title"]
            if role == "user" and conv["title"] == "New Chat":
                new_title = _make_title(content)

            conn.execute(
                """
                UPDATE conversations
                SET title = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_title, now, conversation_id),
            )

        return {
            "id": msg_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "created_at": now,
        }

    def clear_conversation(self, conversation_id: str) -> bool:
        """Delete all messages in a conversation and reset its title to 'New Chat'."""
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE conversations SET title = 'New Chat', updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            if cur.rowcount == 0:
                return False
            conn.execute(
                "DELETE FROM messages WHERE conversation_id = ?",
                (conversation_id,),
            )
            return True

    def delete_conversation(self, conversation_id: str) -> bool:
        """Delete a conversation and its messages. Returns True if deleted."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,),
            )
            return cur.rowcount > 0
