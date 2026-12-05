"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, ShieldCheck } from "lucide-react";
import { API_BASE_URL, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card } from "@/components/ui/Primitives";

interface AuditLogEntry {
  id: number;
  username: string;
  action: string;
  resource_type: string;
  resource_id: string;
  detail: string;
  ip_address: string;
  created_at: string;
}

export default function LaporanPage() {
  const { periode } = useAuth();

  const { data } = useQuery<{ items: AuditLogEntry[] }>({
    queryKey: ["audit-logs"],
    queryFn: () => apiFetch<{ items: AuditLogEntry[] }>("/audit-logs"),
  });

  async function handleExport() {
    const token = getStoredToken();
    const url = `${API_BASE_URL}/reports/export${
      periode ? `?periode=${encodeURIComponent(periode)}` : ""
    }`;
    const res = await fetch(url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `laporan_audit_bpjs_${periode || "semua"}.xlsx`;
    a.click();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Laporan Hasil Audit &amp; Log Aktivitas
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Ekspor laporan Excel multi-sheet (Temuan Validasi, Kelengkapan RM,
            Kesesuaian Dokumen, Data E-Klaim) serta jejak audit UU PDP.
          </p>
        </div>

        <button
          type="button"
          onClick={handleExport}
          className="inline-flex items-center gap-2 rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700"
        >
          <Download className="h-4 w-4" />
          Unduh Laporan Excel (.xlsx)
        </button>
      </div>

      <Card className="overflow-hidden">
        <div className="flex items-center gap-2 border-b border-slate-200 px-5 py-4">
          <ShieldCheck className="h-5 w-5 text-bpjs-600" />
          <h2 className="text-sm font-bold text-slate-900">
            Log Audit Keamanan &amp; Privasi (UU Pelindungan Data Pribadi)
          </h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 font-semibold uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Waktu</th>
                <th className="px-4 py-3">Pengguna</th>
                <th className="px-4 py-3">Aksi</th>
                <th className="px-4 py-3">Detail</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(data?.items || []).map((log) => (
                <tr key={log.id} className="hover:bg-slate-50">
                  <td className="whitespace-nowrap px-4 py-2.5 text-slate-500">
                    {log.created_at
                      ? new Date(log.created_at).toLocaleString("id-ID")
                      : "-"}
                  </td>
                  <td className="px-4 py-2.5 font-semibold text-slate-800">
                    {log.username}
                  </td>
                  <td className="px-4 py-2.5">
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono font-semibold text-slate-700">
                      {log.action}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-slate-600">{log.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
