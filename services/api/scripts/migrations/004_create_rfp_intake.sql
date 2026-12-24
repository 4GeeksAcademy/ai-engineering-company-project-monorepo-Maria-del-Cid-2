BEGIN;
CREATE TABLE IF NOT EXISTS rfp_tickets (
    id VARCHAR PRIMARY KEY,
    status VARCHAR NOT NULL DEFAULT 'analizando' CHECK (status IN ('analizando', 'descartado', 'analisis_completo')),
    created_by VARCHAR NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rfp_tickets_status ON rfp_tickets(status);
CREATE INDEX IF NOT EXISTS ix_rfp_tickets_created_by ON rfp_tickets(created_by);
CREATE TABLE IF NOT EXISTS rfp_metadata (
    ticket_id VARCHAR PRIMARY KEY REFERENCES rfp_tickets(id) ON DELETE CASCADE,
    filename VARCHAR NOT NULL,
    storage_path TEXT NOT NULL,
    content_type VARCHAR NOT NULL,
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
    title VARCHAR,
    buyer VARCHAR,
    deadline TIMESTAMP WITH TIME ZONE
);
CREATE TABLE IF NOT EXISTS rfp_department_sections (
    id BIGSERIAL PRIMARY KEY,
    ticket_id VARCHAR NOT NULL REFERENCES rfp_tickets(id) ON DELETE CASCADE,
    department VARCHAR NOT NULL,
    section VARCHAR,
    content TEXT,
    status VARCHAR NOT NULL DEFAULT 'pendiente'
);
CREATE INDEX IF NOT EXISTS ix_rfp_department_sections_ticket_id ON rfp_department_sections(ticket_id);
COMMIT;
