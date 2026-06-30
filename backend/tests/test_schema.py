import pytest
from datetime import datetime, timedelta
from backend.app.schema import Span, LLMEndpoint, RequestType, SpanStatus, create_span

def test_span_validation_success():
    """Verify that a valid span can be created successfully using raw string enums."""
    now = datetime.now()
    span_data = {
        "trace_id": "trace-12345",
        "project_id": "project-abc",
        "model": "gpt-4-turbo",
        "endpoint": "openai",
        "request_type": "chat_completion",
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "total_tokens": 150,
        "start_time": now,
        "end_time": now + timedelta(milliseconds=500),
        "latency_ms": 500,
        "status": "success",
        "error_message": None
    }
    
    span = Span(**span_data)
    assert span.trace_id == "trace-12345"
    assert span.endpoint == LLMEndpoint.OPENAI
    assert span.status == SpanStatus.SUCCESS
    assert span.latency_ms == 500

def test_span_validation_failure_total_tokens():
    """Verify validation fails if total_tokens does not match sum of prompt and completion tokens."""
    now = datetime.now()
    with pytest.raises(ValueError, match="total_tokens .* must equal prompt_tokens .* \\+ completion_tokens"):
        Span(
            trace_id="trace-12345",
            project_id="project-abc",
            model="gpt-4-turbo",
            endpoint=LLMEndpoint.OPENAI,
            request_type=RequestType.CHAT_COMPLETION,
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=140,  # Invalid: should be 150
            start_time=now,
            end_time=now + timedelta(milliseconds=500),
            latency_ms=500,
            status=SpanStatus.SUCCESS
        )

def test_span_validation_failure_latency_mismatch():
    """Verify validation fails if latency_ms differs significantly from end_time - start_time."""
    now = datetime.now()
    with pytest.raises(ValueError, match="latency_ms .* does not match end_time - start_time"):
        Span(
            trace_id="trace-12345",
            project_id="project-abc",
            model="gpt-4-turbo",
            endpoint=LLMEndpoint.OPENAI,
            request_type=RequestType.CHAT_COMPLETION,
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
            start_time=now,
            end_time=now + timedelta(milliseconds=500),
            latency_ms=100,  # Mismatch: 100ms instead of 500ms
            status=SpanStatus.SUCCESS
        )

def test_span_validation_failure_end_time_before_start():
    """Verify validation fails if end_time is chronologically before start_time."""
    now = datetime.now()
    with pytest.raises(ValueError, match="end_time .* must be >= start_time"):
        Span(
            trace_id="trace-12345",
            project_id="project-abc",
            model="gpt-4-turbo",
            endpoint=LLMEndpoint.OPENAI,
            request_type=RequestType.CHAT_COMPLETION,
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
            start_time=now,
            end_time=now - timedelta(milliseconds=100),  # Before start_time
            latency_ms=0,
            status=SpanStatus.SUCCESS
        )

def test_span_validation_failure_ttft_exceeds_latency():
    """Verify validation fails if time_to_first_token_ms exceeds total latency."""
    now = datetime.now()
    with pytest.raises(ValueError, match="time_to_first_token_ms .* cannot exceed latency_ms"):
        Span(
            trace_id="trace-12345",
            project_id="project-abc",
            model="gpt-4-turbo",
            endpoint=LLMEndpoint.OPENAI,
            request_type=RequestType.CHAT_COMPLETION,
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
            start_time=now,
            end_time=now + timedelta(milliseconds=500),
            latency_ms=500,
            time_to_first_token_ms=600,  # TTFT (600ms) > Latency (500ms)
            status=SpanStatus.SUCCESS
        )

def test_span_validation_failure_error_message_on_success():
    """Verify validation fails if an error message is set when the status is SUCCESS."""
    now = datetime.now()
    with pytest.raises(ValueError, match="error_message must be None when status is SUCCESS"):
        Span(
            trace_id="trace-12345",
            project_id="project-abc",
            model="gpt-4-turbo",
            endpoint=LLMEndpoint.OPENAI,
            request_type=RequestType.CHAT_COMPLETION,
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
            start_time=now,
            end_time=now + timedelta(milliseconds=500),
            latency_ms=500,
            status=SpanStatus.SUCCESS,
            error_message="Oops, something broke!"  # Invalid for SUCCESS status
        )

def test_factory_create_span():
    """Verify that the factory helper function correctly computes derived fields."""
    now = datetime.now()
    span = create_span(
        trace_id="trace-555",
        project_id="project-xyz",
        model="claude-3-sonnet",
        endpoint=LLMEndpoint.ANTHROPIC,
        request_type=RequestType.CHAT_COMPLETION,
        prompt_tokens=80,
        completion_tokens=40,
        start_time=now,
        end_time=now + timedelta(milliseconds=750),
        status=SpanStatus.SUCCESS
    )
    
    assert span.total_tokens == 120
    assert span.latency_ms == 750
    assert span.span_id is not None
