-- Dedicated LangGraph traces; kept separate from telemetry_events.
CREATE TABLE IF NOT EXISTS public.knowledge_graph_traces (
    trace_id UUID PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    question TEXT NOT NULL,
    context_chunks JSONB NOT NULL,
    answer TEXT NOT NULL,
    events JSONB NOT NULL DEFAULT '[]'::jsonb
);

ALTER TABLE public.knowledge_graph_traces
    ADD COLUMN IF NOT EXISTS events JSONB NOT NULL DEFAULT '[]'::jsonb;

CREATE INDEX IF NOT EXISTS idx_knowledge_graph_traces_expires_at
    ON public.knowledge_graph_traces (expires_at);
CREATE INDEX IF NOT EXISTS idx_knowledge_graph_traces_user_created
    ON public.knowledge_graph_traces (user_id, created_at DESC);
