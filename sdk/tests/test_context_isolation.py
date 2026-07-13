import pytest
import asyncio
from unittest.mock import AsyncMock, patch
from llm_observe.instrumentation import instrument_openai
from llm_observe.context import trace, get_trace_id, _trace_id_var
import openai

async def concurrent_task(client, trace_id):
    # Set the trace_id manually for the context
    token = _trace_id_var.set(trace_id)
    try:
        # We'll assert the context is correct *inside* the task execution
        ctx_trace_id = get_trace_id()
        assert ctx_trace_id == trace_id
        
        # Simulate network delay
        await asyncio.sleep(0.05)
        
        # Verify it's still correct after await
        ctx_trace_id = get_trace_id()
        assert ctx_trace_id == trace_id
        
        # Call the SDK (it should pick up this trace_id)
        await client.chat.completions.create(
            model="gpt-4-turbo",
            messages=[{"role": "user", "content": f"Message for {trace_id}"}]
        )
        
        # Verify it's still correct after SDK call
        ctx_trace_id = get_trace_id()
        assert ctx_trace_id == trace_id
    finally:
        _trace_id_var.reset(token)

@pytest.mark.asyncio
async def test_contextvars_concurrency_isolation():
    """Simulate 10+ rapid concurrent asynchronous tasks and assert that contextvars 
    flawlessly isolates trace_id mappings with zero leakage."""
    
    # Reset global state to ensure instrument_openai actually patches the mock
    import llm_observe.instrumentation
    llm_observe.instrumentation._original_openai_create = None
    llm_observe.instrumentation._original_openai_async_create = None
    
    # We will mock openai.resources.chat.completions.AsyncCompletions.create
    with patch("openai.resources.chat.completions.AsyncCompletions.create", new_callable=AsyncMock) as mock_create:
        
        # Apply the monkey patch
        instrument_openai()
        
        with patch("llm_observe.processor.BatchSpanProcessor.push_span") as mock_push:
            # We need to initialize the global config so processor is available
            from llm_observe import init
            init(project_id="test", collector_endpoint="http://localhost")
            client = openai.AsyncOpenAI(api_key="test")
            
            tasks = []
            for i in range(20):
                trace_id = f"trace-{i}"
                tasks.append(concurrent_task(client, trace_id))
                
            # Run all 20 tasks concurrently
            await asyncio.gather(*tasks)
            
            # Verify exporter was called 20 times with 20 distinct trace_ids
            assert mock_push.call_count == 20
            
            captured_trace_ids = set()
            for call in mock_push.call_args_list:
                span = call[0][0]
                captured_trace_ids.add(span["trace_id"])
                
            assert len(captured_trace_ids) == 20
            for i in range(20):
                assert f"trace-{i}" in captured_trace_ids
