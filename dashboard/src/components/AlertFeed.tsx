'use client';

import React, { useEffect, useState } from 'react';
import { AlertTriangle, X } from 'lucide-react';

type Anomaly = {
  span_id: string;
  project_id: string;
  model: string;
  metric: string;
  value: number;
  baseline: number;
};

export const AlertFeed: React.FC = () => {
  const [alerts, setAlerts] = useState<Anomaly[]>([]);

  useEffect(() => {
    const evtSource = new EventSource('http://127.0.0.1:8000/api/v1/alerts');
    
    evtSource.onmessage = (event) => {
      try {
        const data: Anomaly = JSON.parse(event.data);
        setAlerts((prev) => [data, ...prev].slice(0, 5));
      } catch (err) {
        console.error("Failed to parse SSE event", err);
      }
    };
    
    evtSource.onerror = (err) => {
      console.error("SSE error, retrying...", err);
    };

    return () => {
      evtSource.close();
    };
  }, []);

  if (alerts.length === 0) return null;

  return (
    <div className="fixed top-4 right-4 z-50 flex flex-col space-y-2 w-96 animate-in slide-in-from-top-2">
      {alerts.map((alert, idx) => (
        <div key={`${alert.span_id}-${idx}`} className="bg-[#93000a] border border-[#ffb4ab] rounded-lg p-3 shadow-lg shadow-black/50 text-[#ffdad6] relative">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-[#ffb4ab] mt-0.5 flex-shrink-0" />
            <div className="flex-1">
              <h4 className="font-bold text-sm tracking-wide">
                {alert.metric === 'latency' ? 'Latency Spike' : 'Cost Spike'}
              </h4>
              <p className="text-xs mt-1 text-[#ffb4ab]">
                <span className="font-mono font-bold">{alert.model}</span> exceeded 2x baseline.
              </p>
              <div className="mt-2 text-[10px] uppercase tracking-wider font-mono bg-[#690005] px-2 py-1 rounded inline-block">
                Value: {alert.metric === 'latency' ? `${alert.value}ms` : `$${alert.value.toFixed(6)}`}
                {' '}vs Base: {alert.metric === 'latency' ? `${alert.baseline.toFixed(1)}ms` : `$${alert.baseline.toFixed(6)}`}
              </div>
            </div>
          </div>
          <button 
            onClick={() => setAlerts(alerts.filter(a => a !== alert))}
            className="absolute top-2 right-2 text-[#ffb4ab] hover:text-white transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      ))}
    </div>
  );
};
