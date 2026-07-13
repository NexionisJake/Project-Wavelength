import React, { useMemo } from 'react';

type Span = {
  span_id: string;
  parent_span_id: string | null;
  model: string;
  endpoint: string;
  request_type: string;
  start_time: string;
  end_time: string;
  latency_ms: number;
  cost_usd: number;
  status: string;
  prompt_text_ref: string | null;
  response_text_ref: string | null;
};

type WaterfallProps = {
  spans: Span[];
  onSpanClick: (span: Span) => void;
  activeSpanId?: string;
};

export const Waterfall: React.FC<WaterfallProps> = ({ spans, onSpanClick, activeSpanId }) => {
  const sortedSpans = useMemo(() => [...spans].sort((a, b) => new Date(a.start_time).getTime() - new Date(b.start_time).getTime()), [spans]);
  
  if (sortedSpans.length === 0) return <div className="text-[#87929a] p-4 text-sm font-mono">No spans available</div>;

  const rootSpan = sortedSpans[0];
  const rootStart = new Date(rootSpan.start_time).getTime();
  const rootEnd = Math.max(...sortedSpans.map(s => new Date(s.end_time).getTime()));
  const rootDuration = rootEnd - rootStart;

  const depthMap = new Map<string, number>();
  depthMap.set(rootSpan.span_id, 0);

  const calculateDepth = (spanId: string): number => {
    if (depthMap.has(spanId)) return depthMap.get(spanId)!;
    const span = sortedSpans.find(s => s.span_id === spanId);
    if (!span || !span.parent_span_id) return 0;
    const depth = calculateDepth(span.parent_span_id) + 1;
    depthMap.set(spanId, depth);
    return depth;
  };

  return (
    <div className="w-full bg-[#0F172A] border border-[#3e484f] rounded-lg p-4 overflow-x-auto text-sm">
      <h3 className="text-[#dae2fd] font-semibold mb-4 border-b border-[#3e484f] pb-2">Execution Timeline</h3>
      <div className="space-y-2 relative min-w-[600px]">
        {sortedSpans.map(span => {
          const depth = calculateDepth(span.span_id);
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

          const isError = span.status === 'error';
          const isActive = span.span_id === activeSpanId;

          return (
            <div 
              key={span.span_id} 
              className={`flex items-center group cursor-pointer p-1 rounded transition-colors ${isActive ? 'bg-[#1E293B] outline outline-1 outline-[#38bdf8]' : 'hover:bg-[#1E293B]'}`}
              onClick={() => onSpanClick(span)}
            >
              <div className="w-1/3 flex items-center pr-4 border-r border-[#3e484f]" style={{ paddingLeft: `${depth * 16}px` }}>
                <div className="truncate flex-1 font-mono text-[#dae2fd]">
                  <span className="text-xs text-[#87929a] mr-2">└─</span>
                  {span.model || span.endpoint || 'Operation'}
                </div>
                <div className="text-xs text-[#87929a] ml-2">{span.latency_ms}ms</div>
              </div>
              <div className="w-2/3 pl-4 relative h-6">
                <div 
                  className={`absolute top-1 bottom-1 rounded-sm ${isError ? 'bg-[#93000a] border border-[#ffb4ab]' : 'bg-[#38bdf8] opacity-80'}`}
                  style={{ left: `${offsetPct}%`, width: `${widthPct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
