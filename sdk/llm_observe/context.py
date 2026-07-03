import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional, Generator

# Context variables to hold trace and span identifiers for the current context.
_trace_id_var: ContextVar[Optional[str]] = ContextVar("trace_id", default=None)
_parent_span_id_var: ContextVar[Optional[str]] = ContextVar("parent_span_id", default=None)
_project_id_var: ContextVar[Optional[str]] = ContextVar("project_id", default=None)

def get_trace_id() -> Optional[str]:
    """Retrieve the active trace ID from the context."""
    return _trace_id_var.get()

def get_parent_span_id() -> Optional[str]:
    """Retrieve the active parent span ID from the context."""
    return _parent_span_id_var.get()

def get_project_id() -> Optional[str]:
    """Retrieve the active project ID from the context."""
    return _project_id_var.get()

@contextmanager
def trace(name: str, project_id: Optional[str] = None) -> Generator[None, None, None]:
    """
    Context manager to scope trace execution blocks and manage parent/child span relations.
    
    Generates a new trace_id if one is not present in the current async context,
    otherwise reuses the active trace_id and propagates the parent_span_id.
    """
    existing_trace_id = _trace_id_var.get()
    existing_parent_span_id = _parent_span_id_var.get()
    existing_project_id = _project_id_var.get()

    # Determine project ID: use parameter if provided, otherwise inherit from context.
    active_project_id = project_id or existing_project_id
    if not active_project_id:
        # Fallback if no project ID is provided or inherited.
        active_project_id = "default_project"

    new_span_id = str(uuid.uuid4())

    # Set up trace ID
    if existing_trace_id is None:
        # Root of a new trace
        trace_token = _trace_id_var.set(str(uuid.uuid4()))
        project_token = _project_id_var.set(active_project_id)
        parent_token = _parent_span_id_var.set(None)
    else:
        # Nested trace block: inherit trace ID
        trace_token = _trace_id_var.set(existing_trace_id)
        project_token = _project_id_var.set(active_project_id)
        parent_token = _parent_span_id_var.set(existing_parent_span_id)

    # Any LLM call within this block will have this block's new_span_id as its parent
    child_parent_token = _parent_span_id_var.set(new_span_id)

    try:
        yield
    finally:
        # Reset in reverse order of setting
        _parent_span_id_var.reset(child_parent_token)
        _parent_span_id_var.reset(parent_token)
        _project_id_var.reset(project_token)
        _trace_id_var.reset(trace_token)
