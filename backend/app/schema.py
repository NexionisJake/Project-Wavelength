from pydantic import BaseModel, Field, field_validator, ConfigDict
from datetime import datetime
from typing import Optional, Dict, Any, Literal
from enum import Enum
import uuid

# ============================================================================
# Enums for Type Safety
# ============================================================================

class SpanStatus(str, Enum):
    """Enumeration of span completion statuses."""
    SUCCESS = "success"
    ERROR = "error"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    CANCELLED = "cancelled"

class LLMEndpoint(str, Enum):
    """Known LLM API providers."""
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    COHERE = "cohere"
    AZURE_OPENAI = "azure_openai"
    BEDROCK = "bedrock" 
    GROK = "grok"

class RequestType(str, Enum):
    """Types of LLM requests."""
    CHAT_COMPLETION = "chat_completion"
    COMPLETION = "completion"
    EMBEDDING = "embedding"
    IMAGE_GENERATION = "image_generation"
    MODERATION = "moderation"

# ============================================================================
# Span Schema with Validation
# ============================================================================

class Span(BaseModel):
    """
    A complete record of a single LLM API call.
    
    This is the canonical data contract used across SDK, ingest pipeline,
    and storage layers. Every field is intentional and validated.
    """
    
    # ========================================================================
    # Identifiers (Required, immutable)
    # ========================================================================
    span_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique identifier for this span (UUID)"
    )
    trace_id: str = Field(
        description="Unique identifier for the entire LLM call chain. "
                    "All spans in a multi-step agent belong to the same trace_id."
    )
    parent_span_id: Optional[str] = Field(
        default=None,
        description="The span_id of the parent span in the chain. "
                    "None for root spans (top-level LLM calls)."
    )
    
    # ========================================================================
    # Organizational Context (Required, used for filtering and isolation)
    # ========================================================================
    project_id: str = Field(
        description="Project identifier for multi-tenant isolation. "
                    "All queries filter by project_id; never aggregate across projects."
    )
    
    # ========================================================================
    # LLM-Specific Metadata (Required)
    # ========================================================================
    model: str = Field(
        description="Model identifier as reported by the API. "
                    "Examples: 'gpt-4-turbo', 'claude-3-sonnet', 'command-r-plus'. "
                    "Used for cost lookup and performance tracking."
    )
    endpoint: LLMEndpoint = Field(
        description="The API provider (enum). Determines SDKs, pricing, and error handling."
    )
    request_type: RequestType = Field(
        description="Type of LLM request. Affects how we parse and track the call."
    )
    
    # ========================================================================
    # Content References (Stored separately in object storage)
    # ========================================================================
    prompt_text_ref: Optional[str] = Field(
        default=None,
        description="Reference/path to prompt text in object storage (S3/MinIO). "
                    "Full text is NOT stored in Span to keep ClickHouse fast. "
                    "Example: 's3://bucket/prompts/span_id.txt'"
    )
    response_text_ref: Optional[str] = Field(
        default=None,
        description="Reference/path to response text in object storage. "
                    "Example: 's3://bucket/responses/span_id.txt'"
    )
    system_prompt_ref: Optional[str] = Field(
        default=None,
        description="Reference to system prompt if different from standard. Optional."
    )
    
    # ========================================================================
    # Token Accounting (Required, immutable once calculated)
    # ========================================================================
    prompt_tokens: int = Field(
        ge=0,  # Greater than or equal to 0
        description="Token count of the prompt sent to the API. "
                    "If not provided by the API (streaming), fallback tokenizer is used."
    )
    completion_tokens: int = Field(
        ge=0,
        description="Token count of the response from the API. "
                    "If not provided (streaming), fallback tokenizer is used."
    )
    total_tokens: int = Field(
        ge=0,
        description="Sum of prompt_tokens + completion_tokens. "
                    "Validated to ensure consistency."
    )
    
    # ========================================================================
    # Timing (Required, milliseconds and absolute time)
    # ========================================================================
    start_time: datetime = Field(
        description="ISO 8601 timestamp (UTC) when the API call began. "
                    "Used for ClickHouse partitioning and sorting."
    )
    end_time: datetime = Field(
        description="ISO 8601 timestamp (UTC) when the API call completed. "
                    "Must be >= start_time."
    )
    latency_ms: int = Field(
        ge=0,
        description="Total latency in milliseconds from start_time to end_time. "
                    "Computed: (end_time - start_time).total_seconds() * 1000"
    )
    time_to_first_token_ms: Optional[int] = Field(
        default=None,
        ge=0,
        description="Time in milliseconds until the first token arrived (for streaming only). "
                    "None for non-streaming calls. Key metric for perceived latency."
    )
    
    # ========================================================================
    # Cost Tracking (Computed by enrichment worker)
    # ========================================================================
    cost_usd: float = Field(
        default=0.0,
        ge=0.0,
        description="Cost of this call in USD. Computed by enrichment worker using "
                    "prompt_tokens, completion_tokens, and pricing config for the model."
    )
    
    # ========================================================================
    # Status and Error Tracking (Required)
    # ========================================================================
    status: SpanStatus = Field(
        description="Final status of the API call. "
                    "SUCCESS: completed normally. "
                    "ERROR: API returned an error. "
                    "TIMEOUT: call exceeded time limit. "
                    "RATE_LIMITED: rate limit hit. "
                    "CANCELLED: user cancelled or context aborted."
    )
    error_message: Optional[str] = Field(
        default=None,
        max_length=2048,
        description="If status != SUCCESS, the error message from the API or SDK. "
                    "Truncated to 2048 chars to avoid unbounded storage."
    )
    error_code: Optional[str] = Field(
        default=None,
        description="Provider-specific error code (e.g., 'rate_limit_exceeded', 'invalid_api_key'). "
                    "Helps bucket errors for alerting."
    )
    
    # ========================================================================
    # Custom Metadata (Application-specific, stored as JSON)
    # ========================================================================
    attributes: Dict[str, Any] = Field(
        default_factory=dict,
        description="Arbitrary key-value pairs for application-specific metadata. "
                    "Examples: {'user_id': 'user_123', 'session_id': 'sess_456', "
                    "'retry_count': 2}. Stored as JSON in ClickHouse."
    )
    
    # ========================================================================
    # Metadata for System Operation (Set by SDK or enrichment)
    # ========================================================================
    version: int = Field(
        default=1,
        ge=1,
        description="Schema version for forward compatibility. Current: 1. "
                    "Used by ClickHouse ReplacingMergeTree for deduplication."
    )
    
    # ========================================================================
    # Configuration
    # ========================================================================
    model_config = ConfigDict(
        use_enum_values=False,  # Keep enums as Enum objects internally (not strings)
        json_encoders={
            datetime: lambda v: v.isoformat(),
        },
        json_schema_extra={
            "example": {
                "span_id": "550e8400-e29b-41d4-a716-446655440000",
                "trace_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
                "parent_span_id": None,
                "project_id": "proj_acme",
                "model": "gpt-4-turbo",
                "endpoint": "openai",
                "request_type": "chat_completion",
                "prompt_text_ref": "s3://observability-bucket/prompts/550e8400-e29b-41d4-a716-446655440000.txt",
                "response_text_ref": "s3://observability-bucket/responses/550e8400-e29b-41d4-a716-446655440000.txt",
                "prompt_tokens": 150,
                "completion_tokens": 42,
                "total_tokens": 192,
                "start_time": "2026-06-30T16:21:24.123456Z",
                "end_time": "2026-06-30T16:21:25.363456Z",
                "latency_ms": 1240,
                "time_to_first_token_ms": 240,
                "cost_usd": 0.00456,
                "status": "success",
                "error_message": None,
                "error_code": None,
                "attributes": {
                    "user_id": "user_acme_123",
                    "session_id": "sess_abc456",
                    "retry_count": 0
                },
                "version": 1
            }
        }
    )
    
    # ========================================================================
    # Validation Rules (Pydantic validators)
    # ========================================================================
    
    @field_validator('total_tokens')
    @classmethod
    def validate_total_tokens(cls, v: int, info) -> int:
        """Ensure total_tokens = prompt_tokens + completion_tokens."""
        if 'prompt_tokens' in info.data and 'completion_tokens' in info.data:
            expected = info.data['prompt_tokens'] + info.data['completion_tokens']
            if v != expected:
                raise ValueError(
                    f"total_tokens ({v}) must equal prompt_tokens ({info.data['prompt_tokens']}) "
                    f"+ completion_tokens ({info.data['completion_tokens']}) = {expected}"
                )
        return v
    
    @field_validator('latency_ms')
    @classmethod
    def validate_latency(cls, v: int, info) -> int:
        """Ensure latency_ms matches end_time - start_time."""
        if 'start_time' in info.data and 'end_time' in info.data:
            start = info.data['start_time']
            end = info.data['end_time']
            expected_ms = int((end - start).total_seconds() * 1000)
            # Allow ±10ms tolerance for rounding
            if abs(v - expected_ms) > 10:
                raise ValueError(
                    f"latency_ms ({v}) does not match end_time - start_time ({expected_ms}). "
                    f"Difference: {v - expected_ms}ms"
                )
        return v
    
    @field_validator('end_time')
    @classmethod
    def validate_end_time(cls, v: datetime, info) -> datetime:
        """Ensure end_time >= start_time."""
        if 'start_time' in info.data:
            if v < info.data['start_time']:
                raise ValueError(
                    f"end_time ({v.isoformat()}) must be >= start_time ({info.data['start_time'].isoformat()})"
                )
        return v
    
    @field_validator('time_to_first_token_ms')
    @classmethod
    def validate_ttft(cls, v: Optional[int], info) -> Optional[int]:
        """Ensure time_to_first_token_ms <= latency_ms."""
        if v is not None and 'latency_ms' in info.data:
            if v > info.data['latency_ms']:
                raise ValueError(
                    f"time_to_first_token_ms ({v}) cannot exceed latency_ms ({info.data['latency_ms']})"
                )
        return v
    
    @field_validator('error_message')
    @classmethod
    def validate_error_message(cls, v: Optional[str], info) -> Optional[str]:
        """Ensure error_message is only set when status is not SUCCESS."""
        if v is not None and 'status' in info.data:
            if info.data['status'] == SpanStatus.SUCCESS:
                raise ValueError(
                    "error_message must be None when status is SUCCESS"
                )
        return v


# ============================================================================
# Helper Functions for Span Creation
# ============================================================================

def create_span(
    trace_id: str,
    project_id: str,
    model: str,
    endpoint: LLMEndpoint,
    request_type: RequestType,
    prompt_tokens: int,
    completion_tokens: int,
    start_time: datetime,
    end_time: datetime,
    status: SpanStatus = SpanStatus.SUCCESS,
    **kwargs
) -> Span:
    """
    Factory function to create a Span with automatic field computation.
    
    Computes: span_id, total_tokens, latency_ms, version.
    Raises ValidationError if any cross-field validation fails.
    """
    total_tokens = prompt_tokens + completion_tokens
    latency_ms = int((end_time - start_time).total_seconds() * 1000)
    
    return Span(
        trace_id=trace_id,
        project_id=project_id,
        model=model,
        endpoint=endpoint,
        request_type=request_type,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        start_time=start_time,
        end_time=end_time,
        latency_ms=latency_ms,
        status=status,
        **kwargs
    )


# ============================================================================
# Example Usage
# ============================================================================

if __name__ == "__main__":
    from datetime import datetime, timedelta
    
    # Example 1: Successful span
    now = datetime.utcnow()
    span = create_span(
        trace_id="trace_001",
        project_id="proj_acme",
        model="gpt-4-turbo",
        endpoint=LLMEndpoint.OPENAI,
        request_type=RequestType.CHAT_COMPLETION,
        prompt_tokens=100,
        completion_tokens=50,
        start_time=now,
        end_time=now + timedelta(milliseconds=1240),
        time_to_first_token_ms=240,
        cost_usd=0.00456,
        attributes={"user_id": "user_123"}
    )
    
    print("✓ Valid span created:")
    print(span.model_dump_json(indent=2))
    
    # Example 2: Error span
    error_span = create_span(
        trace_id="trace_002",
        project_id="proj_acme",
        model="gpt-4-turbo",
        endpoint=LLMEndpoint.OPENAI,
        request_type=RequestType.CHAT_COMPLETION,
        prompt_tokens=100,
        completion_tokens=0,
        start_time=now,
        end_time=now + timedelta(milliseconds=500),
        status=SpanStatus.RATE_LIMITED,
        error_message="Rate limit exceeded",
        error_code="rate_limit_exceeded",
        cost_usd=0.0  # No cost if rate limited
    )
    
    print("\n✓ Error span created:")
    print(error_span.model_dump_json(indent=2))
    
    # Example 3: Validation failure
    try:
        bad_span = Span(
            trace_id="trace_003",
            project_id="proj_acme",
            model="gpt-4",
            endpoint=LLMEndpoint.OPENAI,
            request_type=RequestType.CHAT_COMPLETION,
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=140,  # WRONG: should be 150
            start_time=now,
            end_time=now + timedelta(milliseconds=1000),
            latency_ms=1000,
            status=SpanStatus.SUCCESS
        )
    except Exception as e:
        print(f"\n✗ Validation failed (as expected):")
        print(f"  {e}")
