"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Pencil, Search, Tag, X } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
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
  no_sep: string;
  is_konsul: boolean;
  poliklinik: string[];
  diagnosa_rows: DiagnosaRow[];
  tindakan_rows: TindakanRow[];
}

export default function KodingPage() {
  const { user, periode } = useAuth();
  const queryClient = useQueryClient();
  const canEdit = user?.role === "admin";
  const [search, setSearch] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draftDiagnosa, setDraftDiagnosa] = useState<DiagnosaRow[]>([]);
  const [draftTindakan, setDraftTindakan] = useState<TindakanRow[]>([]);
  const [saveErr, setSaveErr] = useState("");
  const [saveSuccess, setSaveSuccess] = useState("");

  const { data, isLoading } = useQuery<{ total: number; items: KodingItem[] }>({
    queryKey: ["koding-list", periode, search],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (periode && !search.trim()) qs.set("periode", periode);
      if (search.trim()) qs.set("search", search.trim());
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
        ["koding-list", periode, search],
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
  }

  const filteredItems = (data?.items || []).filter((item) => {
    const q = search.trim().toLowerCase();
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

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2.5">
        <Tag className="h-6 w-6 text-bpjs-600" />
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Koding</h1>
          <p className="text-sm text-slate-500">
            Pengambilan data langsung dari Kelengkapan Rekam Medis: No. SEP,
            Poliklinik, Diagnosa (+ Kode ICD-10), dan Tindakan (+ Kode ICD-9).
            Jika ada konsul, seluruh diagnosa &amp; poliklinik ditampilkan.
          </p>
        </div>
      </div>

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

      <Card className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            placeholder="Cari No. SEP..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-bpjs-500 focus:outline-none"
          />
        </div>
        {search && (
          <button
            type="button"
            onClick={() => setSearch("")}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100"
          >
            Reset
          </button>
        )}
      </Card>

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
                            <button
                              type="button"
                              onClick={() => startEdit(item)}
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                              Edit Kode
                            </button>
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
  );
}
