"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, Download, ShieldCheck } from "lucide-react";
import { API_BASE_URL, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card, QueryErrorState } from "@/components/ui/Primitives";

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
  const [exportErr, setExportErr] = React.useState("");
  const [exporting, setExporting] = React.useState(false);

  const { data, isLoading, isError, error, refetch } = useQuery<{
    items: AuditLogEntry[];
  }>({
    queryKey: ["audit-logs"],
    queryFn: () => apiFetch<{ items: AuditLogEntry[] }>("/audit-logs"),
  });

  async function handleExport() {
    setExportErr("");
    setExporting(true);
    try {
      const token = getStoredToken();
      const url = `${API_BASE_URL}/reports/export${
        periode ? `?periode=${encodeURIComponent(periode)}` : ""
      }`;
      const res = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) {
        throw new Error(`Gagal mengunduh laporan Excel (${res.status})`);
      }
      const blob = await res.blob();
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objectUrl;
      a.download = `laporan_audit_bpjs_${periode || "semua"}.xlsx`;
      a.click();
      URL.revokeObjectURL(objectUrl);
    } catch (err: unknown) {
      setExportErr(
        err instanceof Error ? err.message : "Gagal mengunduh laporan Excel."
      );
    } finally {
      setExporting(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
            Laporan Hasil Audit &amp; Log Aktivitas
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Ekspor laporan Excel multi-sheet (Temuan Validasi, Kelengkapan RM,
            Kesesuaian Dokumen, Data E-Klaim) serta jejak audit UU PDP.
          </p>
        </div>

        <button
          type="button"
          onClick={handleExport}
          disabled={exporting}
          className="inline-flex min-h-[44px] items-center gap-2 self-start rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
        >
          <Download className="h-4 w-4" aria-hidden="true" />
          {exporting ? "Mengunduh..." : "Unduh Laporan Excel (.xlsx)"}
        </button>
      </div>

      {exportErr && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {exportErr}
          </span>
          <button
            type="button"
            onClick={() => setExportErr("")}
            className="text-xs font-semibold text-rose-800 hover:underline"
          >
            Tutup
          </button>
        </div>
      )}

      {isError ? (
        <QueryErrorState
          title="Gagal memuat log aktivitas audit"
          error={error}
          onRetry={() => refetch()}
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="flex items-center gap-2 border-b border-slate-200 px-5 py-4">
            <ShieldCheck className="h-5 w-5 text-bpjs-700" aria-hidden="true" />
            <h2 className="text-sm font-bold text-slate-900">
              Log Audit Keamanan &amp; Privasi (UU Pelindungan Data Pribadi)
            </h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-3">Waktu</th>
                  <th className="px-4 py-3">Pengguna</th>
                  <th className="px-4 py-3">Aksi</th>
                  <th className="px-4 py-3">Detail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {isLoading ? (
                  <tr>
                    <td colSpan={4} className="px-4 py-8 text-center text-slate-600">
                      Memuat jejak log audit aktivitas...
                    </td>
                  </tr>
                ) : (data?.items || []).length === 0 ? (
                  <tr>
                    <td colSpan={4} className="px-4 py-8 text-center text-slate-600">
                      Belum ada catatan aktivitas audit yang tercatat.
                    </td>
                  </tr>
                ) : (
                  (data?.items || []).map((log) => (
                    <tr key={log.id} className="hover:bg-slate-50">
                      <td className="whitespace-nowrap px-4 py-2.5 tabular-nums text-slate-600">
                        {log.created_at
                          ? new Date(log.created_at).toLocaleString("id-ID")
                          : "-"}
                      </td>
                      <td className="px-4 py-2.5 font-semibold text-slate-900">
                        {log.username}
                      </td>
                      <td className="px-4 py-2.5">
                        <span className="rounded bg-slate-100 px-2 py-0.5 font-mono font-semibold text-slate-800">
                          {log.action}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-slate-700">{log.detail}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
