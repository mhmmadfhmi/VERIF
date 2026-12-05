"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Eye, Search, X } from "lucide-react";
import { API_BASE_URL, apiFetch, formatRupiah, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { Card, StatusBadge } from "@/components/ui/Primitives";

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

export default function RekamMedisPage() {
  const { periode } = useAuth();
  const [status, setStatus] = useState("all");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<MedicalRecordCheck | null>(null);

  const { data, isLoading } = useQuery<{
    total: number;
    items: MedicalRecordCheck[];
  }>({
    queryKey: ["medical-records", periode, status, search],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (periode) qs.set("periode", periode);
      if (status !== "all") qs.set("status", status);
      if (search.trim()) qs.set("search", search.trim());
      return apiFetch(`/medical-records/checks?${qs.toString()}`);
    },
  });

  const token = getStoredToken();

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">
          Kelengkapan Rekam Medis
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Verifikasi 5 komponen anti-pending PDF: <strong>1. SEP</strong>,{" "}
          <strong>2. Pengkajian Harian (A, S, O, P, I, Tindakan)</strong>,{" "}
          <strong>3. Lembar Konsultasi</strong>,{" "}
          <strong>4. Hasil Penunjang (Lab/Radiologi/USG)</strong>, dan{" "}
          <strong>5. Rincian Biaya Pelayanan Pasien</strong>.
        </p>
      </div>

      <Card className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            placeholder="Cari No. SEP, pasien, atau No. RM..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-bpjs-500 focus:outline-none"
          />
        </div>
        <select
          value={status}
          onChange={(e) => setStatus(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="all">Semua Status</option>
          <option value="Lengkap">Lengkap</option>
          <option value="Tidak Lengkap">Tidak Lengkap</option>
          <option value="Tidak Terbaca">Tidak Terbaca</option>
        </select>
      </Card>

      {isLoading ? (
        <Card className="p-8 text-center text-sm text-slate-500">
          Memuat hasil pemeriksaan rekam medis...
        </Card>
      ) : (data?.items || []).length === 0 ? (
        <Card className="p-8 text-center text-sm text-slate-500">
          Belum ada hasil pemeriksaan rekam medis PDF.
        </Card>
      ) : (
        <div className="space-y-4">
          {data?.items.map((m) => {
            const meta = m.extracted_metadata || {};
            const pm = meta.pengkajian_medis || {};
            const konsul = meta.konsultasi_info || {};
            const penunjang = meta.penunjang_info || {};
            const antiPending = meta.anti_pending_notes || [];
            return (
              <Card key={m.id} className="overflow-hidden">
                {/* Header bar per berkas SEP */}
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/80 px-5 py-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="font-mono text-sm font-bold text-slate-900">
                      {m.no_sep}
                    </span>
                    <span className="text-sm font-semibold text-slate-700">
                      {m.nama_pasien || "-"}
                    </span>
                    <span className="rounded bg-white px-2 py-0.5 font-mono text-xs text-slate-600 border border-slate-200">
                      RM: {m.no_rm || "-"}
                    </span>
                    <StatusBadge status={m.status} />
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelected(m)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-bpjs-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-bpjs-700"
                  >
                    <Eye className="h-3.5 w-3.5" />
                    Pratinjau PDF &amp; Teks
                  </button>
                </div>

                {/* 5 Bagian Isi Rekam Medis (bukan centang saja) */}
                <div className="grid gap-3 p-5 md:grid-cols-2 xl:grid-cols-5 text-xs">
                  {/* 1. SEP */}
                  <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 space-y-1.5">
                    <div className="font-bold uppercase text-bpjs-700">
                      1. SEP (Surat Elegibilitas Peserta)
                    </div>
                    <div>
                      <span className="text-slate-400">No. SEP: </span>
                      <span className="font-mono font-semibold text-slate-900">
                        {m.no_sep}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">Nama Pasien: </span>
                      <span className="font-semibold text-slate-800">
                        {m.nama_pasien || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">No. RM: </span>
                      <span className="font-mono text-slate-800">
                        {m.no_rm || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">DPJP: </span>
                      <span className="font-medium text-slate-800">
                        {meta.dokter_pdf || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">Diagnosa SEP: </span>
                      <span className="font-mono font-semibold text-slate-900">
                        {meta.diagnosa_sep_pdf || "-"}
                      </span>
                    </div>
                  </div>

                  {/* 2. Pengkajian Harian Pasien Rawat Jalan (SEMUA lembar + Poli + A, S, O, P, I, Tindakan) */}
                  <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 space-y-2.5 xl:col-span-2">
                    <div className="flex items-center justify-between">
                      <div className="font-bold uppercase text-indigo-700">
                        2. Pengkajian Harian Pasien Rawat Jalan
                      </div>
                      {(meta.pengkajian_medis_list || []).length > 1 && (
                        <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-800">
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
                            ? "rounded-md border border-indigo-100 bg-white p-2.5"
                            : ""
                        }`}
                      >
                        {(arr.length > 1 || sheet.poli) && (
                          <div className="flex flex-wrap items-center justify-between gap-1 border-b border-slate-100 pb-1 text-[11px] font-bold text-indigo-800">
                            <span>
                              {arr.length > 1 ? `Lembar ${sIdx + 1} • ` : ""}
                              Poli: {sheet.poli || meta.poli_pdf || "-"}
                            </span>
                            {sheet.dokter_pengkajian && (
                              <span className="font-normal text-slate-500">
                                {sheet.dokter_pengkajian}
                              </span>
                            )}
                          </div>
                        )}
                        <div>
                          <strong className="text-slate-600">Diagnosis (A): </strong>
                          <span className="text-slate-900 font-medium">
                            {sheet.diagnosis_a || meta.diagnosa_pengkajian_pdf || (
                              <span className="text-rose-600">Kosong</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-600">Subyektif (S): </strong>
                          <span className="text-slate-800">
                            {sheet.subyektif_s || (
                              <span className="text-rose-600">Kosong</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-600">Obyektif (O): </strong>
                          <span className="text-slate-800">
                            {sheet.obyektif_o || (
                              <span className="text-rose-600">Kosong</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-600">Rencana Terapi (P): </strong>
                          <span className="text-slate-800">
                            {sheet.rencana_terapi_p || (
                              <span className="text-amber-700 font-medium">Kosong</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-600">Instruksi (I): </strong>
                          <span className="text-slate-800">
                            {sheet.instruksi_i || (
                              <span className="text-slate-400">-</span>
                            )}
                          </span>
                        </div>
                        <div>
                          <strong className="text-slate-600">Tindakan: </strong>
                          <span className="text-slate-800">
                            {sheet.tindakan || meta.tindakan_pdf || "-"}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>

                  {/* 3. Lembar Konsultasi & 4. Hasil Penunjang */}
                  <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 space-y-2.5">
                    <div>
                      <div className="font-bold uppercase text-sky-700">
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
                              className={kArr.length > 1 ? "rounded border border-sky-100 bg-white p-1.5" : ""}
                            >
                              {kArr.length > 1 && (
                                <div className="text-[10px] font-bold text-sky-800">
                                  Lembar {kIdx + 1}: {kl.judul}
                                </div>
                              )}
                              {kl.nomor_konsul && <div>No: {kl.nomor_konsul}</div>}
                              {(kl.poli_asal || kl.poli_tujuan) && (
                                <div>
                                  {kl.poli_asal || "-"} → {kl.poli_tujuan || "-"}
                                </div>
                              )}
                              {kl.dokter_konsulen && (
                                <div>Dokter: {kl.dokter_konsulen}</div>
                              )}
                              {kl.hasil_konsul && (
                                <div className="text-slate-600 line-clamp-2">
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
                        <div className="mt-1 text-slate-500">
                          Tidak ada rujukan konsul internal
                        </div>
                      )}
                    </div>

                    <div className="border-t border-slate-200 pt-2">
                      <div className="font-bold uppercase text-teal-700">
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
                            <div className="mt-1 rounded border border-teal-200 bg-white p-1.5 space-y-0.5">
                              {penunjang.hasil_list.slice(0, 6).map((hl, hIdx) => (
                                <div key={hIdx} className="flex justify-between gap-2 text-[11px]">
                                  <span className="text-slate-600 truncate">{hl.parameter}</span>
                                  <span className="font-mono font-semibold text-slate-900 shrink-0">
                                    {hl.hasil} {hl.satuan}
                                  </span>
                                </div>
                              ))}
                              {penunjang.hasil_list.length > 6 && (
                                <div className="text-[10px] text-teal-700">
                                  +{penunjang.hasil_list.length - 6} hasil lainnya (klik Pratinjau)
                                </div>
                              )}
                            </div>
                          ) : penunjang.ringkasan_hasil ? (
                            <div className="mt-1 rounded border border-teal-200 bg-white p-1.5 text-[11px] text-slate-700 line-clamp-3">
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
                        <div className="mt-1 text-slate-500">
                          Tidak ada order / tagihan penunjang
                        </div>
                      )}
                    </div>
                  </div>

                  {/* 5. Rincian Biaya Pelayanan Pasien & Anti-Pending */}
                  <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 space-y-1.5">
                    <div className="font-bold uppercase text-amber-700">
                      5. Rincian Biaya Pelayanan Pasien
                    </div>
                    <div>
                      <span className="text-slate-400">No. Tagihan: </span>
                      <span className="font-mono text-slate-800">
                        {meta.no_tagihan_pdf || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">Diagnosa Rincian: </span>
                      <span className="font-mono font-semibold text-slate-900">
                        {meta.diagnosa_rincian_pdf || "-"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">Total RS: </span>
                      <span className="font-bold text-slate-900">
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

      {selected && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40">
          <div className="flex h-full w-full max-w-2xl flex-col bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">
                  Pratinjau Rekam Medis — {selected.no_sep}
                </h2>
                <p className="text-xs text-slate-500">
                  {selected.nama_pasien} • Status: {selected.status}{" "}
                  {selected.ocr_used ? "(OCR)" : ""}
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

            <div className="mt-4 flex-1 space-y-4 overflow-y-auto">
              {/* Catatan Anti-Pending Klaim */}
              {(selected.komponen_kurang.length > 0 ||
                (selected.extracted_metadata?.anti_pending_notes || []).length > 0) && (
                <div className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-xs">
                  <div className="font-bold uppercase text-amber-900">
                    Peringatan Anti-Pending Klaim BPJS
                  </div>
                  {selected.komponen_kurang.length > 0 && (
                    <ul className="mt-1.5 list-disc pl-4 text-rose-700 space-y-0.5">
                      {selected.komponen_kurang.map((k, idx) => (
                        <li key={idx}>{k}</li>
                      ))}
                    </ul>
                  )}
                  {(selected.extracted_metadata?.anti_pending_notes || []).length > 0 && (
                    <ul className="mt-1.5 list-disc pl-4 text-amber-800 space-y-0.5">
                      {selected.extracted_metadata?.anti_pending_notes?.map((n, idx) => (
                        <li key={idx}>{n}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {/* Sheet checklist 1-5 */}
              <div className="rounded-lg border border-slate-200 p-4">
                <div className="mb-2 text-xs font-bold uppercase text-slate-700">
                  Kelengkapan 5 Lembar Rekam Medis PDF
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {(selected.extracted_metadata?.sheets_found ||
                    SHEET_BADGES.map(([k, lbl]) => ({
                      key: k,
                      label: lbl,
                      present: Boolean(selected.sheet_checks?.[k]),
                      required: true,
                      detected_title: "",
                      pages: [],
                    }))).map((sf) => {
                    const optionalAbsent = !sf.present && sf.required === false;
                    return (
                      <div
                        key={sf.key}
                        className={`flex items-start gap-2 rounded-lg border px-2.5 py-2 text-xs ${
                          sf.present
                            ? "border-emerald-200 bg-emerald-50/70 text-emerald-900"
                            : optionalAbsent
                            ? "border-slate-200 bg-slate-50 text-slate-600"
                            : "border-rose-200 bg-rose-50/70 text-rose-900"
                        }`}
                      >
                        <span className="mt-0.5 font-bold">
                          {sf.present ? "✓" : optionalAbsent ? "—" : "✗"}
                        </span>
                        <div>
                          <div className="font-semibold">
                            {sf.label}{" "}
                            {optionalAbsent && (
                              <span className="font-normal text-[10px]">
                                (Tidak Diperlukan)
                              </span>
                            )}
                          </div>
                          {sf.detected_title && (
                            <div className="text-[11px] opacity-80">
                              Judul PDF: {sf.detected_title}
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

              {/* Detail 1-5 Structured Anti-Pending Data */}
              <div className="space-y-3 text-xs">
                <div className="rounded-lg border border-slate-200 p-4">
                  <div className="font-bold uppercase text-bpjs-700">
                    1. SEP (Surat Elegibilitas Peserta)
                  </div>
                  <dl className="mt-2 grid grid-cols-2 gap-2">
                    <div>
                      <dt className="text-slate-400">No. SEP</dt>
                      <dd className="font-mono font-semibold text-slate-900">
                        {selected.no_sep}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-400">Nama Pasien / RM</dt>
                      <dd className="font-semibold text-slate-900">
                        {selected.nama_pasien || "-"} (RM: {selected.no_rm || "-"})
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-400">DPJP</dt>
                      <dd className="text-slate-800">
                        {selected.extracted_metadata?.dokter_pdf || "-"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-400">Diagnosa Awal SEP</dt>
                      <dd className="font-mono font-semibold text-slate-900">
                        {selected.extracted_metadata?.diagnosa_sep_pdf || "-"}
                      </dd>
                    </div>
                  </dl>
                </div>

                <div className="rounded-lg border border-slate-200 p-4">
                  <div className="font-bold uppercase text-indigo-700">
                    2. Pengkajian Harian Pasien Rawat Jalan (Pengkajian Medis)
                  </div>
                  <div className="mt-2 space-y-3">
                    {(selected.extracted_metadata?.pengkajian_medis_list &&
                    selected.extracted_metadata.pengkajian_medis_list.length > 0
                      ? selected.extracted_metadata.pengkajian_medis_list
                      : [selected.extracted_metadata?.pengkajian_medis || {}]
                    ).map((sheet, sIdx, arr) => (
                      <div
                        key={sIdx}
                        className={arr.length > 1 ? "rounded-lg border border-indigo-100 bg-indigo-50/30 p-3" : ""}
                      >
                        {(arr.length > 1 || sheet.poli) && (
                          <div className="mb-1.5 flex items-center justify-between text-xs font-bold text-indigo-800">
                            <span>
                              {arr.length > 1 ? `Lembar ${sIdx + 1} • ` : ""}
                              Poli: {sheet.poli || selected.extracted_metadata?.poli_pdf || "-"}
                            </span>
                            {sheet.halaman ? (
                              <span className="font-normal text-slate-500">
                                Hal. {sheet.halaman}
                              </span>
                            ) : null}
                          </div>
                        )}
                        <dl className="space-y-1.5">
                          <div>
                            <dt className="font-semibold text-slate-600">Diagnosis (A)</dt>
                            <dd className="text-slate-900">
                              {sheet.diagnosis_a ||
                                selected.extracted_metadata?.diagnosa_pengkajian_pdf ||
                                "-"}
                            </dd>
                          </div>
                          <div>
                            <dt className="font-semibold text-slate-600">Subyektif (S)</dt>
                            <dd className="text-slate-800">{sheet.subyektif_s || "-"}</dd>
                          </div>
                          <div>
                            <dt className="font-semibold text-slate-600">Obyektif (O)</dt>
                            <dd className="text-slate-800">{sheet.obyektif_o || "-"}</dd>
                          </div>
                          <div>
                            <dt className="font-semibold text-slate-600">Rencana Terapi (P)</dt>
                            <dd className="text-slate-800">
                              {sheet.rencana_terapi_p || (
                                <span className="text-amber-700">Kosong</span>
                              )}
                            </dd>
                          </div>
                          <div>
                            <dt className="font-semibold text-slate-600">Instruksi (I)</dt>
                            <dd className="text-slate-800">{sheet.instruksi_i || "-"}</dd>
                          </div>
                          <div>
                            <dt className="font-semibold text-slate-600">Tindakan</dt>
                            <dd className="text-slate-800">
                              {sheet.tindakan ||
                                selected.extracted_metadata?.tindakan_pdf ||
                                "-"}
                            </dd>
                          </div>
                        </dl>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Full Hasil Penunjang table in Pratinjau (Item #6) */}
                {(selected.extracted_metadata?.penunjang_info?.hasil_list?.length ||
                  selected.extracted_metadata?.penunjang_info?.ringkasan_hasil) && (
                  <div className="rounded-lg border border-teal-200 bg-teal-50/40 p-4">
                    <div className="font-bold uppercase text-teal-800 mb-2">
                      Hasil Pemeriksaan Penunjang
                    </div>
                    {selected.extracted_metadata?.penunjang_info?.hasil_list &&
                    selected.extracted_metadata.penunjang_info.hasil_list.length > 0 ? (
                      <table className="w-full text-left text-xs">
                        <thead>
                          <tr className="border-b border-teal-200 text-teal-900">
                            <th className="py-1 pr-2">Pemeriksaan</th>
                            <th className="py-1 pr-2">Hasil</th>
                            <th className="py-1 pr-2">Satuan</th>
                            <th className="py-1">Nilai Normal</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-teal-100">
                          {selected.extracted_metadata.penunjang_info.hasil_list.map(
                            (h, idx) => (
                              <tr key={idx}>
                                <td className="py-1 pr-2 font-medium text-slate-800">
                                  {h.parameter}
                                </td>
                                <td className="py-1 pr-2 font-mono font-bold text-slate-900">
                                  {h.hasil}
                                </td>
                                <td className="py-1 pr-2 text-slate-600">{h.satuan}</td>
                                <td className="py-1 text-slate-500">{h.nilai_normal}</td>
                              </tr>
                            )
                          )}
                        </tbody>
                      </table>
                    ) : (
                      <p className="text-xs text-slate-800">
                        {selected.extracted_metadata?.penunjang_info?.ringkasan_hasil}
                      </p>
                    )}
                  </div>
                )}

                <div className="grid gap-3 sm:grid-cols-3">
                  <div className="rounded-lg border border-slate-200 p-3">
                    <div className="font-bold uppercase text-slate-700">
                      3. Lembar Konsultasi
                    </div>
                    <div className="mt-1.5 space-y-1 text-slate-700">
                      <div>
                        Status:{" "}
                        <strong>
                          {selected.extracted_metadata?.konsultasi_info?.ada
                            ? "Terlampir"
                            : selected.extracted_metadata?.konsultasi_info?.wajib
                            ? "Kurang (Wajib)"
                            : "Tidak Perlu"}
                        </strong>
                      </div>
                      {selected.extracted_metadata?.konsultasi_info?.nomor_konsul && (
                        <div>No: {selected.extracted_metadata.konsultasi_info.nomor_konsul}</div>
                      )}
                      {selected.extracted_metadata?.konsultasi_info?.poli_tujuan && (
                        <div>Tujuan: {selected.extracted_metadata.konsultasi_info.poli_tujuan}</div>
                      )}
                      {selected.extracted_metadata?.konsultasi_info?.dokter_konsulen && (
                        <div>Dokter: {selected.extracted_metadata.konsultasi_info.dokter_konsulen}</div>
                      )}
                    </div>
                  </div>

                  <div className="rounded-lg border border-slate-200 p-3">
                    <div className="font-bold uppercase text-slate-700">
                      4. Hasil Penunjang
                    </div>
                    <div className="mt-1.5 space-y-1 text-slate-700">
                      <div>
                        Status:{" "}
                        <strong>
                          {selected.extracted_metadata?.penunjang_info?.ada
                            ? "Terlampir"
                            : selected.extracted_metadata?.penunjang_info?.wajib
                            ? "Kurang (Wajib)"
                            : "Tidak Ada Order"}
                        </strong>
                      </div>
                      {selected.extracted_metadata?.penunjang_info?.jenis && (
                        <div>Jenis: {selected.extracted_metadata.penunjang_info.jenis}</div>
                      )}
                      {selected.extracted_metadata?.penunjang_info?.ket_klinis && (
                        <div>Klinis: {selected.extracted_metadata.penunjang_info.ket_klinis}</div>
                      )}
                    </div>
                  </div>

                  <div className="rounded-lg border border-slate-200 p-3">
                    <div className="font-bold uppercase text-slate-700">
                      5. Rincian Biaya
                    </div>
                    <div className="mt-1.5 space-y-1 text-slate-700">
                      <div>
                        No. Tagihan:{" "}
                        <span className="font-mono">
                          {selected.extracted_metadata?.no_tagihan_pdf || "-"}
                        </span>
                      </div>
                      <div>
                        Diagnosa:{" "}
                        <span className="font-mono font-semibold">
                          {selected.extracted_metadata?.diagnosa_rincian_pdf || "-"}
                        </span>
                      </div>
                      <div>
                        Total RS:{" "}
                        <strong className="text-slate-900">
                          {Number(selected.extracted_metadata?.total_biaya_pdf || 0) > 0
                            ? formatRupiah(Number(selected.extracted_metadata?.total_biaya_pdf))
                            : "-"}
                        </strong>
                      </div>
                      {selected.extracted_metadata?.rincian_items &&
                      selected.extracted_metadata.rincian_items.length > 0 ? (
                        <div className="pt-1 border-t border-slate-100 space-y-1">
                          <span className="font-semibold text-amber-800">
                            Rincian Item:
                          </span>
                          {selected.extracted_metadata.rincian_items.map((it, idx) => (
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
                                <span className="text-slate-800 leading-snug">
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
                      ) : selected.extracted_metadata?.rincian_items_summary ? (
                        <div className="pt-1 text-[11px] text-slate-700 border-t border-slate-100">
                          <span className="font-semibold text-amber-800">Rincian: </span>
                          {selected.extracted_metadata.rincian_items_summary}
                        </div>
                      ) : null}
                    </div>
                  </div>
                </div>
              </div>

              {selected.upload_batch_id && token && (
                <div className="h-96 overflow-hidden rounded-lg border border-slate-200">
                  <iframe
                    title="Pratinjau PDF Rekam Medis"
                    src={`${API_BASE_URL}/uploads/${selected.upload_batch_id}/file?token=${encodeURIComponent(
                      token
                    )}`}
                    className="h-full w-full"
                  />
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
