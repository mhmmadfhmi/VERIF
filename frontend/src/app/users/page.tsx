"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Plus, ShieldCheck, Trash2, Users } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { AccessibleOverlay, Card, QueryErrorState } from "@/components/ui/Primitives";

interface UserRow {
  id: number;
  username: string;
  email: string;
  nama_lengkap: string;
  jabatan: string;
  role: "admin" | "viewer";
  is_active: boolean;
  created_at?: string | null;
}

export default function UsersPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const isAdmin = user?.role === "admin";

  const [showModal, setShowModal] = useState(false);
  const [formErr, setFormErr] = useState("");
  const [actionErr, setActionErr] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [namaLengkap, setNamaLengkap] = useState("");
  const [jabatan, setJabatan] = useState("Staf Manajemen / Viewer");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"admin" | "viewer">("viewer");

  const {
    data: users,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<UserRow[]>({
    queryKey: ["admin-users"],
    enabled: isAdmin,
    queryFn: () => apiFetch<UserRow[]>("/auth/users"),
  });

  const createMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      apiFetch("/auth/users", {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
      setShowModal(false);
      setFormErr("");
      setUsername("");
      setEmail("");
      setNamaLengkap("");
      setJabatan("Staf Manajemen / Viewer");
      setPassword("");
      setRole("viewer");
    },
    onError: (err: unknown) => {
      setFormErr(err instanceof Error ? err.message : "Gagal menambahkan user");
    },
  });

  const toggleActiveMutation = useMutation({
    mutationFn: ({ id, is_active }: { id: number; is_active: boolean }) =>
      apiFetch(`/auth/users/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active }),
      }),
    onSuccess: () => {
      setActionErr("");
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err: unknown) => {
      setActionErr(
        err instanceof Error ? err.message : "Gagal mengubah status pengguna."
      );
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) =>
      apiFetch(`/auth/users/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setActionErr("");
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err: unknown) => {
      setActionErr(err instanceof Error ? err.message : "Gagal menghapus pengguna.");
    },
  });

  if (!isAdmin) {
    return (
      <Card className="p-8 text-center">
        <h1 className="text-lg font-bold text-slate-900">Akses Khusus Admin</h1>
        <p className="mt-1 text-sm text-slate-600">
          Halaman Manajemen Pengguna hanya dapat diakses oleh akun Admin.
        </p>
      </Card>
    );
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setFormErr("");
    createMutation.mutate({
      username: username.trim(),
      email: email.trim(),
      nama_lengkap: namaLengkap.trim(),
      jabatan: jabatan.trim(),
      password,
      role,
    });
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2.5">
          <Users className="h-6 w-6 text-bpjs-700" aria-hidden="true" />
          <div>
            <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
              Manajemen Pengguna
            </h1>
            <p className="text-sm text-slate-600">
              Kelola akun pengguna sistem (hanya 2 peran: Admin &amp; Viewer).
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setShowModal(true)}
          className="inline-flex min-h-[44px] items-center gap-2 self-start rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-bpjs-700 sm:min-h-0"
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          Tambah User
        </button>
      </div>

      {actionErr && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {actionErr}
          </span>
          <button
            type="button"
            onClick={() => setActionErr("")}
            className="text-xs font-semibold text-rose-800 hover:underline"
          >
            Tutup
          </button>
        </div>
      )}

      {isError ? (
        <QueryErrorState
          title="Gagal memuat daftar pengguna"
          error={error}
          onRetry={() => refetch()}
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-3">Username</th>
                  <th className="px-4 py-3">Nama Lengkap &amp; Email</th>
                  <th className="px-4 py-3">Jabatan</th>
                  <th className="px-4 py-3">Jenis User</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Aksi</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {isLoading ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-600">
                      Memuat daftar pengguna...
                    </td>
                  </tr>
                ) : (users || []).length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-600">
                      Belum ada pengguna terdaftar. Klik Tambah User untuk membuat akun baru.
                    </td>
                  </tr>
                ) : (
                  (users || []).map((u) => (
                    <tr key={u.id} className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-mono text-xs font-semibold text-slate-900">
                        {u.username}
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-medium text-slate-900">
                          {u.nama_lengkap}
                        </div>
                        <div className="text-xs text-slate-600">{u.email}</div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-700">
                        {u.jabatan}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold uppercase ${
                            u.role === "admin"
                              ? "bg-bpjs-100 text-bpjs-800"
                              : "bg-slate-100 text-slate-800"
                          }`}
                        >
                          <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                          {u.role}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-800">
                          <input
                            type="checkbox"
                            checked={u.is_active}
                            disabled={u.id === user?.id}
                            onChange={(e) =>
                              toggleActiveMutation.mutate({
                                id: u.id,
                                is_active: e.target.checked,
                              })
                            }
                            className="h-4 w-4 rounded border-slate-300 text-bpjs-600"
                          />
                          <span>{u.is_active ? "Aktif" : "Nonaktif"}</span>
                        </label>
                      </td>
                      <td className="px-4 py-3 text-right">
                        {u.id !== user?.id && (
                          <button
                            type="button"
                            onClick={() => {
                              if (
                                window.confirm(
                                  `Hapus pengguna '${u.username}'?`
                                )
                              ) {
                                deleteMutation.mutate(u.id);
                              }
                            }}
                            className="inline-flex min-h-[36px] items-center gap-1 rounded-lg border border-rose-300 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            Hapus
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <AccessibleOverlay
        open={showModal}
        onClose={() => setShowModal(false)}
        variant="modal"
        maxWidthClass="max-w-md"
        title="Tambah Pengguna Baru"
      >
        <form onSubmit={handleSubmit} className="space-y-3 text-sm">
          {formErr && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
            >
              {formErr}
            </div>
          )}
          <div>
            <label
              htmlFor="user-modal-username"
              className="block text-xs font-semibold text-slate-700"
            >
              Username
            </label>
            <input
              id="user-modal-username"
              type="text"
              required
              placeholder="mis. staf_keuangan"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="mt-1 min-h-[42px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
            />
          </div>
          <div>
            <label
              htmlFor="user-modal-email"
              className="block text-xs font-semibold text-slate-700"
            >
              Email
            </label>
            <input
              id="user-modal-email"
              type="email"
              required
              placeholder="staf@rsud.id"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1 min-h-[42px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
            />
          </div>
          <div>
            <label
              htmlFor="user-modal-nama"
              className="block text-xs font-semibold text-slate-700"
            >
              Nama Lengkap
            </label>
            <input
              id="user-modal-nama"
              type="text"
              required
              placeholder="Nama lengkap petugas"
              value={namaLengkap}
              onChange={(e) => setNamaLengkap(e.target.value)}
              className="mt-1 min-h-[42px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
            />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="user-modal-role"
                className="block text-xs font-semibold text-slate-700"
              >
                Jenis User (Peran)
              </label>
              <select
                id="user-modal-role"
                value={role}
                onChange={(e) =>
                  setRole(e.target.value as "admin" | "viewer")
                }
                className="mt-1 min-h-[42px] w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 sm:min-h-0"
              >
                <option value="viewer">Viewer</option>
                <option value="admin">Admin</option>
              </select>
            </div>
            <div>
              <label
                htmlFor="user-modal-jabatan"
                className="block text-xs font-semibold text-slate-700"
              >
                Jabatan
              </label>
              <input
                id="user-modal-jabatan"
                type="text"
                value={jabatan}
                onChange={(e) => setJabatan(e.target.value)}
                className="mt-1 min-h-[42px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
              />
            </div>
          </div>
          <div>
            <label
              htmlFor="user-modal-password"
              className="block text-xs font-semibold text-slate-700"
            >
              Kata Sandi
            </label>
            <input
              id="user-modal-password"
              type="password"
              required
              minLength={4}
              placeholder="Minimal 4 karakter"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 min-h-[42px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowModal(false)}
              className="min-h-[44px] rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 sm:min-h-0"
            >
              Batal
            </button>
            <button
              type="submit"
              disabled={createMutation.isPending}
              className="min-h-[44px] rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white hover:bg-bpjs-700 disabled:opacity-50 sm:min-h-0"
            >
              {createMutation.isPending ? "Menyimpan..." : "Simpan User"}
            </button>
          </div>
        </form>
      </AccessibleOverlay>
    </div>
  );
}
