import assert from 'assert';

function calculateWaterfallMetrics(spans) {
  const sortedSpans = [...spans].sort((a, b) => new Date(a.start_time).getTime() - new Date(b.start_time).getTime());
  
  if (sortedSpans.length === 0) return [];

  const rootStart = new Date(sortedSpans[0].start_time).getTime();
  const rootEnd = Math.max(...sortedSpans.map(s => new Date(s.end_time).getTime()));
  const rootDuration = rootEnd - rootStart;

  return sortedSpans.map(span => {
    const childStart = new Date(span.start_time).getTime();
    const childEnd = new Date(span.end_time).getTime();
    const childDuration = childEnd - childStart;
    
    let offsetPct = 0;
    let widthPct = 0;
    
    if (rootDuration > 0) {
      offsetPct = ((childStart - rootStart) / rootDuration) * 100;
      widthPct = (childDuration / rootDuration) * 100;
    }
    
    if (widthPct < 0.5) widthPct = 0.5;
    if (offsetPct + widthPct > 100) widthPct = 100 - offsetPct;

    return { span_id: span.span_id, offsetPct, widthPct };
  });
}

function runTests() {
  console.log("Running Waterfall Time Math Validation...");
  
  const testSpans = [
    {
      span_id: "root",
      start_time: "2026-07-09T10:00:00Z",
      end_time: "2026-07-09T10:00:10Z" // 10 seconds total duration
    },
    {
      span_id: "child-1",
      start_time: "2026-07-09T10:00:02Z", // Starts at 2s (20%)
      end_time: "2026-07-09T10:00:04Z"   // Duration 2s (20%)
    },
    {
      span_id: "child-2-fast",
      start_time: "2026-07-09T10:00:05Z", // Starts at 5s (50%)
      end_time: "2026-07-09T10:00:05.01Z" // Duration 0.01s (0.1% -> bumped to 0.5%)
    },
    {
      span_id: "child-3-overflow",
      start_time: "2026-07-09T10:00:09Z", // Starts at 9s (90%)
      end_time: "2026-07-09T10:00:10Z"   // Duration 1s (10%)
    }
  ];

  const results = calculateWaterfallMetrics(testSpans);
  
  // Root span should be 0% offset, 100% width
  assert.strictEqual(results[0].span_id, "root");
  assert.strictEqual(results[0].offsetPct, 0);
  assert.strictEqual(results[0].widthPct, 100);

  // Child 1 should be 20% offset, 20% width
  assert.strictEqual(results[1].span_id, "child-1");
  assert.strictEqual(results[1].offsetPct, 20);
  assert.strictEqual(results[1].widthPct, 20);

  // Child 2 should be bumped to minimum 0.5% width
  assert.strictEqual(results[2].span_id, "child-2-fast");
  assert.strictEqual(results[2].offsetPct, 50);
  assert.strictEqual(results[2].widthPct, 0.5); // Minimum clamp applied

  // Child 3 should be 90% offset, 10% width (90 + 10 = 100)
  assert.strictEqual(results[3].span_id, "child-3-overflow");
  assert.strictEqual(results[3].offsetPct, 90);
  assert.strictEqual(results[3].widthPct, 10);

  console.log("✅ All Waterfall Time Math tests passed successfully!");
}

runTests();
