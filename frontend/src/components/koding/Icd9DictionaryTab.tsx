"use client";

import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, CheckCircle2, RefreshCw, Search } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { Card, QueryErrorState } from "@/components/ui/Primitives";

interface Icd9Meta {
  chapters: number;
  categories: number;
  codes: number;
  excludes_rules: number;
  index_terms: number;
  source_mode: string;
  source_note: string;
}

interface Icd9TabularItem {
  kode: string;
  kategori_2: string;
  judul: string;
  includes_text?: string;
  halaman_pdf?: number | null;
}

interface Icd9IndexItem {
  id: number;
  main_term_text?: string;
  teks: string;
  kode_ref?: string;
  see?: string;
  see_also?: string;
  halaman_pdf?: number | null;
}

interface Icd9CodeDetail {
  kode: string;
  kategori_2: string;
  judul: string;
  parent?: string | null;
  includes_text?: string;
  excludes_text?: string;
  catatan?: string;
  halaman_pdf?: number | null;
  chapter: { nomor: string; judul: string; rentang: string };
  category_title: string;
  children: Array<{
    kode: string;
    judul: string;
    halaman_pdf?: number | null;
  }>;
}

const SAMPLE_QUERIES = [
  "50.12",
  "47.01",
  "93.35",
  "93.83",
  "88.78",
  "Appendectomy",
  "Biopsy",
  "Tonsillectomy",
];

export function Icd9DictionaryTab({
  canEdit,
  initialCode,
  onClearInitialCode,
  isEditingSep,
  onUseCodeInEditor,
}: {
  canEdit: boolean;
  initialCode?: string | null;
  onClearInitialCode?: () => void;
  isEditingSep?: boolean;
  onUseCodeInEditor?: (kode: string, deskripsi: string) => void;
}) {
  const queryClient = useQueryClient();
  const [queryInput, setQueryInput] = useState(initialCode?.trim() || "93");
  const [appliedQuery, setAppliedQuery] = useState(initialCode?.trim() || "93");
  const [selectedCode, setSelectedCode] = useState(initialCode?.trim().toUpperCase() || "");
  const [syncNotice, setSyncNotice] = useState("");
  const [syncErr, setSyncErr] = useState("");

  useEffect(() => {
    if (initialCode && initialCode.trim()) {
      const clean = initialCode.trim().toUpperCase();
      setQueryInput(clean);
      setAppliedQuery(clean);
      setSelectedCode(clean);
      onClearInitialCode?.();
    }
  }, [initialCode, onClearInitialCode]);

  const { data: meta } = useQuery<Icd9Meta>({
    queryKey: ["icd9-db-meta"],
    queryFn: () => apiFetch<Icd9Meta>("/koding/icd9/meta"),
  });

  const {
    data: searchRes,
    isFetching: searching,
    isError: searchIsError,
    error: searchError,
    refetch: refetchSearch,
  } = useQuery<{ tabular: Icd9TabularItem[]; index: Icd9IndexItem[] }>({
    queryKey: ["icd9-db-search", appliedQuery],
    enabled: appliedQuery.trim().length > 0,
    queryFn: () =>
      apiFetch<{ tabular: Icd9TabularItem[]; index: Icd9IndexItem[] }>(
        `/koding/icd9/search?q=${encodeURIComponent(appliedQuery.trim())}`
      ),
  });

  useEffect(() => {
    if (!selectedCode && searchRes?.tabular?.length) {
      setSelectedCode(searchRes.tabular[0].kode);
    }
  }, [searchRes, selectedCode]);

  const {
    data: detail,
    isFetching: loadingDetail,
    isError: detailIsError,
    error: detailError,
    refetch: refetchDetail,
  } = useQuery<Icd9CodeDetail>({
    queryKey: ["icd9-db-lookup", selectedCode],
    enabled: selectedCode.trim().length > 0,
    queryFn: () =>
      apiFetch<Icd9CodeDetail>(
        `/koding/icd9/lookup?code=${encodeURIComponent(selectedCode.trim())}`
      ),
  });

  const syncMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ imported: number; icd9_total: number }>(
        "/koding/icd9/sync-to-reference",
        {
          method: "POST",
          body: JSON.stringify({ replace_existing: false }),
        }
      ),
    onSuccess: (res) => {
      setSyncErr("");
      setSyncNotice(
        `${res.imported.toLocaleString("id-ID")} kode ICD-9-CM berhasil disinkronkan ke Kamus Referensi DB.`
      );
      queryClient.invalidateQueries({ queryKey: ["icd-dict-stats"] });
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
    },
    onError: (err: unknown) => {
      setSyncNotice("");
      setSyncErr(
        err instanceof Error
          ? err.message
          : "Gagal menyinkronkan kamus ICD-9-CM ke database referensi."
      );
    },
  });

  function runSearch(term: string, autoCode = "") {
    const clean = term.trim();
    if (!clean) return;
    setQueryInput(clean);
    setAppliedQuery(clean);
    setSelectedCode(autoCode.trim().toUpperCase());
  }

  return (
    <div className="min-w-0 space-y-4">
      <Card className="min-w-0 p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="min-w-0 space-y-1">
            <div className="flex items-center gap-2">
              <BookOpen className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
              <h2 className="text-sm font-bold text-slate-900 sm:text-base">
                Kamus Resmi ICD-9-CM (Index to Procedures &amp; Tabular List)
              </h2>
            </div>
            <p className="text-xs text-slate-600">
              {meta ? (
                <>
                  Aktif:{" "}
                  <strong className="tabular-nums text-slate-900">
                    {meta.codes.toLocaleString("id-ID")}
                  </strong>{" "}
                  kode Tabular,{" "}
                  <strong className="tabular-nums text-slate-900">
                    {meta.index_terms.toLocaleString("id-ID")}
                  </strong>{" "}
                  entri Indeks Alfabetis, dan{" "}
                  <strong className="tabular-nums text-slate-900">
                    {meta.excludes_rules.toLocaleString("id-ID")}
                  </strong>{" "}
                  aturan Excludes ({meta.source_note || meta.source_mode}).
                </>
              ) : (
                "Memuat metadata kamus ICD-9-CM..."
              )}
            </p>
          </div>
          {canEdit && (
            <button
              type="button"
              disabled={syncMutation.isPending}
              onClick={() => syncMutation.mutate()}
              className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-lg border border-emerald-600 bg-white px-3.5 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-50 disabled:opacity-50 sm:min-h-[36px] sm:py-1.5"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${syncMutation.isPending ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              {syncMutation.isPending
                ? "Menyinkronkan..."
                : "Sinkronkan ke Referensi DB"}
            </button>
          )}
        </div>

        {syncErr && (
          <div
            role="alert"
            className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
          >
            {syncErr}
          </div>
        )}
        {syncNotice && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{syncNotice}</span>
          </div>
        )}
      </Card>

      <Card className="min-w-0 p-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            runSearch(queryInput);
          }}
          className="space-y-3"
        >
          <label
            htmlFor="icd9-dict-query"
            className="block text-xs font-semibold text-slate-700"
          >
            Cari kode ICD-9-CM atau nama tindakan (Index to Procedures &amp; Tabular List)
          </label>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="relative min-w-0 flex-1">
              <Search
                className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-600 sm:top-2.5"
                aria-hidden="true"
              />
              <input
                id="icd9-dict-query"
                type="search"
                value={queryInput}
                onChange={(e) => setQueryInput(e.target.value)}
                placeholder="Contoh: 50.12, 47.01, 93.35, Appendectomy, Biopsy, Audiometry"
                className="min-h-[44px] w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 sm:min-h-[38px] sm:py-1.5"
              />
            </div>
            <button
              type="submit"
              disabled={!queryInput.trim() || searching}
              className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-lg bg-emerald-700 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-800 disabled:opacity-50 sm:min-h-[38px] sm:py-1.5"
            >
              <Search className="h-4 w-4" aria-hidden="true" />
              Cari Kamus ICD-9
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="font-medium text-slate-600">Contoh cepat:</span>
            {SAMPLE_QUERIES.map((sq) => (
              <button
                key={sq}
                type="button"
                onClick={() => runSearch(sq)}
                className="min-h-[36px] rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 font-mono text-xs font-semibold text-slate-700 hover:bg-slate-100 sm:min-h-0"
              >
                {sq}
              </button>
            ))}
          </div>
        </form>
      </Card>

      {!appliedQuery ? (
        <Card className="p-6 text-center">
          <h3 className="text-base font-bold text-slate-900">
            Telusuri Kamus ICD-9-CM (PDF Resmi 470 Halaman)
          </h3>
          <p className="mx-auto mt-1 max-w-xl text-sm text-slate-600">
            Masukkan kode tindakan seperti{" "}
            <code className="font-mono font-semibold">50.12</code> atau nama
            tindakan seperti{" "}
            <code className="font-mono font-semibold">Appendectomy</code> untuk
            melihat hierarki sub-term Indeks Alfabetis, catatan Includes/Excludes,
            Code also, dan rujukan halaman PDF.
          </p>
        </Card>
      ) : searching ? (
        <Card className="p-6 text-center text-sm text-slate-600">
          Mencari entri Tabular List dan Index to Procedures ICD-9-CM...
        </Card>
      ) : searchIsError ? (
        <QueryErrorState
          title="Pencarian kamus ICD-9-CM gagal"
          error={searchError}
          onRetry={() => refetchSearch()}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="min-w-0 space-y-4 lg:col-span-5">
            <Card className="min-w-0 overflow-hidden">
              <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5">
                <h3 className="text-xs font-bold uppercase tracking-wide text-slate-700">
                  Hasil Tabular List ({searchRes?.tabular.length ?? 0})
                </h3>
              </div>
              {!searchRes?.tabular.length ? (
                <div className="p-4 text-xs text-slate-600">
                  Tidak ada kode Tabular yang cocok untuk &quot;{appliedQuery}&quot;.
                </div>
              ) : (
                <ul className="max-h-72 divide-y divide-slate-100 overflow-y-auto">
                  {searchRes.tabular.map((item) => {
                    const active = selectedCode === item.kode.toUpperCase();
                    return (
                      <li key={item.kode}>
                        <button
                          type="button"
                          onClick={() => setSelectedCode(item.kode)}
                          className={`flex min-h-[44px] w-full items-start justify-between gap-2 px-4 py-2.5 text-left text-xs transition-colors ${
                            active
                              ? "bg-emerald-50 text-emerald-950"
                              : "bg-white text-slate-800 hover:bg-slate-50"
                          }`}
                        >
                          <div className="min-w-0 flex-1 break-words">
                            <span className="mr-1.5 font-mono font-bold tabular-nums text-emerald-800">
                              {item.kode}
                            </span>
                            <span>{item.judul}</span>
                          </div>
                          <span className="shrink-0 font-mono text-[11px] tabular-nums text-slate-600">
                            hal. {item.halaman_pdf ?? "-"}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </Card>

            <Card className="min-w-0 overflow-hidden">
              <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5">
                <h3 className="text-xs font-bold uppercase tracking-wide text-slate-700">
                  Hasil Indeks Alfabetis ({searchRes?.index.length ?? 0})
                </h3>
              </div>
              {!searchRes?.index.length ? (
                <div className="p-4 text-xs text-slate-600">
                  Tidak ada entri Index to Procedures yang cocok.
                </div>
              ) : (
                <ul className="max-h-72 divide-y divide-slate-100 overflow-y-auto">
                  {searchRes.index.map((item) => {
                    const badgeLabel =
                      item.kode_ref ||
                      (item.see ? `see ${item.see}` : item.see_also ? `see also ${item.see_also}` : "-");
                    return (
                      <li key={item.id}>
                        <button
                          type="button"
                          onClick={() => {
                            if (item.kode_ref) {
                              setSelectedCode(item.kode_ref);
                            } else if (item.see) {
                              runSearch(item.see);
                            } else if (item.see_also) {
                              runSearch(item.see_also);
                            }
                          }}
                          className="flex min-h-[44px] w-full items-start justify-between gap-2 bg-white px-4 py-2.5 text-left text-xs text-slate-800 hover:bg-slate-50"
                        >
                          <span className="min-w-0 flex-1 break-words">
                            {item.main_term_text ? (
                              <strong className="text-slate-900">
                                {item.main_term_text}
                              </strong>
                            ) : null}
                            {item.main_term_text ? " > " : ""}
                            {item.teks}
                          </span>
                          <span className="shrink-0 rounded-md border border-slate-200 bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-bold tabular-nums text-slate-800">
                            {badgeLabel}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </Card>
          </div>

          <div className="min-w-0 lg:col-span-7">
            {!selectedCode ? (
              <Card className="p-6 text-center">
                <h3 className="text-sm font-bold text-slate-900">
                  Detail Kode Tabular ICD-9-CM
                </h3>
                <p className="mt-1 text-xs text-slate-600">
                  Pilih salah satu kode di daftar kiri untuk memeriksa catatan
                  Includes, Excludes, Code also, dan subkode 4-digit.
                </p>
              </Card>
            ) : loadingDetail ? (
              <Card className="p-6 text-center text-sm text-slate-600">
                Memuat detail kode Tabular ({selectedCode})...
              </Card>
            ) : detailIsError ? (
              <QueryErrorState
                title={`Gagal memuat detail kode ${selectedCode}`}
                error={detailError}
                onRetry={() => refetchDetail()}
              />
            ) : detail ? (
              <Card className="min-w-0 space-y-4 p-4 sm:p-5">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-3">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-md border border-emerald-500/30 bg-emerald-100 px-2.5 py-0.5 font-mono text-sm font-bold tabular-nums text-emerald-950">
                        {detail.kode}
                      </span>
                      <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
                        Kategori {detail.kategori_2}: {detail.category_title}
                      </span>
                    </div>
                    <h3 className="text-base font-bold text-slate-900">
                      {detail.judul}
                    </h3>
                    <p className="text-xs text-slate-600">
                      Chapter {detail.chapter.nomor} ({detail.chapter.rentang}):{" "}
                      {detail.chapter.judul}
                    </p>
                  </div>
                  {isEditingSep && onUseCodeInEditor && (
                    <button
                      type="button"
                      onClick={() => onUseCodeInEditor(detail.kode, detail.judul)}
                      className="min-h-[44px] shrink-0 rounded-lg bg-emerald-700 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-800 sm:min-h-[36px] sm:py-1.5"
                    >
                      + Pakai ke Editor SEP
                    </button>
                  )}
                </div>

                <dl className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <dt className="font-semibold text-slate-600">Kode Induk / Kategori</dt>
                    <dd className="mt-1 font-semibold text-slate-900">
                      {detail.parent ? `Subkode dari ${detail.parent}` : `Kategori ${detail.kategori_2}`}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <dt className="font-semibold text-slate-600">Rujukan Halaman PDF</dt>
                    <dd className="mt-1 font-mono font-semibold tabular-nums text-slate-900">
                      ICD 9 CM.pdf halaman {detail.halaman_pdf ?? "-"}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-white p-3 sm:col-span-2">
                    <dt className="font-semibold text-slate-600">Includes</dt>
                    <dd className="mt-1 whitespace-pre-line leading-relaxed text-slate-800">
                      {detail.includes_text || "Tidak ada catatan Includes."}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-white p-3 sm:col-span-2">
                    <dt className="font-semibold text-slate-600">Excludes</dt>
                    <dd className="mt-1 whitespace-pre-line leading-relaxed text-slate-800">
                      {detail.excludes_text || "Tidak ada catatan Excludes."}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-white p-3 sm:col-span-2">
                    <dt className="font-semibold text-slate-600">Code also / Catatan Koder</dt>
                    <dd className="mt-1 leading-relaxed text-slate-800">
                      {detail.catatan || "Tidak ada catatan tambahan."}
                    </dd>
                  </div>
                </dl>

                {detail.children && detail.children.length > 0 && (
                  <div className="space-y-2 border-t border-slate-200 pt-3">
                    <h4 className="text-xs font-bold uppercase tracking-wide text-slate-700">
                      Subkode 4-Digit ({detail.children.length})
                    </h4>
                    <div className="flex flex-wrap gap-2">
                      {detail.children.map((ch) => (
                        <button
                          key={ch.kode}
                          type="button"
                          onClick={() => setSelectedCode(ch.kode)}
                          className="min-h-[36px] rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-left text-xs text-slate-800 hover:bg-emerald-50 hover:text-emerald-950"
                        >
                          <span className="font-mono font-bold tabular-nums text-emerald-800">
                            {ch.kode}
                          </span>{" "}
                          <span>{ch.judul}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </Card>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}
