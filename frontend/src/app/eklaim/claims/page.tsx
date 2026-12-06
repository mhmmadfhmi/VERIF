"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ColumnDef } from "@tanstack/react-table";
import { RefreshCw, Search, X } from "lucide-react";
import { apiFetch, formatRupiah } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { VirtualizedDataTable } from "@/components/VirtualizedDataTable";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { Card } from "@/components/ui/Primitives";

interface EklaimClaim {
  id: number;
  periode: string;
  no_sep: string;
  no_kartu: string;
  no_rm: string;
  nama_pasien: string;
  jenis_kelamin: string;
  tgl_masuk: string;
  tgl_pulang: string;
  los_hari: number;
  jenis_rawat: string;
  kelas_rawat: string;
  cara_pulang: string;
  dpjp: string;
  icd10_utama: string;
  icd10_sekunder: string[];
  icd9_prosedur: string[];
  kode_inacbg: string;
  deskripsi_inacbg: string;
  severity_level: string;
  tarif_inacbg: number;
  tarif_rs: number;
  is_valid: boolean;
  parse_errors: string[];
  kode_rs?: string;
  kelas_rs?: string;
  kode_tarif?: string;
  diaglist_raw?: string;
  proclist_raw?: string;
  coder_id?: string;
  versi_inacbg?: string;
  prosedur_non_bedah?: number;
  prosedur_bedah?: number;
  konsultasi?: number;
  keperawatan?: number;
  radiologi?: number;
  laboratorium?: number;
  kamar_akomodasi?: number;
  obat?: number;
  bmhp?: number;
}

export default function EklaimClaimsPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [jenisRawat, setJenisRawat] = useState("all");
  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");
  const [selected, setSelected] = useState<EklaimClaim | null>(null);

  const hasActiveFilter = Boolean(
    appliedSearch || tanggalAwal || tanggalAkhir || jenisRawat !== "all"
  );

  const { data, isLoading, isFetching, refetch } = useQuery<{
    total: number;
    items: EklaimClaim[];
  }>({
    queryKey: ["eklaim-claims", tanggalAwal, tanggalAkhir, jenisRawat, appliedSearch],
    enabled: isAdmin && hasActiveFilter,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (jenisRawat !== "all") qs.set("jenis_rawat", jenisRawat);
      if (appliedSearch) qs.set("search", appliedSearch);
      qs.set("limit", "2000");
      return apiFetch<{ total: number; items: EklaimClaim[] }>(
        `/eklaim/claims?${qs.toString()}`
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
    setJenisRawat("all");
    setSearchInput("");
    setAppliedSearch("");
  }

  const columns = useMemo<ColumnDef<EklaimClaim, unknown>[]>(
    () => [
      {
        accessorKey: "no_sep",
        header: "No. SEP",
        cell: ({ row }) => (
          <div>
            <div className="font-mono text-xs font-semibold text-slate-900">
              {row.original.no_sep}
            </div>
            <div className="text-[11px] text-slate-500">
              RM: {row.original.no_rm || "-"}
            </div>
          </div>
        ),
      },
      {
        accessorKey: "nama_pasien",
        header: "Pasien",
        cell: ({ row }) => (
          <div>
            <div className="font-medium text-slate-900">
              {row.original.nama_pasien}
            </div>
            <div className="text-xs text-slate-500">
              {row.original.jenis_kelamin} • {row.original.no_kartu || "-"}
            </div>
          </div>
        ),
      },
      {
        accessorKey: "jenis_rawat",
        header: "Rawat / LOS",
        cell: ({ row }) => (
          <div className="text-xs">
            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-semibold text-slate-700">
              {row.original.jenis_rawat} Kls {row.original.kelas_rawat}
            </span>
            <div className="mt-1 text-slate-500">
              {row.original.los_hari} hari ({row.original.tgl_masuk})
            </div>
          </div>
        ),
      },
      {
        accessorKey: "icd10_utama",
        header: "ICD-10 & Prosedur",
        cell: ({ row }) => (
          <div className="text-xs">
            <span className="font-mono font-bold text-bpjs-700">
              {row.original.icd10_utama || "-"}
            </span>
            {row.original.icd10_sekunder.length > 0 && (
              <span className="ml-1 text-slate-500">
                + {row.original.icd10_sekunder.join(", ")}
              </span>
            )}
            {row.original.icd9_prosedur.length > 0 && (
              <div className="mt-0.5 font-mono text-[11px] text-indigo-700">
                Proc: {row.original.icd9_prosedur.join(", ")}
              </div>
            )}
          </div>
        ),
      },
      {
        accessorKey: "kode_inacbg",
        header: "INA-CBG",
        cell: ({ row }) => (
          <div className="text-xs">
            <div className="font-mono font-semibold text-slate-900">
              {row.original.kode_inacbg || "-"}
            </div>
            <div className="max-w-[180px] truncate text-slate-500">
              {row.original.deskripsi_inacbg}
            </div>
          </div>
        ),
      },
      {
        accessorKey: "tarif_inacbg",
        header: "Tarif INA-CBG / RS",
        cell: ({ row }) => (
          <div className="text-xs">
            <div className="font-semibold text-slate-900">
              {formatRupiah(row.original.tarif_inacbg)}
            </div>
            <div className="text-slate-500">
              RS: {formatRupiah(row.original.tarif_rs)}
            </div>
          </div>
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
          Menu Data Klaim E-Klaim tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Data Klaim E-Klaim</h1>
          <p className="mt-1 text-sm text-slate-500">
            {hasActiveFilter
              ? `Menampilkan ${data?.total ?? 0} klaim hasil pencarian (klik baris untuk detail).`
              : "Lakukan pencarian atau pilih filter untuk memuat data klaim E-Klaim."}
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
              placeholder="Cari No. SEP, nama pasien, No. RM, ICD-10, atau INA-CBG..."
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
            value={jenisRawat}
            onChange={(e) => setJenisRawat(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          >
            <option value="all">Semua Jenis Rawat</option>
            <option value="RI">Rawat Inap (RI)</option>
            <option value="RJ">Rawat Jalan (RJ)</option>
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
            Cari Data Klaim E-Klaim
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-sm text-slate-500">
            Data klaim dimuat saat Anda melakukan pencarian agar halaman tetap
            ringan. Masukkan No. SEP, nama pasien, No. RM, ICD-10, INA-CBG lalu
            klik <strong>Cari</strong>, atau pilih filter tanggal/jenis rawat.
          </p>
        </Card>
      ) : isLoading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Memuat data klaim E-Klaim...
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
                  Detail Klaim {selected.no_sep}
                </h2>
                <p className="text-xs text-slate-500">
                  {selected.nama_pasien} • RM {selected.no_rm}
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
                <dt className="text-xs text-slate-500">No. Kartu BPJS</dt>
                <dd className="font-mono font-semibold">{selected.no_kartu || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">DPJP</dt>
                <dd className="font-medium">{selected.dpjp || "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Tanggal Masuk / Pulang</dt>
                <dd>
                  {selected.tgl_masuk} s/d {selected.tgl_pulang} ({selected.los_hari} hr)
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Cara Pulang</dt>
                <dd>{selected.cara_pulang}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Diagnosis Utama</dt>
                <dd className="font-mono font-bold text-bpjs-700">{selected.icd10_utama}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Diagnosis Sekunder</dt>
                <dd className="font-mono">
                  {selected.icd10_sekunder.join(", ") || "-"}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Prosedur ICD-9-CM</dt>
                <dd className="font-mono">
                  {selected.icd9_prosedur.join(", ") || "-"}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">INA-CBG &amp; Severity</dt>
                <dd className="font-mono font-semibold">
                  {selected.kode_inacbg} (Level {selected.severity_level})
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Tarif INA-CBG</dt>
                <dd className="font-bold text-emerald-700">
                  {formatRupiah(selected.tarif_inacbg)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Tarif Rumah Sakit</dt>
                <dd className="font-bold text-slate-900">
                  {formatRupiah(selected.tarif_rs)}
                </dd>
              </div>
            </dl>
          </div>
        </div>
      )}
    </div>
  );
}
