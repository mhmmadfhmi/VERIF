"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, Download, Lightbulb, Search } from "lucide-react";
import { API_BASE_URL, CATEGORY_META, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { Card, QueryErrorState, SeverityBadge, StatusBadge } from "@/components/ui/Primitives";
import { UnderklaimTindakanPanel } from "@/components/UnderklaimTindakanPanel";

const MAX_VALIDASI_PER_PAGE = 20;

interface ComparisonData {
  mismatch_label?: string;
  eklaim?: {
    no_sep?: string;
    no_kartu?: string;
    tgl_masuk?: string;
    tgl_pulang?: string;
    jenis_rawat?: string;
    cara_pulang?: string;
    status_rme?: string;
  };
  vclaim?: {
    no_sep?: string;
    no_kartu?: string;
    tgl_sep?: string;
    tgl_pulang?: string;
    poli_tujuan?: string;
    status_rujukan_kontrol?: string;
    status_pulang?: string;
    tgl_meninggal?: string;
    status_kepesertaan?: string;
    sumber_data?: string;
  };
  selisih_hari?: number | null;
  no_kartu_sama?: boolean;
}

interface ValidationFinding {
  id: number;
  periode: string;
  kategori: string;
  kategori_label: string;
  tingkat_keparahan: string;
  kode_aturan: string;
  judul: string;
  pesan: string;
  saran_perbaikan: string;
  no_sep: string;
  no_rm: string;
  nama_pasien: string;
  status_tindak_lanjut: string;
  catatan_tindak_lanjut: string;
  metadata_json?: {
    comparison?: ComparisonData;
    [key: string]: unknown;
  };
}

export default function ValidasiKategoriPage() {
  const params = useParams<{ kategori: string }>();
  const kategori = params?.kategori || "kaidah-koding";
  const meta = CATEGORY_META[kategori];
  const { user } = useAuth();
  const queryClient = useQueryClient();

  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");
  const [severity, setSeverity] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [actionErr, setActionErr] = useState("");
  const canEdit = user?.role === "admin";
  const hasActiveFilter = Boolean(
    tanggalAwal ||
      tanggalAkhir ||
      severity !== "all" ||
      statusFilter !== "all" ||
      debouncedSearch.trim()
  );
  const hasFilter = Boolean(hasActiveFilter || search);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(search), 250);
    return () => clearTimeout(t);
  }, [search]);

  useEffect(() => {
    setPage(0);
  }, [kategori, tanggalAwal, tanggalAkhir, severity, statusFilter, debouncedSearch]);

  async function handleExportExcel() {
    setActionErr("");
    setExporting(true);
    try {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (severity !== "all") qs.set("severity", severity);
      if (statusFilter !== "all") qs.set("status_tindak_lanjut", statusFilter);
      if (search.trim()) qs.set("search", search.trim());
      const token = getStoredToken();
      const url = `${API_BASE_URL}/validations/${kategori}/export${
        qs.toString() ? `?${qs.toString()}` : ""
      }`;
      const res = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) {
        throw new Error(`Gagal mengekspor data validasi (${res.status})`);
      }
      const blob = await res.blob();
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objectUrl;
      const dateTag =
        tanggalAwal && tanggalAkhir && tanggalAwal !== tanggalAkhir
          ? `${tanggalAwal}_sd_${tanggalAkhir}`
          : tanggalAwal || tanggalAkhir || "semua";
      a.download = `validasi_${kategori}_${dateTag}.xlsx`;
      a.click();
      URL.revokeObjectURL(objectUrl);
    } catch (err: unknown) {
      setActionErr(
        err instanceof Error ? err.message : "Gagal mengekspor file Excel."
      );
    } finally {
      setExporting(false);
    }
  }

  const { data, isLoading, isError, error, refetch } = useQuery<{
    kategori: string;
    label: string;
    total: number;
    items: ValidationFinding[];
  }>({
    queryKey: [
      "validations",
      kategori,
      tanggalAwal,
      tanggalAkhir,
      severity,
      statusFilter,
      debouncedSearch,
      page,
    ],
    enabled: hasActiveFilter,
    placeholderData: keepPreviousData,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (severity !== "all") qs.set("severity", severity);
      if (statusFilter !== "all") qs.set("status_tindak_lanjut", statusFilter);
      if (debouncedSearch.trim()) qs.set("search", debouncedSearch.trim());
      qs.set("limit", String(MAX_VALIDASI_PER_PAGE));
      qs.set("offset", String(page * MAX_VALIDASI_PER_PAGE));
      return apiFetch(`/validations/${kategori}?${qs.toString()}`);
    },
  });
  const displayedItems = (data?.items || []).slice(0, MAX_VALIDASI_PER_PAGE);
  const totalMatching = data?.total ?? displayedItems.length;
  const totalPages = Math.max(1, Math.ceil(totalMatching / MAX_VALIDASI_PER_PAGE));

  const statusMutation = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) =>
      apiFetch(`/validations/results/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status_tindak_lanjut: status }),
      }),
    onSuccess: () => {
      setActionErr("");
      queryClient.invalidateQueries({ queryKey: ["validations", kategori] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    },
    onError: (err: unknown) => {
      setActionErr(
        err instanceof Error ? err.message : "Gagal memperbarui status tindak lanjut."
      );
    },
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
              {meta?.label || data?.label || kategori}
            </h1>
            {hasActiveFilter && (
              <span className="rounded-full bg-slate-200 px-2.5 py-0.5 text-xs font-bold tabular-nums text-slate-800">
                {data?.total ?? 0} temuan
              </span>
            )}
          </div>
          <p className="mt-1 text-sm text-slate-600">
            {meta?.shortDesc || "Daftar temuan validasi klaim BPJS."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={handleExportExcel}
            disabled={exporting}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-lg bg-bpjs-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            {exporting ? "Mengekspor..." : "Export Excel"}
          </button>
          <Link
            href="/validasi/aturan"
            className="text-xs font-semibold text-bpjs-700 hover:underline"
          >
            Kelola Aturan Validasi
          </Link>
        </div>
      </div>

      {actionErr && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {actionErr}
          </span>
          <button
            type="button"
            onClick={() => setActionErr("")}
            className="text-xs font-semibold text-rose-800 hover:underline"
          >
            Tutup
          </button>
        </div>
      )}

      <nav aria-label="Kategori validasi" className="flex flex-wrap gap-2">
        {Object.entries(CATEGORY_META).map(([slug, info]) => (
          <Link
            key={slug}
            href={`/validasi/${slug}`}
            aria-current={slug === kategori ? "page" : undefined}
            className={`inline-flex min-h-[40px] items-center rounded-lg border px-3 py-1.5 text-xs font-semibold transition sm:min-h-0 ${
              slug === kategori
                ? "border-bpjs-600 bg-bpjs-600 text-white"
                : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            {info.label}
          </Link>
        ))}
      </nav>

      <Card className="flex min-w-0 flex-wrap items-center gap-3 p-4">
        <div className="relative w-full min-w-0 sm:min-w-[200px] sm:flex-1">
          <label htmlFor="validasi-search-input" className="sr-only">
            Cari temuan validasi
          </label>
          <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-600 sm:top-2.5" aria-hidden="true" />
          <input
            id="validasi-search-input"
            type="text"
            placeholder="Cari No. SEP, pasien, kode aturan, atau penjelasan..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="min-h-[44px] w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-[36px] sm:py-1.5"
          />
        </div>
        <div className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:w-auto">
          <label htmlFor="validasi-date-range" className="shrink-0 text-xs font-medium text-slate-700">
            Periode:
          </label>
          <DateRangePicker
            triggerId="validasi-date-range"
            startDate={tanggalAwal}
            endDate={tanggalAkhir}
            onChange={(s, e) => {
              setTanggalAwal(s);
              setTanggalAkhir(e);
            }}
          />
        </div>
        <div>
          <label htmlFor="validasi-severity-filter" className="sr-only">
            Filter tingkat keparahan
          </label>
          <select
            id="validasi-severity-filter"
            value={severity}
            onChange={(e) => setSeverity(e.target.value)}
            className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 sm:min-h-[36px] sm:py-1.5"
          >
            <option value="all">Semua Keparahan</option>
            <option value="kritis">Kritis</option>
            <option value="tinggi">Tinggi</option>
            <option value="sedang">Sedang</option>
            <option value="rendah">Rendah</option>
          </select>
        </div>
        <div>
          <label htmlFor="validasi-status-filter" className="sr-only">
            Filter status tindak lanjut
          </label>
          <select
            id="validasi-status-filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 sm:min-h-[36px] sm:py-1.5"
          >
            <option value="all">Semua Status</option>
            <option value="baru">Baru</option>
            <option value="ditinjau">Ditinjau</option>
            <option value="diperbaiki">Diperbaiki</option>
            <option value="diabaikan">Diabaikan</option>
          </select>
        </div>
        {hasFilter && (
          <button
            type="button"
            onClick={() => {
              setSearch("");
              setDebouncedSearch("");
              setTanggalAwal("");
              setTanggalAkhir("");
              setSeverity("all");
              setStatusFilter("all");
              setPage(0);
            }}
            className="min-h-[44px] shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:min-h-[36px] sm:py-1.5"
          >
            Reset Filter
          </button>
        )}
      </Card>

      {kategori === "underklaim" && (
        <UnderklaimTindakanPanel
          tanggalAwal={tanggalAwal}
          tanggalAkhir={tanggalAkhir}
        />
      )}

      {!hasActiveFilter ? (
        <Card className="p-8 text-center sm:p-10">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-bpjs-50 text-bpjs-700">
            <Search className="h-6 w-6" aria-hidden="true" />
          </div>
          <h2 className="mt-3 text-base font-bold text-slate-900">
            Cari atau Filter Temuan Validasi
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-sm text-slate-600">
            Data validasi tidak langsung dimuat di awal agar tampilan tetap ringan.
            Masukkan No. SEP, pasien, atau kode aturan, pilih rentang{" "}
            <strong>Periode</strong>, atau pilih filter{" "}
            <strong>Keparahan</strong> / <strong>Status</strong> untuk menampilkan data.
          </p>
        </Card>
      ) : isLoading ? (
        <Card className="p-8 text-center text-sm text-slate-600">
          Memuat temuan validasi...
        </Card>
      ) : isError ? (
        <QueryErrorState
          title="Gagal memuat daftar temuan validasi"
          error={error}
          onRetry={() => refetch()}
        />
      ) : (data?.items || []).length === 0 ? (
        <Card className="p-10 text-center">
          <CheckCircle2 className="mx-auto h-10 w-10 text-emerald-700" aria-hidden="true" />
          <p className="mt-3 text-sm font-semibold text-slate-900">
            Tidak ada temuan pada kategori ini
          </p>
          <p className="mt-1 text-xs text-slate-600">
            Seluruh klaim pada filter saat ini bersih untuk kategori {meta?.label}.
          </p>
        </Card>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
            <span>
              Menampilkan{" "}
              <strong className="tabular-nums text-slate-900">
                {displayedItems.length}
              </strong>{" "}
              dari{" "}
              <strong className="tabular-nums text-slate-900">
                {totalMatching}
              </strong>{" "}
              temuan (maksimal {MAX_VALIDASI_PER_PAGE} data per halaman)
            </span>
            {totalPages > 1 && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={page === 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                  className="min-h-[36px] rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  Sebelumnya
                </button>
                <span className="font-medium tabular-nums text-slate-700">
                  Hal. {page + 1} / {totalPages}
                </span>
                <button
                  type="button"
                  disabled={page + 1 >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                  className="min-h-[36px] rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  Berikutnya
                </button>
              </div>
            )}
          </div>
          {displayedItems.map((item) => (
            <Card key={item.id} className="p-5">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <SeverityBadge severity={item.tingkat_keparahan} />
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-semibold text-slate-800">
                      {item.kode_aturan}
                    </span>
                    <span className="font-mono text-xs font-semibold tabular-nums text-bpjs-700">
                      SEP: {item.no_sep || "-"}
                    </span>
                    <span className="text-xs text-slate-600">
                      • {item.nama_pasien || "Tanpa Nama"} ({item.no_rm || "-"})
                    </span>
                    <StatusBadge status={item.status_tindak_lanjut} />
                  </div>

                  <h2 className="text-base font-bold text-slate-900">
                    {item.judul}
                  </h2>
                  <p className="text-sm text-slate-700">{item.pesan}</p>

                  {item.metadata_json?.comparison && (() => {
                    const comp = item.metadata_json.comparison;
                    const isStatusPulang = Boolean(comp.eklaim?.cara_pulang || comp.vclaim?.status_pulang);
                    return (
                      <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                          <span className="text-xs font-bold uppercase tracking-wide text-slate-700">
                            Rincian Data yang Dibandingkan
                          </span>
                          {typeof comp.selisih_hari === "number" ? (
                            <span className="rounded bg-rose-100 px-2 py-0.5 text-xs font-semibold tabular-nums text-rose-900">
                              Selisih {comp.selisih_hari} hari
                            </span>
                          ) : comp.mismatch_label ? (
                            <span className="rounded bg-rose-100 px-2 py-0.5 text-xs font-semibold text-rose-900">
                              {comp.mismatch_label}
                            </span>
                          ) : null}
                        </div>
                        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                          <div className="rounded-md border border-slate-200 bg-white p-2.5 text-xs">
                            <div className="font-bold text-slate-900">
                              {isStatusPulang
                                ? "Data dari E-Klaim (Grouper) & RME RS"
                                : "Data dari E-Klaim (File .txt / hasil grouping)"}
                            </div>
                            <dl className="mt-1.5 space-y-1 text-slate-700">
                              <div className="flex justify-between gap-2">
                                <dt className="text-slate-600">No. SEP:</dt>
                                <dd className="font-mono font-semibold tabular-nums text-slate-900">
                                  {comp.eklaim?.no_sep || "-"}
                                </dd>
                              </div>
                              <div className="flex justify-between gap-2">
                                <dt className="text-slate-600">No. Kartu:</dt>
                                <dd className="font-mono tabular-nums text-slate-900">
                                  {comp.eklaim?.no_kartu || "-"}
                                </dd>
                              </div>
                              {isStatusPulang ? (
                                <>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-slate-600">Cara Pulang (Grouper):</dt>
                                    <dd className="rounded bg-rose-50 px-1.5 py-0.5 font-semibold text-rose-900">
                                      {comp.eklaim?.cara_pulang || "-"}
                                    </dd>
                                  </div>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-slate-600">Tgl Masuk / Keluar:</dt>
                                    <dd className="font-mono tabular-nums text-slate-900">
                                      {comp.eklaim?.tgl_masuk || "-"} s/d {comp.eklaim?.tgl_pulang || "-"}
                                    </dd>
                                  </div>
                                  {comp.eklaim?.status_rme && (
                                    <div className="flex flex-col gap-0.5 pt-0.5">
                                      <dt className="text-slate-600">Catatan RME RS:</dt>
                                      <dd className="font-medium text-slate-900">
                                        {comp.eklaim.status_rme}
                                      </dd>
                                    </div>
                                  )}
                                </>
                              ) : (
                                <>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-slate-600">Tgl Masuk (MRS) / Layanan:</dt>
                                    <dd className="rounded bg-rose-50 px-1.5 py-0.5 font-mono font-bold tabular-nums text-rose-900">
                                      {comp.eklaim?.tgl_masuk || "-"}
                                    </dd>
                                  </div>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-slate-600">Tgl Keluar (KRS):</dt>
                                    <dd className="font-mono tabular-nums text-slate-900">
                                      {comp.eklaim?.tgl_pulang || "-"}
                                    </dd>
                                  </div>
                                </>
                              )}
                            </dl>
                          </div>

                          <div className="rounded-md border border-slate-200 bg-white p-2.5 text-xs">
                            <div className="font-bold text-slate-900">
                              Data dari VClaim BPJS Kesehatan
                            </div>
                            <dl className="mt-1.5 space-y-1 text-slate-700">
                              <div className="flex justify-between gap-2">
                                <dt className="text-slate-600">No. SEP:</dt>
                                <dd className="font-mono font-semibold tabular-nums text-slate-900">
                                  {comp.vclaim?.no_sep || "-"}
                                </dd>
                              </div>
                              <div className="flex justify-between gap-2">
                                <dt className="text-slate-600">No. Kartu:</dt>
                                <dd className="font-mono tabular-nums text-slate-900">
                                  {comp.vclaim?.no_kartu || "-"}
                                </dd>
                              </div>
                              {isStatusPulang ? (
                                <>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-slate-600">Status Pulang V-Claim:</dt>
                                    <dd className="rounded bg-emerald-50 px-1.5 py-0.5 font-semibold text-emerald-900">
                                      {comp.vclaim?.status_pulang || "-"}
                                    </dd>
                                  </div>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-slate-600">Tanggal Meninggal:</dt>
                                    <dd className="font-mono font-semibold tabular-nums text-slate-900">
                                      {comp.vclaim?.tgl_meninggal || "-"}
                                    </dd>
                                  </div>
                                  <div className="flex flex-col gap-0.5 pt-0.5">
                                    <dt className="text-slate-600">Kepesertaan / Sumber Data:</dt>
                                    <dd className="font-medium text-slate-900">
                                      {comp.vclaim?.status_kepesertaan && comp.vclaim.status_kepesertaan !== "-"
                                        ? `${comp.vclaim.status_kepesertaan} | `
                                        : ""}
                                      {comp.vclaim?.sumber_data || "-"}
                                    </dd>
                                  </div>
                                </>
                              ) : (
                                <>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-slate-600">Tanggal SEP Penerbitan:</dt>
                                    <dd className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono font-bold tabular-nums text-emerald-900">
                                      {comp.vclaim?.tgl_sep || "-"}
                                    </dd>
                                  </div>
                                  <div className="flex flex-col gap-0.5 pt-0.5">
                                    <dt className="text-slate-600">Rujukan / Kontrol / Poli:</dt>
                                    <dd className="font-medium text-slate-900">
                                      {comp.vclaim?.poli_tujuan
                                        ? `Poli ${comp.vclaim.poli_tujuan} | `
                                        : ""}
                                      {comp.vclaim?.status_rujukan_kontrol || "-"}
                                    </dd>
                                  </div>
                                </>
                              )}
                            </dl>
                          </div>
                        </div>
                      </div>
                    );
                  })()}

                  <div className="flex items-start gap-2 rounded-lg bg-bpjs-50/70 px-3 py-2 text-xs text-bpjs-900">
                    <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-bpjs-700" aria-hidden="true" />
                    <div>
                      <span className="font-semibold">Saran Perbaikan: </span>
                      {item.saran_perbaikan}
                    </div>
                  </div>
                </div>

                {canEdit && (
                  <div className="flex shrink-0 flex-wrap gap-2 lg:flex-col">
                    <button
                      type="button"
                      disabled={statusMutation.isPending}
                      onClick={() =>
                        statusMutation.mutate({ id: item.id, status: "ditinjau" })
                      }
                      className="min-h-[40px] rounded-lg border border-sky-200 bg-sky-50 px-3 py-1.5 text-xs font-semibold text-sky-800 hover:bg-sky-100 disabled:opacity-50 sm:min-h-0"
                    >
                      Tandai Ditinjau
                    </button>
                    <button
                      type="button"
                      disabled={statusMutation.isPending}
                      onClick={() =>
                        statusMutation.mutate({
                          id: item.id,
                          status: "diperbaiki",
                        })
                      }
                      className="min-h-[40px] rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50 sm:min-h-0"
                    >
                      Sudah Diperbaiki
                    </button>
                    <button
                      type="button"
                      disabled={statusMutation.isPending}
                      onClick={() =>
                        statusMutation.mutate({
                          id: item.id,
                          status: "diabaikan",
                        })
                      }
                      className="min-h-[40px] rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 sm:min-h-0"
                    >
                      Abaikan
                    </button>
                  </div>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
