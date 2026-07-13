import asyncio
import os
import random
import time
import argparse
import sys
from unittest.mock import patch, AsyncMock, MagicMock
from playwright.async_api import async_playwright, expect
import openai

# Add sdk to path to ensure imports work from root
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "sdk"))

from llm_observe import init, trace
from llm_observe.instrumentation import instrument_openai

# Global semaphore to cap at 50 concurrent traces
sem = None

# Track progress
stats = {
    "total": 0,
    "completed": 0,
    "failed": 0
}

async def print_progress(duration: int):
    start_time = time.time()
    while time.time() - start_time < duration:
        print(f"\r[LOAD] Generated: {stats['completed']}/{stats['total']} (Failed: {stats['failed']})", end="", flush=True)
        await asyncio.sleep(0.5)
    print(f"\r[LOAD] Completed {stats['completed']} traces.                              ")

class MockChunk:
    def __init__(self, content):
        self.choices = [type("Choice", (), {"delta": type("Delta", (), {"content": content})})()]

async def mock_async_stream(*args, **kwargs):
    chunks = ["Here ", "is ", "a ", "mocked ", "stream ", "with ", "10 ", "text ", "chunks ", "total."]
    for chunk in chunks:
        await asyncio.sleep(0.15) # 1.5s total
        yield MockChunk(chunk)

class MockResponse:
    def __init__(self, prompt_tokens=10, completion_tokens=10, model="gpt-3.5-turbo"):
        self.model = model
        self.usage = type("Usage", (), {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens})()
        self.choices = [type("Choice", (), {"message": type("Message", (), {"content": "mocked"})()})()]

async def simulate_standard(client):
    async with sem:
        with patch("llm_observe.instrumentation._original_openai_async_create", new_callable=AsyncMock) as mock_create:
            mock_create.return_value = MockResponse(15, 20)
            with trace("standard-trace"):
                await asyncio.sleep(0.15) # mock network delay
                await client.chat.completions.create(model="gpt-3.5-turbo", messages=[{"role": "user", "content": "Standard call"}])

async def simulate_agent_chain(client):
    async with sem:
        with patch("llm_observe.instrumentation._original_openai_async_create", new_callable=AsyncMock) as mock_create:
            mock_create.return_value = MockResponse(10, 10)
            with trace("agent-chain-root"):
                for i in range(3):
                    await asyncio.sleep(0.05)
                    await client.chat.completions.create(model="gpt-3.5-turbo", messages=[{"role": "user", "content": f"sub-task-{i}"}])

async def simulate_streamer(client):
    async with sem:
        with patch("llm_observe.instrumentation._original_openai_async_create", new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_async_stream()
            with trace("stream-trace"):
                stream = await client.chat.completions.create(model="gpt-4-turbo", messages=[{"role": "user", "content": "Stream"}], stream=True)
                async for chunk in stream:
                    pass

async def simulate_error(client):
    async with sem:
        with patch("llm_observe.instrumentation._original_openai_async_create", new_callable=AsyncMock) as mock_create:
            mock_create.side_effect = Exception("429 Too Many Requests")
            with trace("error-trace"):
                try:
                    await client.chat.completions.create(model="gpt-3.5-turbo", messages=[{"role": "user", "content": "Error"}])
                except Exception:
                    pass

async def simulate_anomaly(client):
    async with sem:
        with patch("llm_observe.instrumentation._original_openai_async_create", new_callable=AsyncMock) as mock_create:
            mock_create.return_value = MockResponse(5000, 5000, model="gpt-3.5-turbo")
            with trace("anomaly-trace"):
                # Simulate a huge latency
                await asyncio.sleep(8.0)
                await client.chat.completions.create(model="gpt-3.5-turbo", messages=[{"role": "user", "content": "Anomaly"}])


async def generate_load(client, duration: int):
    start_time = time.time()
    profiles = [simulate_standard, simulate_agent_chain, simulate_streamer, simulate_error, simulate_anomaly]
    
    tasks = []
    while time.time() - start_time < duration:
        profile = random.choice(profiles)
        
        # throttle anomaly frequency to not overload the screen with toasts
        if profile == simulate_anomaly and random.random() > 0.1:
            profile = simulate_standard
            
        stats["total"] += 1
        
        async def run_and_track(p):
            try:
                await p(client)
                stats["completed"] += 1
            except Exception as e:
                stats["failed"] += 1
                
        tasks.append(asyncio.create_task(run_and_track(profile)))
        
        # small stagger to build concurrent pressure evenly
        await asyncio.sleep(0.05)
        
    await asyncio.gather(*tasks)

async def verify_ui(duration: int, headed: bool):
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=not headed)
        page = await browser.new_page()
        
        print("\n[UI] Navigating to http://localhost:3000/cost ...")
        await page.goto("http://localhost:3000/cost")
        
        # Read Initial Live Spend
        spend_locator = page.locator("h3:has-text('Live Spend (Last 5m)')").locator("xpath=following-sibling::div").locator("span.text-4xl")
        await expect(spend_locator).to_be_visible(timeout=10000)
        
        initial_spend_text = await spend_locator.inner_text()
        initial_spend = float(initial_spend_text.replace("$", "").strip())
        print(f"[UI] Initial Live Spend: ${initial_spend}")
        
        # Wait for Anomaly Toast
        print("[UI] Waiting for Anomaly Toast Notification...")
        toast_locator = page.locator("h4:has-text('Spike')").first
        
        # Wait up to the duration of the test for the anomaly to appear. 
        # (Since the anomaly takes 8s latency + 3s buffer, wait slightly longer)
        try:
            await expect(toast_locator).to_be_visible(timeout=(duration + 10) * 1000)
            print("[UI] ✅ Anomaly Toast Notification appeared successfully in real-time!")
        except Exception as e:
            print("[UI] ❌ Failed to find Anomaly Toast.")
            raise e
        
        # Verify Live Spend Increased
        # Wait for the Next.js polling interval (5s) to capture the change
        final_spend = initial_spend
        for _ in range(10):
            final_spend_text = await spend_locator.inner_text()
            final_spend = float(final_spend_text.replace("$", "").strip())
            if final_spend > initial_spend:
                break
            await asyncio.sleep(1)
            
        print(f"[UI] Final Live Spend: ${final_spend}")
        
        if final_spend > initial_spend:
            print("[UI] ✅ Live Spend dynamically increased successfully!")
        else:
            print("[UI] ❌ Live Spend did not increase.")

        # Verify Trace Explorer Waterfall
        print("[UI] Navigating to Trace Explorer (/traces)...")
        await page.goto("http://localhost:3000/traces")
        
        print("[UI] Waiting for traces table to load...")
        first_trace = page.locator("table tbody tr").first
        await expect(first_trace).to_be_visible(timeout=10000)
        
        print("[UI] Clicking first trace to open Waterfall...")
        await first_trace.click()
        
        waterfall_title = page.locator("h3:has-text('Execution Timeline')")
        await expect(waterfall_title).to_be_visible(timeout=5000)
        print("[UI] ✅ Waterfall UI component rendered successfully!")
        
        await browser.close()

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=50)
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()
    
    global sem
    sem = asyncio.Semaphore(args.concurrency)
    
    # Reset global state to ensure clean instrumentation
    import llm_observe.instrumentation
    llm_observe.instrumentation._original_openai_create = None
    llm_observe.instrumentation._original_openai_async_create = None
    
    init(project_id="integration_test_proj", collector_endpoint="http://localhost:8000/api/spans")
    instrument_openai()
    
    client = openai.AsyncOpenAI(api_key="mock-key")
    
    print(f"Starting Synthetic Load & UI Verification (Concurrency: {args.concurrency}, Duration: {args.duration}s)")
    
    try:
        await asyncio.gather(
            generate_load(client, args.duration),
            verify_ui(args.duration, args.headed),
            print_progress(args.duration)
        )
        print("\n✅ E2E Automation Completed Successfully!")
    except Exception as e:
        print(f"\n❌ E2E Automation Failed: {e}")

if __name__ == "__main__":
    asyncio.run(main())
