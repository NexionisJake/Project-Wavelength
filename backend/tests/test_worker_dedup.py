import pytest
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock
from app.worker.enrichment import process_span

@pytest.mark.asyncio
async def test_redis_deduplication():
    """Explicitly mock an SDK retry loop sending duplicate span_id packets to the 
    collector, ensuring the Redis filter halts double-counting."""
    
    mock_span = {
        "span_id": "test-dup-span-123",
        "trace_id": "test-trace",
        "project_id": "test-project",
        "model": "gpt-4-turbo",
        "endpoint": "openai",
        "request_type": "chat_completion",
        "latency_ms": 100,
        "prompt_tokens": 10,
        "completion_tokens": 10,
        "total_tokens": 20,
        "start_time": "2026-07-09T00:00:00Z",
        "end_time": "2026-07-09T00:00:00.100Z",
        "status": "success"
    }

    with patch("app.worker.enrichment.redis_client") as mock_redis:
        with patch("app.worker.enrichment.insert_spans") as mock_insert:
            with patch("app.worker.enrichment.s3_client") as mock_s3:
                # Custom side effect for redis_client.set
                processed = False
                def mock_set(*args, **kwargs):
                    nonlocal processed
                    if kwargs.get("nx") is True:
                        if not processed:
                            processed = True
                            return True
                        return False
                    return True
                
                mock_redis.set.side_effect = mock_set

                # 1. First ingestion attempt (success)
                process_span(mock_span)
    
                # Assert ClickHouse insert was called
                assert mock_insert.call_count == 1
                
                # 2. SDK Retry (duplicate span)
                process_span(mock_span)
                
                # Assert ClickHouse insert was NOT called again! (Should still be 1)
                assert mock_insert.call_count == 1
                
                # 3. Another Retry (duplicate span)
                process_span(mock_span)
                
                # Assert ClickHouse insert was NOT called again!
                assert mock_insert.call_count == 1
