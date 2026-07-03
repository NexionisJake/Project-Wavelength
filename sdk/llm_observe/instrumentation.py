import time
import uuid
from datetime import datetime, timezone
import tiktoken
from typing import Optional, Any, Dict

from llm_observe.context import get_trace_id, get_parent_span_id, get_project_id

# Originals for OpenAI
_original_openai_create = None
_original_openai_async_create = None

# Originals for Anthropic
_original_anthropic_create = None
_original_anthropic_async_create = None

def instrument_all() -> None:
    """Entrypoint to patch both OpenAI and Anthropic SDKs."""
    instrument_openai()
    instrument_anthropic()

def instrument_openai() -> None:
    """Monkey-patch OpenAI client chat completions (sync and async)."""
    try:
        import openai.resources.chat.completions as openai_completions
        global _original_openai_create, _original_openai_async_create

        # Patch Sync
        if _original_openai_create is None:
            _original_openai_create = openai_completions.Completions.create
            openai_completions.Completions.create = _patched_openai_create

        # Patch Async
        if _original_openai_async_create is None:
            _original_openai_async_create = openai_completions.AsyncCompletions.create
            openai_completions.AsyncCompletions.create = _patched_openai_async_create
            
    except ImportError:
        pass  # OpenAI SDK not installed in user app

def instrument_anthropic() -> None:
    """Monkey-patch Anthropic client messages (sync and async)."""
    try:
        import anthropic.resources.messages as anthropic_messages
        global _original_anthropic_create, _original_anthropic_async_create

        # Patch Sync
        if _original_anthropic_create is None:
            _original_anthropic_create = anthropic_messages.Messages.create
            anthropic_messages.Messages.create = _patched_anthropic_create

        # Patch Async
        if _original_anthropic_async_create is None:
            _original_anthropic_async_create = anthropic_messages.AsyncMessages.create
            anthropic_messages.AsyncMessages.create = _patched_anthropic_async_create

    except ImportError:
        pass  # Anthropic SDK not installed in user app


# ============================================================================
# OpenAI Monkey-Patch Implementations
# ============================================================================

def _patched_openai_create(self, *args, **kwargs):
    global _original_openai_create
    from llm_observe import get_config
    project_id_cfg, processor = get_config()

    if not processor:
        return _original_openai_create(self, *args, **kwargs)

    trace_id = get_trace_id() or str(uuid.uuid4())
    parent_span_id = get_parent_span_id()
    project_id = get_project_id() or project_id_cfg or "default_project"

    model = kwargs.get("model", "unknown")
    stream = kwargs.get("stream", False)
    messages = kwargs.get("messages", [])

    # Estimate prompt tokens using tiktoken fallback
    prompt_text = "".join([m.get("content", "") for m in messages if isinstance(m.get("content"), str)])
    try:
        encoding = tiktoken.encoding_for_model(model)
    except Exception:
        encoding = tiktoken.get_encoding("cl100k_base")
    prompt_tokens = len(encoding.encode(prompt_text))

    start_time = datetime.now(timezone.utc)

    if not stream:
        try:
            response = _original_openai_create(self, *args, **kwargs)
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)

            # Retrieve actual token counts if provided
            usage = getattr(response, "usage", None)
            if usage:
                actual_prompt_tokens = getattr(usage, "prompt_tokens", prompt_tokens)
                completion_tokens = getattr(usage, "completion_tokens", 0)
            else:
                actual_prompt_tokens = prompt_tokens
                completion_tokens = 0

            # If token usage is missing, compute from response content
            if not completion_tokens and response.choices:
                resp_content = response.choices[0].message.content or ""
                completion_tokens = len(encoding.encode(resp_content))

            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "openai",
                "request_type": "chat_completion",
                "prompt_tokens": actual_prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": actual_prompt_tokens + completion_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "success",
                "attributes": {
                    "temperature": kwargs.get("temperature"),
                    "max_tokens": kwargs.get("max_tokens"),
                }
            }
            processor.push_span(span_payload)
            return response
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)
            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "openai",
                "request_type": "chat_completion",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 0,
                "total_tokens": prompt_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "error",
                "error_message": str(e),
                "error_code": type(e).__name__,
            }
            processor.push_span(span_payload)
            raise e
    else:
        # Streaming yield-through wrapper
        try:
            raw_stream = _original_openai_create(self, *args, **kwargs)
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)
            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "openai",
                "request_type": "chat_completion",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 0,
                "total_tokens": prompt_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "error",
                "error_message": str(e),
                "error_code": type(e).__name__,
            }
            processor.push_span(span_payload)
            raise e

        def stream_generator():
            accumulated_text = ""
            first_token_time = None
            actual_prompt_tokens = prompt_tokens
            completion_tokens = 0
            
            try:
                for chunk in raw_stream:
                    if first_token_time is None:
                        first_token_time = datetime.now(timezone.utc)
                    
                    if chunk.choices:
                        delta = chunk.choices[0].delta
                        content = getattr(delta, "content", "") or ""
                        accumulated_text += content

                    # Read token usage if modern SDK returns it
                    usage = getattr(chunk, "usage", None)
                    if usage:
                        actual_prompt_tokens = getattr(usage, "prompt_tokens", actual_prompt_tokens)
                        completion_tokens = getattr(usage, "completion_tokens", completion_tokens)
                    
                    yield chunk
                
                # Stream completed successfully
                end_time = datetime.now(timezone.utc)
                latency_ms = int((end_time - start_time).total_seconds() * 1000)
                ttft_ms = int((first_token_time - start_time).total_seconds() * 1000) if first_token_time else None
                
                if not completion_tokens:
                    completion_tokens = len(encoding.encode(accumulated_text))

                span_payload = {
                    "span_id": str(uuid.uuid4()),
                    "trace_id": trace_id,
                    "parent_span_id": parent_span_id,
                    "project_id": project_id,
                    "model": model,
                    "endpoint": "openai",
                    "request_type": "chat_completion",
                    "prompt_tokens": actual_prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": actual_prompt_tokens + completion_tokens,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "latency_ms": latency_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "status": "success",
                    "attributes": {
                        "temperature": kwargs.get("temperature"),
                        "max_tokens": kwargs.get("max_tokens"),
                    }
                }
                processor.push_span(span_payload)
            except Exception as e:
                end_time = datetime.now(timezone.utc)
                latency_ms = int((end_time - start_time).total_seconds() * 1000)
                ttft_ms = int((first_token_time - start_time).total_seconds() * 1000) if first_token_time else None
                if not completion_tokens:
                    completion_tokens = len(encoding.encode(accumulated_text))
                span_payload = {
                    "span_id": str(uuid.uuid4()),
                    "trace_id": trace_id,
                    "parent_span_id": parent_span_id,
                    "project_id": project_id,
                    "model": model,
                    "endpoint": "openai",
                    "request_type": "chat_completion",
                    "prompt_tokens": actual_prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": actual_prompt_tokens + completion_tokens,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "latency_ms": latency_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "status": "error",
                    "error_message": str(e),
                    "error_code": type(e).__name__,
                }
                processor.push_span(span_payload)
                raise e

        return stream_generator()


async def _patched_openai_async_create(self, *args, **kwargs):
    global _original_openai_async_create
    from llm_observe import get_config
    project_id_cfg, processor = get_config()

    if not processor:
        return await _original_openai_async_create(self, *args, **kwargs)

    trace_id = get_trace_id() or str(uuid.uuid4())
    parent_span_id = get_parent_span_id()
    project_id = get_project_id() or project_id_cfg or "default_project"

    model = kwargs.get("model", "unknown")
    stream = kwargs.get("stream", False)
    messages = kwargs.get("messages", [])

    prompt_text = "".join([m.get("content", "") for m in messages if isinstance(m.get("content"), str)])
    try:
        encoding = tiktoken.encoding_for_model(model)
    except Exception:
        encoding = tiktoken.get_encoding("cl100k_base")
    prompt_tokens = len(encoding.encode(prompt_text))

    start_time = datetime.now(timezone.utc)

    if not stream:
        try:
            response = await _original_openai_async_create(self, *args, **kwargs)
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)

            usage = getattr(response, "usage", None)
            if usage:
                actual_prompt_tokens = getattr(usage, "prompt_tokens", prompt_tokens)
                completion_tokens = getattr(usage, "completion_tokens", 0)
            else:
                actual_prompt_tokens = prompt_tokens
                completion_tokens = 0

            if not completion_tokens and response.choices:
                resp_content = response.choices[0].message.content or ""
                completion_tokens = len(encoding.encode(resp_content))

            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "openai",
                "request_type": "chat_completion",
                "prompt_tokens": actual_prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": actual_prompt_tokens + completion_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "success",
                "attributes": {
                    "temperature": kwargs.get("temperature"),
                    "max_tokens": kwargs.get("max_tokens"),
                }
            }
            processor.push_span(span_payload)
            return response
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)
            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "openai",
                "request_type": "chat_completion",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 0,
                "total_tokens": prompt_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "error",
                "error_message": str(e),
                "error_code": type(e).__name__,
            }
            processor.push_span(span_payload)
            raise e
    else:
        try:
            raw_stream = await _original_openai_async_create(self, *args, **kwargs)
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)
            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "openai",
                "request_type": "chat_completion",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 0,
                "total_tokens": prompt_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "error",
                "error_message": str(e),
                "error_code": type(e).__name__,
            }
            processor.push_span(span_payload)
            raise e

        async def async_stream_generator():
            accumulated_text = ""
            first_token_time = None
            actual_prompt_tokens = prompt_tokens
            completion_tokens = 0

            try:
                async for chunk in raw_stream:
                    if first_token_time is None:
                        first_token_time = datetime.now(timezone.utc)

                    if chunk.choices:
                        delta = chunk.choices[0].delta
                        content = getattr(delta, "content", "") or ""
                        accumulated_text += content

                    usage = getattr(chunk, "usage", None)
                    if usage:
                        actual_prompt_tokens = getattr(usage, "prompt_tokens", actual_prompt_tokens)
                        completion_tokens = getattr(usage, "completion_tokens", completion_tokens)

                    yield chunk

                end_time = datetime.now(timezone.utc)
                latency_ms = int((end_time - start_time).total_seconds() * 1000)
                ttft_ms = int((first_token_time - start_time).total_seconds() * 1000) if first_token_time else None

                if not completion_tokens:
                    completion_tokens = len(encoding.encode(accumulated_text))

                span_payload = {
                    "span_id": str(uuid.uuid4()),
                    "trace_id": trace_id,
                    "parent_span_id": parent_span_id,
                    "project_id": project_id,
                    "model": model,
                    "endpoint": "openai",
                    "request_type": "chat_completion",
                    "prompt_tokens": actual_prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": actual_prompt_tokens + completion_tokens,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "latency_ms": latency_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "status": "success",
                    "attributes": {
                        "temperature": kwargs.get("temperature"),
                        "max_tokens": kwargs.get("max_tokens"),
                    }
                }
                processor.push_span(span_payload)
            except Exception as e:
                end_time = datetime.now(timezone.utc)
                latency_ms = int((end_time - start_time).total_seconds() * 1000)
                ttft_ms = int((first_token_time - start_time).total_seconds() * 1000) if first_token_time else None
                if not completion_tokens:
                    completion_tokens = len(encoding.encode(accumulated_text))
                span_payload = {
                    "span_id": str(uuid.uuid4()),
                    "trace_id": trace_id,
                    "parent_span_id": parent_span_id,
                    "project_id": project_id,
                    "model": model,
                    "endpoint": "openai",
                    "request_type": "chat_completion",
                    "prompt_tokens": actual_prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": actual_prompt_tokens + completion_tokens,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "latency_ms": latency_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "status": "error",
                    "error_message": str(e),
                    "error_code": type(e).__name__,
                }
                processor.push_span(span_payload)
                raise e

        return async_stream_generator()


# ============================================================================
# Anthropic Monkey-Patch Implementations
# ============================================================================

def _patched_anthropic_create(self, *args, **kwargs):
    global _original_anthropic_create
    from llm_observe import get_config
    project_id_cfg, processor = get_config()

    if not processor:
        return _original_anthropic_create(self, *args, **kwargs)

    trace_id = get_trace_id() or str(uuid.uuid4())
    parent_span_id = get_parent_span_id()
    project_id = get_project_id() or project_id_cfg or "default_project"

    model = kwargs.get("model", "unknown")
    stream = kwargs.get("stream", False)

    # Anthropic message formats messages as objects/dicts
    messages = kwargs.get("messages", [])
    prompt_text = ""
    for m in messages:
        content = m.get("content", "")
        if isinstance(content, str):
            prompt_text += content
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    prompt_text += block.get("text", "")

    # Claude 3 tokens are estimated using cl100k_base equivalent
    try:
        encoding = tiktoken.get_encoding("cl100k_base")
    except Exception:
        encoding = tiktoken.get_encoding("cl100k_base")
    prompt_tokens = len(encoding.encode(prompt_text))

    start_time = datetime.now(timezone.utc)

    if not stream:
        try:
            response = _original_anthropic_create(self, *args, **kwargs)
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)

            # Retrieve usage
            usage = getattr(response, "usage", None)
            if usage:
                actual_prompt_tokens = getattr(usage, "input_tokens", prompt_tokens)
                completion_tokens = getattr(usage, "output_tokens", 0)
            else:
                actual_prompt_tokens = prompt_tokens
                completion_tokens = 0

            # Safe-fallback calculation if output_tokens missing
            if not completion_tokens and getattr(response, "content", None):
                resp_text = "".join([b.text for b in response.content if getattr(b, "type", "") == "text"])
                completion_tokens = len(encoding.encode(resp_text))

            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "anthropic",
                "request_type": "chat_completion",
                "prompt_tokens": actual_prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": actual_prompt_tokens + completion_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "success",
                "attributes": {
                    "temperature": kwargs.get("temperature"),
                    "max_tokens": kwargs.get("max_tokens"),
                }
            }
            processor.push_span(span_payload)
            return response
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)
            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "anthropic",
                "request_type": "chat_completion",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 0,
                "total_tokens": prompt_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "error",
                "error_message": str(e),
                "error_code": type(e).__name__,
            }
            processor.push_span(span_payload)
            raise e
    else:
        # Anthropic streaming wrapper
        try:
            raw_stream = _original_anthropic_create(self, *args, **kwargs)
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)
            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "anthropic",
                "request_type": "chat_completion",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 0,
                "total_tokens": prompt_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "error",
                "error_message": str(e),
                "error_code": type(e).__name__,
            }
            processor.push_span(span_payload)
            raise e

        def anthropic_stream_generator():
            accumulated_text = ""
            first_token_time = None
            actual_prompt_tokens = prompt_tokens
            completion_tokens = 0

            try:
                for chunk in raw_stream:
                    if first_token_time is None:
                        first_token_time = datetime.now(timezone.utc)

                    # Extract Anthropic event type
                    event_type = getattr(chunk, "type", "")
                    
                    if event_type == "content_block_delta" and hasattr(chunk, "delta"):
                        accumulated_text += getattr(chunk.delta, "text", "")
                    elif event_type == "message_delta" and hasattr(chunk, "usage"):
                        # Output tokens count returned at the end of the stream
                        completion_tokens = getattr(chunk.usage, "output_tokens", completion_tokens)
                    elif event_type == "message_start" and hasattr(chunk, "message"):
                        # Input tokens count returned at message start
                        usage = getattr(chunk.message, "usage", None)
                        if usage:
                            actual_prompt_tokens = getattr(usage, "input_tokens", actual_prompt_tokens)

                    yield chunk

                end_time = datetime.now(timezone.utc)
                latency_ms = int((end_time - start_time).total_seconds() * 1000)
                ttft_ms = int((first_token_time - start_time).total_seconds() * 1000) if first_token_time else None

                if not completion_tokens:
                    completion_tokens = len(encoding.encode(accumulated_text))

                span_payload = {
                    "span_id": str(uuid.uuid4()),
                    "trace_id": trace_id,
                    "parent_span_id": parent_span_id,
                    "project_id": project_id,
                    "model": model,
                    "endpoint": "anthropic",
                    "request_type": "chat_completion",
                    "prompt_tokens": actual_prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": actual_prompt_tokens + completion_tokens,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "latency_ms": latency_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "status": "success",
                    "attributes": {
                        "temperature": kwargs.get("temperature"),
                        "max_tokens": kwargs.get("max_tokens"),
                    }
                }
                processor.push_span(span_payload)
            except Exception as e:
                end_time = datetime.now(timezone.utc)
                latency_ms = int((end_time - start_time).total_seconds() * 1000)
                ttft_ms = int((first_token_time - start_time).total_seconds() * 1000) if first_token_time else None
                if not completion_tokens:
                    completion_tokens = len(encoding.encode(accumulated_text))
                span_payload = {
                    "span_id": str(uuid.uuid4()),
                    "trace_id": trace_id,
                    "parent_span_id": parent_span_id,
                    "project_id": project_id,
                    "model": model,
                    "endpoint": "anthropic",
                    "request_type": "chat_completion",
                    "prompt_tokens": actual_prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": actual_prompt_tokens + completion_tokens,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "latency_ms": latency_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "status": "error",
                    "error_message": str(e),
                    "error_code": type(e).__name__,
                }
                processor.push_span(span_payload)
                raise e

        return anthropic_stream_generator()


async def _patched_anthropic_async_create(self, *args, **kwargs):
    global _original_anthropic_async_create
    from llm_observe import get_config
    project_id_cfg, processor = get_config()

    if not processor:
        return await _original_anthropic_async_create(self, *args, **kwargs)

    trace_id = get_trace_id() or str(uuid.uuid4())
    parent_span_id = get_parent_span_id()
    project_id = get_project_id() or project_id_cfg or "default_project"

    model = kwargs.get("model", "unknown")
    stream = kwargs.get("stream", False)

    messages = kwargs.get("messages", [])
    prompt_text = ""
    for m in messages:
        content = m.get("content", "")
        if isinstance(content, str):
            prompt_text += content
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    prompt_text += block.get("text", "")

    try:
        encoding = tiktoken.get_encoding("cl100k_base")
    except Exception:
        encoding = tiktoken.get_encoding("cl100k_base")
    prompt_tokens = len(encoding.encode(prompt_text))

    start_time = datetime.now(timezone.utc)

    if not stream:
        try:
            response = await _original_anthropic_async_create(self, *args, **kwargs)
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)

            usage = getattr(response, "usage", None)
            if usage:
                actual_prompt_tokens = getattr(usage, "input_tokens", prompt_tokens)
                completion_tokens = getattr(usage, "output_tokens", 0)
            else:
                actual_prompt_tokens = prompt_tokens
                completion_tokens = 0

            if not completion_tokens and getattr(response, "content", None):
                resp_text = "".join([b.text for b in response.content if getattr(b, "type", "") == "text"])
                completion_tokens = len(encoding.encode(resp_text))

            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "anthropic",
                "request_type": "chat_completion",
                "prompt_tokens": actual_prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": actual_prompt_tokens + completion_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "success",
                "attributes": {
                    "temperature": kwargs.get("temperature"),
                    "max_tokens": kwargs.get("max_tokens"),
                }
            }
            processor.push_span(span_payload)
            return response
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)
            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "anthropic",
                "request_type": "chat_completion",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 0,
                "total_tokens": prompt_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "error",
                "error_message": str(e),
                "error_code": type(e).__name__,
            }
            processor.push_span(span_payload)
            raise e
    else:
        try:
            raw_stream = await _original_anthropic_async_create(self, *args, **kwargs)
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)
            span_payload = {
                "span_id": str(uuid.uuid4()),
                "trace_id": trace_id,
                "parent_span_id": parent_span_id,
                "project_id": project_id,
                "model": model,
                "endpoint": "anthropic",
                "request_type": "chat_completion",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 0,
                "total_tokens": prompt_tokens,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "latency_ms": latency_ms,
                "status": "error",
                "error_message": str(e),
                "error_code": type(e).__name__,
            }
            processor.push_span(span_payload)
            raise e

        async def async_anthropic_stream_generator():
            accumulated_text = ""
            first_token_time = None
            actual_prompt_tokens = prompt_tokens
            completion_tokens = 0

            try:
                async for chunk in raw_stream:
                    if first_token_time is None:
                        first_token_time = datetime.now(timezone.utc)

                    event_type = getattr(chunk, "type", "")
                    
                    if event_type == "content_block_delta" and hasattr(chunk, "delta"):
                        accumulated_text += getattr(chunk.delta, "text", "")
                    elif event_type == "message_delta" and hasattr(chunk, "usage"):
                        completion_tokens = getattr(chunk.usage, "output_tokens", completion_tokens)
                    elif event_type == "message_start" and hasattr(chunk, "message"):
                        usage = getattr(chunk.message, "usage", None)
                        if usage:
                            actual_prompt_tokens = getattr(usage, "input_tokens", actual_prompt_tokens)

                    yield chunk

                end_time = datetime.now(timezone.utc)
                latency_ms = int((end_time - start_time).total_seconds() * 1000)
                ttft_ms = int((first_token_time - start_time).total_seconds() * 1000) if first_token_time else None

                if not completion_tokens:
                    completion_tokens = len(encoding.encode(accumulated_text))

                span_payload = {
                    "span_id": str(uuid.uuid4()),
                    "trace_id": trace_id,
                    "parent_span_id": parent_span_id,
                    "project_id": project_id,
                    "model": model,
                    "endpoint": "anthropic",
                    "request_type": "chat_completion",
                    "prompt_tokens": actual_prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": actual_prompt_tokens + completion_tokens,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "latency_ms": latency_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "status": "success",
                    "attributes": {
                        "temperature": kwargs.get("temperature"),
                        "max_tokens": kwargs.get("max_tokens"),
                    }
                }
                processor.push_span(span_payload)
            except Exception as e:
                end_time = datetime.now(timezone.utc)
                latency_ms = int((end_time - start_time).total_seconds() * 1000)
                ttft_ms = int((first_token_time - start_time).total_seconds() * 1000) if first_token_time else None
                if not completion_tokens:
                    completion_tokens = len(encoding.encode(accumulated_text))
                span_payload = {
                    "span_id": str(uuid.uuid4()),
                    "trace_id": trace_id,
                    "parent_span_id": parent_span_id,
                    "project_id": project_id,
                    "model": model,
                    "endpoint": "anthropic",
                    "request_type": "chat_completion",
                    "prompt_tokens": actual_prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": actual_prompt_tokens + completion_tokens,
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "latency_ms": latency_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "status": "error",
                    "error_message": str(e),
                    "error_code": type(e).__name__,
                }
                processor.push_span(span_payload)
                raise e

        return async_anthropic_stream_generator()
