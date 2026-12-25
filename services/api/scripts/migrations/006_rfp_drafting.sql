BEGIN;
ALTER TABLE rfp_tickets DROP CONSTRAINT IF EXISTS rfp_tickets_status_check;
ALTER TABLE rfp_tickets ADD CONSTRAINT rfp_tickets_status_check
    CHECK (status IN (
        'analizando', 'descartado', 'analisis_completo', 'error',
        'generando_borrador', 'en_evaluación', 'needs_human_review', 'borrador_listo'
    ));
ALTER TABLE rfp_tickets ADD COLUMN IF NOT EXISTS part2_task_id VARCHAR;
ALTER TABLE rfp_department_sections ADD COLUMN IF NOT EXISTS iteration_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE rfp_department_sections ADD COLUMN IF NOT EXISTS evaluation_results TEXT;
ALTER TABLE rfp_department_sections ADD COLUMN IF NOT EXISTS draft_history TEXT;
ALTER TABLE rfp_department_sections ADD COLUMN IF NOT EXISTS open_questions TEXT;
COMMIT;
