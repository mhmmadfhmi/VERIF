"use client";

import React, { useEffect, useRef, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, BookOpen, Calendar, Check, CheckCircle2, Copy, Cpu, Download, Filter, KeyRound, LayoutList, Pencil, RefreshCw, Rows3, Search, ShieldCheck, Tag, Trash2, UploadCloud, X } from "lucide-react";
import { API_BASE_URL, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { DateRangePicker } from "@/components/ui/DateRangePicker";
import { Card, QueryErrorState } from "@/components/ui/Primitives";
import { Icd10DictionaryTab } from "@/components/koding/Icd10DictionaryTab";
import { Icd9DictionaryTab } from "@/components/koding/Icd9DictionaryTab";
import { CaseInputRow, Icd10CaseValidatorTab } from "@/components/koding/Icd10CaseValidatorTab";

interface DiagnosaRow {
  poli: string;
  diagnosa: string;
  icd10: string;
  deskripsi_icd10?: string;
  icd10_valid_db?: boolean | null;
  icd10_db_status?: "exact" | "parent" | "partial" | "not_found" | "upgrade_bab_xv" | null;
  icd10_db_kode?: string;
  icd10_db_deskripsi?: string;
  icd10_db_is_im?: boolean;
  icd10_db_saran?: string;
  icd10_db_saran_deskripsi?: string;
  icd10_ai_awal?: string;
  icd10_replaced_by_db?: boolean;
  icd10_lead_term?: string;
  icd10_istilah_klinis?: string;
}

interface TindakanRow {
  poli: string;
  tindakan: string;
  icd9: string;
  deskripsi_icd9?: string;
  sumber?: string;
  icd9_valid_db?: boolean | null;
  icd9_db_status?: string | null;
  icd9_db_kode?: string;
  icd9_db_deskripsi?: string;
  icd9_ai_awal?: string;
  icd9_replaced_by_db?: boolean;
  icd9_lead_term?: string;
  icd9_istilah_klinis?: string;
}

interface DiagnosaBawaanRow {
  poli: string;
  diagnosa: string;
}

interface TindakanBawaanRow {
  poli: string;
  tindakan: string;
}

interface KodingItem {
  id: number;
  periode: string;
  tgl_sep?: string;
  no_sep: string;
  is_konsul: boolean;
  poliklinik: string[];
  diagnosa_bawaan?: DiagnosaBawaanRow[];
  tindakan_bawaan?: TindakanBawaanRow[];
  diagnosa_sep?: string;
  diagnosa_rows: DiagnosaRow[];
  tindakan_rows: TindakanRow[];
  no_sitb?: string;
  tb_tanpa_sitb?: boolean;
  umur_tahun?: number | null;
  umur_hari?: number | null;
  kategori_umur?: string;
  excel_exported_at?: string;
  is_unexported?: boolean;
  is_reviewed?: boolean;
  reviewed_at?: string;
  reviewed_by?: string;
  kaidah_kasus_icd10?: {
    status_kasus?: string;
    saran_kode_gabungan?: Array<{ kode_gabungan: string; judul: string }>;
    kode_gabungan_diterapkan?: Array<{
      kode_gabungan: string;
      judul: string;
      dari_kode?: string[];
    }>;
    konflik_excludes?: Array<{ kode_sumber: string; kode_konflik: string }>;
    isu_dagger_asterisk?: Array<{ kode: string; alasan: string }>;
  } | null;
  kaidah_kasus_icd9?: {
    status_kasus?: string;
    kode_terkumpul?: string[];
    konflik_excludes?: Array<{
      kode_sumber: string;
      kode_konflik: string;
      teks_excludes?: string;
    }>;
    catatan_code_also?: Array<{ kode: string; catatan: string }>;
    peringatan_ina_cbg?: string[];
    hasil?: Array<{
      kode: string;
      judul?: string;
      status: string;
      valid: boolean;
      alasan?: string;
    }>;
  } | null;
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
const AI_WAVE_SIZE = 16;

interface AiAlertInfo {
  code?: string;
  severity?: "error" | "warning" | string;
  title?: string;
  message?: string;
  detail?: string;
  failed_terms?: number;
  batch_id?: number;
  filename?: string;
  created_at?: string | null;
  updated_at?: string | null;
}

interface DictSearchItem {
  id: number;
  sistem: string;
  kode: string;
  deskripsi: string;
  is_im: boolean;
  sumber_file: string;
}

interface QuickSummaryResponse {
  total: number;
  unexported_total: number;
  needs_review_total: number;
  reviewed_total?: number;
  unreviewed_total?: number;
  latest_date: string;
  available_polis: string[];
}

function getLocalIsoDate(offsetDays = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

export default function KodingPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const canEdit = user?.role === "admin";
  const [activeTab, setActiveTab] = useState<"rekam-medis" | "kamus-who" | "kamus-icd9" | "uji-kaidah">(
    "rekam-medis"
  );
  const [dictFocusCode, setDictFocusCode] = useState<string | null>(null);
  const [dict9FocusCode, setDict9FocusCode] = useState<string | null>(null);
  const [caseSeedRows, setCaseSeedRows] = useState<CaseInputRow[] | null>(null);
  const [caseSeedIcd9Codes, setCaseSeedIcd9Codes] = useState<string[] | null>(null);
  const [caseSeedLabel, setCaseSeedLabel] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [tanggalAwal, setTanggalAwal] = useState("");
  const [tanggalAkhir, setTanggalAkhir] = useState("");
  const [selectedPoli, setSelectedPoli] = useState("");
  const [onlyUnexported, setOnlyUnexported] = useState(false);
  const [statusFilter, setStatusFilter] = useState<"all" | "needs_review" | "valid">("all");
  const [reviewFilter, setReviewFilter] = useState<"all" | "unreviewed" | "reviewed">("all");
  const [viewMode, setViewMode] = useState<"compact" | "detail">("compact");
  const [copiedSep, setCopiedSep] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const tableTopRef = useRef<HTMLDivElement>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hasActiveFilter = Boolean(
    appliedSearch ||
      tanggalAwal ||
      tanggalAkhir ||
      selectedPoli ||
      onlyUnexported ||
      statusFilter !== "all" ||
      reviewFilter !== "all"
  );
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

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem("verif_koding_view_mode");
      if (saved === "compact" || saved === "detail") {
        setViewMode(saved);
      }
      const sp = new URLSearchParams(window.location.search);
      const qParam = (sp.get("q") || sp.get("sep") || "").trim();
      if (qParam) {
        setActiveTab("rekam-medis");
        setSearchInput(qParam);
        setAppliedSearch(qParam);
        setPage(0);
      }
    } catch {
      // ignore storage/url errors
    }
  }, []);

  useEffect(() => {
    if (!saveSuccess) return;
    const timer = window.setTimeout(() => {
      setSaveSuccess("");
    }, 5500);
    return () => window.clearTimeout(timer);
  }, [saveSuccess]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    };
  }, []);

  function updateViewMode(mode: "compact" | "detail") {
    setViewMode(mode);
    try {
      window.localStorage.setItem("verif_koding_view_mode", mode);
    } catch {
      // ignore storage errors
    }
  }

  async function handleCopySep(noSep: string) {
    const clean = (noSep || "").trim();
    if (!clean) return;
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(clean);
        copied = true;
      }
    } catch {
      copied = false;
    }
    if (!copied) {
      try {
        const ta = document.createElement("textarea");
        ta.value = clean;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        copied = document.execCommand("copy");
        document.body.removeChild(ta);
      } catch {
        copied = false;
      }
    }
    if (copied) {
      setCopiedSep(clean);
      setSaveErr("");
      setSaveSuccess(`No. SEP ${clean} disalin ke clipboard.`);
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => setCopiedSep(null), 1800);
    } else {
      setSaveErr("Gagal menyalin No. SEP secara otomatis.");
    }
  }

  const { data: quickSummary } = useQuery<QuickSummaryResponse>({
    queryKey: ["koding-quick-summary"],
    queryFn: () => apiFetch<QuickSummaryResponse>("/koding/quick-summary"),
    staleTime: 15_000,
  });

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
  const [runningTarget, setRunningTarget] = useState<{
    scope: number | "collective";
    system: "ICD10" | "ICD9" | "ALL";
  } | null>(null);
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
    health_status?: "ok" | "warning" | "error" | "unconfigured";
    last_error?: AiAlertInfo | null;
    latest_upload_alert?: AiAlertInfo | null;
  }>({
    queryKey: ["koding-ai-status"],
    queryFn: async () => {
      const res = await apiFetch<{
        configured: boolean;
        model: string;
        base_url?: string;
        key_hint?: string;
        cache_count: number;
        health_status?: "ok" | "warning" | "error" | "unconfigured";
        last_error?: AiAlertInfo | null;
        latest_upload_alert?: AiAlertInfo | null;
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
      upload_batch_id?: number;
      overwrite_existing?: boolean;
      target_system?: "ICD10" | "ICD9" | "ALL";
    }) => {
      type BatchRes = {
        patients_scanned: number;
        patients_updated: number;
        icd10_filled: number;
        icd9_filled: number;
        diagnosa_split?: number;
        tindakan_split?: number;
        db_validated?: number;
        db_replaced?: number;
        db_unmatched?: number;
        db_icd10_total?: number;
        unique_terms_sent: number;
        cache_hits: number;
        tokens_used: number;
        ai_failed_terms?: number;
        ai_warnings?: string[];
        ai_alert?: AiAlertInfo | null;
      };

      const callOneWave = (waveCheckIds?: number[] | null) =>
        apiFetch<BatchRes>("/koding/ai-batch", {
          method: "POST",
          body: JSON.stringify({
            periode: null,
            tanggal_awal: opts?.check_id || opts?.upload_batch_id ? null : tanggalAwal || null,
            tanggal_akhir: opts?.check_id || opts?.upload_batch_id ? null : tanggalAkhir || null,
            check_id: opts?.check_id ?? null,
            check_ids: waveCheckIds ?? null,
            upload_batch_id: opts?.upload_batch_id ?? null,
            overwrite_existing: Boolean(opts?.overwrite_existing),
            target_system: opts?.target_system || "ALL",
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
        db_validated: 0,
        db_replaced: 0,
        db_unmatched: 0,
        db_icd10_total: 0,
        unique_terms_sent: 0,
        cache_hits: 0,
        tokens_used: 0,
        ai_failed_terms: 0,
        ai_alert: null,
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
        agg.db_validated = (agg.db_validated || 0) + (w.db_validated || 0);
        agg.db_replaced = (agg.db_replaced || 0) + (w.db_replaced || 0);
        agg.db_unmatched = (agg.db_unmatched || 0) + (w.db_unmatched || 0);
        agg.db_icd10_total = Math.max(agg.db_icd10_total || 0, w.db_icd10_total || 0);
        agg.unique_terms_sent += w.unique_terms_sent || 0;
        agg.cache_hits += w.cache_hits || 0;
        agg.tokens_used += w.tokens_used || 0;
        agg.ai_failed_terms = (agg.ai_failed_terms || 0) + (w.ai_failed_terms || 0);
        if (w.ai_alert) agg.ai_alert = w.ai_alert;
        setCollectiveProgress({
          done: Math.min(i + waveIds.length, ids.length),
          total: ids.length,
        });
        await queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      }
      return agg;
    },
    onMutate: (opts) => {
      setRunningTarget({
        scope: opts?.check_id ?? "collective",
        system: opts?.target_system || "ALL",
      });
      if (opts?.check_ids && opts.check_ids.length > AI_WAVE_SIZE) {
        setCollectiveProgress({ done: 0, total: opts.check_ids.length });
      } else {
        setCollectiveProgress(null);
      }
    },
    onSuccess: (res, opts) => {
      if ((res.ai_failed_terms || 0) > 0) {
        setSaveErr(
          res.ai_alert?.title
            ? `${res.ai_alert.title}: ${res.ai_alert.message || ""}`
            : `Sebagian item (${res.ai_failed_terms}) gagal dikoding AI. Coba jalankan ulang.`
        );
      } else {
        setSaveErr("");
      }
      const scopeLabel = opts?.check_id
        ? "SEP"
        : opts?.upload_batch_id
        ? `Batch #${opts.upload_batch_id}`
        : "Kolektif";
      const sysLabel =
        opts?.target_system === "ICD10"
          ? " ICD-10"
          : opts?.target_system === "ICD9"
          ? " ICD-9"
          : "";
      const splitInfo =
        (res.diagnosa_split || 0) > 0 || (res.tindakan_split || 0) > 0
          ? `, pemisahan diagnosa +${res.diagnosa_split || 0}, tindakan +${res.tindakan_split || 0}`
          : "";
      const dbTotalChecked = (res.db_validated || 0) + (res.db_unmatched || 0);
      const dbReplacePart = (res.db_replaced || 0) > 0 ? `, diganti DB ${res.db_replaced}` : "";
      const dbInfo =
        (res.db_icd10_total || 0) > 0 && dbTotalChecked > 0
          ? `, valid DB ICD-10: ${res.db_validated || 0}/${dbTotalChecked}${dbReplacePart}` +
            ((res.db_unmatched || 0) > 0 ? ` (${res.db_unmatched} perlu cek)` : "")
          : "";
      setSaveSuccess(
        res.patients_updated === 0 &&
          res.unique_terms_sent === 0 &&
          res.cache_hits === 0
          ? `Semua kode${sysLabel || " ICD-10/ICD-9 CM+IM"} pada ${res.patients_scanned} pasien sudah terstandar dan terisi (0 token).`
          : `Auto-Koding AI${sysLabel} (${scopeLabel}) selesai: ${res.patients_updated}/${res.patients_scanned} pasien diperbarui ` +
              `(ICD-10 +${res.icd10_filled}, ICD-9 +${res.icd9_filled}${splitInfo}${dbInfo}, ` +
              `cache ${res.cache_hits}, token ${res.tokens_used}).`
      );
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
      queryClient.invalidateQueries({ queryKey: ["uploads-history"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
    },
    onError: (err: unknown) => {
      setSaveSuccess("");
      setSaveErr(
        err instanceof Error ? err.message : "Gagal menjalankan Auto-Koding AI."
      );
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
    },
    onSettled: () => {
      setRunningTarget(null);
      setCollectiveProgress(null);
    },
  });

  const kaidahBatchMutation = useMutation({
    mutationFn: () =>
      apiFetch<{
        patients_scanned: number;
        patients_updated: number;
        icd10_valid: number;
        icd10_review: number;
        icd10_im_rows: number;
        icd9_valid: number;
        icd9_review: number;
      }>("/koding/validate-kaidah-batch", {
        method: "POST",
        body: JSON.stringify({
          tanggal_awal: tanggalAwal || null,
          tanggal_akhir: tanggalAkhir || null,
          check_ids:
            appliedSearch && filteredItems.length > 0
              ? filteredItems.map((it) => it.id)
              : null,
        }),
      }),
    onSuccess: (res) => {
      setSaveErr("");
      setSaveSuccess(
        `Uji Kaidah selesai (${res.patients_updated}/${res.patients_scanned} SEP): ` +
          `ICD-10+IM VALID ${res.icd10_valid} (review ${res.icd10_review}, kode IM ${res.icd10_im_rows}), ` +
          `ICD-9 VALID ${res.icd9_valid} (review ${res.icd9_review}).`
      );
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
    },
    onError: (err: unknown) => {
      setSaveSuccess("");
      setSaveErr(
        err instanceof Error ? err.message : "Gagal menjalankan Uji Kaidah massal."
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
    onError: (err: unknown) => {
      setDictMsg("");
      setDictErr(
        err instanceof Error ? err.message : "Gagal menghapus kamus ICD."
      );
    },
  });

  const { data, isLoading, isError, error, refetch } = useQuery<{
    total: number;
    unexported_total?: number;
    scope_total?: number;
    scope_unexported_total?: number;
    needs_review_total?: number;
    reviewed_total?: number;
    unreviewed_total?: number;
    available_polis?: string[];
    items: KodingItem[];
  }>({
    queryKey: [
      "koding-list",
      tanggalAwal,
      tanggalAkhir,
      appliedSearch,
      selectedPoli,
      onlyUnexported,
      statusFilter,
      reviewFilter,
      page,
    ],
    enabled: hasActiveFilter,
    placeholderData: keepPreviousData,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (tanggalAwal) qs.set("tanggal_awal", tanggalAwal);
      if (tanggalAkhir) qs.set("tanggal_akhir", tanggalAkhir);
      if (appliedSearch) qs.set("search", appliedSearch);
      if (selectedPoli) qs.set("poli", selectedPoli);
      if (onlyUnexported) qs.set("only_unexported", "true");
      if (statusFilter !== "all") qs.set("status_filter", statusFilter);
      if (reviewFilter !== "all") qs.set("review_filter", reviewFilter);
      qs.set("limit", String(MAX_SEP_PER_PAGE));
      qs.set("offset", String(page * MAX_SEP_PER_PAGE));
      return apiFetch<{
        total: number;
        unexported_total?: number;
        scope_total?: number;
        scope_unexported_total?: number;
        needs_review_total?: number;
        reviewed_total?: number;
        unreviewed_total?: number;
        available_polis?: string[];
        items: KodingItem[];
      }>(`/koding?${qs.toString()}`);
    },
  });

  const aiTestMutation = useMutation({
    mutationFn: () =>
      apiFetch<{
        ok: boolean;
        model?: string;
        tokens_used?: number;
        sample?: { nama?: string; lead_term?: string; kode?: string; deskripsi?: string };
        alert?: AiAlertInfo;
      }>("/koding/ai-test", { method: "POST" }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
      if (res.ok) {
        setSaveErr("");
        const lt = res.sample?.lead_term ? `Lead Term "${res.sample.lead_term}" -> ` : "";
        const kd = res.sample?.kode ? `Kamus ${res.sample.kode}` : "Kamus aktif";
        setSaveSuccess(
          `AI Aktif (${res.model || "OK"}): uji coba sukses (${lt}${kd}, ${res.tokens_used || 0} token).`
        );
      } else {
        setSaveSuccess("");
        setSaveErr(
          res.alert?.title
            ? `${res.alert.title}: ${res.alert.message || ""}`
            : "Uji koneksi AI gagal. Periksa API Key atau kuota."
        );
      }
    },
    onError: (err: unknown) => {
      setSaveSuccess("");
      setSaveErr(err instanceof Error ? err.message : "Gagal menguji koneksi AI.");
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
    },
  });

  const reviewMutation = useMutation({
    mutationFn: ({ id, reviewed }: { id: number; reviewed: boolean }) =>
      apiFetch<KodingItem>(`/koding/${id}/review`, {
        method: "PATCH",
        body: JSON.stringify({ reviewed }),
      }),
    onSuccess: async (updated, vars) => {
      setSaveErr("");
      setSaveSuccess(
        vars.reviewed
          ? `SEP ${updated.no_sep} ditandai Sudah Direview / OK.`
          : `Status review OK pada SEP ${updated.no_sep} dibatalkan.`
      );
      queryClient.setQueryData<{ total: number; items: KodingItem[] }>(
        [
          "koding-list",
          tanggalAwal,
          tanggalAkhir,
          appliedSearch,
          selectedPoli,
          onlyUnexported,
          statusFilter,
          reviewFilter,
          page,
        ],
        (prev) =>
          prev
            ? {
                ...prev,
                items: prev.items.map((it) => (it.id === updated.id ? { ...it, ...updated } : it)),
              }
            : prev
      );
      await queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      await queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
    },
    onError: (err: unknown) => {
      setSaveSuccess("");
      setSaveErr(err instanceof Error ? err.message : "Gagal memperbarui status review.");
    },
  });

  const reviewBatchMutation = useMutation({
    mutationFn: ({ check_ids, reviewed }: { check_ids: number[]; reviewed: boolean }) =>
      apiFetch<{ updated: number; reviewed: boolean }>("/koding/review-batch", {
        method: "POST",
        body: JSON.stringify({ check_ids, reviewed }),
      }),
    onSuccess: async (res) => {
      setSaveErr("");
      setSaveSuccess(
        res.reviewed
          ? `${res.updated} SEP di halaman ini ditandai Sudah Direview / OK.`
          : `Status review OK pada ${res.updated} SEP dibatalkan.`
      );
      await queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      await queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
    },
    onError: (err: unknown) => {
      setSaveSuccess("");
      setSaveErr(err instanceof Error ? err.message : "Gagal menandai review massal.");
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
        [
          "koding-list",
          tanggalAwal,
          tanggalAkhir,
          appliedSearch,
          selectedPoli,
          onlyUnexported,
          statusFilter,
          reviewFilter,
          page,
        ],
        (prev) =>
          prev
            ? {
                ...prev,
                items: prev.items.map((it) => (it.id === updated.id ? updated : it)),
              }
            : prev
      );
      await queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      await queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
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

  function openCodeInWhoDict(rawCode: string) {
    const first = (rawCode || "")
      .split(/[,+]/)[0]
      .replace(/[†*]/g, "")
      .trim()
      .split(/\s+/)[0];
    if (!first) return;
    setDictFocusCode(first);
    setActiveTab("kamus-who");
  }

  function openCodeInIcd9Dict(rawCode: string) {
    const first = (rawCode || "")
      .split(/[,+;]/)[0]
      .trim()
      .split(/\s+/)[0];
    if (!first) return;
    setDict9FocusCode(first);
    setActiveTab("kamus-icd9");
  }

  function openSepInCaseValidator(item: KodingItem) {
    const built: CaseInputRow[] = [];
    for (const d of item.diagnosa_rows) {
      const text = (d.diagnosa || "").trim();
      const rawCode = (d.icd10 || "").trim();
      if (!rawCode && (!text || text === "-")) continue;
      const codes = rawCode
        ? rawCode.match(/[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?/gi) ??
          rawCode
            .split(/[,+\s]+/)
            .map((c) => c.replace(/[†*]/g, "").trim())
            .filter(Boolean)
        : [""];
      for (const c of codes) {
        built.push({
          diagnosis_text: text === "-" ? "" : text,
          code: c,
        });
      }
    }
    if (built.length === 0) return;
    setCaseSeedIcd9Codes(null);
    setCaseSeedRows(built);
    setCaseSeedLabel(`SEP ${item.no_sep}`);
    setActiveTab("uji-kaidah");
  }

  function openSepInIcd9CaseValidator(item: KodingItem) {
    const codes: string[] = [];
    for (const t of item.tindakan_rows) {
      const raw = (t.icd9 || "").trim();
      if (!raw) continue;
      const matches = raw.match(/[0-9]{2}(?:\.[0-9]{1,2})?/g) ?? [raw];
      for (const m of matches) {
        if (m && !codes.includes(m)) codes.push(m);
      }
    }
    if (codes.length === 0) return;
    setCaseSeedRows(null);
    setCaseSeedIcd9Codes(codes);
    setCaseSeedLabel(`SEP ${item.no_sep}`);
    setActiveTab("uji-kaidah");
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
        icd10_db_is_im: parts.length > 1 ? Boolean(entry.is_im || next[idx]?.icd10_db_is_im) : Boolean(entry.is_im),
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

  const filteredItems = (hasActiveFilter ? data?.items || [] : []).slice(
    0,
    MAX_SEP_PER_PAGE
  );
  const totalMatching = data?.total ?? filteredItems.length;
  const unexportedTotal =
    data?.unexported_total ?? filteredItems.filter((it) => it.is_unexported).length;
  const scopeUnexportedTotal = hasActiveFilter
    ? (data?.scope_unexported_total ?? unexportedTotal)
    : (quickSummary?.unexported_total ?? 0);
  const needsReviewTotal = hasActiveFilter
    ? (data?.needs_review_total ?? 0)
    : (quickSummary?.needs_review_total ?? 0);
  const reviewedTotal = hasActiveFilter
    ? (data?.reviewed_total ?? 0)
    : (quickSummary?.reviewed_total ?? 0);
  const unreviewedTotal = hasActiveFilter
    ? (data?.unreviewed_total ?? 0)
    : (quickSummary?.unreviewed_total ?? 0);
  const unreviewedOnPageIds = filteredItems
    .filter((it) => !it.is_reviewed)
    .map((it) => it.id);
  const availablePolis =
    hasActiveFilter && data?.available_polis && data.available_polis.length > 0
      ? data.available_polis
      : quickSummary?.available_polis || [];
  const totalPages = Math.max(1, Math.ceil(totalMatching / MAX_SEP_PER_PAGE));

  const todayIso = getLocalIsoDate(0);
  const sevenDaysAgoIso = getLocalIsoDate(-6);
  const isTodayActive = tanggalAwal === todayIso && tanggalAkhir === todayIso;
  const isLast7DaysActive = tanggalAwal === sevenDaysAgoIso && tanggalAkhir === todayIso;
  const isLatestDateActive = Boolean(
    quickSummary?.latest_date &&
      tanggalAwal === quickSummary.latest_date &&
      tanggalAkhir === quickSummary.latest_date
  );

  function goToPage(nextPage: number, scrollToTop = false) {
    setPage(nextPage);
    if (scrollToTop) {
      tableTopRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function applyQuickDate(start: string, end: string) {
    setPage(0);
    setTanggalAwal(start);
    setTanggalAkhir(end);
  }

  function resetAllFilters() {
    setPage(0);
    setSearchInput("");
    setAppliedSearch("");
    setTanggalAwal("");
    setTanggalAkhir("");
    setSelectedPoli("");
    setOnlyUnexported(false);
    setStatusFilter("all");
    setReviewFilter("all");
  }

  async function handleExportExcel(onlyUnexportedExport = false) {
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
          poli: selectedPoli || null,
          status_filter: statusFilter !== "all" ? statusFilter : null,
          review_filter: reviewFilter !== "all" ? reviewFilter : null,
          only_unexported: onlyUnexportedExport || onlyUnexported,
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
      const exportNew = onlyUnexportedExport || onlyUnexported;
      a.download = `koding_icd_${cleanPeriode}${exportNew ? "_baru" : ""}.xlsx`;
      a.click();
      URL.revokeObjectURL(objectUrl);
      setSaveSuccess(
        exportNew
          ? "File Excel khusus berkas baru / belum diexport berhasil diunduh."
          : "File Excel data koding berhasil diunduh."
      );
      await queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      await queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
    } catch (err: unknown) {
      setSaveErr(
        err instanceof Error ? err.message : "Gagal mengekspor data koding ke Excel."
      );
    } finally {
      setExporting(false);
    }
  }

  function renderDiagCards(item: KodingItem, diagList: DiagnosaRow[], isEditing: boolean) {
    const isCompact = viewMode === "compact" && !isEditing;
    const bawaanList = (item.diagnosa_bawaan || []).filter(
      (b) => b.diagnosa && b.diagnosa.trim() !== "-"
    );
    const sameAsBawaan =
      bawaanList.length === diagList.length &&
      bawaanList.every(
        (b, idx) =>
          b.diagnosa.trim().toLowerCase() ===
          (diagList[idx]?.diagnosa || "").trim().toLowerCase()
      );
    const showBawaan = bawaanList.length > 0 && (!sameAsBawaan || bawaanList.length > 1);
    const bawaanInlineText = bawaanList
      .map((b) => (bawaanList.length > 1 ? `${b.poli}: ${b.diagnosa}` : b.diagnosa))
      .join(" | ");
    const canCheckKaidah10 =
      !isEditing &&
      diagList.some((d) => d.icd10 || (d.diagnosa && d.diagnosa !== "-"));

    return (
      <div className={isCompact ? "min-w-0 space-y-1.5" : "min-w-0 space-y-2"}>
        {showBawaan &&
          (isCompact ? (
            <div
              title={`Diagnosa Bawaan (Asli Dokter): ${bawaanInlineText}`}
              className="truncate rounded-md border border-slate-200/80 bg-slate-50 px-2 py-1 text-[11px] text-slate-600"
            >
              <span className="font-semibold text-slate-700">Asli: </span>
              {bawaanInlineText}
            </div>
          ) : (
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-[11px] leading-relaxed text-slate-700">
              <div className="font-bold uppercase tracking-wide text-slate-600">
                Diagnosa Bawaan (Asli Dokter)
              </div>
              {bawaanList.map((b, bIdx) => (
                <div
                  key={bIdx}
                  className="mt-0.5 break-words [overflow-wrap:anywhere]"
                >
                  {bawaanList.length > 1 ? (
                    <span className="font-semibold text-slate-800">{b.poli} : </span>
                  ) : null}
                  <span>{b.diagnosa}</span>
                </div>
              ))}
            </div>
          ))}
        {diagList.map((d, dIdx) => {
          const isValidDb = d.icd10_db_status === "exact" || d.icd10_db_status === "parent";
          const isWarnDb = d.icd10_db_status === "partial" || d.icd10_db_status === "upgrade_bab_xv";
          const isNotFoundDb = d.icd10_db_status === "not_found";
          return (
            <div
              key={dIdx}
              className={`flex min-w-0 w-full flex-col rounded-lg border border-slate-200 bg-white ${
                isCompact ? "gap-1.5 px-2.5 py-1.5" : "gap-2 p-2.5"
              }`}
            >
              <div className="min-w-0 w-full space-y-0.5">
                {diagList.length > 1 && (
                  <div className="break-words text-[10px] font-bold uppercase tracking-wide text-bpjs-700">
                    {d.poli}
                  </div>
                )}
                <div className="break-words [overflow-wrap:anywhere] text-xs font-medium leading-snug text-slate-900">
                  {d.diagnosa}
                </div>
              </div>

              {isCompact ? (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <div className="flex min-w-0 flex-wrap items-center gap-1">
                      <span
                        title={d.icd10_db_deskripsi || d.deskripsi_icd10 || ""}
                        className={`inline-flex max-w-full flex-wrap items-center gap-1 rounded-md px-1.5 py-0.5 font-mono text-[11px] font-bold tabular-nums ${
                          isNotFoundDb
                            ? "border border-rose-300 bg-rose-50 text-rose-800"
                            : isWarnDb
                            ? "border border-amber-300 bg-amber-50 text-amber-900"
                            : d.icd10 && d.icd10_db_is_im
                            ? "border border-indigo-300 bg-indigo-50 text-indigo-900"
                            : d.icd10
                            ? "border border-bpjs-500/30 bg-bpjs-100 text-bpjs-900"
                            : "border border-slate-200 bg-slate-100 text-slate-700"
                        }`}
                      >
                        <span>{d.icd10 || "-"}</span>
                        {d.icd10_db_is_im && d.icd10 && (
                          <span className="rounded bg-indigo-600 px-1 text-[9px] font-bold text-white">
                            IM
                          </span>
                        )}
                      </span>
                      {d.icd10 && d.icd10_db_status && (
                        <span
                          title={d.icd10_db_deskripsi || d.deskripsi_icd10 || ""}
                          className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            isNotFoundDb
                              ? "bg-rose-100 text-rose-800"
                              : isWarnDb
                              ? "bg-amber-100 text-amber-900"
                              : d.icd10_db_is_im
                              ? "bg-indigo-100 text-indigo-900"
                              : "bg-emerald-100 text-emerald-800"
                          }`}
                        >
                          {isValidDb
                            ? d.icd10_db_is_im
                              ? "Valid IM"
                              : "Valid DB"
                            : d.icd10_db_status === "partial"
                            ? "Sebagian DB"
                            : d.icd10_db_status === "upgrade_bab_xv"
                            ? "Perlu Bab XV"
                            : "Tidak di DB"}
                        </span>
                      )}
                      {d.icd10_replaced_by_db && d.icd10_ai_awal && (
                        <span
                          title={`Kode AI awal (${d.icd10_ai_awal}) diganti ke ${d.icd10} sesuai DB`}
                          className="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-900"
                        >
                          DB←{d.icd10_ai_awal}
                        </span>
                      )}
                      {d.icd10_lead_term && (
                        <span
                          title={`Lead Term AI: ${d.icd10_lead_term}${d.icd10_istilah_klinis ? ` (${d.icd10_istilah_klinis})` : ""}`}
                          className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700"
                        >
                          LT: {d.icd10_lead_term}
                        </span>
                      )}
                    </div>
                    {d.icd10 && (
                      <button
                        type="button"
                        onClick={() => openCodeInWhoDict(d.icd10)}
                        title={`Lihat ${d.icd10} di Kamus WHO Vol. 1`}
                        className="shrink-0 rounded border border-slate-300 bg-slate-50 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700 hover:bg-bpjs-50 hover:text-bpjs-700"
                      >
                        Vol. 1
                      </button>
                    )}
                  </div>
                  {(isNotFoundDb || d.icd10_db_status === "upgrade_bab_xv") && d.icd10_db_saran ? (
                    <div className="flex flex-wrap items-center justify-between gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-900">
                      <span className="min-w-0 flex-1 break-words">
                        Saran: <strong className="font-mono">{d.icd10_db_saran}</strong>
                        {d.icd10_db_saran_deskripsi ? ` — ${d.icd10_db_saran_deskripsi}` : ""}
                      </span>
                      {canEdit && (
                        <button
                          type="button"
                          disabled={saveMutation.isPending}
                          onClick={() => {
                            const nextDiags = item.diagnosa_rows.map((row, idx) =>
                              idx === dIdx
                                ? {
                                    ...row,
                                    icd10: d.icd10_db_saran || row.icd10,
                                    deskripsi_icd10:
                                      d.icd10_db_saran_deskripsi || row.deskripsi_icd10,
                                    icd10_ai_awal: row.icd10,
                                    icd10_replaced_by_db: true,
                                  }
                                : row
                            );
                            saveMutation.mutate({
                              id: item.id,
                              diagnosa_rows: nextDiags,
                              tindakan_rows: item.tindakan_rows,
                            });
                          }}
                          className="shrink-0 rounded border border-amber-400 bg-white px-2 py-0.5 text-[10px] font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
                        >
                          Ganti ke {d.icd10_db_saran}
                        </button>
                      )}
                    </div>
                  ) : null}
                </>
              ) : (
                <>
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
                        onFocus={() => setActiveField({ type: "icd10", index: dIdx })}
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
                        title={d.icd10_db_deskripsi || d.deskripsi_icd10 || ""}
                        className={`inline-flex max-w-full flex-wrap items-center gap-1.5 break-words rounded-md px-2 py-0.5 font-mono text-xs font-bold tabular-nums ${
                          isNotFoundDb
                            ? "border border-rose-300 bg-rose-50 text-rose-800"
                            : isWarnDb
                            ? "border border-amber-300 bg-amber-50 text-amber-900"
                            : d.icd10 && d.icd10_db_is_im
                            ? "border border-indigo-300 bg-indigo-50 text-indigo-900"
                            : d.icd10
                            ? "border border-bpjs-500/30 bg-bpjs-100 text-bpjs-900"
                            : "border border-slate-200 bg-slate-100 text-slate-700"
                        }`}
                      >
                        <span>
                          {d.icd10_db_is_im && d.icd10 ? `ICD-10 IM: ${d.icd10}` : `ICD-10: ${d.icd10 || "-"}`}
                        </span>
                        {d.icd10_db_is_im && d.icd10 && (
                          <span className="rounded bg-indigo-600 px-1 py-0.2 text-[10px] font-bold text-white">
                            IM
                          </span>
                        )}
                      </span>
                    )}
                  </div>
                  {!isEditing && d.icd10 && d.icd10_db_status && (
                    <div
                      className={`rounded-md border px-2 py-1 text-[11px] leading-snug ${
                        isNotFoundDb
                          ? "border-rose-200 bg-rose-50/70 text-rose-900"
                          : isWarnDb
                          ? "border-amber-200 bg-amber-50/70 text-amber-900"
                          : d.icd10_db_is_im
                          ? "border-indigo-200 bg-indigo-50/70 text-indigo-950"
                          : "border-emerald-200 bg-emerald-50/70 text-emerald-900"
                      }`}
                    >
                      <div className="flex flex-wrap items-center gap-1.5 font-semibold">
                        <span>
                          {d.icd10_db_status === "exact"
                            ? d.icd10_db_is_im
                              ? "Valid DB ICD-10 IM"
                              : "Valid DB ICD-10"
                            : d.icd10_db_status === "parent"
                            ? `Valid DB (Kat. ${d.icd10_db_kode || d.icd10})`
                            : d.icd10_db_status === "partial"
                            ? `Sebagian di DB (${d.icd10_db_kode || "-"})`
                            : d.icd10_db_status === "upgrade_bab_xv"
                            ? "Perlu kode kombinasi Bab XV"
                            : "Tidak ditemukan di DB ICD-10"}
                        </span>
                        {d.icd10_db_is_im && (
                          <span className="rounded bg-indigo-600 px-1 py-0.2 text-[10px] font-bold text-white">
                            IM
                          </span>
                        )}
                        {d.icd10_replaced_by_db && d.icd10_ai_awal && (
                          <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-900">
                            Diganti DB (AI: {d.icd10_ai_awal})
                          </span>
                        )}
                      </div>
                      {d.icd10_db_deskripsi ? (
                        <p className="mt-0.5 break-words text-slate-700">
                          {d.icd10_db_deskripsi}
                        </p>
                      ) : null}
                      {d.icd10_lead_term ? (
                        <p className="mt-0.5 text-[10px] text-slate-600">
                          Lead Term AI: <strong className="text-slate-800">{d.icd10_lead_term}</strong>
                          {d.icd10_istilah_klinis ? ` (${d.icd10_istilah_klinis})` : ""}
                        </p>
                      ) : null}
                      {(isNotFoundDb || d.icd10_db_status === "upgrade_bab_xv") && d.icd10_db_saran ? (
                        <div className="mt-1.5 flex flex-col items-start gap-1.5 border-t border-amber-200/70 pt-1.5">
                          <p className="w-full break-words [overflow-wrap:anywhere] font-medium text-amber-900">
                            Saran DB: <span className="font-mono font-bold">{d.icd10_db_saran}</span>
                            {d.icd10_db_saran_deskripsi ? `: ${d.icd10_db_saran_deskripsi}` : ""}
                          </p>
                          {canEdit && (
                            <button
                              type="button"
                              disabled={saveMutation.isPending}
                              onClick={() => {
                                const nextDiags = item.diagnosa_rows.map((row, idx) =>
                                  idx === dIdx
                                    ? {
                                        ...row,
                                        icd10: d.icd10_db_saran || row.icd10,
                                        deskripsi_icd10:
                                          d.icd10_db_saran_deskripsi || row.deskripsi_icd10,
                                        icd10_ai_awal: row.icd10,
                                        icd10_replaced_by_db: true,
                                      }
                                    : row
                                );
                                saveMutation.mutate({
                                  id: item.id,
                                  diagnosa_rows: nextDiags,
                                  tindakan_rows: item.tindakan_rows,
                                });
                              }}
                              className="rounded-md border border-amber-400 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
                            >
                              Ganti ke {d.icd10_db_saran}
                            </button>
                          )}
                        </div>
                      ) : null}
                    </div>
                  )}
                  {!isEditing && d.icd10 && (
                    <div className="flex flex-wrap justify-end gap-1.5 pt-0.5">
                      <button
                        type="button"
                        onClick={() => openCodeInWhoDict(d.icd10)}
                        className="rounded border border-slate-300 bg-slate-50 px-2 py-0.5 text-[11px] font-semibold text-slate-700 hover:bg-bpjs-50 hover:text-bpjs-700"
                      >
                        Lihat Vol. 1
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          );
        })}

        {!isEditing && item.kaidah_kasus_icd10?.status_kasus ? (
          <div
            className={`rounded-lg border px-2.5 py-1.5 text-[11px] leading-snug ${
              item.kaidah_kasus_icd10.status_kasus === "VALID"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : item.kaidah_kasus_icd10.status_kasus === "PERLU_REVIEW"
                ? "border-amber-300 bg-amber-50 text-amber-800"
                : "border-rose-300 bg-rose-50 text-rose-800"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <span className="font-semibold">
                {isCompact ? "Kaidah ICD-10: " : "Uji Kaidah Kasus ICD-10: "}
                {item.kaidah_kasus_icd10.status_kasus}
              </span>
              {canCheckKaidah10 && (
                <button
                  type="button"
                  onClick={() => openSepInCaseValidator(item)}
                  className="inline-flex items-center gap-1 rounded border border-current/25 bg-white/80 px-1.5 py-0.5 text-[10px] font-semibold hover:bg-white"
                >
                  <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                  {isCompact ? "Cek Vol. 1" : "Cek Kaidah Vol. 1"}
                </button>
              )}
            </div>
            {(item.kaidah_kasus_icd10.kode_gabungan_diterapkan?.length ?? 0) > 0 && (
              <div className="mt-0.5">
                Kode Gabungan Diterapkan:{" "}
                <span className="font-mono font-bold">
                  {item.kaidah_kasus_icd10.kode_gabungan_diterapkan
                    ?.map(
                      (g) =>
                        `${g.kode_gabungan}${
                          g.dari_kode?.length ? ` (${g.dari_kode.join(" + ")})` : ""
                        }`
                    )
                    .join(", ")}
                </span>
              </div>
            )}
            {(item.kaidah_kasus_icd10.saran_kode_gabungan?.length ?? 0) > 0 && (
              <div className="mt-0.5">
                Saran Gabungan:{" "}
                <span className="font-mono font-bold">
                  {item.kaidah_kasus_icd10.saran_kode_gabungan
                    ?.map((g) => g.kode_gabungan)
                    .join(", ")}
                </span>
              </div>
            )}
            {(item.kaidah_kasus_icd10.konflik_excludes?.length ?? 0) > 0 && (
              <div className="mt-0.5">
                Konflik Excludes:{" "}
                <span className="font-mono font-bold">
                  {item.kaidah_kasus_icd10.konflik_excludes
                    ?.map((e) => `${e.kode_sumber} vs ${e.kode_konflik}`)
                    .join(", ")}
                </span>
              </div>
            )}
            {(item.kaidah_kasus_icd10.isu_dagger_asterisk?.length ?? 0) > 0 && (
              <div className="mt-0.5 space-y-0.5">
                {item.kaidah_kasus_icd10.isu_dagger_asterisk?.map((da, idx) => (
                  <div key={idx}>{da.alasan}</div>
                ))}
              </div>
            )}
          </div>
        ) : (
          canCheckKaidah10 && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => openSepInCaseValidator(item)}
                className="inline-flex min-h-[30px] items-center gap-1 rounded-lg border border-bpjs-500/40 bg-bpjs-50 px-2 py-0.5 text-[11px] font-semibold text-bpjs-700 hover:bg-bpjs-100"
              >
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                Cek Kaidah Vol. 1 SEP Ini
              </button>
            </div>
          )
        )}
      </div>
    );
  }

  function renderTindCards(item: KodingItem, tindList: TindakanRow[], isEditing: boolean) {
    const isCompact = viewMode === "compact" && !isEditing;
    const tindBawaanList = (item.tindakan_bawaan || []).filter(
      (b) => b.tindakan && b.tindakan.trim() !== "-"
    );
    const sameAsBawaan =
      tindBawaanList.length === tindList.length &&
      tindBawaanList.every(
        (b, idx) =>
          b.tindakan.trim().toLowerCase() ===
          (tindList[idx]?.tindakan || "").trim().toLowerCase()
      );
    const showTindBawaan = tindBawaanList.length > 0 && !sameAsBawaan;
    const tindBawaanInlineText = tindBawaanList
      .map((b) => (tindBawaanList.length > 1 ? `${b.poli}: ${b.tindakan}` : b.tindakan))
      .join(" | ");
    const canCheckKaidah9 =
      !isEditing && tindList.some((t) => t.icd9 && t.icd9.trim() !== "-");

    if (tindList.length === 0 && !showTindBawaan) {
      return <span className="text-slate-600">-</span>;
    }
    return (
      <div className={isCompact ? "min-w-0 space-y-1.5" : "min-w-0 space-y-2"}>
        {showTindBawaan &&
          (isCompact ? (
            <div
              title={`Tindakan Bawaan (Asli Dokter): ${tindBawaanInlineText}`}
              className="truncate rounded-md border border-slate-200/80 bg-slate-50 px-2 py-1 text-[11px] text-slate-600"
            >
              <span className="font-semibold text-slate-700">Asli: </span>
              {tindBawaanInlineText}
            </div>
          ) : (
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-[11px] leading-relaxed text-slate-700">
              <div className="font-bold uppercase tracking-wide text-slate-600">
                Tindakan Bawaan (Asli Dokter)
              </div>
              {tindBawaanList.map((b, bIdx) => (
                <div
                  key={bIdx}
                  className="mt-0.5 break-words [overflow-wrap:anywhere]"
                >
                  {tindBawaanList.length > 1 ? (
                    <span className="font-semibold text-slate-800">{b.poli}: </span>
                  ) : null}
                  <span>{b.tindakan}</span>
                </div>
              ))}
            </div>
          ))}
        {tindList.map((t, tIdx) => (
          <div
            key={tIdx}
            className={`flex min-w-0 w-full flex-col rounded-lg border border-slate-200 bg-white ${
              isCompact ? "gap-1.5 px-2.5 py-1.5" : "gap-2 p-2.5"
            }`}
          >
            <div className="min-w-0 w-full space-y-0.5">
              {item.poliklinik.length > 1 && t.poli && (
                <div className="break-words text-[10px] font-semibold text-slate-600">
                  {t.poli}
                </div>
              )}
              <div className="break-words [overflow-wrap:anywhere] text-xs font-medium leading-snug text-slate-800">
                {t.tindakan}
              </div>
            </div>

            {isCompact ? (
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex min-w-0 flex-wrap items-center gap-1">
                  {t.sumber === "teks_dokter" && t.icd9 && (
                    <span className="inline-flex items-center rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 text-[10px] font-semibold text-sky-800">
                      Dokter
                    </span>
                  )}
                  <span
                    title={t.icd9_db_deskripsi || t.deskripsi_icd9 || ""}
                    className={`inline-flex max-w-full flex-wrap items-center rounded-md px-1.5 py-0.5 font-mono text-[11px] font-bold tabular-nums ${
                      t.icd9
                        ? "border border-emerald-200 bg-emerald-50 text-emerald-800"
                        : "border border-slate-200 bg-slate-100 text-slate-700"
                    }`}
                  >
                    {t.icd9 || "-"}
                  </span>
                  {t.icd9 && t.icd9_valid_db === true && (
                    <span
                      title={t.icd9_db_deskripsi || ""}
                      className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800"
                    >
                      Valid DB
                    </span>
                  )}
                  {t.icd9 && t.icd9_valid_db === false && (
                    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                      Perlu Cek DB
                    </span>
                  )}
                  {t.icd9_replaced_by_db && t.icd9_ai_awal && (
                    <span
                      title={`Koreksi leadterm dari ${t.icd9_ai_awal}`}
                      className="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-900"
                    >
                      DB←{t.icd9_ai_awal}
                    </span>
                  )}
                  {t.icd9_lead_term && (
                    <span
                      title={`Lead Term AI: ${t.icd9_lead_term}${t.icd9_istilah_klinis ? ` (${t.icd9_istilah_klinis})` : ""}`}
                      className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700"
                    >
                      LT: {t.icd9_lead_term}
                    </span>
                  )}
                </div>
                {t.icd9 && (
                  <button
                    type="button"
                    onClick={() => openCodeInIcd9Dict(t.icd9)}
                    title={`Lihat ${t.icd9} di Kamus ICD-9-CM`}
                    className="shrink-0 rounded border border-emerald-300 bg-emerald-50/60 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-900 hover:bg-emerald-100"
                  >
                    ICD-9
                  </button>
                )}
              </div>
            ) : (
              <>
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
                      onFocus={() => setActiveField({ type: "icd9", index: tIdx })}
                      onChange={(e) => {
                        const next = [...draftTindakan];
                        next[tIdx] = { ...next[tIdx], icd9: e.target.value };
                        setDraftTindakan(next);
                      }}
                      className="w-full max-w-[132px] rounded-md border border-emerald-500 px-2 py-1 font-mono text-xs font-bold tabular-nums text-emerald-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600"
                    />
                  ) : (
                    <div className="flex flex-wrap items-center gap-1.5">
                      {t.sumber === "teks_dokter" && t.icd9 && (
                        <span className="inline-flex items-center rounded-md border border-sky-200 bg-sky-50 px-1.5 py-0.5 text-[10px] font-semibold text-sky-800">
                          Asli Dokter
                        </span>
                      )}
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
                    </div>
                  )}
                </div>
                {!isEditing && t.icd9_valid_db === true && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50/70 px-2 py-1 text-[11px] text-emerald-900">
                    <div className="min-w-0 flex-1">
                      <span className="font-semibold">Valid DB ICD-9</span>
                      {t.icd9_replaced_by_db && t.icd9_ai_awal ? (
                        <span className="ml-1 text-emerald-700">
                          (koreksi leadterm dari {t.icd9_ai_awal})
                        </span>
                      ) : null}
                      {t.icd9_db_deskripsi ? (
                        <div className="truncate text-[10px] text-emerald-800" title={t.icd9_db_deskripsi}>
                          {t.icd9_db_deskripsi}
                        </div>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      onClick={() => openCodeInIcd9Dict(t.icd9)}
                      className="shrink-0 rounded border border-emerald-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-emerald-900 hover:bg-emerald-100"
                    >
                      Lihat ICD-9
                    </button>
                  </div>
                )}
                {!isEditing && t.icd9_valid_db !== true && t.icd9 && (
                  <div className="flex items-center justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-900">
                    <span className="font-semibold">
                      {t.icd9_valid_db === false ? "Perlu Cek DB ICD-9" : "Cek Kamus ICD-9-CM"}
                    </span>
                    <button
                      type="button"
                      onClick={() => openCodeInIcd9Dict(t.icd9)}
                      className="shrink-0 rounded border border-amber-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-amber-900 hover:bg-amber-100"
                    >
                      Lihat ICD-9
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        ))}
        {!isEditing && item.kaidah_kasus_icd9?.status_kasus ? (
          <div
            className={`rounded-lg border px-2.5 py-1.5 text-[11px] leading-snug ${
              item.kaidah_kasus_icd9.status_kasus === "VALID"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-amber-300 bg-amber-50 text-amber-800"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <span className="font-semibold">
                {isCompact ? "Kaidah ICD-9: " : "Uji Kaidah Kasus ICD-9: "}
                {item.kaidah_kasus_icd9.status_kasus}
              </span>
              {canCheckKaidah9 && (
                <button
                  type="button"
                  onClick={() => openSepInIcd9CaseValidator(item)}
                  className="inline-flex items-center gap-1 rounded border border-current/25 bg-white/80 px-1.5 py-0.5 text-[10px] font-semibold hover:bg-white"
                >
                  <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                  {isCompact ? "Cek ICD-9" : "Cek Kaidah ICD-9"}
                </button>
              )}
            </div>
            {(item.kaidah_kasus_icd9.konflik_excludes?.length ?? 0) > 0 && (
              <div className="mt-0.5">
                Konflik Excludes:{" "}
                <span className="font-mono font-bold">
                  {item.kaidah_kasus_icd9.konflik_excludes
                    ?.map((e) => `${e.kode_sumber} vs ${e.kode_konflik}`)
                    .join(", ")}
                </span>
              </div>
            )}
            {(item.kaidah_kasus_icd9.catatan_code_also?.length ?? 0) > 0 && (
              <div className="mt-0.5">
                Code Also:{" "}
                <span className="font-mono font-bold">
                  {item.kaidah_kasus_icd9.catatan_code_also
                    ?.map((c) => c.kode)
                    .join(", ")}
                </span>
              </div>
            )}
            {(item.kaidah_kasus_icd9.peringatan_ina_cbg?.length ?? 0) > 0 && (
              <div className="mt-0.5 space-y-0.5">
                {item.kaidah_kasus_icd9.peringatan_ina_cbg?.map((p, idx) => (
                  <div key={idx}>{p}</div>
                ))}
              </div>
            )}
          </div>
        ) : (
          canCheckKaidah9 && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => openSepInIcd9CaseValidator(item)}
                className="inline-flex min-h-[30px] items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
              >
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                Cek Kaidah ICD-9 SEP Ini
              </button>
            </div>
          )
        )}
      </div>
    );
  }

  function renderRowActions(item: KodingItem, isEditing: boolean, stackDesktop = false) {
    const touchCls = stackDesktop ? "min-h-[36px]" : "min-h-[44px]";
    if (isEditing) {
      return (
        <div
          className={
            stackDesktop
              ? "flex flex-wrap justify-end gap-1.5"
              : "flex shrink-0 flex-wrap gap-1.5"
          }
        >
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
            className={`inline-flex ${touchCls} items-center gap-1 rounded-lg bg-bpjs-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-bpjs-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1`}
          >
            <Check className="h-3.5 w-3.5" aria-hidden="true" />
            Simpan
          </button>
          <button
            type="button"
            aria-label="Batalkan edit kode"
            onClick={() => setEditingId(null)}
            className={`inline-flex ${touchCls} ${stackDesktop ? "min-w-[36px]" : "min-w-[44px]"} items-center justify-center rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1`}
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      );
    }

    const hasDiagPending = item.diagnosa_rows.some(
      (d) =>
        d.diagnosa &&
        d.diagnosa.trim() !== "-" &&
        (!d.icd10.trim() ||
          d.diagnosa.includes(";") ||
          d.diagnosa.includes(" + ") ||
          (d.diagnosa.includes(",") &&
            !/^[A-TV-Z][0-9]{2}/.test(d.diagnosa.trim().toUpperCase())))
    );
    const hasTindPending = item.tindakan_rows.some(
      (t) =>
        t.tindakan &&
        t.tindakan.trim() !== "-" &&
        (!t.icd9.trim() || t.tindakan.includes(";"))
    );
    const isRowIcd10Running =
      runningTarget?.scope === item.id && runningTarget.system === "ICD10";
    const isRowIcd9Running =
      runningTarget?.scope === item.id && runningTarget.system === "ICD9";
    return (
      <div
        className={
          stackDesktop
            ? "flex flex-col items-end gap-1.5"
            : "flex shrink-0 flex-wrap gap-1.5"
        }
      >
        <div className="flex flex-wrap justify-end gap-1.5">
          <button
            type="button"
            disabled={!aiStatus?.configured || aiBatchMutation.isPending}
            onClick={() =>
              aiBatchMutation.mutate({
                check_id: item.id,
                overwrite_existing: !hasDiagPending,
                target_system: "ICD10",
              })
            }
            title={`Auto-Koding khusus ICD-10 untuk SEP ${item.no_sep}`}
            className={`inline-flex ${touchCls} items-center gap-1 rounded-lg border border-bpjs-500/40 bg-bpjs-50 px-2 py-1 text-xs font-semibold text-bpjs-700 hover:bg-bpjs-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 disabled:opacity-50`}
          >
            <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
            {isRowIcd10Running ? "Proses..." : "AI ICD-10"}
          </button>
          <button
            type="button"
            disabled={!aiStatus?.configured || aiBatchMutation.isPending}
            onClick={() =>
              aiBatchMutation.mutate({
                check_id: item.id,
                overwrite_existing: !hasTindPending,
                target_system: "ICD9",
              })
            }
            title={`Auto-Koding khusus ICD-9-CM untuk SEP ${item.no_sep}`}
            className={`inline-flex ${touchCls} items-center gap-1 rounded-lg border border-emerald-300 bg-emerald-50 px-2 py-1 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 disabled:opacity-50`}
          >
            <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
            {isRowIcd9Running ? "Proses..." : "AI ICD-9"}
          </button>
        </div>
        <div className="flex flex-wrap justify-end gap-1.5">
          <button
            type="button"
            disabled={reviewMutation.isPending}
            onClick={() =>
              reviewMutation.mutate({
                id: item.id,
                reviewed: !item.is_reviewed,
              })
            }
            title={
              item.is_reviewed
                ? `Sudah direview${item.reviewed_by ? ` oleh ${item.reviewed_by}` : ""}. Klik untuk membatalkan.`
                : `Tandai SEP ${item.no_sep} sudah selesai direview / OK`
            }
            className={`inline-flex ${touchCls} items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-600 focus-visible:ring-offset-1 disabled:opacity-50 ${
              item.is_reviewed
                ? "border-emerald-600 bg-emerald-600 text-white shadow-sm hover:bg-emerald-700"
                : "border-emerald-300 bg-white text-emerald-800 hover:bg-emerald-50"
            }`}
          >
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            {item.is_reviewed ? "Sudah OK" : "Tandai OK"}
          </button>
          <button
            type="button"
            onClick={() => startEdit(item)}
            className={`inline-flex ${touchCls} items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1`}
          >
            <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
            Edit Kode
          </button>
        </div>
      </div>
    );
  }

  function renderSepBadges(item: KodingItem) {
    if (
      !item.is_konsul &&
      !item.no_sitb &&
      !item.tb_tanpa_sitb &&
      !item.kategori_umur &&
      !item.is_unexported &&
      !item.is_reviewed
    ) {
      return null;
    }
    return (
      <div className="mt-1.5 flex flex-wrap items-center gap-1">
        {item.is_reviewed && (
          <span
            title={
              item.reviewed_by
                ? `Direview oleh ${item.reviewed_by}${item.reviewed_at ? ` (${item.reviewed_at.slice(0, 16).replace("T", " ")} UTC)` : ""}`
                : "Sudah direview / OK"
            }
            className="inline-flex items-center gap-1 rounded-md border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800"
          >
            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
            Sudah OK
          </span>
        )}
        {item.is_unexported && (
          <span className="inline-block rounded-md border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
            Baru / Belum Diexport
          </span>
        )}
        {item.is_konsul && (
          <span className="inline-block rounded-md border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-sky-800">
            Konsul ({item.poliklinik.length} Poli)
          </span>
        )}
        {item.no_sitb && (
          <span className="inline-block break-all rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-800">
            No. SITB: {item.no_sitb}
          </span>
        )}
        {!item.no_sitb && item.tb_tanpa_sitb && (
          <span className="inline-block rounded-md border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
            TB tanpa SITB -&gt; Z03.0
          </span>
        )}
        {item.kategori_umur === "BAYI_NEONATUS" && (
          <span className="inline-block rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-800">
            Bayi &lt; 28 hari
          </span>
        )}
        {item.kategori_umur === "ANAK" && (
          <span className="inline-block rounded-md border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
            {typeof item.umur_tahun === "number" ? `Anak (${item.umur_tahun} th)` : "Pasien Anak"}
          </span>
        )}
      </div>
    );
  }

  const tabList: Array<{ id: "rekam-medis" | "kamus-who" | "kamus-icd9" | "uji-kaidah"; label: string }> = [
    { id: "rekam-medis", label: "Data Koding Rekam Medis" },
    { id: "kamus-who", label: "Kamus ICD-10 (Vol. 1 & Vol. 3)" },
    { id: "kamus-icd9", label: "Kamus ICD-9-CM (Index & Tabular)" },
    { id: "uji-kaidah", label: "Uji Kaidah Kasus (ICD-10+IM & ICD-9)" },
  ];

  return (
    <div className="min-w-0 w-full space-y-5">
      <div className="flex min-w-0 flex-col gap-3 2xl:flex-row 2xl:items-center 2xl:justify-between">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          <Tag className="mt-0.5 h-6 w-6 shrink-0 text-bpjs-700" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <h1 className="break-words text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
              Koding &amp; Kamus ICD-10 / ICD-9-CM
            </h1>
            <p className="break-words text-sm text-slate-600">
              AI bertugas memisahkan diagnosa/tindakan (Split) &amp; mencari Lead Term, lalu kode akhir diambil dan divalidasi langsung dari Kamus ICD-10+IM &amp; ICD-9-CM.
            </p>
            {aiStatus && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                {aiStatus.configured && aiStatus.health_status === "ok" ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-900">
                    <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" aria-hidden="true" />
                    AI Aktif ({aiStatus.model}) • Split &amp; Lead Term → Kamus ICD-10+IM &amp; ICD-9
                  </span>
                ) : aiStatus.configured ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-300 bg-rose-50 px-2.5 py-0.5 text-[11px] font-semibold text-rose-900">
                    <span className="h-2 w-2 rounded-full bg-rose-500" aria-hidden="true" />
                    AI Perlu Perhatian ({aiStatus.last_error?.title || aiStatus.latest_upload_alert?.title || "Cek Koneksi"})
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-900">
                    <span className="h-2 w-2 rounded-full bg-amber-500" aria-hidden="true" />
                    AI Belum Aktif (API Key belum diisi)
                  </span>
                )}
                {canEdit && aiStatus.configured && (
                  <button
                    type="button"
                    disabled={aiTestMutation.isPending}
                    onClick={() => aiTestMutation.mutate()}
                    className="inline-flex items-center gap-1 rounded-full border border-slate-300 bg-white px-2.5 py-0.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3 w-3 ${aiTestMutation.isPending ? "animate-spin" : ""}`}
                      aria-hidden="true"
                    />
                    {aiTestMutation.isPending ? "Menguji AI..." : "Uji Koneksi AI"}
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
        {activeTab === "rekam-medis" && (
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {canEdit && (
            <>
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
                    target_system: "ICD10",
                  })
                }
                title={
                  !aiStatus?.configured
                    ? "AI_API_KEY belum dikonfigurasi di backend"
                    : !hasActiveFilter
                    ? "Filter atau cari data koding terlebih dahulu"
                    : `Auto-Koding khusus ICD-10 pada ${filteredItems.length} SEP yang tampil`
                }
                className="inline-flex min-h-[44px] max-w-full items-center gap-1.5 whitespace-normal rounded-lg bg-bpjs-600 px-3.5 py-2 text-left text-xs font-semibold text-white shadow-sm hover:bg-bpjs-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 disabled:opacity-50 sm:min-h-[36px] sm:whitespace-nowrap sm:py-1.5"
              >
                <Cpu className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="break-words">
                  {runningTarget?.scope === "collective" &&
                  runningTarget.system === "ICD10"
                    ? collectiveProgress
                      ? `Proses ICD-10 (${collectiveProgress.done}/${collectiveProgress.total})...`
                      : `Proses ICD-10 (${filteredItems.length} SEP)...`
                    : "Auto-Koding AI ICD-10"}
                </span>
              </button>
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
                    target_system: "ICD9",
                  })
                }
                title={
                  !aiStatus?.configured
                    ? "AI_API_KEY belum dikonfigurasi di backend"
                    : !hasActiveFilter
                    ? "Filter atau cari data koding terlebih dahulu"
                    : `Auto-Koding khusus ICD-9-CM pada ${filteredItems.length} SEP yang tampil`
                }
                className="inline-flex min-h-[44px] max-w-full items-center gap-1.5 whitespace-normal rounded-lg border border-bpjs-600 bg-white px-3.5 py-2 text-left text-xs font-semibold text-bpjs-700 shadow-sm hover:bg-bpjs-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 disabled:opacity-50 sm:min-h-[36px] sm:whitespace-nowrap sm:py-1.5"
              >
                <Cpu className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="break-words">
                  {runningTarget?.scope === "collective" &&
                  runningTarget.system === "ICD9"
                    ? collectiveProgress
                      ? `Proses ICD-9 (${collectiveProgress.done}/${collectiveProgress.total})...`
                      : `Proses ICD-9 (${filteredItems.length} SEP)...`
                    : "Auto-Koding AI ICD-9"}
                </span>
              </button>
            </>
          )}
          {canEdit && (
            <button
              type="button"
              disabled={kaidahBatchMutation.isPending || aiBatchMutation.isPending}
              onClick={() => kaidahBatchMutation.mutate()}
              title="Jalankan Uji Kaidah Kasus ICD-10 + IM dan ICD-9-CM tanpa memakai token AI"
              className="inline-flex min-h-[44px] max-w-full items-center gap-1.5 whitespace-normal rounded-lg border border-emerald-600 bg-emerald-50 px-3.5 py-2 text-left text-xs font-semibold text-emerald-900 shadow-sm hover:bg-emerald-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-600 focus-visible:ring-offset-1 disabled:opacity-50 sm:min-h-[36px] sm:whitespace-nowrap sm:py-1.5"
            >
              <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>
                {kaidahBatchMutation.isPending
                  ? "Menjalankan Uji Kaidah..."
                  : "Uji Kaidah (ICD-10+IM & ICD-9)"}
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
            disabled={isLoading || exporting || totalMatching === 0}
            onClick={() => handleExportExcel(false)}
            title="Unduh Excel semua data koding sesuai filter (berkas baru/susulan ditandai kuning)"
            className="inline-flex min-h-[44px] max-w-full items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 disabled:opacity-50 sm:min-h-[36px] sm:py-1.5"
          >
            <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {exporting
              ? "Mengekspor..."
              : `Export Excel (${totalMatching})`}
          </button>
          <button
            type="button"
            disabled={isLoading || exporting || unexportedTotal === 0}
            onClick={() => handleExportExcel(true)}
            title="Unduh Excel khusus berkas baru / susulan yang belum pernah diexport"
            className="inline-flex min-h-[44px] max-w-full items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900 shadow-sm hover:bg-amber-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-600 focus-visible:ring-offset-1 disabled:opacity-50 sm:min-h-[36px] sm:py-1.5"
          >
            <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {exporting
              ? "Mengekspor..."
              : `Export Baru / Susulan (${unexportedTotal})`}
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
        )}
      </div>

      <div
        role="tablist"
        aria-label="Mode kerja koding dan kamus ICD-10"
        className="flex flex-wrap gap-2 border-b border-slate-200 pb-2"
      >
        {tabList.map((tab, idx) => {
          const isSelected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              id={`koding-tab-${tab.id}`}
              aria-selected={isSelected}
              aria-controls={`koding-panel-${tab.id}`}
              tabIndex={isSelected ? 0 : -1}
              onClick={() => setActiveTab(tab.id)}
              onKeyDown={(e) => {
                if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                  e.preventDefault();
                  const delta = e.key === "ArrowRight" ? 1 : -1;
                  const nextIdx = (idx + delta + tabList.length) % tabList.length;
                  const nextTab = tabList[nextIdx];
                  setActiveTab(nextTab.id);
                  document.getElementById(`koding-tab-${nextTab.id}`)?.focus();
                }
              }}
              className={`min-h-[44px] rounded-lg border px-3.5 py-2 text-xs font-semibold transition-colors sm:min-h-[36px] sm:py-1.5 ${
                isSelected
                  ? "border-bpjs-600 bg-bpjs-600 text-white shadow-sm"
                  : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {activeTab === "kamus-who" && (
        <section
          role="tabpanel"
          id="koding-panel-kamus-who"
          aria-labelledby="koding-tab-kamus-who"
        >
          <Icd10DictionaryTab
            canEdit={canEdit}
            initialCode={dictFocusCode}
            onClearInitialCode={() => setDictFocusCode(null)}
            isEditingSep={editingId !== null}
            onUseCodeInEditor={(kode, deskripsi, isIm) => {
              applyDictCode({
                id: 0,
                sistem: "ICD10",
                kode,
                deskripsi,
                is_im: Boolean(isIm),
                sumber_file: isIm ? "ICD 10 2010 IM.pdf" : "ICD-10 2010",
              });
              setActiveTab("rekam-medis");
            }}
          />
        </section>
      )}

      {activeTab === "kamus-icd9" && (
        <section
          role="tabpanel"
          id="koding-panel-kamus-icd9"
          aria-labelledby="koding-tab-kamus-icd9"
        >
          <Icd9DictionaryTab
            canEdit={canEdit}
            initialCode={dict9FocusCode}
            onClearInitialCode={() => setDict9FocusCode(null)}
            isEditingSep={editingId !== null}
            onUseCodeInEditor={(kode, deskripsi) => {
              applyDictCode({
                id: 0,
                sistem: "ICD9",
                kode,
                deskripsi,
                is_im: false,
                sumber_file: "ICD-9-CM",
              });
              setActiveTab("rekam-medis");
            }}
          />
        </section>
      )}

      {activeTab === "uji-kaidah" && (
        <section
          role="tabpanel"
          id="koding-panel-uji-kaidah"
          aria-labelledby="koding-tab-uji-kaidah"
        >
          <Icd10CaseValidatorTab
            seedRows={caseSeedRows}
            seedIcd9Codes={caseSeedIcd9Codes}
            seedLabel={caseSeedLabel}
            onClearSeed={() => setCaseSeedRows(null)}
            onClearSeedIcd9={() => setCaseSeedIcd9Codes(null)}
            onOpenCodeInDict={(kode) => openCodeInWhoDict(kode)}
            onOpenCodeInIcd9Dict={(kode) => openCodeInIcd9Dict(kode)}
          />
        </section>
      )}

      {activeTab === "rekam-medis" && (
      <section
        role="tabpanel"
        id="koding-panel-rekam-medis"
        aria-labelledby="koding-tab-rekam-medis"
        className="space-y-5"
      >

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

      {aiStatus?.configured &&
        (aiStatus.last_error || aiStatus.latest_upload_alert) &&
        (() => {
          const activeAlert = aiStatus.last_error || aiStatus.latest_upload_alert!;
          const isSevere =
            activeAlert.severity === "error" ||
            activeAlert.code === "quota_exceeded" ||
            activeAlert.code === "auth_invalid" ||
            activeAlert.code === "service_down";
          return (
            <div
              role="alert"
              className={`flex flex-wrap items-start justify-between gap-3 rounded-xl border px-4 py-3 text-xs ${
                isSevere
                  ? "border-rose-300 bg-rose-50 text-rose-950"
                  : "border-amber-300 bg-amber-50 text-amber-950"
              }`}
            >
              <div className="flex min-w-0 flex-1 items-start gap-2.5">
                <AlertTriangle
                  className={`mt-0.5 h-4 w-4 shrink-0 ${
                    isSevere ? "text-rose-700" : "text-amber-700"
                  }`}
                  aria-hidden="true"
                />
                <div className="min-w-0 space-y-0.5">
                  <div className="font-bold">
                    Notifikasi AI: {activeAlert.title || "Kendala Layanan AI"}
                  </div>
                  <p className="leading-relaxed">{activeAlert.message}</p>
                  {activeAlert.filename && (
                    <div className="text-[11px] opacity-85">
                      Batch upload terdampak:{" "}
                      <span className="font-semibold">{activeAlert.filename}</span>
                    </div>
                  )}
                  {activeAlert.detail && (
                    <div className="break-all font-mono text-[11px] opacity-75">
                      Detail: {activeAlert.detail}
                    </div>
                  )}
                </div>
              </div>
              {canEdit && (
                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {activeAlert.batch_id && (
                    <button
                      type="button"
                      disabled={aiBatchMutation.isPending}
                      onClick={() =>
                        aiBatchMutation.mutate({
                          upload_batch_id: activeAlert.batch_id,
                          overwrite_existing: false,
                          target_system: "ALL",
                        })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg bg-bpjs-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50"
                    >
                      <RefreshCw
                        className={`h-3.5 w-3.5 ${
                          aiBatchMutation.isPending ? "animate-spin" : ""
                        }`}
                        aria-hidden="true"
                      />
                      Jalankan Ulang AI Batch Ini
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setShowAiConfig(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                  >
                    <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
                    Pengaturan AI
                  </button>
                </div>
              )}
            </div>
          );
        })()}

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
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setActiveTab("kamus-who")}
                    className="inline-flex min-h-[36px] shrink-0 items-center gap-1 rounded-lg border border-bpjs-600 bg-white px-2.5 py-1.5 text-xs font-semibold text-bpjs-700 hover:bg-bpjs-50"
                  >
                    <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
                    Buka Kamus Vol. 1 &amp; Vol. 3
                  </button>
                  <button
                    type="button"
                    onClick={() => clearDictMutation.mutate()}
                    disabled={clearDictMutation.isPending}
                    className="inline-flex min-h-[36px] shrink-0 items-center gap-1 rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Hapus Kamus
                  </button>
                </div>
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
                      key={`${entry.sistem}-${entry.kode}-${entry.id}`}
                      className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 hover:bg-slate-50"
                    >
                      <div className="min-w-0 flex-1 break-words">
                        <span
                          className={`mr-2 inline-block rounded px-1.5 py-0.5 font-mono text-[11px] font-bold ${
                            entry.sistem === "ICD10" && entry.is_im
                              ? "border border-indigo-200 bg-indigo-50 text-indigo-900"
                              : entry.sistem === "ICD10"
                              ? "bg-bpjs-100 text-bpjs-900"
                              : "bg-emerald-100 text-emerald-800"
                          }`}
                        >
                          {entry.kode}
                        </span>
                        {entry.is_im && (
                          <span className="mr-1.5 rounded bg-indigo-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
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

      <Card className="min-w-0 w-full space-y-2.5 p-3.5 sm:p-4">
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
          <div className="flex w-full min-w-0 items-center gap-1.5 sm:w-auto">
            <label htmlFor="koding-poli-filter" className="sr-only">
              Filter Poliklinik
            </label>
            <Filter className="h-3.5 w-3.5 shrink-0 text-slate-500" aria-hidden="true" />
            <select
              id="koding-poli-filter"
              value={selectedPoli}
              onChange={(e) => {
                setPage(0);
                setSelectedPoli(e.target.value);
              }}
              className="min-h-[44px] w-full min-w-[160px] max-w-[240px] rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800 focus-visible:border-bpjs-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-[36px] sm:w-auto"
            >
              <option value="">
                Semua Poli{availablePolis.length > 0 ? ` (${availablePolis.length})` : ""}
              </option>
              {availablePolis.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
          {(hasActiveFilter || searchInput) && (
            <button
              type="button"
              onClick={resetAllFilters}
              className="min-h-[44px] shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1 sm:min-h-[36px] sm:py-1.5"
            >
              Reset Filter
            </button>
          )}
        </form>

        {/* Quick filter chips */}
        <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2.5 text-xs">
          <span className="mr-1 text-[11px] font-semibold text-slate-500">
            Filter Cepat:
          </span>
          <button
            type="button"
            onClick={() =>
              isTodayActive ? applyQuickDate("", "") : applyQuickDate(todayIso, todayIso)
            }
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
              isTodayActive
                ? "border-bpjs-600 bg-bpjs-600 text-white shadow-sm"
                : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            <Calendar className="h-3 w-3" aria-hidden="true" />
            Hari Ini
          </button>
          {quickSummary?.latest_date && quickSummary.latest_date !== todayIso && (
            <button
              type="button"
              onClick={() =>
                isLatestDateActive
                  ? applyQuickDate("", "")
                  : applyQuickDate(quickSummary.latest_date, quickSummary.latest_date)
              }
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                isLatestDateActive
                  ? "border-bpjs-600 bg-bpjs-600 text-white shadow-sm"
                  : "border-bpjs-500/40 bg-bpjs-50 text-bpjs-800 hover:bg-bpjs-100"
              }`}
            >
              <Calendar className="h-3 w-3" aria-hidden="true" />
              Tgl Terbaru ({quickSummary.latest_date})
            </button>
          )}
          <button
            type="button"
            onClick={() =>
              isLast7DaysActive
                ? applyQuickDate("", "")
                : applyQuickDate(sevenDaysAgoIso, todayIso)
            }
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
              isLast7DaysActive
                ? "border-bpjs-600 bg-bpjs-600 text-white shadow-sm"
                : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            7 Hari Terakhir
          </button>
          <span className="mx-0.5 hidden h-4 w-px bg-slate-200 sm:inline-block" aria-hidden="true" />
          <button
            type="button"
            onClick={() => {
              setPage(0);
              setOnlyUnexported((v) => !v);
            }}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
              onlyUnexported
                ? "border-amber-600 bg-amber-600 text-white shadow-sm"
                : "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100"
            }`}
          >
            <span>Belum Diexport</span>
            <span
              className={`rounded-full px-1.5 py-0.2 font-mono text-[10px] tabular-nums ${
                onlyUnexported
                  ? "bg-white/20 text-white"
                  : "bg-amber-200/80 text-amber-950"
              }`}
            >
              {scopeUnexportedTotal}
            </span>
          </button>
          <button
            type="button"
            onClick={() => {
              setPage(0);
              setStatusFilter((prev) => (prev === "needs_review" ? "all" : "needs_review"));
            }}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
              statusFilter === "needs_review"
                ? "border-rose-600 bg-rose-600 text-white shadow-sm"
                : "border-rose-300 bg-rose-50 text-rose-900 hover:bg-rose-100"
            }`}
          >
            <AlertTriangle className="h-3 w-3" aria-hidden="true" />
            <span>Perlu Review / Kaidah</span>
            <span
              className={`rounded-full px-1.5 py-0.2 font-mono text-[10px] tabular-nums ${
                statusFilter === "needs_review"
                  ? "bg-white/20 text-white"
                  : "bg-rose-200/80 text-rose-950"
              }`}
            >
              {needsReviewTotal}
            </span>
          </button>
          <button
            type="button"
            onClick={() => {
              setPage(0);
              setReviewFilter((prev) => (prev === "unreviewed" ? "all" : "unreviewed"));
            }}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
              reviewFilter === "unreviewed"
                ? "border-indigo-600 bg-indigo-600 text-white shadow-sm"
                : "border-indigo-300 bg-indigo-50 text-indigo-900 hover:bg-indigo-100"
            }`}
          >
            <span>Belum Direview</span>
            <span
              className={`rounded-full px-1.5 py-0.2 font-mono text-[10px] tabular-nums ${
                reviewFilter === "unreviewed"
                  ? "bg-white/20 text-white"
                  : "bg-indigo-200/80 text-indigo-950"
              }`}
            >
              {unreviewedTotal}
            </span>
          </button>
          <button
            type="button"
            onClick={() => {
              setPage(0);
              setReviewFilter((prev) => (prev === "reviewed" ? "all" : "reviewed"));
            }}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
              reviewFilter === "reviewed"
                ? "border-emerald-600 bg-emerald-600 text-white shadow-sm"
                : "border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100"
            }`}
          >
            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
            <span>Sudah OK</span>
            <span
              className={`rounded-full px-1.5 py-0.2 font-mono text-[10px] tabular-nums ${
                reviewFilter === "reviewed"
                  ? "bg-white/20 text-white"
                  : "bg-emerald-200/80 text-emerald-950"
              }`}
            >
              {reviewedTotal}
            </span>
          </button>
        </div>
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
        <Card className="p-7 text-center sm:p-9">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-bpjs-50 text-bpjs-700">
            <Search className="h-6 w-6" aria-hidden="true" />
          </div>
          <h2 className="mt-3 text-base font-bold text-slate-900">
            Cari atau Pilih Filter Cepat Data Koding
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-sm text-slate-600">
            Pilih salah satu pintasan di bawah atau gunakan pencarian &amp; rentang tanggal{" "}
            <strong>Periode</strong> agar halaman tetap cepat dan ringan.
          </p>
          <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
            {quickSummary?.latest_date && (
              <button
                type="button"
                onClick={() =>
                  applyQuickDate(quickSummary.latest_date, quickSummary.latest_date)
                }
                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg bg-bpjs-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-bpjs-700"
              >
                <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
                Tampilkan Tgl Terbaru ({quickSummary.latest_date})
              </button>
            )}
            <button
              type="button"
              onClick={() => applyQuickDate(todayIso, todayIso)}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
            >
              <Calendar className="h-3.5 w-3.5 text-bpjs-700" aria-hidden="true" />
              Hari Ini
            </button>
            <button
              type="button"
              onClick={() => applyQuickDate(sevenDaysAgoIso, todayIso)}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
            >
              7 Hari Terakhir
            </button>
            <button
              type="button"
              onClick={() => {
                setPage(0);
                setOnlyUnexported(true);
              }}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100"
            >
              <span>Belum Diexport</span>
              <span className="rounded-full bg-amber-200 px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-amber-950">
                {quickSummary?.unexported_total ?? 0}
              </span>
            </button>
            <button
              type="button"
              onClick={() => {
                setPage(0);
                setStatusFilter("needs_review");
              }}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-900 hover:bg-rose-100"
            >
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Perlu Review / Kaidah</span>
              <span className="rounded-full bg-rose-200 px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-rose-950">
                {quickSummary?.needs_review_total ?? 0}
              </span>
            </button>
            <button
              type="button"
              onClick={() => {
                setPage(0);
                setReviewFilter("unreviewed");
              }}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-900 hover:bg-indigo-100"
            >
              <span>Belum Direview</span>
              <span className="rounded-full bg-indigo-200 px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-indigo-950">
                {quickSummary?.unreviewed_total ?? 0}
              </span>
            </button>
            {(quickSummary?.reviewed_total ?? 0) > 0 && (
              <button
                type="button"
                onClick={() => {
                  setPage(0);
                  setReviewFilter("reviewed");
                }}
                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3.5 py-2 text-xs font-semibold text-emerald-900 hover:bg-emerald-100"
              >
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Sudah OK</span>
                <span className="rounded-full bg-emerald-200 px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-emerald-950">
                  {quickSummary?.reviewed_total ?? 0}
                </span>
              </button>
            )}
          </div>
          {quickSummary && quickSummary.total > 0 && (
            <p className="mt-4 text-xs text-slate-500">
              Total tersimpan: <strong className="tabular-nums text-slate-700">{quickSummary.total}</strong> SEP
              {quickSummary.available_polis.length > 0
                ? ` • ${quickSummary.available_polis.length} poliklinik`
                : ""}
            </p>
          )}
        </Card>
      ) : isError ? (
        <QueryErrorState
          title="Gagal memuat data koding rekam medis"
          error={error}
          onRetry={() => refetch()}
        />
      ) : (
        <div ref={tableTopRef} className="min-w-0 w-full space-y-2.5 scroll-mt-20">
          {!isLoading && (
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
              <div className="flex flex-wrap items-center gap-3">
                <span>
                  Menampilkan{" "}
                  <strong className="tabular-nums text-slate-900">
                    {filteredItems.length > 0
                      ? `${page * MAX_SEP_PER_PAGE + 1}–${page * MAX_SEP_PER_PAGE + filteredItems.length}`
                      : 0}
                  </strong>{" "}
                  dari{" "}
                  <strong className="tabular-nums text-slate-900">
                    {totalMatching}
                  </strong>{" "}
                  SEP
                </span>
                <div
                  role="group"
                  aria-label="Mode kerapatan tampilan tabel"
                  className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5 shadow-sm"
                >
                  <button
                    type="button"
                    onClick={() => updateViewMode("compact")}
                    aria-pressed={viewMode === "compact"}
                    className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-semibold transition-colors ${
                      viewMode === "compact"
                        ? "bg-bpjs-600 text-white"
                        : "text-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    <Rows3 className="h-3.5 w-3.5" aria-hidden="true" />
                    Ringkas
                  </button>
                  <button
                    type="button"
                    onClick={() => updateViewMode("detail")}
                    aria-pressed={viewMode === "detail"}
                    className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-semibold transition-colors ${
                      viewMode === "detail"
                        ? "bg-bpjs-600 text-white"
                        : "text-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    <LayoutList className="h-3.5 w-3.5" aria-hidden="true" />
                    Detail
                  </button>
                </div>
                {canEdit && unreviewedOnPageIds.length > 0 && (
                  <button
                    type="button"
                    disabled={reviewBatchMutation.isPending}
                    onClick={() =>
                      reviewBatchMutation.mutate({
                        check_ids: unreviewedOnPageIds,
                        reviewed: true,
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-900 hover:bg-emerald-100 disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Tandai Halaman OK ({unreviewedOnPageIds.length})
                  </button>
                )}
              </div>
              {totalPages > 1 && (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={page === 0}
                    onClick={() => goToPage(Math.max(0, page - 1), false)}
                    className="min-h-[34px] rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    Sebelumnya
                  </button>
                  <span className="font-medium tabular-nums text-slate-700">
                    Hal. {page + 1} / {totalPages}
                  </span>
                  <button
                    type="button"
                    disabled={page + 1 >= totalPages}
                    onClick={() => goToPage(Math.min(totalPages - 1, page + 1), false)}
                    className="min-h-[34px] rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    Berikutnya
                  </button>
                </div>
              )}
            </div>
          )}
        <Card className="min-w-0 w-full overflow-hidden">
          {isLoading ? (
            <div className="px-4 py-8 text-center text-sm text-slate-600">
              Memuat data koding dari rekam medis...
            </div>
          ) : filteredItems.length === 0 ? (
            <div className="px-4 py-8 text-center text-sm text-slate-600">
              Belum ada data rekam medis yang cocok dengan filter aktif.
            </div>
          ) : (
            <>
              {/* Mobile / narrow viewport stacked cards (< 768px) */}
              <div className="divide-y divide-slate-200 md:hidden">
                {filteredItems.map((item) => {
                  const isEditing = editingId === item.id;
                  const diagList = isEditing ? draftDiagnosa : item.diagnosa_rows;
                  const tindList = isEditing ? draftTindakan : item.tindakan_rows;
                  const isCopied = copiedSep === item.no_sep;

                  return (
                    <div
                      key={`m-${item.id}`}
                      className={`space-y-2.5 p-3.5 text-xs ${
                        item.is_reviewed
                          ? "border-l-4 border-l-emerald-500 bg-emerald-50/20"
                          : "bg-white"
                      }`}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex items-center gap-1.5">
                            <span className="whitespace-nowrap font-mono text-xs font-bold tabular-nums text-slate-900">
                              {item.no_sep}
                            </span>
                            <button
                              type="button"
                              onClick={() => handleCopySep(item.no_sep)}
                              title={`Salin No. SEP ${item.no_sep}`}
                              aria-label={`Salin No. SEP ${item.no_sep}`}
                              className={`inline-flex h-6 w-6 shrink-0 items-center justify-center rounded border transition-colors ${
                                isCopied
                                  ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                                  : "border-slate-200 bg-slate-50 text-slate-500 hover:border-slate-300 hover:bg-slate-100 hover:text-slate-800"
                              }`}
                            >
                              {isCopied ? (
                                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                              ) : (
                                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                              )}
                            </button>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5 text-slate-600">
                            {item.tgl_sep && (
                              <span className="tabular-nums">Tgl SEP: {item.tgl_sep}</span>
                            )}
                          </div>
                          {renderSepBadges(item)}
                          <div className="font-semibold text-slate-800">
                            {item.poliklinik.join(" • ")}
                          </div>
                        </div>
                        {canEdit && renderRowActions(item, isEditing, false)}
                      </div>

                      <div className="space-y-1.5">
                        <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">
                          Diagnosa &amp; Kode ICD-10 (CM+IM)
                        </div>
                        {renderDiagCards(item, diagList, isEditing)}
                      </div>

                      <div className="space-y-1.5">
                        <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">
                          Tindakan &amp; Kode ICD-9 (CM+IM)
                        </div>
                        {renderTindCards(item, tindList, isEditing)}
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Desktop/tablet table (>= 768px) with non-wrapping SEP column */}
              <div className="hidden w-full min-w-0 overflow-x-auto md:block">
                <table className="w-full min-w-[960px] table-fixed border-collapse text-left text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-600">
                    <tr>
                      <th className="w-[214px] px-3 py-2.5 xl:px-4">
                        No. SEP
                      </th>
                      <th className="w-[126px] px-3 py-2.5 xl:px-4">
                        Poliklinik
                      </th>
                      <th className="px-3 py-2.5 xl:px-4">
                        Diagnosa &amp; Kode ICD-10 (CM+IM)
                      </th>
                      <th className="px-3 py-2.5 xl:px-4">
                        Tindakan &amp; Kode ICD-9 (CM+IM)
                      </th>
                      {canEdit && (
                        <th className="w-[144px] border-l border-slate-200 bg-slate-50 px-3 py-2.5 text-right xl:px-4">
                          Aksi
                        </th>
                      )}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {filteredItems.map((item) => {
                      const isEditing = editingId === item.id;
                      const diagList = isEditing
                        ? draftDiagnosa
                        : item.diagnosa_rows;
                      const tindList = isEditing
                        ? draftTindakan
                        : item.tindakan_rows;
                      const isCopied = copiedSep === item.no_sep;
                      const rowPad = viewMode === "compact" && !isEditing ? "py-2" : "py-3";

                      return (
                        <tr
                          key={item.id}
                          className={`group align-top hover:bg-slate-50/80 ${
                            item.is_reviewed
                              ? "border-l-4 border-l-emerald-500 bg-emerald-50/20"
                              : "bg-white"
                          }`}
                        >
                          <td className={`px-3 ${rowPad} xl:px-4`}>
                            <div className="flex items-center gap-1.5">
                              <span className="whitespace-nowrap font-mono text-xs font-bold tabular-nums text-slate-900">
                                {item.no_sep}
                              </span>
                              <button
                                type="button"
                                onClick={() => handleCopySep(item.no_sep)}
                                title={isCopied ? "Tersalin!" : `Salin No. SEP ${item.no_sep}`}
                                aria-label={`Salin No. SEP ${item.no_sep}`}
                                className={`inline-flex h-6 w-6 shrink-0 items-center justify-center rounded border transition-colors ${
                                  isCopied
                                    ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                                    : "border-slate-200 bg-slate-50 text-slate-500 hover:border-bpjs-400 hover:bg-bpjs-50 hover:text-bpjs-700"
                                }`}
                              >
                                {isCopied ? (
                                  <Check className="h-3 w-3" aria-hidden="true" />
                                ) : (
                                  <Copy className="h-3 w-3" aria-hidden="true" />
                                )}
                              </button>
                            </div>
                            {item.tgl_sep && (
                              <div className="mt-1 text-[11px] tabular-nums text-slate-600">
                                Tgl SEP: {item.tgl_sep}
                              </div>
                            )}
                            {renderSepBadges(item)}
                          </td>

                          <td className={`px-3 ${rowPad} text-xs xl:px-4`}>
                            <div className="min-w-0 space-y-1">
                              {item.poliklinik.map((p, idx) => (
                                <div
                                  key={idx}
                                  className="break-words [overflow-wrap:anywhere] font-semibold leading-snug text-slate-800"
                                >
                                  {item.poliklinik.length > 1
                                    ? `${idx + 1}. `
                                    : ""}
                                  {p}
                                </div>
                              ))}
                            </div>
                          </td>

                          <td className={`px-3 ${rowPad} text-xs xl:px-4`}>
                            {renderDiagCards(item, diagList, isEditing)}
                          </td>

                          <td className={`px-3 ${rowPad} text-xs xl:px-4`}>
                            {renderTindCards(item, tindList, isEditing)}
                          </td>

                          {canEdit && (
                            <td className={`border-l border-slate-200 bg-white px-3 ${rowPad} text-right group-hover:bg-slate-50/80 xl:px-4`}>
                              {renderRowActions(item, isEditing, true)}
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </Card>

          {/* Bottom pagination bar */}
          {!isLoading && filteredItems.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs text-slate-600 shadow-sm">
              <span>
                Menampilkan{" "}
                <strong className="tabular-nums text-slate-900">
                  {page * MAX_SEP_PER_PAGE + 1}–{page * MAX_SEP_PER_PAGE + filteredItems.length}
                </strong>{" "}
                dari{" "}
                <strong className="tabular-nums text-slate-900">
                  {totalMatching}
                </strong>{" "}
                SEP
              </span>
              {totalPages > 1 ? (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={page === 0}
                    onClick={() => goToPage(Math.max(0, page - 1), true)}
                    className="min-h-[34px] rounded-lg border border-slate-300 bg-white px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    Sebelumnya
                  </button>
                  <span className="font-medium tabular-nums text-slate-700">
                    Hal. {page + 1} / {totalPages}
                  </span>
                  <button
                    type="button"
                    disabled={page + 1 >= totalPages}
                    onClick={() => goToPage(Math.min(totalPages - 1, page + 1), true)}
                    className="min-h-[34px] rounded-lg border border-slate-300 bg-white px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    Berikutnya
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() =>
                    tableTopRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
                  }
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100"
                >
                  Ke Atas Tabel
                </button>
              )}
            </div>
          )}
        </div>
      )}
      </section>
      )}

      {/* Floating toast notifications (bottom-right) */}
      {(saveErr || saveSuccess) && (
        <div className="pointer-events-none fixed bottom-5 right-5 z-40 flex w-[calc(100vw-2.5rem)] max-w-md flex-col gap-2">
          {saveErr && (
            <div
              role="alert"
              className="pointer-events-auto flex items-start gap-2.5 rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-900 shadow-lg"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" aria-hidden="true" />
              <div className="min-w-0 flex-1 leading-relaxed font-medium">
                {saveErr}
              </div>
              <button
                type="button"
                onClick={() => setSaveErr("")}
                aria-label="Tutup notifikasi error"
                className="shrink-0 rounded p-0.5 text-rose-700 hover:bg-rose-100"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          )}
          {saveSuccess && (
            <div
              role="status"
              aria-live="polite"
              className="pointer-events-auto flex items-start gap-2.5 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-xs text-emerald-950 shadow-lg"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
              <div className="min-w-0 flex-1 leading-relaxed font-medium">
                {saveSuccess}
              </div>
              <button
                type="button"
                onClick={() => setSaveSuccess("")}
                aria-label="Tutup notifikasi sukses"
                className="shrink-0 rounded p-0.5 text-emerald-700 hover:bg-emerald-100"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
