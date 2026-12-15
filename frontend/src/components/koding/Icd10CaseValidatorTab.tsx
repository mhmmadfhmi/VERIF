"use client";

import React, { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, CheckCircle2, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { Card, QueryErrorState } from "@/components/ui/Primitives";

export interface CaseInputRow {
  diagnosis_text: string;
  code: string;
}

interface CaseResultRow {
  index: number;
  mode: string;
  teks_diagnosa: string;
  kode_otomatis: string | null;
  judul_kode: string | null;
  paired_asterisk?: string;
  catatan_koder?: string;
  status: string;
  alasan: string;
  ekstraksi?: {
    lead_term: string;
    modifiers: string[];
    provider: string;
    confidence: number;
  };
  alternatif?: Array<{ kode: string; judul: string; skor?: number }>;
  subkode_tersedia?: Array<{ kode: string; judul: string; skor?: number }>;
  halaman_pdf?: { vol1: number | null; vol3: number | null };
}

interface ValidateCaseResponse {
  status_kasus: string;
  kode_terkumpul: string[];
  konflik_excludes: Array<{
    kode_sumber: string;
    kode_konflik: string;
    aturan: string;
    teks_asli: string;
  }>;
  isu_dagger_asterisk: Array<{
    kode: string;
    jenis: string;
    pasangan_diperlukan: string;
    alasan: string;
  }>;
  saran_kode_gabungan: Array<{
    kode_gabungan: string;
    judul: string;
    dari_kode: string[];
    sumber_aturan: string;
  }>;
  hasil: CaseResultRow[];
}

const PRESETS: Array<{ label: string; rows: CaseInputRow[] }> = [
  {
    label: "DM tipe 2 dg retinopati",
    rows: [
      { diagnosis_text: "DM tipe 2 dg retinopati", code: "" },
      { diagnosis_text: "", code: "H36.0" },
    ],
  },
  {
    label: "HT + Stroke (konflik Excludes)",
    rows: [
      { diagnosis_text: "HT", code: "" },
      { diagnosis_text: "Stroke infark serebri", code: "I63.9" },
    ],
  },
  {
    label: "TB paru BTA+ & ISPA",
    rows: [
      { diagnosis_text: "TB paru BTA+", code: "" },
      { diagnosis_text: "ISPA akut", code: "" },
    ],
  },
  {
    label: "Kode 3 karakter (E11)",
    rows: [{ diagnosis_text: "", code: "E11" }],
  },
];

function getStatusBadgeMeta(status: string) {
  if (status === "VALID") {
    return {
      cls: "border-emerald-200 bg-emerald-50 text-emerald-800",
      Icon: CheckCircle2,
      label: "VALID",
    };
  }
  if (status === "PERLU_REVIEW" || status === "KURANG_SPESIFIK") {
    return {
      cls: "border-amber-300 bg-amber-50 text-amber-800",
      Icon: AlertTriangle,
      label: status,
    };
  }
  return {
    cls: "border-rose-300 bg-rose-50 text-rose-800",
    Icon: AlertCircle,
    label: status,
  };
}

export function Icd10CaseValidatorTab({
  seedRows,
  seedLabel,
  onClearSeed,
  onOpenCodeInDict,
}: {
  seedRows?: CaseInputRow[] | null;
  seedLabel?: string;
  onClearSeed?: () => void;
  onOpenCodeInDict: (kode: string) => void;
}) {
  const [rows, setRows] = useState<CaseInputRow[]>([
    { diagnosis_text: "", code: "" },
  ]);
  const [formErr, setFormErr] = useState("");
  const [caseResult, setCaseResult] = useState<ValidateCaseResponse | null>(null);

  const validateMutation = useMutation({
    mutationFn: (items: CaseInputRow[]) =>
      apiFetch<ValidateCaseResponse>("/koding/icd10-who/validate-case", {
        method: "POST",
        body: JSON.stringify({ items }),
      }),
    onSuccess: (res) => {
      setFormErr("");
      setCaseResult(res);
    },
  });

  useEffect(() => {
    if (seedRows && seedRows.length > 0) {
      setRows(seedRows);
      setFormErr("");
      validateMutation.mutate(seedRows);
      onClearSeed?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seedRows]);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = rows
      .map((r) => ({
        diagnosis_text: r.diagnosis_text.trim(),
        code: r.code.trim().toUpperCase(),
      }))
      .filter((r) => r.diagnosis_text || r.code);

    if (cleaned.length === 0) {
      setFormErr("Isi minimal satu teks diagnosa atau kode ICD-10 sebelum memeriksa.");
      return;
    }
    setFormErr("");
    validateMutation.mutate(cleaned);
  }

  const summaryMeta = caseResult
    ? getStatusBadgeMeta(caseResult.status_kasus)
    : null;

  return (
    <div className="grid min-w-0 grid-cols-1 gap-4 xl:grid-cols-12">
      <Card className="min-w-0 space-y-4 p-4 sm:p-5 xl:col-span-5">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 shrink-0 text-bpjs-700" aria-hidden="true" />
            <h2 className="text-sm font-bold text-slate-900 sm:text-base">
              Daftar Diagnosa Kasus
            </h2>
          </div>
          <p className="text-xs text-slate-600">
            Isi teks diagnosa dokter atau masukkan kode ICD-10 langsung untuk memeriksa
            spesifisitas Volume 1, aturan Excludes, kode gabungan, dan pasangan dagger/asterisk.
            {seedLabel ? ` (Dimuat dari ${seedLabel})` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs font-medium text-slate-600">Contoh sampel:</span>
          {PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => {
                setRows(p.rows.map((r) => ({ ...r })));
                setFormErr("");
              }}
              className="min-h-[36px] rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 sm:min-h-0"
            >
              {p.label}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="space-y-3" noValidate>
          <div className="space-y-2.5">
            {rows.map((row, idx) => (
              <div
                key={idx}
                className="grid grid-cols-1 gap-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3 sm:grid-cols-12 sm:items-end"
              >
                <div className="min-w-0 sm:col-span-7">
                  <label
                    htmlFor={`case-diag-${idx}`}
                    className="block text-xs font-semibold text-slate-700"
                  >
                    Teks Diagnosa #{idx + 1}
                  </label>
                  <input
                    id={`case-diag-${idx}`}
                    type="text"
                    value={row.diagnosis_text}
                    onChange={(e) => {
                      const next = [...rows];
                      next[idx] = { ...next[idx], diagnosis_text: e.target.value };
                      setRows(next);
                    }}
                    placeholder="Contoh: DM tipe 2 dg retinopati"
                    className="mt-1 min-h-[44px] w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 sm:min-h-[36px]"
                  />
                </div>
                <div className="min-w-0 sm:col-span-3">
                  <label
                    htmlFor={`case-code-${idx}`}
                    className="block text-xs font-semibold text-slate-700"
                  >
                    Kode (opsional)
                  </label>
                  <input
                    id={`case-code-${idx}`}
                    type="text"
                    value={row.code}
                    onChange={(e) => {
                      const next = [...rows];
                      next[idx] = {
                        ...next[idx],
                        code: e.target.value.toUpperCase(),
                      };
                      setRows(next);
                    }}
                    placeholder="E11.3"
                    className="mt-1 min-h-[44px] w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs font-bold uppercase tabular-nums text-slate-900 sm:min-h-[36px]"
                  />
                </div>
                <div className="flex justify-end sm:col-span-2">
                  <button
                    type="button"
                    aria-label={`Hapus baris diagnosa ${idx + 1}`}
                    onClick={() => {
                      if (rows.length > 1) {
                        setRows(rows.filter((_, rIdx) => rIdx !== idx));
                      } else {
                        setRows([{ diagnosis_text: "", code: "" }]);
                      }
                    }}
                    className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-rose-50 hover:text-rose-700 sm:min-h-[36px] sm:min-w-[36px]"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            ))}
          </div>

          {formErr && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
            >
              {formErr}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 pt-1">
            <button
              type="button"
              onClick={() =>
                setRows([...rows, { diagnosis_text: "", code: "" }])
              }
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:min-h-[36px] sm:py-1.5"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Tambah Baris
            </button>
            <button
              type="button"
              onClick={() => {
                setRows([{ diagnosis_text: "", code: "" }]);
                setCaseResult(null);
                setFormErr("");
              }}
              className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:min-h-[36px] sm:py-1.5"
            >
              Kosongkan
            </button>
            <button
              type="submit"
              disabled={validateMutation.isPending}
              className="ml-auto inline-flex min-h-[44px] items-center gap-1.5 rounded-lg bg-bpjs-600 px-4 py-2 text-xs font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-[36px] sm:py-1.5"
            >
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              {validateMutation.isPending ? "Memeriksa..." : "Periksa Kasus"}
            </button>
          </div>
        </form>
      </Card>

      <Card className="min-w-0 space-y-4 p-4 sm:p-5 xl:col-span-7">
        <div className="border-b border-slate-200 pb-3">
          <h2 className="text-sm font-bold text-slate-900 sm:text-base">
            Hasil Verifikasi Kaidah ICD-10
          </h2>
        </div>

        {validateMutation.isPending ? (
          <div className="py-10 text-center text-sm text-slate-600">
            Menormalisasi istilah, menelusuri Indeks Volume 3, dan memverifikasi aturan Volume 1...
          </div>
        ) : validateMutation.isError ? (
          <QueryErrorState
            title="Pemeriksaan kasus gagal"
            error={validateMutation.error}
            onRetry={() => validateMutation.mutate(rows)}
          />
        ) : !caseResult || !summaryMeta ? (
          <div className="py-10 text-center">
            <h3 className="text-sm font-bold text-slate-900">
              Belum ada pemeriksaan kasus
            </h3>
            <p className="mx-auto mt-1 max-w-md text-xs text-slate-600">
              Isi minimal satu teks diagnosa atau kode ICD-10 di panel kiri, lalu tekan{" "}
              <strong>Periksa Kasus</strong> untuk melihat rekomendasi kode dan validasi
              kaidah Volume 1.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            <div
              className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3.5 ${summaryMeta.cls}`}
            >
              <div className="min-w-0 space-y-0.5">
                <div className="text-xs font-bold">
                  Status Kasus: {caseResult.status_kasus}
                </div>
                <div className="font-mono text-xs tabular-nums">
                  Kode terkumpul:{" "}
                  {caseResult.kode_terkumpul.length > 0
                    ? caseResult.kode_terkumpul.join(", ")
                    : "belum ada"}
                </div>
              </div>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border bg-white/80 px-2.5 py-0.5 text-xs font-bold ${summaryMeta.cls}`}
              >
                <summaryMeta.Icon className="h-3.5 w-3.5" aria-hidden="true" />
                {summaryMeta.label}
              </span>
            </div>

            {(caseResult.saran_kode_gabungan.length > 0 ||
              caseResult.konflik_excludes.length > 0 ||
              caseResult.isu_dagger_asterisk.length > 0) && (
              <div className="space-y-2 rounded-xl border border-amber-300 bg-amber-50/80 p-3.5 text-xs text-amber-900">
                <h3 className="font-bold">
                  Konflik, Saran Kode Gabungan &amp; Aturan Pasangan Kasus
                </h3>
                <ul className="list-disc space-y-1.5 pl-4">
                  {caseResult.saran_kode_gabungan.map((cb, idx) => (
                    <li key={`cb-${idx}`} className="space-x-2">
                      <span>
                        Kode gabungan disarankan:{" "}
                        <strong className="font-mono">{cb.kode_gabungan}</strong> (
                        {cb.judul}). {cb.sumber_aturan}
                      </span>
                      <button
                        type="button"
                        onClick={() => onOpenCodeInDict(cb.kode_gabungan)}
                        className="inline-flex rounded border border-amber-400 bg-white px-2 py-0.5 font-semibold text-amber-900 hover:bg-amber-100"
                      >
                        Lihat Vol. 1 {cb.kode_gabungan}
                      </button>
                    </li>
                  ))}
                  {caseResult.konflik_excludes.map((ex, idx) => (
                    <li key={`ex-${idx}`}>
                      Excludes{" "}
                      <strong className="font-mono">{ex.kode_sumber}</strong> vs{" "}
                      <strong className="font-mono">{ex.kode_konflik}</strong>:{" "}
                      {ex.teks_asli}
                    </li>
                  ))}
                  {caseResult.isu_dagger_asterisk.map((da, idx) => (
                    <li key={`da-${idx}`}>{da.alasan}</li>
                  ))}
                </ul>
              </div>
            )}

            <ol className="space-y-2.5">
              {caseResult.hasil.map((resRow) => {
                const rowMeta = getStatusBadgeMeta(resRow.status);
                const alts =
                  resRow.alternatif && resRow.alternatif.length > 0
                    ? resRow.alternatif
                    : resRow.subkode_tersedia || [];
                return (
                  <li
                    key={resRow.index}
                    className="space-y-2 rounded-xl border border-slate-200 bg-white p-3.5 text-xs"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded-md border border-bpjs-500/30 bg-bpjs-100 px-2 py-0.5 font-mono text-xs font-bold tabular-nums text-bpjs-900">
                            {resRow.kode_otomatis || "TANPA KODE"}
                          </span>
                          {resRow.judul_kode && (
                            <span className="font-semibold text-slate-900">
                              {resRow.judul_kode}
                            </span>
                          )}
                        </div>
                        {resRow.teks_diagnosa && (
                          <div className="text-slate-600">
                            Input: &quot;{resRow.teks_diagnosa}&quot;
                          </div>
                        )}
                      </div>
                      <span
                        className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${rowMeta.cls}`}
                      >
                        <rowMeta.Icon className="h-3 w-3" aria-hidden="true" />
                        {rowMeta.label}
                      </span>
                    </div>

                    <p className="leading-relaxed text-slate-700">{resRow.alasan}</p>

                    {(resRow.halaman_pdf?.vol1 || resRow.halaman_pdf?.vol3 || resRow.catatan_koder) && (
                      <div className="space-y-1 border-t border-slate-100 pt-2 text-[11px] text-slate-600">
                        {(resRow.halaman_pdf?.vol1 || resRow.halaman_pdf?.vol3) && (
                          <div className="font-mono tabular-nums">
                            Halaman PDF: Vol.1 hal.{" "}
                            {resRow.halaman_pdf.vol1 ?? "-"}, Vol.3 hal.{" "}
                            {resRow.halaman_pdf.vol3 ?? "-"}
                          </div>
                        )}
                        {resRow.catatan_koder && (
                          <div>Catatan Vol. 1: {resRow.catatan_koder}</div>
                        )}
                      </div>
                    )}

                    {alts.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {alts.slice(0, 5).map((alt) => (
                          <button
                            key={alt.kode}
                            type="button"
                            onClick={() => onOpenCodeInDict(alt.kode)}
                            className="min-h-[36px] rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-bpjs-50 hover:text-bpjs-900 sm:min-h-0"
                          >
                            Lihat Vol. 1{" "}
                            <span className="font-mono">{alt.kode}</span>
                            {typeof alt.skor === "number"
                              ? ` (skor ${alt.skor.toFixed(2)})`
                              : ""}
                          </button>
                        ))}
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
          </div>
        )}
      </Card>
    </div>
  );
}
