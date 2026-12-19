"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useDropzone, FileRejection } from "react-dropzone";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertTriangle,
  Bell,
  BellOff,
  CheckCircle2,
  Clock,
  Cpu,
  Download,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Loader2,
  RefreshCw,
  RotateCcw,
  Trash2,
  UploadCloud,
  Volume2,
  VolumeX,
} from "lucide-react";
import { API_BASE_URL, apiFetch, getStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { AccessibleOverlay, Card, QueryErrorState, StatusBadge } from "@/components/ui/Primitives";

interface AiAlertInfo {
  code?: string;
  severity?: "error" | "warning" | string;
  title?: string;
  message?: string;
  detail?: string;
  failed_terms?: number;
  failed_seps?: string[];
  batch_id?: number;
  filename?: string;
  created_at?: string | null;
  updated_at?: string | null;
}

interface AiKodingStats {
  patients_updated?: number;
  icd10_filled?: number;
  icd9_filled?: number;
  tokens_used?: number;
  ai_failed_terms?: number;
}

interface UploadBatch {
  id: number;
  filename: string;
  file_type: string;
  source_system: string;
  periode: string;
  file_size: number;
  status: string;
  progress: number;
  stage_label?: string;
  ai_chunks_done?: number | null;
  ai_chunks_total?: number | null;
  ai_terms_total?: number | null;
  elapsed_seconds?: number | null;
  total_rows: number;
  success_rows: number;
  error_rows: number;
  error_report: Array<{ row: number; raw: string; reason: string }>;
  column_mapping?: {
    ai_koding_stats?: AiKodingStats;
    ai_warning?: string;
    ai_alert?: AiAlertInfo;
    processing_duration_seconds?: number;
    [key: string]: unknown;
  };
  created_at: string;
  completed_at?: string | null;
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) {
    return "";
  }
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s} dtk`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m} mnt ${String(rem).padStart(2, "0")} dtk`;
}

function playCompletionChime(kind: "success" | "warning" = "success"): void {
  if (typeof window === "undefined") return;
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    const notes =
      kind === "success"
        ? [
            { freq: 523.25, start: 0.0, dur: 0.24 }, // C5
            { freq: 659.25, start: 0.11, dur: 0.26 }, // E5
            { freq: 783.99, start: 0.22, dur: 0.36 }, // G5
          ]
        : [
            { freq: 440.0, start: 0.0, dur: 0.22 }, // A4
            { freq: 349.23, start: 0.16, dur: 0.32 }, // F4
          ];

    for (const n of notes) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(n.freq, now + n.start);
      gain.gain.setValueAtTime(0.0001, now + n.start);
      gain.gain.exponentialRampToValueAtTime(0.11, now + n.start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + n.start + n.dur);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + n.start);
      osc.stop(now + n.start + n.dur + 0.02);
    }
    window.setTimeout(() => {
      ctx.close().catch(() => undefined);
    }, 900);
  } catch {
    // ignore Web Audio restrictions
  }
}

interface AiStatusResp {
  configured: boolean;
  model: string;
  base_url?: string;
  key_hint?: string;
  cache_count: number;
  health_status?: "ok" | "warning" | "error" | "unconfigured";
  last_error?: AiAlertInfo | null;
  latest_upload_alert?: AiAlertInfo | null;
}

export default function UploadPage() {
  const { user, periode } = useAuth();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [pendingVclaimBatch, setPendingVclaimBatch] = useState<{
    id: number;
    filename: string;
  } | null>(null);
  const [selectedPeriode, setSelectedPeriode] = useState(
    /^\d{4}-\d{2}$/.test(periode) ? periode : "2026-12"
  );
  const [sourceSystem, setSourceSystem] = useState("auto");
  const [excelPassword, setExcelPassword] = useState("");
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploadError, setUploadError] = useState("");
  const [uploadSuccess, setUploadSuccess] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);

  const canUpload = user?.role === "admin";

  const {
    data: history,
    dataUpdatedAt: historyUpdatedAt,
    isLoading: historyLoading,
    isError: historyError,
    error: historyErrorObj,
    refetch: refetchHistory,
  } = useQuery<{ items: UploadBatch[] }>({
    queryKey: ["uploads-history"],
    enabled: canUpload,
    queryFn: () => apiFetch<{ items: UploadBatch[] }>("/uploads"),
    refetchInterval: (query) => {
      const items = query.state.data?.items || [];
      return items.some((b) => b.status === "antrean" || b.status === "diproses")
        ? 1500
        : false;
    },
  });

  const activeBatches = (history?.items || []).filter(
    (b) => b.status === "antrean" || b.status === "diproses"
  );
  const hasActiveUpload = activeBatches.length > 0;
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const prevHasActiveUploadRef = useRef(false);
  const trackedActiveRef = useRef<Map<number, string>>(new Map());
  const originalTitleRef = useRef<string>("");

  // 9B: Notification & sound preferences
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [browserNotifEnabled, setBrowserNotifEnabled] = useState(false);
  const [notifPermission, setNotifPermission] = useState<
    "default" | "granted" | "denied" | "unsupported"
  >("default");
  const [completedNotice, setCompletedNotice] = useState<{
    title: string;
    detail: string;
    hasWarning: boolean;
    hasKodingBatch: boolean;
  } | null>(null);

  // 9A: Single-batch rollback modal target
  const [rollbackTarget, setRollbackTarget] = useState<UploadBatch | null>(null);

  useEffect(() => {
    try {
      const savedSound = window.localStorage.getItem("verif_upload_sound_notif");
      if (savedSound === "false") setSoundEnabled(false);
      if (typeof window !== "undefined" && "Notification" in window) {
        const perm = window.Notification.permission as "default" | "granted" | "denied";
        setNotifPermission(perm);
        const savedNotif = window.localStorage.getItem("verif_upload_browser_notif");
        if (savedNotif === "true" && perm === "granted") {
          setBrowserNotifEnabled(true);
        }
      } else {
        setNotifPermission("unsupported");
      }
    } catch {
      // ignore storage/notification errors
    }
  }, []);

  useEffect(() => {
    const handleVisibility = () => {
      if (!document.hidden && originalTitleRef.current) {
        document.title = originalTitleRef.current;
        originalTitleRef.current = "";
      }
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibility);
      if (originalTitleRef.current) {
        document.title = originalTitleRef.current;
      }
    };
  }, []);

  function toggleSoundPref() {
    setSoundEnabled((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem("verif_upload_sound_notif", String(next));
      } catch {
        // ignore
      }
      if (next) playCompletionChime("success");
      return next;
    });
  }

  async function toggleBrowserNotifPref() {
    if (typeof window === "undefined" || !("Notification" in window)) {
      setNotifPermission("unsupported");
      setUploadError("Browser ini tidak mendukung Notifikasi Desktop.");
      return;
    }
    if (browserNotifEnabled) {
      setBrowserNotifEnabled(false);
      try {
        window.localStorage.setItem("verif_upload_browser_notif", "false");
      } catch {
        // ignore
      }
      return;
    }
    try {
      let perm = window.Notification.permission;
      if (perm === "default") {
        perm = await window.Notification.requestPermission();
      }
      setNotifPermission(perm as "default" | "granted" | "denied");
      if (perm === "granted") {
        setBrowserNotifEnabled(true);
        try {
          window.localStorage.setItem("verif_upload_browser_notif", "true");
        } catch {
          // ignore
        }
        setUploadError("");
        setUploadSuccess("Notifikasi browser aktif. Anda akan diberi tahu otomatis saat proses upload & AI selesai.");
        try {
          new window.Notification("Notifikasi Upload VERIF Aktif", {
            body: "Anda akan menerima pemberitahuan saat upload & Auto-Koding AI selesai.",
          });
        } catch {
          // ignore
        }
      } else {
        setUploadError(
          "Izin notifikasi diblokir oleh browser. Aktifkan izin Notification di ikon gembok alamat browser lalu coba lagi."
        );
      }
    } catch {
      setUploadError("Gagal meminta izin notifikasi browser.");
    }
  }

  useEffect(() => {
    const items = history?.items || [];
    const newlyFinished: UploadBatch[] = [];

    for (const b of items) {
      if (b.status === "antrean" || b.status === "diproses") {
        trackedActiveRef.current.set(b.id, b.filename);
      } else if (trackedActiveRef.current.has(b.id)) {
        trackedActiveRef.current.delete(b.id);
        newlyFinished.push(b);
      }
    }

    if (newlyFinished.length > 0) {
      const hasFailOrWarn = newlyFinished.some(
        (b) =>
          b.status === "gagal" ||
          Boolean(b.column_mapping?.ai_alert || b.column_mapping?.ai_warning)
      );
      const hasKodingBatch = newlyFinished.some(
        (b) => b.source_system === "rekam_medis" || b.file_type === "pdf"
      );
      const totalSuccessRows = newlyFinished.reduce(
        (acc, b) => acc + (b.success_rows || 0),
        0
      );
      const labelFiles =
        newlyFinished.length === 1
          ? newlyFinished[0].filename
          : `${newlyFinished.length} file unggahan`;
      const durText =
        newlyFinished.length === 1 && newlyFinished[0].elapsed_seconds != null
          ? ` (${formatDuration(newlyFinished[0].elapsed_seconds)})`
          : "";
      const title = hasFailOrWarn
        ? "Upload Selesai dengan Catatan"
        : "Upload & Auto-Koding Selesai";
      const detail = `${labelFiles} selesai diproses: ${totalSuccessRows} baris sukses${durText}.`;

      setCompletedNotice({
        title,
        detail,
        hasWarning: hasFailOrWarn,
        hasKodingBatch,
      });

      if (soundEnabled) {
        playCompletionChime(hasFailOrWarn ? "warning" : "success");
      }

      if (
        browserNotifEnabled &&
        typeof window !== "undefined" &&
        "Notification" in window &&
        window.Notification.permission === "granted"
      ) {
        try {
          const notif = new window.Notification(title, {
            body: detail,
            tag: `verif-upload-done-${newlyFinished.map((b) => b.id).join("-")}`,
          });
          notif.onclick = () => {
            window.focus();
            notif.close();
          };
        } catch {
          // ignore
        }
      }

      if (typeof document !== "undefined" && document.hidden) {
        if (!originalTitleRef.current) {
          originalTitleRef.current = document.title;
        }
        document.title = hasFailOrWarn
          ? "⚠ Upload Perlu Cek • Audit Klaim BPJS"
          : "✓ Upload Selesai • Audit Klaim BPJS";
      }
    }

    // When background upload processing finishes (active -> idle), refresh all dependent queries
    // so Koding, Validasi, Rekam Medis, and AI Status show the newly processed results immediately.
    if (prevHasActiveUploadRef.current && !hasActiveUpload) {
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
      queryClient.invalidateQueries({ queryKey: ["validations"] });
      queryClient.invalidateQueries({ queryKey: ["vclaim-visits"] });
      queryClient.invalidateQueries({ queryKey: ["eklaim-claims"] });
      queryClient.invalidateQueries({ queryKey: ["medical-records"] });
      queryClient.invalidateQueries({ queryKey: ["document-matches"] });
      queryClient.invalidateQueries({ queryKey: ["underklaim-tindakan-match"] });
    }
    prevHasActiveUploadRef.current = hasActiveUpload;
  }, [hasActiveUpload, history, queryClient, soundEnabled, browserNotifEnabled]);

  useEffect(() => {
    if (!hasActiveUpload) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [hasActiveUpload]);

  const getLiveElapsedSeconds = (b: UploadBatch): number | null => {
    if (b.status === "antrean" || b.status === "diproses") {
      const base = b.elapsed_seconds ?? 0;
      const drift =
        historyUpdatedAt > 0
          ? Math.max(0, Math.floor((nowMs - historyUpdatedAt) / 1000))
          : 0;
      return base + drift;
    }
    return b.elapsed_seconds ?? null;
  };

  const { data: aiStatus } = useQuery<AiStatusResp>({
    queryKey: ["koding-ai-status"],
    enabled: canUpload,
    queryFn: () => apiFetch<AiStatusResp>("/koding/ai-status"),
    refetchInterval: hasActiveUpload ? 2500 : false,
  });

  const [retryingBatchId, setRetryingBatchId] = useState<number | null>(null);
  const retryBatchAiMutation = useMutation({
    mutationFn: (batchId: number) =>
      apiFetch<{
        patients_updated: number;
        icd10_filled: number;
        icd9_filled: number;
        tokens_used: number;
        ai_failed_terms?: number;
        ai_alert?: AiAlertInfo | null;
      }>("/koding/ai-batch", {
        method: "POST",
        body: JSON.stringify({
          upload_batch_id: batchId,
          overwrite_existing: false,
          target_system: "ALL",
        }),
      }),
    onMutate: (batchId) => {
      setRetryingBatchId(batchId);
      setUploadError("");
    },
    onSuccess: (res) => {
      if (res.ai_failed_terms && res.ai_failed_terms > 0) {
        setUploadError(
          res.ai_alert?.title
            ? `${res.ai_alert.title}: ${res.ai_alert.message || ""}`
            : `Sebagian diagnosa (${res.ai_failed_terms} item) masih gagal dikoding AI.`
        );
      } else {
        setUploadSuccess(
          `Ulangi AI selesai: ${res.patients_updated} pasien diperbarui (ICD-10 +${res.icd10_filled}, ICD-9 +${res.icd9_filled}, ${res.tokens_used.toLocaleString("id-ID")} token).`
        );
      }
      queryClient.invalidateQueries({ queryKey: ["uploads-history"] });
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
    },
    onError: (err: unknown) => {
      setUploadSuccess("");
      setUploadError(
        err instanceof Error ? err.message : "Gagal menjalankan ulang AI pada batch ini."
      );
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
    },
    onSettled: () => {
      setRetryingBatchId(null);
    },
  });

  const clearHistoryMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ deleted: number }>("/uploads/history", { method: "DELETE" }),
    onSuccess: (res) => {
      setUploadSuccess(`${res.deleted} riwayat unggahan file berhasil dibersihkan.`);
      queryClient.invalidateQueries({ queryKey: ["uploads-history"] });
    },
    onError: (err: unknown) => {
      setUploadError(err instanceof Error ? err.message : "Gagal membersihkan riwayat");
    },
  });

  const rollbackBatchMutation = useMutation({
    mutationFn: (batchId: number) =>
      apiFetch<{
        batch_id: number;
        filename: string;
        source_system: string;
        total_deleted_rows: number;
      }>(`/uploads/${batchId}`, { method: "DELETE" }),
    onSuccess: (res) => {
      setRollbackTarget(null);
      setUploadError("");
      setUploadSuccess(
        `Batch "${res.filename}" berhasil di-rollback (${res.total_deleted_rows} baris data dari batch ini dihapus; data batch lain tetap aman).`
      );
      queryClient.invalidateQueries({ queryKey: ["uploads-history"] });
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
      queryClient.invalidateQueries({ queryKey: ["validations"] });
      queryClient.invalidateQueries({ queryKey: ["vclaim-visits"] });
      queryClient.invalidateQueries({ queryKey: ["eklaim-claims"] });
      queryClient.invalidateQueries({ queryKey: ["medical-records"] });
      queryClient.invalidateQueries({ queryKey: ["document-matches"] });
      queryClient.invalidateQueries({ queryKey: ["underklaim-tindakan-match"] });
    },
    onError: (err: unknown) => {
      setUploadSuccess("");
      setUploadError(
        err instanceof Error ? err.message : "Gagal melakukan rollback batch upload."
      );
    },
  });

  const onDrop = useCallback(
    (acceptedFiles: File[], rejected: FileRejection[]) => {
      setUploadError("");
      setUploadSuccess("");
      if (rejected.length > 0) {
        const msgs = rejected.map((r) => {
          const reason = r.errors.map((e) => e.message).join(", ");
          return `${r.file.name}: format/ukuran tidak valid (${reason})`;
        });
        setUploadError(msgs.join(" | "));
      }
      if (acceptedFiles.length > 0) {
        setSelectedFiles((prev) => [...prev, ...acceptedFiles]);
      }
    },
    []
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    multiple: true,
    maxSize: 50 * 1024 * 1024,
    accept: {
      "text/plain": [".txt"],
      "text/csv": [".csv"],
      "application/vnd.ms-excel": [".xls"],
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [
        ".xlsx",
      ],
      "application/pdf": [".pdf"],
    },
  });

  async function handleUpload() {
    if (selectedFiles.length === 0) return;
    setUploading(true);
    setUploadPct(20);
    setUploadError("");
    setUploadSuccess("");

    try {
      const fd = new FormData();
      selectedFiles.forEach((f) => fd.append("files", f));
      fd.append("periode", selectedPeriode);
      fd.append("source_system", sourceSystem);
      fd.append("auto_process", "true");
      if (excelPassword.trim()) {
        fd.append("excel_password", excelPassword.trim());
      }

      setUploadPct(60);
      const res = await apiFetch<{
        count: number;
        uploaded?: Array<{
          id: number;
          filename: string;
          source_system: string;
          status: string;
        }>;
      }>("/uploads", {
        method: "POST",
        body: fd,
      });
      setUploadPct(100);
      const vclaimPending = (res.uploaded || []).filter(
        (b) =>
          b.status === "siap_impor" &&
          (b.source_system === "vclaim" || b.source_system === "vclaim_meninggal")
      );
      if (vclaimPending.length > 0) {
        setSelectedFiles([]);
        setPendingVclaimBatch({
          id: vclaimPending[0].id,
          filename: vclaimPending[0].filename,
        });
        setUploadSuccess(
          vclaimPending.length === 1
            ? `${res.count} file berhasil diunggah. File V-Claim perlu konfirmasi SEP duplikat sebelum diimpor.`
            : `${res.count} file berhasil diunggah. ${vclaimPending.length} file V-Claim menunggu konfirmasi SEP duplikat; mulai dari ${vclaimPending[0].filename}.`
        );
        queryClient.invalidateQueries({ queryKey: ["uploads-history"] });
        queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
        queryClient.invalidateQueries({ queryKey: ["validations"] });
        queryClient.invalidateQueries({ queryKey: ["vclaim-visits"] });
        return;
      }
      setUploadSuccess(
        `${res.count} file berhasil diunggah dan sedang diproses otomatis.`
      );
      setSelectedFiles([]);
      queryClient.invalidateQueries({ queryKey: ["uploads-history"] });
      queryClient.invalidateQueries({ queryKey: ["validation-summary"] });
      queryClient.invalidateQueries({ queryKey: ["validations"] });
      queryClient.invalidateQueries({ queryKey: ["vclaim-visits"] });
      queryClient.invalidateQueries({ queryKey: ["eklaim-claims"] });
      queryClient.invalidateQueries({ queryKey: ["medical-records"] });
      queryClient.invalidateQueries({ queryKey: ["koding-list"] });
      queryClient.invalidateQueries({ queryKey: ["koding-quick-summary"] });
      queryClient.invalidateQueries({ queryKey: ["koding-ai-status"] });
      queryClient.invalidateQueries({ queryKey: ["document-matches"] });
      queryClient.invalidateQueries({ queryKey: ["underklaim-tindakan-match"] });
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Gagal mengunggah");
    } finally {
      setUploading(false);
    }
  }

  async function downloadSample(kind: "eklaim" | "vclaim") {
    setUploadError("");
    try {
      const token = getStoredToken();
      const res = await fetch(
        `${API_BASE_URL}/uploads/samples/download?kind=${kind}&periode=${selectedPeriode}`,
        { headers: token ? { Authorization: `Bearer ${token}` } : {} }
      );
      if (!res.ok) {
        throw new Error(`Gagal mengunduh file contoh (${res.status})`);
      }
      const blob = await res.blob();
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objectUrl;
      a.download =
        kind === "eklaim"
          ? `contoh_eklaim_${selectedPeriode}.txt`
          : `contoh_vclaim_${selectedPeriode}.xlsx`;
      a.click();
      URL.revokeObjectURL(objectUrl);
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : "Gagal mengunduh file contoh."
      );
    }
  }

  if (!canUpload) {
    return (
      <Card className="p-8 text-center">
        <h1 className="text-lg font-bold text-slate-900">Akses Khusus Admin</h1>
        <p className="mt-1 text-sm text-slate-600">
          Fitur Upload File tidak tersedia untuk akun Viewer.
        </p>
      </Card>
    );
  }

  const activeAiAlert: AiAlertInfo | null =
    aiStatus?.last_error || aiStatus?.latest_upload_alert || null;
  const isAiErrorBanner =
    activeAiAlert?.severity === "error" ||
    activeAiAlert?.code === "quota_exceeded" ||
    activeAiAlert?.code === "auth_invalid" ||
    activeAiAlert?.code === "service_down";

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
            Upload File Klaim &amp; Dokumen
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Unggah banyak file sekaligus: TXT E-Klaim, Excel/CSV V-Claim &amp; Laporan Tindakan (.xls/.xlsx/.csv),
            Excel Rekam Medis (GABUNGAN.xlsx), dan PDF Rekam Medis / SEP.
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {aiStatus?.configured && !activeAiAlert && (
              <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-900">
                <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" aria-hidden="true" />
                AI Aktif ({aiStatus.model}) • Otomatis Split &amp; Lead Term → Kamus ICD-10+IM &amp; ICD-9 saat upload
              </div>
            )}
            <button
              type="button"
              onClick={toggleSoundPref}
              title={
                soundEnabled
                  ? "Bunyi halus saat upload selesai aktif. Klik untuk mematikan."
                  : "Aktifkan bunyi halus saat upload selesai."
              }
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition-colors ${
                soundEnabled
                  ? "border-bpjs-500/40 bg-bpjs-50 text-bpjs-800 hover:bg-bpjs-100"
                  : "border-slate-300 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              {soundEnabled ? (
                <Volume2 className="h-3 w-3" aria-hidden="true" />
              ) : (
                <VolumeX className="h-3 w-3" aria-hidden="true" />
              )}
              Bunyi Selesai: {soundEnabled ? "Aktif" : "Mati"}
            </button>
            {soundEnabled && (
              <button
                type="button"
                onClick={() => playCompletionChime("success")}
                title="Tes bunyi notifikasi selesai"
                className="inline-flex items-center rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-600 hover:bg-slate-50"
              >
                Tes Bunyi
              </button>
            )}
            {notifPermission !== "unsupported" && (
              <button
                type="button"
                onClick={toggleBrowserNotifPref}
                title={
                  browserNotifEnabled
                    ? "Notifikasi desktop browser aktif. Klik untuk menonaktifkan."
                    : "Aktifkan notifikasi browser saat Anda pindah ke tab lain (mis. E-Klaim)."
                }
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition-colors ${
                  browserNotifEnabled && notifPermission === "granted"
                    ? "border-indigo-300 bg-indigo-50 text-indigo-900 hover:bg-indigo-100"
                    : "border-slate-300 bg-white text-slate-600 hover:bg-slate-50"
                }`}
              >
                {browserNotifEnabled && notifPermission === "granted" ? (
                  <Bell className="h-3 w-3" aria-hidden="true" />
                ) : (
                  <BellOff className="h-3 w-3" aria-hidden="true" />
                )}
                Notifikasi Browser:{" "}
                {browserNotifEnabled && notifPermission === "granted"
                  ? "Aktif"
                  : notifPermission === "denied"
                  ? "Diblokir"
                  : "Aktifkan"}
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => downloadSample("eklaim")}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:min-h-0"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            Contoh E-Klaim (.txt)
          </button>
          <button
            type="button"
            onClick={() => downloadSample("vclaim")}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:min-h-0"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            Contoh V-Claim (.xlsx)
          </button>
        </div>
      </div>

      {aiStatus && !aiStatus.configured && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" aria-hidden="true" />
            <div>
              <div className="font-bold">API Key AI Belum Diisi</div>
              <div className="mt-0.5 text-xs text-amber-900">
                File rekam medis yang diunggah saat ini hanya memakai pemecahan &amp; kamus lokal (tanpa Auto-Koding AI). Masukkan API Key AI agar upload otomatis dikoding oleh AI.
              </div>
            </div>
          </div>
          <Link
            href="/koding"
            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400 bg-white px-3 py-1.5 text-xs font-semibold text-amber-950 hover:bg-amber-100"
          >
            <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
            Buka Pengaturan AI
          </Link>
        </div>
      )}

      {aiStatus?.configured && activeAiAlert && (
        <div
          role="alert"
          className={`flex flex-wrap items-start justify-between gap-3 rounded-xl border px-4 py-3 text-sm ${
            isAiErrorBanner
              ? "border-rose-300 bg-rose-50 text-rose-950"
              : "border-amber-300 bg-amber-50 text-amber-950"
          }`}
        >
          <div className="flex min-w-0 flex-1 items-start gap-2.5">
            <AlertTriangle
              className={`mt-0.5 h-5 w-5 shrink-0 ${
                isAiErrorBanner ? "text-rose-700" : "text-amber-700"
              }`}
              aria-hidden="true"
            />
            <div className="min-w-0">
              <div className="font-bold">
                {activeAiAlert.title || "Peringatan Layanan AI"}
              </div>
              <div className="mt-0.5 text-xs leading-relaxed">
                {activeAiAlert.message}
              </div>
              {activeAiAlert.filename && (
                <div className="mt-1 text-[11px] font-medium opacity-85">
                  File terdampak: <span className="font-semibold">{activeAiAlert.filename}</span>
                </div>
              )}
              {activeAiAlert.detail && (
                <div className="mt-1 break-all font-mono text-[11px] opacity-75">
                  Detail: {activeAiAlert.detail}
                </div>
              )}
            </div>
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {activeAiAlert.batch_id && (
              <button
                type="button"
                disabled={retryBatchAiMutation.isPending}
                onClick={() => retryBatchAiMutation.mutate(activeAiAlert.batch_id!)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-bpjs-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${
                    retryingBatchId === activeAiAlert.batch_id ? "animate-spin" : ""
                  }`}
                  aria-hidden="true"
                />
                {retryingBatchId === activeAiAlert.batch_id
                  ? "Menjalankan AI..."
                  : "Ulangi AI Batch Ini"}
              </button>
            )}
            <Link
              href="/koding"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
            >
              <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
              Pengaturan AI
            </Link>
          </div>
        </div>
      )}

      <Card className="p-5 sm:p-6">
        <div className="mb-5 grid gap-4 sm:grid-cols-3">
          <div>
            <label
              htmlFor="upload-periode"
              className="block text-xs font-semibold uppercase tracking-wide text-slate-700"
            >
              Periode Klaim
            </label>
            <input
              id="upload-periode"
              type="month"
              value={selectedPeriode}
              onChange={(e) => setSelectedPeriode(e.target.value)}
              className="mt-1.5 min-h-[44px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
            />
          </div>
          <div>
            <label
              htmlFor="upload-source-system"
              className="block text-xs font-semibold uppercase tracking-wide text-slate-700"
            >
              Sumber Sistem
            </label>
            <select
              id="upload-source-system"
              value={sourceSystem}
              onChange={(e) => setSourceSystem(e.target.value)}
              className="mt-1.5 min-h-[44px] w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 sm:min-h-0"
            >
              <option value="auto">
                Deteksi Otomatis (.txt: E-Klaim, .xls/.xlsx/.csv: Kunjungan SIMGOS / V-Claim / Laporan Tindakan / Meninggal / SITB / GABUNGAN, .pdf: Dokumen)
              </option>
              <option value="eklaim">E-Klaim (TXT)</option>
              <option value="vclaim">Kunjungan SIMGOS / V-Claim (Excel / CSV)</option>
              <option value="laporan_tindakan">Laporan Tindakan RS - Underklaim (Excel / CSV)</option>
              <option value="vclaim_meninggal">Data Meninggal V-Claim (Excel / CSV)</option>
              <option value="sitb">Data Register SITB TB (Excel / CSV)</option>
              <option value="rekam_medis">Rekam Medis Hasil Ekstrak (GABUNGAN.xlsx)</option>
              <option value="dokumen">Rekam Medis / SEP (PDF)</option>
            </select>
          </div>
          <div>
            <label
              htmlFor="upload-excel-password"
              className="block text-xs font-semibold uppercase tracking-wide text-slate-700"
            >
              Password Excel V-Claim (Opsional)
            </label>
            <input
              id="upload-excel-password"
              type="password"
              value={excelPassword}
              onChange={(e) => setExcelPassword(e.target.value)}
              placeholder="Isi jika file .xls/.xlsx terproteksi"
              className="mt-1.5 min-h-[44px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
            />
          </div>
        </div>

        <div
          {...getRootProps()}
          className={`cursor-pointer rounded-xl border-2 border-dashed p-8 text-center transition sm:p-10 ${
            isDragActive
              ? "border-bpjs-600 bg-bpjs-50"
              : "border-slate-300 bg-slate-50/60 hover:border-bpjs-500"
          }`}
        >
          <input {...getInputProps()} disabled={!canUpload} aria-label="Pilih file klaim untuk diunggah" />
          <UploadCloud className="mx-auto h-10 w-10 text-bpjs-700" aria-hidden="true" />
          <p className="mt-3 text-sm font-semibold text-slate-900">
            Seret &amp; lepaskan file ke sini, atau klik untuk memilih file
          </p>
          <p className="mt-1 text-xs text-slate-600">
            Mendukung multi-file .txt, .xls, .xlsx, .csv, dan .pdf (maksimal 50 MB per file). File dienkripsi saat disimpan.
          </p>
        </div>

        {uploadError && (
          <div
            role="alert"
            className="mt-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-800"
          >
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{uploadError}</span>
          </div>
        )}

        {uploadSuccess && (
          <div
            role="status"
            className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-sm text-emerald-900"
          >
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{uploadSuccess}</span>
            </div>
            <Link
              href="/"
              className="font-semibold text-emerald-900 hover:underline"
            >
              Lihat Ringkasan Validasi
            </Link>
          </div>
        )}

        {selectedFiles.length > 0 && (
          <div className="mt-5 space-y-2">
            <div className="text-xs font-semibold uppercase text-slate-600">
              File Siap Diunggah ({selectedFiles.length})
            </div>
            <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
              {selectedFiles.map((f, idx) => (
                <div
                  key={`${f.name}-${idx}`}
                  className="flex items-center justify-between gap-2 px-3 py-2 text-sm"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    {f.name.endsWith(".xlsx") || f.name.endsWith(".xls") || f.name.endsWith(".csv") ? (
                      <FileSpreadsheet className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
                    ) : (
                      <FileText className="h-4 w-4 shrink-0 text-bpjs-700" aria-hidden="true" />
                    )}
                    <span className="truncate font-medium text-slate-900">{f.name}</span>
                    <span className="shrink-0 text-xs tabular-nums text-slate-600">
                      ({(f.size / 1024).toFixed(1)} KB)
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedFiles((prev) =>
                        prev.filter((_, i) => i !== idx)
                      )
                    }
                    className="shrink-0 text-xs font-semibold text-rose-700 hover:underline"
                  >
                    Hapus
                  </button>
                </div>
              ))}
            </div>

            {uploading && (
              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                <div
                  className="h-full bg-bpjs-600 transition-all"
                  style={{ width: `${uploadPct}%` }}
                />
              </div>
            )}

            <div className="pt-2">
              <button
                type="button"
                disabled={uploading || !canUpload}
                onClick={handleUpload}
                className="min-h-[44px] rounded-lg bg-bpjs-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
              >
                {uploading
                  ? "Mengunggah & Memproses..."
                  : `Unggah & Validasi (${selectedFiles.length} File)`}
              </button>
            </div>
          </div>
        )}
      </Card>

      {activeBatches.length > 0 && (
        <Card className="border-bpjs-500/40 bg-bpjs-50/50 p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-bold text-bpjs-900">
              <Loader2 className="h-4 w-4 animate-spin text-bpjs-600" aria-hidden="true" />
              <span>Sedang Memproses File &amp; Auto-Koding AI ({activeBatches.length})</span>
            </div>
            <span className="text-xs text-slate-600">
              Berjalan otomatis di latar belakang — halaman tidak perlu di-refresh.
            </span>
          </div>
          <div className="mt-3 space-y-3">
            {activeBatches.map((ab) => {
              const liveSec = getLiveElapsedSeconds(ab);
              return (
                <div
                  key={ab.id}
                  className="rounded-lg border border-bpjs-200 bg-white px-3.5 py-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-slate-900">{ab.filename}</span>
                    <div className="flex items-center gap-2.5 tabular-nums">
                      <span className="inline-flex items-center gap-1 rounded-full border border-bpjs-200 bg-bpjs-50 px-2 py-0.5 font-semibold text-bpjs-800">
                        <Clock className="h-3 w-3" aria-hidden="true" />
                        Waktu berjalan: {formatDuration(liveSec)}
                      </span>
                      <span className="font-bold text-bpjs-700">{ab.progress}%</span>
                    </div>
                  </div>
                  <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className="h-full bg-bpjs-600 transition-all duration-500"
                      style={{ width: `${Math.max(5, ab.progress)}%` }}
                    />
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                    <span className="font-medium text-bpjs-900">
                      {ab.stage_label || "Memproses file..."}
                    </span>
                    {ab.ai_chunks_total != null && ab.ai_chunks_total > 0 && (
                      <span className="tabular-nums text-slate-500">
                        Batch AI: {ab.ai_chunks_done ?? 0}/{ab.ai_chunks_total}
                        {ab.ai_terms_total ? ` (${ab.ai_terms_total} istilah)` : ""}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {completedNotice && (
        <div
          role="status"
          aria-live="polite"
          className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs shadow-sm ${
            completedNotice.hasWarning
              ? "border-amber-300 bg-amber-50 text-amber-950"
              : "border-emerald-300 bg-emerald-50 text-emerald-950"
          }`}
        >
          <div className="flex min-w-0 flex-1 items-start gap-2.5">
            {completedNotice.hasWarning ? (
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
            ) : (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
            )}
            <div className="min-w-0">
              <div className="font-bold">{completedNotice.title}</div>
              <div className="mt-0.5 leading-relaxed">{completedNotice.detail}</div>
            </div>
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {completedNotice.hasKodingBatch && (
              <Link
                href="/koding"
                className="inline-flex items-center gap-1 rounded-lg bg-bpjs-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-bpjs-700"
              >
                Buka Hasil di Koding
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            )}
            <button
              type="button"
              onClick={() => setCompletedNotice(null)}
              className="rounded-lg border border-current/25 bg-white/80 px-2.5 py-1.5 text-xs font-semibold hover:bg-white"
            >
              Tutup
            </button>
          </div>
        </div>
      )}

      {historyError ? (
        <QueryErrorState
          title="Gagal memuat riwayat unggahan file"
          error={historyErrorObj}
          onRetry={() => refetchHistory()}
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
            <h2 className="text-base font-bold text-slate-900">
              Riwayat File yang Sudah Diunggah
            </h2>
            {(history?.items || []).length > 0 && (
              <button
                type="button"
                disabled={clearHistoryMutation.isPending}
                onClick={() => {
                  if (
                    window.confirm(
                      "Bersihkan semua daftar Riwayat File yang Sudah Diunggah? Data klaim/rekam medis yang sudah diimpor tetap tersimpan."
                    )
                  ) {
                    clearHistoryMutation.mutate();
                  }
                }}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-100 disabled:opacity-50 sm:min-h-0"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                {clearHistoryMutation.isPending ? "Membersihkan..." : "Bersihkan Riwayat"}
              </button>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-3">Nama File</th>
                  <th className="px-4 py-3">Sumber</th>
                  <th className="px-4 py-3">Periode</th>
                  <th className="px-4 py-3">Progres</th>
                  <th className="px-4 py-3">Baris Berhasil / Gagal</th>
                  <th className="px-4 py-3">Status &amp; Notifikasi AI</th>
                  <th className="px-4 py-3 text-right">Aksi</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {historyLoading ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-8 text-center text-slate-600">
                      Memuat riwayat unggahan file...
                    </td>
                  </tr>
                ) : (history?.items || []).length === 0 ? (
                  <tr>
                    <td
                      colSpan={7}
                      className="px-4 py-8 text-center text-slate-600"
                    >
                      Belum ada riwayat unggahan file.
                    </td>
                  </tr>
                ) : (
                  history?.items.map((b) => {
                    const aiAlert = b.column_mapping?.ai_alert;
                    const aiWarn = b.column_mapping?.ai_warning;
                    const aiStats = b.column_mapping?.ai_koding_stats;
                    const isAiEligible =
                      b.source_system === "rekam_medis" || b.file_type === "pdf";
                    const hasAiProblem = Boolean(aiAlert || aiWarn);
                    const isSevereProblem =
                      aiAlert?.severity === "error" ||
                      aiAlert?.code === "quota_exceeded" ||
                      aiAlert?.code === "auth_invalid" ||
                      aiAlert?.code === "service_down";
                    const isBatchBusy =
                      b.status === "antrean" || b.status === "diproses";

                    return (
                    <tr key={b.id} className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-medium text-slate-900">
                        {b.filename}
                      </td>
                      <td className="px-4 py-3 text-xs font-semibold uppercase text-slate-700">
                        {b.source_system} ({b.file_type})
                      </td>
                      <td className="px-4 py-3 font-mono text-xs tabular-nums text-slate-700">
                        {b.periode}
                      </td>
                      <td className="px-4 py-3">
                        <div className="space-y-1">
                          <div className="flex items-center gap-2">
                            <div className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-200">
                              <div
                                className={`h-full transition-all duration-300 ${
                                  b.status === "gagal" ? "bg-rose-600" : "bg-bpjs-600"
                                }`}
                                style={{ width: `${b.progress}%` }}
                              />
                            </div>
                            <span className="text-xs font-medium tabular-nums text-slate-700">
                              {b.progress}%
                            </span>
                          </div>
                          {isBatchBusy ? (
                            <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-bpjs-800">
                              <Loader2 className="h-3 w-3 animate-spin shrink-0" aria-hidden="true" />
                              <span className="font-medium">
                                {b.stage_label || "Diproses..."}
                              </span>
                              <span className="tabular-nums text-slate-500">
                                • {formatDuration(getLiveElapsedSeconds(b))}
                              </span>
                            </div>
                          ) : b.elapsed_seconds !== null && b.elapsed_seconds !== undefined ? (
                            <div className="inline-flex items-center gap-1 text-[11px] tabular-nums text-slate-500">
                              <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />
                              <span>Durasi: {formatDuration(b.elapsed_seconds)}</span>
                            </div>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs tabular-nums">
                        <span className="font-semibold text-emerald-800">
                          {b.success_rows} sukses
                        </span>
                        {b.error_rows > 0 && (
                          <span className="ml-2 font-semibold text-rose-700">
                            • {b.error_rows} gagal
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-col items-start gap-1.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <StatusBadge status={b.status} />
                            {isAiEligible && !hasAiProblem && aiStats && (
                              <span
                                title={`AI diperbarui: ${aiStats.patients_updated || 0} pasien, ICD-10 +${aiStats.icd10_filled || 0}, ICD-9 +${aiStats.icd9_filled || 0}`}
                                className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800"
                              >
                                <Cpu className="h-3 w-3" aria-hidden="true" />
                                AI OK • {(aiStats.tokens_used || 0).toLocaleString("id-ID")} token
                              </span>
                            )}
                            {isAiEligible && hasAiProblem && (
                              <span
                                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                                  isSevereProblem
                                    ? "border-rose-300 bg-rose-50 text-rose-800"
                                    : "border-amber-300 bg-amber-50 text-amber-900"
                                }`}
                              >
                                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                                {aiAlert?.title || "Kendala AI"}
                              </span>
                            )}
                          </div>
                          {isAiEligible && hasAiProblem && (
                            <div className="max-w-md space-y-1 text-[11px] leading-snug text-slate-700">
                              <p className={isSevereProblem ? "text-rose-800" : "text-amber-900"}>
                                {aiAlert?.message || aiWarn}
                              </p>
                              {aiAlert?.failed_seps && aiAlert.failed_seps.length > 0 && (
                                <p className="font-mono text-[10px] text-rose-800">
                                  No. SEP Gagal AI: {aiAlert.failed_seps.join(", ")}
                                </p>
                              )}
                              <button
                                type="button"
                                disabled={!aiStatus?.configured || retryBatchAiMutation.isPending}
                                onClick={() => retryBatchAiMutation.mutate(b.id)}
                                className="inline-flex items-center gap-1 rounded-md border border-bpjs-500/40 bg-bpjs-50 px-2 py-0.5 text-[11px] font-semibold text-bpjs-700 hover:bg-bpjs-100 disabled:opacity-50"
                              >
                                <RefreshCw
                                  className={`h-3 w-3 ${
                                    retryingBatchId === b.id ? "animate-spin" : ""
                                  }`}
                                  aria-hidden="true"
                                />
                                {retryingBatchId === b.id ? "Memproses AI..." : "Ulangi AI Batch Ini"}
                              </button>
                            </div>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          type="button"
                          disabled={isBatchBusy || rollbackBatchMutation.isPending}
                          onClick={() => setRollbackTarget(b)}
                          title={
                            isBatchBusy
                              ? "Tunggu proses batch ini selesai"
                              : `Hapus / rollback semua data dari file "${b.filename}" saja`
                          }
                          className="inline-flex min-h-[34px] items-center gap-1 rounded-lg border border-rose-200 bg-white px-2.5 py-1 text-xs font-semibold text-rose-700 hover:border-rose-300 hover:bg-rose-50 disabled:opacity-40"
                        >
                          <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                          Rollback
                        </button>
                      </td>
                    </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <AccessibleOverlay
        open={rollbackTarget !== null}
        onClose={() => {
          if (!rollbackBatchMutation.isPending) setRollbackTarget(null);
        }}
        title="Rollback / Hapus 1 Batch Upload"
        subtitle={rollbackTarget ? rollbackTarget.filename : ""}
      >
        {rollbackTarget && (
          <div className="space-y-4 text-sm text-slate-700">
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs leading-relaxed text-rose-900">
              <div className="font-bold">Perhatian — Tindakan ini menghapus data impor dari batch ini</div>
              <p className="mt-1">
                Hanya data yang berasal dari file{" "}
                <strong>{rollbackTarget.filename}</strong> (
                <span className="uppercase">{rollbackTarget.source_system}</span>, periode{" "}
                <strong className="font-mono">{rollbackTarget.periode}</strong>,{" "}
                <strong className="tabular-nums">{rollbackTarget.success_rows}</strong> baris)
                yang akan dihapus. Data dari batch unggahan lain tetap aman, dan hasil validasi akan diperbarui otomatis.
              </p>
            </div>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={rollbackBatchMutation.isPending}
                onClick={() => setRollbackTarget(null)}
                className="min-h-[38px] rounded-lg border border-slate-300 bg-white px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Batal
              </button>
              <button
                type="button"
                disabled={rollbackBatchMutation.isPending}
                onClick={() => rollbackBatchMutation.mutate(rollbackTarget.id)}
                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
              >
                {rollbackBatchMutation.isPending ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                    Menghapus Batch...
                  </>
                ) : (
                  <>
                    <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                    Ya, Rollback Batch Ini
                  </>
                )}
              </button>
            </div>
          </div>
        )}
      </AccessibleOverlay>

      <AccessibleOverlay
        open={pendingVclaimBatch !== null}
        onClose={() => setPendingVclaimBatch(null)}
        title="Konfirmasi Impor V-Claim"
        subtitle={pendingVclaimBatch ? pendingVclaimBatch.filename : ""}
        maxWidthClass="max-w-xl"
      >
        {pendingVclaimBatch && (
          <div className="space-y-4 text-sm text-slate-700">
            <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs leading-relaxed text-amber-950">
              <div className="font-bold">File V-Claim belum diimpor</div>
              <p className="mt-1">
                Untuk melindungi data koding/rekam medis, impor V-Claim harus melewati
                pemeriksaan SEP duplikat. Di langkah berikutnya Anda dapat memilih
                <strong> Timpa Data Lama</strong> atau <strong>Lewati SEP Duplikat</strong>.
              </p>
            </div>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setPendingVclaimBatch(null)}
                className="min-h-[38px] rounded-lg border border-slate-300 bg-white px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Nanti
              </button>
              <button
                type="button"
                onClick={() => {
                  const id = pendingVclaimBatch.id;
                  setPendingVclaimBatch(null);
                  router.push(`/vclaim/import?batch_id=${id}`);
                }}
                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg bg-bpjs-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-bpjs-700"
              >
                Lanjut Konfirmasi
              </button>
            </div>
          </div>
        )}
      </AccessibleOverlay>
    </div>
  );
}
