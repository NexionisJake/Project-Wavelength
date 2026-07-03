from typing import Tuple, Optional
from llm_observe.context import trace
from llm_observe.processor import BatchSpanProcessor
from llm_observe.instrumentation import instrument_all

_project_id: Optional[str] = None
_processor: Optional[BatchSpanProcessor] = None

def init(project_id: str, collector_endpoint: str) -> None:
    """
    Initialize the LLM Observability SDK.
    
    Sets up the non-blockingBatchSpanProcessor and applies monkey-patching
    to OpenAI and Anthropic SDKs automatically.
    """
    global _project_id, _processor
    if _processor is not None:
        return  # Already initialized
    _project_id = project_id
    _processor = BatchSpanProcessor(collector_endpoint)
    
    # Auto-patch installed LLM libraries
    instrument_all()

def get_config() -> Tuple[Optional[str], Optional[BatchSpanProcessor]]:
    """Return the active configuration for monkey-patched clients."""
    return _project_id, _processor
