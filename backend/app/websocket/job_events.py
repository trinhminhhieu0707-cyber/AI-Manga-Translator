import asyncio
from typing import Dict, Set
from fastapi import WebSocket, WebSocketDisconnect

from app.core.logging import get_logger

logger = get_logger("websocket.job_events")


class JobEventManager:
    def __init__(self):
        self._active_connections: Dict[str, Set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, job_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            if job_id not in self._active_connections:
                self._active_connections[job_id] = set()
            self._active_connections[job_id].add(websocket)
        logger.info(f"WebSocket client connected to job {job_id}")

    async def disconnect(self, job_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            if job_id in self._active_connections:
                self._active_connections[job_id].discard(websocket)
                if not self._active_connections[job_id]:
                    del self._active_connections[job_id]
        logger.info(f"WebSocket client disconnected from job {job_id}")

    async def broadcast(self, job_id: str, data: dict) -> None:
        async with self._lock:
            connections = list(self._active_connections.get(job_id, []))

        for connection in connections:
            try:
                await connection.send_json(data)
            except Exception as e:
                logger.warning(f"Failed to send message on WebSocket for job {job_id}: {e}")
                await self.disconnect(job_id, connection)


# Global singleton instance
job_event_manager = JobEventManager()

