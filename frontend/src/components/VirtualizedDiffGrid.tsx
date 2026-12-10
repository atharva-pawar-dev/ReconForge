import React, { useCallback, useEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Check, EqualNot, Filter, Loader2, Search, Slash } from "lucide-react";
import { apiClient } from "../api/client";
import type { DiffQueryResponse, DiffRowItem } from "../api/types";
import { StatusBadge } from "./StatusBadge";

interface VirtualizedDiffGridProps {
  runId: string;
  pairIndex: number;
  columnMismatches: Record<string, number>;
}

const STATUS_OPTIONS = [
  { value: "", label: "All Discrepancy Statuses" },
  { value: "VALUE_MISMATCH", label: "VALUE_MISMATCH" },
  { value: "ONLY_IN_SRC", label: "ONLY_IN_SRC (Missing in Target)" },
  { value: "ONLY_IN_TGT", label: "ONLY_IN_TGT (Missing in Source)" },
  { value: "DUPLICATE_IN_SOURCE_A", label: "DUPLICATE_IN_SOURCE_A" },
  { value: "DUPLICATE_IN_TARGET_B", label: "DUPLICATE_IN_TARGET_B" },
  { value: "INVALID_KEY_IN_SOURCE_A", label: "INVALID_KEY_IN_SOURCE_A" },
  { value: "INVALID_KEY_IN_TARGET_B", label: "INVALID_KEY_IN_TARGET_B" },
];

export const VirtualizedDiffGrid: React.FC<VirtualizedDiffGridProps> = ({
  runId,
  pairIndex,
  columnMismatches,
}) => {
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [columnFilter, setColumnFilter] = useState<string>("");
  const [pkInput, setPkInput] = useState<string>("");
  const [pkSearch, setPkSearch] = useState<string>("");
  const [failingColsOnly, setFailingColsOnly] = useState<boolean>(false);

  const [rows, setRows] = useState<DiffRowItem[]>([]);
  const [keys, setKeys] = useState<string[]>([]);
  const [columns, setColumns] = useState<string[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [nextCursor, setNextCursor] = useState<number | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [loadingMore, setLoadingMore] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const parentRef = useRef<HTMLDivElement | null>(null);

  // Reset filters when switching feed
  useEffect(() => {
    setStatusFilter("");
    setColumnFilter("");
    setPkInput("");
    setPkSearch("");
  }, [runId, pairIndex]);

  const fetchPage = useCallback(
    async (cursor: number, append: boolean) => {
      if (append) {
        setLoadingMore(true);
      } else {
        setLoading(true);
      }
      setError(null);
      try {
        const res: DiffQueryResponse = await apiClient.queryPairDiffs(runId, pairIndex, {
          cursor,
          limit: 100,
          status: statusFilter || undefined,
          column: columnFilter || undefined,
          pk_search: pkSearch || undefined,
          failing_columns_only: failingColsOnly,
        });
        setKeys(res.keys);
        setColumns(res.columns);
        setTotal(res.total);
        setNextCursor(res.next_cursor);
        setRows((prev) => (append ? [...prev, ...res.rows] : res.rows));
      } catch (err: any) {
        setError(err?.message ?? "Failed to query persistent diff database.");
      } finally {
        setLoading(false);
        setLoadingMore(false);
      }
    },
    [runId, pairIndex, statusFilter, columnFilter, pkSearch, failingColsOnly]
  );

  useEffect(() => {
    void fetchPage(0, false);
  }, [fetchPage]);

  const rowVirtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 58,
    overscan: 10,
  });

  const handleScroll = (e: React.UIEvent<HTMLDivElement>) => {
    if (!nextCursor || loadingMore || loading) return;
    const el = e.currentTarget;
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 220) {
      void fetchPage(nextCursor, true);
    }
  };

  const mismatchColsList = Object.entries(columnMismatches).sort((a, b) => b[1] - a[1]);

  return (
    <div className="space-y-3" data-testid="virtualized-diff-explorer">
      {/* Server-Side Filter Toolbar */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300">
          <Filter className="h-3.5 w-3.5" />
          Filters
        </div>

        <select
          aria-label="Filter by discrepancy status"
          data-testid="diff-status-filter"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
        >
          {STATUS_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by mismatching column"
          data-testid="diff-column-filter"
          value={columnFilter}
          onChange={(e) => setColumnFilter(e.target.value)}
          className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
        >
          <option value="">All Compared Columns ({columns.length})</option>
          {mismatchColsList.map(([col, cnt]) => (
            <option key={col} value={col}>
              {col} ({cnt.toLocaleString()} mismatches)
            </option>
          ))}
        </select>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            setPkSearch(pkInput.trim());
          }}
          className="flex items-center gap-1"
        >
          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-2 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              aria-label="Search primary key"
              data-testid="diff-pk-search"
              placeholder="Search PK value..."
              value={pkInput}
              onChange={(e) => setPkInput(e.target.value)}
              className="w-44 rounded border border-slate-300 bg-slate-50 py-1.5 pl-7 pr-2 text-xs font-mono text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </div>
          <button
            type="submit"
            data-testid="diff-pk-submit"
            className="rounded border border-slate-300 bg-slate-100 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700"
          >
            Apply
          </button>
          {(statusFilter || columnFilter || pkSearch || failingColsOnly) && (
            <button
              type="button"
              onClick={() => {
                setStatusFilter("");
                setColumnFilter("");
                setPkInput("");
                setPkSearch("");
                setFailingColsOnly(false);
              }}
              className="px-2 py-1.5 text-xs text-sky-600 hover:underline dark:text-sky-400"
            >
              Reset
            </button>
          )}
        </form>

        <label className="ml-auto inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 dark:text-slate-300 cursor-pointer">
          <input
            type="checkbox"
            data-testid="failing-cols-only-toggle"
            checked={failingColsOnly}
            onChange={(e) => setFailingColsOnly(e.target.checked)}
            className="rounded border-slate-300 text-sky-600"
          />
          Show failing columns only
        </label>
      </div>

      {/* Pagination & Count Summary Strip */}
      <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-400">
        <span className="tabular-nums">
          Loaded <strong>{rows.length.toLocaleString()}</strong> of{" "}
          <strong data-testid="diff-total-count">{total.toLocaleString()}</strong> matching discrepancy record(s)
          {" "}(server-side DuckDB cursor pagination)
        </span>
        {nextCursor !== null && (
          <button
            type="button"
            disabled={loadingMore}
            onClick={() => void fetchPage(nextCursor, true)}
            className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800"
          >
            {loadingMore ? "Loading next batch..." : "Load More (+100)"}
          </button>
        )}
      </div>

      {error && (
        <div className="rounded border border-rose-300 bg-rose-50 p-3 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Virtualized Discrepancy Container */}
      <div className="rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        {loading ? (
          <div className="flex items-center justify-center gap-2 p-12 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin" />
            Querying persistent DuckDB diff store...
          </div>
        ) : rows.length === 0 ? (
          <div className="p-10 text-center text-xs text-slate-500">
            Zero discrepancies match the current filter criteria.
          </div>
        ) : (
          <div
            ref={parentRef}
            onScroll={handleScroll}
            className="h-[480px] overflow-auto"
            data-testid="diff-virtual-viewport"
          >
            {/* Sticky Header */}
            <div className="sticky top-0 z-10 grid grid-cols-12 border-b border-slate-200 bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-700 dark:border-slate-800 dark:bg-slate-800/95 dark:text-slate-200">
              <div className="col-span-1">#</div>
              <div className="col-span-2">Primary Key ({keys.join(", ")})</div>
              <div className="col-span-2">Status</div>
              <div className="col-span-7">Column Comparison (Source &rarr; Target)</div>
            </div>

            <div
              style={{
                height: `${rowVirtualizer.getTotalSize()}px`,
                width: "100%",
                position: "relative",
              }}
            >
              {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                const item = rows[virtualRow.index];
                const isPaired = item.status === "VALUE_MISMATCH" || item.status === "MATCH";
                const diffSet = new Set(item.diff_cols);
                const cellEntries = Object.entries(item.values);

                return (
                  <div
                    key={item.diff_id}
                    data-index={virtualRow.index}
                    ref={rowVirtualizer.measureElement}
                    style={{
                      position: "absolute",
                      top: 0,
                      left: 0,
                      width: "100%",
                      transform: `translateY(${virtualRow.start}px)`,
                    }}
                    className="grid grid-cols-12 items-start border-b border-slate-100 px-3 py-2 text-xs hover:bg-slate-50/70 dark:border-slate-800/80 dark:hover:bg-slate-800/30"
                  >
                    <div className="col-span-1 font-mono text-slate-400 tabular-nums">
                      {item.diff_id}
                    </div>
                    <div className="col-span-2 pr-2 font-mono font-semibold text-slate-900 dark:text-slate-100 break-all">
                      {item.pk_text}
                    </div>
                    <div className="col-span-2 pr-2">
                      <StatusBadge status={item.status} />
                    </div>
                    <div className="col-span-7 flex flex-wrap gap-1.5">
                      {cellEntries.map(([col, pairVal]) => {
                        const isColMismatch = isPaired && diffSet.has(col);
                        const isColMatch = isPaired && !diffSet.has(col);

                        if (!isPaired) {
                          // Orphan / duplicate / invalid-key neutral slate formatting (never green!)
                          const presentVal =
                            item.status.includes("TGT") ? pairVal.target : pairVal.source;
                          return (
                            <div
                              key={col}
                              className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-slate-100 px-2 py-1 font-mono text-[11px] text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                            >
                              <Slash className="h-3 w-3 text-slate-400" aria-label="Unpaired" />
                              <span className="font-semibold">{col}:</span>
                              <span>{presentVal ?? "NULL"}</span>
                              <span className="text-[10px] uppercase text-slate-500">(ORPHAN)</span>
                            </div>
                          );
                        }

                        if (isColMismatch) {
                          return (
                            <div
                              key={col}
                              className="inline-flex items-center gap-1.5 rounded border border-rose-300 bg-rose-50 px-2 py-1 font-mono text-[11px] text-rose-900 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
                            >
                              <EqualNot className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400 shrink-0" aria-label="Mismatch" />
                              <span className="font-semibold">{col}:</span>
                              <span className="line-through opacity-80">{pairVal.source ?? "NULL"}</span>
                              <span>&rarr;</span>
                              <span className="font-bold">{pairVal.target ?? "NULL"}</span>
                              <span className="text-[10px] font-sans font-semibold uppercase text-rose-700 dark:text-rose-300">
                                [MISMATCH]
                              </span>
                            </div>
                          );
                        }

                        if (isColMatch) {
                          return (
                            <div
                              key={col}
                              className="inline-flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50/70 px-2 py-1 font-mono text-[11px] text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300"
                            >
                              <Check className="h-3 w-3 text-emerald-600 shrink-0" aria-label="Match" />
                              <span className="font-medium">{col}:</span>
                              <span>{pairVal.source ?? "NULL"}</span>
                            </div>
                          );
                        }
                        return null;
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
