import type { SessionStatus } from "@/types/auth";

const protectedRoutes = [
  "/knowledge",
  "/suppliers",
  "/incidents/manager",
  "/rfps",
  "/account/profile",
  "/account/change-password",
  "/inventory/products",
  "/inventory/orders/inbound",
  "/inventory/orders/outbound",
  "/inventory/orders",
  "/reports/system-analytics",
  "/reports/business-analysis",
];

export interface AccountNavigationLink {
  label: string;
  href: string;
}

const unauthenticatedLinks: AccountNavigationLink[] = [
  { label: "Iniciar sesión", href: "/login" },
  { label: "Crear cuenta", href: "/register" },
  { label: "Restablecer contraseña", href: "/forgot-password" },
];

const authenticatedLinks: AccountNavigationLink[] = [
  { label: "Mi perfil", href: "/account/profile" },
  { label: "Cambiar contraseña", href: "/account/change-password" },
];

export function shouldShowLogout(status: SessionStatus): boolean {
  return status === "authenticated";
}

export function getAccountNavigationLinks(
  status: SessionStatus,
): AccountNavigationLink[] {
  if (status === "unauthenticated" || status === "loading" || status === "error") {
    return unauthenticatedLinks;
  }
  if (status === "authenticated") return authenticatedLinks;
  return unauthenticatedLinks;
}

export function requiresAuthentication(pathname: string): boolean {
  return protectedRoutes.some(
    (route) => pathname === route || pathname.startsWith(`${route}/`),
  );
}

export function logoutAndRedirect(
  logout: () => void,
  redirect: (path: string) => void,
): void {
  logout();
  redirect("/login");
}