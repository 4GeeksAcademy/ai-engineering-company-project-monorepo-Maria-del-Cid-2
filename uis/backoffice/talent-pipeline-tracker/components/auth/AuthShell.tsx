"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Button, Spinner } from "@/components/ui";
import { LayoutTelemetryProvider } from "@/components/auth/LayoutTelemetryProvider";
import {
  getAccountNavigationLinks,
  logoutAndRedirect,
  requiresAuthentication,
} from "@/lib/auth-navigation";

type DropdownName = "candidates" | "operations" | "support" | "management" | "reports" | "account";

const baseLinkClass =
  "text-sm font-semibold uppercase tracking-[0.12em] text-brand-anthracite/75 transition-colors hover:text-brand-orange-dark focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-brand-orange";
const menuLinkClass =
  "block rounded-md px-3 py-2 text-sm font-semibold text-brand-anthracite/80 transition-colors hover:bg-brand-lightgray/50 hover:text-brand-orange-dark focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-brand-orange";

function Chevron({ open }: { open: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={`text-xs transition-transform ${open ? "rotate-180" : ""}`}
    >
      v
    </span>
  );
}

function NavigationLink({
  href,
  children,
  onSelect,
  className = baseLinkClass,
  role,
}: {
  href: string;
  children: ReactNode;
  onSelect: () => void;
  className?: string;
  role?: "menuitem";
}) {
  return (
    <Link href={href} className={className} onClick={onSelect} role={role}>
      {children}
    </Link>
  );
}

function NavigationDropdown({
  id,
  label,
  open,
  onToggle,
  onSelect,
  children,
}: {
  id: string;
  label: string;
  open: boolean;
  onToggle: () => void;
  onSelect: () => void;
  children: ReactNode;
}) {
  return (
    <div className="relative">
      <button
        type="button"
        className={`${baseLinkClass} inline-flex min-h-10 items-center gap-2 rounded-md px-2 py-2`}
        aria-expanded={open}
        aria-controls={id}
        onClick={onToggle}
      >
        {label}
        <Chevron open={open} />
      </button>
      {open && (
        <div
          id={id}
          role="menu"
          className="absolute left-0 top-full z-20 mt-2 min-w-56 rounded-lg border border-brand-lightgray bg-brand-white p-2 shadow-lg"
        >
          <div onClick={onSelect}>{children}</div>
        </div>
      )}
    </div>
  );
}

export function AuthShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { status, logout, validateSession } = useAuth();
  const protectedRoute = requiresAuthentication(pathname);
  const accountNavigationLinks = getAccountNavigationLinks(status);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [openDropdown, setOpenDropdown] = useState<DropdownName | null>(null);
  const navigationRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (protectedRoute && status === "unauthenticated") {
      router.replace("/login");
    }
  }, [protectedRoute, router, status]);

  useEffect(() => {
    function handleDocumentPointerDown(event: PointerEvent) {
      if (!navigationRef.current?.contains(event.target as Node)) {
        setOpenDropdown(null);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpenDropdown(null);
      setMobileOpen(false);
    }

    document.addEventListener("pointerdown", handleDocumentPointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handleDocumentPointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, []);

  function handleLogout() {
    setMobileOpen(false);
    setOpenDropdown(null);
    logoutAndRedirect(logout, (path) => router.replace(path));
  }

  function closeNavigation() {
    setMobileOpen(false);
    setOpenDropdown(null);
  }

  function toggleDropdown(name: DropdownName) {
    setOpenDropdown((current) => (current === name ? null : name));
  }

  function renderIncidentLinks(menuItems = false) {
    return (
      <>
        <NavigationLink href="/incidents" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Análisis de incidencias
        </NavigationLink>
        <NavigationLink href="/incidents/manager" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Gestión de incidencias
        </NavigationLink>
      </>
    );
  }

  function renderInventoryLinks(menuItems = false) {
    return (
      <>
        <NavigationLink href="/inventory/products" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Existencias actuales
        </NavigationLink>
        <NavigationLink href="/inventory/programmes" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Programas
        </NavigationLink>
        <NavigationLink href="/inventory/orders/inbound" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Entradas
        </NavigationLink>
        <NavigationLink href="/inventory/orders/outbound" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Salidas
        </NavigationLink>
        <NavigationLink href="/inventory/orders" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Historial de pedidos
        </NavigationLink>
      </>
    );
  }

  function renderReportLinks(menuItems = false) {
    return (
      <>
        <NavigationLink href="/reports/system-analytics" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Analítica del sistema
        </NavigationLink>
        <NavigationLink href="/reports/business-analysis" onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
          Análisis de negocio
        </NavigationLink>
      </>
    );
  }

  function renderAccountLinks(menuItems = false) {
    return (
      <>
        {accountNavigationLinks.map(({ label, href }) => (
          <NavigationLink key={href} href={href} onSelect={closeNavigation} className={menuLinkClass} role={menuItems ? "menuitem" : undefined}>
            {label}
          </NavigationLink>
        ))}
        {status === "authenticated" && (
          <button type="button" role={menuItems ? "menuitem" : undefined} className={`${menuLinkClass} w-full text-left`} onClick={handleLogout}>
            Cerrar sesión
          </button>
        )}
      </>
    );
  }

  function renderNavigation({ mobile = false }: { mobile?: boolean } = {}) {
    const wrapperClass = mobile
      ? "grid gap-1 border-t border-brand-lightgray px-4 py-4"
      : "hidden min-w-0 items-center justify-center gap-1 md:flex";
    return (
      <nav ref={mobile ? undefined : navigationRef} aria-label="Navegación principal" className={wrapperClass}>
        {mobile ? (
          <div className="border-t border-brand-lightgray/70 pt-2">
            <p className="px-3 py-2 text-xs font-bold uppercase tracking-[0.14em] text-brand-anthracite/65">Candidaturas</p>
            <NavigationLink href="/" onSelect={closeNavigation} className={menuLinkClass}>Listado de candidaturas</NavigationLink>
          </div>
        ) : (
          <NavigationDropdown id="desktop-candidates-menu" label="Candidaturas" open={openDropdown === "candidates"} onToggle={() => toggleDropdown("candidates")} onSelect={closeNavigation}>
            <NavigationLink href="/" onSelect={closeNavigation} className={menuLinkClass} role="menuitem">Listado de candidaturas</NavigationLink>
          </NavigationDropdown>
        )}
        {mobile ? (
          <div className="border-t border-brand-lightgray/70 pt-2">
            <p className="px-3 py-2 text-xs font-bold uppercase tracking-[0.14em] text-brand-anthracite/65">Asistencia</p>
            <NavigationLink href="/knowledge" onSelect={closeNavigation} className={menuLinkClass}>Nexova Responde</NavigationLink>
            {renderIncidentLinks()}
          </div>
        ) : (
          <NavigationDropdown
            id="desktop-support-menu"
            label="Asistencia"
            open={openDropdown === "support"}
            onToggle={() => toggleDropdown("support")}
            onSelect={closeNavigation}
          >
            <NavigationLink href="/knowledge" onSelect={closeNavigation} className={menuLinkClass} role="menuitem">Nexova Responde</NavigationLink>
            {renderIncidentLinks(true)}
          </NavigationDropdown>
        )}
        {mobile ? (
          <div className="border-t border-brand-lightgray/70 pt-2">
            <p className="px-3 py-2 text-xs font-bold uppercase tracking-[0.14em] text-brand-anthracite/65">Operaciones</p>
            <NavigationLink href="/suppliers" onSelect={closeNavigation} className={menuLinkClass}>Proveedores</NavigationLink>
            {renderInventoryLinks()}
          </div>
        ) : (
          <NavigationDropdown
            id="desktop-operations-menu"
            label="Operaciones"
            open={openDropdown === "operations"}
            onToggle={() => toggleDropdown("operations")}
            onSelect={closeNavigation}
          >
            <NavigationLink href="/suppliers" onSelect={closeNavigation} className={menuLinkClass} role="menuitem">Proveedores</NavigationLink>
            {renderInventoryLinks(true)}
          </NavigationDropdown>
        )}
        {mobile ? (
          <div className="border-t border-brand-lightgray/70 pt-2">
            <p className="px-3 py-2 text-xs font-bold uppercase tracking-[0.14em] text-brand-anthracite/65">Solicitudes e informes</p>
            <NavigationLink href="/rfps" onSelect={closeNavigation} className={menuLinkClass}>Solicitudes RFP</NavigationLink>
            {renderReportLinks()}
          </div>
        ) : (
          <NavigationDropdown
            id="desktop-reports-menu"
            label="Solicitudes e informes"
            open={openDropdown === "reports"}
            onToggle={() => toggleDropdown("reports")}
            onSelect={closeNavigation}
          >
            <NavigationLink href="/rfps" onSelect={closeNavigation} className={menuLinkClass} role="menuitem">Solicitudes RFP</NavigationLink>
            {renderReportLinks(true)}
          </NavigationDropdown>
        )}
        {mobile ? (
          <div className="border-t border-brand-lightgray/70 pt-2">
            <p className="px-3 py-2 text-xs font-bold uppercase tracking-[0.14em] text-brand-anthracite/65">
              {status === "authenticated" ? "Mi cuenta" : "Cuenta"}
            </p>
            {renderAccountLinks()}
          </div>
        ) : (
          <NavigationDropdown
            id="desktop-account-menu"
            label={status === "authenticated" ? "Mi cuenta" : "Cuenta"}
            open={openDropdown === "account"}
            onToggle={() => toggleDropdown("account")}
            onSelect={closeNavigation}
          >
            {renderAccountLinks(true)}
          </NavigationDropdown>
        )}
      </nav>
    );
  }

  return (
    <>
      <LayoutTelemetryProvider />
      <header className="sticky top-0 z-50 w-full border-b border-brand-lightgray bg-brand-white/95 backdrop-blur">
        <div ref={navigationRef} className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="grid min-h-16 grid-cols-[1fr_auto_1fr] items-center gap-3">
          <Link href="/" className="justify-self-start text-lg font-black tracking-tight text-brand-anthracite">
            Nexova
          </Link>
          {renderNavigation()}
          <button
            type="button"
            className="col-start-3 inline-flex min-h-10 min-w-10 items-center justify-self-end rounded-md border border-brand-lightgray text-brand-anthracite hover:bg-brand-lightgray/40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-orange md:hidden"
            aria-label={mobileOpen ? "Cerrar menú de navegación" : "Abrir menú de navegación"}
            aria-expanded={mobileOpen}
            aria-controls="mobile-navigation"
            onClick={() => setMobileOpen((current) => !current)}
          >
            <span className="sr-only">{mobileOpen ? "Cerrar menú" : "Abrir menú"}</span>
            <span aria-hidden="true" className="text-xl leading-none">{mobileOpen ? "×" : "☰"}</span>
          </button>
          </div>
          {mobileOpen && (
            <div id="mobile-navigation" className="md:hidden">
              {renderNavigation({ mobile: true })}
            </div>
          )}
        </div>
      </header>
      <main className="flex-1">
        {protectedRoute && status !== "authenticated" ? (
          <section className="mx-auto max-w-3xl px-4 py-12 sm:px-6 lg:px-8">
            {status === "error" ? (
              <div role="alert" className="space-y-4">
                <p>No se pudo verificar tu sesión.</p>
                <Button type="button" variant="secondary" onClick={() => void validateSession()}>
                  Reintentar
                </Button>
              </div>
            ) : (
              <div role="status" aria-busy="true" className="flex items-center gap-3">
                <Spinner size="sm" />
                <span>Comprobando sesión…</span>
              </div>
            )}
          </section>
        ) : (
          children
        )}
      </main>
    </>
  );
}