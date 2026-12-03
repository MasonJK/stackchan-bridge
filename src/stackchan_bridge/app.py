"""Loopback HTTP and WebSocket API for one selected conversation."""
from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from .robot import BehaviorState, robot_command

Provider = Literal["chatgpt_web", "codex", "claude_code", "demo"]
ID_PATTERN = re.compile(r"^[a-zA-Z0-9._:-]{1,160}$")
OBSERVATION_TIMEOUT = 25.0
WATCHDOG_INTERVAL = 1.0
WEB = Path(__file__).resolve().parents[2] / "web"
LEGACY_STATES = {"RESPONDING": "THINKING", "UNKNOWN": "IDLE", "ERROR": "IDLE"}


def normalize_state(value: object) -> object:
    return LEGACY_STATES.get(value, value) if isinstance(value, str) else value


InputState = Annotated[BehaviorState, BeforeValidator(normalize_state)]


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Provider
    conversation_id: str = Field(min_length=1, max_length=160)

    @field_validator("conversation_id")
    @classmethod
    def valid_id(cls, value: str) -> str:
        if not ID_PATTERN.fullmatch(value):
            raise ValueError("Invalid conversation ID")
        return value


class Selection(Target):
    observation_id: UUID | None = None


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: InputState


class Activity(Selection):
    state: InputState


class Bridge:
    """Apply events and publish snapshots on the server's single event loop."""

    def __init__(self) -> None:
        self.target: Target | None = None
        self.state: BehaviorState = "IDLE"
        self.updated_at = datetime.now(timezone.utc).isoformat()
        self.observation_id: UUID | None = None
        self.deadline: float | None = None
        self.subscribers: set[asyncio.Queue[dict]] = set()

    def snapshot(self) -> dict:
        return {
            "target": self.target.model_dump() if self.target else None,
            "state": self.state,
            "updated_at": self.updated_at,
            "behavior": robot_command(self.state),
        }

    def publish(self, state: BehaviorState) -> dict:
        self.state = state
        self.updated_at = datetime.now(timezone.utc).isoformat()
        data = self.snapshot()
        for queue in self.subscribers:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(data)
        return data

    def select(self, selection: Selection | None) -> dict:
        target = Target(
            provider=selection.provider, conversation_id=selection.conversation_id
        ) if selection else None
        if (target == self.target and self.observation_id is not None
                and selection is not None and selection.observation_id is None):
            return self.snapshot()
        self.target = target
        self.observation_id = selection.observation_id if selection else None
        self.deadline = None
        return self.publish("IDLE")

    def event(self, activity: Activity) -> dict:
        if self.target is None:
            return {"accepted": False, "reason": "no_target", **self.snapshot()}
        if (self.target.provider, self.target.conversation_id) != (
            activity.provider, activity.conversation_id
        ):
            return {"accepted": False, "reason": "not_selected", **self.snapshot()}
        if self.observation_id != activity.observation_id:
            return {"accepted": False, "reason": "wrong_observation", **self.snapshot()}
        if self.observation_id is not None:
            self.deadline = monotonic() + OBSERVATION_TIMEOUT
        data = self.publish(activity.state) if self.state != activity.state else self.snapshot()
        return {"accepted": True, **data}

    async def expire_observations(self) -> None:
        while True:
            await asyncio.sleep(WATCHDOG_INTERVAL)
            if self.deadline is not None and monotonic() >= self.deadline:
                self.deadline = None
                if self.state != "IDLE":
                    self.publish("IDLE")


def create_app() -> FastAPI:
    bridge = Bridge()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        watchdog = asyncio.create_task(bridge.expire_observations())
        try:
            yield
        finally:
            watchdog.cancel()
            with suppress(asyncio.CancelledError):
                await watchdog

    api = FastAPI(title="Stack-chan Bridge", version="0.1.0", lifespan=lifespan)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    api.state.bridge = bridge

    @api.get("/")
    async def dashboard() -> FileResponse:
        index_path = WEB / "index.html"
        if not index_path.exists():
            raise HTTPException(404, "Dashboard unavailable. Run in editable mode: pip install -e .")
        return FileResponse(index_path)

    @api.get("/simulator.js")
    async def simulator_script() -> FileResponse:
        return FileResponse(WEB / "simulator.js", media_type="text/javascript")

    @api.get("/api/health")
    async def health() -> dict:
        return {"ok": True, "mode": "local-only", "hardware_connected": False}

    @api.get("/api/state")
    async def get_state() -> dict:
        return bridge.snapshot()

    @api.post("/api/target")
    async def select_target(target: Selection) -> dict:
        return bridge.select(target)

    @api.delete("/api/target")
    async def disconnect() -> dict:
        return bridge.select(None)

    @api.post("/api/events")
    async def post_event(activity: Activity) -> dict:
        return bridge.event(activity)

    @api.post("/api/demo")
    async def preview(preview: Preview) -> dict:
        if bridge.target is None:
            bridge.select(Selection(provider="demo", conversation_id="demo"))
        if bridge.target.provider != "demo" or bridge.observation_id is not None:
            return {"accepted": False, "reason": "target_in_use", **bridge.snapshot()}
        return bridge.event(Activity(**bridge.target.model_dump(), state=preview.state))

    @api.websocket("/ws/state")
    async def stream_states(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        if origin is not None and origin != f"http://{ws.url.netloc}":
            await ws.close(code=1008)
            return
        await ws.accept()
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=1)
        bridge.subscribers.add(queue)
        queue.put_nowait(bridge.snapshot())

        async def send_updates() -> None:
            while True:
                await ws.send_json(await queue.get())

        sender = asyncio.create_task(send_updates())
        try:
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass
        except WebSocketDisconnect:
            pass
        finally:
            bridge.subscribers.discard(queue)
            sender.cancel()
            with suppress(asyncio.CancelledError, WebSocketDisconnect):
                await sender

    return api


app = create_app()
