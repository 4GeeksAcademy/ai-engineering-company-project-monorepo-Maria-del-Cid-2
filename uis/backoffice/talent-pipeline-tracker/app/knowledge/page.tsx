"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Button, Textarea } from "@/components/ui";
import { getUserFacingApiError } from "@/lib/api-error-messages";
import {
  decideMemoryProposal,
  getPendingMemoryProposal,
  queryKnowledge,
  type PendingMemoryProposal,
} from "@/lib/knowledge-api";

const requestErrorFallback = "No se pudo completar la consulta.";

export default function KnowledgePage() {
  const [question, setQuestion] = useState("");
  const [response, setResponse] = useState<Awaited<ReturnType<typeof queryKnowledge>> | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pendingProposal, setPendingProposal] = useState<PendingMemoryProposal | null>(null);
  const [editingProposal, setEditingProposal] = useState(false);
  const [editedContent, setEditedContent] = useState("");
  const [decisionLoading, setDecisionLoading] = useState(false);
  const [loadingPending, setLoadingPending] = useState(true);

  useEffect(() => {
    let active = true;
    getPendingMemoryProposal()
      .then((proposal) => {
        if (!active) return;
        setPendingProposal(proposal);
        if (proposal) setEditedContent(proposal.content);
      })
      .catch(() => {
        // The query action reports service errors; do not block the page here.
      })
      .finally(() => {
        if (active) setLoadingPending(false);
      });
    return () => { active = false; };
  }, []);

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setResponse(null);

    const trimmedQuestion = question.trim();
    if (!trimmedQuestion) {
      setError("Escribe una pregunta antes de consultar.");
      return;
    }

    setLoading(true);
    try {
      const result = await queryKnowledge(trimmedQuestion);
      setResponse(result);
      setQuestion("");
      setPendingProposal(result.memory_proposal
        ? {
            ...result.memory_proposal,
            proposer_user_id: 0,
            proposed_at: "",
            expires_at: "",
            origin_message: trimmedQuestion,
            decision: "pending",
            first_decision_user_id: null,
            can_confirm: true,
          }
        : null);
      setEditingProposal(false);
    } catch (requestError) {
      setError(
        getUserFacingApiError(requestError, requestErrorFallback) ??
          requestErrorFallback,
      );
    } finally {
      setLoading(false);
    }
  }

  async function submitMemoryDecision(
    decision: "approved" | "rejected" | "edited",
  ) {
    if (!pendingProposal) return;
    setDecisionLoading(true);
    setError(null);
    try {
      const result = await decideMemoryProposal({
        proposal_id: pendingProposal.proposal_id,
        decision,
        ...(decision === "edited" ? { edited_content: editedContent.trim() } : {}),
        ...(question.trim() ? { follow_up_question: question.trim() } : {}),
      });
      setPendingProposal(result.pending_proposal);
      setEditingProposal(false);
      if (result.pending_proposal) setEditedContent(result.pending_proposal.content);
      setQuestion("");
      setResponse(result.continuation ?? {
        answer: result.decision.decision === "awaiting_second_confirmation"
          ? "He registrado tu decisión. Para activar esta memoria, otra persona autenticada debe confirmarla."
          : decision === "rejected"
            ? "He registrado que no quieres guardar esta propuesta."
            : "La segunda confirmación quedó registrada. La memoria aprobada se consolidará en la siguiente fase.",
        memory_proposal: null,
        memory_decision_notice: "La decisión y el mensaje de origen han quedado registrados para auditoría.",
      });
    } catch (requestError) {
      setError(
        getUserFacingApiError(requestError, "No se pudo registrar la decisión.") ??
          "No se pudo registrar la decisión.",
      );
    } finally {
      setDecisionLoading(false);
    }
  }

  return (
    <main className="mx-auto w-full max-w-4xl px-4 py-8 sm:px-6 lg:px-8">
      <header className="border-b border-brand-lightgray pb-6">
        <p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-orange-dark">
          Nexova · Asistente comercial
        </p>
        <h1 className="mt-2 text-3xl font-black tracking-tight sm:text-4xl">
          Nexova Responde
        </h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-brand-anthracite/70">
          Resuelve tus dudas sobre los servicios, procesos y criterios
          comerciales de Nexova.
        </p>
      </header>

      <form
        className="mt-7 space-y-4 rounded-2xl border border-brand-lightgray bg-brand-white p-5 shadow-sm sm:p-6"
        onSubmit={submitQuestion}
      >
        <div>
          <label
            htmlFor="knowledge-question"
            className="mb-2 block text-sm font-semibold text-brand-anthracite"
          >
            Tu pregunta
          </label>
          <Textarea
            id="knowledge-question"
            name="question"
            required
            value={question}
            onChange={(event) => {
              setQuestion(event.target.value);
              if (error) setError(null);
            }}
            placeholder="¿Qué servicios ofrece Nexova?"
            aria-describedby="knowledge-question-help"
            className="min-h-28 w-full"
          />
          <p
            id="knowledge-question-help"
            className="mt-2 text-xs text-brand-anthracite/60"
          >
            Escribe tu pregunta y te ayudamos.
          </p>
        </div>

        {error && (
          <p
            role="alert"
            className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800"
          >
            {error}
          </p>
        )}

        <Button type="submit" loading={loading || loadingPending}>
          Consultar
        </Button>
      </form>

      {loading && (
        <p
          role="status"
          aria-live="polite"
          className="mt-6 text-sm text-brand-anthracite/70"
        >
          Consultando la base de conocimiento…
        </p>
      )}

      {response !== null && (
        <section
          aria-live="polite"
          className="mt-6 rounded-2xl border border-brand-lightgray bg-brand-white p-5 shadow-sm sm:p-6"
        >
          <h2 className="text-lg font-bold">Respuesta</h2>
          <p className="mt-3 whitespace-pre-wrap text-sm leading-7 text-brand-anthracite/80">
            {response.answer}
          </p>
          {response.memory_decision_notice && (
            <p className="mt-4 rounded-lg bg-brand-lightgray/40 p-3 text-sm" role="status">
              {response.memory_decision_notice}
            </p>
          )}
        </section>
      )}

      {pendingProposal && (
        <section className="mt-6 rounded-2xl border border-brand-orange/40 bg-brand-white p-5 shadow-sm sm:p-6" aria-live="polite">
          <h2 className="text-lg font-bold">
            {pendingProposal.decision === "awaiting_second_confirmation"
              ? "Esta propuesta requiere una segunda confirmación"
              : "¿Quieres que recuerde esto para la próxima vez?"}
          </h2>
          {pendingProposal.customer_name && (
            <p className="mt-2 text-sm font-semibold">Cliente: {pendingProposal.customer_name}</p>
          )}
          {pendingProposal.replaces_memory_id && (
            <p className="mt-2 text-sm text-brand-anthracite/70">
              Esta propuesta actualizará una memoria aprobada existente.
            </p>
          )}
          <p className="mt-2 whitespace-pre-wrap text-sm leading-6">{pendingProposal.content}</p>
          <p className="mt-2 text-xs text-brand-anthracite/60">Motivo: {pendingProposal.reason}</p>
          {pendingProposal.decision === "awaiting_second_confirmation" ? (
            <p className="mt-2 text-xs text-brand-anthracite/60">
              Una persona autenticada ya aprobó esta propuesta. La confirmación final debe venir de otra persona.
            </p>
          ) : (
            <p className="mt-2 text-xs text-brand-anthracite/60">
              Elige aprobar, rechazar o editar. Un mensaje ambiguo no se considerará aprobación.
            </p>
          )}
          {pendingProposal.decision === "pending" && (
            <p className="mt-2 text-xs text-brand-anthracite/60">
              Aún no se ha guardado en la memoria activa. Tras tu aprobación, otra persona autenticada deberá confirmarla.
            </p>
          )}
          {editingProposal && pendingProposal.decision === "pending" && (
            <label className="mt-4 block text-sm font-semibold">
              Texto corregido
              <Textarea value={editedContent} onChange={(event) => setEditedContent(event.target.value)} className="mt-2 min-h-24 w-full" />
            </label>
          )}
          {pendingProposal.decision === "pending" && (
            <p className="mt-4 text-xs text-brand-anthracite/60">
              Puedes escribir otra pregunta arriba; se atenderá después de registrar tu decisión.
            </p>
          )}
          <div className="mt-4 flex flex-wrap gap-2">
            {pendingProposal.decision === "awaiting_second_confirmation" ? (
              pendingProposal.can_confirm ? (
                <>
                  <Button type="button" loading={decisionLoading} onClick={() => void submitMemoryDecision("approved")}>
                    Confirmar aprobación
                  </Button>
                  <Button type="button" loading={decisionLoading} onClick={() => void submitMemoryDecision("rejected")}>
                    Rechazar propuesta
                  </Button>
                </>
              ) : (
                <p className="text-sm text-brand-anthracite/70">Tu cuenta inició la aprobación; debe confirmarla otra persona autenticada.</p>
              )
            ) : (
              <>
                <Button type="button" loading={decisionLoading} onClick={() => void submitMemoryDecision("approved")}>
                  Aprobar
                </Button>
                <Button type="button" loading={decisionLoading} onClick={() => void submitMemoryDecision("rejected")}>
                  Rechazar
                </Button>
                {editingProposal ? (
                  <Button type="button" loading={decisionLoading} disabled={!editedContent.trim()} onClick={() => void submitMemoryDecision("edited")}>
                    Enviar edición a segunda confirmación
                  </Button>
                ) : (
                  <Button type="button" loading={decisionLoading} onClick={() => setEditingProposal(true)}>
                    Editar propuesta
                  </Button>
                )}
              </>
            )}
          </div>
        </section>
      )}
    </main>
  );
}
