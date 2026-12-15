"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
  Database,
  FileCheck2,
  FileSpreadsheet,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  ShieldAlert,
  SlidersHorizontal,
  Tag,
  UploadCloud,
  Users,
  X,
} from "lucide-react";
import { clsx } from "clsx";
import { useAuth } from "@/lib/auth-context";
import { LoginView } from "./LoginView";

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, logout, periode, setPeriode } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [mobileOpen, setMobileOpen] = useState(false);
  const mobileMenuBtnRef = useRef<HTMLButtonElement>(null);
  const mobileCloseBtnRef = useRef<HTMLButtonElement>(null);
  const checkedInitialPathRef = useRef(false);

  const [openMenus, setOpenMenus] = useState<Record<string, boolean>>({
    eklaim: true,
    vclaim: true,
    validasi: true,
  });

  useEffect(() => {
    if (!mobileOpen) return;
    mobileCloseBtnRef.current?.focus();
    function handleEscape(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        setMobileOpen(false);
        mobileMenuBtnRef.current?.focus();
      }
    }
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [mobileOpen]);

  const isAdmin = user?.role === "admin";
  const viewerAllowedRoutes = new Set([
    "/",
    "/validasi/kaidah-koding",
    "/validasi/ba-kesepakatan",
    "/validasi/purifikasi",
    "/validasi/indikasi-pending",
    "/validasi/kunjungan-berulang",
    "/validasi/underklaim",
    "/validasi/aturan",
    "/rekam-medis",
    "/koding",
    "/kesesuaian-dokumen",
    "/laporan",
  ]);
  const adminAllowedRoutes = new Set([
    ...viewerAllowedRoutes,
    "/upload",
    "/eklaim/import",
    "/eklaim/claims",
    "/vclaim/import",
    "/vclaim/visits",
    "/users",
  ]);
  const normalizedPath = pathname !== "/" && pathname.endsWith("/") ? pathname.slice(0, -1) : pathname;
  const isRouteAllowed = isAdmin
    ? adminAllowedRoutes.has(normalizedPath)
    : viewerAllowedRoutes.has(normalizedPath);
  const isDirectUrlEntry = Boolean(
    !loading && user && !checkedInitialPathRef.current && normalizedPath !== "/"
  );
  const isRouteBlocked = Boolean(user && (!isRouteAllowed || isDirectUrlEntry));

  useEffect(() => {
    if (loading) return;
    if (!user) {
      checkedInitialPathRef.current = false;
      return;
    }
    if (!checkedInitialPathRef.current) {
      if (normalizedPath !== "/") {
        router.replace("/");
        return;
      }
      checkedInitialPathRef.current = true;
      return;
    }
    if (!isRouteAllowed) {
      router.replace("/");
    }
  }, [loading, user, normalizedPath, isRouteAllowed, router]);

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-600">
        Memuat sesi Aplikasi Audit Klaim BPJS...
      </main>
    );
  }

  if (!user) {
    return <LoginView />;
  }

  const toggleMenu = (key: string) =>
    setOpenMenus((prev) => ({ ...prev, [key]: !prev[key] }));

  const navLinkClass = (href: string) =>
    clsx(
      "flex min-h-[44px] items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors lg:min-h-0",
      pathname === href
        ? "bg-bpjs-600 text-white shadow-sm"
        : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"
    );

  const subLinkClass = (href: string) =>
    clsx(
      "flex min-h-[40px] items-center gap-2 rounded-lg py-1.5 pl-9 pr-3 text-sm transition-colors lg:min-h-0",
      pathname === href
        ? "bg-bpjs-50 font-semibold text-bpjs-700"
        : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"
    );

  const showGlobalPeriodeFilter =
    ![
      "/",
      "/upload",
      "/eklaim/import",
      "/eklaim/claims",
      "/vclaim/import",
      "/vclaim/visits",
      "/rekam-medis",
      "/koding",
    ].includes(pathname) && !pathname.startsWith("/validasi");

  const sidebarContent = (
    <div className="flex h-full flex-col border-r border-slate-200 bg-white">
      <div className="flex shrink-0 items-center gap-2.5 border-b border-slate-200 px-4 py-3.5">
        <img
          src="/rs-susu.png"
          alt="Logo RSUD Sultan Suriansyah"
          width={40}
          height={40}
          className="h-10 w-10 shrink-0 rounded-lg border border-slate-200 bg-white object-contain p-0.5 shadow-sm"
        />
        <div className="min-w-0">
          <div className="truncate text-sm font-bold text-slate-900">
            Audit Klaim BPJS
          </div>
          <div className="truncate text-xs text-slate-600">
            {user.facility_nama || "Casemix Internal"}
          </div>
        </div>
      </div>

      <nav
        aria-label="Navigasi utama"
        className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3 py-3"
      >
        <Link
          href="/"
          className={navLinkClass("/")}
          onClick={() => setMobileOpen(false)}
        >
          <LayoutDashboard className="h-4 w-4 shrink-0" aria-hidden="true" />
          Ringkasan Validasi
        </Link>

        {isAdmin && (
          <>
            <Link
              href="/upload"
              className={navLinkClass("/upload")}
              onClick={() => setMobileOpen(false)}
            >
              <UploadCloud className="h-4 w-4 shrink-0" aria-hidden="true" />
              Upload File
            </Link>

            <div className="pt-1">
              <button
                type="button"
                aria-expanded={openMenus.eklaim}
                onClick={() => toggleMenu("eklaim")}
                className="flex min-h-[44px] w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 lg:min-h-0"
              >
                <span className="flex items-center gap-2.5">
                  <FileText className="h-4 w-4 text-slate-600" aria-hidden="true" />
                  E-Klaim
                </span>
                {openMenus.eklaim ? (
                  <ChevronDown className="h-4 w-4 text-slate-600" aria-hidden="true" />
                ) : (
                  <ChevronRight className="h-4 w-4 text-slate-600" aria-hidden="true" />
                )}
              </button>
              {openMenus.eklaim && (
                <div className="mt-0.5 space-y-0.5">
                  <Link
                    href="/eklaim/import"
                    className={subLinkClass("/eklaim/import")}
                    onClick={() => setMobileOpen(false)}
                  >
                    Import E-Klaim
                  </Link>
                  <Link
                    href="/eklaim/claims"
                    className={subLinkClass("/eklaim/claims")}
                    onClick={() => setMobileOpen(false)}
                  >
                    Data Klaim
                  </Link>
                </div>
              )}
            </div>

            <div>
              <button
                type="button"
                aria-expanded={openMenus.vclaim}
                onClick={() => toggleMenu("vclaim")}
                className="flex min-h-[44px] w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 lg:min-h-0"
              >
                <span className="flex items-center gap-2.5">
                  <FileSpreadsheet className="h-4 w-4 text-slate-600" aria-hidden="true" />
                  V-Claim
                </span>
                {openMenus.vclaim ? (
                  <ChevronDown className="h-4 w-4 text-slate-600" aria-hidden="true" />
                ) : (
                  <ChevronRight className="h-4 w-4 text-slate-600" aria-hidden="true" />
                )}
              </button>
              {openMenus.vclaim && (
                <div className="mt-0.5 space-y-0.5">
                  <Link
                    href="/vclaim/import"
                    className={subLinkClass("/vclaim/import")}
                    onClick={() => setMobileOpen(false)}
                  >
                    Import V-Claim
                  </Link>
                  <Link
                    href="/vclaim/visits"
                    className={subLinkClass("/vclaim/visits")}
                    onClick={() => setMobileOpen(false)}
                  >
                    Data Kunjungan
                  </Link>
                </div>
              )}
            </div>
          </>
        )}

        <div>
          <button
            type="button"
            aria-expanded={openMenus.validasi}
            onClick={() => toggleMenu("validasi")}
            className="flex min-h-[44px] w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 lg:min-h-0"
          >
            <span className="flex items-center gap-2.5">
              <ShieldAlert className="h-4 w-4 text-slate-600" aria-hidden="true" />
              Validasi Data
            </span>
            {openMenus.validasi ? (
              <ChevronDown className="h-4 w-4 text-slate-600" aria-hidden="true" />
            ) : (
              <ChevronRight className="h-4 w-4 text-slate-600" aria-hidden="true" />
            )}
          </button>
          {openMenus.validasi && (
            <div className="mt-0.5 space-y-0.5">
              {[
                ["kaidah-koding", "Kaidah Koding"],
                ["ba-kesepakatan", "BA Kesepakatan"],
                ["purifikasi", "Purifikasi"],
                ["indikasi-pending", "Indikasi Pending"],
                ["kunjungan-berulang", "Kunjungan Berulang"],
                ["underklaim", "Underklaim"],
              ].map(([slug, label]) => (
                <Link
                  key={slug}
                  href={`/validasi/${slug}`}
                  className={subLinkClass(`/validasi/${slug}`)}
                  onClick={() => setMobileOpen(false)}
                >
                  {label}
                </Link>
              ))}
              <Link
                href="/validasi/aturan"
                className={subLinkClass("/validasi/aturan")}
                onClick={() => setMobileOpen(false)}
              >
                <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                Aturan Validasi
              </Link>
            </div>
          )}
        </div>

        <Link
          href="/rekam-medis"
          className={navLinkClass("/rekam-medis")}
          onClick={() => setMobileOpen(false)}
        >
          <ClipboardCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
          Kelengkapan Rekam Medis
        </Link>

        <Link
          href="/koding"
          className={navLinkClass("/koding")}
          onClick={() => setMobileOpen(false)}
        >
          <Tag className="h-4 w-4 shrink-0" aria-hidden="true" />
          Koding
        </Link>

        <Link
          href="/kesesuaian-dokumen"
          className={navLinkClass("/kesesuaian-dokumen")}
          onClick={() => setMobileOpen(false)}
        >
          <FileCheck2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          Kesesuaian Dokumen
        </Link>

        <Link
          href="/laporan"
          className={navLinkClass("/laporan")}
          onClick={() => setMobileOpen(false)}
        >
          <Database className="h-4 w-4 shrink-0" aria-hidden="true" />
          Laporan &amp; Audit Log
        </Link>

        {isAdmin && (
          <Link
            href="/users"
            className={navLinkClass("/users")}
            onClick={() => setMobileOpen(false)}
          >
            <Users className="h-4 w-4 shrink-0" aria-hidden="true" />
            Manajemen Pengguna
          </Link>
        )}
      </nav>

      <div className="shrink-0 space-y-2 border-t border-slate-200 bg-white p-3">
        <div className="rounded-lg bg-slate-50 px-3 py-2">
          <div className="truncate text-xs font-semibold text-slate-900">
            {user.nama_lengkap}
          </div>
          <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-600">
            <span className="inline-block rounded bg-bpjs-100 px-1.5 py-0.5 font-medium uppercase text-bpjs-700">
              {user.role}
            </span>
            <span className="truncate">{user.jabatan}</span>
          </div>
        </div>
        <button
          type="button"
          onClick={logout}
          className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-800 transition-colors hover:bg-rose-100 active:bg-rose-200 lg:min-h-[36px]"
        >
          <LogOut className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>Keluar</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen w-full min-w-0 bg-slate-50">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-bpjs-700 focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white focus:shadow-lg"
      >
        Langsung ke konten utama
      </a>

      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 supports-[height:100dvh]:h-dvh lg:block">
        {sidebarContent}
      </aside>

      {mobileOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Menu Navigasi"
          className="fixed inset-0 z-50 flex lg:hidden"
        >
          <div
            className="fixed inset-0 bg-slate-900/50"
            onClick={() => {
              setMobileOpen(false);
              mobileMenuBtnRef.current?.focus();
            }}
          />
          <div className="relative z-10 h-full w-72 max-w-[85vw] bg-white">
            <button
              ref={mobileCloseBtnRef}
              type="button"
              onClick={() => {
                setMobileOpen(false);
                mobileMenuBtnRef.current?.focus();
              }}
              aria-label="Tutup menu navigasi"
              className="absolute right-2.5 top-2.5 inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
            >
              <X className="h-5 w-5" aria-hidden="true" />
            </button>
            {sidebarContent}
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white/95 px-4 py-2.5 backdrop-blur sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              ref={mobileMenuBtnRef}
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Buka menu navigasi"
              aria-expanded={mobileOpen}
              className="inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-lg border border-slate-300 p-1.5 text-slate-700 hover:bg-slate-100 lg:hidden"
            >
              <Menu className="h-5 w-5" aria-hidden="true" />
            </button>
            <span className="min-w-0 break-words text-xs font-medium text-slate-600 sm:text-sm">
              Siklus Audit Klaim BPJS •{" "}
              <strong className="text-slate-900">{user.facility_nama}</strong>
            </span>
          </div>

          {showGlobalPeriodeFilter && (
            <div className="flex items-center gap-2">
              <label
                htmlFor="global-periode-month"
                className="text-xs font-medium text-slate-700"
              >
                Bulan:
              </label>
              <input
                id="global-periode-month"
                type="month"
                value={/^\d{4}-\d{2}$/.test(periode) ? periode : ""}
                onChange={(e) => setPeriode(e.target.value)}
                className="min-h-[40px] rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-0"
              />
              {periode && (
                <button
                  type="button"
                  onClick={() => setPeriode("")}
                  className="min-h-[40px] rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 sm:min-h-0"
                >
                  Semua
                </button>
              )}
            </div>
          )}
        </header>

        <main id="main-content" tabIndex={-1} className="w-full min-w-0 flex-1 p-4 sm:p-6 focus:outline-none">
          {isRouteBlocked ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center shadow-sm">
              <h1 className="text-lg font-bold text-slate-900">Halaman Tidak Tersedia</h1>
              <p className="mt-1 text-sm text-slate-600">
                Rute tidak valid atau tidak sesuai hak akses. Mengalihkan ke Ringkasan Validasi...
              </p>
            </div>
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  );
}
