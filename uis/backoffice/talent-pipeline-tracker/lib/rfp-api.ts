import { nexovaApi, type NexovaApiClient } from "./nexova-api.ts";
import type { RfpTicket } from "../types/rfp.ts";

export async function uploadRfp(file: File, client: NexovaApiClient = nexovaApi): Promise<{ id: string; status: "analizando" }> {
  const form = new FormData();
  form.append("file", file);
  return client.request("/rfp/tickets", { method: "POST", auth: true, body: form });
}

export function getRfpTicket(ticketId: string, client: NexovaApiClient = nexovaApi): Promise<RfpTicket> {
  return client.request(`/rfp/tickets/${encodeURIComponent(ticketId)}`, { auth: true });
}
