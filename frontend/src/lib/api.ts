export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("bpjs_audit_token");
}

export function setStoredToken(token: string | null) {
  if (typeof window === "undefined") return;
  if (token) {
    localStorage.setItem("bpjs_audit_token", token);
  } else {
    localStorage.removeItem("bpjs_audit_token");
  }
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let message = `Terjadi kesalahan (${res.status})`;
    try {
      const err = await res.json();
      message = err.detail || err.message || message;
    } catch {
      // ignore json parse error
    }
    if (res.status === 401 && typeof window !== "undefined") {
      setStoredToken(null);
    }
    throw new Error(message);
  }

  return res.json() as Promise<T>;
}

export function formatRupiah(val: number | null | undefined): string {
  const num = Number(val || 0);
  return new Intl.NumberFormat("id-ID", {
    style: "currency",
    currency: "IDR",
    maximumFractionDigits: 0,
  }).format(num);
}

export const CATEGORY_META: Record<
  string,
  { label: string; shortDesc: string; badgeClass: string }
> = {
  "kaidah-koding": {
    label: "Kaidah Koding",
    shortDesc: "Kesesuaian kode diagnosis (ICD-10) dan prosedur (ICD-9-CM)",
    badgeClass: "bg-indigo-50 text-indigo-700 border-indigo-200",
  },
  "ba-kesepakatan": {
    label: "BA Kesepakatan",
    shortDesc: "Kepatuhan klaim terhadap Berita Acara Kesepakatan yang berlaku",
    badgeClass: "bg-amber-50 text-amber-800 border-amber-200",
  },
  purifikasi: {
    label: "Purifikasi",
    shortDesc: "Pembersihan data tidak valid, nomor SEP ganda, perbedaan tanggal SEP, atau status pulang tidak sesuai",
    badgeClass: "bg-rose-50 text-rose-700 border-rose-200",
  },
  "indikasi-pending": {
    label: "Indikasi Pending",
    shortDesc: "Deteksi potensi pending oleh verifikator BPJS Kesehatan",
    badgeClass: "bg-orange-50 text-orange-800 border-orange-200",
  },
  "kunjungan-berulang": {
    label: "Kunjungan Berulang",
    shortDesc: "Deteksi readmisi rawat inap atau kunjungan ulang berdekatan",
    badgeClass: "bg-sky-50 text-sky-700 border-sky-200",
  },
  underklaim: {
    label: "Underklaim",
    shortDesc: "Potensi klaim ditagihkan lebih rendah dari tarif seharusnya",
    badgeClass: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
};
