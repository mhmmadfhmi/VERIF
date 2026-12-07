"use client";

import React, { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ColumnDef } from "@tanstack/react-table";
import { Eye, RefreshCw, Search } from "lucide-react";
import { apiFetch, formatRupiah } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { VirtualizedDataTable } from "@/components/VirtualizedDataTable";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { AccessibleOverlay, Card, QueryErrorState } from "@/components/ui/Primitives";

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
}

export default function VclaimVisitsPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [jenisPelayanan, setJenisPelayanan] = useState("all");
  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");
  const [selected, setSelected] = useState<VclaimVisit | null>(null);

  const hasActiveFilter = Boolean(
    appliedSearch || tanggalAwal || tanggalAkhir || jenisPelayanan !== "all"
  );

  const { data, isLoading, isFetching, isError, error, refetch } = useQuery<{
    total: number;
    items: VclaimVisit[];
  }>({
    queryKey: ["vclaim-visits", tanggalAwal, tanggalAkhir, jenisPelayanan, appliedSearch],
    enabled: isAdmin && hasActiveFilter,
    placeholderData: keepPreviousData,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (jenisPelayanan !== "all") qs.set("jenis_pelayanan", jenisPelayanan);
      if (appliedSearch) qs.set("search", appliedSearch);
      qs.set("limit", "2000");
      return apiFetch<{ total: number; items: VclaimVisit[] }>(
        `/vclaim/visits?${qs.toString()}`
      );
    },
  });

  function handleSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    setAppliedSearch(searchInput.trim());
  }

  function handleResetFilters() {
    setTanggalAwal("");
    setTanggalAkhir("");
    setJenisPelayanan("all");
    setSearchInput("");
    setAppliedSearch("");
  }

  const columns = useMemo<ColumnDef<VclaimVisit, unknown>[]>(
    () => [
      {
        accessorKey: "no_sep",
        header: "No. SEP",
        cell: ({ row }) => (
          <div>
            <div className="font-mono text-xs font-semibold tabular-nums text-slate-900">
              {row.original.no_sep}
            </div>
            <div className="font-mono text-[11px] tabular-nums text-slate-600">
              Kartu: {row.original.no_kartu || "-"}
            </div>
          </div>
        ),
      },
      {
        accessorKey: "nama_pasien",
        header: "Peserta",
        cell: ({ row }) => (
          <div>
            <div className="font-medium text-slate-900">
              {row.original.nama_pasien || "-"}
            </div>
            <div className="font-mono text-[11px] tabular-nums text-slate-600">
              RM: {row.original.no_rm || "-"}
            </div>
          </div>
        ),
      },
      {
        accessorKey: "poli_tujuan",
        header: "Poli & Layanan",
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
            <div className="text-xs">
              <span
                className={`inline-flex rounded-md border px-2 py-0.5 font-semibold ${badgeClass}`}
              >
                {val}
              </span>
              <div className="mt-1 max-w-[160px] truncate text-slate-700">
                {row.original.poli_tujuan || "-"}
              </div>
            </div>
          );
        },
      },
      {
        accessorKey: "diagnosa_awal",
        header: "Diagnosa Awal",
        cell: ({ row }) => (
          <span className="font-mono text-xs font-bold text-bpjs-700">
            {row.original.diagnosa_awal || "-"}
          </span>
        ),
      },
      {
        accessorKey: "tgl_sep",
        header: "Tgl SEP / Pulang",
        cell: ({ row }) => (
          <div className="font-mono text-xs tabular-nums text-slate-700">
            <div>{row.original.tgl_sep || "-"}</div>
            {row.original.tgl_pulang && (
              <div className="text-[11px] text-slate-600">
                Plg: {row.original.tgl_pulang}
              </div>
            )}
          </div>
        ),
      },
      {
        accessorKey: "status_klaim",
        header: "Status",
        cell: ({ row }) => (
          <span className="text-xs font-medium text-slate-700">
            {row.original.status_klaim || "-"}
          </span>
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
            className="inline-flex min-h-[36px] items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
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

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
            Data Kunjungan V-Claim
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            {hasActiveFilter
              ? `Menampilkan ${data?.total ?? 0} data kunjungan V-Claim (klik baris atau tombol Detail).`
              : "Lakukan pencarian atau pilih filter untuk memuat data kunjungan V-Claim."}
          </p>
        </div>
        {hasActiveFilter && (
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex min-h-[44px] items-center gap-1.5 self-start rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 sm:min-h-0"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} aria-hidden="true" />
            {isFetching ? "Memuat..." : "Refresh"}
          </button>
        )}
      </div>

      <Card className="p-4">
        <form
          onSubmit={handleSearchSubmit}
          className="flex flex-wrap items-center gap-3"
        >
          <div className="relative min-w-[220px] flex-1">
            <label htmlFor="vclaim-search-input" className="sr-only">
              Cari kunjungan V-Claim
            </label>
            <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-600 sm:top-2.5" aria-hidden="true" />
            <input
              id="vclaim-search-input"
              type="text"
              placeholder="Cari No. SEP, No. Kartu, nama, diagnosa, atau poli..."
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              className="min-h-[44px] w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
            />
          </div>
          <button
            type="submit"
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 sm:min-h-0"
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
              className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 sm:min-h-0"
            >
              <option value="all">Semua Layanan</option>
              <option value="RJ">Rawat Jalan (RJ)</option>
              <option value="RI">Rawat Inap (RI)</option>
            </select>
          </div>
          {(hasActiveFilter || searchInput) && (
            <button
              type="button"
              onClick={handleResetFilters}
              className="min-h-[44px] rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 sm:min-h-0"
            >
              Reset Filter
            </button>
          )}
        </form>
      </Card>

      {!hasActiveFilter ? (
        <Card className="p-8 text-center sm:p-10">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-bpjs-50 text-bpjs-700">
            <Search className="h-6 w-6" aria-hidden="true" />
          </div>
          <h2 className="mt-3 text-base font-bold text-slate-900">
            Cari Data Kunjungan V-Claim
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-sm text-slate-600">
            Data kunjungan dimuat saat Anda melakukan pencarian agar halaman tetap
            ringan. Masukkan No. SEP, No. Kartu, nama peserta, diagnosa, atau
            poli lalu klik <strong>Cari</strong>, atau pilih filter tanggal/layanan.
          </p>
        </Card>
      ) : isLoading ? (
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
        <VirtualizedDataTable
          data={data?.items || []}
          columns={columns}
          emptyMessage="Tidak ada data kunjungan V-Claim yang sesuai dengan filter."
          onRowClick={(row) => setSelected(row)}
        />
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
              <dt className="text-xs font-medium text-slate-600">Nama Peserta</dt>
              <dd className="font-medium text-slate-900">{selected.nama_pasien || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">No. RM</dt>
              <dd className="font-mono tabular-nums text-slate-900">{selected.no_rm || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Layanan / Kelas Rawat</dt>
              <dd className="font-medium text-slate-900">
                {selected.jenis_pelayanan || "-"} (Kelas {selected.kelas_rawat || "-"})
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Poli Tujuan</dt>
              <dd className="text-slate-900">{selected.poli_tujuan || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Tgl SEP / Pulang</dt>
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
              <dt className="text-xs font-medium text-slate-600">Status Klaim</dt>
              <dd className="font-medium text-slate-900">{selected.status_klaim || "-"}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Biaya Diajukan</dt>
              <dd className="font-bold tabular-nums text-slate-900">
                {formatRupiah(selected.biaya_diajukan)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-600">Biaya Disetujui</dt>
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
