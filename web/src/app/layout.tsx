import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import { Providers } from "@/components/providers";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Invoice audit", template: "%s · Invoice audit" },
  description: "Check supplier invoices against orders, receipts and GST rules.",
  robots: { index: false },
};

export const viewport: Viewport = { themeColor: "#eff1ec" };

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  await headers(); // render per request, so that the nonce from proxy.ts is used
  return (
    <html lang="en-IN">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
