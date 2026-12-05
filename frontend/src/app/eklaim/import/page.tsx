"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, FileText, UploadCloud, ArrowRight } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card, StatusBadge } from "@/components/ui/Primitives";

interface BatchItem {
  id: number;
  filename: string;
  file_type: string;
  source_system: string;
  periode: string;
  status: string;
  total_rows: number;
  success_rows: number;
  error_rows: number;
  error_report: Array<{ row: number; raw: string; reason: string }>;
}

export default function EklaimImportPage() {
  const { user, periode } = useAuth();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [targetPeriode, setTargetPeriode] = useState(
    /^\d{4}-\d{2}$/.test(periode) ? periode : "2026-12"
  );
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<BatchItem | null>(null);
  const [errMsg, setErrMsg] = useState("");

  const canEdit = user?.role === "admin";

  const { data: batches } = useQuery<{ items: BatchItem[] }>({
    queryKey: ["eklaim-batches", periode],
    enabled: canEdit,
    queryFn: () =>
      apiFetch<{ items: BatchItem[] }>(
        `/uploads?source_system=eklaim${periode ? `&periode=${encodeURIComponent(periode)}` : ""}`
      ),
  });

  async function handleDirectImport(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setLoading(true);
    setErrMsg("");
    setResult(null);
    try {
      const fd = new FormData();
      fd.append("files", file);
      fd.append("periode", targetPeriode);
      fd.append("source_system", "eklaim");
      fd.append("auto_process", "false");

      const up = await apiFetch<{ uploaded: BatchItem[] }>("/uploads", {
        method: "POST",
        body: fd,
      });
      const batchId = up.uploaded[0].id;
      const imp = await apiFetch<BatchItem>("/eklaim/import", {
        method: "POST",
        body: JSON.stringify({ batch_id: batchId }),
      });
      setResult(imp);
      setFile(null);
      queryClient.invalidateQueries({ queryKey: ["eklaim-batches"] });
      queryClient.invalidateQueries({ queryKey: ["eklaim-claims"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Gagal mengimpor file TXT");
    } finally {
      setLoading(false);
    }
  }

  if (!canEdit) {
    return (
      <Card className="p-8 text-center">
        <h1 className="text-lg font-bold text-slate-900">Akses Khusus Admin</h1>
        <p className="mt-1 text-sm text-slate-500">
          Fitur E-Klaim tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Import E-Klaim (TXT)</h1>
        <p className="mt-1 text-sm text-slate-500">
          Impor file hasil ekspor E-Klaim berformat TXT (tab/pipe/titik-koma),
          parsing otomatis ke field SEP, diagnosis, prosedur, dan tarif, beserta
          laporan baris yang gagal.
        </p>
      </div>

      <Card className="p-6">
        <form onSubmit={handleDirectImport} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold uppercase text-slate-600">
                Periode Klaim
              </label>
              <input
                type="month"
                value={targetPeriode}
                onChange={(e) => setTargetPeriode(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase text-slate-600">
                Pilih File TXT E-Klaim
              </label>
              <input
                type="file"
                accept=".txt"
                disabled={!canEdit}
                onChange={(e) => setFile(e.target.files?.[0] || null)}
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
              />
            </div>
          </div>

          {errMsg && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              {errMsg}
            </div>
          )}

          <button
            type="submit"
            disabled={!file || loading || !canEdit}
            className="inline-flex items-center gap-2 rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50"
          >
            <UploadCloud className="h-4 w-4" />
            {loading ? "Memparsing & Mengimpor..." : "Impor File E-Klaim"}
          </button>
        </form>

        {result && (
          <div className="mt-6 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-semibold text-slate-900">
                <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                Hasil Impor E-Klaim
              </div>
              <Link
                href="/eklaim/claims"
                className="inline-flex items-center gap-1 text-xs font-semibold text-bpjs-700 hover:underline"
              >
                Lihat Data Klaim <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
            <div className="mt-3 grid grid-cols-3 gap-3 text-center text-sm">
              <div className="rounded-lg bg-white p-3">
                <div className="text-lg font-bold text-slate-900">{result.total_rows}</div>
                <div className="text-xs text-slate-500">Total Baris</div>
              </div>
              <div className="rounded-lg bg-white p-3">
                <div className="text-lg font-bold text-emerald-700">{result.success_rows}</div>
                <div className="text-xs text-slate-500">Berhasil Diimpor</div>
              </div>
              <div className="rounded-lg bg-white p-3">
                <div className="text-lg font-bold text-rose-600">{result.error_rows}</div>
                <div className="text-xs text-slate-500">Baris Gagal</div>
              </div>
            </div>

            {result.error_report && result.error_report.length > 0 && (
              <div className="mt-4">
                <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-rose-700">
                  <AlertTriangle className="h-4 w-4" />
                  Laporan Baris Gagal Diimpor
                </div>
                <div className="max-h-48 overflow-auto rounded-lg border border-rose-200 bg-white text-xs">
                  <table className="w-full text-left">
                    <thead className="bg-rose-50 text-rose-800">
                      <tr>
                        <th className="px-3 py-2">Baris</th>
                        <th className="px-3 py-2">Alasan</th>
                        <th className="px-3 py-2">Cuplikan Data</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-rose-100">
                      {result.error_report.map((er, idx) => (
                        <tr key={idx}>
                          <td className="px-3 py-2 font-mono">{er.row}</td>
                          <td className="px-3 py-2 text-rose-700">{er.reason}</td>
                          <td className="px-3 py-2 font-mono text-slate-500">{er.raw}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}
      </Card>

      <Card className="overflow-hidden">
        <div className="border-b border-slate-200 px-5 py-4">
          <h2 className="text-sm font-bold text-slate-900">Riwayat Impor E-Klaim</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">File TXT</th>
                <th className="px-4 py-3">Periode</th>
                <th className="px-4 py-3">Sukses / Gagal</th>
                <th className="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(batches?.items || []).map((b) => (
                <tr key={b.id}>
                  <td className="flex items-center gap-2 px-4 py-3 font-medium">
                    <FileText className="h-4 w-4 text-bpjs-600" />
                    {b.filename}
                  </td>
                  <td className="px-4 py-3">{b.periode}</td>
                  <td className="px-4 py-3 text-xs">
                    <span className="font-semibold text-emerald-700">{b.success_rows}</span> /{" "}
                    <span className="font-semibold text-rose-600">{b.error_rows}</span>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={b.status} />
                  </td>
                </tr>
              ))}
              {(batches?.items || []).length === 0 && (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-slate-500">
                    Belum ada file TXT E-Klaim yang diimpor.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
