"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
} from "recharts";
import {
  AlertTriangle,
  ArrowRight,
  Building2,
  CheckCircle2,
  ClipboardCheck,
  Download,
  FileCheck2,
  FileSpreadsheet,
  Play,
  RefreshCw,
  Sparkles,
  UploadCloud,
  Wallet,
} from "lucide-react";
import { API_BASE_URL, CATEGORY_META, apiFetch, formatRupiah, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card } from "@/components/ui/Primitives";

interface SummaryResponse {
  total_klaim: number;
  total_kunjungan: number;
  total_temuan: number;
  klaim_bermasalah: number;
  klaim_bersih: number;
  total_tarif_inacbg: number;
  total_tarif_rs: number;
  tarif_rs_bermasalah: number;
  tarif_rs_bersih: number;
  selisih_tarif: number;
  by_category: Array<{
    kategori: string;
    label: string;
    total_temuan: number;
    klaim_terdampak: number;
    kritis: number;
    tinggi: number;
    sedang: number;
    rendah: number;
  }>;
  by_severity: {
    kritis: number;
    tinggi: number;
    sedang: number;
    rendah: number;
  };
  medical_record_summary: {
    total: number;
    lengkap: number;
    tidak_lengkap: number;
    tidak_terbaca: number;
  };
  document_match_summary: {
    total: number;
    sesuai: number;
    tidak_sesuai: number;
    parsial: number;
  };
}

const SEVERITY_COLORS = ["#e11d48", "#ea580c", "#d97706", "#64748b"];

export default function DashboardPage() {
  const { user, periode } = useAuth();
  const queryClient = useQueryClient();
  const [bannerMsg, setBannerMsg] = useState("");

  const canEdit = user?.role === "admin";

  const { data: summary, isLoading } = useQuery<SummaryResponse>({
    queryKey: ["validation-summary", periode],
    queryFn: () =>
      apiFetch<SummaryResponse>(
        `/validations/summary${periode ? `?periode=${encodeURIComponent(periode)}` : ""}`
      ),
  });

  const runMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ total_findings: number; claims_checked: number }>(
        "/validations/run",
        {
          method: "POST",
          body: JSON.stringify({ periode: periode || null }),
        }
      ),
    onSuccess: (res) => {
      setBannerMsg(
        `Validasi selesai: ${res.total_findings} temuan terdeteksi dari ${res.claims_checked} klaim.`
      );
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    },
  });

  const sampleMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ claims: number; validation: { total_findings: number } }>(
        `/demo/load-sample?periode=${encodeURIComponent(periode || "2026-12")}`,
        { method: "POST" }
      ),
    onSuccess: (res) => {
      setBannerMsg(
        `Data simulasi berhasil dimuat (${res.claims} klaim, ${res.validation.total_findings} temuan audit).`
      );
      queryClient.invalidateQueries();
    },
  });

  async function handleExport() {
    const token = getStoredToken();
    const url = `${API_BASE_URL}/reports/export${
      periode ? `?periode=${encodeURIComponent(periode)}` : ""
    }`;
    const res = await fetch(url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `laporan_audit_bpjs_${periode || "semua"}.xlsx`;
    a.click();
  }

  const severityChartData = summary
    ? [
        { name: "Kritis", value: summary.by_severity.kritis },
        { name: "Tinggi", value: summary.by_severity.tinggi },
        { name: "Sedang", value: summary.by_severity.sedang },
        { name: "Rendah", value: summary.by_severity.rendah },
      ].filter((d) => d.value > 0)
    : [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Ringkasan Hasil Validasi Klaim
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Deteksi dini potensi pending, kesalahan koding, dan ketidaksesuaian
            berkas sebelum diajukan ke BPJS.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {canEdit && (
            <button
              type="button"
              onClick={() => runMutation.mutate()}
              disabled={runMutation.isPending}
              className="inline-flex items-center gap-2 rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-bpjs-700 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-4 w-4 ${runMutation.isPending ? "animate-spin" : ""}`}
              />
              Validasi Ulang
            </button>
          )}
          <button
            type="button"
            onClick={handleExport}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-4 w-4" />
            Ekspor Laporan
          </button>
        </div>
      </div>

      {bannerMsg && (
        <div className="flex items-center justify-between rounded-xl border border-bpjs-200 bg-bpjs-50 px-4 py-3 text-sm text-bpjs-900">
          <span>{bannerMsg}</span>
          <button
            type="button"
            onClick={() => setBannerMsg("")}
            className="text-xs font-semibold text-bpjs-700 hover:underline"
          >
            Tutup
          </button>
        </div>
      )}

      {/* Empty State / First Success Onboarding */}
      {!isLoading && summary && summary.total_klaim === 0 && (
        <Card className="border-dashed border-bpjs-300 bg-gradient-to-r from-bpjs-50 to-white p-6">
          <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
            <div className="max-w-xl">
              <div className="inline-flex items-center gap-1.5 rounded-full bg-bpjs-100 px-3 py-1 text-xs font-semibold text-bpjs-800">
                <Sparkles className="h-3.5 w-3.5" />
                Mulai Audit Pertama Anda
              </div>
              <h2 className="mt-2 text-lg font-bold text-slate-900">
                Belum ada data klaim pada periode {periode || "terpilih"}
              </h2>
              <p className="mt-1 text-sm text-slate-600">
                Unggah file TXT E-Klaim, Excel V-Claim, dan PDF Rekam Medis
                untuk langsung melihat ringkasan hasil validasi — atau muat data
                simulasi rumah sakit untuk mencoba semua fitur.
              </p>
            </div>
            <div className="flex flex-wrap gap-3">
              {canEdit && (
                <>
                  <Link
                    href="/upload"
                    className="inline-flex items-center gap-2 rounded-lg bg-bpjs-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-bpjs-700"
                  >
                    <UploadCloud className="h-4 w-4" />
                    Upload File Klaim
                  </Link>
                  <button
                    type="button"
                    onClick={() => sampleMutation.mutate()}
                    disabled={sampleMutation.isPending}
                    className="inline-flex items-center gap-2 rounded-lg border border-bpjs-600 bg-white px-4 py-2.5 text-sm font-semibold text-bpjs-700 hover:bg-bpjs-50"
                  >
                    <Play className="h-4 w-4" />
                    {sampleMutation.isPending
                      ? "Memuat Data..."
                      : "Muat Data Simulasi"}
                  </button>
                </>
              )}
            </div>
          </div>
        </Card>
      )}

      {/* KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <Card className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Total Klaim E-Klaim
            </span>
            <FileSpreadsheet className="h-4 w-4 text-slate-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-slate-900">
            {summary?.total_klaim ?? "-"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {summary?.total_kunjungan ?? 0} data kunjungan V-Claim
          </div>
        </Card>

        <Card className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-rose-600">
              Klaim Bermasalah
            </span>
            <AlertTriangle className="h-4 w-4 text-rose-500" />
          </div>
          <div className="mt-2 text-3xl font-bold text-rose-600">
            {summary?.klaim_bermasalah ?? "-"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {summary?.total_temuan ?? 0} total temuan validasi
          </div>
        </Card>

        <Card className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-emerald-700">
              Klaim Siap Kirim
            </span>
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="mt-2 text-3xl font-bold text-emerald-700">
            {summary?.klaim_bersih ?? "-"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Lolos seluruh aturan aktif
          </div>
        </Card>

        <Card className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Nilai Klaim INA-CBG
            </span>
            <Wallet className="h-4 w-4 text-slate-400" />
          </div>
          <div className="mt-2 text-xl font-bold text-slate-900">
            {formatRupiah(summary?.total_tarif_inacbg)}
          </div>
          <div
            className={`mt-1 text-xs font-medium ${
              (summary?.selisih_tarif ?? 0) >= 0
                ? "text-emerald-700"
                : "text-rose-600"
            }`}
          >
            Selisih vs RS:{" "}
            {(summary?.selisih_tarif ?? 0) > 0 ? "+" : ""}
            {formatRupiah(summary?.selisih_tarif)}
          </div>
        </Card>

        <Card className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-bpjs-700">
              Nilai Rumah Sakit
            </span>
            <Building2 className="h-4 w-4 text-bpjs-600" />
          </div>
          <div className="mt-2 text-xl font-bold text-slate-900">
            {formatRupiah(summary?.total_tarif_rs)}
          </div>
          <div className="mt-1 space-y-0.5 text-xs text-slate-500">
            <div>Siap kirim: {formatRupiah(summary?.tarif_rs_bersih)}</div>
            <div className="text-rose-600">
              Bermasalah: {formatRupiah(summary?.tarif_rs_bermasalah)}
            </div>
          </div>
        </Card>
      </div>

      {/* Category Cards (clickable for details - PRD 13.3) */}
      <div>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-bold text-slate-900">
            Klaim Bermasalah per Kategori Validasi
          </h2>
          {canEdit && summary && summary.total_klaim > 0 && (
            <button
              type="button"
              onClick={() => sampleMutation.mutate()}
              className="text-xs font-medium text-slate-500 hover:text-bpjs-700"
            >
              Reset / Muat Ulang Data Simulasi
            </button>
          )}
        </div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {(summary?.by_category || []).map((cat) => {
            const meta = CATEGORY_META[cat.kategori];
            return (
              <Link
                key={cat.kategori}
                href={`/validasi/${cat.kategori}`}
                className="group rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-bpjs-500 hover:shadow-md"
              >
                <div className="flex items-start justify-between">
                  <div>
                    <span
                      className={`inline-block rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                        meta?.badgeClass || ""
                      }`}
                    >
                      {cat.label}
                    </span>
                    <p className="mt-2 text-xs text-slate-500">
                      {meta?.shortDesc}
                    </p>
                  </div>
                  <ArrowRight className="h-4 w-4 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-bpjs-600" />
                </div>
                <div className="mt-4 flex items-baseline justify-between border-t border-slate-100 pt-3">
                  <div>
                    <span className="text-2xl font-bold text-slate-900">
                      {cat.klaim_terdampak}
                    </span>
                    <span className="ml-1.5 text-xs text-slate-500">
                      klaim ({cat.total_temuan} temuan)
                    </span>
                  </div>
                  <div className="flex gap-1.5 text-[11px] font-semibold">
                    {cat.kritis > 0 && (
                      <span className="rounded bg-rose-100 px-1.5 py-0.5 text-rose-700">
                        {cat.kritis} Kritis
                      </span>
                    )}
                    {cat.tinggi > 0 && (
                      <span className="rounded bg-orange-100 px-1.5 py-0.5 text-orange-700">
                        {cat.tinggi} Tinggi
                      </span>
                    )}
                  </div>
                </div>
              </Link>
            );
          })}
        </div>
      </div>

      {/* Charts + RM & Document Match summary */}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <h3 className="text-sm font-bold text-slate-900">
            Distribusi Temuan per Kategori
          </h3>
          <div className="mt-4 h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={summary?.by_category || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="label"
                  tick={{ fontSize: 11, fill: "#475569" }}
                />
                <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar
                  dataKey="total_temuan"
                  name="Jumlah Temuan"
                  fill="#0d9468"
                  radius={[6, 6, 0, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card className="p-5">
          <h3 className="text-sm font-bold text-slate-900">
            Tingkat Keparahan Temuan
          </h3>
          <div className="mt-2 h-52">
            {severityChartData.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={severityChartData}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={45}
                    outerRadius={75}
                    paddingAngle={3}
                  >
                    {severityChartData.map((entry, idx) => (
                      <Cell
                        key={entry.name}
                        fill={SEVERITY_COLORS[idx % SEVERITY_COLORS.length]}
                      />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-full items-center justify-center text-xs text-slate-400">
                Belum ada temuan validasi
              </div>
            )}
          </div>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="flex items-center justify-between rounded bg-rose-50 px-2 py-1 text-rose-700">
              <span>Kritis</span>
              <strong>{summary?.by_severity.kritis ?? 0}</strong>
            </div>
            <div className="flex items-center justify-between rounded bg-orange-50 px-2 py-1 text-orange-700">
              <span>Tinggi</span>
              <strong>{summary?.by_severity.tinggi ?? 0}</strong>
            </div>
            <div className="flex items-center justify-between rounded bg-amber-50 px-2 py-1 text-amber-800">
              <span>Sedang</span>
              <strong>{summary?.by_severity.sedang ?? 0}</strong>
            </div>
            <div className="flex items-center justify-between rounded bg-slate-100 px-2 py-1 text-slate-700">
              <span>Rendah</span>
              <strong>{summary?.by_severity.rendah ?? 0}</strong>
            </div>
          </div>
        </Card>
      </div>

      {/* Bottom readiness row */}
      <div className="grid gap-4 md:grid-cols-2">
        <Card className="p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <ClipboardCheck className="h-5 w-5 text-bpjs-600" />
              <h3 className="text-sm font-bold text-slate-900">
                Kelengkapan Rekam Medis
              </h3>
            </div>
            <Link
              href="/rekam-medis"
              className="text-xs font-semibold text-bpjs-700 hover:underline"
            >
              Lihat Detail →
            </Link>
          </div>
          <div className="mt-4 grid grid-cols-3 gap-3 text-center">
            <div className="rounded-lg bg-emerald-50 p-3">
              <div className="text-xl font-bold text-emerald-700">
                {summary?.medical_record_summary.lengkap ?? 0}
              </div>
              <div className="text-xs text-emerald-800">Lengkap</div>
            </div>
            <div className="rounded-lg bg-amber-50 p-3">
              <div className="text-xl font-bold text-amber-700">
                {summary?.medical_record_summary.tidak_lengkap ?? 0}
              </div>
              <div className="text-xs text-amber-800">Tidak Lengkap</div>
            </div>
            <div className="rounded-lg bg-rose-50 p-3">
              <div className="text-xl font-bold text-rose-700">
                {summary?.medical_record_summary.tidak_terbaca ?? 0}
              </div>
              <div className="text-xs text-rose-800">Tidak Terbaca</div>
            </div>
          </div>
        </Card>

        <Card className="p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <FileCheck2 className="h-5 w-5 text-bpjs-600" />
              <h3 className="text-sm font-bold text-slate-900">
                Kesesuaian Dokumen Pendukung
              </h3>
            </div>
            <Link
              href="/kesesuaian-dokumen"
              className="text-xs font-semibold text-bpjs-700 hover:underline"
            >
              Bandingkan Silang →
            </Link>
          </div>
          <div className="mt-4 grid grid-cols-3 gap-3 text-center">
            <div className="rounded-lg bg-emerald-50 p-3">
              <div className="text-xl font-bold text-emerald-700">
                {summary?.document_match_summary.sesuai ?? 0}
              </div>
              <div className="text-xs text-emerald-800">Sesuai</div>
            </div>
            <div className="rounded-lg bg-amber-50 p-3">
              <div className="text-xl font-bold text-amber-700">
                {summary?.document_match_summary.parsial ?? 0}
              </div>
              <div className="text-xs text-amber-800">Parsial</div>
            </div>
            <div className="rounded-lg bg-rose-50 p-3">
              <div className="text-xl font-bold text-rose-700">
                {summary?.document_match_summary.tidak_sesuai ?? 0}
              </div>
              <div className="text-xs text-rose-800">Tidak Sesuai</div>
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
}
