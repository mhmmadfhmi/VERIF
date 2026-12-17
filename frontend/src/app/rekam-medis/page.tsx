"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Eye, Search } from "lucide-react";
import { API_BASE_URL, apiFetch, formatRupiah, getStoredToken } from "@/lib/api";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { AccessibleOverlay, Card, QueryErrorState, StatusBadge } from "@/components/ui/Primitives";

interface SheetFound {
  key: string;
  label: string;
  detected_title?: string;
  present: boolean;
  required?: boolean;
  pages?: number[];
}

interface PengkajianMedisInfo {
  halaman?: number;
  poli?: string;
  tanggal_waktu?: string;
  diagnosis_a?: string;
  subyektif_s?: string;
  obyektif_o?: string;
  rencana_terapi_p?: string;
  instruksi_i?: string;
  tindakan?: string;
  dokter_pengkajian?: string;
}

interface PenunjangHasilItem {
  parameter: string;
  hasil: string;
  satuan: string;
  nilai_normal: string;
}

interface KonsultasiSheetItem {
  halaman?: number;
  judul?: string;
  nomor_konsul?: string;
  poli_asal?: string;
  poli_tujuan?: string;
  dokter_perujuk?: string;
  dokter_konsulen?: string;
  hasil_konsul?: string;
}

interface MedicalRecordCheck {
  id: number;
  upload_batch_id: number | null;
  periode: string;
  no_sep: string;
  no_rm: string;
  nama_pasien: string;
  status: string;
  anamnesis_ok: boolean;
  pemeriksaan_fisik_ok: boolean;
  diagnosis_ok: boolean;
  rencana_terapi_ok: boolean;
  komponen_kurang: string[];
  sheet_checks?: Record<string, boolean>;
  extracted_metadata?: {
    source_type?: string;
    source_filename?: string;
    dokter_pdf?: string;
    poli_pdf?: string;
    diagnosa_sep_pdf?: string;
    diagnosa_pengkajian_pdf?: string;
    diagnosa_rincian_pdf?: string;
    tindakan_pdf?: string;
    no_tagihan_pdf?: string;
    total_biaya_pdf?: number;
    rincian_items?: Array<{ unit: string; nama_item: string; total: string }>;
    rincian_items_summary?: string;
    tgl_sep_pdf?: string;
    pengkajian_medis?: PengkajianMedisInfo;
    pengkajian_medis_list?: PengkajianMedisInfo[];
    konsultasi_info?: {
      ada?: boolean;
      wajib?: boolean;
      nomor_konsul?: string;
      poli_asal?: string;
      poli_tujuan?: string;
      dokter_konsulen?: string;
      hasil_konsul?: string;
      konsultasi_list?: KonsultasiSheetItem[];
    };
    penunjang_info?: {
      ada?: boolean;
      wajib?: boolean;
      jenis?: string;
      nomor_penunjang?: string;
      ket_klinis?: string;
      dpjp_penunjang?: string;
      hasil_list?: PenunjangHasilItem[];
      ringkasan_hasil?: string;
      rincian_tagihan_penunjang?: string[];
    };
    anti_pending_notes?: string[];
    sheets_found?: SheetFound[];
  };
  confidence_score: number;
  ocr_used: boolean;
  extracted_text_preview: string;
  catatan: string;
}

const SHEET_BADGES: Array<[string, string]> = [
  ["sep", "1. SEP"],
  ["pengkajian", "2. Pengkajian"],
  ["konsultasi", "3. Konsultasi"],
  ["penunjang", "4. Penunjang"],
  ["rincian_biaya", "5. Rincian Biaya"],
];

const MAX_RM_PER_PAGE = 20;

export default function RekamMedisPage() {
  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");
  const [status, setStatus] = useState("all");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<MedicalRecordCheck | null>(null);
  const [pdfPreviewUrl, setPdfPreviewUrl] = useState<string | null>(null);
  const [previewMode, setPreviewMode] = useState<"structured" | "split" | "pdf">("structured");
  const hasFilter = Boolean(tanggalAwal || tanggalAkhir || status !== "all" || search);

  useEffect(() => {
    setPage(0);
  }, [tanggalAwal, tanggalAkhir, status, search]);

  const { data, isLoading, isError, error, refetch } = useQuery<{
    total: number;
    items: MedicalRecordCheck[];
  }>({
    queryKey: ["medical-records", tanggalAwal, tanggalAkhir, status, search, page],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (status !== "all") qs.set("status", status);
      if (search.trim()) qs.set("search", search.trim());
      qs.set("limit", String(MAX_RM_PER_PAGE));
      qs.set("offset", String(page * MAX_RM_PER_PAGE));
      return apiFetch(`/medical-records/checks?${qs.toString()}`);
    },
  });
  const displayedRmItems = (data?.items || []).slice(0, MAX_RM_PER_PAGE);
  const totalRmMatching = data?.total ?? displayedRmItems.length;
  const totalRmPages = Math.max(1, Math.ceil(totalRmMatching / MAX_RM_PER_PAGE));

  const token = getStoredToken();

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    setPdfPreviewUrl(null);

    if (
      !selected?.upload_batch_id ||
      !token ||
      selected.extracted_metadata?.source_type === "excel_gabungan"
    ) {
      return;
    }

    fetch(`${API_BASE_URL}/uploads/${selected.upload_batch_id}/file`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((res) => {
        if (!res.ok) throw new Error("Gagal memuat PDF");
        return res.blob();
      })
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setPdfPreviewUrl(objectUrl);
      })
      .catch(() => {
        if (active) setPdfPreviewUrl(null);
      });

    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [selected, token]);

  return (
    <div className="min-w-0 w-full space-y-5">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
          Kelengkapan Rekam Medis
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Verifikasi 5 komponen anti-pending Rekam Medis (Excel ekstrak / PDF):{" "}
          <strong>1. SEP</strong>,{" "}
          <strong>2. Pengkajian Harian (A, S, O, P, I, Tindakan)</strong>,{" "}
          <strong>3. Lembar Konsultasi</strong>,{" "}
          <strong>4. Hasil Penunjang (Lab/Radiologi/USG)</strong>, dan{" "}
          <strong>5. Rincian Biaya Pelayanan Pasien</strong>.
        </p>
      </div>

      <Card className="flex min-w-0 flex-wrap items-center gap-3 p-4">
        <div className="relative w-full min-w-0 sm:min-w-[200px] sm:flex-1">
          <label htmlFor="rm-search-input" className="sr-only">
            Cari rekam medis
          </label>
          <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-600 sm:top-2.5" aria-hidden="true" />
          <input
            id="rm-search-input"
            type="text"
            placeholder="Cari No. SEP, pasien, atau No. RM..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="min-h-[44px] w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-[36px] sm:py-1.5"
          />
        </div>
        <div className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:w-auto">
          <label htmlFor="rm-date-range" className="shrink-0 text-xs font-medium text-slate-700">
            Periode:
          </label>
          <DateRangePicker
            triggerId="rm-date-range"
            startDate={tanggalAwal}
            endDate={tanggalAkhir}
            onChange={(s, e) => {
              setTanggalAwal(s);
              setTanggalAkhir(e);
            }}
          />
        </div>
        <div>
          <label htmlFor="rm-status-filter" className="sr-only">
            Filter status kelengkapan rekam medis
          </label>
          <select
            id="rm-status-filter"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 sm:min-h-[36px] sm:py-1.5"
          >
            <option value="all">Semua Status</option>
            <option value="Lengkap">Lengkap</option>
            <option value="Tidak Lengkap">Tidak Lengkap</option>
            <option value="Tidak Terbaca">Tidak Terbaca</option>
          </select>
        </div>
        {hasFilter && (
          <button
            type="button"
            onClick={() => {
              setSearch("");
              setTanggalAwal("");
              setTanggalAkhir("");
              setStatus("all");
              setPage(0);
            }}
            className="min-h-[44px] shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:min-h-[36px] sm:py-1.5"
          >
            Reset Filter
          </button>
        )}
      </Card>

      {isLoading ? (
        <Card className="p-8 text-center text-sm text-slate-600">
          Memuat hasil pemeriksaan rekam medis...
        </Card>
      ) : isError ? (
        <QueryErrorState
          title="Gagal memuat kelengkapan rekam medis"
          error={error}
          onRetry={() => refetch()}
        />
      ) : displayedRmItems.length === 0 ? (
        <Card className="p-8 text-center text-sm text-slate-600">
          Belum ada hasil pemeriksaan rekam medis PDF.
        </Card>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
            <span>
              Menampilkan{" "}
              <strong className="tabular-nums text-slate-900">
                {displayedRmItems.length}
              </strong>{" "}
              dari{" "}
              <strong className="tabular-nums text-slate-900">
                {totalRmMatching}
              </strong>{" "}
              berkas (maksimal {MAX_RM_PER_PAGE} data per halaman)
            </span>
            {totalRmPages > 1 && (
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
                  Hal. {page + 1} / {totalRmPages}
                </span>
                <button
                  type="button"
                  disabled={page + 1 >= totalRmPages}
                  onClick={() => setPage((p) => Math.min(totalRmPages - 1, p + 1))}
                  className="min-h-[36px] rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  Berikutnya
                </button>
              </div>
            )}
          </div>
          {displayedRmItems.map((m) => {
            const meta = m.extracted_metadata || {};
            const pm = meta.pengkajian_medis || {};
            const konsul = meta.konsultasi_info || {};
            const penunjang = meta.penunjang_info || {};
            const antiPending = meta.anti_pending_notes || [];
            return (
              <Card key={m.id} className="min-w-0 overflow-hidden">
                {/* Header bar per berkas SEP */}
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/80 px-4 py-3 sm:px-5">
                  <div className="flex min-w-0 flex-wrap items-center gap-2.5 sm:gap-3">
                    <span className="font-mono text-sm font-bold tabular-nums text-slate-900">
                      {m.no_sep}
                    </span>
                    <span className="break-words text-sm font-semibold text-slate-700">
                      {m.nama_pasien || "-"}
                    </span>
                    <span className="rounded-md border border-slate-200 bg-white px-2 py-0.5 font-mono text-xs tabular-nums text-slate-700">
                      RM: {m.no_rm || "-"}
                    </span>
                    <StatusBadge status={m.status} />
                    {meta.source_type === "excel_gabungan" && (
                      <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
                        Excel Ekstrak
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      href={`/koding?q=${encodeURIComponent(m.no_sep)}`}
                      className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg border border-bpjs-200 bg-white px-3 py-2 text-xs font-semibold text-bpjs-700 hover:bg-bpjs-50 sm:min-h-[36px] sm:py-1.5"
                    >
                      <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                      Buka di Koding
                    </Link>
                    <button
                      type="button"
                      onClick={() => {
                        setPreviewMode("structured");
                        setSelected(m);
                      }}
                      className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg bg-bpjs-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-bpjs-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px] sm:py-1.5"
                    >
                      <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                      {meta.source_type === "excel_gabungan"
                        ? "Lihat Detail RM"
                        : "Pratinjau PDF & Teks"}
                    </button>
                  </div>
                </div>

                {/* 5 Bagian Isi Rekam Medis (bukan centang saja) */}
                <div className="grid grid-cols-1 gap-3 p-4 text-xs md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-5 sm:p-5">
                  {/* 1. SEP */}
                  <div className="min-w-0 space-y-1.5 break-words rounded-lg border border-slate-200 bg-slate-50/50 p-3 md:col-span-2 xl:col-span-1">
                    <div className="font-bold uppercase text-bpjs-700">
                      1. SEP (Surat Elegibilitas Peserta)
                    </div>
                    <div>
                      <span className="text-slate-600">No. SEP: </span>
                      <span className="font-mono font-semibold text-slate-900">
                        {m.no_sep}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-600">Nama Pasien: </span>
                      <span className="font-semibold text-slate-800">
                        {m.nama_pasien || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-600">No. RM: </span>
                      <span className="font-mono text-slate-800">
                        {m.no_rm || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-600">DPJP: </span>
                      <span className="font-medium text-slate-800">
                        {meta.dokter_pdf || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-600">Diagnosa SEP: </span>
                      <span className="font-mono font-semibold text-slate-900">
                        {meta.diagnosa_sep_pdf || "-"}
                      </span>
                    </div>
                  </div>

                  {/* 2. Pengkajian Harian Pasien Rawat Jalan (SEMUA lembar + Poli + A, S, O, P, I, Tindakan) */}
                  <div className="min-w-0 space-y-2.5 break-words rounded-lg border border-slate-200 bg-slate-50/50 p-3 md:col-span-2 xl:col-span-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="font-bold uppercase text-bpjs-700">
                        2. Pengkajian Harian Pasien Rawat Jalan
                      </div>
                      {(meta.pengkajian_medis_list || []).length > 1 && (
                        <span className="shrink-0 rounded-full bg-bpjs-100 px-2 py-0.5 text-[11px] font-bold text-bpjs-900">
                          {meta.pengkajian_medis_list?.length} Lembar / Poli
                        </span>
                      )}
                    </div>
                    {(meta.pengkajian_medis_list && meta.pengkajian_medis_list.length > 0
                      ? meta.pengkajian_medis_list
                      : [pm]
                    ).map((sheet, sIdx, arr) => (
                      <div
                        key={sIdx}
                        className={`space-y-1 ${
                          arr.length > 1
                            ? "rounded-md border border-slate-200 bg-white p-2.5"
                            : ""
                        }`}
                      >
                        {(arr.length > 1 || sheet.poli) && (
                          <div className="flex flex-wrap items-center justify-between gap-1 border-b border-slate-100 pb-1 text-[11px] font-bold text-slate-800">
                            <span>
                              {arr.length > 1 ? `Lembar ${sIdx + 1} • ` : ""}
                              Poli: {sheet.poli || meta.poli_pdf || "-"}
                            </span>
                            {sheet.dokter_pengkajian && (
                              <span className="font-normal text-slate-600">
                                {sheet.dokter_pengkajian}
                              </span>
                            )}
                          </div>
                        )}
                        <div>
                          <strong className="text-slate-700">Diagnosis (A): </strong>
                          <span className="font-medium text-slate-900">
                            {sheet.diagnosis_a || meta.diagnosa_pengkajian_pdf || (
                              <span className="text-rose-700">Kosong</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-700">Subyektif (S): </strong>
                          <span className="text-slate-800">
                            {sheet.subyektif_s || (
                              <span className="text-rose-700">Kosong</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-700">Obyektif (O): </strong>
                          <span className="text-slate-800">
                            {sheet.obyektif_o || (
                              <span className="text-rose-700">Kosong</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-700">Rencana Terapi (P): </strong>
                          <span className="text-slate-800">
                            {sheet.rencana_terapi_p || (
                              <span className="font-medium text-amber-800">Kosong</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-700">Instruksi (I): </strong>
                          <span className="text-slate-800">
                            {sheet.instruksi_i || (
                              <span className="text-slate-600">-</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-700">Tindakan: </strong>
                          <span className="text-slate-800">
                            {sheet.tindakan || meta.tindakan_pdf || "-"}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>

                  {/* 3. Lembar Konsultasi & 4. Hasil Penunjang */}
                  <div className="min-w-0 space-y-2.5 break-words rounded-lg border border-slate-200 bg-slate-50/50 p-3">
                    <div>
                      <div className="font-bold uppercase text-bpjs-700">
                        3. Lembar Konsultasi
                      </div>
                      {konsul.ada ? (
                        <div className="mt-1 space-y-1.5 text-slate-800">
                          {(konsul.konsultasi_list && konsul.konsultasi_list.length > 0
                            ? konsul.konsultasi_list
                            : [
                                {
                                  judul: "Lembar Konsultasi",
                                  nomor_konsul: konsul.nomor_konsul,
                                  poli_asal: konsul.poli_asal,
                                  poli_tujuan: konsul.poli_tujuan,
                                  dokter_konsulen: konsul.dokter_konsulen,
                                  hasil_konsul: konsul.hasil_konsul,
                                },
                              ]
                          ).map((kl, kIdx, kArr) => (
                            <div
                              key={kIdx}
                              className={kArr.length > 1 ? "rounded border border-slate-200 bg-white p-1.5" : ""}
                            >
                              {kArr.length > 1 && (
                                <div className="text-[10px] font-bold text-slate-800">
                                  Lembar {kIdx + 1}: {kl.judul}
                                </div>
                              )}
                              {kl.nomor_konsul && <div>No: {kl.nomor_konsul}</div>}
                              {(kl.poli_asal || kl.poli_tujuan) && (
                                <div>
                                  {kl.poli_asal || "-"} -&gt; {kl.poli_tujuan || "-"}
                                </div>
                              )}
                              {kl.dokter_konsulen && (
                                <div>Dokter: {kl.dokter_konsulen}</div>
                              )}
                              {kl.hasil_konsul && (
                                <div className="line-clamp-2 text-slate-600">
                                  Hasil: {kl.hasil_konsul}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      ) : konsul.wajib ? (
                        <div className="mt-1 font-semibold text-rose-700">
                          Lampiran Lembar Konsultasi wajib belum ditemukan
                        </div>
                      ) : (
                        <div className="mt-1 text-slate-600">
                          Tidak ada rujukan konsul internal
                        </div>
                      )}
                    </div>

                    <div className="border-t border-slate-200 pt-2">
                      <div className="font-bold uppercase text-bpjs-700">
                        4. Hasil Penunjang (Rad / Lab / USG)
                      </div>
                      {penunjang.ada ? (
                        <div className="mt-1 space-y-1 text-slate-800">
                          <div className="font-medium">
                            {penunjang.jenis || "Penunjang Terlampir"}
                          </div>
                          {penunjang.nomor_penunjang && (
                            <div>No: {penunjang.nomor_penunjang}</div>
                          )}
                          {penunjang.ket_klinis && (
                            <div>Klinis: {penunjang.ket_klinis}</div>
                          )}
                          {penunjang.hasil_list && penunjang.hasil_list.length > 0 ? (
                            <div className="mt-1 space-y-0.5 rounded border border-slate-200 bg-white p-1.5">
                              {penunjang.hasil_list.slice(0, 6).map((hl, hIdx) => (
                                <div key={hIdx} className="flex justify-between gap-2 text-[11px]">
                                  <span className="truncate text-slate-700">{hl.parameter}</span>
                                  <span className="shrink-0 font-mono font-semibold text-slate-900">
                                    {hl.hasil} {hl.satuan}
                                  </span>
                                </div>
                              ))}
                              {penunjang.hasil_list.length > 6 && (
                                <div className="text-[10px] font-medium text-bpjs-700">
                                  +{penunjang.hasil_list.length - 6} hasil lainnya (klik Pratinjau)
                                </div>
                              )}
                            </div>
                          ) : penunjang.ringkasan_hasil ? (
                            <div className="mt-1 line-clamp-3 rounded border border-slate-200 bg-white p-1.5 text-[11px] text-slate-700">
                              {penunjang.ringkasan_hasil}
                            </div>
                          ) : null}
                          {penunjang.dpjp_penunjang && (
                            <div>DPJP: {penunjang.dpjp_penunjang}</div>
                          )}
                        </div>
                      ) : penunjang.wajib ? (
                        <div className="mt-1 font-semibold text-rose-700">
                          Hasil Lab/Radiologi/USG wajib dilampirkan (tercatat di Rincian Biaya/Order)
                        </div>
                      ) : (
                        <div className="mt-1 text-slate-600">
                          Tidak ada order / tagihan penunjang
                        </div>
                      )}
                    </div>
                  </div>

                  {/* 5. Rincian Biaya Pelayanan Pasien & Anti-Pending */}
                  <div className="min-w-0 space-y-1.5 break-words rounded-lg border border-slate-200 bg-slate-50/50 p-3 xl:col-span-2 2xl:col-span-1">
                    <div className="font-bold uppercase text-bpjs-700">
                      5. Rincian Biaya Pelayanan Pasien
                    </div>
                    <div>
                      <span className="text-slate-600">No. Tagihan: </span>
                      <span className="font-mono text-slate-800">
                        {meta.no_tagihan_pdf || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-600">Diagnosa Rincian: </span>
                      <span className="font-mono font-semibold text-slate-900">
                        {meta.diagnosa_rincian_pdf || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-600">Total RS: </span>
                      <span className="font-bold tabular-nums text-slate-900">
                        {Number(meta.total_biaya_pdf || 0) > 0
                          ? formatRupiah(Number(meta.total_biaya_pdf))
                          : "-"}
                      </span>
                    </div>
                    {meta.rincian_items && meta.rincian_items.length > 0 ? (
                      <div className="rounded border border-amber-100 bg-white p-2 text-[11px] text-slate-700">
                        <div className="font-semibold text-amber-800 mb-1">
                          Item / Tindakan Pemeriksaan:
                        </div>
                        <div className="space-y-1.5">
                          {meta.rincian_items.map((it, idx) => (
                            <div
                              key={idx}
                              className="rounded border border-slate-100 bg-slate-50/60 px-2 py-1"
                            >
                              {it.unit && (
                                <div className="text-[10px] font-semibold uppercase text-amber-700">
                                  {it.unit}
                                </div>
                              )}
                              <div className="flex flex-wrap items-start justify-between gap-2">
                                <span className="font-medium text-slate-900 leading-snug">
                                  {it.nama_item}
                                </span>
                                {it.total && (
                                  <span className="shrink-0 font-mono font-semibold text-slate-700">
                                    Rp {it.total}
                                  </span>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : meta.rincian_items_summary ? (
                      <div className="rounded border border-amber-100 bg-white p-2 text-[11px] text-slate-700">
                        <div className="font-semibold text-amber-800 mb-0.5">
                          Item / Tindakan Pemeriksaan:
                        </div>
                        <div className="leading-relaxed">
                          {meta.rincian_items_summary}
                        </div>
                      </div>
                    ) : null}

                    {(m.komponen_kurang.length > 0 || antiPending.length > 0) && (
                      <div className="mt-2 rounded border border-amber-200 bg-amber-50 p-2">
                        <div className="text-[11px] font-bold text-amber-900">
                          Catatan Anti-Pending:
                        </div>
                        {m.komponen_kurang.map((k, idx) => (
                          <div key={`k-${idx}`} className="text-[11px] text-rose-700">
                            • {k}
                          </div>
                        ))}
                        {antiPending.map((n, idx) => (
                          <div key={`a-${idx}`} className="text-[11px] text-amber-800">
                            • {n}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <AccessibleOverlay
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        variant="modal"
        maxWidthClass="max-w-[96vw] xl:max-w-6xl"
        title={selected ? `Pratinjau Rekam Medis: ${selected.no_sep}` : ""}
        subtitle={
          selected
            ? `${selected.nama_pasien || "-"} (RM: ${selected.no_rm || "-"}) • Status: ${selected.status}${selected.ocr_used ? " (OCR)" : ""}`
            : undefined
        }
      >
        {selected && (() => {
          const meta = selected.extracted_metadata || {};
          const sheets =
            meta.sheets_found ||
            SHEET_BADGES.map(([k, lbl]) => ({
              key: k,
              label: lbl,
              present: Boolean(selected.sheet_checks?.[k]),
              required: true,
              detected_title: "",
              pages: [],
            }));
          const pengkajianSheets =
            meta.pengkajian_medis_list && meta.pengkajian_medis_list.length > 0
              ? meta.pengkajian_medis_list
              : [meta.pengkajian_medis || {}];
          const konsulInfo = meta.konsultasi_info || {};
          const konsulList =
            konsulInfo.konsultasi_list && konsulInfo.konsultasi_list.length > 0
              ? konsulInfo.konsultasi_list
              : konsulInfo.ada
              ? [
                  {
                    judul: "Lembar Konsultasi",
                    nomor_konsul: konsulInfo.nomor_konsul,
                    poli_asal: konsulInfo.poli_asal,
                    poli_tujuan: konsulInfo.poli_tujuan,
                    dokter_konsulen: konsulInfo.dokter_konsulen,
                    hasil_konsul: konsulInfo.hasil_konsul,
                  },
                ]
              : [];
          const penunjangInfo = meta.penunjang_info || {};
          const hasAntiPending =
            selected.komponen_kurang.length > 0 ||
            (meta.anti_pending_notes || []).length > 0;

          const structuredContent = (
            <div className="space-y-4">
              {/* Catatan Anti-Pending Klaim */}
              {hasAntiPending && (
                <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-xs">
                  <div className="font-bold uppercase tracking-wide text-amber-900">
                    Peringatan Anti-Pending Klaim BPJS
                  </div>
                  {selected.komponen_kurang.length > 0 && (
                    <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-rose-800">
                      {selected.komponen_kurang.map((k, idx) => (
                        <li key={idx}>{k}</li>
                      ))}
                    </ul>
                  )}
                  {(meta.anti_pending_notes || []).length > 0 && (
                    <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-amber-900">
                      {meta.anti_pending_notes?.map((n, idx) => (
                        <li key={idx}>{n}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {/* Sheet checklist 1-5+ in responsive multi-column strip */}
              <div className="rounded-xl border border-slate-200 bg-slate-50/40 p-4">
                <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-bold uppercase tracking-wide text-slate-700">
                    Kelengkapan Lembar Rekam Medis
                  </div>
                  <span className="text-[11px] font-medium text-slate-600">
                    {sheets.filter((sf) => sf.present).length} dari {sheets.length} komponen terdeteksi
                  </span>
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                  {sheets.map((sf) => {
                    const optionalAbsent = !sf.present && sf.required === false;
                    return (
                      <div
                        key={sf.key}
                        className={`flex min-w-0 items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
                          sf.present
                            ? "border-emerald-200 bg-emerald-50/80 text-emerald-900"
                            : optionalAbsent
                            ? "border-slate-200 bg-white text-slate-700"
                            : "border-rose-200 bg-rose-50/80 text-rose-900"
                        }`}
                      >
                        <span className="mt-0.5 shrink-0 font-bold">
                          {sf.present ? "✓" : optionalAbsent ? "-" : "✗"}
                        </span>
                        <div className="min-w-0 flex-1 break-words">
                          <div className="font-semibold leading-snug">
                            {sf.label}{" "}
                            {optionalAbsent && (
                              <span className="text-[11px] font-normal text-slate-600">
                                (Opsional)
                              </span>
                            )}
                          </div>
                          {sf.detected_title && (
                            <div className="mt-0.5 text-[11px] text-slate-700">
                              {sf.detected_title}
                              {sf.pages && sf.pages.length > 0
                                ? ` (Hal. ${sf.pages.join(", ")})`
                                : ""}
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* 2-Column Clinical & Financial Workbench */}
              <div
                className={`grid grid-cols-1 gap-4 text-xs ${
                  previewMode === "split" ? "" : "lg:grid-cols-12"
                }`}
              >
                {/* Left Column: SEP + Pengkajian Medis + Hasil Penunjang */}
                <div
                  className={`min-w-0 space-y-4 ${
                    previewMode === "split" ? "" : "lg:col-span-7"
                  }`}
                >
                  <div className="rounded-xl border border-slate-200 bg-white p-4">
                    <div className="font-bold uppercase tracking-wide text-bpjs-700">
                      1. SEP (Surat Elegibilitas Peserta)
                    </div>
                    <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div>
                        <dt className="text-slate-600">No. SEP</dt>
                        <dd className="mt-0.5 font-mono font-bold tabular-nums text-slate-900">
                          {selected.no_sep}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-600">Nama Pasien / No. RM</dt>
                        <dd className="mt-0.5 font-semibold text-slate-900">
                          {selected.nama_pasien || "-"} (RM: {selected.no_rm || "-"})
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-600">DPJP</dt>
                        <dd className="mt-0.5 font-medium text-slate-800">
                          {meta.dokter_pdf || "-"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-600">Diagnosa Awal SEP</dt>
                        <dd className="mt-0.5 font-mono font-semibold text-slate-900">
                          {meta.diagnosa_sep_pdf || "-"}
                        </dd>
                      </div>
                      {meta.tgl_sep_pdf && (
                        <div>
                          <dt className="text-slate-600">Tanggal SEP</dt>
                          <dd className="mt-0.5 font-mono tabular-nums text-slate-800">
                            {meta.tgl_sep_pdf}
                          </dd>
                        </div>
                      )}
                      {meta.poli_pdf && (
                        <div>
                          <dt className="text-slate-600">Poliklinik</dt>
                          <dd className="mt-0.5 font-medium text-slate-800">
                            {meta.poli_pdf}
                          </dd>
                        </div>
                      )}
                    </dl>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-bold uppercase tracking-wide text-bpjs-700">
                        2. Pengkajian Harian Pasien Rawat Jalan (Pengkajian Medis)
                      </div>
                      {pengkajianSheets.length > 1 && (
                        <span className="rounded-full bg-bpjs-100 px-2.5 py-0.5 text-[11px] font-bold text-bpjs-900">
                          {pengkajianSheets.length} Lembar / Poli
                        </span>
                      )}
                    </div>
                    <div className="mt-3 space-y-3">
                      {pengkajianSheets.map((sheet, sIdx, arr) => (
                        <div
                          key={sIdx}
                          className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/40 p-3.5"
                        >
                          {(arr.length > 1 || sheet.poli || sheet.dokter_pengkajian) && (
                            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2 text-xs font-bold text-slate-900">
                              <span>
                                {arr.length > 1 ? `Lembar ${sIdx + 1} • ` : ""}
                                Poli: {sheet.poli || meta.poli_pdf || "-"}
                              </span>
                              <div className="flex flex-wrap items-center gap-2 font-normal text-slate-600">
                                {sheet.dokter_pengkajian && <span>{sheet.dokter_pengkajian}</span>}
                                {sheet.halaman ? <span>Hal. {sheet.halaman}</span> : null}
                              </div>
                            </div>
                          )}

                          <div className="rounded-lg border border-bpjs-500/30 bg-bpjs-50/50 p-2.5">
                            <dt className="text-[11px] font-bold uppercase tracking-wide text-bpjs-900">
                              Diagnosis (A)
                            </dt>
                            <dd className="mt-0.5 break-words text-xs font-semibold leading-relaxed text-slate-900">
                              {sheet.diagnosis_a || meta.diagnosa_pengkajian_pdf || (
                                <span className="text-rose-700">Kosong</span>
                              )}
                            </dd>
                          </div>

                          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                            <div className="min-w-0">
                              <dt className="font-semibold text-slate-600">Subyektif (S)</dt>
                              <dd className="mt-0.5 break-words leading-relaxed text-slate-800">
                                {sheet.subyektif_s || "-"}
                              </dd>
                            </div>
                            <div className="min-w-0">
                              <dt className="font-semibold text-slate-600">Obyektif (O)</dt>
                              <dd className="mt-0.5 break-words leading-relaxed text-slate-800">
                                {sheet.obyektif_o || "-"}
                              </dd>
                            </div>
                            <div className="min-w-0">
                              <dt className="font-semibold text-slate-600">Rencana Terapi (P)</dt>
                              <dd className="mt-0.5 break-words leading-relaxed text-slate-800">
                                {sheet.rencana_terapi_p || (
                                  <span className="font-medium text-amber-800">Kosong</span>
                                )}
                              </dd>
                            </div>
                            <div className="min-w-0">
                              <dt className="font-semibold text-slate-600">Instruksi (I)</dt>
                              <dd className="mt-0.5 break-words leading-relaxed text-slate-800">
                                {sheet.instruksi_i || "-"}
                              </dd>
                            </div>
                          </dl>

                          <div className="border-t border-slate-200 pt-2">
                            <dt className="font-semibold text-slate-600">Tindakan</dt>
                            <dd className="mt-0.5 break-words leading-relaxed text-slate-800">
                              {sheet.tindakan || meta.tindakan_pdf || "-"}
                            </dd>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {(penunjangInfo.hasil_list?.length || penunjangInfo.ringkasan_hasil) && (
                    <div className="rounded-xl border border-bpjs-500/30 bg-bpjs-50/40 p-4">
                      <div className="mb-2.5 font-bold uppercase tracking-wide text-bpjs-900">
                        Hasil Pemeriksaan Penunjang
                      </div>
                      {penunjangInfo.hasil_list && penunjangInfo.hasil_list.length > 0 ? (
                        <div className="overflow-x-auto">
                          <table className="w-full text-left text-xs">
                            <thead>
                              <tr className="border-b border-bpjs-500/30 text-bpjs-900">
                                <th className="py-1.5 pr-3">Pemeriksaan</th>
                                <th className="py-1.5 pr-3">Hasil</th>
                                <th className="py-1.5 pr-3">Satuan</th>
                                <th className="py-1.5">Nilai Normal</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-200">
                              {penunjangInfo.hasil_list.map((h, idx) => (
                                <tr key={idx}>
                                  <td className="py-1.5 pr-3 font-medium text-slate-900">
                                    {h.parameter}
                                  </td>
                                  <td className="py-1.5 pr-3 font-mono font-bold tabular-nums text-slate-900">
                                    {h.hasil}
                                  </td>
                                  <td className="py-1.5 pr-3 text-slate-700">{h.satuan}</td>
                                  <td className="py-1.5 font-mono text-slate-600">
                                    {h.nilai_normal}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : (
                        <p className="break-words text-xs leading-relaxed text-slate-800">
                          {penunjangInfo.ringkasan_hasil}
                        </p>
                      )}
                    </div>
                  )}
                </div>

                {/* Right Column: Konsultasi, Status Penunjang, Rincian Biaya & Metadata */}
                <div
                  className={`min-w-0 space-y-4 ${
                    previewMode === "split" ? "" : "lg:col-span-5"
                  }`}
                >
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-1">
                    <div className="rounded-xl border border-slate-200 bg-white p-4">
                      <div className="font-bold uppercase tracking-wide text-slate-700">
                        3. Lembar Konsultasi
                      </div>
                      <div className="mt-2 space-y-2 text-slate-700">
                        <div>
                          Status:{" "}
                          <strong className="text-slate-900">
                            {konsulInfo.ada
                              ? "Terlampir"
                              : konsulInfo.wajib
                              ? "Kurang (Wajib)"
                              : "Tidak Perlu"}
                          </strong>
                        </div>
                        {konsulList.map((kl, kIdx) => (
                          <div
                            key={kIdx}
                            className="space-y-1 rounded-lg border border-slate-200 bg-slate-50/50 p-2.5"
                          >
                            {konsulList.length > 1 && (
                              <div className="text-[11px] font-bold text-slate-800">
                                Lembar {kIdx + 1}: {kl.judul || "Konsultasi"}
                              </div>
                            )}
                            {kl.nomor_konsul && <div>No: {kl.nomor_konsul}</div>}
                            {(kl.poli_asal || kl.poli_tujuan) && (
                              <div className="font-medium text-slate-900">
                                {kl.poli_asal || "-"} -&gt; {kl.poli_tujuan || "-"}
                              </div>
                            )}
                            {kl.dokter_konsulen && <div>Konsulen: {kl.dokter_konsulen}</div>}
                            {kl.hasil_konsul && (
                              <div className="break-words text-slate-700">
                                Hasil: {kl.hasil_konsul}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="rounded-xl border border-slate-200 bg-white p-4">
                      <div className="font-bold uppercase tracking-wide text-slate-700">
                        4. Hasil Penunjang
                      </div>
                      <div className="mt-2 space-y-1 text-slate-700">
                        <div>
                          Status:{" "}
                          <strong className="text-slate-900">
                            {penunjangInfo.ada
                              ? "Terlampir"
                              : penunjangInfo.wajib
                              ? "Kurang (Wajib)"
                              : "Tidak Ada Order"}
                          </strong>
                        </div>
                        {penunjangInfo.jenis && <div>Jenis: {penunjangInfo.jenis}</div>}
                        {penunjangInfo.nomor_penunjang && (
                          <div>No. Penunjang: {penunjangInfo.nomor_penunjang}</div>
                        )}
                        {penunjangInfo.ket_klinis && (
                          <div className="break-words">Klinis: {penunjangInfo.ket_klinis}</div>
                        )}
                        {penunjangInfo.dpjp_penunjang && (
                          <div>DPJP: {penunjangInfo.dpjp_penunjang}</div>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-bold uppercase tracking-wide text-slate-700">
                        5. Rincian Biaya Pelayanan Pasien
                      </div>
                      <span className="font-mono text-sm font-bold tabular-nums text-bpjs-700">
                        {Number(meta.total_biaya_pdf || 0) > 0
                          ? formatRupiah(Number(meta.total_biaya_pdf))
                          : "-"}
                      </span>
                    </div>
                    <dl className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <div>
                        <dt className="text-slate-600">No. Tagihan</dt>
                        <dd className="font-mono font-medium text-slate-900">
                          {meta.no_tagihan_pdf || "-"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-600">Diagnosa Rincian</dt>
                        <dd className="font-mono font-semibold text-slate-900">
                          {meta.diagnosa_rincian_pdf || "-"}
                        </dd>
                      </div>
                    </dl>
                    {meta.rincian_items && meta.rincian_items.length > 0 ? (
                      <div className="mt-3 max-h-72 space-y-1.5 overflow-y-auto border-t border-slate-200 pt-2.5 pr-1">
                        {meta.rincian_items.map((it, idx) => (
                          <div
                            key={idx}
                            className="rounded-lg border border-slate-200 bg-slate-50/60 px-2.5 py-1.5"
                          >
                            {it.unit && (
                              <div className="text-[11px] font-semibold uppercase text-amber-800">
                                {it.unit}
                              </div>
                            )}
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <span className="min-w-0 flex-1 break-words leading-snug text-slate-800">
                                {it.nama_item}
                              </span>
                              {it.total && (
                                <span className="shrink-0 font-mono font-semibold tabular-nums text-slate-900">
                                  Rp {it.total}
                                </span>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : meta.rincian_items_summary ? (
                      <div className="mt-2.5 border-t border-slate-200 pt-2 text-xs leading-relaxed text-slate-700">
                        <span className="font-semibold text-amber-800">Rincian: </span>
                        {meta.rincian_items_summary}
                      </div>
                    ) : null}
                  </div>

                  {meta.source_type === "excel_gabungan" && (
                    <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-700">
                      Sumber data:{" "}
                      <strong className="text-slate-900">
                        {meta.source_filename || "GABUNGAN.xlsx"}
                      </strong>{" "}
                      (diimpor dari rekap Excel gabungan tanpa salinan PDF).
                    </div>
                  )}

                  {selected.extracted_text_preview && !pdfPreviewUrl && (
                    <details className="rounded-xl border border-slate-200 bg-slate-50/50 p-3.5 text-xs">
                      <summary className="cursor-pointer font-semibold text-slate-800">
                        Lihat Ringkasan Teks Ekstraksi
                      </summary>
                      <pre className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-slate-200 bg-white p-3 font-mono text-[11px] text-slate-700">
                        {selected.extracted_text_preview}
                      </pre>
                    </details>
                  )}
                </div>
              </div>
            </div>
          );

          return (
            <div className="space-y-4">
              {pdfPreviewUrl && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
                  <span className="text-xs font-medium text-slate-600">
                    Mode Tampilan Pratinjau:
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {(
                      [
                        ["structured", "Ringkasan Terstruktur"],
                        ["split", "Berdampingan PDF"],
                        ["pdf", "Dokumen PDF Penuh"],
                      ] as const
                    ).map(([modeKey, modeLabel]) => (
                      <button
                        key={modeKey}
                        type="button"
                        aria-pressed={previewMode === modeKey}
                        onClick={() => setPreviewMode(modeKey)}
                        className={`min-h-[36px] rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                          previewMode === modeKey
                            ? "bg-bpjs-600 text-white"
                            : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-100"
                        }`}
                      >
                        {modeLabel}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {previewMode === "pdf" && pdfPreviewUrl ? (
                <div className="h-[74vh] overflow-hidden rounded-xl border border-slate-200">
                  <iframe
                    title="Pratinjau PDF Rekam Medis"
                    src={pdfPreviewUrl}
                    className="h-full w-full"
                  />
                </div>
              ) : previewMode === "split" && pdfPreviewUrl ? (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
                  <div className="max-h-[72vh] overflow-y-auto pr-1 lg:col-span-6">
                    {structuredContent}
                  </div>
                  <div className="h-[60vh] overflow-hidden rounded-xl border border-slate-200 lg:col-span-6 lg:h-[72vh]">
                    <iframe
                      title="Pratinjau PDF Rekam Medis"
                      src={pdfPreviewUrl}
                      className="h-full w-full"
                    />
                  </div>
                </div>
              ) : (
                <div className="space-y-4">
                  {structuredContent}
                  {pdfPreviewUrl && (
                    <div className="overflow-hidden rounded-xl border border-slate-200">
                      <div className="border-b border-slate-200 bg-slate-50 px-4 py-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                        Pratinjau Dokumen PDF Asli
                      </div>
                      <iframe
                        title="Pratinjau PDF Rekam Medis"
                        src={pdfPreviewUrl}
                        className="h-[520px] w-full"
                      />
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })()}
      </AccessibleOverlay>
    </div>
  );
}
