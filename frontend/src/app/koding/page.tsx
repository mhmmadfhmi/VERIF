"use client";

import React, { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, BookOpen, Check, Cpu, Download, KeyRound, Pencil, Search, Tag, Trash2, UploadCloud, X } from "lucide-react";
import { API_BASE_URL, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { Card, QueryErrorState } from "@/components/ui/Primitives";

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
  total_icd10_im?: number;
  total_icd9_im?: number;
  total_im: number;
  sources: string[];
}

const MAX_SEP_PER_PAGE = 20;
const AI_WAVE_SIZE = 4;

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
  const [page, setPage] = useState(0);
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

  // AI config & active run state
  const [showAiConfig, setShowAiConfig] = useState(false);
  const [aiApiKey, setAiApiKey] = useState("");
  const [aiBaseUrl, setAiBaseUrl] = useState("https://router.ariaseta.com/v1");
  const [aiModel, setAiModel] = useState("deepseek-v4.1-flash-1017");
  const [runningTarget, setRunningTarget] = useState<number | "collective" | null>(null);
  const [collectiveProgress, setCollectiveProgress] = useState<{
    done: number;
    total: number;
  } | null>(null);

  const { data: dictStats } = useQuery<DictStats>({
    queryKey: ["icd-dict-stats"],
    queryFn: () => apiFetch<DictStats>("/koding/icd-dictionary/stats"),
  });

  const { data: aiStatus } = useQuery<{
    configured: boolean;
    model: string;
    base_url?: string;
    key_hint?: string;
    cache_count: number;
  }>({
    queryKey: ["koding-ai-status"],
    queryFn: async () => {
      const res = await apiFetch<{
        configured: boolean;
        model: string;
        base_url?: string;
        key_hint?: string;
        cache_count: number;
      }>("/koding/ai-status");
      if (res.base_url) setAiBaseUrl(res.base_url);
      if (res.model) setAiModel(res.model);
      return res;
    },
  });

  const saveAiConfigMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ configured: boolean; model: string; base_url: string; key_hint: string }>(
        "/koding/ai-config",
        {
          method: "POST",
          body: JSON.stringify({
            api_key: aiApiKey.trim() || undefined,
            base_url: aiBaseUrl.trim() || undefined,
            model: aiModel.trim() || undefined,
          }),
        }
      ),
    onSuccess: (res) => {
      setSaveErr("");
      setAiApiKey("");
      setShowAiConfig(false);
      setSaveSuccess(`Konfigurasi AI aktif (${res.model}). Tombol Auto-Koding AI sekarang siap dipakai.`);
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
    },
    onError: (err: unknown) => {
      setSaveSuccess("");
      setSaveErr(err instanceof Error ? err.message : "Gagal menyimpan konfigurasi AI.");
    },
  });

  const aiBatchMutation = useMutation({
    mutationFn: async (opts?: {
      check_id?: number;
      check_ids?: number[];
      overwrite_existing?: boolean;
    }) => {
      type BatchRes = {
        patients_scanned: number;
        patients_updated: number;
        icd10_filled: number;
        icd9_filled: number;
        diagnosa_split?: number;
        tindakan_split?: number;
        unique_terms_sent: number;
        cache_hits: number;
        tokens_used: number;
      };

      const callOneWave = (waveCheckIds?: number[] | null) =>
        apiFetch<BatchRes>("/koding/ai-batch", {
          method: "POST",
          body: JSON.stringify({
            periode: null,
            tanggal_awal: opts?.check_id ? null : tanggalAwal || null,
            tanggal_akhir: opts?.check_id ? null : tanggalAkhir || null,
            check_id: opts?.check_id ?? null,
            check_ids: waveCheckIds ?? null,
            overwrite_existing: Boolean(opts?.overwrite_existing),
          }),
        });

      const ids = opts?.check_ids;
      if (!ids || ids.length <= AI_WAVE_SIZE) {
        return callOneWave(ids ?? null);
      }

      const agg: BatchRes = {
        patients_scanned: 0,
        patients_updated: 0,
        icd10_filled: 0,
        icd9_filled: 0,
        diagnosa_split: 0,
        tindakan_split: 0,
        unique_terms_sent: 0,
        cache_hits: 0,
        tokens_used: 0,
      };
      setCollectiveProgress({ done: 0, total: ids.length });
      for (let i = 0; i < ids.length; i += AI_WAVE_SIZE) {
        const waveIds = ids.slice(i, i + AI_WAVE_SIZE);
        const w = await callOneWave(waveIds);
        agg.patients_scanned += w.patients_scanned || 0;
        agg.patients_updated += w.patients_updated || 0;
        agg.icd10_filled += w.icd10_filled || 0;
        agg.icd9_filled += w.icd9_filled || 0;
        agg.diagnosa_split = (agg.diagnosa_split || 0) + (w.diagnosa_split || 0);
        agg.tindakan_split = (agg.tindakan_split || 0) + (w.tindakan_split || 0);
        agg.unique_terms_sent += w.unique_terms_sent || 0;
        agg.cache_hits += w.cache_hits || 0;
        agg.tokens_used += w.tokens_used || 0;
        setCollectiveProgress({
          done: Math.min(i + waveIds.length, ids.length),
          total: ids.length,
        });
        await queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      }
      return agg;
    },
    onMutate: (opts) => {
      setRunningTarget(opts?.check_id ?? "collective");
      if (opts?.check_ids && opts.check_ids.length > AI_WAVE_SIZE) {
        setCollectiveProgress({ done: 0, total: opts.check_ids.length });
      } else {
        setCollectiveProgress(null);
      }
    },
    onSuccess: (res, opts) => {
      setSaveErr("");
      const scopeLabel = opts?.check_id ? "SEP" : "Kolektif";
      const splitInfo =
        (res.diagnosa_split || 0) > 0 || (res.tindakan_split || 0) > 0
          ? `, pemisahan diagnosa +${res.diagnosa_split || 0}, tindakan +${res.tindakan_split || 0}`
          : "";
      setSaveSuccess(
        res.patients_updated === 0 &&
          res.unique_terms_sent === 0 &&
          res.cache_hits === 0
          ? `Semua diagnosa & kode ICD-10/ICD-9 CM+IM pada ${res.patients_scanned} pasien sudah terstandar dan terisi (0 token).`
          : `Auto-Koding AI (${scopeLabel}) selesai: ${res.patients_updated}/${res.patients_scanned} pasien diperbarui ` +
              `(ICD-10 +${res.icd10_filled}, ICD-9 +${res.icd9_filled}${splitInfo}, ` +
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
    onSettled: () => {
      setRunningTarget(null);
      setCollectiveProgress(null);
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
    onError: (err: unknown) => {
      setDictMsg("");
      setDictErr(
        err instanceof Error ? err.message : "Gagal menghapus kamus ICD."
      );
    },
  });

  const { data, isLoading, isError, error, refetch } = useQuery<{ total: number; items: KodingItem[] }>({
    queryKey: ["koding-list", tanggalAwal, tanggalAkhir, appliedSearch, page],
    enabled: hasActiveFilter,
    placeholderData: keepPreviousData,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (appliedSearch) qs.set("search", appliedSearch);
      qs.set("limit", String(MAX_SEP_PER_PAGE));
      qs.set("offset", String(page * MAX_SEP_PER_PAGE));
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

  const filteredItems = (hasActiveFilter ? data?.items || [] : [])
    .filter((item) => {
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
    })
    .slice(0, MAX_SEP_PER_PAGE);
  const totalMatching = data?.total ?? filteredItems.length;
  const totalPages = Math.max(1, Math.ceil(totalMatching / MAX_SEP_PER_PAGE));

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
    <div className="min-w-0 w-full space-y-5">
      <div className="flex min-w-0 flex-col gap-3 2xl:flex-row 2xl:items-center 2xl:justify-between">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          <Tag className="mt-0.5 h-6 w-6 shrink-0 text-bpjs-700" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <h1 className="break-words text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
              Koding
            </h1>
            <p className="break-words text-sm text-slate-600">
              Pengambilan data langsung dari Kelengkapan Rekam Medis: No. SEP,
              Poliklinik, Diagnosa (+ Kode ICD-10 CM+IM), dan Tindakan (+ Kode ICD-9 CM+IM).
            </p>
          </div>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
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
                  : `Jalankan Auto-Koding kolektif pada ${filteredItems.length} SEP yang tampil memakai ${aiStatus.model}`
              }
              className="inline-flex min-h-[44px] max-w-full items-center gap-1.5 whitespace-normal rounded-lg bg-bpjs-600 px-3.5 py-2 text-left text-xs font-semibold text-white shadow-sm hover:bg-bpjs-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 disabled:opacity-50 sm:min-h-[36px] sm:whitespace-nowrap sm:py-1.5"
            >
              <Cpu className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="break-words">
                {runningTarget === "collective"
                  ? collectiveProgress
                    ? `Memproses Kolektif (${collectiveProgress.done}/${collectiveProgress.total} SEP)...`
                    : `Memproses Kolektif (${filteredItems.length} SEP)...`
                  : `Auto-Koding AI Kolektif (${aiStatus?.model || "DeepSeek"})`}
              </span>
            </button>
          )}
          {canEdit && (
            <button
              type="button"
              onClick={() => setShowAiConfig((v) => !v)}
              aria-expanded={showAiConfig}
              className={`inline-flex min-h-[44px] max-w-full items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px] sm:py-1.5 ${
                showAiConfig
                  ? "border-slate-500 bg-slate-100 text-slate-900"
                  : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              <KeyRound className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              {aiStatus?.configured ? "Pengaturan AI" : "Aktifkan AI"}
            </button>
          )}
          <button
            type="button"
            disabled={isLoading || exporting || filteredItems.length === 0}
            onClick={handleExportExcel}
            title="Unduh Excel sesuai data koding yang tampil saat ini"
            className="inline-flex min-h-[44px] max-w-full items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 disabled:opacity-50 sm:min-h-[36px] sm:py-1.5"
          >
            <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {exporting
              ? "Mengekspor..."
              : `Export Excel (${filteredItems.length})`}
          </button>
          <button
            type="button"
            onClick={() => setShowDictPanel((v) => !v)}
            aria-expanded={showDictPanel}
            className={`inline-flex min-h-[44px] max-w-full items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px] sm:py-1.5 ${
              showDictPanel
                ? "border-slate-500 bg-slate-100 text-slate-900"
                : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            <BookOpen className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {showDictPanel ? "Tutup Kamus ICD" : "Impor / Cari Kamus ICD"}
          </button>
        </div>
      </div>

      {canEdit && aiStatus && !aiStatus.configured && !showAiConfig && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 text-amber-800" aria-hidden="true" />
            <span>
              <strong>AI belum berjalan:</strong>{" "}
              <code>AI_API_KEY</code> belum dikonfigurasi pada server, sehingga pengkodean saat ini memakai kamus lokal.
            </span>
          </div>
          <button
            type="button"
            onClick={() => setShowAiConfig(true)}
            className="rounded-md border border-amber-400 bg-white px-2.5 py-1 text-xs font-semibold text-amber-900 hover:bg-amber-100"
          >
            Masukkan API Key AI
          </button>
        </div>
      )}

      {showAiConfig && canEdit && (
        <Card className="min-w-0 w-full space-y-3 border-bpjs-500/30 bg-bpjs-50/40 p-4 sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0 flex-1">
              <h2 className="text-sm font-bold text-slate-900">
                Konfigurasi Layanan AI Koding
              </h2>
              <p className="break-words text-xs text-slate-600">
                Digunakan untuk memisahkan diagnosa/tindakan tergabung, menstandardisasi istilah medis, dan mengisi kode ICD-10 / ICD-9-CM otomatis.
                {aiStatus?.configured && aiStatus.key_hint ? ` (API Key aktif: ${aiStatus.key_hint})` : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowAiConfig(false)}
              aria-label="Tutup konfigurasi AI"
              className="shrink-0 rounded-lg p-1.5 text-slate-600 hover:bg-slate-100"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <div className="min-w-0">
              <label htmlFor="ai-api-key-input" className="block text-xs font-semibold text-slate-700">
                API Key AI {aiStatus?.configured ? "(kosongkan jika tetap)" : "(Wajib)"}
              </label>
              <input
                id="ai-api-key-input"
                type="password"
                value={aiApiKey}
                onChange={(e) => setAiApiKey(e.target.value)}
                placeholder="sk-..."
                className="mt-1 min-h-[40px] w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 sm:min-h-0"
              />
            </div>
            <div className="min-w-0">
              <label htmlFor="ai-base-url-input" className="block text-xs font-semibold text-slate-700">
                Base URL Endpoint
              </label>
              <input
                id="ai-base-url-input"
                type="url"
                value={aiBaseUrl}
                onChange={(e) => setAiBaseUrl(e.target.value)}
                className="mt-1 min-h-[40px] w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 sm:min-h-0"
              />
            </div>
            <div className="min-w-0">
              <label htmlFor="ai-model-input" className="block text-xs font-semibold text-slate-700">
                Nama Model
              </label>
              <input
                id="ai-model-input"
                type="text"
                value={aiModel}
                onChange={(e) => setAiModel(e.target.value)}
                className="mt-1 min-h-[40px] w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 sm:min-h-0"
              />
            </div>
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              disabled={saveAiConfigMutation.isPending}
              onClick={() => saveAiConfigMutation.mutate()}
              className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg bg-bpjs-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
            >
              <Check className="h-3.5 w-3.5" aria-hidden="true" />
              {saveAiConfigMutation.isPending ? "Menyimpan..." : "Simpan & Aktifkan AI"}
            </button>
          </div>
        </Card>
      )}

      {showDictPanel && (
        <Card className="min-w-0 w-full space-y-4 border-bpjs-500/30 bg-bpjs-50/40 p-4 sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0 flex-1">
              <h2 className="text-sm font-bold text-slate-900">
                Kamus ICD-10 (CM+IM) &amp; ICD-9 (CM+IM)
              </h2>
              <p className="break-words text-xs text-slate-600">
                Impor file kamus dari PDF, Excel (.xlsx/.xls), CSV, JSON, atau TXT
                (standar WHO/CM + Indonesian Modification/IM). Kode otomatis dipakai untuk saran koding, AI &amp; Underklaim.
              </p>
            </div>
            {canEdit &&
              ((dictStats?.total_icd10 ?? 0) > 0 ||
                (dictStats?.total_icd9 ?? 0) > 0) && (
                <button
                  type="button"
                  onClick={() => clearDictMutation.mutate()}
                  disabled={clearDictMutation.isPending}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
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
            <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-3.5 md:grid-cols-4 md:items-end">
              <div className="min-w-0 md:col-span-2">
                <label
                  htmlFor="koding-dict-file"
                  className="block text-[11px] font-semibold uppercase text-slate-700"
                >
                  File Kamus (.pdf, .xlsx, .csv, .json, .txt)
                </label>
                <input
                  id="koding-dict-file"
                  type="file"
                  accept=".pdf,.xlsx,.xls,.csv,.json,.txt"
                  onChange={(e) => setDictFile(e.target.files?.[0] || null)}
                  className="mt-1 w-full min-w-0 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs text-slate-900"
                />
              </div>
              <div className="min-w-0">
                <label
                  htmlFor="koding-dict-system"
                  className="block text-[11px] font-semibold uppercase text-slate-700"
                >
                  Jenis Kamus
                </label>
                <select
                  id="koding-dict-system"
                  value={dictSistem}
                  onChange={(e) => setDictSistem(e.target.value)}
                  className="mt-1 w-full min-w-0 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                >
                  <option value="AUTO">Deteksi Otomatis (CM+IM)</option>
                  <option value="ICD10">ICD-10 (CM+IM)</option>
                  <option value="ICD9">ICD-9 (CM+IM)</option>
                </select>
              </div>
              <div className="flex min-w-0 flex-col gap-2">
                <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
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
                  className="inline-flex min-h-[40px] items-center justify-center gap-1.5 rounded-lg bg-bpjs-600 px-3 py-2 text-xs font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
                >
                  <UploadCloud className="h-3.5 w-3.5" aria-hidden="true" />
                  {importDictMutation.isPending ? "Mengimpor..." : "Impor Kamus"}
                </button>
              </div>
            </div>
          )}

          {/* Live dictionary lookup */}
          <div className="min-w-0 space-y-2 rounded-lg border border-slate-200 bg-white p-3.5">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-full min-w-0 sm:min-w-[200px] sm:flex-1">
                <label htmlFor="koding-dict-query" className="sr-only">
                  Cari kode atau istilah di kamus ICD
                </label>
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-600 sm:top-2" aria-hidden="true" />
                <input
                  id="koding-dict-query"
                  type="text"
                  value={dictQuery}
                  onChange={(e) => setDictQuery(e.target.value)}
                  placeholder="Cari kode atau istilah di kamus ICD (min. 2 karakter)..."
                  className="min-h-[40px] w-full rounded-lg border border-slate-300 py-1.5 pl-8 pr-3 text-xs text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
                />
              </div>
              <div className="w-full min-w-0 sm:w-auto">
                <label htmlFor="koding-dict-filter" className="sr-only">
                  Filter sistem kamus ICD
                </label>
                <select
                  id="koding-dict-filter"
                  value={dictFilterSys}
                  onChange={(e) => setDictFilterSys(e.target.value)}
                  className="min-h-[40px] w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 sm:min-h-0 sm:w-auto"
                >
                  <option value="ALL">Semua (ICD-10 CM+IM &amp; ICD-9 CM+IM)</option>
                  <option value="ICD10">ICD-10 (CM+IM)</option>
                  <option value="ICD9">ICD-9 (CM+IM)</option>
                </select>
              </div>
            </div>
            {dictQuery.trim().length >= 2 && (
              <div className="max-h-48 divide-y divide-slate-100 overflow-y-auto rounded border border-slate-200 text-xs">
                {dictSearching ? (
                  <div className="p-3 text-center text-slate-600">Mencari di kamus...</div>
                ) : (dictSearchRes?.items || []).length === 0 ? (
                  <div className="p-3 text-center text-slate-600">
                    Tidak ada hasil cocok di kamus terimpor.
                  </div>
                ) : (
                  dictSearchRes?.items.map((entry) => (
                    <div
                      key={entry.id}
                      className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 hover:bg-slate-50"
                    >
                      <div className="min-w-0 flex-1 break-words">
                        <span
                          className={`mr-2 inline-block rounded px-1.5 py-0.5 font-mono text-[11px] font-bold ${
                            entry.sistem === "ICD10"
                              ? "bg-bpjs-100 text-bpjs-900"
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
                          className="shrink-0 rounded border border-bpjs-500/40 bg-bpjs-50 px-2 py-0.5 text-[11px] font-semibold text-bpjs-700 hover:bg-bpjs-100"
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

      <Card className="min-w-0 w-full p-3.5 sm:p-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setPage(0);
            setAppliedSearch(searchInput.trim());
          }}
          className="flex min-w-0 flex-wrap items-center gap-2.5 sm:gap-3"
        >
          <div className="relative w-full min-w-0 sm:min-w-[200px] sm:flex-1 sm:max-w-md">
            <label htmlFor="koding-search-input" className="sr-only">
              Cari data koding
            </label>
            <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-600 sm:top-2.5" aria-hidden="true" />
            <input
              id="koding-search-input"
              type="text"
              placeholder="Cari No. SEP, Poli, Diagnosa, ICD-10/9 CM+IM..."
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              className="min-h-[44px] w-full min-w-0 rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-[36px] sm:py-1.5"
            />
          </div>
          <button
            type="submit"
            className="inline-flex min-h-[44px] w-full shrink-0 items-center justify-center gap-1.5 rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px] sm:w-auto sm:py-1.5"
          >
            <Search className="h-4 w-4 shrink-0" aria-hidden="true" />
            Cari
          </button>
          <div className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:w-auto">
            <label htmlFor="koding-date-range" className="shrink-0 text-xs font-medium text-slate-700">
              Periode:
            </label>
            <DateRangePicker
              triggerId="koding-date-range"
              startDate={tanggalAwal}
              endDate={tanggalAkhir}
              onChange={(s, e) => {
                setPage(0);
                setTanggalAwal(s);
                setTanggalAkhir(e);
              }}
            />
          </div>
          {(hasActiveFilter || searchInput) && (
            <button
              type="button"
              onClick={() => {
                setPage(0);
                setSearchInput("");
                setAppliedSearch("");
                setTanggalAwal("");
                setTanggalAkhir("");
              }}
              className="min-h-[44px] shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px] sm:py-1.5"
            >
              Reset Filter
            </button>
          )}
        </form>
      </Card>

      {collectiveProgress && (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-bpjs-500/30 bg-bpjs-50 px-4 py-2.5 text-xs font-medium text-bpjs-900"
        >
          <span>
            Auto-Koding AI (ICD-10 CM+IM &amp; ICD-9 CM+IM) sedang berjalan bertahap:{" "}
            <strong>
              {collectiveProgress.done}/{collectiveProgress.total} SEP
            </strong>{" "}
            selesai. Baris tabel diperbarui langsung tiap gelombang.
          </span>
          <span className="font-mono font-bold tabular-nums text-bpjs-700">
            {Math.round((collectiveProgress.done / Math.max(collectiveProgress.total, 1)) * 100)}%
          </span>
        </div>
      )}

      {!hasActiveFilter ? (
        <Card className="p-8 text-center sm:p-10">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-bpjs-50 text-bpjs-700">
            <Search className="h-6 w-6" aria-hidden="true" />
          </div>
          <h2 className="mt-3 text-base font-bold text-slate-900">
            Cari atau Filter Data Koding
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-sm text-slate-600">
            Data koding tidak langsung dimuat di awal agar aplikasi tetap ringan dan
            hemat token AI. Masukkan No. SEP, Poli, Diagnosa, atau kode ICD lalu
            klik <strong>Cari</strong>, atau pilih rentang tanggal{" "}
            <strong>Periode</strong>.
          </p>
        </Card>
      ) : isError ? (
        <QueryErrorState
          title="Gagal memuat data koding rekam medis"
          error={error}
          onRetry={() => refetch()}
        />
      ) : (
        <div className="min-w-0 w-full space-y-2.5">
          {!isLoading && (
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
              <span>
                Menampilkan{" "}
                <strong className="tabular-nums text-slate-900">
                  {filteredItems.length}
                </strong>{" "}
                dari{" "}
                <strong className="tabular-nums text-slate-900">
                  {totalMatching}
                </strong>{" "}
                SEP (maksimal {MAX_SEP_PER_PAGE} SEP per halaman)
              </span>
              {totalPages > 1 && (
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
                    Hal. {page + 1} / {totalPages}
                  </span>
                  <button
                    type="button"
                    disabled={page + 1 >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                    className="min-h-[36px] rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    Berikutnya
                  </button>
                </div>
              )}
            </div>
          )}
        <Card className="min-w-0 w-full overflow-hidden">
          <div className="w-full min-w-0 overflow-x-auto">
            <table className="w-full min-w-[1040px] border-collapse text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-600">
                <tr>
                  <th className="min-w-[168px] px-4 py-3">No. SEP</th>
                  <th className="min-w-[140px] px-4 py-3">Poliklinik</th>
                  <th className="min-w-[260px] px-4 py-3">
                    Diagnosa &amp; Kode ICD-10 (CM+IM)
                  </th>
                  <th className="min-w-[320px] px-4 py-3">
                    Tindakan &amp; Kode ICD-9 (CM+IM)
                  </th>
                  {canEdit && (
                    <th className="sticky right-0 z-10 min-w-[152px] border-l border-slate-200 bg-slate-50 px-4 py-3 text-right shadow-[-4px_0_8px_-4px_rgba(15,23,42,0.08)]">
                      Aksi
                    </th>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {isLoading ? (
                  <tr>
                    <td
                      colSpan={canEdit ? 5 : 4}
                      className="px-4 py-8 text-center text-slate-600"
                    >
                      Memuat data koding dari rekam medis...
                    </td>
                  </tr>
                ) : filteredItems.length === 0 ? (
                  <tr>
                    <td
                      colSpan={canEdit ? 5 : 4}
                      className="px-4 py-8 text-center text-slate-600"
                    >
                      Belum ada data rekam medis yang cocok.
                    </td>
                  </tr>
                ) : (
                  filteredItems.map((item) => {
                    const isEditing = editingId === item.id;
                    const diagList = isEditing
                      ? draftDiagnosa
                      : item.diagnosa_rows;
                    const tindList = isEditing
                      ? draftTindakan
                      : item.tindakan_rows;

                    return (
                      <tr
                        key={item.id}
                        className="group align-top bg-white hover:bg-slate-50"
                      >
                        <td className="min-w-[168px] px-4 py-3">
                          <div className="break-all font-mono text-xs font-bold tabular-nums text-slate-900">
                            {item.no_sep}
                          </div>
                          {item.tgl_sep && (
                            <div className="mt-1 text-xs tabular-nums text-slate-600">
                              Tgl SEP: {item.tgl_sep}
                            </div>
                          )}
                          {item.is_konsul && (
                            <span className="mt-1.5 inline-block rounded-md border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-sky-800">
                              Konsul ({item.poliklinik.length} Poli)
                            </span>
                          )}
                        </td>

                        <td className="min-w-[140px] px-4 py-3 text-xs">
                          <div className="min-w-0 space-y-1.5">
                            {item.poliklinik.map((p, idx) => (
                              <div
                                key={idx}
                                className="break-words [overflow-wrap:anywhere] font-semibold leading-relaxed text-slate-800"
                              >
                                {item.poliklinik.length > 1
                                  ? `${idx + 1}. `
                                  : ""}
                                {p}
                              </div>
                            ))}
                          </div>
                        </td>

                        <td className="min-w-[260px] px-4 py-3 text-xs">
                          <div className="min-w-0 space-y-2">
                            {diagList.map((d, dIdx) => (
                              <div
                                key={dIdx}
                                className="flex min-w-0 w-full flex-col gap-2 rounded-lg border border-slate-200 bg-white p-2.5"
                              >
                                <div className="min-w-0 w-full space-y-0.5">
                                  {diagList.length > 1 && (
                                    <div className="break-words text-[11px] font-bold uppercase tracking-wide text-bpjs-700">
                                      {d.poli}
                                    </div>
                                  )}
                                  <div className="break-words [overflow-wrap:anywhere] text-xs font-medium leading-relaxed text-slate-900">
                                    {d.diagnosa}
                                  </div>
                                </div>
                                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-1.5">
                                  <span className="text-[11px] font-medium text-slate-600">
                                    Kode ICD-10 CM+IM
                                  </span>
                                  {isEditing ? (
                                    <input
                                      type="text"
                                      aria-label={`Kode ICD-10 untuk ${d.diagnosa}`}
                                      value={d.icd10}
                                      placeholder="ICD-10"
                                      onFocus={() =>
                                        setActiveField({
                                          type: "icd10",
                                          index: dIdx,
                                        })
                                      }
                                      onChange={(e) => {
                                        const next = [...draftDiagnosa];
                                        next[dIdx] = {
                                          ...next[dIdx],
                                          icd10: e.target.value.toUpperCase(),
                                        };
                                        setDraftDiagnosa(next);
                                      }}
                                      className="w-full max-w-[132px] rounded-md border border-bpjs-500 px-2 py-1 font-mono text-xs font-bold uppercase tabular-nums text-bpjs-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600"
                                    />
                                  ) : (
                                    <span
                                      title={d.deskripsi_icd10 || ""}
                                      className={`inline-flex max-w-full flex-wrap items-center break-words rounded-md px-2 py-0.5 font-mono text-xs font-bold tabular-nums ${
                                        d.icd10
                                          ? "border border-bpjs-500/30 bg-bpjs-100 text-bpjs-900"
                                          : "border border-slate-200 bg-slate-100 text-slate-700"
                                      }`}
                                    >
                                      ICD-10: {d.icd10 || "-"}
                                    </span>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>
                        </td>

                        <td className="min-w-[320px] px-4 py-3 text-xs">
                          {tindList.length === 0 ? (
                            <span className="text-slate-600">-</span>
                          ) : (
                            <div className="min-w-0 space-y-2">
                              {tindList.map((t, tIdx) => (
                                <div
                                  key={tIdx}
                                  className="flex min-w-0 w-full flex-col gap-2 rounded-lg border border-slate-200 bg-white p-2.5"
                                >
                                  <div className="min-w-0 w-full space-y-0.5">
                                    {item.poliklinik.length > 1 && t.poli && (
                                      <div className="break-words text-[11px] font-semibold text-slate-600">
                                        {t.poli}
                                      </div>
                                    )}
                                    <div className="break-words [overflow-wrap:anywhere] text-xs font-medium leading-relaxed text-slate-800">
                                      {t.tindakan}
                                    </div>
                                  </div>
                                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-1.5">
                                    <span className="text-[11px] font-medium text-slate-600">
                                      Kode ICD-9 CM+IM
                                    </span>
                                    {isEditing ? (
                                      <input
                                        type="text"
                                        aria-label={`Kode ICD-9 untuk ${t.tindakan}`}
                                        value={t.icd9}
                                        placeholder="ICD-9"
                                        onFocus={() =>
                                          setActiveField({
                                            type: "icd9",
                                            index: tIdx,
                                          })
                                        }
                                        onChange={(e) => {
                                          const next = [...draftTindakan];
                                          next[tIdx] = {
                                            ...next[tIdx],
                                            icd9: e.target.value,
                                          };
                                          setDraftTindakan(next);
                                        }}
                                        className="w-full max-w-[132px] rounded-md border border-emerald-500 px-2 py-1 font-mono text-xs font-bold tabular-nums text-emerald-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600"
                                      />
                                    ) : (
                                      <span
                                        title={t.deskripsi_icd9 || ""}
                                        className={`inline-flex max-w-full flex-wrap items-center break-words rounded-md px-2 py-0.5 font-mono text-xs font-bold tabular-nums ${
                                          t.icd9
                                            ? "border border-emerald-200 bg-emerald-50 text-emerald-800"
                                            : "border border-slate-200 bg-slate-100 text-slate-700"
                                        }`}
                                      >
                                        ICD-9: {t.icd9 || "-"}
                                      </span>
                                    )}
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}
                        </td>

                        {canEdit && (
                          <td className="sticky right-0 z-10 min-w-[152px] whitespace-nowrap border-l border-slate-200 bg-white px-4 py-3 text-right shadow-[-4px_0_8px_-4px_rgba(15,23,42,0.08)] group-hover:bg-slate-50">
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
                                  className="inline-flex min-h-[44px] items-center gap-1 rounded-lg bg-bpjs-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-bpjs-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px]"
                                >
                                  <Check className="h-3.5 w-3.5" aria-hidden="true" />
                                  Simpan
                                </button>
                                <button
                                  type="button"
                                  aria-label="Batalkan edit kode"
                                  onClick={() => setEditingId(null)}
                                  className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px] sm:min-w-[36px]"
                                >
                                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                                </button>
                              </div>
                            ) : (
                              (() => {
                                const hasMergedOrEmpty =
                                  item.diagnosa_rows.some(
                                    (d) =>
                                      d.diagnosa &&
                                      d.diagnosa.trim() !== "-" &&
                                      (!d.icd10.trim() ||
                                        d.diagnosa.includes(";") ||
                                        d.diagnosa.includes(" + ") ||
                                        (d.diagnosa.includes(",") &&
                                          !/^[A-TV-Z][0-9]{2}/.test(
                                            d.diagnosa.trim().toUpperCase()
                                          )))
                                  ) ||
                                  item.tindakan_rows.some(
                                    (t) =>
                                      t.tindakan &&
                                      t.tindakan.trim() !== "-" &&
                                      (!t.icd9.trim() || t.tindakan.includes(";"))
                                  );
                                const isRowRunning = runningTarget === item.id;
                                return (
                                  <div className="inline-flex gap-1.5">
                                    <button
                                      type="button"
                                      disabled={
                                        !aiStatus?.configured ||
                                        aiBatchMutation.isPending
                                      }
                                      onClick={() =>
                                        aiBatchMutation.mutate({
                                          check_id: item.id,
                                          overwrite_existing: !hasMergedOrEmpty,
                                        })
                                      }
                                      title={
                                        hasMergedOrEmpty
                                          ? `Perbaiki SEP ${item.no_sep} saja: pisahkan diagnosa tergabung, standardisasi istilah & isi kode ICD-10/9`
                                          : `Perbaiki SEP ${item.no_sep} saja: rapikan diagnosa standar serta kode ICD-10/9 dengan AI`
                                      }
                                      className="inline-flex min-h-[44px] items-center gap-1 rounded-lg border border-bpjs-500/40 bg-bpjs-50 px-2.5 py-1 text-xs font-semibold text-bpjs-700 hover:bg-bpjs-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 disabled:opacity-50 sm:min-h-[36px]"
                                    >
                                      <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
                                      {isRowRunning ? "Memproses..." : "AI"}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => startEdit(item)}
                                      className="inline-flex min-h-[44px] items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px]"
                                    >
                                      <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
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
        </div>
      )}
    </div>
  );
}
