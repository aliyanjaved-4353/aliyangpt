"""FastAPI backend server for AliyanGPT."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, AsyncIterator

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.ai_client import AIUpstreamError, generate_reply, stream_reply
from backend.config import (
    AIConfigError,
    FRONTEND_DIR,
    get_database_path,
    resolve_provider_settings,
)
from backend.database import ChatDatabase


class ChatRequest(BaseModel):
    """Payload for sending a user message."""

    message: str = Field(..., description="User prompt text")
    conversation_id: str | None = Field(
        default=None,
        description="Existing conversation ID; omit to start a new conversation",
    )


class CreateConversationRequest(BaseModel):
    """Optional payload for creating a conversation."""

    title: str = Field(default="New Chat")


def create_app(db_path: Path | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app = FastAPI(title="AliyanGPT API", version="1.0.0")
    db = ChatDatabase(db_path or get_database_path())
    app.state.db = db

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    async def health_check() -> dict[str, Any]:
        """Return server health and AI configuration status without exposing secrets."""
        try:
            cfg = resolve_provider_settings()
            return {
                "status": "ok",
                "configured": True,
                "provider": cfg.provider,
                "model": cfg.model,
            }
        except AIConfigError as exc:
            return {
                "status": "ok",
                "configured": False,
                "provider": None,
                "model": None,
                "detail": str(exc),
            }

    @app.get("/api/conversations")
    async def list_conversations() -> dict[str, Any]:
        """List saved conversations sorted by most recently updated."""
        return {"conversations": db.list_conversations()}

    @app.post("/api/conversations", status_code=201)
    async def create_conversation(
        body: CreateConversationRequest | None = None,
    ) -> dict[str, Any]:
        """Create a new conversation."""
        title = body.title if body else "New Chat"
        conv = db.create_conversation(title=title)
        return {"conversation": conv}

    @app.get("/api/conversations/{conversation_id}")
    async def get_conversation(conversation_id: str) -> dict[str, Any]:
        """Fetch a single conversation and its messages."""
        conv = db.get_conversation(conversation_id)
        if conv is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"conversation": conv}

    @app.post("/api/conversations/{conversation_id}/clear")
    async def clear_conversation(conversation_id: str) -> dict[str, Any]:
        """Clear all messages in a conversation."""
        if not db.clear_conversation(conversation_id):
            raise HTTPException(status_code=404, detail="Conversation not found.")
        conv = db.get_conversation(conversation_id)
        return {"conversation": conv}

    @app.delete("/api/conversations/{conversation_id}")
    async def delete_conversation(conversation_id: str) -> dict[str, bool]:
        """Delete a conversation permanently."""
        if not db.delete_conversation(conversation_id):
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"deleted": True}

    def _prepare_chat_turn(
        body: ChatRequest,
    ) -> tuple[str, str, list[dict[str, str]], bool]:
        prompt = body.message.strip()
        if not prompt:
            raise HTTPException(
                status_code=400,
                detail="Message cannot be empty. Please type a question.",
            )
        if len(prompt) > 32000:
            raise HTTPException(
                status_code=400,
                detail="Message is too long (maximum 32,000 characters).",
            )

        if body.conversation_id:
            existing = db.get_conversation(body.conversation_id)
            if existing is None:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            conv_id = existing["id"]
            history = [
                {"role": m["role"], "content": m["content"]}
                for m in existing["messages"]
            ]
            created_new = False
        else:
            conv_id = ""
            history = []
            created_new = True

        history.append({"role": "user", "content": prompt})
        return prompt, conv_id, history, created_new

    @app.post("/api/chat")
    async def chat(body: ChatRequest) -> dict[str, Any]:
        """Generate a complete AI response for a user message."""
        prompt, conv_id, history, created_new = _prepare_chat_turn(body)

        try:
            cfg = resolve_provider_settings()
            reply_text, _ = await generate_reply(history, settings=cfg)
        except AIConfigError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except AIUpstreamError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        if created_new:
            conv = db.create_conversation()
            conv_id = conv["id"]

        user_msg = db.add_message(conv_id, "user", prompt)
        assistant_msg = db.add_message(conv_id, "assistant", reply_text)
        updated_conv = db.get_conversation(conv_id)

        return {
            "conversation": updated_conv,
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "provider": cfg.provider,
            "model": cfg.model,
        }

    @app.post("/api/chat/stream")
    async def chat_stream(body: ChatRequest, request: Request) -> StreamingResponse:
        """Stream an AI response as Server-Sent Events (SSE)."""
        prompt, conv_id, history, created_new = _prepare_chat_turn(body)

        try:
            cfg = resolve_provider_settings()
        except AIConfigError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        async def event_generator() -> AsyncIterator[str]:
            chunks: list[str] = []
            try:
                async for delta in stream_reply(history, settings=cfg):
                    if await request.is_disconnected():
                        return
                    chunks.append(delta)
                    payload = json.dumps({"type": "delta", "content": delta})
                    yield f"data: {payload}\n\n"

                full_reply = "".join(chunks).strip()
                if not full_reply:
                    # Fallback to non-streaming call if provider yielded empty stream
                    full_reply, _ = await generate_reply(history, settings=cfg)
                    if full_reply:
                        payload = json.dumps({"type": "delta", "content": full_reply})
                        yield f"data: {payload}\n\n"

                target_conv_id = conv_id
                if created_new:
                    conv = db.create_conversation()
                    target_conv_id = conv["id"]

                user_msg = db.add_message(target_conv_id, "user", prompt)
                assistant_msg = db.add_message(target_conv_id, "assistant", full_reply)
                updated_conv = db.get_conversation(target_conv_id)

                done_payload = json.dumps(
                    {
                        "type": "done",
                        "conversation": updated_conv,
                        "user_message": user_msg,
                        "assistant_message": assistant_msg,
                        "provider": cfg.provider,
                        "model": cfg.model,
                    }
                )
                yield f"data: {done_payload}\n\n"
            except (AIConfigError, AIUpstreamError) as exc:
                err_payload = json.dumps({"type": "error", "detail": str(exc)})
                yield f"data: {err_payload}\n\n"
            except Exception as exc:
                err_payload = json.dumps(
                    {"type": "error", "detail": f"Unexpected server error: {exc}"}
                )
                yield f"data: {err_payload}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    # Serve frontend static assets and SPA index
    if FRONTEND_DIR.exists():
        app.mount(
            "/static",
            StaticFiles(directory=str(FRONTEND_DIR)),
            name="static",
        )

        @app.get("/", include_in_schema=False)
        async def serve_index() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "index.html")

    return app


app = create_app()


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("backend.main:app", host=host, port=port, reload=True)
