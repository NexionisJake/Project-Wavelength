import queue
import threading
import time
import requests
import logging
from typing import List, Dict, Any

logger = logging.getLogger("llm_observe")

class BatchSpanProcessor:
    """
    Processor that queues spans and flushes them in batches asynchronously
    using a background daemon thread, ensuring LLM calls are never blocked.
    """
    def __init__(
        self,
        collector_endpoint: str,
        batch_size: int = 20,
        flush_interval_seconds: float = 1.0
    ):
        self.collector_endpoint = collector_endpoint
        self.batch_size = batch_size
        self.flush_interval_seconds = flush_interval_seconds
        
        self.queue: queue.Queue = queue.Queue()
        self.running = True
        
        # Start background worker thread
        self.worker_thread = threading.Thread(target=self._worker, daemon=True)
        self.worker_thread.start()

    def push_span(self, span_data: Dict[str, Any]) -> None:
        """Non-blocking queue push for spans."""
        if not self.running:
            return
        try:
            self.queue.put_nowait(span_data)
        except queue.Full:
            logger.warning("LLM Observe span queue is full. Dropping span.")

    def _worker(self) -> None:
        """Background loop retrieving spans and sending batches."""
        last_flush = time.time()
        batch: List[Dict[str, Any]] = []

        while self.running or not self.queue.empty():
            try:
                # Calculate remaining wait time before forced flush
                time_since_last_flush = time.time() - last_flush
                timeout = max(0.1, self.flush_interval_seconds - time_since_last_flush)
                
                try:
                    span = self.queue.get(timeout=timeout)
                    batch.append(span)
                    self.queue.task_done()
                except queue.Empty:
                    # Timeout reached; flush what we have
                    pass

                # Flush conditions
                is_batch_full = len(batch) >= self.batch_size
                is_interval_elapsed = (time.time() - last_flush) >= self.flush_interval_seconds
                should_flush = batch and (is_batch_full or is_interval_elapsed or not self.running)

                if should_flush:
                    self._flush_batch(batch)
                    batch = []
                    last_flush = time.time()

            except Exception as e:
                logger.error(f"Error in LLM Observe background worker: {e}", exc_info=True)

    def _flush_batch(self, batch: List[Dict[str, Any]]) -> None:
        """HTTP POST flush to collector endpoint, failing gracefully."""
        try:
            headers = {"Content-Type": "application/json"}
            # Ensure the endpoint path is clean
            url = self.collector_endpoint
            if not url.endswith("/spans") and not url.endswith("/spans/"):
                # Append standard API path if not already provided
                url = url.rstrip("/") + "/api/spans"
            
            response = requests.post(url, json=batch, headers=headers, timeout=5.0)
            if response.status_code >= 400:
                logger.error(f"Failed to export {len(batch)} spans: HTTP {response.status_code} - {response.text}")
        except Exception as e:
            logger.error(f"Failed to export {len(batch)} spans due to connection error: {e}")

    def shutdown(self, timeout: float = 2.0) -> None:
        """Gracefully stop processor, flushing remaining spans."""
        self.running = False
        # Block until worker thread exits or timeout occurs
        self.worker_thread.join(timeout=timeout)
