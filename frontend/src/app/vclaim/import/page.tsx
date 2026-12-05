"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, Eye, EyeOff, FileSpreadsheet, Lock, UploadCloud } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card } from "@/components/ui/Primitives";

interface PreviewMappingRes {
  batch_id: number;
  filename: string;
  columns: string[];
  canonical_fields: string[];
  detected_mapping: Record<string, string>;
  preview_rows: Array<Record<string, string>>;
  total_rows: number;
}

const FIELD_LABELS: Record<string, string> = {
  no_sep: "No. SEP (Wajib)",
  no_kartu: "No. Kartu BPJS",
  no_rm: "No. Rekam Medis",
  nama_pasien: "Nama Pasien / Peserta",
  tgl_sep: "Tanggal SEP / Kunjungan",
  tgl_pulang: "Tanggal Pulang",
  poli_tujuan: "Poli Tujuan",
  jenis_pelayanan: "Layanan (RI / RJ)",
  kelas_rawat: "Kelas Rawat",
  diagnosa_awal: "Diagnosa Awal (ICD-10)",
  faskes_perujuk: "Faskes Perujuk",
  dpjp: "DPJP",
  status_klaim: "Status Klaim",
  biaya_diajukan: "Biaya Diajukan / Tarif RS",
  biaya_disetujui: "Biaya Disetujui / INA-CBG",
  pcare_kode_faskes: "Kode Faskes PCare",
  pcare_diagnosa: "Diagnosa PCare",
};

export default function VclaimImportPage() {
  const { user, periode } = useAuth();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [excelPassword, setExcelPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [uploadedBatchId, setUploadedBatchId] = useState<number | null>(null);
  const [targetPeriode, setTargetPeriode] = useState(
    /^\d{4}-\d{2}$/.test(periode) ? periode : "2026-12"
  );
  const [preview, setPreview] = useState<PreviewMappingRes | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [importResult, setImportResult] = useState<{
    success_rows: number;
    error_rows: number;
  } | null>(null);
  const [errMsg, setErrMsg] = useState("");

  const canEdit = user?.role === "admin";

  async function handleAnalyzeExcel(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setLoading(true);
    setErrMsg("");
    setImportResult(null);
    try {
      let batchId = uploadedBatchId;
      if (!batchId) {
        const fd = new FormData();
        fd.append("files", file);
        fd.append("periode", targetPeriode);
        fd.append("source_system", "vclaim");
        fd.append("auto_process", "false");

        const up = await apiFetch<{ uploaded: Array<{ id: number }> }>("/uploads", {
          method: "POST",
          body: fd,
        });
        batchId = up.uploaded[0].id;
        setUploadedBatchId(batchId);
      }

      const prev = await apiFetch<PreviewMappingRes>(
        `/vclaim/preview-mapping/${batchId}`,
        {
          method: "POST",
          body: JSON.stringify({ password: excelPassword || "" }),
        }
      );
      setPreview(prev);
      setMapping(prev.detected_mapping);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Gagal membaca Excel");
    } finally {
      setLoading(false);
    }
  }

  async function handleConfirmImport() {
    if (!preview) return;
    setLoading(true);
    setErrMsg("");
    try {
      const res = await apiFetch<{ success_rows: number; error_rows: number }>(
        "/vclaim/import",
        {
          method: "POST",
          body: JSON.stringify({
            batch_id: preview.batch_id,
            column_mapping: mapping,
            excel_password: excelPassword || "",
          }),
        }
      );
      setImportResult(res);
      queryClient.invalidateQueries({ queryKey: ["vclaim-visits"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Gagal mengimpor V-Claim");
    } finally {
      setLoading(false);
    }
  }

  if (!canEdit) {
    return (
      <Card className="p-8 text-center">
        <h1 className="text-lg font-bold text-slate-900">Akses Khusus Admin</h1>
        <p className="mt-1 text-sm text-slate-500">
          Fitur V-Claim tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">
          Import V-Claim (Excel / CSV)
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Unggah file ekspor Data V-Claim Kunjungan (.xls / .xlsx / .csv), periksa pemetaan kolom
          otomatis, dan lakukan koreksi manual sebelum impor final.
        </p>
      </div>

      <Card className="p-6">
        <form onSubmit={handleAnalyzeExcel} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-semibold uppercase text-slate-600">
                Periode Kunjungan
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
                File Data V-Claim (.xls / .xlsx / .csv)
              </label>
              <input
                type="file"
                accept=".xls,.xlsx,.csv"
                disabled={!canEdit}
                onChange={(e) => {
                  setFile(e.target.files?.[0] || null);
                  setUploadedBatchId(null);
                  setPreview(null);
                  setErrMsg("");
                }}
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase text-slate-600">
                Password File Excel (Jika Ada)
              </label>
              <div className="relative mt-1.5">
                <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  type={showPassword ? "text" : "password"}
                  value={excelPassword}
                  onChange={(e) => setExcelPassword(e.target.value)}
                  placeholder="Kosongkan jika tanpa password"
                  className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-9 text-sm focus:border-bpjs-500 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((p) => !p)}
                  className="absolute right-2.5 top-2.5 text-slate-400 hover:text-slate-600"
                  title={showPassword ? "Sembunyikan password" : "Lihat password"}
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" />
                  ) : (
                    <Eye className="h-4 w-4" />
                  )}
                </button>
              </div>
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
            {loading ? "Membaca Kolom..." : "Deteksi Kolom Excel"}
          </button>
        </form>
      </Card>

      {preview && (
        <Card className="p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-4">
            <div className="flex items-center gap-2">
              <FileSpreadsheet className="h-5 w-5 text-emerald-600" />
              <div>
                <h2 className="text-base font-bold text-slate-900">
                  Pemetaan Kolom Otomatis &amp; Koreksi Manual
                </h2>
                <p className="text-xs text-slate-500">
                  File: {preview.filename} ({preview.total_rows} baris data)
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={handleConfirmImport}
              disabled={loading || !canEdit}
              className="rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50"
            >
              {loading ? "Mengimpor..." : "Konfirmasi & Impor Data Kunjungan"}
            </button>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {preview.canonical_fields.map((field) => (
              <div key={field} className="rounded-lg border border-slate-200 p-3">
                <label className="block text-xs font-semibold text-slate-700">
                  {FIELD_LABELS[field] || field}
                </label>
                <select
                  value={mapping[field] || ""}
                  onChange={(e) =>
                    setMapping((prev) => ({ ...prev, [field]: e.target.value }))
                  }
                  className="mt-1.5 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  <option value="">-- Tidak Dipetakan --</option>
                  {preview.columns.map((col) => (
                    <option key={col} value={col}>
                      {col}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>

          {preview.preview_rows.length > 0 && (
            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase text-slate-500">
                Pratinjau 5 Baris Pertama
              </h3>
              <div className="overflow-x-auto rounded-lg border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-600">
                    <tr>
                      {preview.columns.map((c) => (
                        <th key={c} className="whitespace-nowrap px-3 py-2">
                          {c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {preview.preview_rows.map((r, idx) => (
                      <tr key={idx}>
                        {preview.columns.map((c) => (
                          <td key={c} className="whitespace-nowrap px-3 py-2">
                            {r[c] || "-"}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {importResult && (
            <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-5 w-5" />
                <span>
                  Berhasil mengimpor <strong>{importResult.success_rows}</strong>{" "}
                  kunjungan V-Claim ({importResult.error_rows} gagal).
                </span>
              </div>
              <Link
                href="/vclaim/visits"
                className="inline-flex items-center gap-1 font-semibold hover:underline"
              >
                Buka Data Kunjungan <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
