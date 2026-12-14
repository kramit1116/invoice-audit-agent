import type { Metadata } from "next";
import { Administration } from "@/components/admin/administration";

export const metadata: Metadata = { title: "Administration" };

export default function AdminPage() {
  return <Administration />;
}
