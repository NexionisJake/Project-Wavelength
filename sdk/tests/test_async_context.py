import asyncio
import pytest
from llm_observe.context import trace, get_trace_id

@pytest.mark.asyncio
async def test_async_context_isolation():
    """
    Assert that concurrent asyncio tasks running trace context blocks
    maintain completely isolated trace IDs without cross-contamination.
    """
    trace_ids = {}

    async def run_task(task_name: str, delay: float):
        with trace(task_name, project_id="test-async-isolation"):
            t_id = get_trace_id()
            assert t_id is not None
            trace_ids[task_name] = t_id
            
            # Yield control to allow interleaving of concurrent execution
            await asyncio.sleep(delay)
            
            # Verify the trace ID is still the same after resuming
            assert get_trace_id() == t_id

    # Run tasks concurrently (task-1 runs longer than task-2 to force interleaving)
    await asyncio.gather(
        run_task("task-1", 0.1),
        run_task("task-2", 0.02)
    )

    # Verify both tasks generated unique trace IDs
    assert len(trace_ids) == 2
    assert trace_ids["task-1"] != trace_ids["task-2"]
