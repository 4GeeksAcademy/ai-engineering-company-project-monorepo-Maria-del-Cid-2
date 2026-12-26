"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { NexovaApiError } from "@/lib/nexova-api";
import { getRfpTicket, uploadRfp } from "@/lib/rfp-api";
import type { RfpDepartment, RfpEvaluationResult, RfpTicket } from "@/types/rfp";
import { Badge, Button, Spinner } from "@/components/ui";

const terminalStatuses = new Set(["descartado", "error", "needs_human_review", "borrador_listo"]);
const departmentLabels: Record<string, string> = { seleccion: "Selección", capacitacion: "Capacitación", soporte: "Soporte" };
const statusLabels: Record<string, string> = {
  analizando: "Analizando RFP",
  analisis_completo: "Análisis completo; preparando propuesta",
  generando_borrador: "Generando borradores",
  "en_evaluación": "Evaluando secciones",
  needs_human_review: "Requiere revisión humana",
  borrador_listo: "Borrador listo",
  descartado: "Descartado",
  error: "Error de procesamiento",
};

function readableError(error: unknown): string {
  if (error instanceof NexovaApiError) {
    if (error.status === 413) return "El PDF supera el tamaño máximo permitido.";
    if (error.status === 400) return error.message || "El archivo no es un PDF válido.";
    if (error.isServerError || error.kind === "network") return "No se pudo conectar con el servicio RFP. Inténtalo de nuevo.";
    return error.message;
  }
  return "No se pudo completar la operación. Inténtalo de nuevo.";
}

function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    analizando: "bg-amber-100 text-amber-900",
    analisis_completo: "bg-amber-100 text-amber-900",
    generando_borrador: "bg-blue-100 text-blue-900",
    "en_evaluación": "bg-violet-100 text-violet-900",
    needs_human_review: "bg-orange-100 text-orange-900",
    borrador_listo: "bg-emerald-100 text-emerald-900",
    descartado: "bg-slate-200 text-slate-800",
    error: "bg-red-100 text-red-800",
  };
  return <Badge className={styles[status] ?? "bg-slate-100 text-slate-800"}>{statusLabels[status] ?? status}</Badge>;
}

function DepartmentStatus({ status }: { status: string }) {
  const labels: Record<string, string> = {
    extraido: "Aspectos extraídos",
    en_evaluación: "En evaluación",
    borrador_listo: "Evaluación aprobada",
    needs_human_review: "Revisión humana pendiente",
  };
  const color = status === "borrador_listo"
    ? "bg-emerald-100 text-emerald-900"
    : status === "needs_human_review"
      ? "bg-orange-100 text-orange-900"
      : "bg-brand-lightgray/60";
  return <Badge className={color}>{labels[status] ?? status}</Badge>;
}

export function RfpManager({ ticketId }: { ticketId?: string }) {
  const router = useRouter();
  const [ticket, setTicket] = useState<RfpTicket | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [loading, setLoading] = useState(Boolean(ticketId));
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!ticketId) return;
    try {
      const updated = await getRfpTicket(ticketId);
      setTicket(updated);
      setError(null);
      if (terminalStatuses.has(updated.status)) setLoading(false);
    } catch (err) {
      setError(readableError(err));
      setLoading(false);
    }
  }, [ticketId]);

  useEffect(() => {
    if (!ticketId) return;
    let active = true;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const updated = await getRfpTicket(ticketId);
        if (!active) return;
        setTicket(updated);
        setError(null);
        setLoading(!terminalStatuses.has(updated.status));
        if (!terminalStatuses.has(updated.status)) timer = window.setTimeout(poll, 2500);
      } catch (err) {
        if (!active) return;
        setError(readableError(err));
        setLoading(false);
      }
    };
    void poll();
    return () => { active = false; if (timer) window.clearTimeout(timer); };
  }, [ticketId]);

  async function handleUpload(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (!selectedFile) { setError("Selecciona un archivo PDF."); return; }
    if (!selectedFile.name.toLowerCase().endsWith(".pdf") || (selectedFile.type && selectedFile.type !== "application/pdf" && selectedFile.type !== "application/octet-stream")) {
      setError("Selecciona un archivo PDF válido."); return;
    }
    setUploading(true);
    try {
      const created = await uploadRfp(selectedFile);
      router.push(`/rfps/${created.id}`);
    } catch (err) { setError(readableError(err)); }
    finally { setUploading(false); }
  }

  return (
    <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6 lg:px-8">
      <header className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div><p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-orange-dark">Nexova · Intake</p><h1 className="mt-2 text-3xl font-black tracking-tight text-brand-anthracite">RFPs</h1><p className="mt-3 max-w-2xl text-sm leading-6 text-brand-anthracite/70">Carga una RFP en PDF y consulta el análisis, los datos detectados y la información que Ventas debe confirmar.</p></div>
        {ticketId && <Link className="text-sm font-semibold text-brand-orange-dark underline" href="/rfps">Volver a RFPs</Link>}
      </header>
      {!ticketId && <section className="mt-8 rounded-2xl border border-brand-lightgray bg-brand-white p-6 shadow-sm"><h2 className="text-lg font-bold">Nueva solicitud</h2><form className="mt-4 flex flex-col gap-4 sm:flex-row sm:items-end" onSubmit={handleUpload}><label className="flex-1 text-sm font-semibold">Archivo PDF<input className="mt-2 block w-full rounded-lg border border-brand-lightgray p-3 text-sm" type="file" accept="application/pdf,.pdf" onChange={(event) => setSelectedFile(event.currentTarget.files?.[0] ?? null)} /></label><Button type="submit" loading={uploading} disabled={!selectedFile}>Subir y analizar</Button></form><p className="mt-3 text-xs text-brand-anthracite/60">Solo PDF. El servidor valida el formato y el tamaño antes de aceptarlo.</p></section>}
      {error && <div role="alert" className="mt-5 rounded-xl bg-red-50 p-4 text-sm text-red-800"><p>{error}</p>{ticket && !terminalStatuses.has(ticket.status) && <Button className="mt-3" variant="secondary" onClick={() => void refresh()}>Reintentar consulta</Button>}</div>}
      {ticketId && <section className="mt-8 space-y-6">{loading && <p role="status" aria-live="polite" className="flex items-center gap-3 rounded-xl border border-brand-lightgray p-4"><Spinner size="sm" /> {statusLabels[ticket?.status ?? "analizando"]}; la página consulta el progreso automáticamente.</p>}{ticket && <>
        <article className="rounded-2xl border border-brand-lightgray bg-brand-white p-6 shadow-sm"><div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="text-xl font-bold">{ticket.metadata.buyer ?? ticket.metadata.filename}</h2><p className="mt-1 text-xs text-brand-anthracite/60">Ticket {ticket.id} · {new Date(ticket.created_at).toLocaleString()}</p></div><StatusBadge status={ticket.status} /></div>{ticket.discarded_reason && <p className="mt-5 rounded-lg bg-slate-100 p-4 text-sm">Documento descartado: {ticket.discarded_reason}</p>}{ticket.failure_reason && <p className="mt-5 rounded-lg bg-red-50 p-4 text-sm text-red-800">{ticket.failure_reason}</p>}<dl className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3"><Field label="Cliente / sede" value={[ticket.metadata.client_hq, ticket.metadata.currency].filter(Boolean).join(" · ")} /><Field label="Servicios" value={ticket.metadata.services?.map((service) => departmentLabels[service] ?? service).join(", ")} /><Field label="Fecha límite" value={ticket.metadata.deadline ? new Date(ticket.metadata.deadline).toLocaleDateString() : null} /><Field label="Volúmenes" value={ticket.metadata.requested_volumes ? Object.entries(ticket.metadata.requested_volumes).map(([key, value]) => `${key}: ${value ?? "Pendiente"}`).join(" · ") : null} /><Field label="Presupuesto de referencia" value={ticket.metadata.reference_budget ? `${ticket.metadata.reference_budget} ${ticket.metadata.currency ?? ""}` : null} /><Field label="Legibilidad del texto" value={ticket.metadata.readability_metrics ? `${ticket.metadata.readability_metrics.word_count} palabras · ${ticket.metadata.readability_metrics.sentence_count} frases` : null} /></dl></article>
        {ticket.sales_synthesis && <article className="rounded-2xl border border-brand-lightgray bg-brand-white p-6 shadow-sm"><h2 className="text-lg font-bold">Resumen para Ventas</h2><p className="mt-3 whitespace-pre-wrap text-sm leading-6">{ticket.sales_synthesis.requested_summary}</p><h3 className="mt-5 font-semibold">Preguntas para Ventas</h3>{ticket.sales_synthesis.questions_for_sales?.length ? <ul className="mt-2 list-disc space-y-2 pl-5 text-sm">{ticket.sales_synthesis.questions_for_sales.map((question, index) => <li key={`${index}-${question}`}>{question}</li>)}</ul> : <p className="mt-2 text-sm text-brand-anthracite/60">No hay preguntas pendientes registradas.</p>}</article>}
        {ticket.departments.map((department) => <DepartmentCard key={department.department} department={department} />)}
      </>}</section>}
    </div>
  );
}

function DepartmentCard({ department }: { department: RfpDepartment }) {
  const latestEvaluation = department.evaluation_results?.[department.evaluation_results.length - 1];
  return (
    <article className="rounded-2xl border border-brand-lightgray bg-brand-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold">{departmentLabels[department.department] ?? department.department}</h2>
          {department.iteration_count ? <p className="mt-1 text-xs text-brand-anthracite/60">Intentos de generación: {department.iteration_count}</p> : null}
        </div>
        <DepartmentStatus status={department.status} />
      </div>
      <dl className="mt-4 grid gap-3 sm:grid-cols-2">{Object.entries(department.key_aspects ?? {}).map(([key, value]) => <Field key={key} label={key} value={value} />)}</dl>
      {department.missing_information?.length ? <QuestionList title="Información pendiente del análisis" items={department.missing_information} /> : null}
      {department.content && <section className="mt-5 rounded-xl border border-brand-lightgray/70 bg-white p-4">
        <h3 className="font-semibold">Borrador de la propuesta</h3>
        <p className="mt-3 whitespace-pre-wrap text-sm leading-6">{department.content}</p>
      </section>}
      {department.open_questions?.length ? <QuestionList title="Preguntas abiertas para completar la propuesta" items={department.open_questions} /> : null}
      {latestEvaluation && <EvaluationPanel evaluation={latestEvaluation} />}
      {department.draft_history && department.draft_history.length > 1 && <details className="mt-5 rounded-xl border border-brand-lightgray/70 p-4">
        <summary className="cursor-pointer font-semibold">Historial de borradores ({department.draft_history.length} intentos)</summary>
        <ol className="mt-4 space-y-4">
          {department.draft_history.map((draft) => <li key={draft.iteration} className="border-t border-brand-lightgray/60 pt-4">
            <h4 className="text-sm font-semibold">Intento {draft.iteration}</h4>
            <p className="mt-2 whitespace-pre-wrap text-sm leading-6">{draft.content}</p>
            {draft.evaluation_result && <p className="mt-2 text-sm text-brand-anthracite/70">{draft.evaluation_result.overall_pass ? "Aprobó la evaluación" : draft.evaluation_result.feedback_for_generator}</p>}
          </li>)}
        </ol>
      </details>}
    </article>
  );
}

function QuestionList({ title, items }: { title: string; items: string[] }) {
  return <section className="mt-5"><h3 className="font-semibold">{title}</h3><ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{items.map((item) => <li key={item}>{item}</li>)}</ul></section>;
}

function EvaluationPanel({ evaluation }: { evaluation: RfpEvaluationResult }) {
  return <section className="mt-5 rounded-xl border border-brand-lightgray/70 bg-brand-lightgray/15 p-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h3 className="font-semibold">Resultado de evaluación</h3>
      <Badge className={evaluation.overall_pass ? "bg-emerald-100 text-emerald-900" : "bg-orange-100 text-orange-900"}>{evaluation.overall_pass ? "Aprobada" : "Necesita ajustes"}</Badge>
    </div>
    <dl className="mt-4 grid gap-3 sm:grid-cols-3">
      <EvaluationCheck label="Legibilidad" passed={evaluation.readability.passed} detail={`Puntuación: ${evaluation.readability.score}`} />
      <EvaluationCheck label="Pertinencia" passed={evaluation.relevance.passed} detail={evaluation.relevance.missing_aspects.length ? "Hay aspectos por completar" : "Aspectos cubiertos"} />
      <EvaluationCheck label="Cumplimiento" passed={evaluation.compliance.passed} detail={evaluation.compliance.rule_ids.length ? `${evaluation.compliance.rule_ids.length} regla(s) señalada(s)` : "Sin reglas incumplidas"} />
    </dl>
    {evaluation.relevance.missing_aspects.length > 0 && <QuestionList title="Aspectos que faltan" items={evaluation.relevance.missing_aspects} />}
    {evaluation.compliance.violations.length > 0 && <QuestionList title="Incumplimientos detectados" items={evaluation.compliance.violations} />}
    {!evaluation.overall_pass && evaluation.feedback_for_generator && <p className="mt-4 rounded-lg bg-orange-50 p-3 text-sm text-orange-950"><span className="font-semibold">Feedback enviado al generador: </span>{evaluation.feedback_for_generator}</p>}
  </section>;
}

function EvaluationCheck({ label, passed, detail }: { label: string; passed: boolean; detail: string }) {
  return <div className="rounded-lg bg-white p-3">
    <dt className="text-xs font-bold uppercase tracking-wide text-brand-anthracite/60">{label}</dt>
    <dd className="mt-1 text-sm font-semibold">{passed ? "Aprobada" : "Requiere ajustes"}</dd>
    <dd className="mt-1 text-xs text-brand-anthracite/70">{detail}</dd>
  </div>;
}

function Field({ label, value }: { label: string; value: unknown }) {
  const text = value === null || value === undefined || value === "" ? "Pendiente de confirmar" : String(value);
  return <div className="rounded-xl bg-brand-lightgray/25 p-3"><dt className="text-xs font-bold uppercase tracking-wide text-brand-anthracite/60">{label}</dt><dd className="mt-1 break-words text-sm">{text}</dd></div>;
}
