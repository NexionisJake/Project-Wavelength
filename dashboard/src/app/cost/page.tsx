'use client';

import React, { useState, useEffect } from 'react';
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts';
import { AlertFeed } from '@/components/AlertFeed';

const PROJECT_ID = 'integration_test_proj';
const API_BASE = 'http://127.0.0.1:8000/api/v1';

export default function CostDashboard() {
  const [costData, setCostData] = useState<any[]>([]);
  const [liveSpend, setLiveSpend] = useState<number>(0);
  const [liveReqs, setLiveReqs] = useState<number>(0);
  const [loading, setLoading] = useState(true);

  // Fetch historical data once
  useEffect(() => {
    fetch(`${API_BASE}/projects/${PROJECT_ID}/cost-by-model?days=7`)
      .then(res => res.json())
      .then(data => {
        setCostData(data.cost_by_model || []);
        setLoading(false);
      })
      .catch(err => {
        console.error(err);
        setLoading(false);
      });
  }, []);

  // Poll live metrics every 5 seconds
  useEffect(() => {
    const fetchLive = () => {
      fetch(`${API_BASE}/projects/${PROJECT_ID}/live-metrics`)
        .then(res => res.json())
        .then(data => {
          setLiveSpend(data.live_spend_5m || 0);
          setLiveReqs(data.live_requests_5m || 0);
        })
        .catch(console.error);
    };
    
    fetchLive();
    const interval = setInterval(fetchLive, 5000);
    return () => clearInterval(interval);
  }, []);

  return (
    <div className="min-h-screen bg-[#020617] text-[#dae2fd] p-6 font-sans">
      <AlertFeed />
      
      <header className="mb-8 border-b border-[#3e484f] pb-4">
        <h1 className="text-3xl font-bold tracking-tight">Cost & Usage Dashboard</h1>
        <p className="text-sm font-mono text-[#87929a] mt-2">Project: {PROJECT_ID}</p>
      </header>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
        <div className="bg-[#0F172A] border border-[#3e484f] rounded-lg p-6 shadow-sm">
          <h3 className="text-[#87929a] text-sm uppercase tracking-wider font-semibold">Live Spend (Last 5m)</h3>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-4xl font-bold text-[#8ed5ff]">${liveSpend.toFixed(4)}</span>
            <span className="text-sm text-[#87929a] font-mono">USD</span>
          </div>
        </div>
        
        <div className="bg-[#0F172A] border border-[#3e484f] rounded-lg p-6 shadow-sm">
          <h3 className="text-[#87929a] text-sm uppercase tracking-wider font-semibold">Live Requests (Last 5m)</h3>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-4xl font-bold text-[#8ed5ff]">{liveReqs}</span>
            <span className="text-sm text-[#87929a] font-mono">reqs</span>
          </div>
        </div>
        
        <div className="bg-[#0F172A] border border-[#3e484f] rounded-lg p-6 shadow-sm flex flex-col justify-center">
          <h3 className="text-[#87929a] text-sm uppercase tracking-wider font-semibold mb-2">System Status</h3>
          <div className="flex items-center gap-2">
            <span className="relative flex h-3 w-3">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
              <span className="relative inline-flex rounded-full h-3 w-3 bg-emerald-500"></span>
            </span>
            <span className="text-emerald-400 font-mono text-sm">Real-time enrichment active</span>
          </div>
        </div>
      </div>

      <div className="bg-[#0F172A] border border-[#3e484f] rounded-lg p-6 shadow-sm h-[500px] flex flex-col">
        <h3 className="text-lg font-semibold mb-6">Historical Spend by Model (Last 7 Days)</h3>
        <div className="flex-1 min-h-0">
          {loading ? (
            <div className="h-full flex items-center justify-center text-[#38bdf8] animate-pulse">Loading charts...</div>
          ) : costData.length === 0 ? (
            <div className="h-full flex items-center justify-center text-[#87929a]">No historical data found.</div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={costData} margin={{ top: 10, right: 30, left: 20, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#3e484f" vertical={false} />
                <XAxis dataKey="model" stroke="#87929a" tick={{fill: '#87929a', fontSize: 12}} />
                <YAxis stroke="#87929a" tick={{fill: '#87929a', fontSize: 12}} tickFormatter={(val) => `$${val}`} />
                <Tooltip 
                  cursor={{fill: '#1E293B'}}
                  contentStyle={{ backgroundColor: '#1E293B', borderColor: '#3e484f', color: '#dae2fd', borderRadius: '8px' }}
                  itemStyle={{ color: '#38bdf8' }}
                  formatter={(value: any) => [`$${Number(value || 0).toFixed(4)}`, 'Cost']}
                />
                <Bar dataKey="total_cost_usd" fill="#38bdf8" radius={[4, 4, 0, 0]} maxBarSize={60} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>
    </div>
  );
}
