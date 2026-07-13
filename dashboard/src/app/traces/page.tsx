'use client';

import React, { useState, useEffect } from 'react';
import { Waterfall } from '@/components/Waterfall';
import { SessionReplay } from '@/components/SessionReplay';

const PROJECT_ID = 'integration_test_proj';
const API_BASE = 'http://127.0.0.1:8000/api/v1';

export default function TracesDashboard() {
  const [traces, setTraces] = useState<any[]>([]);
  const [systemMetrics, setSystemMetrics] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [selectedTraceId, setSelectedTraceId] = useState<string | null>(null);
  
  const [spans, setSpans] = useState<any[]>([]);
  const [loadingSpans, setLoadingSpans] = useState(false);
  
  const [activeSpan, setActiveSpan] = useState<any | null>(null);

  useEffect(() => {
    Promise.all([
      fetch(`${API_BASE}/projects/${PROJECT_ID}/traces?limit=50`).then(res => res.json()),
      fetch(`${API_BASE}/projects/${PROJECT_ID}/system-metrics`).then(res => res.json())
    ])
    .then(([tracesData, metricsData]) => {
      setTraces(tracesData.traces || []);
      setSystemMetrics(metricsData);
      setLoading(false);
    })
    .catch(err => {
      console.error(err);
      setLoading(false);
    });
  }, []);

  useEffect(() => {
    if (!selectedTraceId) {
      setSpans([]);
      setActiveSpan(null);
      return;
    }
    
    setLoadingSpans(true);
    fetch(`${API_BASE}/traces/${selectedTraceId}`)
      .then(res => res.json())
      .then(data => {
        setSpans(data.spans || []);
        setActiveSpan(null);
        setLoadingSpans(false);
      })
      .catch(err => {
        console.error(err);
        setLoadingSpans(false);
      });
  }, [selectedTraceId]);

  return (
    <div className="h-screen bg-[#020617] text-[#dae2fd] flex flex-col p-6 space-y-4 overflow-hidden">
      <header className="flex justify-between items-center border-b border-[#3e484f] pb-4 flex-shrink-0">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">LLM Observability Dashboard</h1>
          <p className="text-xs font-mono text-[#87929a] mt-1">Project: {PROJECT_ID}</p>
        </div>
      </header>

      {/* System Metrics */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 flex-shrink-0">
        <div className="bg-[#0F172A] border border-[#3e484f] rounded-lg p-4 shadow-sm">
          <h3 className="text-[#87929a] text-xs uppercase tracking-wider font-semibold">Total Throughput</h3>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-bold text-[#8ed5ff]">{systemMetrics?.total_requests?.toLocaleString() || 0}</span>
            <span className="text-xs text-[#87929a] font-mono">reqs</span>
          </div>
        </div>
        <div className="bg-[#0F172A] border border-[#3e484f] rounded-lg p-4 shadow-sm">
          <h3 className="text-[#87929a] text-xs uppercase tracking-wider font-semibold">Average Latency</h3>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-bold text-[#8ed5ff]">{systemMetrics?.average_latency_ms?.toFixed(0) || 0}</span>
            <span className="text-xs text-[#87929a] font-mono">ms</span>
          </div>
        </div>
        <div className="bg-[#0F172A] border border-[#3e484f] rounded-lg p-4 shadow-sm">
          <h3 className="text-[#87929a] text-xs uppercase tracking-wider font-semibold">Error Rate</h3>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-bold text-[#ffb4ab]">{systemMetrics?.error_rate_percent?.toFixed(2) || 0}</span>
            <span className="text-xs text-[#87929a] font-mono">%</span>
          </div>
        </div>
      </div>

      <div className="flex flex-1 gap-6 min-h-0">
        <div className="w-2/3 flex flex-col space-y-4">
          <div className="flex-1 bg-[#0F172A] border border-[#3e484f] rounded-lg p-0 flex flex-col min-h-[250px] overflow-hidden">
            <h3 className="font-semibold p-4 border-b border-[#3e484f] flex-shrink-0">Trace Explorer</h3>
            <div className="flex-1 overflow-y-auto">
              {loading ? (
                <div className="p-4 text-[#38bdf8] animate-pulse text-sm">Fetching traces...</div>
              ) : traces.length === 0 ? (
                <div className="p-4 text-[#87929a] text-sm">No traces found.</div>
              ) : (
                <table className="w-full text-sm text-left border-collapse">
                  <thead className="text-[10px] uppercase tracking-wider text-[#87929a] sticky top-0 bg-[#0F172A] z-10 shadow-sm border-b border-[#3e484f]">
                    <tr>
                      <th className="px-4 py-3 font-medium">Trace ID</th>
                      <th className="px-4 py-3 font-medium">Timestamp</th>
                      <th className="px-4 py-3 font-medium">Models</th>
                      <th className="px-4 py-3 font-medium text-right">Latency</th>
                      <th className="px-4 py-3 font-medium text-right">Tokens</th>
                      <th className="px-4 py-3 font-medium text-right">Cost</th>
                      <th className="px-4 py-3 font-medium text-center">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1E293B]">
                    {traces.map(trace => (
                      <tr 
                        key={trace.trace_id} 
                        onClick={() => setSelectedTraceId(trace.trace_id)}
                        className={`cursor-pointer transition-all ${selectedTraceId === trace.trace_id ? 'bg-[#1E293B] shadow-[inset_2px_0_0_0_#38bdf8]' : 'hover:bg-[#131b2e]'}`}
                      >
                        <td className="px-4 py-2.5 font-mono text-xs">{trace.trace_id.substring(0, 8)}</td>
                        <td className="px-4 py-2.5 text-[#bdc8d1]">{new Date(trace.start_time).toLocaleTimeString()}</td>
                        <td className="px-4 py-2.5 text-[#8ed5ff] text-xs">{trace.models.join(', ')}</td>
                        <td className="px-4 py-2.5 text-right text-[#bdc8d1] font-mono">{trace.latency_ms}ms</td>
                        <td className="px-4 py-2.5 text-right text-[#bdc8d1] font-mono">{trace.total_tokens?.toLocaleString() || 0}</td>
                        <td className="px-4 py-2.5 text-right text-[#bdc8d1] font-mono">${trace.cost_usd.toFixed(4)}</td>
                        <td className="px-4 py-2.5 text-center">
                          <span className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-bold tracking-wide uppercase ${trace.status === 'success' ? 'bg-[#004965] text-[#8ed5ff]' : 'bg-[#93000a] text-[#ffb4ab]'}`}>
                            {trace.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>

          <div className="flex-1 min-h-[250px] flex flex-col overflow-hidden">
            {selectedTraceId ? (
              loadingSpans ? (
                <div className="h-full bg-[#0F172A] border border-[#3e484f] rounded-lg p-4 text-[#38bdf8] animate-pulse text-sm">
                  Loading waterfall...
                </div>
              ) : (
                <Waterfall spans={spans} onSpanClick={setActiveSpan} activeSpanId={activeSpan?.span_id} />
              )
            ) : (
              <div className="h-full bg-[#0F172A] border border-[#3e484f] rounded-lg p-4 flex items-center justify-center text-[#87929a] text-sm font-mono">
                Select a trace to view waterfall
              </div>
            )}
          </div>
        </div>

        <div className="w-1/3 flex flex-col">
          <SessionReplay span={activeSpan} />
        </div>
      </div>
    </div>
  );
}
