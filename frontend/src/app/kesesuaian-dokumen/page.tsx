"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, CheckCircle2, ExternalLink, RefreshCw, Search } from "lucide-react";
import { apiFetch, formatRupiah } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card, QueryErrorState, SeverityBadge, StatusBadge } from "@/components/ui/Primitives";

interface Discrepancy {
  field: string;
  sumber_a: string;
  nilai_a: string;
  sumber_b: string;
  nilai_b: string;
  tingkat: string;
  penjelasan: string;
}

interface DocumentMatchItem {
  id: number;
  periode: string;
  no_sep: string;
  nama_pasien: string;
  status_kesesuaian: string;
  sep_data: Record<string, unknown>;
  resume_medis_data: Record<string, unknown>;
  bukti_pelayanan_data: Record<string, unknown>;
  pcare_data: Record<string, unknown>;
  discrepancies: Discrepancy[];
}

export default function KesesuaianDokumenPage() {
  const { user, periode } = useAuth();
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [visibleCount, setVisibleCount] = useState(80);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [rebuildErr, setRebuildErr] = useState("");

  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(search), 250);
    return () => clearTimeout(t);
  }, [search]);

  useEffect(() => {
    setVisibleCount(80);
  }, [periode, statusFilter, debouncedSearch]);

  const canEdit = user?.role === "admin";

  const { data, isLoading, isError, error, refetch } = useQuery<{
    total: number;
    items: DocumentMatchItem[];
  }>({
    queryKey: ["document-matches", periode, statusFilter, debouncedSearch],
    placeholderData: keepPreviousData,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (periode) qs.set("periode", periode);
      if (statusFilter !== "all") qs.set("status_kesesuaian", statusFilter);
      if (debouncedSearch.trim()) qs.set("search", debouncedSearch.trim());
      return apiFetch(`/document-matches?${qs.toString()}`);
    },
  });

  const rebuildMutation = useMutation({
    mutationFn: () =>
      apiFetch(
        `/document-matches/rebuild${
          periode ? `?periode=${encodeURIComponent(periode)}` : ""
        }`,
        { method: "POST" }
      ),
    onSuccess: () => {
      setRebuildErr("");
      queryClient.invalidateQueries({ queryKey: ["document-matches"] });
    },
    onError: (err: unknown) => {
      setRebuildErr(
        err instanceof Error ? err.message : "Gagal mencocokkan ulang dokumen."
      );
    },
  });

  const items = data?.items || [];
  const activeItem =
    items.find((i) => i.id === selectedId) || items[0] || null;

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
            Kesesuaian Dokumen Pendukung
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Sinkronisasi 3 sumber data: <strong>E-Klaim (TXT)</strong>,{" "}
            <strong>V-Claim (Excel &amp; PCare)</strong>, dan{" "}
            <strong>Rekam Medis (Excel Ekstrak / PDF)</strong> (SEP, Pengkajian,
            Tindakan, Penunjang, Resep, Rincian Biaya).
          </p>
        </div>
        {canEdit && (
          <button
            type="button"
            onClick={() => rebuildMutation.mutate()}
            disabled={rebuildMutation.isPending}
            className="inline-flex min-h-[44px] items-center gap-2 self-start rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 sm:min-h-0"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${
                rebuildMutation.isPending ? "animate-spin" : ""
              }`}
              aria-hidden="true"
            />
            Cocokkan Ulang Dokumen
          </button>
        )}
      </div>

      {rebuildErr && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {rebuildErr}
          </span>
          <button
            type="button"
            onClick={() => setRebuildErr("")}
            className="text-xs font-semibold text-rose-800 hover:underline"
          >
            Tutup
          </button>
        </div>
      )}

      <Card className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative min-w-[220px] flex-1">
          <label htmlFor="docmatch-search-input" className="sr-only">
            Cari kesesuaian dokumen berdasarkan No. SEP atau nama pasien
          </label>
          <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-600 sm:top-2.5" aria-hidden="true" />
          <input
            id="docmatch-search-input"
            type="text"
            placeholder="Cari No. SEP atau nama pasien..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="min-h-[44px] w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
          />
        </div>
        <div>
          <label htmlFor="docmatch-status-filter" className="sr-only">
            Filter status kesesuaian dokumen
          </label>
          <select
            id="docmatch-status-filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 sm:min-h-0"
          >
            <option value="all">Semua Status</option>
            <option value="Tidak Sesuai">Tidak Sesuai</option>
            <option value="Parsial">Parsial</option>
            <option value="Sesuai">Sesuai</option>
          </select>
        </div>
      </Card>

      {isError ? (
        <QueryErrorState
          title="Gagal memuat data kesesuaian dokumen"
          error={error}
          onRetry={() => refetch()}
        />
      ) : (
        <div className="grid gap-5 lg:grid-cols-12">
          {/* Left List of SEPs */}
          <Card className="overflow-hidden lg:col-span-4">
            <div className="border-b border-slate-200 bg-slate-50 px-4 py-3 text-xs font-bold uppercase text-slate-700">
              Daftar Klaim ({items.length})
            </div>
            <div className="max-h-[600px] divide-y divide-slate-100 overflow-y-auto">
              {isLoading ? (
                <div className="p-6 text-center text-xs text-slate-600">
                  Memuat pencocokan dokumen...
                </div>
              ) : items.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-600">
                  Belum ada data pencocokan dokumen.
                </div>
              ) : (
                items.slice(0, visibleCount).map((it) => (
                  <button
                    key={it.id}
                    type="button"
                    aria-current={activeItem?.id === it.id ? "true" : undefined}
                    onClick={() => setSelectedId(it.id)}
                    className={`w-full px-4 py-3 text-left transition ${
                      activeItem?.id === it.id
                        ? "border-l-4 border-l-bpjs-600 bg-bpjs-50"
                        : "hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold tabular-nums text-slate-900">
                        {it.no_sep}
                      </span>
                      <StatusBadge status={it.status_kesesuaian} />
                    </div>
                    <div className="mt-1 flex items-center justify-between text-xs text-slate-600">
                      <span>{it.nama_pasien || "-"}</span>
                      {it.discrepancies.length > 0 && (
                        <span className="font-semibold text-rose-700">
                          {it.discrepancies.length} selisih
                        </span>
                      )}
                    </div>
                  </button>
                ))
              )}
              {items.length > visibleCount && (
                <div className="p-3 text-center">
                  <button
                    type="button"
                    onClick={() => setVisibleCount((prev) => prev + 80)}
                    className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Muat 80 lagi ({visibleCount}/{items.length})
                  </button>
                </div>
              )}
            </div>
          </Card>

          {/* Right Side-by-Side Comparison View (PRD F6 & 13.3) */}
          <div className="space-y-4 lg:col-span-8">
            {!activeItem ? (
              <Card className="p-10 text-center text-sm text-slate-600">
                Pilih salah satu SEP di sebelah kiri untuk melihat perbandingan
                dokumen berdampingan.
              </Card>
            ) : (
              <>
                <Card className="p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
                    <div>
                      <h2 className="text-base font-bold text-slate-900 sm:text-lg">
                        Perbandingan Berdampingan: {activeItem.no_sep}
                      </h2>
                      <p className="text-xs text-slate-600">
                        Pasien: {activeItem.nama_pasien || "-"} • Periode{" "}
                        {activeItem.periode}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {activeItem.resume_medis_data.source_type === "excel_gabungan" && (
                        <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                          Mode Excel Ekstrak (Tanpa PDF)
                        </span>
                      )}
                      {activeItem.no_sep && (
                        <Link
                          href={`/koding?q=${encodeURIComponent(activeItem.no_sep)}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-bpjs-200 bg-bpjs-50 px-2.5 py-1 text-xs font-semibold text-bpjs-800 hover:bg-bpjs-100"
                        >
                          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                          Buka di Koding
                        </Link>
                      )}
                      <StatusBadge status={activeItem.status_kesesuaian} />
                    </div>
                  </div>

                  {/* 4-column side by side cards */}
                  <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    {/* 1. SEP */}
                    <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs">
                      <div className="font-bold uppercase text-bpjs-700">
                        1. Surat Eligibilitas (SEP)
                      </div>
                      <dl className="mt-2 space-y-1.5">
                        <div>
                          <dt className="text-slate-600">Tgl Pelayanan</dt>
                          <dd className="font-semibold tabular-nums text-slate-900">
                            {String(activeItem.sep_data.tgl_pelayanan || "-")}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Diagnosa SEP</dt>
                          <dd className="font-mono font-bold text-slate-900">
                            {String(activeItem.sep_data.diagnosa_sep || "-")}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Poli / Kelas</dt>
                          <dd className="text-slate-800">
                            {String(activeItem.sep_data.poli_atau_kelas || "-")}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">DPJP</dt>
                          <dd className="text-slate-800">
                            {String(activeItem.sep_data.dpjp || "-")}
                          </dd>
                        </div>
                      </dl>
                    </div>

                    {/* 2. Rekam Medis (Excel Ekstrak / PDF) */}
                    {(() => {
                      const isExcelRm =
                        activeItem.resume_medis_data.source_type === "excel_gabungan" ||
                        Boolean(activeItem.resume_medis_data.non_pdf_mode);
                      const kodingCodes =
                        (activeItem.resume_medis_data.koding_icd10_codes as string[]) || [];
                      return (
                        <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs">
                          <div className="font-bold uppercase text-bpjs-700">
                            {isExcelRm ? "2. Rekam Medis (Excel Ekstrak)" : "2. Berkas PDF Rekam Medis"}
                          </div>
                          <dl className="mt-2 space-y-1.5">
                            <div>
                              <dt className="text-slate-600">
                                {isExcelRm ? "Status Kelengkapan RM" : "Status Kelengkapan PDF"}
                              </dt>
                              <dd className="font-semibold text-slate-900">
                                {String(activeItem.resume_medis_data.status_rm || "-")}
                              </dd>
                            </div>
                            <div>
                              <dt className="text-slate-600">
                                {isExcelRm ? "Diagnosa RM / Hasil Koding" : "Diagnosa SEP PDF / Pengkajian"}
                              </dt>
                              <dd className="font-mono font-bold text-slate-900">
                                {isExcelRm && kodingCodes.length > 0
                                  ? kodingCodes.join(", ")
                                  : `${String(activeItem.sep_data.diagnosa_sep_pdf || "-")} / ${String(
                                      activeItem.resume_medis_data.diagnosa_pengkajian_pdf ||
                                        activeItem.resume_medis_data.diagnosa_resume ||
                                        "-"
                                    )}`}
                              </dd>
                              {isExcelRm && Boolean(activeItem.resume_medis_data.diagnosa_pengkajian_pdf) && (
                                <dd className="mt-0.5 text-[11px] font-normal text-slate-600">
                                  {String(activeItem.resume_medis_data.diagnosa_pengkajian_pdf)}
                                </dd>
                              )}
                            </div>
                            <div>
                              <dt className="text-slate-600">
                                {isExcelRm ? "Tindakan / Penunjang RM" : "Tindakan / Penunjang PDF"}
                              </dt>
                              <dd className="font-mono text-slate-800">
                                {String(activeItem.resume_medis_data.tindakan_pdf || "") ||
                                  ((
                                    (activeItem.resume_medis_data
                                      .tindakan_resume as string[]) || []
                                  ).join(", ") || "-")}
                              </dd>
                            </div>
                            <div>
                              <dt className="text-slate-600">
                                {isExcelRm ? "Total Biaya RS (Rincian Excel)" : "Total Biaya RS (Rincian PDF)"}
                              </dt>
                              <dd className="font-semibold tabular-nums text-slate-900">
                                {Number(activeItem.resume_medis_data.total_biaya_pdf || 0) > 0
                                  ? formatRupiah(Number(activeItem.resume_medis_data.total_biaya_pdf))
                                  : "-"}
                              </dd>
                            </div>
                          </dl>
                        </div>
                      );
                    })()}

                    {/* 3. Bukti Pelayanan / E-Klaim */}
                    <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs">
                      <div className="font-bold uppercase text-bpjs-700">
                        3. Data E-Klaim (TXT)
                      </div>
                      <dl className="mt-2 space-y-1.5">
                        <div>
                          <dt className="text-slate-600">Tgl Masuk - Pulang</dt>
                          <dd className="font-semibold tabular-nums text-slate-900">
                            {String(
                              activeItem.bukti_pelayanan_data.tgl_masuk || "-"
                            )}{" "}
                            s/d{" "}
                            {String(
                              activeItem.bukti_pelayanan_data.tgl_pulang || "-"
                            )}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">ICD-10 Diklaim</dt>
                          <dd className="font-mono font-bold text-slate-900">
                            {String(
                              activeItem.bukti_pelayanan_data.icd10_klaim || "-"
                            )}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Tindakan Diklaim</dt>
                          <dd className="font-mono text-slate-800">
                            {(
                              (activeItem.bukti_pelayanan_data
                                .tindakan_diklaim as string[]) || []
                            ).join(", ") || "-"}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Tarif INA-CBG / RS</dt>
                          <dd className="font-semibold tabular-nums text-slate-900">
                            {formatRupiah(
                              Number(
                                activeItem.bukti_pelayanan_data.tarif_inacbg || 0
                              )
                            )}
                            {Number(activeItem.bukti_pelayanan_data.tarif_rs || 0) > 0
                              ? ` / RS: ${formatRupiah(
                                  Number(activeItem.bukti_pelayanan_data.tarif_rs)
                                )}`
                              : ""}
                          </dd>
                        </div>
                      </dl>
                    </div>

                    {/* 4. Data PCare */}
                    <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs">
                      <div className="font-bold uppercase text-bpjs-700">
                        4. Data Input PCare
                      </div>
                      <dl className="mt-2 space-y-1.5">
                        <div>
                          <dt className="text-slate-600">Ketersediaan</dt>
                          <dd className="font-semibold text-slate-900">
                            {activeItem.pcare_data.tersedia
                              ? "Tersedia"
                              : "Tidak Ada"}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Kode Faskes PCare</dt>
                          <dd className="font-mono text-slate-800">
                            {String(activeItem.pcare_data.kode_faskes || "-")}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Faskes Perujuk</dt>
                          <dd className="text-slate-800">
                            {String(activeItem.pcare_data.faskes_perujuk || "-")}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Diagnosa PCare</dt>
                          <dd className="font-mono font-bold text-slate-900">
                            {String(activeItem.pcare_data.diagnosa_pcare || "-")}
                          </dd>
                        </div>
                      </dl>
                    </div>
                  </div>
                </Card>

                {/* Discrepancies */}
                <Card className="p-5">
                  <h3 className="text-sm font-bold text-slate-900">
                    Temuan Ketidaksesuaian Dokumen
                  </h3>
                  {activeItem.discrepancies.length === 0 ? (
                    <div className="mt-3 flex items-center gap-2 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-900">
                      <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
                      Seluruh dokumen (SEP, Resume Medis, Bukti Pelayanan, dan
                      PCare) sinkron dan sesuai.
                    </div>
                  ) : (
                    <div className="mt-3 space-y-2.5">
                      {activeItem.discrepancies.map((d, idx) => (
                        <div
                          key={idx}
                          className="rounded-lg border border-rose-200 bg-rose-50/50 p-3"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <AlertTriangle className="h-4 w-4 text-rose-700" aria-hidden="true" />
                              <span className="text-sm font-bold text-slate-900">
                                {d.field}
                              </span>
                            </div>
                            <SeverityBadge severity={d.tingkat} />
                          </div>
                          <p className="mt-1 text-xs text-slate-700">
                            {d.penjelasan}
                          </p>
                          <div className="mt-2 grid gap-2 text-xs sm:grid-cols-2">
                            <div className="rounded border border-slate-200 bg-white px-2.5 py-1.5">
                              <span className="text-slate-600">{d.sumber_a}: </span>
                              <strong className="font-mono text-slate-900">
                                {d.nilai_a}
                              </strong>
                            </div>
                            <div className="rounded border border-slate-200 bg-white px-2.5 py-1.5">
                              <span className="text-slate-600">{d.sumber_b}: </span>
                              <strong className="font-mono text-slate-900">
                                {d.nilai_b}
                              </strong>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
