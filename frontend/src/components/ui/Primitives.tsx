"use client";

import React, { useEffect, useId, useRef } from "react";
import { clsx } from "clsx";
import { AlertCircle, RefreshCw, X } from "lucide-react";

export function Card({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={clsx(
        "rounded-xl border border-slate-200 bg-white shadow-sm",
        className
      )}
    >
      {children}
    </div>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const styles: Record<string, string> = {
    kritis: "bg-rose-100 text-rose-800 border-rose-300",
    tinggi: "bg-orange-100 text-orange-800 border-orange-300",
    sedang: "bg-amber-100 text-amber-800 border-amber-300",
    rendah: "bg-slate-100 text-slate-700 border-slate-300",
  };
  const labels: Record<string, string> = {
    kritis: "Kritis",
    tinggi: "Tinggi",
    sedang: "Sedang",
    rendah: "Rendah",
  };
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold",
        styles[severity] || styles.rendah
      )}
    >
      {labels[severity] || severity}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    Lengkap: "bg-emerald-50 text-emerald-800 border-emerald-200",
    Sesuai: "bg-emerald-50 text-emerald-800 border-emerald-200",
    selesai: "bg-emerald-50 text-emerald-800 border-emerald-200",
    diperbaiki: "bg-emerald-50 text-emerald-800 border-emerald-200",
    "Tidak Lengkap": "bg-amber-50 text-amber-800 border-amber-200",
    Parsial: "bg-amber-50 text-amber-800 border-amber-200",
    ditinjau: "bg-sky-50 text-sky-800 border-sky-200",
    diproses: "bg-sky-50 text-sky-800 border-sky-200",
    "Tidak Terbaca": "bg-rose-50 text-rose-800 border-rose-200",
    "Tidak Sesuai": "bg-rose-50 text-rose-800 border-rose-200",
    gagal: "bg-rose-50 text-rose-800 border-rose-200",
    baru: "bg-slate-100 text-slate-800 border-slate-300",
    diabaikan: "bg-slate-200 text-slate-700 border-slate-300",
  };
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium",
        map[status] || "bg-slate-100 text-slate-700 border-slate-300"
      )}
    >
      {status}
    </span>
  );
}

export function QueryErrorState({
  title = "Gagal memuat data",
  error,
  onRetry,
}: {
  title?: string;
  error?: unknown;
  onRetry?: () => void;
}) {
  const detail =
    error instanceof Error && error.message
      ? error.message
      : "Terjadi gangguan koneksi ke server audit. Periksa jaringan atau ulangi beberapa saat lagi.";
  return (
    <Card className="border-rose-200 bg-rose-50/70 p-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-start gap-3">
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-700" aria-hidden="true" />
          <div>
            <h2 className="text-sm font-bold text-rose-900">{title}</h2>
            <p className="mt-0.5 text-xs text-rose-800">{detail}</p>
          </div>
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex min-h-[44px] items-center justify-center gap-1.5 self-start rounded-lg border border-rose-300 bg-white px-3.5 py-2 text-xs font-semibold text-rose-800 hover:bg-rose-100 sm:min-h-0"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Coba Lagi
          </button>
        )}
      </div>
    </Card>
  );
}

/**
 * Shared accessible modal/drawer container with Escape close, backdrop click,
 * focus restoration, and Tab focus trapping (R-26, R-32, R-39).
 */
export function AccessibleOverlay({
  open,
  onClose,
  title,
  subtitle,
  variant = "modal",
  maxWidthClass = "max-w-lg",
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  variant?: "modal" | "drawer";
  maxWidthClass?: string;
  children: React.ReactNode;
}) {
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    previousFocusRef.current = document.activeElement as HTMLElement | null;

    const panel = panelRef.current;
    if (panel) {
      const firstFocusable = panel.querySelector<HTMLElement>(
        'button, [href], input:not([type="hidden"]), select, textarea, [tabindex]:not([tabindex="-1"])'
      );
      (firstFocusable || panel).focus();
    }

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseRef.current();
        return;
      }
      if (e.key !== "Tab" || !panelRef.current) return;
      const focusables = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        )
      );
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      previousFocusRef.current?.focus?.();
    };
  }, [open]);

  if (!open) return null;

  return (
    <div
      className={clsx(
        "fixed inset-0 z-50 flex bg-slate-900/50",
        variant === "drawer" ? "justify-end" : "items-center justify-center p-4"
      )}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={clsx(
          "bg-white shadow-2xl focus:outline-none",
          variant === "drawer"
            ? `flex h-full w-full ${maxWidthClass} flex-col overflow-y-auto p-5 sm:p-6`
            : `max-h-[92vh] w-full ${maxWidthClass} overflow-y-auto rounded-2xl p-5 sm:p-6`
        )}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 pb-4">
          <div className="min-w-0">
            <h2 id={titleId} className="text-base font-bold text-slate-900 sm:text-lg">
              {title}
            </h2>
            {subtitle && (
              <p className="mt-0.5 text-xs text-slate-600">{subtitle}</p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Tutup dialog"
            className="inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900 sm:min-h-[36px] sm:min-w-[36px]"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>
        <div className="mt-4 flex-1">{children}</div>
      </div>
    </div>
  );
}
