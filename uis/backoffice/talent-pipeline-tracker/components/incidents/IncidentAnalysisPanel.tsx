"use client";

import { DragEvent, useRef, useState } from "react";
import { analyzeIncidents, exportIncidentResults, getIncidentAnalysisTask } from "@/lib/incident-analysis-api";
import { getUserFacingApiError } from "@/lib/api-error-messages";
import {
  INCIDENT_CATEGORIES,
  INCIDENT_STATUSES,
  VALIDATION_ERROR_CODES,
  type IncidentAnalysisResult,
} from "@/types/incident-analysis";
import { Button, Spinner } from "@/components/ui";

const errorLabels: Record<(typeof VALIDATION_ERROR_CODES)[number], string> = {
  missing_client_company: "Falta el cliente o la empresa",
  invalid_category: "Categoría no válida",
  invalid_description: "Descripción no válida",
  invalid_agent_id: "ID de agente no válido",
  invalid_email: "Correo electrónico no válido",
  closed_without_satisfaction_score: "Cerrado sin puntuación de satisfacción",
  satisfaction_score_out_of_range: "Puntuación de satisfacción fuera de rango",
};

const categoryLabels: Record<(typeof INCIDENT_CATEGORIES)[number], string> = {
  TECHNICAL: "Técnica",
  BILLING: "Facturación",
  ACCESS: "Acceso",
  HR_QUERY: "Consulta de RR. HH.",
  COMPLAINT: "Reclamación",
};

const statusLabels: Record<(typeof INCIDENT_STATUSES)[number], string> = {
  OPEN: "Abierto",
  CLOSED: "Cerrado",
  DISCARDED: "Descartado",
};

function countOf(values: Record<string, number> | undefined, key: string) {
  return values?.[key] ?? 0;
}

function MetricCard({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-2xl border border-brand-lightgray bg-brand-white p-5 shadow-sm">
      <p className="text-xs font-bold uppercase tracking-[0.12em] text-brand-anthracite/55">
        {label}
      </p>
      <p className="mt-2 text-3xl font-black tracking-tight text-brand-anthracite">
        {value}
      </p>
    </div>
  );
}

function Breakdown({
  title,
  values,
  labels,
}: {
  title: string;
  values: Record<string, number>;
  labels: Record<string, string>;
}) {
  return (
    <section className="rounded-2xl border border-brand-lightgray bg-brand-white p-5 shadow-sm">
      <h2 className="text-sm font-bold uppercase tracking-[0.12em] text-brand-anthracite">
        {title}
      </h2>
      <div className="mt-4 space-y-3">
        {Object.entries(labels).map(([key, label]) => {
          const value = countOf(values, key);
          return (
            <div className="flex items-center justify-between gap-4" key={key}>
              <span className="text-sm text-brand-anthracite/75">{label}</span>
              <span className="min-w-8 rounded-full bg-nexova-50 px-2 py-1 text-center text-sm font-bold text-nexova-700">
                {value}
              </span>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function Results({ result, taskId }: { result: IncidentAnalysisResult; taskId: string }) {
  return (
    <div className="mt-10 space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-orange-dark">
            Análisis completado
          </p>
          <h2 className="mt-1 text-xl font-black tracking-tight">Resultados agregados</h2>
        </div>
        <DownloadButton taskId={taskId} />
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard label="Registros totales" value={result.total_records} />
        <MetricCard label="Registros válidos" value={result.valid_records} />
        <MetricCard label="Registros no válidos" value={result.invalid_records} />
        <MetricCard
          label="Satisfacción media"
          value={result.average_satisfaction == null ? "—" : result.average_satisfaction.toFixed(2)}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Breakdown title="Por categoría" values={result.by_category} labels={categoryLabels} />
        <Breakdown title="Por estado" values={result.by_status} labels={statusLabels} />
        <Breakdown
          title="Distribución de satisfacción"
          values={result.satisfaction_distribution}
          labels={{ 1: "1", 2: "2", 3: "3", 4: "4", 5: "5" }}
        />
        <Breakdown
          title="Errores de validación"
          values={result.invalid_by_type}
          labels={errorLabels}
        />
      </div>
    </div>
  );
}

function DownloadButton({ taskId }: { taskId: string }) {
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleDownload() {
    setDownloading(true);
    setError(null);
    try {
      const blob = await exportIncidentResults(taskId);
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = "results.csv";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (downloadError) {
      setError(getUserFacingApiError(downloadError, "No se pudieron descargar los resultados."));
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="flex flex-col items-stretch gap-2 sm:items-end">
      <Button variant="secondary" loading={downloading} onClick={handleDownload}>
        Descargar results.csv
      </Button>
      {error && <p className="text-right text-xs text-red-700">{error}</p>}
    </div>
  );
}

export function IncidentAnalysisPanel() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<IncidentAnalysisResult | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [dragging, setDragging] = useState(false);

  function selectFile(nextFile: File | undefined) {
    setError(null);
    setResult(null);
    setTaskId(null);
    if (!nextFile) return;
    if (!nextFile.name.toLowerCase().endsWith(".csv")) {
      setFile(null);
      setError("Selecciona un archivo CSV.");
      return;
    }
    setFile(nextFile);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    selectFile(event.dataTransfer.files[0]);
  }

  async function handleAnalyze() {
    if (!file || analyzing) return;
    setAnalyzing(true);
    setError(null);
    setResult(null);
    try {
      const accepted = await analyzeIncidents(file);
      setTaskId(accepted.task_id);
      const pollIntervalMs = 1_000;
      const maxPolls = 120;
      for (let attempt = 0; attempt < maxPolls; attempt += 1) {
        const task = await getIncidentAnalysisTask(accepted.task_id);
        if (task.status === "success" && task.result) {
          setResult(task.result);
          return;
        }
        if (task.status === "failure" || task.status === "revoked") {
          throw new Error(task.error ?? "El análisis ha fallado. Vuelve a cargar el archivo.");
        }
        await new Promise((resolve) => window.setTimeout(resolve, pollIntervalMs));
      }
      throw new Error("El análisis está tardando más de lo esperado. Inténtalo de nuevo en breve.");
    } catch (analysisError) {
      setError(getUserFacingApiError(analysisError, "No se pudo analizar el archivo."));
    } finally {
      setAnalyzing(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
      <div className="max-w-3xl">
        <p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-orange-dark">Operaciones de Nexova</p>
        <h1 className="mt-2 text-3xl font-black tracking-tight sm:text-4xl">Análisis de incidencias</h1>
        <p className="mt-3 text-sm leading-6 text-brand-anthracite/70">
          Carga un CSV de incidencias para consultar métricas agregadas de calidad y satisfacción. Nunca se muestran las filas originales.
        </p>
      </div>

      <div
        className={`mt-8 rounded-2xl border-2 border-dashed p-6 transition-colors sm:p-8 ${dragging ? "border-brand-orange bg-nexova-50" : "border-brand-lightgray bg-brand-white"}`}
        onDragEnter={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragOver={(event) => event.preventDefault()}
        onDragLeave={(event) => {
          if (event.currentTarget === event.target) setDragging(false);
        }}
        onDrop={handleDrop}
      >
        <div className="flex flex-col items-center text-center">
          <span className="flex h-12 w-12 items-center justify-center rounded-full bg-nexova-100 text-xl text-nexova-700">↑</span>
          <h2 className="mt-4 text-lg font-bold">Elige un archivo CSV</h2>
          <p className="mt-1 text-sm text-brand-anthracite/65">o arrástralo y suéltalo aquí</p>
          <input
            ref={inputRef}
            className="sr-only"
            type="file"
            aria-label="Elige el archivo CSV que quieres cargar"
            accept=".csv,text/csv"
            onChange={(event) => selectFile(event.target.files?.[0])}
          />
          <Button variant="secondary" className="mt-5" onClick={() => inputRef.current?.click()}>
            Seleccionar archivo
          </Button>
          {file && <p className="mt-4 text-sm font-semibold text-brand-anthracite">Seleccionado: {file.name}</p>}
        </div>
      </div>

      {error && (
        <div role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}

      <div className="mt-5 flex items-center gap-3">
        <Button disabled={!file} loading={analyzing} onClick={handleAnalyze}>
          {analyzing ? "Analizando" : "Analizar incidencias"}
        </Button>
        {analyzing && (
          <span className="flex items-center gap-2 text-sm text-brand-anthracite/65">
            <Spinner size="sm" /> Procesando de forma segura…
          </span>
        )}
      </div>

      {result && taskId && <Results result={result} taskId={taskId} />}
    </div>
  );
}
