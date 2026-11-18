"""Local-only event broker: selects one conversation and forwards its activity.

This module does NOT access ChatGPT accounts or conversation APIs. External
adapters explicitly send state updates. No message text is stored or sent.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator

Provider = Literal["chatgpt_web", "codex", "claude_code", "demo"]
BehaviorState = Literal["IDLE", "THINKING", "RESPONDING", "WAITING_USER", "ERROR"]
ID_PATTERN = re.compile(r"^[a-zA-Z0-9._:-]{1,160}$")


class Target(BaseModel):
    provider: Provider
    conversation_id: str = Field(min_length=1, max_length=160)

    @field_validator("conversation_id")
    @classmethod
    def valid_id(cls, value: str) -> str:
        if not ID_PATTERN.fullmatch(value):
            raise ValueError("Invalid conversation ID")
        return value


class Activity(Target):
    state: BehaviorState


class Bridge:
    def __init__(self) -> None:
        self.target: Target | None = None
        self.state: BehaviorState = "IDLE"
        self.updated_at = datetime.now(timezone.utc).isoformat()
        self.clients: set[WebSocket] = set()
        self.lock = asyncio.Lock()

    def snapshot(self) -> dict:
        return {
            "target": self.target.model_dump() if self.target else None,
            "state": self.state,
            "updated_at": self.updated_at,
        }

    async def broadcast(self) -> None:
        data = self.snapshot()
        for client in tuple(self.clients):
            try:
                await client.send_json(data)
            except Exception:
                self.clients.discard(client)

    async def select(self, target: Target | None) -> dict:
        async with self.lock:
            self.target = target
            self.state = "IDLE"
            self.updated_at = datetime.now(timezone.utc).isoformat()
            await self.broadcast()
            return self.snapshot()

    async def event(self, activity: Activity) -> dict:
        async with self.lock:
            if self.target is None:
                return {"accepted": False, "reason": "no_target", **self.snapshot()}
            if (self.target.provider != activity.provider or
                self.target.conversation_id != activity.conversation_id):
                return {"accepted": False, "reason": "not_selected", **self.snapshot()}
            self.state = activity.state
            self.updated_at = datetime.now(timezone.utc).isoformat()
            await self.broadcast()
            return {"accepted": True, **self.snapshot()}


def create_app() -> FastAPI:
    api = FastAPI(title="Stack-chan Bridge", version="0.1.0")
    api.state.bridge = Bridge()
    index_path = Path(__file__).resolve().parents[2] / "web" / "index.html"

    @api.get("/", response_class=HTMLResponse)
    async def dashboard() -> HTMLResponse:
        if not index_path.exists():
            raise HTTPException(404, "Dashboard unavailable. Run in editable mode: pip install -e .")
        return HTMLResponse(index_path.read_text(encoding="utf-8"))

    @api.get("/api/health")
    async def health() -> dict:
        return {"ok": True, "mode": "local-only", "hardware_connected": False}

    @api.get("/api/state")
    async def get_state() -> dict:
        return api.state.bridge.snapshot()

    @api.post("/api/target")
    async def select_target(target: Target) -> dict:
        return await api.state.bridge.select(target)

    @api.delete("/api/target")
    async def disconnect() -> dict:
        return await api.state.bridge.select(None)

    @api.post("/api/events")
    async def post_event(activity: Activity) -> dict:
        return await api.state.bridge.event(activity)

    @api.websocket("/ws/state")
    async def stream_states(ws: WebSocket) -> None:
        await ws.accept()
        bridge: Bridge = api.state.bridge
        bridge.clients.add(ws)
        try:
            await ws.send_json(bridge.snapshot())
            while True:
                # WebSocket serves state updates; inbound data has no effect.
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            bridge.clients.discard(ws)

    return api


app = create_app()
