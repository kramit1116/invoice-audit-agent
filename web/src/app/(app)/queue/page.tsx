import type { Metadata } from "next";
import { Queue } from "@/components/queue/queue";

export const metadata: Metadata = { title: "Invoices" };

export default function QueuePage() {
  return <Queue />;
}
