"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ColumnDef } from "@tanstack/react-table";
import { Search } from "lucide-react";
import { apiFetch, formatRupiah } from "@/lib/api";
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
  const [search, setSearch] = useState("");
  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");

  const { data, isLoading } = useQuery<{ total: number; items: VclaimVisit[] }>({
    queryKey: ["vclaim-visits", tanggalAwal, tanggalAkhir, search],
    enabled: isAdmin,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (search.trim()) qs.set("search", search.trim());
      qs.set("limit", "2000");
      return apiFetch<{ total: number; items: VclaimVisit[] }>(
        `/vclaim/visits?${qs.toString()}`
      );
    },
  });

  const columns = useMemo<ColumnDef<VclaimVisit, unknown>[]>(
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
              {row.original.tgl_sep} s/d {row.original.tgl_pulang || "-"}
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
              {row.original.nama_pasien}
            </div>
            <div className="text-xs text-slate-500">
              Kartu: {row.original.no_kartu || "-"}
            </div>
          </div>
        ),
      },
      {
        accessorKey: "poli_tujuan",
        header: "Poli / Pelayanan",
        cell: ({ row }) => (
          <div className="text-xs">
            <div className="font-medium text-slate-800">
              {row.original.poli_tujuan || "-"}
            </div>
            <div className="text-slate-500">
              {row.original.jenis_pelayanan} (Kls {row.original.kelas_rawat})
            </div>
          </div>
        ),
      },
      {
        accessorKey: "diagnosa_awal",
        header: "Diagnosa SEP & PCare",
        cell: ({ row }) => (
          <div className="text-xs">
            <div>
              SEP:{" "}
              <span className="font-mono font-bold text-bpjs-700">
                {row.original.diagnosa_awal || "-"}
              </span>
            </div>
            <div className="text-slate-500">
              PCare:{" "}
              <span className="font-mono">
                {row.original.pcare_diagnosa || "-"}
              </span>
            </div>
          </div>
        ),
      },
      {
        accessorKey: "faskes_perujuk",
        header: "Perujuk & DPJP",
        cell: ({ row }) => (
          <div className="text-xs">
            <div className="text-slate-800">
              {row.original.faskes_perujuk || "-"}
            </div>
            <div className="text-slate-500">{row.original.dpjp || "-"}</div>
          </div>
        ),
      },
      {
        accessorKey: "biaya_diajukan",
        header: "Biaya / Status",
        cell: ({ row }) => (
          <div className="text-xs">
            <div className="font-semibold text-slate-900">
              {formatRupiah(row.original.biaya_diajukan)}
            </div>
            <div className="text-slate-500">{row.original.status_klaim}</div>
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
          Menu Data Kunjungan V-Claim tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">
          Data Kunjungan V-Claim
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Menampilkan {data?.total ?? 0} data kunjungan V-Claim hasil impor Excel.
        </p>
      </div>

      <Card className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            placeholder="Cari No. SEP, peserta, diagnosa, atau poli..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-bpjs-500 focus:outline-none"
          />
        </div>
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
        {(tanggalAwal || tanggalAkhir || search) && (
          <button
            type="button"
            onClick={() => {
              setTanggalAwal("");
              setTanggalAkhir("");
              setSearch("");
            }}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100"
          >
            Reset Filter
          </button>
        )}
      </Card>

      {isLoading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Memuat data kunjungan V-Claim...
        </div>
      ) : (
        <VirtualizedDataTable data={data?.items || []} columns={columns} />
      )}
    </div>
  );
}
