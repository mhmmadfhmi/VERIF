"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowUpRight,
  Calendar,
  Check,
  CheckCheck,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  Lightbulb,
  Search,
  X,
} from "lucide-react";
import { API_BASE_URL, CATEGORY_META, apiFetch, formatRupiah, getStoredToken } from "@/lib/api";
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

interface CcMccHit {
  kode: string;
  diagnosa_rm: string;
  kategori: "MCC" | "CC" | string;
  label: string;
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
    severity_saat_ini?: string;
    potensi_severity?: string;
    kode_inacbg?: string;
    tarif_inacbg?: number;
    tarif_rs?: number;
    selisih_tarif_rs?: number;
    missing_mcc?: CcMccHit[];
    missing_cc?: CcMccHit[];
    [key: string]: unknown;
  };
}

interface QuickSummary {
  kategori: string;
  total: number;
  belum_ditindaklanjuti: number;
  baru: number;
  diperbaiki: number;
  kritis: number;
  tinggi: number;
  latest_date: string;
  by_rule: Array<{ kode_aturan: string; count: number }>;
}

function getLocalIsoDate(offsetDays = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

export default function ValidasiKategoriPage() {
  const params = useParams<{ kategori: string }>();
  const kategori = params?.kategori || "kaidah-koding";
  const meta = CATEGORY_META[kategori];
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const listTopRef = useRef<HTMLDivElement>(null);

  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");
  const [severity, setSeverity] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [ruleFilter, setRuleFilter] = useState("all");
  const [showAllUnfiltered, setShowAllUnfiltered] = useState(false);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [actionErr, setActionErr] = useState("");
  const [actionSuccess, setActionSuccess] = useState("");
  const [copiedSep, setCopiedSep] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const canEdit = user?.role === "admin";

  const hasActiveFilter = Boolean(
    showAllUnfiltered ||
      tanggalAwal ||
      tanggalAkhir ||
      severity !== "all" ||
      statusFilter !== "all" ||
      ruleFilter !== "all" ||
      debouncedSearch.trim()
  );
  const hasFilter = Boolean(hasActiveFilter || search);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(search), 250);
    return () => clearTimeout(t);
  }, [search]);

  useEffect(() => {
    setPage(0);
    setSelectedIds([]);
  }, [kategori, tanggalAwal, tanggalAkhir, severity, statusFilter, ruleFilter, debouncedSearch, showAllUnfiltered]);

  useEffect(() => {
    setRuleFilter("all");
    setShowAllUnfiltered(false);
    setSelectedIds([]);
  }, [kategori]);

  useEffect(() => {
    if (!actionSuccess) return;
    const t = window.setTimeout(() => setActionSuccess(""), 4500);
    return () => window.clearTimeout(t);
  }, [actionSuccess]);

  const { data: quickSummary } = useQuery<QuickSummary>({
    queryKey: ["validation-quick-summary", kategori],
    queryFn: () => apiFetch<QuickSummary>(`/validations/${kategori}/quick-summary`),
    staleTime: 15_000,
  });

  async function handleCopySep(sep: string) {
    const clean = (sep || "").trim();
    if (!clean) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(clean);
      } else {
        const ta = document.createElement("textarea");
        ta.value = clean;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      setCopiedSep(clean);
      window.setTimeout(() => setCopiedSep((cur) => (cur === clean ? null : cur)), 1600);
    } catch {
      // ignore clipboard errors
    }
  }

  function goToPage(nextPage: number) {
    setPage(nextPage);
    setSelectedIds([]);
    if (listTopRef.current) {
      listTopRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  async function handleExportExcel() {
    setActionErr("");
    setExporting(true);
    try {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (severity !== "all") qs.set("severity", severity);
      if (statusFilter !== "all") qs.set("status_tindak_lanjut", statusFilter);
      if (ruleFilter !== "all") qs.set("kode_aturan", ruleFilter);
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
      ruleFilter,
      debouncedSearch,
      showAllUnfiltered,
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
      if (ruleFilter !== "all") qs.set("kode_aturan", ruleFilter);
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
    onSuccess: (_res, vars) => {
      setActionErr("");
      setActionSuccess(`Status temuan diperbarui menjadi "${vars.status}".`);
      queryClient.invalidateQueries({ queryKey: ["validations", kategori] });
      queryClient.invalidateQueries({ queryKey: ["validation-quick-summary", kategori] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    },
    onError: (err: unknown) => {
      setActionErr(
        err instanceof Error ? err.message : "Gagal memperbarui status tindak lanjut."
      );
    },
  });

  const bulkStatusMutation = useMutation({
    mutationFn: ({ ids, status }: { ids: number[]; status: string }) =>
      apiFetch<{ updated: number; status_tindak_lanjut: string }>(
        "/validations/results/bulk-status",
        {
          method: "POST",
          body: JSON.stringify({ ids, status_tindak_lanjut: status }),
        }
      ),
    onSuccess: (res) => {
      setActionErr("");
      setSelectedIds([]);
      setActionSuccess(
        `${res.updated} temuan berhasil ditandai "${res.status_tindak_lanjut}".`
      );
      queryClient.invalidateQueries({ queryKey: ["validations", kategori] });
      queryClient.invalidateQueries({ queryKey: ["validation-quick-summary", kategori] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    },
    onError: (err: unknown) => {
      setActionErr(
        err instanceof Error ? err.message : "Gagal memperbarui status massal."
      );
    },
  });

  const pageIds = displayedItems.map((it) => it.id);
  const allPageSelected = pageIds.length > 0 && pageIds.every((id) => selectedIds.includes(id));
  const pendingPageIds = displayedItems
    .filter((it) => it.status_tindak_lanjut !== "diperbaiki")
    .map((it) => it.id);

  function toggleSelectAllPage() {
    if (allPageSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(pageIds);
    }
  }

  function toggleSelectOne(id: number) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  }

  function resetAllFilters() {
    setSearch("");
    setDebouncedSearch("");
    setTanggalAwal("");
    setTanggalAkhir("");
    setSeverity("all");
    setStatusFilter("all");
    setRuleFilter("all");
    setShowAllUnfiltered(false);
    setSelectedIds([]);
    setPage(0);
  }

  const todayIso = getLocalIsoDate(0);
  const latestDate = quickSummary?.latest_date || "";

  const paginationControls = totalPages > 1 && (
    <div className="flex items-center gap-2">
      <button
        type="button"
        disabled={page === 0}
        onClick={() => goToPage(Math.max(0, page - 1))}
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
        onClick={() => goToPage(Math.min(totalPages - 1, page + 1))}
        className="min-h-[36px] rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
      >
        Berikutnya
      </button>
    </div>
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
              {meta?.label || data?.label || kategori}
            </h1>
            {hasActiveFilter ? (
              <span className="rounded-full bg-slate-200 px-2.5 py-0.5 text-xs font-bold tabular-nums text-slate-800">
                {data?.total ?? 0} temuan
              </span>
            ) : quickSummary ? (
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold tabular-nums text-slate-700">
                Total {quickSummary.total} temuan ({quickSummary.belum_ditindaklanjuti} belum selesai)
              </span>
            ) : null}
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

      <Card className="space-y-3 p-4">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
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
              <option value="belum_selesai">Belum Ditindaklanjuti (Baru &amp; Ditinjau)</option>
              <option value="baru">Baru</option>
              <option value="ditinjau">Ditinjau</option>
              <option value="diperbaiki">Diperbaiki</option>
              <option value="diabaikan">Diabaikan</option>
            </select>
          </div>
          {quickSummary && quickSummary.by_rule.length > 0 && (
            <div>
              <label htmlFor="validasi-rule-filter" className="sr-only">
                Filter kode aturan
              </label>
              <select
                id="validasi-rule-filter"
                value={ruleFilter}
                onChange={(e) => setRuleFilter(e.target.value)}
                className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 sm:min-h-[36px] sm:py-1.5"
              >
                <option value="all">Semua Aturan</option>
                {quickSummary.by_rule.map((r) => (
                  <option key={r.kode_aturan} value={r.kode_aturan}>
                    {r.kode_aturan} ({r.count})
                  </option>
                ))}
              </select>
            </div>
          )}
          {hasFilter && (
            <button
              type="button"
              onClick={resetAllFilters}
              className="min-h-[44px] shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:min-h-[36px] sm:py-1.5"
            >
              Reset Filter
            </button>
          )}
        </div>

        {/* Pintasan Filter Cepat */}
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-2.5 text-xs">
          <span className="font-semibold text-slate-500">Filter Cepat:</span>
          <button
            type="button"
            onClick={() =>
              setStatusFilter((cur) => (cur === "belum_selesai" ? "all" : "belum_selesai"))
            }
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-semibold transition ${
              statusFilter === "belum_selesai"
                ? "border-amber-500 bg-amber-500 text-white"
                : "border-amber-200 bg-amber-50 text-amber-900 hover:bg-amber-100"
            }`}
          >
            Belum Ditindaklanjuti
            {quickSummary && (
              <span className="tabular-nums opacity-90">
                ({quickSummary.belum_ditindaklanjuti})
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setSeverity((cur) => (cur === "kritis" ? "all" : "kritis"))}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-semibold transition ${
              severity === "kritis"
                ? "border-rose-600 bg-rose-600 text-white"
                : "border-rose-200 bg-rose-50 text-rose-900 hover:bg-rose-100"
            }`}
          >
            Kritis
            {quickSummary && (
              <span className="tabular-nums opacity-90">({quickSummary.kritis})</span>
            )}
          </button>
          {latestDate && (
            <button
              type="button"
              onClick={() => {
                if (tanggalAwal === latestDate && tanggalAkhir === latestDate) {
                  setTanggalAwal("");
                  setTanggalAkhir("");
                } else {
                  setTanggalAwal(latestDate);
                  setTanggalAkhir(latestDate);
                }
              }}
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 font-semibold transition ${
                tanggalAwal === latestDate && tanggalAkhir === latestDate
                  ? "border-bpjs-600 bg-bpjs-600 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-800 hover:bg-slate-100"
              }`}
            >
              <Calendar className="h-3 w-3" aria-hidden="true" />
              Tgl Terbaru ({latestDate})
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              if (tanggalAwal === todayIso && tanggalAkhir === todayIso) {
                setTanggalAwal("");
                setTanggalAkhir("");
              } else {
                setTanggalAwal(todayIso);
                setTanggalAkhir(todayIso);
              }
            }}
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 font-semibold transition ${
              tanggalAwal === todayIso && tanggalAkhir === todayIso
                ? "border-bpjs-600 bg-bpjs-600 text-white"
                : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            Hari Ini
          </button>
          {kategori === "underklaim" &&
            quickSummary?.by_rule.some((r) => r.kode_aturan === "UK-006") && (
              <button
                type="button"
                onClick={() => setRuleFilter((cur) => (cur === "UK-006" ? "all" : "UK-006"))}
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 font-semibold transition ${
                  ruleFilter === "UK-006"
                    ? "border-emerald-600 bg-emerald-600 text-white"
                    : "border-emerald-200 bg-emerald-50 text-emerald-900 hover:bg-emerald-100"
                }`}
              >
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                Naik Severity CC/MCC (
                {quickSummary.by_rule.find((r) => r.kode_aturan === "UK-006")?.count ?? 0})
              </button>
            )}
          {quickSummary && quickSummary.total > 0 && !hasActiveFilter && (
            <button
              type="button"
              onClick={() => setShowAllUnfiltered(true)}
              className="inline-flex items-center gap-1 rounded-full border border-bpjs-200 bg-bpjs-50 px-2.5 py-1 font-semibold text-bpjs-800 hover:bg-bpjs-100"
            >
              Tampilkan Semua ({quickSummary.total})
            </button>
          )}
        </div>
      </Card>

      {kategori === "underklaim" && (
        <UnderklaimTindakanPanel
          tanggalAwal={tanggalAwal}
          tanggalAkhir={tanggalAkhir}
        />
      )}

      <div ref={listTopRef} />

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
            Klik salah satu pintasan di bawah atau cari No. SEP / pilih periode.
          </p>
          {quickSummary && quickSummary.total > 0 && (
            <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
              {quickSummary.belum_ditindaklanjuti > 0 && (
                <button
                  type="button"
                  onClick={() => setStatusFilter("belum_selesai")}
                  className="rounded-lg bg-amber-500 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-amber-600"
                >
                  Lihat Belum Ditindaklanjuti ({quickSummary.belum_ditindaklanjuti})
                </button>
              )}
              {quickSummary.kritis > 0 && (
                <button
                  type="button"
                  onClick={() => setSeverity("kritis")}
                  className="rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-rose-700"
                >
                  Lihat Kritis ({quickSummary.kritis})
                </button>
              )}
              {latestDate && (
                <button
                  type="button"
                  onClick={() => {
                    setTanggalAwal(latestDate);
                    setTanggalAkhir(latestDate);
                  }}
                  className="rounded-lg border border-bpjs-300 bg-bpjs-50 px-3.5 py-2 text-xs font-semibold text-bpjs-800 hover:bg-bpjs-100"
                >
                  Tgl Terbaru ({latestDate})
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowAllUnfiltered(true)}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Tampilkan Semua ({quickSummary.total})
              </button>
            </div>
          )}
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
      ) : displayedItems.length === 0 ? (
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
          {/* Top bar: count + bulk actions + pagination */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-xs text-slate-600">
            <div className="flex flex-wrap items-center gap-3">
              {canEdit && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 font-semibold text-slate-800">
                  <input
                    type="checkbox"
                    checked={allPageSelected}
                    onChange={toggleSelectAllPage}
                    className="h-4 w-4 rounded border-slate-300 text-bpjs-600 focus:ring-bpjs-600"
                  />
                  Pilih Halaman
                </label>
              )}
              <span>
                Menampilkan{" "}
                <strong className="tabular-nums text-slate-900">
                  {displayedItems.length}
                </strong>{" "}
                dari{" "}
                <strong className="tabular-nums text-slate-900">
                  {totalMatching}
                </strong>{" "}
                temuan
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {canEdit && (
                <>
                  {selectedIds.length > 0 ? (
                    <>
                      <button
                        type="button"
                        disabled={bulkStatusMutation.isPending}
                        onClick={() =>
                          bulkStatusMutation.mutate({
                            ids: selectedIds,
                            status: "diperbaiki",
                          })
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                      >
                        <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />
                        Tandai {selectedIds.length} Terpilih Diperbaiki
                      </button>
                      <button
                        type="button"
                        disabled={bulkStatusMutation.isPending}
                        onClick={() =>
                          bulkStatusMutation.mutate({
                            ids: selectedIds,
                            status: "ditinjau",
                          })
                        }
                        className="rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-1.5 text-xs font-semibold text-sky-800 hover:bg-sky-100 disabled:opacity-50"
                      >
                        Ditinjau ({selectedIds.length})
                      </button>
                      <button
                        type="button"
                        disabled={bulkStatusMutation.isPending}
                        onClick={() =>
                          bulkStatusMutation.mutate({
                            ids: selectedIds,
                            status: "diabaikan",
                          })
                        }
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        Abaikan ({selectedIds.length})
                      </button>
                    </>
                  ) : (
                    pendingPageIds.length > 0 && (
                      <button
                        type="button"
                        disabled={bulkStatusMutation.isPending}
                        onClick={() =>
                          bulkStatusMutation.mutate({
                            ids: pendingPageIds,
                            status: "diperbaiki",
                          })
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50"
                      >
                        <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />
                        Tandai Halaman Diperbaiki ({pendingPageIds.length})
                      </button>
                    )
                  )}
                </>
              )}
              {paginationControls}
            </div>
          </div>

          {displayedItems.map((item) => {
            const isSelected = selectedIds.includes(item.id);
            const isDone = item.status_tindak_lanjut === "diperbaiki";
            const missingMcc = item.metadata_json?.missing_mcc || [];
            const missingCc = item.metadata_json?.missing_cc || [];
            const hasCcMcc = missingMcc.length > 0 || missingCc.length > 0;
            return (
              <Card
                key={item.id}
                className={`p-5 transition ${
                  isSelected
                    ? "ring-2 ring-bpjs-500"
                    : isDone
                    ? "border-l-4 border-l-emerald-500 bg-emerald-50/15"
                    : ""
                }`}
              >
                <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      {canEdit && (
                        <input
                          type="checkbox"
                          aria-label={`Pilih temuan SEP ${item.no_sep}`}
                          checked={isSelected}
                          onChange={() => toggleSelectOne(item.id)}
                          className="h-4 w-4 rounded border-slate-300 text-bpjs-600 focus:ring-bpjs-600"
                        />
                      )}
                      <SeverityBadge severity={item.tingkat_keparahan} />
                      <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-semibold text-slate-800">
                        {item.kode_aturan}
                      </span>
                      <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-bpjs-200 bg-bpjs-50/60 px-2 py-0.5 font-mono text-xs font-semibold tabular-nums text-bpjs-800">
                        SEP: {item.no_sep || "-"}
                        {item.no_sep && (
                          <button
                            type="button"
                            onClick={() => handleCopySep(item.no_sep)}
                            title="Salin No. SEP"
                            className="ml-0.5 rounded p-0.5 text-bpjs-700 hover:bg-bpjs-100"
                          >
                            {copiedSep === item.no_sep ? (
                              <Check className="h-3 w-3 text-emerald-700" />
                            ) : (
                              <Copy className="h-3 w-3" />
                            )}
                          </button>
                        )}
                      </span>
                      {item.no_sep && (
                        <Link
                          href={`/koding?q=${encodeURIComponent(item.no_sep)}`}
                          className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-100"
                        >
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                          Buka di Koding
                        </Link>
                      )}
                      <span className="text-xs text-slate-600">
                        • {item.nama_pasien || "Tanpa Nama"} ({item.no_rm || "-"})
                      </span>
                      <StatusBadge status={item.status_tindak_lanjut} />
                    </div>

                    <h2 className="text-base font-bold text-slate-900">
                      {item.judul}
                    </h2>
                    <p className="text-sm text-slate-700">{item.pesan}</p>

                    {/* Rincian Potensi Kenaikan Severity Level (UK-006 CC/MCC) */}
                    {hasCcMcc && (
                      <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3">
                        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-emerald-900">
                            <ArrowUpRight className="h-4 w-4 text-emerald-700" aria-hidden="true" />
                            Potensi Kenaikan Severity Level (CC/MCC)
                          </span>
                          <div className="flex flex-wrap items-center gap-2 text-xs">
                            <span className="rounded bg-white px-2 py-0.5 font-mono font-bold text-slate-800">
                              CBG: {item.metadata_json?.kode_inacbg || "-"}
                            </span>
                            <span className="rounded bg-emerald-600 px-2 py-0.5 font-bold text-white">
                              Severity {item.metadata_json?.severity_saat_ini || "I"} →{" "}
                              {item.metadata_json?.potensi_severity || "II"}
                            </span>
                          </div>
                        </div>
                        {(Number(item.metadata_json?.tarif_rs || 0) > 0 ||
                          Number(item.metadata_json?.tarif_inacbg || 0) > 0) && (
                          <div className="mb-2 flex flex-wrap gap-3 text-xs text-slate-700">
                            <span>
                              Tarif INA-CBG:{" "}
                              <strong className="tabular-nums text-slate-900">
                                {formatRupiah(Number(item.metadata_json?.tarif_inacbg || 0))}
                              </strong>
                            </span>
                            <span>
                              Tarif RS:{" "}
                              <strong className="tabular-nums text-slate-900">
                                {formatRupiah(Number(item.metadata_json?.tarif_rs || 0))}
                              </strong>
                            </span>
                            {Number(item.metadata_json?.selisih_tarif_rs || 0) > 0 && (
                              <span className="font-semibold text-rose-800">
                                Selisih RS vs CBG:{" "}
                                <strong className="tabular-nums">
                                  {formatRupiah(Number(item.metadata_json?.selisih_tarif_rs || 0))}
                                </strong>
                              </span>
                            )}
                          </div>
                        )}
                        <div className="flex flex-wrap gap-1.5">
                          {missingMcc.map((m, idx) => (
                            <span
                              key={`mcc-${idx}`}
                              className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2 py-1 text-xs text-rose-900"
                            >
                              <strong className="font-mono">{m.kode}</strong>
                              <span className="rounded bg-rose-600 px-1 py-0.2 text-[10px] font-bold text-white">
                                MCC
                              </span>
                              <span>{m.diagnosa_rm || m.label}</span>
                            </span>
                          ))}
                          {missingCc.map((m, idx) => (
                            <span
                              key={`cc-${idx}`}
                              className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-xs text-amber-950"
                            >
                              <strong className="font-mono">{m.kode}</strong>
                              <span className="rounded bg-amber-600 px-1 py-0.2 text-[10px] font-bold text-white">
                                CC
                              </span>
                              <span>{m.diagnosa_rm || m.label}</span>
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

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
            );
          })}

          {/* Bottom Pagination Bar */}
          {totalPages > 1 && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-xs text-slate-600">
              <span>
                Menampilkan{" "}
                <strong className="tabular-nums text-slate-900">
                  {page * MAX_VALIDASI_PER_PAGE + 1}–
                  {Math.min((page + 1) * MAX_VALIDASI_PER_PAGE, totalMatching)}
                </strong>{" "}
                dari{" "}
                <strong className="tabular-nums text-slate-900">
                  {totalMatching}
                </strong>{" "}
                temuan
              </span>
              {paginationControls}
            </div>
          )}
        </div>
      )}

      {/* Floating bottom-right toast notifications */}
      {(actionSuccess || actionErr) && (
        <div className="fixed bottom-5 right-5 z-50 flex max-w-md flex-col gap-2">
          {actionErr && (
            <div
              role="alert"
              className="flex items-start justify-between gap-3 rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-900 shadow-lg"
            >
              <span className="flex items-start gap-2">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" aria-hidden="true" />
                <span>{actionErr}</span>
              </span>
              <button
                type="button"
                onClick={() => setActionErr("")}
                className="rounded p-0.5 text-rose-700 hover:bg-rose-100"
                aria-label="Tutup pesan error"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          )}
          {actionSuccess && (
            <div
              role="status"
              className="flex items-start justify-between gap-3 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-950 shadow-lg"
            >
              <span className="flex items-start gap-2">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
                <span>{actionSuccess}</span>
              </span>
              <button
                type="button"
                onClick={() => setActionSuccess("")}
                className="rounded p-0.5 text-emerald-800 hover:bg-emerald-100"
                aria-label="Tutup notifikasi"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
