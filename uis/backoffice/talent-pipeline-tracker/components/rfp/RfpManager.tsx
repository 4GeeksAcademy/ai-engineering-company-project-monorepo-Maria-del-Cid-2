"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { NexovaApiError } from "@/lib/nexova-api";
import { getRfpTicket, uploadRfp } from "@/lib/rfp-api";
import type { RfpTicket } from "@/types/rfp";
import { Badge, Button, Spinner } from "@/components/ui";

const terminalStatuses = new Set(["analisis_completo", "descartado", "error"]);
const departmentLabels: Record<string, string> = { seleccion: "Selección", capacitacion: "Capacitación", soporte: "Soporte" };
const statusLabels: Record<string, string> = { analizando: "Analizando", analisis_completo: "Análisis completo", descartado: "Descartado", error: "Error de procesamiento" };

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
  const styles: Record<string, string> = { analizando: "bg-amber-100 text-amber-900", analisis_completo: "bg-emerald-100 text-emerald-900", descartado: "bg-slate-200 text-slate-800", error: "bg-red-100 text-red-800" };
  return <Badge className={styles[status] ?? "bg-slate-100 text-slate-800"}>{statusLabels[status] ?? status}</Badge>;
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
      {ticketId && <section className="mt-8 space-y-6">{loading && <p role="status" aria-live="polite" className="flex items-center gap-3 rounded-xl border border-brand-lightgray p-4"><Spinner size="sm" /> Análisis en curso; el estado se actualiza automáticamente.</p>}{ticket && <>
        <article className="rounded-2xl border border-brand-lightgray bg-brand-white p-6 shadow-sm"><div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="text-xl font-bold">{ticket.metadata.buyer ?? ticket.metadata.filename}</h2><p className="mt-1 text-xs text-brand-anthracite/60">Ticket {ticket.id} · {new Date(ticket.created_at).toLocaleString()}</p></div><StatusBadge status={ticket.status} /></div>{ticket.discarded_reason && <p className="mt-5 rounded-lg bg-slate-100 p-4 text-sm">Documento descartado: {ticket.discarded_reason}</p>}{ticket.failure_reason && <p className="mt-5 rounded-lg bg-red-50 p-4 text-sm text-red-800">{ticket.failure_reason}</p>}<dl className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3"><Field label="Cliente / sede" value={[ticket.metadata.client_hq, ticket.metadata.currency].filter(Boolean).join(" · ")} /><Field label="Servicios" value={ticket.metadata.services?.map((service) => departmentLabels[service] ?? service).join(", ")} /><Field label="Fecha límite" value={ticket.metadata.deadline ? new Date(ticket.metadata.deadline).toLocaleDateString() : null} /><Field label="Volúmenes" value={ticket.metadata.requested_volumes ? Object.entries(ticket.metadata.requested_volumes).map(([key, value]) => `${key}: ${value ?? "Pendiente"}`).join(" · ") : null} /><Field label="Presupuesto de referencia" value={ticket.metadata.reference_budget ? `${ticket.metadata.reference_budget} ${ticket.metadata.currency ?? ""}` : null} /><Field label="Legibilidad del texto" value={ticket.metadata.readability_metrics ? `${ticket.metadata.readability_metrics.word_count} palabras · ${ticket.metadata.readability_metrics.sentence_count} frases` : null} /></dl></article>
        {ticket.sales_synthesis && <article className="rounded-2xl border border-brand-lightgray bg-brand-white p-6 shadow-sm"><h2 className="text-lg font-bold">Resumen para Ventas</h2><p className="mt-3 whitespace-pre-wrap text-sm leading-6">{ticket.sales_synthesis.requested_summary}</p><h3 className="mt-5 font-semibold">Preguntas para Ventas</h3>{ticket.sales_synthesis.questions_for_sales?.length ? <ul className="mt-2 list-disc space-y-2 pl-5 text-sm">{ticket.sales_synthesis.questions_for_sales.map((question, index) => <li key={`${index}-${question}`}>{question}</li>)}</ul> : <p className="mt-2 text-sm text-brand-anthracite/60">No hay preguntas pendientes registradas.</p>}</article>}
        {ticket.departments.map((department) => <article key={department.department} className="rounded-2xl border border-brand-lightgray bg-brand-white p-6 shadow-sm"><div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-lg font-bold">{departmentLabels[department.department] ?? department.department}</h2><Badge className="bg-brand-lightgray/60">{department.status}</Badge></div><dl className="mt-4 grid gap-3 sm:grid-cols-2">{Object.entries(department.key_aspects ?? {}).map(([key, value]) => <Field key={key} label={key} value={value} />)}</dl>{department.missing_information?.length ? <><h3 className="mt-5 font-semibold">Información pendiente</h3><ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{department.missing_information.map((item) => <li key={item}>{item}</li>)}</ul></> : null}</article>)}
      </>}</section>}
    </div>
  );
}

function Field({ label, value }: { label: string; value: unknown }) {
  const text = value === null || value === undefined || value === "" ? "Pendiente de confirmar" : String(value);
  return <div className="rounded-xl bg-brand-lightgray/25 p-3"><dt className="text-xs font-bold uppercase tracking-wide text-brand-anthracite/60">{label}</dt><dd className="mt-1 break-words text-sm">{text}</dd></div>;
}
