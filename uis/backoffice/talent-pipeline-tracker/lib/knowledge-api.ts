import { nexovaApi } from "./nexova-api";

export interface KnowledgeQueryResponse {
  answer: string;
}

export function queryKnowledge(question: string): Promise<KnowledgeQueryResponse> {
  return nexovaApi.request<KnowledgeQueryResponse>("/knowledge/query", {
    method: "POST",
    json: { question },
    auth: true,
  });
}
