"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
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
  const [mobileOpen, setMobileOpen] = useState(false);

  const [openMenus, setOpenMenus] = useState<Record<string, boolean>>({
    eklaim: true,
    vclaim: true,
    validasi: true,
  });

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">
        Memuat sesi Aplikasi Audit Klaim BPJS...
      </div>
    );
  }

  if (!user) {
    return <LoginView />;
  }

  const isAdmin = user.role === "admin";

  const toggleMenu = (key: string) =>
    setOpenMenus((prev) => ({ ...prev, [key]: !prev[key] }));

  const navLinkClass = (href: string) =>
    clsx(
      "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
      pathname === href
        ? "bg-bpjs-600 text-white shadow-sm"
        : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
    );

  const subLinkClass = (href: string) =>
    clsx(
      "flex items-center gap-2 rounded-lg py-1.5 pl-9 pr-3 text-sm transition-colors",
      pathname === href
        ? "bg-bpjs-50 font-semibold text-bpjs-700"
        : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
    );

  const sidebarContent = (
    <div className="flex h-full flex-col border-r border-slate-200 bg-white">
      <div className="flex items-center gap-2.5 border-b border-slate-200 px-4 py-4">
        <img
          src="/rs-susu.png"
          alt="Logo RSUD Sultan Suriansyah"
          className="h-10 w-10 shrink-0 rounded-lg border border-slate-200 bg-white object-contain p-0.5 shadow-sm"
        />
        <div className="min-w-0">
          <div className="truncate text-sm font-bold text-slate-900">
            Audit Klaim BPJS
          </div>
          <div className="truncate text-xs text-slate-500">
            {user.facility_nama || "Casemix Internal"}
          </div>
        </div>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        <Link
          href="/"
          className={navLinkClass("/")}
          onClick={() => setMobileOpen(false)}
        >
          <LayoutDashboard className="h-4 w-4" />
          Ringkasan Validasi
        </Link>

        {isAdmin && (
          <>
            <Link
              href="/upload"
              className={navLinkClass("/upload")}
              onClick={() => setMobileOpen(false)}
            >
              <UploadCloud className="h-4 w-4" />
              Upload File
            </Link>

            {/* Dropdown E-Klaim */}
            <div className="pt-1">
              <button
                type="button"
                onClick={() => toggleMenu("eklaim")}
                className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100"
              >
                <span className="flex items-center gap-2.5">
                  <FileText className="h-4 w-4 text-slate-500" />
                  E-Klaim
                </span>
                {openMenus.eklaim ? (
                  <ChevronDown className="h-4 w-4 text-slate-400" />
                ) : (
                  <ChevronRight className="h-4 w-4 text-slate-400" />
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

            {/* Dropdown V-Claim */}
            <div>
              <button
                type="button"
                onClick={() => toggleMenu("vclaim")}
                className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100"
              >
                <span className="flex items-center gap-2.5">
                  <FileSpreadsheet className="h-4 w-4 text-slate-500" />
                  V-Claim
                </span>
                {openMenus.vclaim ? (
                  <ChevronDown className="h-4 w-4 text-slate-400" />
                ) : (
                  <ChevronRight className="h-4 w-4 text-slate-400" />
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

        {/* Dropdown Validasi Data */}
        <div>
          <button
            type="button"
            onClick={() => toggleMenu("validasi")}
            className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100"
          >
            <span className="flex items-center gap-2.5">
              <ShieldAlert className="h-4 w-4 text-slate-500" />
              Validasi Data
            </span>
            {openMenus.validasi ? (
              <ChevronDown className="h-4 w-4 text-slate-400" />
            ) : (
              <ChevronRight className="h-4 w-4 text-slate-400" />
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
                <SlidersHorizontal className="h-3.5 w-3.5" />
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
          <ClipboardCheck className="h-4 w-4" />
          Kelengkapan Rekam Medis
        </Link>

        <Link
          href="/koding"
          className={navLinkClass("/koding")}
          onClick={() => setMobileOpen(false)}
        >
          <Tag className="h-4 w-4" />
          Koding
        </Link>

        <Link
          href="/kesesuaian-dokumen"
          className={navLinkClass("/kesesuaian-dokumen")}
          onClick={() => setMobileOpen(false)}
        >
          <FileCheck2 className="h-4 w-4" />
          Kesesuaian Dokumen
        </Link>

        <Link
          href="/laporan"
          className={navLinkClass("/laporan")}
          onClick={() => setMobileOpen(false)}
        >
          <Database className="h-4 w-4" />
          Laporan &amp; Audit Log
        </Link>

        {isAdmin && (
          <Link
            href="/users"
            className={navLinkClass("/users")}
            onClick={() => setMobileOpen(false)}
          >
            <Users className="h-4 w-4" />
            Manajemen Pengguna
          </Link>
        )}
      </nav>

      <div className="border-t border-slate-200 p-3">
        <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2">
          <div className="min-w-0">
            <div className="truncate text-xs font-semibold text-slate-900">
              {user.nama_lengkap}
            </div>
            <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
              <span className="inline-block rounded bg-bpjs-100 px-1.5 py-0.5 font-medium uppercase text-bpjs-700">
                {user.role}
              </span>
              <span className="truncate">{user.jabatan}</span>
            </div>
          </div>
          <button
            type="button"
            onClick={logout}
            title="Keluar"
            className="rounded-md p-1.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-50">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 lg:block">{sidebarContent}</aside>

      {/* Mobile Sidebar */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/50"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative z-10 w-64 bg-white">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="absolute right-3 top-3 rounded-lg p-1 text-slate-500"
            >
              <X className="h-5 w-5" />
            </button>
            {sidebarContent}
          </div>
        </div>
      )}

      {/* Main content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex items-center justify-between border-b border-slate-200 bg-white/95 px-4 py-3 backdrop-blur sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-slate-200 p-1.5 text-slate-600 lg:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            <span className="text-xs font-medium text-slate-500 sm:text-sm">
              Siklus Audit Klaim BPJS •{" "}
              <strong className="text-slate-800">{user.facility_nama}</strong>
            </span>
          </div>

          {![
            "/",
            "/upload",
            "/eklaim/import",
            "/eklaim/claims",
            "/vclaim/import",
            "/vclaim/visits",
            "/koding",
          ].includes(pathname) && (
            <div className="flex items-center gap-2">
              <label className="hidden items-center gap-2 text-xs font-medium text-slate-600 sm:flex">
                Bulan:
                <input
                  type="month"
                  value={/^\d{4}-\d{2}$/.test(periode) ? periode : ""}
                  onChange={(e) => setPeriode(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-800 focus:border-bpjs-500 focus:outline-none"
                />
                {periode && (
                  <button
                    type="button"
                    onClick={() => setPeriode("")}
                    className="rounded-md border border-slate-200 px-2 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-100"
                  >
                    Semua
                  </button>
                )}
              </label>
            </div>
          )}
        </header>

        <main className="flex-1 p-4 sm:p-6">{children}</main>
      </div>
    </div>
  );
}
