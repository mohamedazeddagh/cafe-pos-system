"""In-process WebSocket broadcast for realtime café events (LAN, single server)."""
import asyncio
import json

from fastapi import WebSocket


class EventHub:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._clients.add(websocket)
        self._loop = asyncio.get_running_loop()

    def disconnect(self, websocket: WebSocket) -> None:
        self._clients.discard(websocket)

    async def broadcast(self, event_type: str, payload: dict) -> None:
        message = json.dumps({"type": event_type, "payload": payload})
        dead = []
        for client in list(self._clients):
            try:
                await client.send_text(message)
            except Exception:
                dead.append(client)
        for client in dead:
            self.disconnect(client)

    def publish(self, event_type: str, payload: dict) -> None:
        """Fire-and-forget publish from sync route handlers (threadpool threads
        have no running loop, so hop onto the loop captured at connect time)."""
        if not self._clients:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            loop.create_task(self.broadcast(event_type, payload))
        elif self._loop is not None and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self.broadcast(event_type, payload), self._loop
            )


hub = EventHub()
