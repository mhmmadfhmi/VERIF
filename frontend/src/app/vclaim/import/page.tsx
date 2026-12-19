"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Eye, EyeOff, FileSpreadsheet, Lock, UploadCloud } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { AccessibleOverlay, Card } from "@/components/ui/Primitives";

interface PreviewMappingRes {
  batch_id: number;
  filename: string;
  source_format?: "simgos" | "vclaim" | string;
  default_jenis_pelayanan?: string;
  columns: string[];
  canonical_fields: string[];
  detected_mapping: Record<string, string>;
  preview_rows: Array<Record<string, string>>;
  total_rows: number;
}

interface DuplicateInfoRes {
  total_seps: number;
  duplicate_seps: number;
  with_koding: number;
  samples: Array<{
    no_sep: string;
    nama_pasien: string;
    no_rm: string;
    poli: string;
    in_koding: boolean;
  }>;
  has_more: boolean;
}

type DuplicateAction = "overwrite" | "skip";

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
  status_pulang: "Status / Cara Pulang",
  tgl_meninggal: "Tanggal Meninggal",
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
  const [duplicateInfo, setDuplicateInfo] = useState<DuplicateInfoRes | null>(null);
  const [importResult, setImportResult] = useState<{
    success_rows: number;
    error_rows: number;
  } | null>(null);
  const [errMsg, setErrMsg] = useState("");
  const [autoLoading, setAutoLoading] = useState(false);
  const autoLoadedRef = useRef(false);

  const canEdit = user?.role === "admin";

  useEffect(() => {
    if (autoLoadedRef.current) return;
    autoLoadedRef.current = true;
    const batchParam = new URLSearchParams(window.location.search).get("batch_id");
    const batchId = Number(batchParam);
    if (!batchParam || !Number.isFinite(batchId) || batchId <= 0) return;
    setUploadedBatchId(batchId);
    setAutoLoading(true);
    setErrMsg("");
    (async () => {
      try {
        const prev = await apiFetch<PreviewMappingRes>(
          `/vclaim/preview-mapping/${batchId}`,
          {
            method: "POST",
            body: JSON.stringify({ password: "" }),
          }
        );
        setPreview(prev);
        setMapping(prev.detected_mapping);
      } catch (err) {
        setErrMsg(
          err instanceof Error
            ? err.message
            : "Gagal memuat pratinjau file V-Claim"
        );
      } finally {
        setAutoLoading(false);
      }
    })();
  }, []);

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
      const dup = await apiFetch<DuplicateInfoRes>(
        `/vclaim/check-duplicates/${preview.batch_id}`,
        {
          method: "POST",
          body: JSON.stringify({
            column_mapping: mapping,
            excel_password: excelPassword || "",
          }),
        }
      );
      if (dup.duplicate_seps > 0) {
        setDuplicateInfo(dup);
        setLoading(false);
        return;
      }
      await runImport("overwrite");
    } catch (err) {
      setErrMsg(
        err instanceof Error ? err.message : "Gagal memeriksa SEP duplikat"
      );
      setLoading(false);
    }
  }

  async function runImport(action: DuplicateAction) {
    if (!preview) return;
    setLoading(true);
    setErrMsg("");
    setDuplicateInfo(null);
    try {
      const res = await apiFetch<{ success_rows: number; error_rows: number }>(
        "/vclaim/import",
        {
          method: "POST",
          body: JSON.stringify({
            batch_id: preview.batch_id,
            column_mapping: mapping,
            excel_password: excelPassword || "",
            duplicate_action: action,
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
        <p className="mt-1 text-sm text-slate-600">
          Fitur V-Claim tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
          Import Kunjungan SIMGOS / V-Claim (Excel / CSV)
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Unggah file ekspor Laporan Kunjungan SIMGOS maupun Data V-Claim (.xls / .xlsx / .csv),
          periksa pemetaan kolom otomatis, lalu konfirmasi impor final.
        </p>
      </div>

      <Card className="p-5 sm:p-6">
        <form onSubmit={handleAnalyzeExcel} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label
                htmlFor="vclaim-import-periode"
                className="block text-xs font-semibold uppercase text-slate-700"
              >
                Periode Kunjungan
              </label>
              <input
                id="vclaim-import-periode"
                type="month"
                value={targetPeriode}
                onChange={(e) => setTargetPeriode(e.target.value)}
                className="mt-1.5 min-h-[44px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
              />
            </div>
            <div>
              <label
                htmlFor="vclaim-import-file"
                className="block text-xs font-semibold uppercase text-slate-700"
              >
                File Kunjungan SIMGOS / V-Claim (.xls / .xlsx / .csv)
              </label>
              <input
                id="vclaim-import-file"
                type="file"
                accept=".xls,.xlsx,.csv"
                disabled={!canEdit}
                onChange={(e) => {
                  setFile(e.target.files?.[0] || null);
                  setUploadedBatchId(null);
                  setPreview(null);
                  setErrMsg("");
                }}
                className="mt-1.5 min-h-[44px] w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 sm:min-h-0"
              />
            </div>
            <div>
              <label
                htmlFor="vclaim-excel-password"
                className="block text-xs font-semibold uppercase text-slate-700"
              >
                Password File Excel (Jika Ada)
              </label>
              <div className="relative mt-1.5">
                <Lock className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-600 sm:top-2.5" aria-hidden="true" />
                <input
                  id="vclaim-excel-password"
                  type={showPassword ? "text" : "password"}
                  value={excelPassword}
                  onChange={(e) => setExcelPassword(e.target.value)}
                  placeholder="Kosongkan jika tanpa password"
                  className="min-h-[44px] w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-10 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((p) => !p)}
                  aria-label={showPassword ? "Sembunyikan password Excel" : "Lihat password Excel"}
                  title={showPassword ? "Sembunyikan password" : "Lihat password"}
                  className="absolute right-1.5 top-1.5 inline-flex h-8 w-8 items-center justify-center rounded text-slate-600 hover:bg-slate-100 hover:text-slate-900 sm:top-1"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              </div>
            </div>
          </div>

          {autoLoading && (
            <div
              role="status"
              className="rounded-lg border border-bpjs-200 bg-bpjs-50 px-3 py-2 text-sm text-bpjs-900"
            >
              Memuat pratinjau file V-Claim yang baru diunggah...
            </div>
          )}

          {errMsg && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800"
            >
              {errMsg}
            </div>
          )}

          <button
            type="submit"
            disabled={!file || loading || !canEdit}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
          >
            <UploadCloud className="h-4 w-4" aria-hidden="true" />
            {loading ? "Membaca Kolom..." : "Deteksi Kolom Excel"}
          </button>
        </form>
      </Card>

      {preview && (
        <Card className="space-y-5 p-5 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-4">
            <div className="flex items-center gap-2">
              <FileSpreadsheet className="h-5 w-5 text-emerald-700" aria-hidden="true" />
              <div>
                <h2 className="text-base font-bold text-slate-900">
                  Pemetaan Kolom Otomatis &amp; Koreksi Manual
                </h2>
                <p className="text-xs text-slate-600">
                  File: {preview.filename} ({preview.total_rows} baris data)
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={handleConfirmImport}
              disabled={loading || !canEdit}
              className="min-h-[44px] rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
            >
              {loading ? "Mengimpor..." : "Konfirmasi & Impor Data Kunjungan"}
            </button>
          </div>

          {preview.source_format === "simgos" && (
            <div className="rounded-lg border border-bpjs-100 bg-bpjs-50 px-3.5 py-2.5 text-xs text-bpjs-900">
              <strong>Format Kunjungan SIMGOS terdeteksi otomatis.</strong> Baris judul laporan
              dan baris kosong dilewati secara otomatis.
              {preview.default_jenis_pelayanan
                ? ` Layanan bawaan diambil dari judul laporan: ${preview.default_jenis_pelayanan}.`
                : ""}
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {preview.canonical_fields.map((field) => {
              const selectId = `vclaim-map-${field}`;
              return (
                <div key={field} className="rounded-lg border border-slate-200 p-3">
                  <label
                    htmlFor={selectId}
                    className="block text-xs font-semibold text-slate-700"
                  >
                    {FIELD_LABELS[field] || field}
                  </label>
                  <select
                    id={selectId}
                    value={mapping[field] || ""}
                    onChange={(e) =>
                      setMapping((prev) => ({ ...prev, [field]: e.target.value }))
                    }
                    className="mt-1.5 min-h-[40px] w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 sm:min-h-0"
                  >
                    <option value="">-- Tidak Dipetakan --</option>
                    {preview.columns.map((col) => (
                      <option key={col} value={col}>
                        {col}
                      </option>
                    ))}
                  </select>
                </div>
              );
            })}
          </div>

          {preview.preview_rows.length > 0 && (
            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase text-slate-600">
                Pratinjau 5 Baris Pertama
              </h3>
              <div className="overflow-x-auto rounded-lg border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-700">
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
                          <td key={c} className="whitespace-nowrap px-3 py-2 text-slate-700">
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
            <div
              role="status"
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
            >
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
                <span>
                  Berhasil mengimpor <strong>{importResult.success_rows}</strong>{" "}
                  kunjungan V-Claim ({importResult.error_rows} gagal).
                </span>
              </div>
              <Link
                href="/vclaim/visits"
                className="font-semibold text-emerald-900 hover:underline"
              >
                Buka Data Kunjungan
              </Link>
            </div>
          )}
        </Card>
      )}
      <AccessibleOverlay
        open={Boolean(duplicateInfo)}
        onClose={() => {
          if (!loading) setDuplicateInfo(null);
        }}
        title="SEP Duplikat Terdeteksi"
        subtitle="Data kunjungan dengan No. SEP ini sudah ada di database."
        maxWidthClass="max-w-2xl"
      >
        {duplicateInfo && (
          <div className="space-y-4">
            <div
              role="alert"
              className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900"
            >
              <p className="font-semibold">
                {duplicateInfo.duplicate_seps.toLocaleString("id-ID")} dari{" "}
                {duplicateInfo.total_seps.toLocaleString("id-ID")} SEP di file sudah ada.
              </p>
              <p className="mt-1 text-xs">
                {duplicateInfo.with_koding > 0
                  ? `${duplicateInfo.with_koding.toLocaleString("id-ID")} SEP di antaranya sudah memiliki data koding/rekam medis. `
                  : ""}
                Menimpa data akan mengganti isi kunjungan dengan data Excel, data koding yang
                sudah ada tetap tersimpan. Melewati duplikat akan mempertahankan data lama.
              </p>
            </div>

            <div className="max-h-64 overflow-auto rounded-lg border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-50 text-slate-700">
                  <tr>
                    <th className="px-3 py-2">No. SEP</th>
                    <th className="px-3 py-2">Nama</th>
                    <th className="px-3 py-2">No. RM</th>
                    <th className="px-3 py-2">Poli</th>
                    <th className="px-3 py-2">Koding</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {duplicateInfo.samples.map((s) => (
                    <tr key={s.no_sep}>
                      <td className="whitespace-nowrap px-3 py-1.5 font-mono text-slate-800">
                        {s.no_sep}
                      </td>
                      <td className="px-3 py-1.5 text-slate-800">{s.nama_pasien || "-"}</td>
                      <td className="px-3 py-1.5 font-mono text-slate-700">{s.no_rm || "-"}</td>
                      <td className="px-3 py-1.5 text-slate-700">{s.poli || "-"}</td>
                      <td className="px-3 py-1.5 text-slate-700">
                        {s.in_koding ? "Ada" : "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {duplicateInfo.has_more && (
              <p className="text-xs text-slate-600">
                Menampilkan {duplicateInfo.samples.length} SEP pertama dari{" "}
                {duplicateInfo.duplicate_seps.toLocaleString("id-ID")} duplikat.
              </p>
            )}

            <div className="flex flex-wrap justify-end gap-2 border-t border-slate-200 pt-3">
              <button
                type="button"
                onClick={() => setDuplicateInfo(null)}
                disabled={loading}
                className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 sm:min-h-0"
              >
                Batal
              </button>
              <button
                type="button"
                onClick={() => runImport("skip")}
                disabled={loading}
                className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-100 disabled:opacity-50 sm:min-h-0"
              >
                {loading ? "Memproses..." : "Lewati SEP Duplikat"}
              </button>
              <button
                type="button"
                onClick={() => runImport("overwrite")}
                disabled={loading}
                className="min-h-[44px] rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
              >
                {loading ? "Memproses..." : "Timpa Data Lama"}
              </button>
            </div>
          </div>
        )}
      </AccessibleOverlay>
    </div>
  );
}
