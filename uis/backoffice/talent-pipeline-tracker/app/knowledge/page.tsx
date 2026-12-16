"use client";

import { useState, type FormEvent } from "react";
import { Button, Textarea } from "@/components/ui";
import { getUserFacingApiError } from "@/lib/api-error-messages";
import { queryKnowledge } from "@/lib/knowledge-api";

const requestErrorFallback = "No se pudo completar la consulta.";

export default function KnowledgePage() {
  const [question, setQuestion] = useState("");
  const [response, setResponse] = useState<Awaited<ReturnType<typeof queryKnowledge>> | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
    } catch (requestError) {
      setError(
        getUserFacingApiError(requestError, requestErrorFallback) ??
          requestErrorFallback,
      );
    } finally {
      setLoading(false);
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

        <Button type="submit" loading={loading}>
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
          {response.memory_proposal && (
            <aside
              aria-live="polite"
              className="mt-5 rounded-xl border border-brand-orange/30 bg-brand-orange/5 p-4"
            >
              <h3 className="text-sm font-bold text-brand-anthracite">
                ¿Quieres que recuerde esto para la próxima vez?
              </h3>
              {response.memory_proposal.customer_name && (
                <p className="mt-2 text-sm font-semibold text-brand-anthracite">
                  Cliente: {response.memory_proposal.customer_name}
                </p>
              )}
              <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-brand-anthracite/80">
                {response.memory_proposal.content}
              </p>
              <p className="mt-2 text-xs text-brand-anthracite/60">
                Motivo: {response.memory_proposal.reason}
              </p>
            </aside>
          )}
        </section>
      )}
    </main>
  );
}
