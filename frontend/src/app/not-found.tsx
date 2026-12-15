"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function NotFound() {
  const router = useRouter();

  useEffect(() => {
    router.replace("/");
  }, [router]);

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-8 text-center shadow-sm">
      <h1 className="text-lg font-bold text-slate-900">Halaman Tidak Ditemukan</h1>
      <p className="mt-1 text-sm text-slate-600">
        Mengalihkan ke Ringkasan Validasi...
      </p>
    </div>
  );
}
