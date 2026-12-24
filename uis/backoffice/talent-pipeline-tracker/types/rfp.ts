export type RfpStatus = "analizando" | "descartado" | "analisis_completo" | "error";
export type RfpDepartmentId = "seleccion" | "capacitacion" | "soporte";

export interface RfpMetadata {
  filename: string;
  content_type: string;
  size_bytes: number;
  title: string | null;
  buyer: string | null;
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
