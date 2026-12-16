import React, { useCallback, useEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Check, EqualNot, Filter, Loader2, Search, Slash } from "lucide-react";
import { apiClient } from "../api/client";
import type { DiffQueryResponse, DiffRowItem } from "../api/types";
import { GlidingSegmented } from "./GlidingSegmented";
import { StatusBadge } from "./StatusBadge";

interface VirtualizedDiffGridProps {
  runId: string;
  pairIndex: number;
  columnMismatches: Record<string, number>;
  requestedStatus?: string;
  requestedColumn?: string;
  filterToken?: number;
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

type QuickSeverity = "all" | "VALUE_MISMATCH" | "ONLY_IN_SRC" | "ONLY_IN_TGT";

export const VirtualizedDiffGrid: React.FC<VirtualizedDiffGridProps> = ({
  runId,
  pairIndex,
  columnMismatches,
  requestedStatus,
  requestedColumn,
  filterToken,
}) => {
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [columnFilter, setColumnFilter] = useState<string>("");
  const [pkInput, setPkInput] = useState<string>("");
  const [pkSearch, setPkSearch] = useState<string>("");
  const [failingColsOnly, setFailingColsOnly] = useState<boolean>(false);

  const [rows, setRows] = useState<DiffRowItem[]>([]);
  const [keys, setKeys] = useState<string[]>([]);
  const [columns, setColumns] = useState<string[]>([]);
  const [statusCounts, setStatusCounts] = useState<Record<string, number>>({});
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

  // Apply external filter requests from diagnostic cards cleanly
  useEffect(() => {
    if (!filterToken) return;
    if (requestedStatus !== undefined) setStatusFilter(requestedStatus);
    if (requestedColumn !== undefined) setColumnFilter(requestedColumn);
  }, [filterToken, requestedStatus, requestedColumn]);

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
        setStatusCounts(res.status_counts ?? {});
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
  const quickMode: QuickSeverity =
    statusFilter === "VALUE_MISMATCH" || statusFilter === "ONLY_IN_SRC" || statusFilter === "ONLY_IN_TGT"
      ? statusFilter
      : "all";

  return (
    <div className="space-y-3" data-testid="virtualized-diff-explorer">
      {/* KROMA-styled Ceramic Filter Toolbar & Quick Severity Segmented Pills */}
      <div className="rf-ceramic rounded-2xl p-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <GlidingSegmented<QuickSeverity>
            ariaLabel="Quick discrepancy severity filter"
            value={quickMode}
            onChange={(next) => setStatusFilter(next === "all" ? "" : next)}
            options={[
              { id: "all", label: "All Discrepancies" },
              {
                id: "VALUE_MISMATCH",
                label: "Critical Mismatches",
                dotColor: "var(--rf-vermilion)",
                count: statusCounts.VALUE_MISMATCH,
              },
              {
                id: "ONLY_IN_SRC",
                label: "Missing in Target",
                dotColor: "var(--rf-marigold)",
                count: statusCounts.ONLY_IN_SRC,
              },
              {
                id: "ONLY_IN_TGT",
                label: "Missing in Source",
                dotColor: "var(--rf-orchid)",
                count: statusCounts.ONLY_IN_TGT,
              },
            ]}
          />

          <label className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--rf-text-secondary)] cursor-pointer">
            <input
              type="checkbox"
              data-testid="failing-cols-only-toggle"
              checked={failingColsOnly}
              onChange={(e) => setFailingColsOnly(e.target.checked)}
              className="rounded border-[var(--rf-border-strong)] text-[var(--rf-accent)]"
            />
            Show failing columns only
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-[var(--rf-text-secondary)]">
            <Filter className="h-3.5 w-3.5" />
            Refinements
          </div>

          <select
            aria-label="Filter by discrepancy status"
            data-testid="diff-status-filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 text-xs font-medium text-[var(--rf-text)]"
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
            className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1.5 text-xs font-medium text-[var(--rf-text)]"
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
            className="flex items-center gap-1.5"
          >
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--rf-text-muted)]" />
              <input
                type="text"
                aria-label="Search primary key"
                data-testid="diff-pk-search"
                placeholder="Search PK value..."
                value={pkInput}
                onChange={(e) => setPkInput(e.target.value)}
                className="w-44 rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] py-1.5 pl-8 pr-2 text-xs font-mono text-[var(--rf-text)]"
              />
            </div>
            <button
              type="submit"
              data-testid="diff-pk-submit"
              className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-pill)] px-3 py-1.5 text-xs font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill-hover)]"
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
                className="px-2 py-1.5 text-xs font-semibold text-[var(--rf-accent)] hover:underline"
              >
                Reset
              </button>
            )}
          </form>
        </div>
      </div>

      {/* Pagination & Count Summary Strip */}
      <div className="flex items-center justify-between text-xs text-[var(--rf-text-secondary)]">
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
            className="rounded-full border border-[var(--rf-border-strong)] bg-[var(--rf-surface-strong)] px-3 py-1 text-xs font-semibold hover:bg-[var(--rf-pill)] disabled:opacity-50"
          >
            {loadingMore ? "Loading next batch..." : "Load More (+100)"}
          </button>
        )}
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Virtualized Discrepancy Container */}
      <div className="rf-ceramic-strong rounded-2xl overflow-hidden">
        {loading ? (
          <div className="flex items-center justify-center gap-2 p-12 text-xs text-[var(--rf-text-muted)]">
            <Loader2 className="h-4 w-4 animate-spin" />
            Querying persistent DuckDB diff store...
          </div>
        ) : rows.length === 0 ? (
          <div className="p-10 text-center text-xs text-[var(--rf-text-muted)]">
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
            <div className="sticky top-0 z-10 grid grid-cols-12 border-b border-[var(--rf-border)] bg-[var(--rf-surface-muted)] px-3 py-2 text-xs font-semibold text-[var(--rf-text-secondary)] backdrop-blur">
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
                    className="grid grid-cols-12 items-start border-b border-[var(--rf-border)] px-3 py-2 text-xs hover:bg-[var(--rf-pill)]"
                  >
                    <div className="col-span-1 font-mono text-[var(--rf-text-muted)] tabular-nums">
                      {item.diff_id}
                    </div>
                    <div className="col-span-2 pr-2 font-mono font-semibold text-[var(--rf-text)] break-all">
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
                          const presentVal = item.status.includes("TGT") ? pairVal.target : pairVal.source;
                          return (
                            <div
                              key={col}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-muted)] px-2 py-1 font-mono text-[11px] text-[var(--rf-text-secondary)]"
                            >
                              <Slash className="h-3 w-3 text-[var(--rf-text-muted)]" aria-label="Unpaired" />
                              <span className="font-semibold">{col}:</span>
                              <span>{presentVal ?? "NULL"}</span>
                              <span className="text-[10px] uppercase opacity-75">(ORPHAN)</span>
                            </div>
                          );
                        }

                        if (isColMismatch) {
                          return (
                            <div
                              key={col}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/35 bg-rose-500/10 px-2 py-1 font-mono text-[11px] text-rose-800 dark:text-rose-200"
                            >
                              <EqualNot className="h-3.5 w-3.5 text-rose-500 shrink-0" aria-label="Mismatch" />
                              <span className="font-semibold">{col}:</span>
                              <span className="line-through opacity-75">{pairVal.source ?? "NULL"}</span>
                              <span>&rarr;</span>
                              <span className="font-bold">{pairVal.target ?? "NULL"}</span>
                              <span className="text-[10px] font-sans font-semibold uppercase opacity-80">
                                [MISMATCH]
                              </span>
                            </div>
                          );
                        }

                        if (isColMatch) {
                          return (
                            <div
                              key={col}
                              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/25 bg-emerald-500/10 px-2 py-1 font-mono text-[11px] text-emerald-800 dark:text-emerald-300"
                            >
                              <Check className="h-3 w-3 text-emerald-500 shrink-0" aria-label="Match" />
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
