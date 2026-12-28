"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { Button, Input, Select, Spinner } from "@/components/ui";
import { createInbound, listProducts, listProgrammes, inventoryErrorMessage } from "@/lib/inventory";
import { listSuppliers } from "@/lib/suppliers-api";
import { nexovaApi } from "@/lib/nexova-api";
import { useFormLifecycleTracking, markFormAsSubmitted } from "@/hooks/useFormLifecycleTracking";
import {
  INVENTORY_OFFICE_OPTIONS,
  type AssetEntryCreate,
  type AssetWithStock,
  type Programme,
} from "@/types/inventory";
import type { Supplier, SupplierCountry } from "@/types/supplier";

interface InboundFormPanelProps {
  initialProductId?: string | null;
}

interface SupplierLoadResult {
  country: SupplierCountry;
  suppliers: Supplier[];
  error: string | null;
}

const EMPTY_FORM: AssetEntryCreate = {
  asset_id: 0,
  programme_id: "",
  quantity: 0,
  unit_cost: 0,
  supplier: "",
  office: "Valencia",
};

export function InboundFormPanel({ initialProductId = null }: InboundFormPanelProps) {
  // Track form_opened and form_abandoned lifecycle
  const instanceId = useFormLifecycleTracking({
    formId: "inbound-form",
    trackOpen: true,
    trackAbandon: true,
  });

  const [products, setProducts] = useState<AssetWithStock[]>([]);
  const [programmes, setProgrammes] = useState<Programme[]>([]);
  const [supplierLoadResult, setSupplierLoadResult] = useState<SupplierLoadResult | null>(null);
  const [loadingProducts, setLoadingProducts] = useState(true);
  const [productError, setProductError] = useState<string | null>(null);

  const [form, setForm] = useState<AssetEntryCreate>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<{
    id: number;
    productName: string;
    quantity: number;
  } | null>(null);

  const loadProducts = useCallback(async () => {
    setLoadingProducts(true);
    setProductError(null);
    try {
      const [items, availableProgrammes] = await Promise.all([
        listProducts(nexovaApi), listProgrammes(nexovaApi),
      ]);
      setProducts(items);
      setProgrammes(availableProgrammes);
      setForm((current) => {
        if (!initialProductId) return current;
        const preselected = items.find((p) => String(p.id) === initialProductId);
        if (!preselected) return current;
        if (current.asset_id !== 0) return current;
        return { ...current, asset_id: preselected.id, office: preselected.office as AssetEntryCreate["office"] };
      });
    } catch (requestError) {
      setProductError(
        inventoryErrorMessage(requestError, "No se pudieron cargar los productos.") ?? "",
      );
    } finally {
      setLoadingProducts(false);
    }
  }, [initialProductId]);

  // Synchronizes the form options with the external inventory API on mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void loadProducts(); }, [loadProducts]);

  const selectedProduct = useMemo(
    () => products.find((p) => p.id === form.asset_id) ?? null,
    [products, form.asset_id],
  );

  const supplierCountry: SupplierCountry | null =
    selectedProduct?.office === "Valencia"
      ? "Spain"
      : selectedProduct?.office === "Miami"
        ? "USA"
        : null;
  const supplierResult = supplierCountry && supplierLoadResult?.country === supplierCountry
    ? supplierLoadResult
    : null;
  const suppliers = supplierResult?.suppliers ?? [];
  const loadingSuppliers = Boolean(supplierCountry && !supplierResult);
  const supplierError = supplierResult?.error ?? null;
  const selectedSupplier = suppliers.find((supplier) => supplier.name === form.supplier) ?? null;

  // Load active suppliers only for the country of the selected product.
  useEffect(() => {
    let isCurrentRequest = true;
    if (!supplierCountry) return () => { isCurrentRequest = false; };

    void listSuppliers({ country: supplierCountry })
      .then((items) => {
        if (isCurrentRequest) {
          setSupplierLoadResult({
            country: supplierCountry,
            suppliers: items.filter(
              (supplier) => supplier.country === supplierCountry && supplier.status === "active",
            ),
            error: null,
          });
        }
      })
      .catch((requestError: unknown) => {
        if (isCurrentRequest) {
          setSupplierLoadResult({
            country: supplierCountry,
            suppliers: [],
            error: inventoryErrorMessage(requestError, "No se pudieron cargar los proveedores.") ?? "",
          });
        }
      })

    return () => { isCurrentRequest = false; };
  }, [supplierCountry]);

  function updateField<K extends keyof AssetEntryCreate>(
    key: K,
    value: AssetEntryCreate[K],
  ) {
    // Any edit on the form is a fresh entry: hide the previous confirmation
    // (and any stale error) so the success message only shows right after a
    // successful creation.
    setCreated(null);
    setError(null);
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedSupplier || selectedSupplier.country !== supplierCountry || selectedSupplier.status !== "active") {
      setError("Selecciona un proveedor activo del mismo país que el producto.");
      return;
    }
    setSaving(true);
    setError(null);
    setCreated(null);
    const payload: AssetEntryCreate = {
      ...form,
      quantity: Number(form.quantity),
      unit_cost: Number(form.unit_cost),
    };
    try {
      const createdOrder = await createInbound(nexovaApi, payload);
      // Inventory business events are durably queued by the API transaction.
      // Mark form as successfully submitted to prevent form_abandoned tracking
      markFormAsSubmitted(instanceId);
      setCreated({
        id: createdOrder.id,
        productName: selectedProduct?.name ?? `product ${createdOrder.asset_id}`,
        quantity: payload.quantity,
      });
      // Reset only the form fields — the confirmation banner must stay visible.
      setForm({ ...EMPTY_FORM });
    } catch (requestError) {
      setError(
        inventoryErrorMessage(requestError, "No se pudo registrar la entrada.") ?? "",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      <div className="max-w-3xl">
        <p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-orange-dark">
          Operaciones de Nexova
        </p>
        <h1 className="mt-2 text-3xl font-black tracking-tight sm:text-4xl">
          Registrar entrada
        </h1>
        <p className="mt-3 text-sm leading-6 text-brand-anthracite/70">
          Registra la recepción de productos de inventario.
        </p>
      </div>

      <section className="mt-10">
        <form
          className="rounded-2xl border border-brand-lightgray bg-brand-white p-5 shadow-sm sm:p-6"
          onSubmit={submit}
          data-form-id="inbound-form"
        >
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div className="sm:col-span-2 lg:col-span-3">
              <Select
                label="Producto"
                placeholder={
                  loadingProducts
                    ? "Cargando productos…"
                    : productError
                      ? "Productos no disponibles"
                      : "Selecciona un producto"
                }
                options={products.map((product) => ({
                  value: String(product.id),
                  label: `${product.name} (${product.sku})`,
                }))}
                value={form.asset_id ? String(form.asset_id) : ""}
                onChange={(event) =>
                  {
                    const product = products.find((item) => item.id === Number(event.target.value));
                    setCreated(null);
                    setError(null);
                    setForm((current) => ({
                      ...current,
                      asset_id: product?.id ?? 0,
                      office: (product?.office ?? current.office) as AssetEntryCreate["office"],
                      supplier: "",
                    }));
                  }
                }
                disabled={loadingProducts || products.length === 0}
              />
              {productError && (
                <p role="alert" className="mt-1 text-xs text-red-600">
                  {productError}
                </p>
              )}
            </div>
            <div className="sm:col-span-2 lg:col-span-3">
              <Select
                label="Programa"
                required
                placeholder="Selecciona un programa"
                options={programmes.map((programme) => ({ value: programme.programme_id, label: programme.name }))}
                value={form.programme_id}
                onChange={(event) => updateField("programme_id", event.target.value)}
                disabled={loadingProducts || programmes.length === 0}
              />
            </div>
            <Input
              label="Cantidad"
              required
              min={1}
              step="1"
              type="number"
              value={form.quantity || ""}
              onChange={(event) =>
                updateField("quantity", Number(event.target.value))
              }
            />
            <Input
              label="Coste por unidad"
              required
              min={0}
              step="0.01"
              type="number"
              value={form.unit_cost || ""}
              onChange={(event) => updateField("unit_cost", Number(event.target.value))}
            />
            <div>
              <Select
                label="Proveedor"
                required
                placeholder={
                  !selectedProduct
                    ? "Selecciona primero un producto"
                    : loadingSuppliers
                      ? "Cargando proveedores…"
                      : supplierError
                        ? "Proveedores no disponibles"
                        : "Selecciona un proveedor"
                }
                options={suppliers.map((supplier) => ({
                  value: supplier.name,
                  label: supplier.name,
                }))}
                value={form.supplier}
                onChange={(event) => updateField("supplier", event.target.value)}
                disabled={!supplierCountry || loadingSuppliers || suppliers.length === 0}
              />
              {supplierError ? (
                <p role="alert" className="mt-1 text-xs text-red-600">{supplierError}</p>
              ) : selectedProduct && !loadingSuppliers && suppliers.length === 0 ? (
                <p className="mt-1 text-xs leading-5 text-brand-anthracite/70">
                  No hay proveedores activos para {supplierCountry ?? "el país del producto"}. Añádelo primero en{" "}
                  <Link href="/suppliers" className="font-semibold text-brand-orange-dark underline underline-offset-2">
                    Proveedores
                  </Link>.
                </p>
              ) : null}
            </div>
            <Select
              label="Sede"
              options={INVENTORY_OFFICE_OPTIONS}
              value={form.office}
              disabled
            />
          </div>

          {selectedProduct && (
            <p className="mt-4 text-sm text-brand-anthracite/70">
              Existencias actuales de{" "}
              <span className="font-semibold">{selectedProduct.name}</span>:{" "}
              <span className="font-semibold">{selectedProduct.current_stock} {selectedProduct.current_stock === 1 ? "unidad" : "unidades"}</span>
            </p>
          )}

          {error && (
            <p role="alert" className="mt-4 text-sm text-red-700">
              {error}
            </p>
          )}

          {created && (
            <div
              role="status"
              className="mt-4 flex items-start gap-3 rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-800"
            >
              <span
                aria-hidden="true"
                className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-green-600 text-xs font-black text-white"
              >
                ✓
              </span>
              <div>
                <p className="font-bold">Entrada de inventario n.º {created.id} registrada correctamente.</p>
                <p className="mt-0.5 text-green-700">
                  Se han añadido {created.quantity} {created.quantity === 1 ? "unidad" : "unidades"} de {created.productName} a las existencias.
                </p>
              </div>
            </div>
          )}

          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Button type="submit" loading={saving}>
              Registrar entrada
            </Button>
            <Link
              href="/inventory/products"
              className="inline-flex items-center justify-center gap-2 rounded-full border border-brand-lightgray bg-brand-white px-5 py-2.5 text-sm font-semibold text-brand-anthracite transition-colors hover:bg-brand-lightgray/50"
            >
              Volver a las existencias actuales
            </Link>
          </div>
          {loadingProducts && (
            <div className="mt-4 flex items-center gap-2 text-sm text-brand-anthracite/65">
              <Spinner size="sm" /> Cargando productos…
            </div>
          )}
        </form>
      </section>
    </div>
  );
}