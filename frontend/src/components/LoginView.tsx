"use client";

import React, { useState } from "react";
import { Lock, UserCheck, AlertCircle } from "lucide-react";
import { useAuth } from "@/lib/auth-context";

export function LoginView() {
  const { login } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      await login(username, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal masuk");
    } finally {
      setSubmitting(false);
    }
  }

  async function quickLogin(u: string, p: string) {
    setUsername(u);
    setPassword(p);
    setError("");
    setSubmitting(true);
    try {
      await login(u, p);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal masuk");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 p-3 sm:p-6">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-lg md:grid-cols-2">
        <div className="flex flex-col justify-between bg-bpjs-700 p-6 text-white sm:p-8">
          <div>
            <div className="flex items-center gap-3">
              <img
                src="/rs-susu.png"
                alt="Logo RSUD Sultan Suriansyah"
                width={48}
                height={48}
                className="h-12 w-12 shrink-0 rounded-xl bg-white object-contain p-1 shadow-sm"
              />
              <div>
                <div className="text-sm font-bold text-white">
                  Audit Klaim BPJS Kesehatan
                </div>
                <div className="text-xs text-bpjs-100">
                  RSUD Sultan Suriansyah
                </div>
              </div>
            </div>
            <h1 className="mt-5 text-xl font-bold leading-snug sm:text-2xl">
              Deteksi Potensi Pending &amp; Kesalahan Koding Sebelum Klaim Dikirim
            </h1>
            <p className="mt-3 text-sm leading-relaxed text-bpjs-100">
              Impor file TXT E-Klaim, Excel V-Claim, dan PDF Rekam Medis untuk
              validasi otomatis kaidah koding, BA Kesepakatan, purifikasi, serta
              pencocokan silang dokumen pendukung.
            </p>
          </div>
          <div className="mt-6 space-y-2 border-t border-white/20 pt-5 text-xs text-bpjs-100 sm:mt-8">
            <div className="flex items-center gap-2">
              <Lock className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>Enkripsi file unggahan &amp; kontrol akses RBAC (UU PDP)</span>
            </div>
            <div className="flex items-center gap-2">
              <UserCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>Dirancang untuk Admin Casemix &amp; Viewer Manajemen Faskes</span>
            </div>
          </div>
        </div>

        <div className="p-6 sm:p-8">
          <h2 className="text-xl font-bold text-slate-900">Masuk ke Sistem</h2>
          <p className="mt-1 text-sm text-slate-600">
            Gunakan akun fasilitas kesehatan Anda untuk mulai memeriksa klaim.
          </p>

          {error && (
            <div
              role="alert"
              className="mt-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800"
            >
              <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <div>
              <label
                htmlFor="login-username"
                className="block text-sm font-medium text-slate-700"
              >
                Username
              </label>
              <input
                id="login-username"
                type="text"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:py-2"
              />
            </div>
            <div>
              <label
                htmlFor="login-password"
                className="block text-sm font-medium text-slate-700"
              >
                Kata Sandi
              </label>
              <input
                id="login-password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:py-2"
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="min-h-[44px] w-full rounded-lg bg-bpjs-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-bpjs-700 disabled:opacity-50"
            >
              {submitting ? "Memeriksa..." : "Masuk"}
            </button>
          </form>

          <div className="mt-6 border-t border-slate-200 pt-5">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">
              Akses Cepat Peran Demo (2 Jenis User)
            </p>
            <div className="mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2 sm:gap-3">
              <button
                type="button"
                disabled={submitting}
                onClick={() => quickLogin("admin", "admin123")}
                className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-left text-xs transition hover:border-bpjs-600 hover:bg-bpjs-50 disabled:opacity-50"
              >
                <div className="font-semibold text-slate-900">dr. Budi Santoso</div>
                <div className="text-slate-600">Admin (Akses Penuh)</div>
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => quickLogin("viewer", "viewer123")}
                className="min-h-[44px] rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-left text-xs transition hover:border-bpjs-600 hover:bg-bpjs-50 disabled:opacity-50"
              >
                <div className="font-semibold text-slate-900">Siti Rahma</div>
                <div className="text-slate-600">Viewer (Validasi, RM &amp; Laporan)</div>
              </button>
            </div>
          </div>
        </div>
      </div>
    </main>
  );
}
