"use client";

import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { Calendar, ChevronLeft, ChevronRight, X } from "lucide-react";

interface DateRangePickerProps {
  startDate: string;
  endDate: string;
  onChange: (start: string, end: string) => void;
  placeholder?: string;
  triggerId?: string;
}

const MONTH_NAMES = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "Mei",
  "Jun",
  "Jul",
  "Agu",
  "Sep",
  "Okt",
  "Nov",
  "Des",
];
const WEEKDAYS = ["Min", "Sen", "Sel", "Rab", "Kam", "Jum", "Sab"];

function pad2(n: number) {
  return n < 10 ? `0${n}` : `${n}`;
}

function toIsoDate(year: number, month0: number, day: number) {
  return `${year}-${pad2(month0 + 1)}-${pad2(day)}`;
}

function parseIsoDate(s: string): Date | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return null;
  const [y, m, d] = s.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  if (dt.getFullYear() !== y || dt.getMonth() !== m - 1 || dt.getDate() !== d) {
    return null;
  }
  return dt;
}

function buildMonthGrid(year: number, month0: number) {
  const firstOfMonth = new Date(year, month0, 1);
  const startDow = firstOfMonth.getDay();
  const daysInMonth = new Date(year, month0 + 1, 0).getDate();
  const prevMonthDays = new Date(year, month0, 0).getDate();

  const cells: Array<{ iso: string; day: number; inMonth: boolean }> = [];

  for (let i = startDow - 1; i >= 0; i--) {
    const d = prevMonthDays - i;
    const pm = month0 === 0 ? 11 : month0 - 1;
    const py = month0 === 0 ? year - 1 : year;
    cells.push({ iso: toIsoDate(py, pm, d), day: d, inMonth: false });
  }

  for (let d = 1; d <= daysInMonth; d++) {
    cells.push({ iso: toIsoDate(year, month0, d), day: d, inMonth: true });
  }

  let nextDay = 1;
  while (cells.length < 42) {
    const nm = month0 === 11 ? 0 : month0 + 1;
    const ny = month0 === 11 ? year + 1 : year;
    cells.push({ iso: toIsoDate(ny, nm, nextDay), day: nextDay, inMonth: false });
    nextDay++;
  }

  return cells;
}

export function DateRangePicker({
  startDate,
  endDate,
  onChange,
  placeholder = "Pilih rentang tanggal",
  triggerId,
}: DateRangePickerProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const generatedId = useId();
  const startInputId = `${generatedId}-start`;
  const endInputId = `${generatedId}-end`;
  const [open, setOpen] = useState(false);

  const initialAnchor = useMemo(() => {
    const parsed = parseIsoDate(startDate) || new Date();
    return { year: parsed.getFullYear(), month0: parsed.getMonth() };
  }, [startDate]);

  const [viewYear, setViewYear] = useState(initialAnchor.year);
  const [viewMonth0, setViewMonth0] = useState(initialAnchor.month0);
  const [draftStart, setDraftStart] = useState(startDate);
  const [draftEnd, setDraftEnd] = useState(endDate);
  const [pickingEnd, setPickingEnd] = useState(false);
  const [hoverIso, setHoverIso] = useState("");

  useEffect(() => {
    setDraftStart(startDate);
    setDraftEnd(endDate);
  }, [startDate, endDate]);

  useEffect(() => {
    if (!open) return;
    function handleOutside(e: MouseEvent) {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setOpen(false);
      }
    }
    function handleEscape(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
      }
    }
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open]);

  function openPopover() {
    const parsed = parseIsoDate(startDate);
    if (parsed) {
      setViewYear(parsed.getFullYear());
      setViewMonth0(parsed.getMonth());
    }
    setDraftStart(startDate);
    setDraftEnd(endDate);
    setPickingEnd(false);
    setHoverIso("");
    setOpen((prev) => !prev);
  }

  function prevMonth() {
    if (viewMonth0 === 0) {
      setViewYear((y) => y - 1);
      setViewMonth0(11);
    } else {
      setViewMonth0((m) => m - 1);
    }
  }

  function nextMonth() {
    if (viewMonth0 === 11) {
      setViewYear((y) => y + 1);
      setViewMonth0(0);
    } else {
      setViewMonth0((m) => m + 1);
    }
  }

  const monthCells = useMemo(
    () => buildMonthGrid(viewYear, viewMonth0),
    [viewYear, viewMonth0]
  );

  function handleDayClick(iso: string) {
    if (!pickingEnd || !draftStart) {
      setDraftStart(iso);
      setDraftEnd("");
      setPickingEnd(true);
    } else {
      if (iso < draftStart) {
        setDraftEnd(draftStart);
        setDraftStart(iso);
      } else {
        setDraftEnd(iso);
      }
      setPickingEnd(false);
      setHoverIso("");
    }
  }

  function handleApply() {
    const s = parseIsoDate(draftStart) ? draftStart : "";
    const e = parseIsoDate(draftEnd) ? draftEnd : s;
    if (s && e && e < s) {
      onChange(e, s);
    } else {
      onChange(s, e);
    }
    setOpen(false);
    triggerRef.current?.focus();
  }

  function handleCancel() {
    setDraftStart(startDate);
    setDraftEnd(endDate);
    setPickingEnd(false);
    setHoverIso("");
    setOpen(false);
    triggerRef.current?.focus();
  }

  const previewEnd =
    pickingEnd && hoverIso ? hoverIso : draftEnd || draftStart;
  const rangeMin =
    draftStart && previewEnd
      ? draftStart <= previewEnd
        ? draftStart
        : previewEnd
      : draftStart;
  const rangeMax =
    draftStart && previewEnd
      ? draftStart <= previewEnd
        ? previewEnd
        : draftStart
      : draftEnd;

  const labelText =
    startDate && endDate
      ? `${startDate} s/d ${endDate}`
      : startDate
      ? `${startDate} s/d ${startDate}`
      : placeholder;

  return (
    <div ref={containerRef} className="relative min-w-0 max-w-full">
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-1.5">
        <button
          ref={triggerRef}
          id={triggerId}
          type="button"
          aria-expanded={open}
          aria-haspopup="dialog"
          onClick={openPopover}
          className="inline-flex min-h-[44px] max-w-full items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 hover:border-slate-400 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600 sm:min-h-[36px] sm:py-1.5"
        >
          <Calendar className="h-4 w-4 shrink-0 text-slate-600" aria-hidden="true" />
          <span className={`truncate ${startDate ? "font-medium tabular-nums text-slate-900" : "text-slate-600"}`}>
            {labelText}
          </span>
        </button>
        {(startDate || endDate) && (
          <button
            type="button"
            onClick={() => onChange("", "")}
            aria-label="Hapus rentang periode"
            title="Hapus rentang periode"
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg border border-slate-300 p-2 text-slate-600 hover:bg-slate-100 hover:text-slate-900 sm:min-h-[38px] sm:min-w-[38px]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
      </div>

      {open && (
        <>
          <div
            className="fixed inset-0 z-30 bg-slate-900/25 sm:hidden"
            onClick={() => setOpen(false)}
            aria-hidden="true"
          />
          <div
            role="dialog"
            aria-label="Pilih rentang tanggal"
            className="fixed inset-x-3 top-1/2 z-40 mx-auto max-h-[85dvh] w-[min(320px,calc(100vw-1.5rem))] -translate-y-1/2 overflow-y-auto rounded-xl border border-slate-200 bg-white p-3.5 shadow-xl sm:absolute sm:inset-x-auto sm:left-auto sm:right-0 sm:top-auto sm:mt-2 sm:max-h-none sm:w-[320px] sm:translate-y-0 sm:overflow-visible"
          >
          <div className="mb-3 space-y-2 border-b border-slate-200 pb-3">
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor={startInputId} className="sr-only">
                  Tanggal awal (YYYY-MM-DD)
                </label>
                <div className="relative">
                  <Calendar className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-600" aria-hidden="true" />
                  <input
                    id={startInputId}
                    type="text"
                    value={draftStart}
                    placeholder="YYYY-MM-DD"
                    onChange={(e) => {
                      const val = e.target.value;
                      setDraftStart(val);
                      const p = parseIsoDate(val);
                      if (p) {
                        setViewYear(p.getFullYear());
                        setViewMonth0(p.getMonth());
                      }
                    }}
                    className="w-full rounded-md border border-bpjs-600 py-1.5 pl-8 pr-2 font-mono text-xs font-medium text-slate-900 focus-visible:ring-2 focus-visible:ring-bpjs-600"
                  />
                </div>
              </div>
              <div>
                <label htmlFor={endInputId} className="sr-only">
                  Tanggal akhir (YYYY-MM-DD)
                </label>
                <div className="relative">
                  <Calendar className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-600" aria-hidden="true" />
                  <input
                    id={endInputId}
                    type="text"
                    value={draftEnd}
                    placeholder="YYYY-MM-DD"
                    onChange={(e) => setDraftEnd(e.target.value)}
                    className="w-full rounded-md border border-slate-300 py-1.5 pl-8 pr-2 font-mono text-xs font-medium text-slate-900 focus-visible:border-bpjs-600 focus-visible:ring-2 focus-visible:ring-bpjs-600"
                  />
                </div>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={handleCancel}
                className="min-h-[40px] rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:min-h-0"
              >
                Batal
              </button>
              <button
                type="button"
                onClick={handleApply}
                className="min-h-[40px] rounded-md bg-bpjs-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-bpjs-700 sm:min-h-0"
              >
                Terapkan
              </button>
            </div>
          </div>

          <div className="w-full">
            <div className="mb-2 flex items-center justify-between px-1">
              <button
                type="button"
                onClick={prevMonth}
                className="inline-flex min-h-[36px] min-w-[36px] items-center justify-center rounded p-1 text-slate-700 hover:bg-slate-100"
                aria-label="Bulan sebelumnya"
              >
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              </button>
              <span className="text-xs font-bold text-slate-900">
                {MONTH_NAMES[viewMonth0]} {yearLabel(viewYear)}
              </span>
              <button
                type="button"
                onClick={nextMonth}
                className="inline-flex min-h-[36px] min-w-[36px] items-center justify-center rounded p-1 text-slate-700 hover:bg-slate-100"
                aria-label="Bulan berikutnya"
              >
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="grid grid-cols-7 text-center text-[11px] font-bold text-slate-700">
              {WEEKDAYS.map((w) => (
                <div key={w} className="py-1">
                  {w}
                </div>
              ))}
            </div>

            <div className="grid grid-cols-7 text-center text-xs">
              {monthCells.map((c) => {
                const isStart = c.inMonth && rangeMin && c.iso === rangeMin;
                const isEnd = c.inMonth && rangeMax && c.iso === rangeMax;
                const inRange =
                  c.inMonth &&
                  rangeMin &&
                  rangeMax &&
                  c.iso > rangeMin &&
                  c.iso < rangeMax;

                return (
                  <button
                    key={`${viewYear}-${viewMonth0}-${c.iso}`}
                    type="button"
                    aria-label={c.iso}
                    aria-pressed={Boolean(isStart || isEnd)}
                    onClick={() => handleDayClick(c.iso)}
                    onMouseEnter={() => pickingEnd && setHoverIso(c.iso)}
                    className={`h-10 w-full text-xs tabular-nums transition-colors sm:h-8 ${
                      isStart || isEnd
                        ? "rounded bg-bpjs-600 font-semibold text-white"
                        : inRange
                        ? "bg-bpjs-50 text-bpjs-900 hover:bg-bpjs-100"
                        : c.inMonth
                        ? "rounded text-slate-800 hover:bg-slate-100"
                        : "rounded text-slate-500 hover:bg-slate-50"
                    }`}
                  >
                    {c.day}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
        </>
      )}
    </div>
  );
}

function yearLabel(year: number) {
  return String(year);
}
