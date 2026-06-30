from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, Dict, Any
import uuid

class Span(BaseModel):
    # Identifiers
    span_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: str  # All spans in a single chain share this
    parent_span_id: Optional[str] = None  # None for root span
    
    # Organizational
    project_id: str  # Multi-tenant isolation
    
    # LLM-specific metadata
    model: str  # "gpt-4-turbo", "claude-3-sonnet", etc.
    endpoint: str  # "openai" or "anthropic"
    request_type: str  # "chat_completion", "embedding", etc.
    
    # Content references (NOT full text in Span)
    prompt_text_ref: Optional[str] = None  # Object store key
    response_text_ref: Optional[str] = None
    
    # Token accounting
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    
    # Timing (milliseconds for latency, unix seconds for absolute time)
    start_time: datetime
    end_time: datetime
    latency_ms: int  # Computed from end_time - start_time
    time_to_first_token_ms: Optional[int] = None  # For streaming
    
    # Cost (in USD)
    cost_usd: float  # Computed by enrichment worker
    
    # Status
    status: str  # "success" | "error" | "timeout"
    error_message: Optional[str] = None
    
    # Custom attributes (user-defined key-value pairs)
    attributes: Dict[str, Any] = Field(default_factory=dict)
    
    class Config:
        json_schema_extra = {
            "example": {
                "span_id": "abc123",
                "trace_id": "xyz789",
                "project_id": "proj_acme",
                "model": "gpt-4-turbo",
                "endpoint": "openai",
                "request_type": "chat_completion",
                "prompt_tokens": 150,
                "completion_tokens": 42,
                "total_tokens": 192,
                "start_time": "2026-06-30T16:21:24Z",
                "end_time": "2026-06-30T16:21:25Z",
                "latency_ms": 1240,
                "cost_usd": 0.0045,
                "status": "success"
            }
        }
