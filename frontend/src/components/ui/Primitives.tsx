import React from "react";
import { clsx } from "clsx";

export function Card({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={clsx(
        "rounded-xl border border-slate-200 bg-white shadow-sm",
        className
      )}
    >
      {children}
    </div>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const styles: Record<string, string> = {
    kritis: "bg-rose-100 text-rose-800 border-rose-300",
    tinggi: "bg-orange-100 text-orange-800 border-orange-300",
    sedang: "bg-amber-100 text-amber-800 border-amber-300",
    rendah: "bg-slate-100 text-slate-700 border-slate-300",
  };
  const labels: Record<string, string> = {
    kritis: "Kritis",
    tinggi: "Tinggi",
    sedang: "Sedang",
    rendah: "Rendah",
  };
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold",
        styles[severity] || styles.rendah
      )}
    >
      {labels[severity] || severity}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    Lengkap: "bg-emerald-50 text-emerald-700 border-emerald-200",
    Sesuai: "bg-emerald-50 text-emerald-700 border-emerald-200",
    selesai: "bg-emerald-50 text-emerald-700 border-emerald-200",
    diperbaiki: "bg-emerald-50 text-emerald-700 border-emerald-200",
    "Tidak Lengkap": "bg-amber-50 text-amber-800 border-amber-200",
    Parsial: "bg-amber-50 text-amber-800 border-amber-200",
    ditinjau: "bg-sky-50 text-sky-700 border-sky-200",
    diproses: "bg-sky-50 text-sky-700 border-sky-200",
    "Tidak Terbaca": "bg-rose-50 text-rose-700 border-rose-200",
    "Tidak Sesuai": "bg-rose-50 text-rose-700 border-rose-200",
    gagal: "bg-rose-50 text-rose-700 border-rose-200",
    baru: "bg-slate-100 text-slate-700 border-slate-300",
    diabaikan: "bg-slate-100 text-slate-500 border-slate-200",
  };
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium",
        map[status] || "bg-slate-100 text-slate-700 border-slate-200"
      )}
    >
      {status}
    </span>
  );
}
