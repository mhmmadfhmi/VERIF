"use client";

import React, { useState } from "react";
import { ShieldCheck, Lock, UserCheck, AlertCircle } from "lucide-react";
import { useAuth } from "@/lib/auth-context";

export function LoginView() {
  const { login } = useAuth();
  const [username, setUsername] = useState("rina");
  const [password, setPassword] = useState("casemix123");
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
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-bpjs-900 via-slate-900 to-slate-800 p-4">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-2xl bg-white shadow-2xl md:grid-cols-2">
        <div className="flex flex-col justify-between bg-bpjs-700 p-8 text-white">
          <div>
            <div className="flex items-center gap-3">
              <img
                src="/rs-susu.png"
                alt="Logo RSUD Sultan Suriansyah"
                className="h-12 w-12 shrink-0 rounded-xl bg-white object-contain p-1 shadow-sm"
              />
              <div className="inline-flex items-center gap-2 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold tracking-wide">
                <ShieldCheck className="h-4 w-4" />
                Audit Klaim BPJS Kesehatan
              </div>
            </div>
            <h1 className="mt-5 text-2xl font-bold leading-snug">
              Deteksi Potensi Pending &amp; Kesalahan Koding Sebelum Klaim Dikirim
            </h1>
            <p className="mt-3 text-sm text-bpjs-100 leading-relaxed">
              Impor file TXT E-Klaim, Excel V-Claim, dan PDF Rekam Medis untuk
              validasi otomatis kaidah koding, BA Kesepakatan, purifikasi, serta
              pencocokan silang dokumen pendukung.
            </p>
          </div>
          <div className="mt-8 space-y-2 border-t border-white/20 pt-5 text-xs text-bpjs-100">
            <div className="flex items-center gap-2">
              <Lock className="h-4 w-4 shrink-0" />
              <span>Enkripsi file unggahan &amp; kontrol akses RBAC (UU PDP)</span>
            </div>
            <div className="flex items-center gap-2">
              <UserCheck className="h-4 w-4 shrink-0" />
              <span>Dirancang untuk Admin Casemix &amp; Viewer Manajemen Faskes</span>
            </div>
          </div>
        </div>

        <div className="p-8">
          <h2 className="text-xl font-bold text-slate-900">Masuk ke Sistem</h2>
          <p className="mt-1 text-sm text-slate-500">
            Gunakan akun fasilitas kesehatan Anda untuk mulai memeriksa klaim.
          </p>

          {error && (
            <div className="mt-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <div>
              <label className="block text-sm font-medium text-slate-700">
                Username
              </label>
              <input
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-bpjs-500 focus:outline-none focus:ring-2 focus:ring-bpjs-500/20"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700">
                Kata Sandi
              </label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-bpjs-500 focus:outline-none focus:ring-2 focus:ring-bpjs-500/20"
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-bpjs-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-bpjs-700 disabled:opacity-50"
            >
              {submitting ? "Memeriksa..." : "Masuk"}
            </button>
          </form>

          <div className="mt-6 border-t border-slate-200 pt-5">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Akses Cepat Peran Demo (2 Jenis User)
            </p>
            <div className="mt-2.5 grid grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => quickLogin("admin", "admin123")}
                className="rounded-lg border border-slate-200 px-3 py-2.5 text-left text-xs hover:border-bpjs-500 hover:bg-bpjs-50"
              >
                <div className="font-semibold text-slate-800">dr. Budi Santoso</div>
                <div className="text-slate-500">Admin (Akses Penuh)</div>
              </button>
              <button
                type="button"
                onClick={() => quickLogin("viewer", "viewer123")}
                className="rounded-lg border border-slate-200 px-3 py-2.5 text-left text-xs hover:border-bpjs-500 hover:bg-bpjs-50"
              >
                <div className="font-semibold text-slate-800">Siti Rahma</div>
                <div className="text-slate-500">Viewer (Validasi, RM &amp; Laporan)</div>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
