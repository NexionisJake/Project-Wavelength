import asyncio
import os
import json
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
import redis.asyncio as redis_async
import logging

logger = logging.getLogger(__name__)

router = APIRouter()

REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
REDIS_PORT = os.getenv("REDIS_PORT", "6379")
redis_url = f"redis://{REDIS_HOST}:{REDIS_PORT}"

async def event_generator():
    r = redis_async.from_url(redis_url, decode_responses=True)
    pubsub = r.pubsub()
    await pubsub.subscribe("anomalies")
    logger.info("Subscribed to 'anomalies' Redis channel for SSE.")
    
    try:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message is not None:
                yield f"data: {message['data']}\n\n"
            else:
                # Keep connection alive
                yield ": keepalive\n\n"
            await asyncio.sleep(0.1)
    except asyncio.CancelledError:
        logger.info("Client disconnected from SSE stream.")
    finally:
        await pubsub.unsubscribe("anomalies")
        await pubsub.close()
        await r.aclose()

@router.get("/alerts")
async def alerts_stream():
    """SSE endpoint for real-time anomalies."""
    return StreamingResponse(
        event_generator(), 
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no" # For Nginx
        }
    )
