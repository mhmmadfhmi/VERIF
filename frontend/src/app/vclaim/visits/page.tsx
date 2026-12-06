"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ColumnDef } from "@tanstack/react-table";
import { RefreshCw, Search, X } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { VirtualizedDataTable } from "@/components/VirtualizedDataTable";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { Card } from "@/components/ui/Primitives";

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

  const { data, isLoading, isFetching, refetch } = useQuery<{
    total: number;
    items: VclaimVisit[];
  }>({
    queryKey: ["vclaim-visits", tanggalAwal, tanggalAkhir, jenisPelayanan, appliedSearch],
    enabled: isAdmin && hasActiveFilter,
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
          <span className="font-mono text-xs font-semibold text-slate-900">
            {row.original.no_sep}
          </span>
        ),
      },
      {
        accessorKey: "no_kartu",
        header: "No. Kartu",
        cell: ({ row }) => (
          <span className="font-mono text-xs text-slate-700">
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
            ? "bg-sky-50 text-sky-700 border-sky-200"
            : isRi
            ? "bg-indigo-50 text-indigo-700 border-indigo-200"
            : "bg-slate-100 text-slate-700 border-slate-200";
          return (
            <span
              className={`inline-flex rounded-md border px-2 py-0.5 text-xs font-semibold ${badgeClass}`}
            >
              {val}
            </span>
          );
        },
      },
      {
        accessorKey: "tgl_sep",
        header: "Tgl SEP",
        cell: ({ row }) => (
          <span className="font-mono text-xs text-slate-700">
            {row.original.tgl_sep || "-"}
          </span>
        ),
      },
    ],
    []
  );

  if (!isAdmin) {
    return (
      <Card className="p-8 text-center">
        <h1 className="text-lg font-bold text-slate-900">Akses Khusus Admin</h1>
        <p className="mt-1 text-sm text-slate-500">
          Menu Data Kunjungan V-Claim tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Data Kunjungan V-Claim
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {hasActiveFilter
              ? `Menampilkan ${data?.total ?? 0} data kunjungan V-Claim (klik baris untuk detail).`
              : "Lakukan pencarian atau pilih filter untuk memuat data kunjungan V-Claim."}
          </p>
        </div>
        {hasActiveFilter && (
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 self-start rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
            {isFetching ? "Memuat..." : "Refresh"}
          </button>
        )}
      </div>

      <Card className="p-4">
        <form
          onSubmit={handleSearchSubmit}
          className="flex flex-wrap items-center gap-3"
        >
          <div className="relative flex-1 min-w-[220px]">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              placeholder="Cari No. SEP, No. Kartu, nama, diagnosa, atau poli..."
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-bpjs-500 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700"
          >
            <Search className="h-4 w-4" />
            Cari
          </button>
          <div className="flex items-center gap-2">
            <label className="text-xs font-medium text-slate-500">Periode:</label>
            <DateRangePicker
              startDate={tanggalAwal}
              endDate={tanggalAkhir}
              onChange={(s, e) => {
                setTanggalAwal(s);
                setTanggalAkhir(e);
              }}
            />
          </div>
          <select
            value={jenisPelayanan}
            onChange={(e) => setJenisPelayanan(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          >
            <option value="all">Semua Layanan</option>
            <option value="RJ">Rawat Jalan (RJ)</option>
            <option value="RI">Rawat Inap (RI)</option>
          </select>
          {(hasActiveFilter || searchInput) && (
            <button
              type="button"
              onClick={handleResetFilters}
              className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100"
            >
              Reset Filter
            </button>
          )}
        </form>
      </Card>

      {!hasActiveFilter ? (
        <Card className="p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-bpjs-50 text-bpjs-600">
            <Search className="h-6 w-6" />
          </div>
          <h2 className="mt-3 text-base font-bold text-slate-900">
            Cari Data Kunjungan V-Claim
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-sm text-slate-500">
            Data kunjungan dimuat saat Anda melakukan pencarian agar halaman tetap
            ringan. Masukkan No. SEP, No. Kartu, nama peserta, diagnosa, atau
            poli lalu klik <strong>Cari</strong>, atau pilih filter tanggal/layanan.
          </p>
        </Card>
      ) : isLoading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Memuat data kunjungan V-Claim...
        </div>
      ) : (
        <VirtualizedDataTable
          data={data?.items || []}
          columns={columns}
          onRowClick={(row) => setSelected(row)}
        />
      )}

      {selected && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40">
          <div className="h-full w-full max-w-lg overflow-y-auto bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">
                  Detail Kunjungan {selected.no_sep}
                </h2>
                <p className="text-xs text-slate-500">
                  {selected.nama_pasien || "-"} • Kartu {selected.no_kartu || "-"}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <dl className="mt-5 grid grid-cols-2 gap-4 text-sm">
              <div>
                <dt className="text-xs text-slate-500">No. SEP</dt>
                <dd className="font-mono font-semibold">{selected.no_sep}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">No. Kartu BPJS</dt>
                <dd className="font-mono font-semibold">{selected.no_kartu || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Nama Peserta</dt>
                <dd className="font-medium">{selected.nama_pasien || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">No. RM</dt>
                <dd className="font-mono">{selected.no_rm || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Layanan</dt>
                <dd className="font-medium">{selected.jenis_pelayanan || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Tgl SEP</dt>
                <dd className="font-mono">{selected.tgl_sep || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Poli Tujuan</dt>
                <dd>{selected.poli_tujuan || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Diagnosa Awal</dt>
                <dd className="font-mono font-bold text-bpjs-700">
                  {selected.diagnosa_awal || "-"}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Tgl Pulang</dt>
                <dd className="font-mono">{selected.tgl_pulang || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Kelas Rawat</dt>
                <dd>{selected.kelas_rawat || "-"}</dd>
              </div>
            </dl>
          </div>
        </div>
      )}
    </div>
  );
}
