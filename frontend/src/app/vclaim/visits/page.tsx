"use client";

import React, { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ColumnDef } from "@tanstack/react-table";
import {
  CheckCircle2,
  Clock,
  Eye,
  FileCheck2,
  Filter,
  RefreshCw,
  Search,
  Users,
} from "lucide-react";
import { apiFetch, formatRupiah } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { VirtualizedDataTable } from "@/components/VirtualizedDataTable";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { AccessibleOverlay, Card, QueryErrorState } from "@/components/ui/Primitives";

type MonitoringStatus = "all" | "terkirim" | "terkoding" | "belum_terkoding";

interface VclaimVisit {
  id: number;
  periode: string;
  no_sep: string;
  no_kartu: string;
  no_rm: string;
  nama_pasien: string;
  tgl_sep: string;
  tgl_pulang: string;
  poli_tujuan: string;
  jenis_pelayanan: string;
  kelas_rawat: string;
  diagnosa_awal: string;
  faskes_perujuk: string;
  dpjp: string;
  status_klaim: string;
  biaya_diajukan: number;
  biaya_disetujui: number;
  pcare_kode_faskes: string;
  pcare_diagnosa: string;
  status_monitoring: "terkirim" | "terkoding" | "belum_terkoding";
  status_monitoring_label: string;
  status_monitoring_sumber: string;
  in_koding: boolean;
  in_eklaim: boolean;
  from_vclaim: boolean;
  sumber_import: string;
}

interface VclaimVisitsSummary {
  total: number;
  terkirim: number;
  terkoding: number;
  belum_terkoding: number;
}

interface VclaimVisitsResponse {
  total: number;
  summary: VclaimVisitsSummary;
  available_polis?: string[];
  items: VclaimVisit[];
}

function MonitoringStatusBadge({
  status,
  label,
}: {
  status: VclaimVisit["status_monitoring"];
  label?: string;
}) {
  if (status === "terkirim") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        {label || "Terkirim"}
      </span>
    );
  }
  if (status === "terkoding") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-xs font-semibold text-sky-800">
        <FileCheck2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        {label || "Terkoding"}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
      <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      {label || "Belum Terkoding"}
    </span>
  );
}

function formatSumberImport(sumber: string): string {
  if (sumber === "simgos+vclaim") return "SIMGOS + V-Claim";
  if (sumber === "simgos") return "SIMGOS Kunjungan";
  if (sumber === "vclaim") return "V-Claim";
  return "Manual / Lainnya";
}

function formatPercent(count: number, total: number): string {
  if (!total) return "0%";
  return `${Math.round((count / total) * 100)}%`;
}

export default function VclaimVisitsPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [jenisPelayanan, setJenisPelayanan] = useState("all");
  const [selectedPoli, setSelectedPoli] = useState("");
  const [statusMonitoring, setStatusMonitoring] = useState<MonitoringStatus>("all");
  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");
  const [selected, setSelected] = useState<VclaimVisit | null>(null);

  const hasActiveFilter = Boolean(
    appliedSearch ||
      tanggalAwal ||
      tanggalAkhir ||
      jenisPelayanan !== "all" ||
      Boolean(selectedPoli) ||
      statusMonitoring !== "all"
  );

  const { data, isLoading, isFetching, isError, error, refetch } =
    useQuery<VclaimVisitsResponse>({
      queryKey: [
        "vclaim-visits",
        tanggalAwal,
        tanggalAkhir,
        jenisPelayanan,
        selectedPoli,
        statusMonitoring,
        appliedSearch,
      ],
      enabled: isAdmin,
      placeholderData: keepPreviousData,
      queryFn: () => {
        const qs = new URLSearchParams();
        if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
        if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
        if (jenisPelayanan !== "all") qs.set("jenis_pelayanan", jenisPelayanan);
        if (selectedPoli) qs.set("poli", selectedPoli);
        if (statusMonitoring !== "all") qs.set("status_monitoring", statusMonitoring);
        if (appliedSearch) qs.set("search", appliedSearch);
        qs.set("limit", "5000");
        return apiFetch<VclaimVisitsResponse>(`/vclaim/visits?${qs.toString()}`);
      },
    });

  const summary: VclaimVisitsSummary = data?.summary ?? {
    total: 0,
    terkirim: 0,
    terkoding: 0,
    belum_terkoding: 0,
  };

  function handleSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    setAppliedSearch(searchInput.trim());
  }

  function handleResetFilters() {
    setTanggalAwal("");
    setTanggalAkhir("");
    setJenisPelayanan("all");
    setSelectedPoli("");
    setStatusMonitoring("all");
    setSearchInput("");
    setAppliedSearch("");
  }

  function handleToggleStatusCard(target: MonitoringStatus) {
    setStatusMonitoring((prev) => (prev === target ? "all" : target));
  }

  const columns = useMemo<ColumnDef<VclaimVisit, unknown>[]>(
    () => [
      {
        accessorKey: "no_sep",
        header: "No. SEP",
        cell: ({ row }) => (
          <span className="font-mono text-xs font-semibold tabular-nums text-slate-900">
            {row.original.no_sep}
          </span>
        ),
      },
      {
        accessorKey: "no_kartu",
        header: "No. Kartu",
        cell: ({ row }) => (
          <span className="font-mono text-xs tabular-nums text-slate-700">
            {row.original.no_kartu || "-"}
          </span>
        ),
      },
      {
        accessorKey: "nama_pasien",
        header: "Nama",
        cell: ({ row }) => (
          <span className="font-medium text-slate-900">
            {row.original.nama_pasien || "-"}
          </span>
        ),
      },
      {
        accessorKey: "jenis_pelayanan",
        header: "Layanan",
        cell: ({ row }) => {
          const val = row.original.jenis_pelayanan || "-";
          const isRj = val === "RJ" || val.toLowerCase().includes("jalan");
          const isRi = val === "RI" || val.toLowerCase().includes("inap");
          const badgeClass = isRj
            ? "bg-sky-50 text-sky-800 border-sky-200"
            : isRi
            ? "bg-bpjs-50 text-bpjs-800 border-bpjs-200"
            : "bg-slate-100 text-slate-700 border-slate-300";
          return (
            <span
              className={`inline-flex whitespace-nowrap rounded-md border px-2 py-0.5 text-xs font-semibold ${badgeClass}`}
            >
              {val}
            </span>
          );
        },
      },
      {
        accessorKey: "tgl_sep",
        header: "Tgl. SEP",
        cell: ({ row }) => (
          <span className="font-mono text-xs tabular-nums text-slate-700">
            {row.original.tgl_sep || "-"}
          </span>
        ),
      },
      {
        accessorKey: "poli_tujuan",
        header: "Poli",
        cell: ({ row }) => (
          <span
            title={row.original.poli_tujuan || "-"}
            className="block max-w-[200px] truncate text-sm text-slate-700"
          >
            {row.original.poli_tujuan || "-"}
          </span>
        ),
      },
      {
        accessorKey: "status_monitoring_label",
        header: "Status",
        cell: ({ row }) => (
          <MonitoringStatusBadge
            status={row.original.status_monitoring}
            label={row.original.status_monitoring_label}
          />
        ),
      },
      {
        id: "actions",
        header: "Detail",
        enableSorting: false,
        cell: ({ row }) => (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setSelected(row.original);
            }}
            aria-label={`Lihat detail kunjungan ${row.original.no_sep}`}
            className="inline-flex min-h-[36px] cursor-pointer items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600"
          >
            <Eye className="h-3.5 w-3.5" aria-hidden="true" />
            Detail
          </button>
        ),
      },
    ],
    []
  );

  if (!isAdmin) {
    return (
      <Card className="p-8 text-center">
        <h1 className="text-lg font-bold text-slate-900">Akses Khusus Admin</h1>
        <p className="mt-1 text-sm text-slate-600">
          Menu Data Kunjungan V-Claim tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  const displayedCount = data?.items.length ?? 0;
  const filteredTotal = data?.total ?? 0;
  const availablePolis = data?.available_polis ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
            Data Kunjungan V-Claim
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Pantau status pasien dari kunjungan SIMGOS: Terkirim, Terkoding, atau Belum
            Terkoding. Menampilkan{" "}
            <strong className="tabular-nums text-slate-900">
              {displayedCount.toLocaleString("id-ID")}
            </strong>{" "}
            dari{" "}
            <strong className="tabular-nums text-slate-900">
              {filteredTotal.toLocaleString("id-ID")}
            </strong>{" "}
            kunjungan.
          </p>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          disabled={isFetching}
          className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 self-start rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-0"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
          {isFetching ? "Memuat..." : "Refresh"}
        </button>
      </div>

      {/* Monitoring summary cards: clickable to filter by status */}
      <div
        role="group"
        aria-label="Ringkasan status monitoring kunjungan"
        className="grid grid-cols-2 gap-3 lg:grid-cols-4"
      >
        <button
          type="button"
          onClick={() => setStatusMonitoring("all")}
          aria-pressed={statusMonitoring === "all"}
          className={`flex min-h-[44px] cursor-pointer items-start justify-between rounded-xl border p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 ${
            statusMonitoring === "all"
              ? "border-bpjs-600 bg-bpjs-50/40 ring-1 ring-bpjs-600"
              : "border-slate-200 bg-white hover:bg-slate-50"
          }`}
        >
          <div>
            <div className="text-xs font-semibold text-slate-600">Total Kunjungan</div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900">
              {summary.total.toLocaleString("id-ID")}
            </div>
            <div className="mt-1 text-xs text-slate-600">Semua status</div>
          </div>
          <div className="rounded-lg bg-slate-100 p-2 text-slate-700">
            <Users className="h-4 w-4" aria-hidden="true" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => handleToggleStatusCard("terkirim")}
          aria-pressed={statusMonitoring === "terkirim"}
          className={`flex min-h-[44px] cursor-pointer items-start justify-between rounded-xl border p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 ${
            statusMonitoring === "terkirim"
              ? "border-emerald-700 bg-emerald-50/70 ring-1 ring-emerald-700"
              : "border-slate-200 bg-white hover:bg-emerald-50/30"
          }`}
        >
          <div>
            <div className="text-xs font-semibold text-emerald-800">Terkirim</div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900">
              {summary.terkirim.toLocaleString("id-ID")}
            </div>
            <div className="mt-1 text-xs text-slate-600">
              {formatPercent(summary.terkirim, summary.total)} dari total
            </div>
          </div>
          <div className="rounded-lg bg-emerald-50 p-2 text-emerald-800">
            <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => handleToggleStatusCard("terkoding")}
          aria-pressed={statusMonitoring === "terkoding"}
          className={`flex min-h-[44px] cursor-pointer items-start justify-between rounded-xl border p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 ${
            statusMonitoring === "terkoding"
              ? "border-sky-700 bg-sky-50/70 ring-1 ring-sky-700"
              : "border-slate-200 bg-white hover:bg-sky-50/30"
          }`}
        >
          <div>
            <div className="text-xs font-semibold text-sky-800">Terkoding</div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900">
              {summary.terkoding.toLocaleString("id-ID")}
            </div>
            <div className="mt-1 text-xs text-slate-600">
              {formatPercent(summary.terkoding, summary.total)} dari total
            </div>
          </div>
          <div className="rounded-lg bg-sky-50 p-2 text-sky-800">
            <FileCheck2 className="h-4 w-4" aria-hidden="true" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => handleToggleStatusCard("belum_terkoding")}
          aria-pressed={statusMonitoring === "belum_terkoding"}
          className={`flex min-h-[44px] cursor-pointer items-start justify-between rounded-xl border p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 ${
            statusMonitoring === "belum_terkoding"
              ? "border-amber-700 bg-amber-50/70 ring-1 ring-amber-700"
              : "border-slate-200 bg-white hover:bg-amber-50/30"
          }`}
        >
          <div>
            <div className="text-xs font-semibold text-amber-800">Belum Terkoding</div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900">
              {summary.belum_terkoding.toLocaleString("id-ID")}
            </div>
            <div className="mt-1 text-xs text-slate-600">
              {formatPercent(summary.belum_terkoding, summary.total)} dari total
            </div>
          </div>
          <div className="rounded-lg bg-amber-50 p-2 text-amber-800">
            <Clock className="h-4 w-4" aria-hidden="true" />
          </div>
        </button>
      </div>

      <Card className="p-3.5 sm:p-4">
        <form
          onSubmit={handleSearchSubmit}
          className="flex flex-wrap items-center gap-3"
        >
          <div className="relative min-w-[220px] flex-1">
            <label htmlFor="vclaim-search-input" className="sr-only">
              Cari kunjungan V-Claim
            </label>
            <Search
              className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-600 sm:top-2.5"
              aria-hidden="true"
            />
            <input
              id="vclaim-search-input"
              type="text"
              placeholder="Cari No. SEP, No. Kartu, nama pasien, atau poli..."
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              className="min-h-[44px] w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
            />
          </div>
          <button
            type="submit"
            className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
          >
            <Search className="h-4 w-4" aria-hidden="true" />
            Cari
          </button>
          <div className="flex items-center gap-2">
            <label htmlFor="visits-date-range" className="text-xs font-medium text-slate-700">
              Periode:
            </label>
            <DateRangePicker
              triggerId="visits-date-range"
              startDate={tanggalAwal}
              endDate={tanggalAkhir}
              onChange={(s, e) => {
                setTanggalAwal(s);
                setTanggalAkhir(e);
              }}
            />
          </div>
          <div>
            <label htmlFor="visits-jenis-pelayanan" className="sr-only">
              Filter jenis layanan
            </label>
            <select
              id="visits-jenis-pelayanan"
              value={jenisPelayanan}
              onChange={(e) => setJenisPelayanan(e.target.value)}
              className="min-h-[44px] cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
            >
              <option value="all">Semua Layanan</option>
              <option value="RJ">Rawat Jalan (RJ)</option>
              <option value="RI">Rawat Inap (RI)</option>
            </select>
          </div>
          <div className="flex items-center gap-1.5">
            <label htmlFor="visits-poli-filter" className="sr-only">
              Filter Poliklinik
            </label>
            <Filter className="h-3.5 w-3.5 shrink-0 text-slate-500" aria-hidden="true" />
            <select
              id="visits-poli-filter"
              value={selectedPoli}
              onChange={(e) => setSelectedPoli(e.target.value)}
              className="min-h-[44px] min-w-[160px] max-w-[240px] cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
            >
              <option value="">
                Semua Poli{availablePolis.length > 0 ? ` (${availablePolis.length})` : ""}
              </option>
              {availablePolis.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="visits-status-monitoring" className="sr-only">
              Filter status monitoring
            </label>
            <select
              id="visits-status-monitoring"
              value={statusMonitoring}
              onChange={(e) => setStatusMonitoring(e.target.value as MonitoringStatus)}
              className="min-h-[44px] cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
            >
              <option value="all">Semua Status</option>
              <option value="terkirim">Terkirim</option>
              <option value="terkoding">Terkoding</option>
              <option value="belum_terkoding">Belum Terkoding</option>
            </select>
          </div>
          {(hasActiveFilter || searchInput) && (
            <button
              type="button"
              onClick={handleResetFilters}
              className="min-h-[44px] cursor-pointer rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
            >
              Reset Filter
            </button>
          )}
        </form>
      </Card>

      {isLoading ? (
        <Card className="p-8 text-center text-sm text-slate-600">
          Memuat data kunjungan V-Claim...
        </Card>
      ) : isError ? (
        <QueryErrorState
          title="Gagal memuat data kunjungan V-Claim"
          error={error}
          onRetry={() => refetch()}
        />
      ) : (
        <div className="space-y-2">
          {filteredTotal > displayedCount && (
            <div className="rounded-lg border border-bpjs-100 bg-bpjs-50 px-3.5 py-2 text-xs text-bpjs-900">
              Menampilkan {displayedCount.toLocaleString("id-ID")} baris pertama dari{" "}
              {filteredTotal.toLocaleString("id-ID")} kunjungan. Gunakan filter tanggal,
              status, atau pencarian untuk menyaring data lebih spesifik.
            </div>
          )}
          <VirtualizedDataTable
            data={data?.items || []}
            columns={columns}
            emptyMessage="Tidak ada data kunjungan V-Claim yang sesuai dengan filter."
            onRowClick={(row) => setSelected(row)}
          />
        </div>
      )}

      <AccessibleOverlay
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        variant="drawer"
        title={selected ? `Detail Kunjungan ${selected.no_sep}` : ""}
        subtitle={
          selected
            ? `${selected.nama_pasien || "-"} • Kartu ${selected.no_kartu || "-"}`
            : undefined
        }
      >
        {selected && (
          <dl className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs font-medium text-slate-600">Status Monitoring</dt>
              <dd className="mt-1 flex flex-wrap items-center gap-2">
                <MonitoringStatusBadge
                  status={selected.status_monitoring}
                  label={selected.status_monitoring_label}
                />
                <span className="text-xs text-slate-600">
                  ({selected.status_monitoring_sumber})
                </span>
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Sumber Import</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {formatSumberImport(selected.sumber_import)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">No. SEP</dt>
              <dd className="font-mono font-semibold tabular-nums text-slate-900">
                {selected.no_sep}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">No. Kartu BPJS</dt>
              <dd className="font-mono font-semibold tabular-nums text-slate-900">
                {selected.no_kartu || "-"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Nama</dt>
              <dd className="font-medium text-slate-900">{selected.nama_pasien || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">No. RM</dt>
              <dd className="font-mono tabular-nums text-slate-900">{selected.no_rm || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Layanan</dt>
              <dd className="font-medium text-slate-900">
                {selected.jenis_pelayanan || "-"}
                {selected.kelas_rawat ? ` (Kelas ${selected.kelas_rawat})` : ""}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Poli</dt>
              <dd className="text-slate-900">{selected.poli_tujuan || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Tgl. SEP / Pulang</dt>
              <dd className="font-mono tabular-nums text-slate-900">
                {selected.tgl_sep || "-"} s/d {selected.tgl_pulang || "-"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">DPJP</dt>
              <dd className="text-slate-900">{selected.dpjp || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Diagnosa Awal</dt>
              <dd className="font-mono font-bold text-bpjs-700">
                {selected.diagnosa_awal || "-"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Status Grouping (File)</dt>
              <dd className="font-medium text-slate-900">{selected.status_klaim || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Biaya Diajukan / Tarif RS</dt>
              <dd className="font-bold tabular-nums text-slate-900">
                {formatRupiah(selected.biaya_diajukan)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Biaya Disetujui / INA-CBG</dt>
              <dd className="font-bold tabular-nums text-emerald-800">
                {formatRupiah(selected.biaya_disetujui)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Faskes Perujuk</dt>
              <dd className="text-slate-900">{selected.faskes_perujuk || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">PCare (Faskes / Diagnosa)</dt>
              <dd className="font-mono text-xs text-slate-900">
                {selected.pcare_kode_faskes || "-"} / {selected.pcare_diagnosa || "-"}
              </dd>
            </div>
          </dl>
        )}
      </AccessibleOverlay>
    </div>
  );
}
