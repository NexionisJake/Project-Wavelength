import time
import uuid
from datetime import datetime, timezone
import tiktoken
from typing import Optional, Any, Dict

from llm_observe.context import get_trace_id, get_parent_span_id, get_project_id

# Originals for OpenAI (needed by test mocks)
_original_openai_create = None
_original_openai_async_create = None

# Originals for Anthropic (needed by test mocks)
_original_anthropic_create = None
_original_anthropic_async_create = None

def instrument_all() -> None:
    """Entrypoint to patch both OpenAI and Anthropic SDKs."""
    instrument_openai()
    instrument_anthropic()

def _extract_prompt_text(kwargs) -> str:
    """Safely extract prompt text from chat completion inputs."""
    messages = kwargs.get("messages")
    if messages is not None:
        if isinstance(messages, list):
            text_parts = []
            for m in messages:
                if isinstance(m, dict):
                    content = m.get("content", "")
                    if isinstance(content, str):
                        text_parts.append(content)
                    elif isinstance(content, list):
                        for part in content:
                            if isinstance(part, dict) and part.get("type") == "text":
                                text_parts.append(part.get("text", ""))
                elif hasattr(m, "content"):
                    text_parts.append(str(m.content))
            return "\n".join(text_parts)
        return str(messages)
    
    prompt = kwargs.get("prompt")
    if prompt is not None:
        if isinstance(prompt, list):
            return "\n".join([str(p) for p in prompt])
        return str(prompt)
        
    return ""

def _extract_response_text(response, endpoint: str) -> str:
    """Safely extract text content from standard API response objects."""
    if not response:
        return ""
    try:
        if endpoint == "openai":
            if hasattr(response, "choices") and response.choices:
                choice = response.choices[0]
                if hasattr(choice, "message") and choice.message:
                    return choice.message.content or ""
        elif endpoint == "anthropic":
            if hasattr(response, "content") and response.content:
                text_parts = []
                for block in response.content:
                    if hasattr(block, "text"):
                        text_parts.append(block.text)
                    elif isinstance(block, dict) and block.get("type") == "text":
                        text_parts.append(block.get("text", ""))
                return "\n".join(text_parts)
    except Exception:
        pass
    return ""

# ============================================================================
# OpenAI Patching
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
    
    prompt_text = _extract_prompt_text(kwargs)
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
            resp_content = _extract_response_text(response, "openai")
            if not completion_tokens and resp_content:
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
                "prompt": prompt_text,
                "response": resp_content,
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
                "prompt": prompt_text,
            }
            processor.push_span(span_payload)
            raise e
    else:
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
                "prompt": prompt_text,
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
                    
                    if hasattr(chunk, "choices") and chunk.choices:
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
                    "prompt": prompt_text,
                    "response": accumulated_text,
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
                    "prompt": prompt_text,
                    "response": accumulated_text,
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
    
    prompt_text = _extract_prompt_text(kwargs)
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

            resp_content = _extract_response_text(response, "openai")
            if not completion_tokens and resp_content:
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
                "prompt": prompt_text,
                "response": resp_content,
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
                "prompt": prompt_text,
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
                "prompt": prompt_text,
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

                    if hasattr(chunk, "choices") and chunk.choices:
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
                    "prompt": prompt_text,
                    "response": accumulated_text,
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
                    "prompt": prompt_text,
                    "response": accumulated_text,
                }
                processor.push_span(span_payload)
                raise e

        return async_stream_generator()

def instrument_openai() -> None:
    """Apply patching to OpenAI completions module."""
    try:
        import openai.resources.chat.completions as openai_completions
        global _original_openai_create, _original_openai_async_create

        if _original_openai_create is None:
            _original_openai_create = openai_completions.Completions.create
            openai_completions.Completions.create = _patched_openai_create

        if _original_openai_async_create is None:
            _original_openai_async_create = openai_completions.AsyncCompletions.create
            openai_completions.AsyncCompletions.create = _patched_openai_async_create
    except ImportError:
        pass

# ============================================================================
# Anthropic Patching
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
    
    prompt_text = _extract_prompt_text(kwargs)
    try:
        encoding = tiktoken.encoding_for_model("gpt-4")  # Claude fallback tokenizer
    except Exception:
        encoding = tiktoken.get_encoding("cl100k_base")
    prompt_tokens = len(encoding.encode(prompt_text))

    start_time = datetime.now(timezone.utc)

    if not stream:
        try:
            response = _original_anthropic_create(self, *args, **kwargs)
            end_time = datetime.now(timezone.utc)
            latency_ms = int((end_time - start_time).total_seconds() * 1000)

            # Retrieve actual token counts if provided by Anthropic
            usage = getattr(response, "usage", None)
            if usage:
                actual_prompt_tokens = getattr(usage, "input_tokens", prompt_tokens)
                completion_tokens = getattr(usage, "output_tokens", 0)
            else:
                actual_prompt_tokens = prompt_tokens
                completion_tokens = 0

            resp_content = _extract_response_text(response, "anthropic")
            if not completion_tokens and resp_content:
                completion_tokens = len(encoding.encode(resp_content))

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
                "prompt": prompt_text,
                "response": resp_content,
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
                "prompt": prompt_text,
            }
            processor.push_span(span_payload)
            raise e
    else:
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
                "prompt": prompt_text,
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
                    "prompt": prompt_text,
                    "response": accumulated_text,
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
                    "prompt": prompt_text,
                    "response": accumulated_text,
                }
                processor.push_span(span_payload)
                raise e

        return stream_generator()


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
    
    prompt_text = _extract_prompt_text(kwargs)
    try:
        encoding = tiktoken.encoding_for_model("gpt-4")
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

            resp_content = _extract_response_text(response, "anthropic")
            if not completion_tokens and resp_content:
                completion_tokens = len(encoding.encode(resp_content))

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
                "prompt": prompt_text,
                "response": resp_content,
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
                "prompt": prompt_text,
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
                "prompt": prompt_text,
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
                    "prompt": prompt_text,
                    "response": accumulated_text,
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
                    "prompt": prompt_text,
                    "response": accumulated_text,
                }
                processor.push_span(span_payload)
                raise e

        return async_anthropic_stream_generator()

def instrument_anthropic() -> None:
    """Apply patching to Anthropic messages module."""
    try:
        import anthropic.resources.messages as anthropic_messages
        global _original_anthropic_create, _original_anthropic_async_create

        if _original_anthropic_create is None:
            _original_anthropic_create = anthropic_messages.Messages.create
            anthropic_messages.Messages.create = _patched_anthropic_create

        if _original_anthropic_async_create is None:
            _original_anthropic_async_create = anthropic_messages.AsyncMessages.create
            anthropic_messages.AsyncMessages.create = _patched_anthropic_async_create
    except ImportError:
        pass
