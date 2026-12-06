"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Check, Download, Pencil, Search, Sparkles, Tag, Trash2, UploadCloud, X } from "lucide-react";
import { API_BASE_URL, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { Card } from "@/components/ui/Primitives";

interface DiagnosaRow {
  poli: string;
  diagnosa: string;
  icd10: string;
  deskripsi_icd10?: string;
}

interface TindakanRow {
  poli: string;
  tindakan: string;
  icd9: string;
  deskripsi_icd9?: string;
}

interface KodingItem {
  id: number;
  periode: string;
  tgl_sep?: string;
  no_sep: string;
  is_konsul: boolean;
  poliklinik: string[];
  diagnosa_rows: DiagnosaRow[];
  tindakan_rows: TindakanRow[];
}

interface DictStats {
  total_icd10: number;
  total_icd9: number;
  total_im: number;
  sources: string[];
}

interface DictSearchItem {
  id: number;
  sistem: string;
  kode: string;
  deskripsi: string;
  is_im: boolean;
  sumber_file: string;
}

export default function KodingPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const canEdit = user?.role === "admin";
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");
  const hasActiveFilter = Boolean(appliedSearch || tanggalAwal || tanggalAkhir);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draftDiagnosa, setDraftDiagnosa] = useState<DiagnosaRow[]>([]);
  const [draftTindakan, setDraftTindakan] = useState<TindakanRow[]>([]);
  const [activeField, setActiveField] = useState<{
    type: "icd10" | "icd9";
    index: number;
  } | null>(null);
  const [saveErr, setSaveErr] = useState("");
  const [saveSuccess, setSaveSuccess] = useState("");
  const [exporting, setExporting] = useState(false);

  // Kamus ICD state
  const [showDictPanel, setShowDictPanel] = useState(false);
  const [dictFile, setDictFile] = useState<File | null>(null);
  const [dictSistem, setDictSistem] = useState("AUTO");
  const [replaceExisting, setReplaceExisting] = useState(false);
  const [dictMsg, setDictMsg] = useState("");
  const [dictErr, setDictErr] = useState("");
  const [dictQuery, setDictQuery] = useState("");
  const [dictFilterSys, setDictFilterSys] = useState("ALL");

  const { data: dictStats } = useQuery<DictStats>({
    queryKey: ["icd-dict-stats"],
    queryFn: () => apiFetch<DictStats>("/koding/icd-dictionary/stats"),
  });

  const { data: aiStatus } = useQuery<{
    configured: boolean;
    model: string;
    cache_count: number;
  }>({
    queryKey: ["koding-ai-status"],
    queryFn: () => apiFetch("/koding/ai-status"),
  });

  const aiBatchMutation = useMutation({
    mutationFn: (opts?: {
      check_id?: number;
      check_ids?: number[];
      overwrite_existing?: boolean;
    }) =>
      apiFetch<{
        patients_scanned: number;
        patients_updated: number;
        icd10_filled: number;
        icd9_filled: number;
        unique_terms_sent: number;
        cache_hits: number;
        tokens_used: number;
      }>("/koding/ai-batch", {
        method: "POST",
        body: JSON.stringify({
          periode: null,
          tanggal_awal: opts?.check_id ? null : tanggalAwal || null,
          tanggal_akhir: opts?.check_id ? null : tanggalAkhir || null,
          check_id: opts?.check_id ?? null,
          check_ids: opts?.check_ids ?? null,
          overwrite_existing: Boolean(opts?.overwrite_existing),
        }),
      }),
    onSuccess: (res) => {
      setSaveErr("");
      setSaveSuccess(
        res.patients_updated === 0 &&
          res.unique_terms_sent === 0 &&
          res.cache_hits === 0
          ? `Semua kode ICD-10 & ICD-9 pada ${res.patients_scanned} pasien sudah terisi — AI dilewati (0 token).`
          : `Auto-Koding AI selesai: ${res.patients_updated}/${res.patients_scanned} pasien diperbarui ` +
              `(ICD-10 +${res.icd10_filled}, ICD-9 +${res.icd9_filled}, ` +
              `cache ${res.cache_hits}, token ${res.tokens_used}).`
      );
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    },
    onError: (err: unknown) => {
      setSaveSuccess("");
      setSaveErr(
        err instanceof Error ? err.message : "Gagal menjalankan Auto-Koding AI."
      );
    },
  });

  const { data: dictSearchRes, isFetching: dictSearching } = useQuery<{
    items: DictSearchItem[];
  }>({
    queryKey: ["icd-dict-search", dictQuery, dictFilterSys],
    enabled: dictQuery.trim().length >= 2,
    queryFn: () =>
      apiFetch<{ items: DictSearchItem[] }>(
        `/koding/icd-dictionary/search?q=${encodeURIComponent(
          dictQuery.trim()
        )}&sistem=${encodeURIComponent(dictFilterSys)}&limit=20`
      ),
  });

  const importDictMutation = useMutation({
    mutationFn: async () => {
      if (!dictFile) throw new Error("Pilih file kamus ICD terlebih dahulu.");
      const fd = new FormData();
      fd.append("file", dictFile);
      fd.append("sistem", dictSistem);
      fd.append("replace_existing", String(replaceExisting));
      return apiFetch<{
        imported: number;
        icd10: number;
        icd9: number;
        stats: DictStats;
      }>("/koding/icd-dictionary/import", {
        method: "POST",
        body: fd,
      });
    },
    onSuccess: (res) => {
      setDictErr("");
      setDictMsg(
        `Berhasil mengimpor ${res.imported} kode kamus (ICD-10: ${res.icd10}, ICD-9: ${res.icd9}).`
      );
      setDictFile(null);
      queryClient.invalidateQueries({ queryKey: ["icd-dict-stats"] });
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
    },
    onError: (err: unknown) => {
      setDictMsg("");
      setDictErr(
        err instanceof Error ? err.message : "Gagal mengimpor kamus ICD."
      );
    },
  });

  const clearDictMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ deleted: number }>("/koding/icd-dictionary", {
        method: "DELETE",
      }),
    onSuccess: (res) => {
      setDictErr("");
      setDictMsg(`${res.deleted} kode kamus ICD berhasil dihapus.`);
      queryClient.invalidateQueries({ queryKey: ["icd-dict-stats"] });
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
    },
  });

  const { data, isLoading } = useQuery<{ total: number; items: KodingItem[] }>({
    queryKey: ["koding-list", tanggalAwal, tanggalAkhir, appliedSearch],
    enabled: hasActiveFilter,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (appliedSearch) qs.set("search", appliedSearch);
      return apiFetch<{ total: number; items: KodingItem[] }>(
        `/koding?${qs.toString()}`
      );
    },
  });

  const saveMutation = useMutation({
    mutationFn: ({
      id,
      diagnosa_rows,
      tindakan_rows,
    }: {
      id: number;
      diagnosa_rows: DiagnosaRow[];
      tindakan_rows: TindakanRow[];
    }) =>
      apiFetch<KodingItem>(`/koding/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ diagnosa_rows, tindakan_rows }),
      }),
    onSuccess: async (updated) => {
      setSaveErr("");
      setSaveSuccess(`Kode ICD-10 / ICD-9 untuk SEP ${updated.no_sep} berhasil disimpan.`);
      setEditingId(null);
      queryClient.setQueryData<{ total: number; items: KodingItem[] }>(
        ["koding-list", tanggalAwal, tanggalAkhir, appliedSearch],
        (prev) =>
          prev
            ? {
                ...prev,
                items: prev.items.map((it) => (it.id === updated.id ? updated : it)),
              }
            : prev
      );
      await queryClient.invalidateQueries({ queryKey: ["koding-list"] });
    },
    onError: (err: unknown) => {
      setSaveSuccess("");
      setSaveErr(
        err instanceof Error ? err.message : "Gagal menyimpan kode ICD-10 / ICD-9."
      );
    },
  });

  function startEdit(item: KodingItem) {
    setSaveErr("");
    setSaveSuccess("");
    setEditingId(item.id);
    setDraftDiagnosa(item.diagnosa_rows.map((d) => ({ ...d })));
    setDraftTindakan(item.tindakan_rows.map((t) => ({ ...t })));
    setActiveField(
      item.diagnosa_rows.length > 0 ? { type: "icd10", index: 0 } : null
    );
  }

  function applyDictCode(entry: DictSearchItem) {
    if (editingId === null) return;
    if (entry.sistem === "ICD10" && draftDiagnosa.length > 0) {
      const idx = activeField?.type === "icd10" ? activeField.index : 0;
      const next = [...draftDiagnosa];
      const existing = (next[idx]?.icd10 || "").trim();
      const parts = existing
        ? existing.split(",").map((x) => x.trim()).filter(Boolean)
        : [];
      if (!parts.includes(entry.kode)) parts.push(entry.kode);
      next[idx] = {
        ...next[idx],
        icd10: parts.join(", "),
        deskripsi_icd10: entry.deskripsi,
      };
      setDraftDiagnosa(next);
    } else if (entry.sistem === "ICD9" && draftTindakan.length > 0) {
      const idx = activeField?.type === "icd9" ? activeField.index : 0;
      const next = [...draftTindakan];
      const existing = (next[idx]?.icd9 || "").trim();
      const parts = existing
        ? existing.split(",").map((x) => x.trim()).filter(Boolean)
        : [];
      if (!parts.includes(entry.kode)) parts.push(entry.kode);
      next[idx] = {
        ...next[idx],
        icd9: parts.join(", "),
        deskripsi_icd9: entry.deskripsi,
      };
      setDraftTindakan(next);
    }
  }

  const filteredItems = (hasActiveFilter ? data?.items || [] : []).filter((item) => {
    const q = appliedSearch.trim().toLowerCase();
    if (!q) return true;
    return (
      item.no_sep.toLowerCase().includes(q) ||
      item.poliklinik.some((p) => p.toLowerCase().includes(q)) ||
      item.diagnosa_rows.some(
        (d) =>
          d.diagnosa.toLowerCase().includes(q) ||
          d.icd10.toLowerCase().includes(q)
      ) ||
      item.tindakan_rows.some(
        (t) =>
          t.tindakan.toLowerCase().includes(q) ||
          t.icd9.toLowerCase().includes(q)
      )
    );
  });

  async function handleExportExcel() {
    setSaveErr("");
    setExporting(true);
    try {
      const token = getStoredToken();
      const res = await fetch(`${API_BASE_URL}/koding/export`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          periode: null,
          tanggal_awal: tanggalAwal || null,
          tanggal_akhir: tanggalAkhir || null,
          search: appliedSearch || null,
          check_ids: filteredItems.map((it) => it.id),
        }),
      });
      if (!res.ok) {
        const msg = await res.text();
        throw new Error(msg || "Gagal mengekspor data koding ke Excel.");
      }
      const blob = await res.blob();
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objectUrl;
      const dateLabel =
        tanggalAwal && tanggalAkhir && tanggalAwal !== tanggalAkhir
          ? `${tanggalAwal}_sd_${tanggalAkhir}`
          : tanggalAwal || tanggalAkhir || "semua";
      const cleanPeriode = dateLabel.replace(/[^A-Za-z0-9_-]+/g, "_");
      a.download = `koding_icd_${cleanPeriode}.xlsx`;
      a.click();
      URL.revokeObjectURL(objectUrl);
    } catch (err: unknown) {
      setSaveErr(
        err instanceof Error ? err.message : "Gagal mengekspor data koding ke Excel."
      );
    } finally {
      setExporting(false);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2.5">
          <Tag className="h-6 w-6 text-bpjs-600" />
          <div>
            <h1 className="text-2xl font-bold text-slate-900">Koding</h1>
            <p className="text-sm text-slate-500">
              Pengambilan data langsung dari Kelengkapan Rekam Medis: No. SEP,
              Poliklinik, Diagnosa (+ Kode ICD-10), dan Tindakan (+ Kode ICD-9).
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canEdit && (
            <button
              type="button"
              disabled={
                !aiStatus?.configured ||
                aiBatchMutation.isPending ||
                !hasActiveFilter ||
                filteredItems.length === 0
              }
              onClick={() =>
                aiBatchMutation.mutate({
                  check_ids: filteredItems.map((it) => it.id),
                })
              }
              title={
                !aiStatus?.configured
                  ? "AI_API_KEY belum dikonfigurasi di backend"
                  : !hasActiveFilter
                  ? "Filter atau cari data koding terlebih dahulu"
                  : `Jalankan Auto-Koding pada ${filteredItems.length} data yang tampil memakai ${aiStatus.model}`
              }
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {aiBatchMutation.isPending
                ? "Memproses Koding AI..."
                : `Auto-Koding AI (${aiStatus?.model || "DeepSeek"})`}
            </button>
          )}
          <button
            type="button"
            disabled={isLoading || exporting || filteredItems.length === 0}
            onClick={handleExportExcel}
            title="Unduh Excel sesuai data koding yang tampil saat ini"
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5" />
            {exporting
              ? "Mengekspor..."
              : `Export Excel (${filteredItems.length})`}
          </button>
          <button
            type="button"
            onClick={() => setShowDictPanel((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-bpjs-600 bg-white px-3 py-1.5 text-xs font-semibold text-bpjs-700 hover:bg-bpjs-50"
          >
            <BookOpen className="h-3.5 w-3.5" />
            {showDictPanel ? "Tutup Kamus ICD" : "Impor / Cari Kamus ICD"}
          </button>
        </div>
      </div>

      {showDictPanel && (
        <Card className="p-5 space-y-4 border-bpjs-200 bg-bpjs-50/30">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-slate-900">
                Kamus ICD-10 (+ IM) &amp; ICD-9-CM
              </h2>
              <p className="text-xs text-slate-500">
                Impor file kamus dari PDF, Excel (.xlsx/.xls), CSV, JSON, atau TXT
                (termasuk dataset GitHub). Kode otomatis dipakai untuk saran koding &amp; Underklaim.
              </p>
            </div>
            {canEdit &&
              ((dictStats?.total_icd10 ?? 0) > 0 ||
                (dictStats?.total_icd9 ?? 0) > 0) && (
                <button
                  type="button"
                  onClick={() => clearDictMutation.mutate()}
                  disabled={clearDictMutation.isPending}
                  className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Hapus Kamus
                </button>
              )}
          </div>

          {dictErr && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {dictErr}
            </div>
          )}
          {dictMsg && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
              {dictMsg}
            </div>
          )}

          {canEdit && (
            <div className="grid gap-3 rounded-lg border border-slate-200 bg-white p-3.5 sm:grid-cols-4 sm:items-end">
              <div className="sm:col-span-2">
                <label className="block text-[11px] font-semibold uppercase text-slate-600">
                  File Kamus (.pdf, .xlsx, .csv, .json, .txt)
                </label>
                <input
                  type="file"
                  accept=".pdf,.xlsx,.xls,.csv,.json,.txt"
                  onChange={(e) => setDictFile(e.target.files?.[0] || null)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold uppercase text-slate-600">
                  Jenis Kamus
                </label>
                <select
                  value={dictSistem}
                  onChange={(e) => setDictSistem(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                >
                  <option value="AUTO">Deteksi Otomatis</option>
                  <option value="ICD10">ICD-10 (+ ICD-10 IM)</option>
                  <option value="ICD9">ICD-9-CM</option>
                </select>
              </div>
              <div className="flex flex-col gap-2">
                <label className="inline-flex items-center gap-1.5 text-xs text-slate-600">
                  <input
                    type="checkbox"
                    checked={replaceExisting}
                    onChange={(e) => setReplaceExisting(e.target.checked)}
                  />
                  Ganti kamus lama
                </label>
                <button
                  type="button"
                  disabled={!dictFile || importDictMutation.isPending}
                  onClick={() => importDictMutation.mutate()}
                  className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-bpjs-600 px-3 py-2 text-xs font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50"
                >
                  <UploadCloud className="h-3.5 w-3.5" />
                  {importDictMutation.isPending ? "Mengimpor..." : "Impor Kamus"}
                </button>
              </div>
            </div>
          )}

          {/* Live dictionary lookup */}
          <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3.5">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative flex-1 min-w-[200px]">
                <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                <input
                  type="text"
                  value={dictQuery}
                  onChange={(e) => setDictQuery(e.target.value)}
                  placeholder="Cari kode atau istilah di kamus ICD (min. 2 karakter)..."
                  className="w-full rounded-lg border border-slate-300 py-1.5 pl-8 pr-3 text-xs focus:border-bpjs-500 focus:outline-none"
                />
              </div>
              <select
                value={dictFilterSys}
                onChange={(e) => setDictFilterSys(e.target.value)}
                className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
              >
                <option value="ALL">Semua (ICD-10 &amp; ICD-9)</option>
                <option value="ICD10">ICD-10</option>
                <option value="ICD9">ICD-9</option>
              </select>
            </div>
            {dictQuery.trim().length >= 2 && (
              <div className="max-h-48 overflow-y-auto divide-y divide-slate-100 rounded border border-slate-200 text-xs">
                {dictSearching ? (
                  <div className="p-3 text-center text-slate-400">Mencari di kamus...</div>
                ) : (dictSearchRes?.items || []).length === 0 ? (
                  <div className="p-3 text-center text-slate-400">
                    Tidak ada hasil cocok di kamus terimpor.
                  </div>
                ) : (
                  dictSearchRes?.items.map((entry) => (
                    <div
                      key={entry.id}
                      className="flex items-center justify-between gap-2 px-3 py-1.5 hover:bg-slate-50"
                    >
                      <div className="min-w-0 flex-1">
                        <span
                          className={`mr-2 inline-block rounded px-1.5 py-0.5 font-mono text-[11px] font-bold ${
                            entry.sistem === "ICD10"
                              ? "bg-bpjs-100 text-bpjs-800"
                              : "bg-emerald-100 text-emerald-800"
                          }`}
                        >
                          {entry.kode}
                        </span>
                        {entry.is_im && (
                          <span className="mr-1.5 rounded bg-amber-100 px-1 py-0.5 text-[10px] font-semibold text-amber-800">
                            IM
                          </span>
                        )}
                        <span className="text-slate-700">{entry.deskripsi}</span>
                      </div>
                      {editingId !== null && (
                        <button
                          type="button"
                          onClick={() => applyDictCode(entry)}
                          className="shrink-0 rounded border border-bpjs-300 bg-bpjs-50 px-2 py-0.5 text-[11px] font-semibold text-bpjs-700 hover:bg-bpjs-100"
                        >
                          + Pakai
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </Card>
      )}

      {saveErr && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          {saveErr}
        </div>
      )}
      {saveSuccess && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-700">
          {saveSuccess}
        </div>
      )}

      <Card className="p-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setAppliedSearch(searchInput.trim());
          }}
          className="flex flex-wrap items-center gap-3"
        >
          <div className="relative flex-1 min-w-[220px] max-w-md">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              placeholder="Cari No. SEP, Poli, Diagnosa, ICD-10/9..."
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
          {(hasActiveFilter || searchInput) && (
            <button
              type="button"
              onClick={() => {
                setSearchInput("");
                setAppliedSearch("");
                setTanggalAwal("");
                setTanggalAkhir("");
              }}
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
            Cari atau Filter Data Koding
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-sm text-slate-500">
            Data koding tidak langsung dimuat di awal agar aplikasi tetap ringan dan
            hemat token AI. Masukkan No. SEP, Poli, Diagnosa, atau kode ICD lalu
            klik <strong>Cari</strong>, atau pilih rentang tanggal{" "}
            <strong>Periode</strong>.
          </p>
        </Card>
      ) : (
        <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-600">
              <tr>
                <th className="px-4 py-3">No. SEP</th>
                <th className="px-4 py-3">Poliklinik</th>
                <th className="px-4 py-3">Diagnosa &amp; Kode ICD-10</th>
                <th className="px-4 py-3">Tindakan &amp; Kode ICD-9</th>
                {canEdit && <th className="px-4 py-3 text-right">Aksi</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {isLoading ? (
                <tr>
                  <td
                    colSpan={canEdit ? 5 : 4}
                    className="px-4 py-8 text-center text-slate-500"
                  >
                    Memuat data koding dari rekam medis...
                  </td>
                </tr>
              ) : filteredItems.length === 0 ? (
                <tr>
                  <td
                    colSpan={canEdit ? 5 : 4}
                    className="px-4 py-8 text-center text-slate-500"
                  >
                    Belum ada data rekam medis yang cocok.
                  </td>
                </tr>
              ) : (
                filteredItems.map((item) => {
                  const isEditing = editingId === item.id;
                  const diagList = isEditing ? draftDiagnosa : item.diagnosa_rows;
                  const tindList = isEditing ? draftTindakan : item.tindakan_rows;

                  return (
                    <tr key={item.id} className="align-top hover:bg-slate-50/70">
                      <td className="px-4 py-3">
                        <div className="font-mono text-xs font-bold text-slate-900">
                          {item.no_sep}
                        </div>
                        {item.tgl_sep && (
                          <div className="mt-0.5 text-[11px] text-slate-500">
                            Tgl SEP: {item.tgl_sep}
                          </div>
                        )}
                        {item.is_konsul && (
                          <span className="mt-1 inline-block rounded bg-sky-50 px-1.5 py-0.5 text-[10px] font-semibold text-sky-700 border border-sky-200">
                            Konsul ({item.poliklinik.length} Poli)
                          </span>
                        )}
                      </td>

                      <td className="px-4 py-3 text-xs">
                        <div className="space-y-1.5">
                          {item.poliklinik.map((p, idx) => (
                            <div
                              key={idx}
                              className="font-semibold text-slate-800"
                            >
                              {item.poliklinik.length > 1 ? `${idx + 1}. ` : ""}
                              {p}
                            </div>
                          ))}
                        </div>
                      </td>

                      <td className="px-4 py-3 text-xs">
                        <div className="space-y-2">
                          {diagList.map((d, dIdx) => (
                            <div
                              key={dIdx}
                              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                            >
                              <div className="min-w-0 flex-1">
                                {diagList.length > 1 && (
                                  <div className="text-[10px] font-bold uppercase text-indigo-700">
                                    {d.poli}
                                  </div>
                                )}
                                <div className="text-slate-900 font-medium">
                                  {d.diagnosa}
                                </div>
                              </div>
                              {isEditing ? (
                                <input
                                  type="text"
                                  value={d.icd10}
                                  placeholder="ICD-10"
                                  onFocus={() =>
                                    setActiveField({ type: "icd10", index: dIdx })
                                  }
                                  onChange={(e) => {
                                    const next = [...draftDiagnosa];
                                    next[dIdx] = {
                                      ...next[dIdx],
                                      icd10: e.target.value.toUpperCase(),
                                    };
                                    setDraftDiagnosa(next);
                                  }}
                                  className="w-24 rounded border border-bpjs-400 px-2 py-1 font-mono text-xs font-bold uppercase text-bpjs-800"
                                />
                              ) : (
                                <span
                                  title={d.deskripsi_icd10 || ""}
                                  className={`shrink-0 rounded px-2 py-0.5 font-mono text-xs font-bold ${
                                    d.icd10
                                      ? "bg-bpjs-100 text-bpjs-800 border border-bpjs-200"
                                      : "bg-slate-100 text-slate-400"
                                  }`}
                                >
                                  ICD-10: {d.icd10 || "-"}
                                </span>
                              )}
                            </div>
                          ))}
                        </div>
                      </td>

                      <td className="px-4 py-3 text-xs">
                        {tindList.length === 0 ? (
                          <span className="text-slate-400">-</span>
                        ) : (
                          <div className="space-y-2">
                            {tindList.map((t, tIdx) => (
                              <div
                                key={tIdx}
                                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                              >
                                <div className="min-w-0 flex-1">
                                  {item.poliklinik.length > 1 && t.poli && (
                                    <div className="text-[10px] font-semibold text-slate-500">
                                      {t.poli}
                                    </div>
                                  )}
                                  <div className="text-slate-800">
                                    {t.tindakan}
                                  </div>
                                </div>
                                {isEditing ? (
                                  <input
                                    type="text"
                                    value={t.icd9}
                                    placeholder="ICD-9"
                                    onFocus={() =>
                                      setActiveField({ type: "icd9", index: tIdx })
                                    }
                                    onChange={(e) => {
                                      const next = [...draftTindakan];
                                      next[tIdx] = {
                                        ...next[tIdx],
                                        icd9: e.target.value,
                                      };
                                      setDraftTindakan(next);
                                    }}
                                    className="w-24 rounded border border-emerald-400 px-2 py-1 font-mono text-xs font-bold text-emerald-800"
                                  />
                                ) : (
                                  <span
                                    title={t.deskripsi_icd9 || ""}
                                    className={`shrink-0 rounded px-2 py-0.5 font-mono text-xs font-bold ${
                                      t.icd9
                                        ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                                        : "bg-slate-100 text-slate-400"
                                    }`}
                                  >
                                    ICD-9: {t.icd9 || "-"}
                                  </span>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </td>

                      {canEdit && (
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          {isEditing ? (
                            <div className="inline-flex gap-1.5">
                              <button
                                type="button"
                                disabled={saveMutation.isPending}
                                onClick={() =>
                                  saveMutation.mutate({
                                    id: item.id,
                                    diagnosa_rows: draftDiagnosa,
                                    tindakan_rows: draftTindakan,
                                  })
                                }
                                className="inline-flex items-center gap-1 rounded-lg bg-bpjs-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-bpjs-700"
                              >
                                <Check className="h-3.5 w-3.5" />
                                Simpan
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingId(null)}
                                className="inline-flex items-center rounded-lg border border-slate-300 px-2 py-1 text-xs text-slate-600 hover:bg-slate-100"
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          ) : (
                            (() => {
                              const needsAi =
                                item.diagnosa_rows.some(
                                  (d) =>
                                    d.diagnosa &&
                                    d.diagnosa.trim() !== "-" &&
                                    !d.icd10.trim()
                                ) ||
                                item.tindakan_rows.some(
                                  (t) =>
                                    t.tindakan &&
                                    t.tindakan.trim() !== "-" &&
                                    !t.icd9.trim()
                                );
                              return (
                                <div className="inline-flex gap-1.5">
                                  <button
                                    type="button"
                                    disabled={
                                      !aiStatus?.configured ||
                                      aiBatchMutation.isPending ||
                                      !needsAi
                                    }
                                    onClick={() =>
                                      aiBatchMutation.mutate({
                                        check_id: item.id,
                                      })
                                    }
                                    title={
                                      needsAi
                                        ? "Isi kode ICD-10 & ICD-9 yang masih kosong dengan AI"
                                        : "Semua kode ICD-10 & ICD-9 sudah terisi (hemat token)"
                                    }
                                    className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                                  >
                                    <Sparkles className="h-3.5 w-3.5" />
                                    AI
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => startEdit(item)}
                                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                                  >
                                    <Pencil className="h-3.5 w-3.5" />
                                    Edit Kode
                                  </button>
                                </div>
                              );
                            })()
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </Card>
      )}
    </div>
  );
}
