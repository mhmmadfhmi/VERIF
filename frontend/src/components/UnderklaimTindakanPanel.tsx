"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Cpu,
  Download,
  ExternalLink,
  FileSpreadsheet,
  Search,
  UploadCloud,
} from "lucide-react";
import { API_BASE_URL, apiFetch, formatRupiah, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card } from "@/components/ui/Primitives";

interface TindakanItemMatch {
  tindakan: string;
  tarif: number;
  unit_ruang: string;
  dokter: string;
  expected_icd9: string[];
  deskripsi_icd9: string;
  lead_term?: string;
  istilah_klinis?: string;
  sumber_icd9?: string;
  matched_icd9: string[];
  status: string;
}

interface SepTindakanMatch {
  id: number;
  periode: string;
  no_sep: string;
  no_rm: string;
  nama_pasien: string;
  tgl_masuk: string;
  tgl_keluar: string;
  unit_ruang: string;
  dokter: string;
  total_tarif: number;
  excluded_obat_count: number;
  excluded_konsul_count: number;
  tindakan_count: number;
  tindakan_items: TindakanItemMatch[];
  eklaim_found: boolean;
  eklaim_kode_inacbg: string;
  eklaim_tarif_inacbg: number;
  eklaim_icd9_prosedur: string[];
  missing_icd9: string[];
  missing_tindakan: string[];
  status_icd9: "sudah_terkoding" | "belum_terkoding" | "belum_ada_eklaim";
}

interface TindakanMatchResponse {
  summary: {
    total_sep: number;
    total_tindakan: number;
    excluded_obat: number;
    excluded_konsul: number;
    sudah_terkoding: number;
    belum_terkoding: number;
    belum_ada_eklaim: number;
    unresolved_tindakan?: number;
    ai_resolved_tindakan?: number;
  };
  total: number;
  limit: number;
  offset: number;
  items: SepTindakanMatch[];
}

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  sudah_terkoding: {
    label: "Sudah Terkoding ICD-9",
    cls: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  belum_terkoding: {
    label: "Belum Terkoding ICD-9",
    cls: "border-rose-200 bg-rose-50 text-rose-800",
  },
  belum_ada_eklaim: {
    label: "Belum Ada Data E-Klaim",
    cls: "border-amber-200 bg-amber-50 text-amber-800",
  },
};

export function UnderklaimTindakanPanel({
  tanggalAwal,
  tanggalAkhir,
}: {
  tanggalAwal: string;
  tanggalAkhir: string;
}) {
  const { user, periode } = useAuth();
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [msgError, setMsgError] = useState("");
  const [msgSuccess, setMsgSuccess] = useState("");
  const [pendingBatchId, setPendingBatchId] = useState<number | null>(null);
  const [copiedSep, setCopiedSep] = useState<string | null>(null);

  const canUpload = user?.role === "admin";
  const pageSize = 20;

  function handleCopySep(sep: string) {
    if (!sep) return;
    navigator.clipboard?.writeText(sep).catch(() => {});
    setCopiedSep(sep);
    setTimeout(() => setCopiedSep((cur) => (cur === sep ? null : cur)), 1600);
  }

  const aiResolveMutation = useMutation({
    mutationFn: () =>
      apiFetch<{
        records_scanned: number;
        records_updated: number;
        items_resolved: number;
        unique_terms_sent: number;
        cache_hits: number;
        tokens_used: number;
        ai_failed_terms: number;
        ai_alert?: { title?: string; message?: string } | null;
      }>("/validations/underklaim/tindakan-match/ai-resolve", {
        method: "POST",
        body: JSON.stringify({
          tanggal_awal: tanggalAwal || null,
          tanggal_akhir: tanggalAkhir || null,
          overwrite_existing: false,
        }),
      }),
    onSuccess: (res) => {
      setMsgError("");
      if (res.ai_alert?.title) {
        setMsgError(`${res.ai_alert.title}: ${res.ai_alert.message || ""}`);
      }
      if (res.items_resolved > 0) {
        setMsgSuccess(
          `AI Lead Term → Kamus ICD-9 selesai: ${res.items_resolved} tindakan pada ${res.records_updated} SEP berhasil dipetakan ke kode ICD-9 resmi (${res.cache_hits} cache, ${res.unique_terms_sent} istilah baru).`
        );
      } else if (!res.ai_alert?.title) {
        setMsgSuccess(
          "Seluruh tindakan aktif pada filter ini sudah memiliki kode ICD-9 atau tidak ada tindakan baru yang perlu dipetakan AI."
        );
      }
      refetch();
      queryClient.invalidateQueries({ queryKey: ["validations", "underklaim"] });
      queryClient.invalidateQueries({ queryKey: ["validation-quick-summary", "underklaim"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    },
    onError: (err: unknown) => {
      setMsgError(
        err instanceof Error
          ? err.message
          : "Gagal menjalankan AI Lead Term → Kamus ICD-9 untuk Laporan Tindakan."
      );
    },
  });

  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(search), 250);
    return () => clearTimeout(t);
  }, [search]);

  useEffect(() => {
    setPage(0);
  }, [tanggalAwal, tanggalAkhir, statusFilter, debouncedSearch]);

  const { data, isLoading, refetch } = useQuery<TindakanMatchResponse>({
    queryKey: [
      "underklaim-tindakan-match",
      tanggalAwal,
      tanggalAkhir,
      statusFilter,
      debouncedSearch,
      page,
    ],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (statusFilter !== "all") qs.set("status", statusFilter);
      if (debouncedSearch.trim()) qs.set("search", debouncedSearch.trim());
      qs.set("limit", String(pageSize));
      qs.set("offset", String(page * pageSize));
      return apiFetch<TindakanMatchResponse>(
        `/validations/underklaim/tindakan-match?${qs.toString()}`
      );
    },
  });

  // Poll until newly uploaded Laporan Tindakan batch finishes background processing
  useEffect(() => {
    if (!pendingBatchId) return;
    const timer = setInterval(async () => {
      try {
        const res = await apiFetch<{
          items: Array<{
            id: number;
            status: string;
            success_rows: number;
            column_mapping?: Record<string, number>;
          }>;
        }>("/uploads?source_system=laporan_tindakan");
        const batch = res.items.find((b) => b.id === pendingBatchId);
        if (!batch) return;
        if (batch.status === "selesai") {
          setPendingBatchId(null);
          setUploading(false);
          const m = batch.column_mapping || {};
          setMsgSuccess(
            `Laporan Tindakan selesai diproses: ${batch.success_rows} SEP (${m.kept_tindakan_count ?? 0} tindakan aktif, ${m.excluded_obat_count ?? 0} Biaya Obat & ${m.excluded_konsul_count ?? 0} Konsul Dokter dikecualikan).`
          );
          refetch();
          queryClient.invalidateQueries({ queryKey: ["validations", "underklaim"] });
          queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
        } else if (batch.status === "gagal") {
          setPendingBatchId(null);
          setUploading(false);
          setMsgError("Pemrosesan Laporan Tindakan gagal. Cek Riwayat Upload.");
        }
      } catch {
        // ignore transient poll errors
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [pendingBatchId, queryClient, refetch]);

  async function handleFileSelect(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    setUploading(true);
    setMsgError("");
    setMsgSuccess("");
    try {
      const fd = new FormData();
      fd.append("files", file);
      fd.append("periode", /^\d{4}-\d{2}$/.test(periode) ? periode : "2026-12");
      fd.append("source_system", "laporan_tindakan");
      fd.append("auto_process", "true");
      const res = await apiFetch<{ uploaded: Array<{ id: number }> }>("/uploads", {
        method: "POST",
        body: fd,
      });
      const bid = res.uploaded?.[0]?.id || null;
      if (bid) {
        setPendingBatchId(bid);
        setMsgSuccess(`File "${file.name}" diunggah. Memfilter Biaya Obat & Konsul Dokter...`);
      } else {
        setUploading(false);
      }
    } catch (err: unknown) {
      setUploading(false);
      setMsgError(err instanceof Error ? err.message : "Gagal mengunggah Laporan Tindakan.");
    }
  }

  async function handleExport() {
    setExporting(true);
    setMsgError("");
    try {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (statusFilter !== "all") qs.set("status", statusFilter);
      if (debouncedSearch.trim()) qs.set("search", debouncedSearch.trim());
      const token = getStoredToken();
      const res = await fetch(
        `${API_BASE_URL}/validations/underklaim/tindakan-match/export${
          qs.toString() ? `?${qs.toString()}` : ""
        }`,
        { headers: token ? { Authorization: `Bearer ${token}` } : {} }
      );
      if (!res.ok) throw new Error(`Gagal mengekspor Excel (${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "underklaim_tindakan_icd9.xlsx";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setMsgError(err instanceof Error ? err.message : "Gagal mengekspor data.");
    } finally {
      setExporting(false);
    }
  }

  const summary = data?.summary;
  const items = data?.items || [];
  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <Card className="p-5 space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <FileSpreadsheet className="h-4 w-4 text-emerald-700" aria-hidden="true" />
            Pencocokan Laporan Tindakan vs ICD-9 E-Klaim (Underklaim)
          </h2>
          <p className="mt-0.5 text-xs text-slate-600">
            Item <strong>BIAYA OBAT</strong> dan <strong>Konsul / Konsultasi Dokter</strong> otomatis dikecualikan sebelum dicocokkan dengan kode ICD-9 di data E-Klaim.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canUpload && (
            <>
              <input
                ref={fileInputRef}
                type="file"
                accept=".xls,.xlsx,.csv"
                onChange={handleFileSelect}
                className="hidden"
              />
              <button
                type="button"
                disabled={uploading}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex min-h-[40px] items-center gap-2 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50 sm:min-h-0"
              >
                <UploadCloud className="h-4 w-4" aria-hidden="true" />
                {uploading ? "Memproses Laporan..." : "Upload Laporan Tindakan (.xls/.xlsx)"}
              </button>
              <button
                type="button"
                disabled={aiResolveMutation.isPending || (summary?.total_sep ?? 0) === 0}
                onClick={() => aiResolveMutation.mutate()}
                title="Gunakan AI (Split & Lead Term saja) untuk mencari kode ICD-9 resmi dari kamus pada tindakan yang belum terpetakan"
                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 disabled:opacity-50 sm:min-h-0"
              >
                <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
                {aiResolveMutation.isPending
                  ? "AI Lead Term..."
                  : `AI Lead Term → ICD-9${
                      (summary?.unresolved_tindakan ?? 0) > 0
                        ? ` (${summary?.unresolved_tindakan})`
                        : ""
                    }`}
              </button>
            </>
          )}
          <button
            type="button"
            disabled={exporting || (summary?.total_sep ?? 0) === 0}
            onClick={handleExport}
            className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 sm:min-h-0"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            {exporting ? "Mengekspor..." : "Export Pencocokan"}
          </button>
        </div>
      </div>

      {msgError && (
        <div role="alert" className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{msgError}</span>
        </div>
      )}
      {msgSuccess && (
        <div role="status" className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{msgSuccess}</span>
        </div>
      )}

      {summary && summary.total_sep > 0 ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5">
              <div className="text-[11px] font-semibold uppercase text-slate-500">SEP Bertindakan</div>
              <div className="mt-1 text-lg font-bold tabular-nums text-slate-900">{summary.total_sep}</div>
              <div className="text-[11px] text-slate-600">{summary.total_tindakan} tindakan aktif</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Dikecualikan</div>
              <div className="mt-1 text-lg font-bold tabular-nums text-slate-800">
                {summary.excluded_obat + summary.excluded_konsul}
              </div>
              <div className="text-[11px] text-slate-600">
                {summary.excluded_obat} Obat, {summary.excluded_konsul} Konsul
              </div>
            </div>
            <div className="rounded-lg border border-rose-200 bg-rose-50/70 px-3.5 py-2.5">
              <div className="text-[11px] font-semibold uppercase text-rose-700">Belum Terkoding ICD-9</div>
              <div className="mt-1 text-lg font-bold tabular-nums text-rose-800">{summary.belum_terkoding}</div>
              <div className="text-[11px] text-rose-700">Potensi underklaim</div>
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-3.5 py-2.5">
              <div className="text-[11px] font-semibold uppercase text-emerald-700">Sudah Terkoding ICD-9</div>
              <div className="mt-1 text-lg font-bold tabular-nums text-emerald-800">{summary.sudah_terkoding}</div>
              <div className="text-[11px] text-emerald-700">Cocok dengan E-Klaim</div>
            </div>
            <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-3.5 py-2.5">
              <div className="text-[11px] font-semibold uppercase text-amber-800">Belum Ada E-Klaim</div>
              <div className="mt-1 text-lg font-bold tabular-nums text-amber-900">{summary.belum_ada_eklaim}</div>
              <div className="text-[11px] text-amber-800">Menunggu upload TXT E-Klaim</div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Cari No. SEP, pasien, tindakan, atau kode ICD-9..."
                className="w-full rounded-lg border border-slate-300 py-1.5 pl-8 pr-3 text-xs text-slate-900"
              />
            </div>
            {[
              ["all", "Semua"],
              ["belum_terkoding", "Belum Terkoding ICD-9"],
              ["sudah_terkoding", "Sudah Terkoding ICD-9"],
              ["belum_ada_eklaim", "Belum Ada E-Klaim"],
            ].map(([val, lbl]) => (
              <button
                key={val}
                type="button"
                onClick={() => setStatusFilter(val)}
                className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
                  statusFilter === val
                    ? "border-bpjs-600 bg-bpjs-600 text-white"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>

          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-[11px] font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-3 py-2.5">SEP / Pasien</th>
                  <th className="px-3 py-2.5">Unit &amp; DPJP</th>
                  <th className="px-3 py-2.5">Tindakan (Tanpa Obat &amp; Konsul)</th>
                  <th className="px-3 py-2.5">ICD-9 E-Klaim</th>
                  <th className="px-3 py-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {isLoading ? (
                  <tr>
                    <td colSpan={5} className="px-3 py-6 text-center text-slate-500">
                      Memuat hasil pencocokan...
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-3 py-6 text-center text-slate-500">
                      Tidak ada SEP yang cocok dengan filter.
                    </td>
                  </tr>
                ) : (
                  items.map((r) => {
                    const badge = STATUS_BADGE[r.status_icd9] || STATUS_BADGE.belum_ada_eklaim;
                    return (
                      <tr key={r.id} className="align-top hover:bg-slate-50/70">
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-1.5 whitespace-nowrap">
                            <span className="font-mono font-semibold text-slate-900">{r.no_sep}</span>
                            <button
                              type="button"
                              onClick={() => handleCopySep(r.no_sep)}
                              title="Salin No. SEP"
                              className="rounded p-0.5 text-slate-500 hover:bg-slate-200 hover:text-slate-800"
                            >
                              {copiedSep === r.no_sep ? (
                                <Check className="h-3 w-3 text-emerald-700" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                            <Link
                              href={`/koding?q=${encodeURIComponent(r.no_sep)}`}
                              title="Buka SEP di halaman Koding"
                              className="rounded p-0.5 text-bpjs-700 hover:bg-bpjs-50"
                            >
                              <ExternalLink className="h-3 w-3" />
                            </Link>
                          </div>
                          <div className="font-medium text-slate-800">{r.nama_pasien || "-"}</div>
                          <div className="text-[11px] text-slate-500">
                            RM: {r.no_rm || "-"} • {r.tgl_masuk || "-"}
                          </div>
                        </td>
                        <td className="px-3 py-2.5 text-slate-700">
                          <div>{r.unit_ruang || "-"}</div>
                          <div className="text-[11px] text-slate-500">{r.dokter || "-"}</div>
                          <div className="mt-0.5 text-[11px] font-medium tabular-nums text-slate-700">
                            Tarif: {formatRupiah(r.total_tarif)}
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          <ul className="space-y-1">
                            {r.tindakan_items.map((it, idx) => (
                              <li key={idx} className="flex flex-wrap items-center gap-1.5">
                                <span className="text-slate-900">{it.tindakan}</span>
                                {it.expected_icd9.length > 0 && (
                                  <span
                                    title={it.deskripsi_icd9 || undefined}
                                    className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                                      it.status === "terkoding"
                                        ? "bg-emerald-100 text-emerald-800"
                                        : it.status === "belum_terkoding"
                                        ? "bg-rose-100 text-rose-800"
                                        : "bg-slate-100 text-slate-700"
                                    }`}
                                  >
                                    ICD-9: {it.expected_icd9.join(", ")}
                                  </span>
                                )}
                                {it.lead_term && (
                                  <span
                                    title={it.istilah_klinis || undefined}
                                    className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-800"
                                  >
                                    LT: {it.lead_term}
                                  </span>
                                )}
                                {it.sumber_icd9 === "ai_kamus" && (
                                  <span className="rounded bg-slate-100 px-1 py-0.5 text-[9px] font-semibold text-slate-600">
                                    AI→Kamus
                                  </span>
                                )}
                              </li>
                            ))}
                          </ul>
                        </td>
                        <td className="px-3 py-2.5">
                          {r.eklaim_found ? (
                            <div className="space-y-1">
                              <div className="font-mono font-semibold text-slate-900">
                                {r.eklaim_icd9_prosedur.length > 0
                                  ? r.eklaim_icd9_prosedur.join(", ")
                                  : "(ICD-9 kosong)"}
                              </div>
                              {r.eklaim_kode_inacbg && (
                                <div className="text-[11px] text-slate-500">
                                  CBG: {r.eklaim_kode_inacbg}
                                </div>
                              )}
                            </div>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-[11px] text-amber-800">
                              <Clock className="h-3 w-3" /> Belum diunggah
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`inline-block rounded-full border px-2 py-0.5 text-[11px] font-semibold ${badge.cls}`}
                          >
                            {badge.label}
                          </span>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {total > pageSize && (
            <div className="flex items-center justify-between text-xs text-slate-600">
              <span>
                Menampilkan {page * pageSize + 1}–{Math.min((page + 1) * pageSize, total)} dari {total} SEP
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={page === 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 font-semibold text-slate-700 disabled:opacity-40"
                >
                  Sebelumnya
                </button>
                <span className="self-center font-medium">
                  Hal {page + 1} / {totalPages}
                </span>
                <button
                  type="button"
                  disabled={page + 1 >= totalPages}
                  onClick={() => setPage((p) => p + 1)}
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 font-semibold text-slate-700 disabled:opacity-40"
                >
                  Berikutnya
                </button>
              </div>
            </div>
          )}
        </>
      ) : (
        <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50/60 px-4 py-5 text-center text-xs text-slate-600">
          Belum ada data Laporan Tindakan untuk periode/filter ini. Unggah file <strong>LAPORAN TINDAKAN PER PASIEN (.xls/.xlsx/.csv)</strong> di atas atau di menu Upload File.
        </div>
      )}
    </Card>
  );
}
