BEGIN;
ALTER TABLE rfp_tickets DROP CONSTRAINT IF EXISTS rfp_tickets_status_check;
ALTER TABLE rfp_tickets ADD COLUMN IF NOT EXISTS failure_reason TEXT;
ALTER TABLE rfp_tickets ADD COLUMN IF NOT EXISTS discarded_reason TEXT;
ALTER TABLE rfp_tickets ADD CONSTRAINT rfp_tickets_status_check
    CHECK (status IN (
        'analizando', 'descartado', 'analisis_completo', 'error',
        'generando_borrador', 'en_evaluación', 'needs_human_review', 'borrador_listo'
    ));
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS client_name VARCHAR;
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS scope TEXT;
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS client_hq VARCHAR;
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS currency VARCHAR;
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS services TEXT;
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS requested_volumes TEXT;
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS reference_budget VARCHAR;
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS markdown_path TEXT;
ALTER TABLE rfp_metadata ADD COLUMN IF NOT EXISTS readability_metrics TEXT;
ALTER TABLE rfp_department_sections ADD COLUMN IF NOT EXISTS key_aspects TEXT;
ALTER TABLE rfp_department_sections ADD COLUMN IF NOT EXISTS missing_information TEXT;
ALTER TABLE rfp_department_sections DROP CONSTRAINT IF EXISTS uq_rfp_department_ticket;
CREATE UNIQUE INDEX IF NOT EXISTS uq_rfp_department_ticket ON rfp_department_sections(ticket_id, department);
CREATE TABLE IF NOT EXISTS rfp_handoffs (
    ticket_id VARCHAR PRIMARY KEY REFERENCES rfp_tickets(id) ON DELETE CASCADE,
    payload TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
COMMIT;
