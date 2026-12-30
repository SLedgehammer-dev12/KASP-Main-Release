"""Logs Router for KASP Web API v1.

Provides REST and SSE log streaming directly from the thread-safe MemoryRingLogHandler.
"""

import asyncio
import json
import logging
from typing import Optional
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from kasp.api.auth import require_active_user, require_permission
from kasp.utils.logging_handler import get_memory_log_handler

router = APIRouter(prefix="/logs", tags=["logs"])

# İlk girişten önceki kayıtlar da tutulsun diye tampon sunucu açılırken bağlanır.
get_memory_log_handler()


@router.get("")
async def get_recent_logs(
    limit: int = Query(default=200, ge=1, le=1000),
    level: Optional[str] = None,
    current_user: dict = Depends(require_active_user),
):
    """Bellek içi ring buffer'dan son N log kaydını döner."""
    handler = get_memory_log_handler()
    return handler.get_logs(limit=limit, level=level)


@router.delete("")
async def clear_logs(current_user: dict = Depends(require_permission("delete"))):
    """Log tamponunu temizler."""
    handler = get_memory_log_handler()
    handler.clear()
    return {"message": "Log kayıtları temizlendi."}


@router.get("/stream")
async def stream_logs(current_user: dict = Depends(require_active_user)):
    """Server-Sent Events (SSE) ile anlık log akışı sağlar."""
    handler = get_memory_log_handler()

    async def event_generator():
        last_seq = handler.last_seq
        while True:
            for log_entry in handler.get_logs(limit=handler.capacity):
                if log_entry["seq"] > last_seq:
                    last_seq = log_entry["seq"]
                    yield f"data: {json.dumps(log_entry)}\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
