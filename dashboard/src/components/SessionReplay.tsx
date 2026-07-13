import React, { useEffect, useState } from 'react';

type SessionReplayProps = {
  span: {
    span_id: string;
    model: string;
    prompt_text_ref: string | null;
    response_text_ref: string | null;
  } | null;
};

export const SessionReplay: React.FC<SessionReplayProps> = ({ span }) => {
  const [promptText, setPromptText] = useState<string>('');
  const [responseText, setResponseText] = useState<string>('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!span) return;
    
    let isMounted = true;
    const fetchLogs = async () => {
      setLoading(true);
      setPromptText('');
      setResponseText('');
      
      try {
        if (span.prompt_text_ref) {
          const res = await fetch(`/api/logs?ref=${encodeURIComponent(span.prompt_text_ref)}`);
          if (res.ok && isMounted) setPromptText(await res.text());
        }
        if (span.response_text_ref) {
          const res = await fetch(`/api/logs?ref=${encodeURIComponent(span.response_text_ref)}`);
          if (res.ok && isMounted) setResponseText(await res.text());
        }
      } catch (err) {
        console.error(err);
      } finally {
        if (isMounted) setLoading(false);
      }
    };
    
    fetchLogs();
    
    return () => { isMounted = false; };
  }, [span]);

  if (!span) {
    return (
      <div className="h-full flex items-center justify-center text-[#87929a] font-mono text-sm bg-[#0F172A] border border-[#3e484f] rounded-lg">
        Select a span to view session logs
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col bg-[#020617] border border-[#3e484f] rounded-lg text-[#dae2fd] font-mono text-xs overflow-hidden">
      <div className="p-3 border-b border-[#3e484f] bg-[#0F172A] font-semibold flex justify-between items-center">
        <span>Session Replay - {span.model || 'Unknown'}</span>
        {loading && <span className="text-[#38bdf8] animate-pulse">Loading...</span>}
      </div>
      
      <div className="flex-1 overflow-y-auto p-4 space-y-6">
        {promptText && (
          <div className="space-y-2">
            <div className="text-[#87929a] text-[10px] uppercase tracking-wider">Prompt / Input</div>
            <div className="bg-[#1E293B] p-3 rounded border border-[#3e484f] whitespace-pre-wrap break-words">
              {promptText}
            </div>
          </div>
        )}
        
        {responseText && (
          <div className="space-y-2">
            <div className="text-[#87929a] text-[10px] uppercase tracking-wider">Response / Output</div>
            <div className="bg-[#171f33] p-3 rounded border border-[#3e484f] whitespace-pre-wrap break-words text-[#8ed5ff]">
              {responseText}
            </div>
          </div>
        )}
        
        {!loading && !promptText && !responseText && (
          <div className="text-[#87929a] italic">No text logs available for this span.</div>
        )}
      </div>
    </div>
  );
};
