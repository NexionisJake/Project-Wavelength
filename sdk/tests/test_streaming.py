import time
import asyncio
import pytest
from unittest.mock import MagicMock
from openai import OpenAI, AsyncOpenAI

import llm_observe
from llm_observe.processor import BatchSpanProcessor

class MockSpanProcessor(BatchSpanProcessor):
    def __init__(self):
        self.spans = []
        self.running = True

    def push_span(self, span_data):
        self.spans.append(span_data)

    def shutdown(self, timeout=None):
        self.running = False

@pytest.fixture(autouse=True)
def setup_mock_sdk():
    """Reset SDK configuration and inject a mock BatchSpanProcessor."""
    llm_observe._processor = None
    llm_observe._project_id = None
    
    # Initialize SDK (which applies monkey-patches)
    llm_observe.init(project_id="test-streaming", collector_endpoint="http://localhost:8123")
    
    # Override the processor with a mock processor to record emitted spans locally
    mock_processor = MockSpanProcessor()
    llm_observe._processor = mock_processor
    return mock_processor

def test_sync_streaming_yield_through(setup_mock_sdk):
    """
    Verify that the monkey-patched sync Completions.create returns a generator,
    preserves chunk order and content, and emits the span upon completion.
    """
    mock_processor = setup_mock_sdk

    class MockChunkDelta:
        def __init__(self, content):
            self.content = content

    class MockChunkChoice:
        def __init__(self, content):
            self.delta = MockChunkDelta(content)

    class MockChunk:
        def __init__(self, content):
            self.choices = [MockChunkChoice(content)]

    def mock_stream(*args, **kwargs):
        time.sleep(0.04)  # TTFT delay
        yield MockChunk("Hello")
        time.sleep(0.04)  # remaining stream delay
        yield MockChunk(" World")

    # Patch OpenAI sync completions.create
    import llm_observe.instrumentation as instrumentation_mod
    original_create = instrumentation_mod._original_openai_create
    instrumentation_mod._original_openai_create = lambda self, *args, **kwargs: mock_stream()

    try:
        client = OpenAI(api_key="mock-key")
        
        # Trigger streaming call
        stream = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[{"role": "user", "content": "Run stream test"}],
            stream=True
        )

        # Before iterating, no spans should be emitted
        assert len(mock_processor.spans) == 0

        # Consume the stream
        chunks = list(stream)
        assert len(chunks) == 2
        assert chunks[0].choices[0].delta.content == "Hello"
        assert chunks[1].choices[0].delta.content == " World"

        # Verify span was generated and emitted correctly
        assert len(mock_processor.spans) == 1
        span = mock_processor.spans[0]
        assert span["status"] == "success"
        assert span["model"] == "gpt-3.5-turbo"
        assert span["endpoint"] == "openai"
        assert span["time_to_first_token_ms"] is not None
        assert span["time_to_first_token_ms"] >= 35
        assert span["latency_ms"] >= 75
        assert span["completion_tokens"] == 2  # "Hello World" is 2 tokens in cl100k_base
        
    finally:
        instrumentation_mod._original_openai_create = original_create


@pytest.mark.asyncio
async def test_async_streaming_yield_through(setup_mock_sdk):
    """
    Verify that the monkey-patched async AsyncCompletions.create returns an async generator,
    preserves chunk order, and emits the span upon completion.
    """
    mock_processor = setup_mock_sdk

    class MockChunkDelta:
        def __init__(self, content):
            self.content = content

    class MockChunkChoice:
        def __init__(self, content):
            self.delta = MockChunkDelta(content)

    class MockChunk:
        def __init__(self, content):
            self.choices = [MockChunkChoice(content)]

    async def mock_async_stream(*args, **kwargs):
        async def gen():
            await asyncio.sleep(0.04)  # TTFT delay
            yield MockChunk("Async")
            await asyncio.sleep(0.04)  # remaining delay
            yield MockChunk(" Yield")
        return gen()

    # Patch OpenAI async completions.create
    import llm_observe.instrumentation as instrumentation_mod
    original_async_create = instrumentation_mod._original_openai_async_create
    instrumentation_mod._original_openai_async_create = mock_async_stream

    try:
        client = AsyncOpenAI(api_key="mock-key")
        
        # Trigger streaming call
        stream = await client.chat.completions.create(
            model="gpt-4",
            messages=[{"role": "user", "content": "Run async stream test"}],
            stream=True
        )

        assert len(mock_processor.spans) == 0

        # Consume the async stream
        chunks = []
        async for chunk in stream:
            chunks.append(chunk)

        assert len(chunks) == 2
        assert chunks[0].choices[0].delta.content == "Async"
        assert chunks[1].choices[0].delta.content == " Yield"

        # Verify span was generated and emitted correctly
        assert len(mock_processor.spans) == 1
        span = mock_processor.spans[0]
        assert span["status"] == "success"
        assert span["model"] == "gpt-4"
        assert span["endpoint"] == "openai"
        assert span["time_to_first_token_ms"] is not None
        assert span["time_to_first_token_ms"] >= 35
        assert span["latency_ms"] >= 75
        assert span["completion_tokens"] == 2  # "Async Yield" is 2 tokens in cl100k_base
        
    finally:
        instrumentation_mod._original_openai_async_create = original_async_create
