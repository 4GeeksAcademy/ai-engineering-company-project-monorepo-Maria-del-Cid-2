import { nexovaApi } from "./nexova-api";

export interface KnowledgeQueryResponse {
  answer: string;
  memory_proposal: {
    kind: "procedure_correction" | "client_preference" | "incident_pattern";
    content: string;
    reason: string;
    customer_name: string | null;
  } | null;
}

export function queryKnowledge(question: string): Promise<KnowledgeQueryResponse> {
  return nexovaApi.request<KnowledgeQueryResponse>("/knowledge/query", {
    method: "POST",
    json: { question },
    auth: true,
  });
}
