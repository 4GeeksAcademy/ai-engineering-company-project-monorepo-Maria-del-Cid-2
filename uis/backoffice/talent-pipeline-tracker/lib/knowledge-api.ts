import { nexovaApi } from "./nexova-api";

// A knowledge query can include MCP tool discovery and remote calls, which
// take longer than ordinary backoffice API requests.
const KNOWLEDGE_REQUEST_TIMEOUT_MS = 60_000;

export interface KnowledgeQueryResponse {
  answer: string;
  memory_decision_notice?: string | null;
  memory_proposal: {
    proposal_id: string;
    kind: "procedure_correction" | "client_preference" | "incident_pattern";
    content: string;
    reason: string;
    customer_name: string | null;
    replaces_memory_id: string | null;
  } | null;
}

export type PendingMemoryProposal = NonNullable<KnowledgeQueryResponse["memory_proposal"]> & {
  proposer_user_id: number;
  proposed_at: string;
  expires_at: string;
  origin_message: string;
  decision: "pending" | "awaiting_second_confirmation";
  first_decision_user_id: number | null;
  can_confirm: boolean;
};

export interface MemoryDecisionResult {
  decision: { proposal_id: string; decision: string; resolved_at: string };
  pending_proposal: PendingMemoryProposal | null;
  continuation: KnowledgeQueryResponse | null;
}

export function queryKnowledge(question: string): Promise<KnowledgeQueryResponse> {
  return nexovaApi.request<KnowledgeQueryResponse>("/knowledge/query", {
    method: "POST",
    json: { question },
    auth: true,
    timeoutMs: KNOWLEDGE_REQUEST_TIMEOUT_MS,
  });
}

export async function getPendingMemoryProposal(): Promise<PendingMemoryProposal | null> {
  const response = await nexovaApi.request<{ proposal: PendingMemoryProposal | null }>(
    "/knowledge/memory-proposal/pending",
    { auth: true },
  );
  return response.proposal;
}

export function decideMemoryProposal(input: {
  proposal_id: string;
  decision: "approved" | "rejected" | "edited";
  edited_content?: string;
  follow_up_question?: string;
}): Promise<MemoryDecisionResult> {
  return nexovaApi.request<MemoryDecisionResult>("/knowledge/memory-proposal/decision", {
    method: "POST",
    json: input,
    auth: true,
    timeoutMs: KNOWLEDGE_REQUEST_TIMEOUT_MS,
  });
}
