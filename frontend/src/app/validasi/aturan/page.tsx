"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, BookOpen, Calendar, Plus, SlidersHorizontal, Trash2 } from "lucide-react";
import { CATEGORY_META, apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { AccessibleOverlay, Card, QueryErrorState, SeverityBadge } from "@/components/ui/Primitives";

interface RuleItem {
  id: number;
  kategori: string;
  kode_aturan: string;
  nama_aturan: string;
  deskripsi: string;
  referensi_regulasi?: string;
  tanggal_berlaku?: string;
  kondisi_json?: Record<string, unknown>;
  tingkat_keparahan: string;
  saran_perbaikan: string;
  is_active: boolean;
}

const RULE_CATEGORY_CONFIG: Record<
  string,
  { codePlaceholder: string; defaultRef: string; hint: string }
> = {
  "kaidah-koding": {
    codePlaceholder: "mis. KK-015",
    defaultRef: "PMK 26/2021 Bab II",
    hint: "Kaidah Koding (PMK 26/2021 Bab II & ICD-10 Vol. 2): atur logika antar-kode (Wajib Bersama / Dilarang Bersamaan / Wajib Digabung), rentang usia, jenis kelamin, dan indikator Special CMG.",
  },
  "ba-kesepakatan": {
    codePlaceholder: "mis. BA-005",
    defaultRef: "BA Kesepakatan BPJS",
    hint: "BA Kesepakatan: validasi LOS min/maks, hari & jenis ruang intensif (ICU/NICU/PICU), jam ventilator, diagnosis khusus ICD-10, prosedur ICD-9, dan pengecualian status pulang.",
  },
  purifikasi: {
    codePlaceholder: "mis. PUR-006",
    defaultRef: "PMK 28/2014 & PMK 3/2023",
    hint: "Purifikasi Administratif: validasi struktur No. SEP 19 karakter + prefix Kode RS, kesesuaian Tanggal SEP V-Claim vs E-Klaim, Hak Kelas vs Kelas Rawat, kelengkapan komponen billing RS, No. Kartu 13 digit, DPJP, dan tarif 0.",
  },
  "indikasi-pending": {
    codePlaceholder: "mis. PND-004",
    defaultRef: "PMK 24/2022 & Perpres 82/2018",
    hint: "Indikasi Pending: cek padanan V-Claim, checklist dokumen wajib PDF per layanan, beda tanggal masuk/pulang, TTE/pengesahan DPJP, serta deteksi penjamin ganda / KLL / KAK.",
  },
  "kunjungan-berulang": {
    codePlaceholder: "mis. KB-003",
    defaultRef: "PMK 26/2021 Bab III",
    hint: "Kunjungan Berulang / Episode Pelayanan: cek jarak hari readmisi, kesamaan diagnosis/bab ICD-10, kesamaan poliklinik RJ, serta pengecualian layanan serial (HD, Kemoterapi, Radioterapi, Rehab, Thalassemia).",
  },
  underklaim: {
    codePlaceholder: "mis. UK-003",
    defaultRef: "PMK 26/2021 & PMK 3/2023",
    hint: "Underklaim: tangkap potensi undercoding melalui rasio RS/INA-CBG, diagnosis sekunder kosong, minimal LOS, potensi Top-Up/Special CMG belum terinput, dan filter kelas rawat.",
  },
};

const REGULASI_PRESETS = [
  "PMK 26/2021 Bab II",
  "PMK 26/2021 Bab III (Episode Pelayanan)",
  "PMK 3/2023",
  "PMK 24/2022 (Rekam Medis Elektronik)",
  "PMK 28/2014 (Pedoman Pelaksanaan JKN)",
  "Perpres 82/2018",
  "BA Kesepakatan BPJS Kesehatan",
];

const RM_DOC_OPTIONS: Array<[string, string]> = [
  ["laporan_operasi", "Laporan Operasi / Tindakan Bedah"],
  ["pengkajian", "Resume Medis / Pengkajian Harian"],
  ["penunjang", "Hasil Penunjang (Lab / Radiologi / USG)"],
  ["rincian_biaya", "Rincian Billing Pelayanan Pasien"],
  ["konsultasi", "Lembar Konsultasi Spesialis"],
];

const SERIAL_EXCLUSION_PRESETS: Array<[string, string]> = [
  ["39.95", "39.95 Hemodialisis"],
  ["99.25", "99.25 Kemoterapi"],
  ["92.2", "92.2- Radioterapi"],
  ["93.39", "93.39 Rehabilitasi Medik"],
  ["D56", "D56 Thalassemia"],
];

export default function ValidationRulesPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const canEdit = user?.role === "admin";

  const [showModal, setShowModal] = useState(false);
  const [formErr, setFormErr] = useState("");
  const [actionErr, setActionErr] = useState("");

  // Global rule fields
  const [kategori, setKategori] = useState("ba-kesepakatan");
  const [kodeAturan, setKodeAturan] = useState("");
  const [namaAturan, setNamaAturan] = useState("");
  const [deskripsi, setDeskripsi] = useState("");
  const [referensiRegulasi, setReferensiRegulasi] = useState("BA Kesepakatan BPJS");
  const [tanggalBerlaku, setTanggalBerlaku] = useState("");
  const [isActiveNew, setIsActiveNew] = useState(true);
  const [tingkatKeparahan, setTingkatKeparahan] = useState("tinggi");
  const [saranPerbaikan, setSaranPerbaikan] = useState("");
  const [jenisRawat, setJenisRawat] = useState("");

  // A. BA Kesepakatan
  const [minLos, setMinLos] = useState("");
  const [maxLos, setMaxLos] = useState("");
  const [minIcuDays, setMinIcuDays] = useState("");
  const [jenisRuangIntensif, setJenisRuangIntensif] = useState("");
  const [minVentHours, setMinVentHours] = useState("");
  const [caraPulang, setCaraPulang] = useState("");
  const [keyword, setKeyword] = useState("");

  // B. Kaidah Koding (plus shared icd10Prefix / icd9Code)
  const [icd10Prefix, setIcd10Prefix] = useState("");
  const [icd10SekunderPrefix, setIcd10SekunderPrefix] = useState("");
  const [icd9Code, setIcd9Code] = useState("");
  const [logicOperator, setLogicOperator] = useState("");
  const [jenisKelamin, setJenisKelamin] = useState("");
  const [minAge, setMinAge] = useState("");
  const [maxAge, setMaxAge] = useState("");
  const [ageUnit, setAgeUnit] = useState("hari");
  const [ageMode, setAgeMode] = useState("wajib_dalam_rentang");
  const [specialCmg, setSpecialCmg] = useState("");

  // C. Purifikasi
  const [exactSepLen, setExactSepLen] = useState("19");
  const [validateSepPrefix, setValidateSepPrefix] = useState(true);
  const [checkHakKelasMismatch, setCheckHakKelasMismatch] = useState(true);
  const [checkBillingCompleteness, setCheckBillingCompleteness] = useState(true);
  const [checkNokartuNik, setCheckNokartuNik] = useState(true);
  const [checkMissingDpjp, setCheckMissingDpjp] = useState(false);
  const [checkZeroTarif, setCheckZeroTarif] = useState(false);
  const [checkTglSepMismatch, setCheckTglSepMismatch] = useState(false);

  // D. Indikasi Pending
  const [requireVclaim, setRequireVclaim] = useState(false);
  const [requirePdfComplete, setRequirePdfComplete] = useState(true);
  const [checkDiagMismatch, setCheckDiagMismatch] = useState(true);
  const [requiredRmDocs, setRequiredRmDocs] = useState<string[]>(["pengkajian", "rincian_biaya"]);
  const [checkDateMismatch, setCheckDateMismatch] = useState(true);
  const [checkDpjpSignature, setCheckDpjpSignature] = useState(true);
  const [checkKllKak, setCheckKllKak] = useState(false);

  // E. Kunjungan Berulang
  const [readmissionDays, setReadmissionDays] = useState("30");
  const [diagMatchCriteria, setDiagMatchCriteria] = useState("same_chapter");
  const [samePoliOnly, setSamePoliOnly] = useState(true);
  const [excludeSerialCodes, setExcludeSerialCodes] = useState<string[]>(["39.95", "99.25"]);
  const [customExcludeCodes, setCustomExcludeCodes] = useState("");

  // F. Underklaim
  const [minTarifRatio, setMinTarifRatio] = useState("1.35");
  const [minTarifRs, setMinTarifRs] = useState("");
  const [severityLevel, setSeverityLevel] = useState("I");
  const [requireEmptySecondary, setRequireEmptySecondary] = useState(false);
  const [checkMissingSpecialCmg, setCheckMissingSpecialCmg] = useState(false);
  const [kelasRawatFilter, setKelasRawatFilter] = useState("");

  const { data, isLoading, isError, error, refetch } = useQuery<{ items: RuleItem[] }>({
    queryKey: ["validation-rules"],
    queryFn: () => apiFetch<{ items: RuleItem[] }>("/validations/rules"),
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, is_active }: { id: number; is_active: boolean }) =>
      apiFetch(`/validations/rules/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active }),
      }),
    onSuccess: () => {
      setActionErr("");
      queryClient.invalidateQueries({ queryKey: ["validation-rules"] });
    },
    onError: (err: unknown) => {
      setActionErr(
        err instanceof Error ? err.message : "Gagal mengubah status aturan."
      );
    },
  });

  function resetFormFields(nextCat = "ba-kesepakatan") {
    setFormErr("");
    setKategori(nextCat);
    setKodeAturan("");
    setNamaAturan("");
    setDeskripsi("");
    setReferensiRegulasi(RULE_CATEGORY_CONFIG[nextCat]?.defaultRef || "");
    setTanggalBerlaku("");
    setIsActiveNew(true);
    setTingkatKeparahan("tinggi");
    setSaranPerbaikan("");
    setJenisRawat("");
    setMinLos("");
    setMaxLos("");
    setMinIcuDays("");
    setJenisRuangIntensif("");
    setMinVentHours("");
    setCaraPulang("");
    setKeyword("");
    setIcd10Prefix("");
    setIcd10SekunderPrefix("");
    setIcd9Code("");
    setLogicOperator("");
    setJenisKelamin("");
    setMinAge("");
    setMaxAge("");
    setAgeUnit("hari");
    setAgeMode("wajib_dalam_rentang");
    setSpecialCmg("");
    setExactSepLen("19");
    setValidateSepPrefix(true);
    setCheckHakKelasMismatch(true);
    setCheckBillingCompleteness(true);
    setCheckNokartuNik(true);
    setCheckMissingDpjp(false);
    setCheckZeroTarif(false);
    setRequireVclaim(false);
    setRequirePdfComplete(true);
    setCheckDiagMismatch(true);
    setRequiredRmDocs(["pengkajian", "rincian_biaya"]);
    setCheckDateMismatch(true);
    setCheckDpjpSignature(true);
    setCheckKllKak(false);
    setReadmissionDays("30");
    setDiagMatchCriteria("same_chapter");
    setSamePoliOnly(true);
    setExcludeSerialCodes(["39.95", "99.25"]);
    setCustomExcludeCodes("");
    setMinTarifRatio("1.35");
    setMinTarifRs("");
    setSeverityLevel("I");
    setRequireEmptySecondary(false);
    setCheckMissingSpecialCmg(false);
    setKelasRawatFilter("");
  }

  const createMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      apiFetch("/validations/rules", {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["validation-rules"] });
      setShowModal(false);
      resetFormFields(kategori);
    },
    onError: (err: unknown) => {
      setFormErr(err instanceof Error ? err.message : "Gagal menambah aturan");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) =>
      apiFetch(`/validations/rules/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setActionErr("");
      queryClient.invalidateQueries({ queryKey: ["validation-rules"] });
    },
    onError: (err: unknown) => {
      setActionErr(err instanceof Error ? err.message : "Gagal menghapus aturan.");
    },
  });

  function handleCategoryChange(nextCat: string) {
    setKategori(nextCat);
    setReferensiRegulasi(RULE_CATEGORY_CONFIG[nextCat]?.defaultRef || "");
  }

  function handleCreateRule(e: React.FormEvent) {
    e.preventDefault();
    setFormErr("");
    const kondisi: Record<string, unknown> = {};
    if (jenisRawat.trim()) kondisi.jenis_rawat = jenisRawat.trim().toUpperCase();

    if (kategori === "ba-kesepakatan") {
      if (minLos.trim()) kondisi.min_los = Number(minLos);
      if (maxLos.trim()) kondisi.max_los = Number(maxLos);
      if (minIcuDays.trim()) kondisi.min_icu_days = Number(minIcuDays);
      if (jenisRuangIntensif) kondisi.jenis_ruang_intensif = jenisRuangIntensif;
      if (minVentHours.trim()) kondisi.min_vent_hours = Number(minVentHours);
      if (icd10Prefix.trim()) kondisi.icd10_prefix = icd10Prefix.trim().toUpperCase();
      if (icd9Code.trim()) kondisi.icd9_code = icd9Code.trim().toUpperCase();
      if (caraPulang) kondisi.cara_pulang = caraPulang;
      if (keyword.trim()) kondisi.keyword = keyword.trim();
    } else if (kategori === "kaidah-koding") {
      if (icd10Prefix.trim()) kondisi.icd10_prefix = icd10Prefix.trim().toUpperCase();
      if (icd10SekunderPrefix.trim()) kondisi.icd10_sekunder_prefix = icd10SekunderPrefix.trim().toUpperCase();
      if (icd9Code.trim()) kondisi.icd9_code = icd9Code.trim().toUpperCase();
      if (logicOperator) kondisi.logic_operator = logicOperator;
      if (jenisKelamin) kondisi.jenis_kelamin = jenisKelamin;
      if (minAge.trim()) kondisi.min_age = Number(minAge);
      if (maxAge.trim()) kondisi.max_age = Number(maxAge);
      if (minAge.trim() || maxAge.trim()) {
        kondisi.age_unit = ageUnit;
        kondisi.age_mode = ageMode;
      }
      if (specialCmg) kondisi.special_cmg = specialCmg;
    } else if (kategori === "purifikasi") {
      if (exactSepLen.trim()) kondisi.exact_sep_len = Number(exactSepLen);
      if (validateSepPrefix) kondisi.validate_sep_prefix = true;
      if (checkHakKelasMismatch) kondisi.check_hak_kelas_mismatch = true;
      if (checkBillingCompleteness) kondisi.check_billing_completeness = true;
      if (checkNokartuNik) kondisi.check_nokartu_nik = true;
      if (checkMissingDpjp) kondisi.check_missing_dpjp = true;
      if (checkZeroTarif) kondisi.check_zero_tarif = true;
      if (checkTglSepMismatch) kondisi.check_tgl_sep_mismatch = true;
    } else if (kategori === "indikasi-pending") {
      if (requireVclaim) kondisi.require_vclaim = true;
      if (requirePdfComplete) kondisi.require_pdf_complete = true;
      if (checkDiagMismatch) kondisi.check_diag_mismatch = true;
      if (requiredRmDocs.length > 0) kondisi.required_rm_docs = requiredRmDocs;
      if (checkDateMismatch) kondisi.check_date_mismatch = true;
      if (checkDpjpSignature) kondisi.check_dpjp_signature = true;
      if (checkKllKak) kondisi.check_kll_kak = true;
      if (icd10Prefix.trim()) kondisi.icd10_prefix = icd10Prefix.trim().toUpperCase();
    } else if (kategori === "kunjungan-berulang") {
      if (readmissionDays.trim()) kondisi.readmission_days = Number(readmissionDays);
      kondisi.diag_match_criteria = diagMatchCriteria;
      if (samePoliOnly) kondisi.same_poli_only = true;
      const extra = customExcludeCodes
        .split(/[,;]+/)
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const combinedExcludes = Array.from(new Set([...excludeSerialCodes, ...extra]));
      if (combinedExcludes.length > 0) kondisi.exclude_serial_codes = combinedExcludes;
    } else if (kategori === "underklaim") {
      if (minTarifRatio.trim()) kondisi.min_tarif_ratio = Number(minTarifRatio);
      if (minTarifRs.trim()) kondisi.min_tarif_rs = Number(minTarifRs);
      if (severityLevel) kondisi.severity_level = severityLevel;
      if (requireEmptySecondary) kondisi.require_empty_secondary = true;
      if (minLos.trim()) kondisi.min_los = Number(minLos);
      if (checkMissingSpecialCmg) kondisi.check_missing_special_cmg = true;
      if (kelasRawatFilter) kondisi.kelas_rawat_filter = kelasRawatFilter;
      if (icd10Prefix.trim()) kondisi.icd10_prefix = icd10Prefix.trim().toUpperCase();
    }

    createMutation.mutate({
      kategori,
      kode_aturan: kodeAturan.trim().toUpperCase(),
      nama_aturan: namaAturan.trim(),
      deskripsi: deskripsi.trim(),
      referensi_regulasi: referensiRegulasi.trim(),
      tanggal_berlaku: tanggalBerlaku.trim(),
      tingkat_keparahan: tingkatKeparahan,
      saran_perbaikan: saranPerbaikan.trim(),
      kondisi_json: kondisi,
      is_active: isActiveNew,
    });
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2.5">
          <SlidersHorizontal className="h-6 w-6 text-bpjs-700" aria-hidden="true" />
          <div>
            <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
              Pengaturan Aturan Validasi
            </h1>
            <p className="text-sm text-slate-600">
              Kelola aturan Kaidah Koding, BA Kesepakatan, Purifikasi, Indikasi
              Pending, Kunjungan Berulang, dan Underklaim sesuai regulasi JKN.
            </p>
          </div>
        </div>
        {canEdit && (
          <button
            type="button"
            onClick={() => setShowModal(true)}
            className="inline-flex min-h-[44px] items-center gap-2 self-start rounded-lg bg-bpjs-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-bpjs-700 sm:min-h-0"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            Tambah Aturan Validasi
          </button>
        )}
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

      {isLoading ? (
        <Card className="p-8 text-center text-sm text-slate-600">
          Memuat daftar aturan...
        </Card>
      ) : isError ? (
        <QueryErrorState
          title="Gagal memuat daftar aturan validasi"
          error={error}
          onRetry={() => refetch()}
        />
      ) : (data?.items || []).length === 0 ? (
        <Card className="p-8 text-center text-sm text-slate-600">
          Belum ada aturan validasi terdaftar. Klik Tambah Aturan Validasi untuk membuat aturan baru.
        </Card>
      ) : (
        <div className="space-y-3">
          {data?.items.map((rule) => (
            <Card key={rule.id} className="p-5">
              <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-bold text-slate-800">
                      {rule.kode_aturan}
                    </span>
                    <span className="text-xs font-semibold text-bpjs-700">
                      {CATEGORY_META[rule.kategori]?.label || rule.kategori}
                    </span>
                    <SeverityBadge severity={rule.tingkat_keparahan} />
                    {rule.referensi_regulasi && (
                      <span className="inline-flex items-center gap-1 rounded border border-slate-300 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-800">
                        <BookOpen className="h-3 w-3" aria-hidden="true" />
                        {rule.referensi_regulasi}
                      </span>
                    )}
                    {rule.tanggal_berlaku && (
                      <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium tabular-nums text-slate-700">
                        <Calendar className="h-3 w-3" aria-hidden="true" />
                        Berlaku: {rule.tanggal_berlaku}
                      </span>
                    )}
                  </div>
                  <h2 className="text-sm font-bold text-slate-900">
                    {rule.nama_aturan}
                  </h2>
                  <p className="text-xs text-slate-700">{rule.deskripsi}</p>
                  {rule.kondisi_json && Object.keys(rule.kondisi_json).length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {Object.entries(rule.kondisi_json).map(([k, v]) => (
                        <span
                          key={k}
                          className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-900"
                        >
                          {k}: {Array.isArray(v) ? v.join(", ") : String(v)}
                        </span>
                      ))}
                    </div>
                  )}
                  <p className="text-xs text-slate-600">
                    <strong>Saran:</strong> {rule.saran_perbaikan}
                  </p>
                </div>

                <div className="flex shrink-0 items-center gap-3">
                  <label className="inline-flex cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      checked={rule.is_active}
                      disabled={!canEdit}
                      onChange={(e) =>
                        toggleMutation.mutate({
                          id: rule.id,
                          is_active: e.target.checked,
                        })
                      }
                      className="h-4 w-4 rounded border-slate-300 text-bpjs-600 focus:ring-bpjs-600"
                    />
                    <span className="text-xs font-semibold text-slate-700">
                      {rule.is_active ? "Aktif" : "Nonaktif"}
                    </span>
                  </label>
                  {canEdit && (
                    <button
                      type="button"
                      onClick={() => {
                        if (window.confirm(`Hapus aturan ${rule.kode_aturan}?`)) {
                          deleteMutation.mutate(rule.id);
                        }
                      }}
                      aria-label={`Hapus aturan ${rule.kode_aturan}`}
                      title="Hapus aturan"
                      className="inline-flex min-h-[40px] min-w-[40px] items-center justify-center rounded-md p-1.5 text-slate-600 hover:bg-rose-50 hover:text-rose-700 sm:min-h-0 sm:min-w-0"
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </button>
                  )}
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}

      <AccessibleOverlay
        open={showModal}
        onClose={() => setShowModal(false)}
        variant="modal"
        maxWidthClass="max-w-2xl"
        title="Tambah Aturan Validasi Baru"
      >
        <form onSubmit={handleCreateRule} className="space-y-3.5 text-sm">
          {formErr && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
            >
              {formErr}
            </div>
          )}

          {/* Header Kategori & Kode */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="rule-kategori"
                className="block text-xs font-semibold text-slate-700"
              >
                Kategori Validasi
              </label>
              <select
                id="rule-kategori"
                value={kategori}
                onChange={(e) => handleCategoryChange(e.target.value)}
                className="mt-1 min-h-[40px] w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 sm:min-h-0"
              >
                {Object.entries(CATEGORY_META).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label
                htmlFor="rule-kode"
                className="block text-xs font-semibold text-slate-700"
              >
                Kode Aturan
              </label>
              <input
                id="rule-kode"
                type="text"
                required
                placeholder={
                  RULE_CATEGORY_CONFIG[kategori]?.codePlaceholder || "mis. AT-001"
                }
                value={kodeAturan}
                onChange={(e) => setKodeAturan(e.target.value)}
                className="mt-1 min-h-[40px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase text-slate-900 sm:min-h-0"
              />
            </div>
          </div>

          <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-950">
            {RULE_CATEGORY_CONFIG[kategori]?.hint}
          </div>

          {/* 1. KOLOM GLOBAL (Semua Kategori) */}
          <div className="space-y-2.5 rounded-lg border border-bpjs-200 bg-bpjs-50/40 p-3">
            <div className="text-[11px] font-bold uppercase tracking-wide text-bpjs-800">
              Pengaturan Global &amp; Dasar Hukum
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="sm:col-span-2">
                <label
                  htmlFor="rule-ref"
                  className="block text-xs font-semibold text-slate-700"
                >
                  Referensi Regulasi / Dasar Hukum
                </label>
                <input
                  id="rule-ref"
                  type="text"
                  list="regulasi-presets"
                  placeholder="mis. PMK 26/2021 Bab II, PMK 3/2023, BA Kesepakatan"
                  value={referensiRegulasi}
                  onChange={(e) => setReferensiRegulasi(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                />
                <datalist id="regulasi-presets">
                  {REGULASI_PRESETS.map((rp) => (
                    <option key={rp} value={rp} />
                  ))}
                </datalist>
              </div>
              <div>
                <label
                  htmlFor="rule-tgl"
                  className="block text-xs font-semibold text-slate-700"
                >
                  Tanggal Berlaku (Effective Date)
                </label>
                <input
                  id="rule-tgl"
                  type="date"
                  value={tanggalBerlaku}
                  onChange={(e) => setTanggalBerlaku(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                />
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-slate-700">
                <input
                  type="checkbox"
                  checked={isActiveNew}
                  onChange={(e) => setIsActiveNew(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-bpjs-600"
                />
                <span>Status Aturan: {isActiveNew ? "Aktif" : "Nonaktif"}</span>
              </label>
              <div className="flex flex-wrap items-center gap-3">
                <div className="flex items-center gap-1.5">
                  <label htmlFor="rule-severity" className="text-xs font-semibold text-slate-700">
                    Keparahan:
                  </label>
                  <select
                    id="rule-severity"
                    value={tingkatKeparahan}
                    onChange={(e) => setTingkatKeparahan(e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900"
                  >
                    <option value="kritis">Kritis</option>
                    <option value="tinggi">Tinggi</option>
                    <option value="sedang">Sedang</option>
                    <option value="rendah">Rendah</option>
                  </select>
                </div>
                <div className="flex items-center gap-1.5">
                  <label htmlFor="rule-rawat" className="text-xs font-semibold text-slate-700">
                    Rawat:
                  </label>
                  <select
                    id="rule-rawat"
                    value={jenisRawat}
                    onChange={(e) => setJenisRawat(e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900"
                  >
                    <option value="">Semua (RI &amp; RJ)</option>
                    <option value="RI">Rawat Inap (RI)</option>
                    <option value="RJ">Rawat Jalan (RJ)</option>
                  </select>
                </div>
              </div>
            </div>
          </div>

          <div>
            <label
              htmlFor="rule-nama"
              className="block text-xs font-semibold text-slate-700"
            >
              Nama Aturan
            </label>
            <input
              id="rule-nama"
              type="text"
              required
              placeholder="Judul aturan validasi..."
              value={namaAturan}
              onChange={(e) => setNamaAturan(e.target.value)}
              className="mt-1 min-h-[40px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
            />
          </div>
          <div>
            <label
              htmlFor="rule-desc"
              className="block text-xs font-semibold text-slate-700"
            >
              Deskripsi Aturan
            </label>
            <textarea
              id="rule-desc"
              required
              rows={2}
              value={deskripsi}
              onChange={(e) => setDeskripsi(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900"
            />
          </div>

              {/* 2. KOLOM SPESIFIK PER KATEGORI */}
              {/* A. BA KESEPAKATAN */}
              {kategori === "ba-kesepakatan" && (
                <div className="space-y-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <div className="font-bold uppercase text-slate-700">
                    Parameter Khusus: BA Kesepakatan
                  </div>
                  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Minimal LOS (Hari)
                      </label>
                      <input
                        type="number"
                        min={0}
                        placeholder="mis. 2"
                        value={minLos}
                        onChange={(e) => setMinLos(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Maksimal LOS (Hari)
                      </label>
                      <input
                        type="number"
                        min={0}
                        placeholder="mis. 1 (ODC)"
                        value={maxLos}
                        onChange={(e) => setMaxLos(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Min Hari Intensif
                      </label>
                      <input
                        type="number"
                        min={1}
                        placeholder="ICU/NICU/PICU"
                        value={minIcuDays}
                        onChange={(e) => setMinIcuDays(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Ruang Intensif
                      </label>
                      <select
                        value={jenisRuangIntensif}
                        onChange={(e) => setJenisRuangIntensif(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="">Tidak Dibatasi</option>
                        <option value="ICU">ICU</option>
                        <option value="NICU">NICU</option>
                        <option value="PICU">PICU</option>
                      </select>
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Min Jam Ventilator
                      </label>
                      <input
                        type="number"
                        min={1}
                        placeholder="mis. 96"
                        value={minVentHours}
                        onChange={(e) => setMinVentHours(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Prefix ICD-10 Khusus
                      </label>
                      <input
                        type="text"
                        placeholder="mis. A41, J18"
                        value={icd10Prefix}
                        onChange={(e) => setIcd10Prefix(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 uppercase"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Kode ICD-9 Prosedur
                      </label>
                      <input
                        type="text"
                        placeholder="mis. 96.72, 39.95"
                        value={icd9Code}
                        onChange={(e) => setIcd9Code(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Filter Cara Pulang / Status Pulang
                      </label>
                      <select
                        value={caraPulang}
                        onChange={(e) => setCaraPulang(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="">Semua Cara Pulang</option>
                        <option value="NOT_MENINGGAL_DIRUJUK">
                          Kecuali Meninggal / Dirujuk (Aman UGD)
                        </option>
                        <option value="Atas Persetujuan Dokter">
                          Atas Persetujuan Dokter (Sembuh)
                        </option>
                        <option value="Atas Permintaan Sendiri">
                          Atas Permintaan Sendiri (APS)
                        </option>
                        <option value="Meninggal">Meninggal</option>
                        <option value="Dirujuk">Dirujuk</option>
                      </select>
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Kata Kunci Klinis
                      </label>
                      <input
                        type="text"
                        placeholder="mis. Sepsis, Malnutrisi"
                        value={keyword}
                        onChange={(e) => setKeyword(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                  </div>
                </div>
              )}

              {/* B. KAIDAH KODING */}
              {kategori === "kaidah-koding" && (
                <div className="space-y-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <div className="font-bold uppercase text-slate-700">
                    Parameter Khusus: Kaidah Koding (PMK 26/2021 &amp; ICD-10 Vol. 2)
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Prefix ICD-10 Utama
                      </label>
                      <input
                        type="text"
                        placeholder="mis. E11 atau P"
                        value={icd10Prefix}
                        onChange={(e) => setIcd10Prefix(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 uppercase"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Prefix ICD-10 Sekunder
                      </label>
                      <input
                        type="text"
                        placeholder="mis. N18"
                        value={icd10SekunderPrefix}
                        onChange={(e) => setIcd10SekunderPrefix(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 uppercase"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Kode ICD-9-CM
                      </label>
                      <input
                        type="text"
                        placeholder="mis. 39.95"
                        value={icd9Code}
                        onChange={(e) => setIcd9Code(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Operator / Kondisi Logika Kode
                      </label>
                      <select
                        value={logicOperator}
                        onChange={(e) => setLogicOperator(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="">Standar (Cocokkan Semua Syarat)</option>
                        <option value="wajib_bersama">
                          Wajib Ada Bersama (Use Additional / Dagger-Asterisk)
                        </option>
                        <option value="dilarang_bersamaan">
                          Dilarang Bersamaan (Excludes1)
                        </option>
                        <option value="wajib_digabung">
                          Wajib Digabung (Combination Code, mis. E11+N18 → E11.2)
                        </option>
                      </select>
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Indikator Top-Up / Special CMG
                      </label>
                      <select
                        value={specialCmg}
                        onChange={(e) => setSpecialCmg(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="">Tidak Ada</option>
                        <option value="SD">Special Drug (SD)</option>
                        <option value="SP">Special Procedure (SP)</option>
                        <option value="SR">Special Prosthesis (SR)</option>
                        <option value="SI">Special Investigation (SI)</option>
                      </select>
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Jenis Kelamin
                      </label>
                      <select
                        value={jenisKelamin}
                        onChange={(e) => setJenisKelamin(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="">L &amp; P</option>
                        <option value="L">Laki-laki</option>
                        <option value="P">Perempuan</option>
                      </select>
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Min Usia
                      </label>
                      <input
                        type="number"
                        min={0}
                        placeholder="0"
                        value={minAge}
                        onChange={(e) => setMinAge(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Max Usia
                      </label>
                      <input
                        type="number"
                        min={0}
                        placeholder="28"
                        value={maxAge}
                        onChange={(e) => setMaxAge(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Satuan
                      </label>
                      <select
                        value={ageUnit}
                        onChange={(e) => setAgeUnit(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="hari">Hari</option>
                        <option value="tahun">Tahun</option>
                      </select>
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Mode Age Edit
                      </label>
                      <select
                        value={ageMode}
                        onChange={(e) => setAgeMode(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="wajib_dalam_rentang">Flag di Luar</option>
                        <option value="target_dalam_rentang">Flag di Dalam</option>
                      </select>
                    </div>
                  </div>
                </div>
              )}

              {/* C. PURIFIKASI */}
              {kategori === "purifikasi" && (
                <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <div className="font-bold uppercase text-slate-700">
                    Parameter Khusus: Purifikasi Administratif
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Panjang Eksak No. SEP (Karakter)
                      </label>
                      <input
                        type="number"
                        min={10}
                        max={25}
                        value={exactSepLen}
                        onChange={(e) => setExactSepLen(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>
                    <div className="flex items-end pb-1">
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={validateSepPrefix}
                          onChange={(e) => setValidateSepPrefix(e.target.checked)}
                        />
                        <span>Validasi Struktur Prefix Kode RS pada SEP</span>
                      </label>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 pt-1">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkHakKelasMismatch}
                        onChange={(e) => setCheckHakKelasMismatch(e.target.checked)}
                      />
                      <span>Validasi Hak Kelas vs Kelas Rawat (PMK 3/2023)</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkBillingCompleteness}
                        onChange={(e) => setCheckBillingCompleteness(e.target.checked)}
                      />
                      <span>Validasi Kelengkapan Komponen Billing RS</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkNokartuNik}
                        onChange={(e) => setCheckNokartuNik(e.target.checked)}
                      />
                      <span>Validasi No. Kartu JKN (13 Digit) &amp; NIK (16 Digit)</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkMissingDpjp}
                        onChange={(e) => setCheckMissingDpjp(e.target.checked)}
                      />
                      <span>Tandai jika nama DPJP kosong</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkZeroTarif}
                        onChange={(e) => setCheckZeroTarif(e.target.checked)}
                      />
                      <span>Tandai jika Tarif INA-CBG / Tarif RS bernilai 0</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkTglSepMismatch}
                        onChange={(e) => setCheckTglSepMismatch(e.target.checked)}
                      />
                      <span>Validasi Tanggal SEP V-Claim vs Tgl Masuk E-Klaim</span>
                    </label>
                  </div>
                </div>
              )}

              {/* D. INDIKASI PENDING */}
              {kategori === "indikasi-pending" && (
                <div className="space-y-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <div className="font-bold uppercase text-slate-700">
                    Parameter Khusus: Indikasi Pending (PMK 24/2022 &amp; Perpres 82/2018)
                  </div>
                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={requireVclaim}
                        onChange={(e) => setRequireVclaim(e.target.checked)}
                      />
                      <span>Klaim E-Klaim belum ada di V-Claim</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={requirePdfComplete}
                        onChange={(e) => setRequirePdfComplete(e.target.checked)}
                      />
                      <span>PDF Rekam Medis belum lengkap / diunggah</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkDiagMismatch}
                        onChange={(e) => setCheckDiagMismatch(e.target.checked)}
                      />
                      <span>Diagnosa V-Claim berbeda dengan E-Klaim</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkDateMismatch}
                        onChange={(e) => setCheckDateMismatch(e.target.checked)}
                      />
                      <span>Tanggal Masuk / Pulang Berbeda (V-Claim vs E-Klaim)</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkDpjpSignature}
                        onChange={(e) => setCheckDpjpSignature(e.target.checked)}
                      />
                      <span>Belum Ada TTE / Pengesahan DPJP (PMK 24/2022)</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkKllKak}
                        onChange={(e) => setCheckKllKak(e.target.checked)}
                      />
                      <span>Deteksi Penjamin Ganda / Kasus Kecelakaan (KLL/KAK)</span>
                    </label>
                  </div>
                  <div className="border-t border-slate-200 pt-2">
                    <div className="mb-1.5 font-semibold text-slate-700">
                      Checklist Dokumen Rekam Medis Wajib Berdasarkan Layanan:
                    </div>
                    <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                      {RM_DOC_OPTIONS.map(([val, label]) => {
                        const checked = requiredRmDocs.includes(val);
                        return (
                          <label key={val} className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={(e) => {
                                setRequiredRmDocs((prev) =>
                                  e.target.checked
                                    ? [...prev, val]
                                    : prev.filter((x) => x !== val)
                                );
                              }}
                            />
                            <span>{label}</span>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                </div>
              )}

              {/* E. KUNJUNGAN BERULANG */}
              {kategori === "kunjungan-berulang" && (
                <div className="space-y-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <div className="font-bold uppercase text-slate-700">
                    Parameter Khusus: Kunjungan Berulang (Episode Pelayanan)
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Batas Jarak Hari Readmisi / Kontrol (≤ Hari)
                      </label>
                      <input
                        type="number"
                        min={1}
                        max={90}
                        value={readmissionDays}
                        onChange={(e) => setReadmissionDays(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Kriteria Kesamaan Diagnosis / Kode CMG
                      </label>
                      <select
                        value={diagMatchCriteria}
                        onChange={(e) => setDiagMatchCriteria(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      >
                        <option value="same_diag">Diagnosis Sama Persis</option>
                        <option value="same_chapter">Bab / Kelompok ICD-10 Sama</option>
                        <option value="all">Semua Diagnosis</option>
                      </select>
                    </div>
                  </div>
                  <label className="flex items-center gap-2 pt-1">
                    <input
                      type="checkbox"
                      checked={samePoliOnly}
                      onChange={(e) => setSamePoliOnly(e.target.checked)}
                    />
                    <span>
                      Khusus Rawat Jalan: Hanya Flag Bila Poliklinik / Spesialisasi Sama
                    </span>
                  </label>
                  <div className="border-t border-slate-200 pt-2">
                    <div className="mb-1.5 font-semibold text-slate-700">
                      Pengecualian Tindakan Terjadwal / Serial (Tidak Diflag):
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {SERIAL_EXCLUSION_PRESETS.map(([code, label]) => {
                        const checked = excludeSerialCodes.includes(code);
                        return (
                          <label
                            key={code}
                            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-1 ${
                              checked
                                ? "border-bpjs-400 bg-bpjs-50 text-bpjs-800 font-semibold"
                                : "border-slate-300 bg-white text-slate-600"
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={(e) => {
                                setExcludeSerialCodes((prev) =>
                                  e.target.checked
                                    ? [...prev, code]
                                    : prev.filter((x) => x !== code)
                                );
                              }}
                              className="sr-only"
                            />
                            <span>{checked ? "✓ " : ""}{label}</span>
                          </label>
                        );
                      })}
                    </div>
                    <input
                      type="text"
                      placeholder="Kode pengecualian tambahan (pisahkan koma, mis. Z51.1)"
                      value={customExcludeCodes}
                      onChange={(e) => setCustomExcludeCodes(e.target.value)}
                      className="mt-2 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                    />
                  </div>
                </div>
              )}

              {/* F. UNDERKLAIM */}
              {kategori === "underklaim" && (
                <div className="space-y-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <div className="font-bold uppercase text-slate-700">
                    Parameter Khusus: Deteksi Underklaim (PMK 26/2021 &amp; PMK 3/2023)
                  </div>
                  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Rasio Min RS / CBG
                      </label>
                      <input
                        type="number"
                        step="0.05"
                        min={1}
                        value={minTarifRatio}
                        onChange={(e) => setMinTarifRatio(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Min Tarif RS (Rp)
                      </label>
                      <input
                        type="number"
                        placeholder="mis. 5000000"
                        value={minTarifRs}
                        onChange={(e) => setMinTarifRs(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Minimal LOS (Hari)
                      </label>
                      <input
                        type="number"
                        min={1}
                        placeholder="mis. 5"
                        value={minLos}
                        onChange={(e) => setMinLos(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Target Severity
                      </label>
                      <select
                        value={severityLevel}
                        onChange={(e) => setSeverityLevel(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="">Semua Level</option>
                        <option value="I">Level I</option>
                        <option value="II">Level II</option>
                        <option value="III">Level III</option>
                      </select>
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Filter Kelas Rawat
                      </label>
                      <select
                        value={kelasRawatFilter}
                        onChange={(e) => setKelasRawatFilter(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
                      >
                        <option value="">Semua Kelas</option>
                        <option value="1">Kelas 1</option>
                        <option value="2">Kelas 2</option>
                        <option value="3">Kelas 3</option>
                      </select>
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700">
                        Prefix ICD-10 (Opsional)
                      </label>
                      <input
                        type="text"
                        placeholder="mis. I50"
                        value={icd10Prefix}
                        onChange={(e) => setIcd10Prefix(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 uppercase"
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 pt-1">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={requireEmptySecondary}
                        onChange={(e) => setRequireEmptySecondary(e.target.checked)}
                      />
                      <span>Indikator Diagnosis Sekunder Kosong (ICD-10 Sekunder = 0)</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkMissingSpecialCmg}
                        onChange={(e) => setCheckMissingSpecialCmg(e.target.checked)}
                      />
                      <span>Cek Potensi Top-Up / Special CMG Belum Terinput</span>
                    </label>
                  </div>
                </div>
              )}

              <div>
                <label
                  htmlFor="rule-saran"
                  className="block text-xs font-semibold text-slate-700"
                >
                  Saran Perbaikan
                </label>
                <input
                  id="rule-saran"
                  type="text"
                  placeholder="Langkah perbaikan yang disarankan..."
                  value={saranPerbaikan}
                  onChange={(e) => setSaranPerbaikan(e.target.value)}
                  className="mt-1 min-h-[40px] w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:min-h-0"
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
                  {createMutation.isPending ? "Menyimpan..." : "Simpan Aturan"}
                </button>
              </div>
            </form>
      </AccessibleOverlay>
    </div>
  );
}
