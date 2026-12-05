"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Calendar, ChevronLeft, ChevronRight, X } from "lucide-react";

interface DateRangePickerProps {
  startDate: string;
  endDate: string;
  onChange: (start: string, end: string) => void;
  placeholder?: string;
}

const MONTH_NAMES = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];
const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];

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
  const startDow = firstOfMonth.getDay(); // 0 = Sun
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
}: DateRangePickerProps) {
  const containerRef = useRef<HTMLDivElement>(null);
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
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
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

  const rightYear = viewMonth0 === 11 ? viewYear + 1 : viewYear;
  const rightMonth0 = viewMonth0 === 11 ? 0 : viewMonth0 + 1;

  const leftCells = useMemo(
    () => buildMonthGrid(viewYear, viewMonth0),
    [viewYear, viewMonth0]
  );
  const rightCells = useMemo(
    () => buildMonthGrid(rightYear, rightMonth0),
    [rightYear, rightMonth0]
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
  }

  function handleCancel() {
    setDraftStart(startDate);
    setDraftEnd(endDate);
    setPickingEnd(false);
    setHoverIso("");
    setOpen(false);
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

  function renderMonth(
    year: number,
    month0: number,
    cells: Array<{ iso: string; day: number; inMonth: boolean }>,
    showPrev: boolean,
    showNext: boolean
  ) {
    return (
      <div className="w-[248px]">
        <div className="mb-2 flex items-center justify-between px-1">
          {showPrev ? (
            <button
              type="button"
              onClick={prevMonth}
              className="rounded p-1 text-slate-600 hover:bg-slate-100"
              aria-label="Bulan sebelumnya"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
          ) : (
            <span className="w-6" />
          )}
          <span className="text-xs font-bold text-slate-800">
            {MONTH_NAMES[month0]} {year}
          </span>
          {showNext ? (
            <button
              type="button"
              onClick={nextMonth}
              className="rounded p-1 text-slate-600 hover:bg-slate-100"
              aria-label="Bulan berikutnya"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          ) : (
            <span className="w-6" />
          )}
        </div>

        <div className="grid grid-cols-7 text-center text-[11px] font-bold text-slate-700">
          {WEEKDAYS.map((w) => (
            <div key={w} className="py-1">
              {w}
            </div>
          ))}
        </div>

        <div className="grid grid-cols-7 text-center text-xs">
          {cells.map((c) => {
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
                key={`${year}-${month0}-${c.iso}`}
                type="button"
                onClick={() => handleDayClick(c.iso)}
                onMouseEnter={() => pickingEnd && setHoverIso(c.iso)}
                className={`h-8 w-full text-xs transition-colors ${
                  isStart || isEnd
                    ? "rounded bg-blue-600 font-semibold text-white"
                    : inRange
                    ? "bg-blue-50 text-slate-800 hover:bg-blue-100"
                    : c.inMonth
                    ? "rounded text-slate-800 hover:bg-slate-100"
                    : "rounded text-slate-400 hover:bg-slate-50"
                }`}
              >
                {c.day}
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  const labelText =
    startDate && endDate
      ? `${startDate} s/d ${endDate}`
      : startDate
      ? `${startDate} s/d ${startDate}`
      : placeholder;

  return (
    <div ref={containerRef} className="relative">
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={openPopover}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 hover:border-slate-400 focus:border-bpjs-500 focus:outline-none"
        >
          <Calendar className="h-4 w-4 text-slate-500" />
          <span className={startDate ? "font-medium text-slate-900" : "text-slate-400"}>
            {labelText}
          </span>
        </button>
        {(startDate || endDate) && (
          <button
            type="button"
            onClick={() => onChange("", "")}
            title="Hapus rentang periode"
            className="rounded-lg border border-slate-200 p-2 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      {open && (
        <div className="absolute right-0 z-40 mt-2 w-[548px] max-w-[95vw] rounded-xl border border-slate-200 bg-white p-3.5 shadow-xl">
          {/* Header date inputs + Apply / Cancel matching reference screenshot */}
          <div className="mb-3 flex flex-wrap items-center gap-2 border-b border-slate-100 pb-3">
            <div className="relative flex-1 min-w-[140px]">
              <Calendar className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
              <input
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
                className="w-full rounded-md border border-blue-500 py-1.5 pl-8 pr-2 text-xs font-medium text-slate-800 focus:outline-none"
              />
            </div>
            <div className="relative flex-1 min-w-[140px]">
              <Calendar className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
              <input
                type="text"
                value={draftEnd}
                placeholder="YYYY-MM-DD"
                onChange={(e) => setDraftEnd(e.target.value)}
                className="w-full rounded-md border border-slate-300 py-1.5 pl-8 pr-2 text-xs font-medium text-slate-800 focus:border-blue-500 focus:outline-none"
              />
            </div>
            <button
              type="button"
              onClick={handleApply}
              className="rounded-md bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
            >
              Apply
            </button>
            <button
              type="button"
              onClick={handleCancel}
              className="rounded-md border border-slate-200 bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-200"
            >
              Cancel
            </button>
          </div>

          {/* Dual Month Calendar Grid */}
          <div className="flex flex-col gap-4 sm:flex-row sm:justify-between">
            {renderMonth(viewYear, viewMonth0, leftCells, true, false)}
            {renderMonth(rightYear, rightMonth0, rightCells, false, true)}
          </div>
        </div>
      )}
    </div>
  );
}
