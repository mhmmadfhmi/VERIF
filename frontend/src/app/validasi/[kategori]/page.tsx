"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, Lightbulb, Search } from "lucide-react";
import { API_BASE_URL, CATEGORY_META, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card, SeverityBadge, StatusBadge } from "@/components/ui/Primitives";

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
}

export default function ValidasiKategoriPage() {
  const params = useParams<{ kategori: string }>();
  const kategori = params?.kategori || "kaidah-koding";
  const meta = CATEGORY_META[kategori];
  const { user, periode } = useAuth();
  const queryClient = useQueryClient();

  const [severity, setSeverity] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [exporting, setExporting] = useState(false);
  const canEdit = user?.role === "admin";

  async function handleExportExcel() {
    setExporting(true);
    try {
      const qs = new URLSearchParams();
      if (periode) qs.set("periode", periode);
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
      if (!res.ok) return;
      const blob = await res.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `validasi_${kategori}_${periode || "semua"}.xlsx`;
      a.click();
    } finally {
      setExporting(false);
    }
  }

  const { data, isLoading } = useQuery<{
    kategori: string;
    label: string;
    total: number;
    items: ValidationFinding[];
  }>({
    queryKey: ["validations", kategori, periode, severity, statusFilter, search],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (periode) qs.set("periode", periode);
      if (severity !== "all") qs.set("severity", severity);
      if (statusFilter !== "all") qs.set("status_tindak_lanjut", statusFilter);
      if (search.trim()) qs.set("search", search.trim());
      return apiFetch(`/validations/${kategori}?${qs.toString()}`);
    },
  });

  const statusMutation = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) =>
      apiFetch(`/validations/results/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status_tindak_lanjut: status }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["validations", kategori] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    },
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold text-slate-900">
              {meta?.label || data?.label || kategori}
            </h1>
            <span className="rounded-full bg-slate-200 px-2.5 py-0.5 text-xs font-bold text-slate-700">
              {data?.total ?? 0} temuan
            </span>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            {meta?.shortDesc || "Daftar temuan validasi klaim BPJS."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={handleExportExcel}
            disabled={exporting}
            className="inline-flex items-center gap-2 rounded-lg border border-emerald-600 bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50"
          >
            <Download className="h-4 w-4" />
            {exporting ? "Mengekspor..." : "Export Excel"}
          </button>
          <Link
            href="/validasi/aturan"
            className="text-xs font-semibold text-bpjs-700 hover:underline"
          >
            Kelola Aturan Validasi →
          </Link>
        </div>
      </div>

      {/* Category tabs */}
      <div className="flex flex-wrap gap-2">
        {Object.entries(CATEGORY_META).map(([slug, info]) => (
          <Link
            key={slug}
            href={`/validasi/${slug}`}
            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
              slug === kategori
                ? "border-bpjs-600 bg-bpjs-600 text-white"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            {info.label}
          </Link>
        ))}
      </div>

      {/* Filters */}
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            placeholder="Cari No. SEP, pasien, kode aturan, atau penjelasan..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-bpjs-500 focus:outline-none"
          />
        </div>
        <select
          value={severity}
          onChange={(e) => setSeverity(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="all">Semua Keparahan</option>
          <option value="kritis">Kritis</option>
          <option value="tinggi">Tinggi</option>
          <option value="sedang">Sedang</option>
          <option value="rendah">Rendah</option>
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="all">Semua Status</option>
          <option value="baru">Baru</option>
          <option value="ditinjau">Ditinjau</option>
          <option value="diperbaiki">Diperbaiki</option>
          <option value="diabaikan">Diabaikan</option>
        </select>
      </Card>

      {/* Findings List */}
      {isLoading ? (
        <Card className="p-8 text-center text-sm text-slate-500">
          Memuat temuan validasi...
        </Card>
      ) : (data?.items || []).length === 0 ? (
        <Card className="p-10 text-center">
          <CheckCircle2 className="mx-auto h-10 w-10 text-emerald-500" />
          <p className="mt-3 text-sm font-semibold text-slate-800">
            Tidak ada temuan pada kategori ini
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Seluruh klaim pada filter saat ini bersih untuk kategori {meta?.label}.
          </p>
        </Card>
      ) : (
        <div className="space-y-3">
          {data?.items.map((item) => (
            <Card key={item.id} className="p-5">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <SeverityBadge severity={item.tingkat_keparahan} />
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-semibold text-slate-700">
                      {item.kode_aturan}
                    </span>
                    <span className="font-mono text-xs font-semibold text-bpjs-700">
                      SEP: {item.no_sep || "-"}
                    </span>
                    <span className="text-xs text-slate-500">
                      • {item.nama_pasien || "Tanpa Nama"} ({item.no_rm || "-"})
                    </span>
                    <StatusBadge status={item.status_tindak_lanjut} />
                  </div>

                  <h3 className="text-base font-bold text-slate-900">
                    {item.judul}
                  </h3>
                  <p className="text-sm text-slate-700">{item.pesan}</p>

                  <div className="flex items-start gap-2 rounded-lg bg-bpjs-50/70 px-3 py-2 text-xs text-bpjs-900">
                    <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-bpjs-700" />
                    <div>
                      <span className="font-semibold">Saran Perbaikan: </span>
                      {item.saran_perbaikan}
                    </div>
                  </div>
                </div>

                {canEdit && (
                  <div className="flex shrink-0 flex-wrap gap-1.5 lg:flex-col">
                    <button
                      type="button"
                      onClick={() =>
                        statusMutation.mutate({ id: item.id, status: "ditinjau" })
                      }
                      className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-1.5 text-xs font-semibold text-sky-700 hover:bg-sky-100"
                    >
                      Tandai Ditinjau
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        statusMutation.mutate({
                          id: item.id,
                          status: "diperbaiki",
                        })
                      }
                      className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-700 hover:bg-emerald-100"
                    >
                      Sudah Diperbaiki
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        statusMutation.mutate({
                          id: item.id,
                          status: "diabaikan",
                        })
                      }
                      className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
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
