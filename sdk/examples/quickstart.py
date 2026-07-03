import os
import time
import logging
from unittest.mock import MagicMock

# Configure logging to see the traces in stdout
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

# Ensure fake key is set to allow importing/init of OpenAI client if key is missing
if not os.environ.get("OPENAI_API_KEY"):
    os.environ["OPENAI_API_KEY"] = "fake-key-for-local-demo"

# Mock OpenAI client completions BEFORE initializing llm-observe
# so that the SDK wraps our mocked function instead of the real API caller.
# This makes this example runnable out-of-the-box without network calls.
import openai.resources.chat.completions as completions_module

class MockChoiceMessage:
    content = "Mocked response: Agent execution step complete."
    role = "assistant"

class MockChoice:
    message = MockChoiceMessage()

class MockUsage:
    prompt_tokens = 12
    completion_tokens = 8
    total_tokens = 20

class MockResponse:
    choices = [MockChoice()]
    usage = MockUsage()

class MockChunkDelta:
    def __init__(self, content):
        self.content = content

class MockChunkChoice:
    def __init__(self, content):
        self.delta = MockChunkDelta(content)

class MockChunk:
    def __init__(self, content, usage=None):
        self.choices = [MockChunkChoice(content)]
        self.usage = usage

def mock_openai_create(self, *args, **kwargs):
    if kwargs.get("stream", False):
        def stream_generator():
            time.sleep(0.05)
            yield MockChunk("Mocked")
            time.sleep(0.05)
            yield MockChunk(" stream")
            time.sleep(0.05)
            yield MockChunk(" chunk")
            time.sleep(0.05)
            yield MockChunk(" payload.", MockUsage())
        return stream_generator()
    else:
        time.sleep(0.1)
        return MockResponse()

completions_module.Completions.create = mock_openai_create

# Import and initialize SDK
import llm_observe
from openai import OpenAI

# Initialize the SDK pointing to our local backend
# We use a dummy port to trigger local batch processor logging
llm_observe.init(
    project_id="quickstart-demo",
    collector_endpoint="http://127.0.0.1:8123/api/spans"
)

# Instantiate client
client = OpenAI()

def run_agent_workflow():
    print("\n--- Starting Traced Agent Workflow ---")
    
    # 1. Nesting calls within a parent trace
    with llm_observe.trace("agent-chain", project_id="quickstart-demo"):
        print("[Trace] Entered root span: 'agent-chain'")
        
        # First step in chain
        with llm_observe.trace("retrieve-context"):
            print("[Trace] Entered child span: 'retrieve-context'")
            # Simulate a blocking model call
            response = client.chat.completions.create(
                model="gpt-4-turbo",
                messages=[{"role": "user", "content": "Fetch context for task X."}],
                temperature=0.0
            )
            print(f"[LLM Response]: {response.choices[0].message.content}")
        
        # Second step in chain (streaming)
        with llm_observe.trace("generate-answer"):
            print("[Trace] Entered child span: 'generate-answer'")
            # Simulate a streaming model call
            stream = client.chat.completions.create(
                model="gpt-4-turbo",
                messages=[{"role": "user", "content": "Format context into answer."}],
                stream=True
            )
            
            print("[LLM Stream Output]: ", end="", flush=True)
            for chunk in stream:
                print(chunk.choices[0].delta.content, end="", flush=True)
            print()

    print("--- Traced Agent Workflow Complete ---\n")
    print("Waiting briefly for BatchSpanProcessor to flush spans to collector...")
    time.sleep(2.0)

if __name__ == "__main__":
    run_agent_workflow()
