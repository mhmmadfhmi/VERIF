"use client";

import React, { useCallback, useState } from "react";
import Link from "next/link";
import { useDropzone, FileRejection } from "react-dropzone";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  Trash2,
  UploadCloud,
  ArrowRight,
} from "lucide-react";
import { API_BASE_URL, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card, StatusBadge } from "@/components/ui/Primitives";

interface UploadBatch {
  id: number;
  filename: string;
  file_type: string;
  source_system: string;
  periode: string;
  file_size: number;
  status: string;
  progress: number;
  total_rows: number;
  success_rows: number;
  error_rows: number;
  error_report: Array<{ row: number; raw: string; reason: string }>;
  created_at: string;
}

export default function UploadPage() {
  const { user, periode } = useAuth();
  const queryClient = useQueryClient();
  const [selectedPeriode, setSelectedPeriode] = useState(
    /^\d{4}-\d{2}$/.test(periode) ? periode : "2026-12"
  );
  const [sourceSystem, setSourceSystem] = useState("auto");
  const [excelPassword, setExcelPassword] = useState("");
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploadError, setUploadError] = useState("");
  const [uploadSuccess, setUploadSuccess] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);

  const canUpload = user?.role === "admin";

  const { data: history } = useQuery<{ items: UploadBatch[] }>({
    queryKey: ["uploads-history"],
    enabled: canUpload,
    queryFn: () => apiFetch<{ items: UploadBatch[] }>("/uploads"),
    refetchInterval: (query) => {
      const items = query.state.data?.items || [];
      return items.some((b) => b.status === "antrean" || b.status === "diproses")
        ? 1500
        : false;
    },
  });

  const clearHistoryMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ deleted: number }>("/uploads/history", { method: "DELETE" }),
    onSuccess: (res) => {
      setUploadSuccess(`${res.deleted} riwayat unggahan file berhasil dibersihkan.`);
      queryClient.invalidateQueries({ queryKey: ["uploads-history"] });
    },
    onError: (err: unknown) => {
      setUploadError(err instanceof Error ? err.message : "Gagal membersihkan riwayat");
    },
  });

  const onDrop = useCallback(
    (acceptedFiles: File[], rejected: FileRejection[]) => {
      setUploadError("");
      setUploadSuccess("");
      if (rejected.length > 0) {
        const msgs = rejected.map((r) => {
          const reason = r.errors.map((e) => e.message).join(", ");
          return `${r.file.name}: format/ukuran tidak valid (${reason})`;
        });
        setUploadError(msgs.join(" | "));
      }
      if (acceptedFiles.length > 0) {
        setSelectedFiles((prev) => [...prev, ...acceptedFiles]);
      }
    },
    []
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    multiple: true,
    maxSize: 50 * 1024 * 1024,
    accept: {
      "text/plain": [".txt"],
      "text/csv": [".csv"],
      "application/vnd.ms-excel": [".xls"],
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [
        ".xlsx",
      ],
      "application/pdf": [".pdf"],
    },
  });

  async function handleUpload() {
    if (selectedFiles.length === 0) return;
    setUploading(true);
    setUploadPct(20);
    setUploadError("");
    setUploadSuccess("");

    try {
      const fd = new FormData();
      selectedFiles.forEach((f) => fd.append("files", f));
      fd.append("periode", selectedPeriode);
      fd.append("source_system", sourceSystem);
      fd.append("auto_process", "true");
      if (excelPassword.trim()) {
        fd.append("excel_password", excelPassword.trim());
      }

      setUploadPct(60);
      const res = await apiFetch<{ count: number }>("/uploads", {
        method: "POST",
        body: fd,
      });
      setUploadPct(100);
      setUploadSuccess(
        `${res.count} file berhasil diunggah dan sedang diproses otomatis.`
      );
      setSelectedFiles([]);
      queryClient.invalidateQueries({ queryKey: ["uploads-history"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
      queryClient.invalidateQueries({ queryKey: ["vclaim-visits"] });
      queryClient.invalidateQueries({ queryKey: ["eklaim-claims"] });
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Gagal mengunggah");
    } finally {
      setUploading(false);
    }
  }

  async function downloadSample(kind: "eklaim" | "vclaim") {
    const token = getStoredToken();
    const res = await fetch(
      `${API_BASE_URL}/uploads/samples/download?kind=${kind}&periode=${selectedPeriode}`,
      { headers: token ? { Authorization: `Bearer ${token}` } : {} }
    );
    if (!res.ok) return;
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download =
      kind === "eklaim"
        ? `contoh_eklaim_${selectedPeriode}.txt`
        : `contoh_vclaim_${selectedPeriode}.xlsx`;
    a.click();
  }

  if (!canUpload) {
    return (
      <Card className="p-8 text-center">
        <h1 className="text-lg font-bold text-slate-900">Akses Khusus Admin</h1>
        <p className="mt-1 text-sm text-slate-500">
          Fitur Upload File tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Upload File Klaim &amp; Dokumen
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Unggah banyak file sekaligus: TXT E-Klaim, Excel/CSV V-Claim (.xls/.xlsx/.csv),
            dan PDF Rekam Medis / SEP.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => downloadSample("eklaim")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5" />
            Contoh E-Klaim (.txt)
          </button>
          <button
            type="button"
            onClick={() => downloadSample("vclaim")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5" />
            Contoh V-Claim (.xlsx)
          </button>
        </div>
      </div>

      <Card className="p-6">
        <div className="mb-5 grid gap-4 sm:grid-cols-3">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Periode Klaim
            </label>
            <input
              type="month"
              value={selectedPeriode}
              onChange={(e) => setSelectedPeriode(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Sumber Sistem
            </label>
            <select
              value={sourceSystem}
              onChange={(e) => setSourceSystem(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="auto">Deteksi Otomatis (.txt → E-Klaim, .xlsx/.xls/.csv → V-Claim, .pdf → Dokumen)</option>
              <option value="eklaim">E-Klaim (TXT)</option>
              <option value="vclaim">V-Claim (Excel / CSV)</option>
              <option value="dokumen">Rekam Medis / SEP (PDF)</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Password Excel V-Claim (Opsional)
            </label>
            <input
              type="password"
              value={excelPassword}
              onChange={(e) => setExcelPassword(e.target.value)}
              placeholder="Isi jika file .xls/.xlsx terproteksi"
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
        </div>

        <div
          {...getRootProps()}
          className={`cursor-pointer rounded-xl border-2 border-dashed p-10 text-center transition ${
            isDragActive
              ? "border-bpjs-600 bg-bpjs-50"
              : "border-slate-300 bg-slate-50/60 hover:border-bpjs-500"
          }`}
        >
          <input {...getInputProps()} disabled={!canUpload} />
          <UploadCloud className="mx-auto h-10 w-10 text-bpjs-600" />
          <p className="mt-3 text-sm font-semibold text-slate-800">
            Seret &amp; lepaskan file ke sini, atau klik untuk memilih file
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Mendukung multi-file `.txt`, `.xls`, `.xlsx`, `.csv`, dan `.pdf` (maksimal 50 MB per file). File dienkripsi saat disimpan.
          </p>
        </div>

        {uploadError && (
          <div className="mt-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-700">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{uploadError}</span>
          </div>
        )}

        {uploadSuccess && (
          <div className="mt-4 flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-sm text-emerald-800">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{uploadSuccess}</span>
            </div>
            <Link
              href="/"
              className="inline-flex items-center gap-1 font-semibold text-emerald-900 hover:underline"
            >
              Lihat Ringkasan Validasi <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        )}

        {selectedFiles.length > 0 && (
          <div className="mt-5 space-y-2">
            <div className="text-xs font-semibold uppercase text-slate-500">
              File Siap Diunggah ({selectedFiles.length})
            </div>
            <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
              {selectedFiles.map((f, idx) => (
                <div
                  key={`${f.name}-${idx}`}
                  className="flex items-center justify-between px-3 py-2 text-sm"
                >
                  <div className="flex items-center gap-2">
                    {f.name.endsWith(".xlsx") || f.name.endsWith(".xls") || f.name.endsWith(".csv") ? (
                      <FileSpreadsheet className="h-4 w-4 text-emerald-600" />
                    ) : (
                      <FileText className="h-4 w-4 text-bpjs-600" />
                    )}
                    <span className="font-medium text-slate-800">{f.name}</span>
                    <span className="text-xs text-slate-400">
                      ({(f.size / 1024).toFixed(1)} KB)
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedFiles((prev) =>
                        prev.filter((_, i) => i !== idx)
                      )
                    }
                    className="text-xs text-rose-600 hover:underline"
                  >
                    Hapus
                  </button>
                </div>
              ))}
            </div>

            {uploading && (
              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                <div
                  className="h-full bg-bpjs-600 transition-all"
                  style={{ width: `${uploadPct}%` }}
                />
              </div>
            )}

            <div className="pt-2">
              <button
                type="button"
                disabled={uploading || !canUpload}
                onClick={handleUpload}
                className="rounded-lg bg-bpjs-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50"
              >
                {uploading
                  ? "Mengunggah & Memproses..."
                  : `Unggah & Validasi (${selectedFiles.length} File)`}
              </button>
            </div>
          </div>
        )}
      </Card>

      {/* Upload History */}
      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <h2 className="text-base font-bold text-slate-900">
            Riwayat File yang Sudah Diunggah
          </h2>
          {(history?.items || []).length > 0 && (
            <button
              type="button"
              disabled={clearHistoryMutation.isPending}
              onClick={() => {
                if (
                  window.confirm(
                    "Bersihkan semua daftar Riwayat File yang Sudah Diunggah? Data klaim/rekam medis yang sudah diimpor tetap tersimpan."
                  )
                ) {
                  clearHistoryMutation.mutate();
                }
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" />
              {clearHistoryMutation.isPending ? "Membersihkan..." : "Bersihkan Riwayat"}
            </button>
          )}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Nama File</th>
                <th className="px-4 py-3">Sumber</th>
                <th className="px-4 py-3">Periode</th>
                <th className="px-4 py-3">Progres</th>
                <th className="px-4 py-3">Baris Berhasil / Gagal</th>
                <th className="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(history?.items || []).length === 0 ? (
                <tr>
                  <td
                    colSpan={6}
                    className="px-4 py-8 text-center text-slate-500"
                  >
                    Belum ada riwayat unggahan file.
                  </td>
                </tr>
              ) : (
                history?.items.map((b) => (
                  <tr key={b.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-medium text-slate-900">
                      {b.filename}
                    </td>
                    <td className="px-4 py-3 uppercase text-xs font-semibold text-slate-600">
                      {b.source_system} ({b.file_type})
                    </td>
                    <td className="px-4 py-3 text-slate-600">{b.periode}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-200">
                          <div
                            className="h-full bg-bpjs-600"
                            style={{ width: `${b.progress}%` }}
                          />
                        </div>
                        <span className="text-xs text-slate-500">
                          {b.progress}%
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <span className="font-semibold text-emerald-700">
                        {b.success_rows} sukses
                      </span>
                      {b.error_rows > 0 && (
                        <span className="ml-2 font-semibold text-rose-600">
                          • {b.error_rows} gagal
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={b.status} />
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
