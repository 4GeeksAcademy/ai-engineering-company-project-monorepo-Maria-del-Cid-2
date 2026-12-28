"use client";

import dynamic from "next/dynamic";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { Badge, Button, Input, Select, Spinner } from "@/components/ui";
import {
  createSupplier,
  deleteSupplier,
  listSuppliers,
  updateSupplierRate,
  updateSupplierStatus,
} from "@/lib/suppliers-api";
import { useTelemetry } from "@/hooks/useTelemetry";
import {
  SUPPLIER_CATEGORIES,
  SUPPLIER_CATEGORY_LABELS,
  SUPPLIER_COUNTRIES,
  type Supplier,
  type SupplierCategory,
  type SupplierCountry,
  type SupplierCreatePayload,
} from "@/types/supplier";
import { getUserFacingApiError } from "@/lib/api-error-messages";

const Modal = dynamic(
  () => import("@/components/ui").then((mod) => mod.Modal),
  { ssr: false },
);

const categoryOptions = SUPPLIER_CATEGORIES.map((value) => ({
  value,
  label: SUPPLIER_CATEGORY_LABELS[value],
}));
const countryOptions = SUPPLIER_COUNTRIES.map((value) => ({ value, label: value }));

function isRenewalSoon(date: string | null): boolean {
  if (!date) return false;
  const renewal = new Date(`${date}T00:00:00`);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = (renewal.getTime() - today.getTime()) / 86_400_000;
  return days >= 0 && days <= 60;
}

function apiErrorMessage(error: unknown): string {
  return getUserFacingApiError(error, "No se pudo completar la solicitud.") ?? "";
}

function SupplierForm({ onCreated }: { onCreated: (supplier: Supplier) => void }) {
  const [form, setForm] = useState<SupplierCreatePayload>({
    name: "",
    country: "Spain",
    categories: ["job_boards"],
    monthly_rate: 0,
    currency: "EUR",
    contract_renewal_date: "",
    contact_email: "",
    notes: "",
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function updateField<K extends keyof SupplierCreatePayload>(key: K, value: SupplierCreatePayload[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    const payload = {
      ...form,
      monthly_rate: Number(form.monthly_rate),
      contract_renewal_date: form.contract_renewal_date || undefined,
      contact_email: form.contact_email || undefined,
      notes: form.notes || undefined,
    };
    try {
      const created = await createSupplier(payload);
      onCreated(created);
      setForm((current) => ({ ...current, name: "", monthly_rate: 0, contact_email: "", notes: "", contract_renewal_date: "" }));
    } catch (requestError) {
      setError(apiErrorMessage(requestError));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="rounded-2xl border border-brand-lightgray bg-brand-white p-5 shadow-sm sm:p-6">
      <div>
        <p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-orange-dark">Gestión del directorio</p>
        <h2 className="mt-1 text-xl font-black tracking-tight">Añadir proveedor</h2>
      </div>
      <form className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3" onSubmit={submit}>
        <Input label="Nombre" required value={form.name} onChange={(event) => updateField("name", event.target.value)} />
        <Select label="País" options={countryOptions} value={form.country} onChange={(event) => {
          const nextCountry = event.target.value as SupplierCountry;
          setForm((current) => ({ ...current, country: nextCountry, currency: nextCountry === "Spain" ? "EUR" : "USD" }));
        }} />
        <Select label="Categoría" options={categoryOptions} value={form.categories[0]} onChange={(event) => updateField("categories", [event.target.value as SupplierCategory])} />
        <Input label="Tarifa mensual" required min={0.01} step="0.01" type="number" value={form.monthly_rate || ""} onChange={(event) => updateField("monthly_rate", Number(event.target.value))} />
        <Select label="Moneda" options={[{ value: "EUR", label: "EUR" }, { value: "USD", label: "USD" }]} value={form.currency} onChange={(event) => updateField("currency", event.target.value as "EUR" | "USD")} />
        <Input label="Fecha de renovación" type="date" value={form.contract_renewal_date} onChange={(event) => updateField("contract_renewal_date", event.target.value)} />
        <Input label="Correo de contacto" type="email" value={form.contact_email} onChange={(event) => updateField("contact_email", event.target.value)} />
        <Input label="Notas" value={form.notes} onChange={(event) => updateField("notes", event.target.value)} />
        {error && <p role="alert" className="sm:col-span-2 lg:col-span-3 text-sm text-red-700">{error}</p>}
        <div className="sm:col-span-2 lg:col-span-3"><Button type="submit" loading={saving}>Crear proveedor</Button></div>
      </form>
    </section>
  );
}

function SupplierRow({ supplier, onChange, onDelete }: { supplier: Supplier; onChange: (supplier: Supplier) => void; onDelete: (id: number) => void }) {
  const telemetry = useTelemetry();
  const [rate, setRate] = useState(String(supplier.monthly_rate));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notesOpen, setNotesOpen] = useState(false);
  const renewalSoon = isRenewalSoon(supplier.contract_renewal_date);

  async function changeRate() {
    setBusy(true); setError(null);
    const newRate = Number(rate);
    try { 
      const updated = await updateSupplierRate(supplier.id, newRate);
      // Track supplier_rate_updated AFTER successful rate update
      telemetry.track("supplier_rate_updated", {
        supplier_id: supplier.id,
        supplier_name: supplier.name,
        old_rate: supplier.monthly_rate,
        new_rate: newRate,
        currency: supplier.currency,
        country: supplier.country,
      });
      onChange(updated); 
    }
    catch (requestError) { setError(apiErrorMessage(requestError)); }
    finally { setBusy(false); }
  }

  async function changeStatus() {
    setBusy(true); setError(null);
    try { onChange(await updateSupplierStatus(supplier.id, supplier.status === "active" ? "suspended" : "active")); }
    catch (requestError) { setError(apiErrorMessage(requestError)); }
    finally { setBusy(false); }
  }

  async function remove() {
    if (!window.confirm(`¿Eliminar a ${supplier.name}?`)) return;
    setBusy(true); setError(null);
    try { await deleteSupplier(supplier.id); onDelete(supplier.id); }
    catch (requestError) { setError(apiErrorMessage(requestError)); }
    finally { setBusy(false); }
  }

  return (
    <article className={`rounded-2xl border p-5 shadow-sm ${supplier.status === "suspended" ? "border-zinc-300 bg-zinc-50" : "border-brand-lightgray bg-brand-white"}`}>
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-black">{supplier.name}</h3>
            <Badge className={supplier.status === "active" ? "bg-green-100 text-green-800" : "bg-zinc-200 text-zinc-700"}>{supplier.status === "active" ? "Activo" : "Suspendido"}</Badge>
            {renewalSoon && <Badge className="bg-orange-100 text-orange-800">Renovación en los próximos 60 días</Badge>}
          </div>
          <p className="mt-1 text-sm text-brand-anthracite/65">{supplier.country} · {supplier.categories.map((category) => SUPPLIER_CATEGORY_LABELS[category]).join(", ")}</p>
        </div>
        <Button variant="secondary" className="w-fit text-red-700 hover:bg-red-50 hover:text-red-800" disabled={busy} onClick={remove}>Eliminar</Button>
      </div>
      <div className="mt-5 grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-5">
        <div><p className="text-xs font-bold uppercase tracking-wider text-brand-anthracite/65">Tarifa mensual</p><div className="mt-1 flex gap-2"><input aria-label={`Tarifa de ${supplier.name}`} className="w-28 rounded-lg border border-zinc-300 px-2 py-1" type="number" min="0.01" step="0.01" value={rate} onChange={(event) => setRate(event.target.value)} /><Button variant="secondary" loading={busy} onClick={changeRate}>Guardar</Button></div></div>
        <div><p className="text-xs font-bold uppercase tracking-wider text-brand-anthracite/65">Renovación</p><p className="mt-1 font-semibold">{supplier.contract_renewal_date ?? "Sin especificar"}</p></div>
        <div><p className="text-xs font-bold uppercase tracking-wider text-brand-anthracite/65">Moneda</p><p className="mt-1 font-semibold">{supplier.currency}</p></div>
        <div><p className="text-xs font-bold uppercase tracking-wider text-brand-anthracite/65">Correo de contacto</p>{supplier.contact_email ? <a className="mt-1 block truncate font-semibold text-brand-orange-dark hover:underline" href={`mailto:${supplier.contact_email}`}>{supplier.contact_email}</a> : <p className="mt-1 font-semibold">—</p>}</div>
        <div><p className="text-xs font-bold uppercase tracking-wider text-brand-anthracite/65">Estado</p><div className="mt-1 flex flex-col items-start gap-2"><span className="font-semibold">{supplier.status === "active" ? "Activo" : "Suspendido"}</span><Button variant="secondary" disabled={busy} onClick={changeStatus}>Cambiar estado</Button></div></div>
      </div>
      {supplier.notes && <div className="mt-4"><Button variant="secondary" onClick={() => setNotesOpen(true)}>Ver notas</Button></div>}
      {error && <p role="alert" className="mt-4 text-sm text-red-700">{error}</p>}
      <Modal open={notesOpen} onClose={() => setNotesOpen(false)} title={`Notas — ${supplier.name}`}>
        <p className="whitespace-pre-wrap text-sm leading-6 text-brand-anthracite/80">{supplier.notes}</p>
      </Modal>
    </article>
  );
}

export function SupplierDirectoryPanel() {
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [country, setCountry] = useState<SupplierCountry | "">("");
  const [category, setCategory] = useState<SupplierCategory | "">("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSuppliers = useCallback(async () => {
    setLoading(true); setError(null);
    try { setSuppliers(await listSuppliers({ country: country || undefined, category: category || undefined })); }
    catch (requestError) { setError(apiErrorMessage(requestError)); }
    finally { setLoading(false); }
  }, [country, category]);

  // The effect synchronizes the component with the external API when filters change.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void loadSuppliers(); }, [loadSuppliers]);
  const emptyLabel = useMemo(() => country || category ? "Ningún proveedor coincide con estos filtros." : "Todavía no se han añadido proveedores.", [country, category]);

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      <div className="max-w-3xl"><p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-orange-dark">Operaciones de Nexova</p><h1 className="mt-2 text-3xl font-black tracking-tight sm:text-4xl">Directorio de proveedores</h1><p className="mt-3 text-sm leading-6 text-brand-anthracite/70">Gestiona las plataformas y servicios externos utilizados por Nexova Valencia y Miami.</p></div>
      <div className="mt-8 grid gap-4 rounded-2xl border border-brand-lightgray bg-brand-white p-5 shadow-sm sm:grid-cols-2"><Select label="Filtrar por país" placeholder="Todos los países" options={countryOptions} value={country} onChange={(event) => setCountry(event.target.value as SupplierCountry | "")} /><Select label="Filtrar por categoría" placeholder="Todas las categorías" options={categoryOptions} value={category} onChange={(event) => setCategory(event.target.value as SupplierCategory | "")} /></div>
      <div className="mt-8"><SupplierForm onCreated={(supplier) => setSuppliers((current) => [supplier, ...current])} /></div>
      <section className="mt-10"><div className="flex items-center justify-between gap-4"><div><p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-orange-dark">Registros actuales</p><h2 className="mt-1 text-xl font-black">{suppliers.length} {suppliers.length === 1 ? "proveedor" : "proveedores"}</h2></div>{loading && <Spinner size="sm" />}</div>{error && <div role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</div>}{!loading && !error && suppliers.length === 0 && <p className="mt-5 rounded-2xl border border-dashed border-brand-lightgray p-8 text-center text-sm text-brand-anthracite/65">{emptyLabel}</p>}{!loading && <div className="mt-5 space-y-4">{suppliers.map((supplier) => <SupplierRow key={supplier.id} supplier={supplier} onChange={(updated) => setSuppliers((current) => current.map((item) => item.id === updated.id ? updated : item))} onDelete={(id) => setSuppliers((current) => current.filter((item) => item.id !== id))} />)}</div>}</section>
    </div>
  );
}
