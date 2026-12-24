"use client";

import { RfpManager } from "@/components/rfp/RfpManager";
import { useParams } from "next/navigation";

export default function RfpTicketPage() {
  const { ticketId } = useParams<{ ticketId: string }>();
  return <RfpManager ticketId={ticketId} />;
}

