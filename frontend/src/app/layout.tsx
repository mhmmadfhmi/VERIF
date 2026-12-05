import type { Metadata } from "next";
import "./globals.css";
import { Providers } from "@/components/Providers";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: "Aplikasi Audit Klaim BPJS - RSUD Sultan Suriansyah",
  description:
    "Sistem pemeriksaan klaim BPJS sebelum pengajuan (E-Klaim, V-Claim, Rekam Medis & Kesesuaian Dokumen)",
  icons: {
    icon: "/rs-susu.png",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="id">
      <body>
        <Providers>
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
