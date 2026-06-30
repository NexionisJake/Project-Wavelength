from datetime import datetime
from backend.app.schema import Span

def test_span_validation():
    # Valid span data
    span_data = {
        "trace_id": "trace-12345",
        "project_id": "project-abc",
        "model": "gpt-4-turbo",
        "endpoint": "openai",
        "request_type": "chat_completion",
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "total_tokens": 150,
        "start_time": datetime.utcnow(),
        "end_time": datetime.utcnow(),
        "latency_ms": 500,
        "cost_usd": 0.0025,
        "status": "success"
    }
    
    span = Span(**span_data)
    assert span.trace_id == "trace-12345"
    assert span.project_id == "project-abc"
    assert span.model == "gpt-4-turbo"
    assert span.prompt_tokens == 100
    assert span.completion_tokens == 50
    assert span.total_tokens == 150
    assert span.latency_ms == 500
    assert span.cost_usd == 0.0025
    assert span.status == "success"
    assert span.span_id is not None
