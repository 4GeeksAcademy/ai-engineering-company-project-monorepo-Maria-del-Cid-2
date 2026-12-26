export type RfpStatus =
  | "analizando"
  | "descartado"
  | "analisis_completo"
  | "generando_borrador"
  | "en_evaluación"
  | "needs_human_review"
  | "borrador_listo"
  | "error";
export type RfpDepartmentId = "seleccion" | "capacitacion" | "soporte";

export interface RfpReadabilityResult {
  passed: boolean;
  score: number;
  details: Record<string, number | string>;
}

export interface RfpRelevanceResult {
  passed: boolean;
  missing_aspects: string[];
}

export interface RfpComplianceResult {
  passed: boolean;
  rule_ids: string[];
  violations: string[];
}

export interface RfpEvaluationResult {
  section_id: string;
  department_id: RfpDepartmentId;
  readability: RfpReadabilityResult;
  relevance: RfpRelevanceResult;
  compliance: RfpComplianceResult;
  overall_pass: boolean;
  feedback_for_generator: string;
}

export interface RfpDraftHistoryEntry {
  iteration: number;
  content: string;
  open_questions: string[];
  evaluation_result: RfpEvaluationResult | null;
}

export interface RfpMetadata {
  filename: string;
  content_type: string;
  size_bytes: number;
  title: string | null;
  buyer: string | null;
  scope?: string | null;
  deadline: string | null;
  client_hq: string | null;
  currency: string | null;
  services: RfpDepartmentId[] | null;
  requested_volumes: Record<string, string | null> | null;
  reference_budget: string | null;
  readability_metrics: Record<string, number> | null;
}

export interface RfpDepartment {
  department: RfpDepartmentId;
  section: string | null;
  status: string;
  key_aspects?: Record<string, string | null> | null;
  missing_information?: string[] | null;
  content?: string | null;
  iteration_count?: number;
  evaluation_results?: RfpEvaluationResult[];
  draft_history?: RfpDraftHistoryEntry[];
  open_questions?: string[];
}

export interface RfpTicket {
  id: string;
  status: RfpStatus;
  created_at: string;
  metadata: RfpMetadata;
  departments: RfpDepartment[];
  discarded_reason: string | null;
  failure_reason: string | null;
  sales_synthesis: {
    requested_summary?: string;
    questions_for_sales?: string[];
  } | null;
  handoff: Record<string, unknown> | null;
}
