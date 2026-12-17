import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  AlertCircle,
  Columns2,
  Download,
  FileSpreadsheet,
  Filter,
  Loader2,
  Rows2,
  Search,
  TableProperties,
} from "lucide-react";
import { ApiError, apiClient } from "../api/client";
import type { ExcelCellData, ExcelRowData, PairExcelPreviewResponse } from "../api/types";
import { HelpContextLink } from "./HelpContextLink";

export type ExcelComparisonLayout = "horizontal" | "vertical";
export type ExcelPreviewMode = "comparison" | "workbook";

const EXCEL_LAYOUT_STORAGE_KEY = "reconforge_excel_layout";

function readInitialLayout(): ExcelComparisonLayout {
  try {
    const saved = window.localStorage.getItem(EXCEL_LAYOUT_STORAGE_KEY);
    if (saved === "horizontal" || saved === "vertical") return saved;
  } catch {
    // Ignore restricted storage contexts
  }
  if (typeof window !== "undefined" && window.innerWidth < 768) {
    return "vertical";
  }
  return "horizontal";
}

interface PairExcelPreviewProps {
  runId: string;
  pairIndex: number;
  feedName?: string;
  sourceFileName?: string;
  targetFileName?: string;
  isTerminalRun?: boolean;
  requestedSheet?: string;
  requestedOnlyFailures?: boolean;
  requestedStatus?: string;
  requestedSearch?: string;
  requestedHighlightCol?: string;
  filterToken?: number;
  refreshToken?: number;
}

/** Return true if a #RRGGBB hex background is perceptually light (needs dark ink). */
function isLightHexColor(hex: string): boolean {
  const clean = hex.replace("#", "");
  if (clean.length !== 6) return false;
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  if ([r, g, b].some((n) => Number.isNaN(n))) return false;
  const luma = 0.299 * r + 0.587 * g + 0.114 * b;
  return luma >= 145;
}

const ROW_NUM_COL_WIDTH = 48;

interface SideColumnSpec {
  origIdx: number;
  headerCell: ExcelCellData;
  displayHeader: string;
  widthPx: number;
  isKeyOrStatus: boolean;
}

export const PairExcelPreview: React.FC<PairExcelPreviewProps> = ({
  runId,
  pairIndex,
  feedName,
  sourceFileName,
  targetFileName,
  isTerminalRun = true,
  requestedSheet,
  requestedOnlyFailures,
  requestedStatus,
  requestedSearch,
  requestedHighlightCol,
  filterToken,
  refreshToken = 0,
}) => {
  const [preview, setPreview] = useState<PairExcelPreviewResponse | null>(null);
  const [rows, setRows] = useState<ExcelRowData[]>([]);
  const [activeSheet, setActiveSheet] = useState<string>("Reconciliation Report");
  const [viewMode, setViewMode] = useState<ExcelPreviewMode>("comparison");
  const [layout, setLayout] = useState<ExcelComparisonLayout>(() => readInitialLayout());
  const [selectedRowNum, setSelectedRowNum] = useState<number | null>(null);

  const [onlyFailures, setOnlyFailures] = useState<boolean>(false);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [searchInput, setSearchInput] = useState<string>("");
  const [appliedSearch, setAppliedSearch] = useState<string>("");

  const [loading, setLoading] = useState<boolean>(true);
  const [loadingMore, setLoadingMore] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [isMissingArtifact, setIsMissingArtifact] = useState<boolean>(false);

  const abortRef = useRef<AbortController | null>(null);
  const parentRef = useRef<HTMLDivElement>(null);
  const srcScrollRef = useRef<HTMLDivElement>(null);
  const tgtScrollRef = useRef<HTMLDivElement>(null);
  const syncLockRef = useRef<boolean>(false);

  // Immediately clear any prior pair's workbook data on run/pair switch to eliminate stale leakage.
  useEffect(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setPreview(null);
    setRows([]);
    setSelectedRowNum(null);
    setActiveSheet("Reconciliation Report");
    setOnlyFailures(false);
    setStatusFilter("");
    setSearchInput("");
    setAppliedSearch("");
    setErrorMsg(null);
    setIsMissingArtifact(false);
    setLoading(true);
    if (parentRef.current) {
      parentRef.current.scrollTop = 0;
      parentRef.current.scrollLeft = 0;
    }
    if (srcScrollRef.current) {
      srcScrollRef.current.scrollTop = 0;
      srcScrollRef.current.scrollLeft = 0;
    }
    if (tgtScrollRef.current) {
      tgtScrollRef.current.scrollTop = 0;
      tgtScrollRef.current.scrollLeft = 0;
    }
  }, [runId, pairIndex]);

  // Apply external diagnostic cross-filter requests without affecting other pairs.
  useEffect(() => {
    if (!filterToken) return;
    if (requestedSheet !== undefined) {
      setActiveSheet(requestedSheet);
      if (requestedSheet === "Reconciliation Report") {
        setViewMode("comparison");
      } else {
        setViewMode("workbook");
      }
    }
    if (requestedOnlyFailures !== undefined) setOnlyFailures(requestedOnlyFailures);
    if (requestedStatus !== undefined) setStatusFilter(requestedStatus);
    if (requestedSearch !== undefined) {
      setSearchInput(requestedSearch);
      setAppliedSearch(requestedSearch);
    }
  }, [
    filterToken,
    requestedSheet,
    requestedOnlyFailures,
    requestedStatus,
    requestedSearch,
  ]);

  const fetchPreviewPage = useCallback(
    async (offsetVal: number, append: boolean) => {
      if (!append && abortRef.current) {
        abortRef.current.abort();
      }
      const ctrl = new AbortController();
      if (!append) {
        abortRef.current = ctrl;
        setLoading(true);
        setErrorMsg(null);
        setIsMissingArtifact(false);
      } else {
        setLoadingMore(true);
      }

      try {
        const res = await apiClient.getPairExcelPreview(runId, pairIndex, {
          sheet: activeSheet || undefined,
          offset: offsetVal,
          limit: 200,
          only_failures: onlyFailures,
          status: statusFilter || undefined,
          search: appliedSearch || undefined,
          signal: ctrl.signal,
        });

        // Strict cross-pair identity guard before applying state
        if (ctrl.signal.aborted || res.run_id !== runId || res.pair_index !== pairIndex) {
          return;
        }

        setPreview(res);
        setActiveSheet(res.active_sheet);
        setRows((prev) => (append ? [...prev, ...res.rows] : res.rows));
        setErrorMsg(null);
        setIsMissingArtifact(false);
      } catch (err) {
        if (ctrl.signal.aborted) return;
        const apiErr = err instanceof ApiError ? err : null;
        if (apiErr?.status === 404) {
          setIsMissingArtifact(true);
        }
        setErrorMsg(
          err instanceof Error ? err.message : "Failed to load Excel workbook preview."
        );
        if (!append) {
          setPreview(null);
          setRows([]);
        }
      } finally {
        if (!ctrl.signal.aborted) {
          setLoading(false);
          setLoadingMore(false);
        }
      }
    },
    [runId, pairIndex, activeSheet, onlyFailures, statusFilter, appliedSearch]
  );

  useEffect(() => {
    void fetchPreviewPage(0, false);
    return () => {
      if (abortRef.current) {
        abortRef.current.abort();
      }
    };
  }, [fetchPreviewPage]);

  useEffect(() => {
    if (!refreshToken) return;
    void fetchPreviewPage(0, false);
  }, [refreshToken, fetchPreviewPage]);

  const handleLoadMore = useCallback(() => {
    if (!preview || preview.next_offset === null || loadingMore || loading) return;
    void fetchPreviewPage(preview.next_offset, true);
  }, [preview, loadingMore, loading, fetchPreviewPage]);

  const handleChangeLayout = (next: ExcelComparisonLayout) => {
    setLayout(next);
    try {
      window.localStorage.setItem(EXCEL_LAYOUT_STORAGE_KEY, next);
    } catch {
      // Ignore storage failures
    }
  };

  // Virtualizers for unified workbook view & split comparison panes
  const rowVirtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 34,
    initialRect: { width: 900, height: 500 },
    overscan: 14,
  });

  const srcVirtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => srcScrollRef.current,
    estimateSize: () => 34,
    initialRect: { width: 640, height: 460 },
    overscan: 14,
  });

  const tgtVirtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => tgtScrollRef.current,
    estimateSize: () => 34,
    initialRect: { width: 640, height: 460 },
    overscan: 14,
  });

  const handleSyncedPaneScroll = (origin: "src" | "tgt") => {
    if (syncLockRef.current) return;
    const srcEl = srcScrollRef.current;
    const tgtEl = tgtScrollRef.current;
    if (!srcEl || !tgtEl) return;
    syncLockRef.current = true;
    const sourceNode = origin === "src" ? srcEl : tgtEl;
    const targetNode = origin === "src" ? tgtEl : srcEl;
    if (Math.abs(targetNode.scrollTop - sourceNode.scrollTop) > 1) {
      targetNode.scrollTop = sourceNode.scrollTop;
    }
    window.requestAnimationFrame(() => {
      syncLockRef.current = false;
    });
  };

  const colWidths = useMemo(() => preview?.col_widths ?? [], [preview?.col_widths]);
  const colLetters = useMemo(() => preview?.col_letters ?? [], [preview?.col_letters]);
  const freezeCols = preview?.freeze_cols ?? 0;

  const totalTableWidth = useMemo(
    () => ROW_NUM_COL_WIDTH + colWidths.reduce((acc, w) => acc + w, 0),
    [colWidths]
  );

  const frozenLeftOffsets = useMemo(() => {
    const offsets: number[] = [];
    let cur = ROW_NUM_COL_WIDTH;
    for (let i = 0; i < colWidths.length; i += 1) {
      offsets.push(cur);
      cur += colWidths[i] ?? 110;
    }
    return offsets;
  }, [colWidths]);

  // Derive split Source A & Target B column slices directly from the generated Reconciliation Report header structure
  const splitComparisonSpec = useMemo(() => {
    if (!preview || preview.active_sheet !== "Reconciliation Report" || preview.header_rows.length === 0) {
      return null;
    }
    const hdrCells = preview.header_rows[0].cells;
    const statusIdx = hdrCells.findIndex((c) => c.v.trim().toLowerCase() === "status");
    if (statusIdx < 0) return null;

    let sepIdx = hdrCells.findIndex((c, i) => i > statusIdx && c.v.trim() === "");
    if (sepIdx < 0) {
      // Fallback: find first target_ column boundary
      const firstTgt = hdrCells.findIndex(
        (c, i) => i > statusIdx && c.v.trim().toLowerCase().startsWith("target_")
      );
      sepIdx = firstTgt > statusIdx ? firstTgt : -1;
    }

    const sharedIndices: number[] = [];
    for (let i = 0; i <= statusIdx; i += 1) sharedIndices.push(i);

    const srcValEnd = sepIdx >= 0 ? sepIdx : hdrCells.length;
    const srcCols: SideColumnSpec[] = [];
    const tgtCols: SideColumnSpec[] = [];

    for (const idx of sharedIndices) {
      const hc = hdrCells[idx];
      srcCols.push({
        origIdx: idx,
        headerCell: hc,
        displayHeader: hc.v,
        widthPx: colWidths[idx] ?? 120,
        isKeyOrStatus: true,
      });
      tgtCols.push({
        origIdx: idx,
        headerCell: hc,
        displayHeader: hc.v,
        widthPx: colWidths[idx] ?? 120,
        isKeyOrStatus: true,
      });
    }

    for (let i = statusIdx + 1; i < srcValEnd; i += 1) {
      const hc = hdrCells[i];
      if (!hc || hc.v.trim() === "") continue;
      srcCols.push({
        origIdx: i,
        headerCell: hc,
        displayHeader: hc.v.replace(/^source_/i, ""),
        widthPx: colWidths[i] ?? 125,
        isKeyOrStatus: false,
      });
    }

    if (sepIdx >= 0) {
      const tgtStart = hdrCells[sepIdx].v.trim() === "" ? sepIdx + 1 : sepIdx;
      for (let i = tgtStart; i < hdrCells.length; i += 1) {
        const hc = hdrCells[i];
        if (!hc || hc.v.trim() === "") continue;
        tgtCols.push({
          origIdx: i,
          headerCell: hc,
          displayHeader: hc.v.replace(/^target_/i, ""),
          widthPx: colWidths[i] ?? 125,
          isKeyOrStatus: false,
        });
      }
    }

    const srcTotalWidth = ROW_NUM_COL_WIDTH + srcCols.reduce((acc, c) => acc + c.widthPx, 0);
    const tgtTotalWidth = ROW_NUM_COL_WIDTH + tgtCols.reduce((acc, c) => acc + c.widthPx, 0);

    return {
      statusIdx,
      srcCols,
      tgtCols,
      srcTotalWidth,
      tgtTotalWidth,
    };
  }, [preview, colWidths]);

  const effectiveViewMode: ExcelPreviewMode =
    viewMode === "comparison" && splitComparisonSpec ? "comparison" : "workbook";

  const renderCellStyle = (cell: ExcelCellData, widthPx: number, isFrozen: boolean, leftOffset: number | undefined, isHeader = false): React.CSSProperties => {
    const bg = cell.bg ?? (isFrozen ? "var(--rf-surface-strong)" : undefined);
    let color: string | undefined = cell.fg ?? undefined;
    if (!color && cell.bg) {
      color = isLightHexColor(cell.bg) ? "#13151B" : "#F8FAFC";
    }
    return {
      width: `${widthPx}px`,
      minWidth: `${widthPx}px`,
      maxWidth: `${widthPx}px`,
      backgroundColor: bg,
      color,
      fontWeight: cell.bold || isHeader ? 700 : 400,
      fontStyle: cell.italic ? "italic" : "normal",
      textAlign: cell.align ?? "left",
      position: isFrozen ? "sticky" : undefined,
      left: isFrozen ? `${leftOffset ?? ROW_NUM_COL_WIDTH}px` : undefined,
      zIndex: isFrozen ? (isHeader ? 24 : 12) : undefined,
    };
  };

  const isSummaryOrAggregate =
    activeSheet === "Summary" ||
    activeSheet === "Column Mismatch Profile" ||
    activeSheet === "Numeric Aggregates" ||
    activeSheet === "Schema Drift";

  const renderSplitSidePane = (
    side: "source" | "target",
    cols: SideColumnSpec[],
    paneWidth: number,
    scrollRef: React.RefObject<HTMLDivElement>,
    virtualizer: ReturnType<typeof useVirtualizer<HTMLDivElement, Element>>,
    statusIdx: number
  ) => {
    const isSrc = side === "source";
    const missingStatuses = isSrc
      ? new Set(["ONLY_IN_TGT", "DUPLICATE_IN_TARGET_B", "INVALID_KEY_IN_TARGET_B"])
      : new Set(["ONLY_IN_SRC", "DUPLICATE_IN_SOURCE_A", "INVALID_KEY_IN_SOURCE_A"]);

    return (
      <div
        data-testid={isSrc ? "excel-source-pane" : "excel-target-pane"}
        className="flex flex-col rounded-xl border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] overflow-hidden"
      >
        <div
          className={`flex items-center justify-between gap-2 border-b border-[var(--rf-border)] px-3 py-2 text-xs ${
            isSrc
              ? "bg-slate-100/90 text-slate-900 dark:bg-slate-900/90 dark:text-slate-100"
              : "bg-emerald-50/80 text-emerald-950 dark:bg-emerald-950/40 dark:text-emerald-100"
          }`}
        >
          <div className="flex items-center gap-2 min-w-0">
            <span
              className={`rounded-md px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${
                isSrc
                  ? "bg-slate-800 text-white dark:bg-slate-700"
                  : "bg-[#1B7A43] text-white"
              }`}
            >
              {isSrc ? "Source A" : "Target B"}
            </span>
            <span className="truncate font-mono text-[11px] font-semibold">
              {isSrc
                ? sourceFileName ?? preview?.source_file_name ?? "Source dataset"
                : targetFileName ?? preview?.target_file_name ?? "Target dataset"}
            </span>
          </div>
          <span className="shrink-0 text-[10px] font-mono text-[var(--rf-text-muted)]">
            Key-aligned • {cols.filter((c) => !c.isKeyOrStatus).length} field(s)
          </span>
        </div>

        <div
          ref={scrollRef}
          onScroll={() => handleSyncedPaneScroll(isSrc ? "src" : "tgt")}
          data-testid={isSrc ? "excel-source-scroll" : "excel-target-scroll"}
          className="h-[460px] overflow-auto relative"
        >
          <div style={{ width: `${paneWidth}px`, minWidth: "100%" }}>
            {/* Sticky Pane Header */}
            <div className="sticky top-0 z-30 shadow-sm bg-[var(--rf-surface-strong)]">
              <div
                data-testid={isSrc ? `excel-frozen-row-${preview?.header_rows[0]?.row_num ?? 1}` : undefined}
                className="flex border-b border-[var(--rf-border-strong)] text-xs"
              >
                <div
                  className="sticky left-0 z-40 flex shrink-0 items-center justify-center border-r border-[var(--rf-border)] bg-[var(--rf-surface-strong)] font-mono text-[10px] text-[var(--rf-text-muted)]"
                  style={{ width: `${ROW_NUM_COL_WIDTH}px` }}
                >
                  #
                </div>
                {cols.map((col, idx) => (
                  <div
                    key={`${side}-h-${col.origIdx}-${idx}`}
                    title={col.headerCell.v}
                    className={`shrink-0 truncate border-r border-[var(--rf-border)]/70 px-2.5 py-2 text-xs leading-tight ${
                      requestedHighlightCol &&
                      col.displayHeader.toLowerCase() === requestedHighlightCol.toLowerCase()
                        ? "ring-2 ring-inset ring-amber-400"
                        : ""
                    }`}
                    style={renderCellStyle(
                      col.headerCell,
                      col.widthPx,
                      idx === 0,
                      idx === 0 ? ROW_NUM_COL_WIDTH : undefined,
                      true
                    )}
                  >
                    {col.displayHeader}
                  </div>
                ))}
              </div>
            </div>

            {/* Virtualized Key-Aligned Rows */}
            <div
              style={{
                height: `${Math.max(virtualizer.getTotalSize(), rows.length * 34)}px`,
                position: "relative",
                width: `${paneWidth}px`,
              }}
            >
              {(virtualizer.getVirtualItems().length > 0
                ? virtualizer.getVirtualItems()
                : rows.slice(0, 30).map((_, i) => ({ index: i, size: 34, start: i * 34 }))
              ).map((vRow) => {
                const rowData = rows[vRow.index];
                if (!rowData) return null;
                const rowStatus = (rowData.cells[statusIdx]?.v ?? "").trim().toUpperCase();
                const isSideAbsent = missingStatuses.has(rowStatus);
                const isSelected = selectedRowNum === rowData.row_num;

                return (
                  <div
                    key={`${side}-r-${rowData.row_num}`}
                    data-testid={`${side}-row-${rowData.row_num}`}
                    onClick={() =>
                      setSelectedRowNum((cur) => (cur === rowData.row_num ? null : rowData.row_num))
                    }
                    style={{
                      position: "absolute",
                      top: 0,
                      left: 0,
                      width: `${paneWidth}px`,
                      height: `${vRow.size}px`,
                      transform: `translateY(${vRow.start}px)`,
                    }}
                    className={`flex cursor-pointer border-b border-[var(--rf-border)]/70 text-xs transition-colors ${
                      isSelected
                        ? "ring-2 ring-inset ring-[#1B7A43] bg-emerald-500/10"
                        : "hover:brightness-[0.98] dark:hover:brightness-110"
                    }`}
                  >
                    <div
                      className="sticky left-0 z-20 flex shrink-0 items-center justify-center border-r border-[var(--rf-border)] bg-[var(--rf-surface-strong)] font-mono text-[10px] text-[var(--rf-text-muted)] select-none"
                      style={{ width: `${ROW_NUM_COL_WIDTH}px` }}
                    >
                      {rowData.row_num}
                    </div>
                    {cols.map((col, idx) => {
                      const cell = rowData.cells[col.origIdx] ?? {
                        v: "",
                        bg: null,
                        fg: null,
                        bold: false,
                        italic: false,
                        align: null,
                        num_fmt: null,
                      };
                      const displayVal =
                        !col.isKeyOrStatus && isSideAbsent && (cell.v === "NULL" || cell.v === "")
                          ? isSrc
                            ? "— (Not in Source)"
                            : "— (Not in Target)"
                          : cell.v;

                      return (
                        <div
                          key={`${side}-c-${rowData.row_num}-${col.origIdx}`}
                          title={cell.v}
                          className={`shrink-0 truncate border-r border-[var(--rf-border)]/50 px-2.5 py-1.5 font-mono text-[11px] leading-snug flex items-center ${
                            !col.isKeyOrStatus && isSideAbsent
                              ? "italic text-[var(--rf-text-muted)]"
                              : ""
                          }`}
                          style={{
                            ...renderCellStyle(
                              cell,
                              col.widthPx,
                              idx === 0,
                              idx === 0 ? ROW_NUM_COL_WIDTH : undefined,
                              false
                            ),
                            color:
                              !col.isKeyOrStatus && isSideAbsent
                                ? "var(--rf-text-muted)"
                                : renderCellStyle(cell, col.widthPx, false, undefined, false).color,
                            justifyContent:
                              cell.align === "right"
                                ? "flex-end"
                                : cell.align === "center"
                                ? "center"
                                : "flex-start",
                          }}
                        >
                          {displayVal}
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div
      className="rf-ceramic rounded-2xl overflow-hidden flex flex-col"
      data-testid="pair-excel-preview"
    >
      {/* Top Workbook Identity, View Mode & Orientation Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-[var(--rf-border)] bg-[var(--rf-surface-strong)] px-4 py-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
            <FileSpreadsheet className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div
              className="flex flex-wrap items-center gap-2 text-xs font-bold text-[var(--rf-text)]"
              data-testid="excel-pair-banner"
            >
              <span>
                Pair #{pairIndex} • {feedName ?? preview?.feed_name ?? `Pair ${pairIndex}`}
              </span>
              {preview?.file_name && (
                <code className="rounded bg-[var(--rf-surface-code)] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[var(--rf-text-secondary)] truncate max-w-[260px]">
                  {preview.file_name}
                </code>
              )}
              {preview?.read_only_streamed && (
                <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-700 dark:text-amber-300">
                  Large Sheet Streamed
                </span>
              )}
            </div>
            <div className="text-[11px] font-mono text-[var(--rf-text-muted)] truncate max-w-[540px]">
              {sourceFileName ?? preview?.source_file_name ?? "Source"} ↔{" "}
              {targetFileName ?? preview?.target_file_name ?? "Target"}
            </div>
          </div>
        </div>

        {/* Sub-view Switch + Layout Orientation Selector + Filter Controls */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Source vs Target Comparison vs Generated Workbook */}
          <div
            data-testid="excel-view-mode-toggle"
            role="group"
            aria-label="Excel presentation mode"
            className="inline-flex items-center rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] p-[2px]"
          >
            <button
              type="button"
              data-testid="excel-view-comparison-btn"
              onClick={() => {
                setViewMode("comparison");
                if (activeSheet !== "Reconciliation Report") {
                  setActiveSheet("Reconciliation Report");
                }
              }}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold transition-all ${
                effectiveViewMode === "comparison"
                  ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                  : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
              }`}
            >
              <Columns2 className="h-3 w-3" />
              Source vs Target
            </button>
            <button
              type="button"
              data-testid="excel-view-workbook-btn"
              onClick={() => setViewMode("workbook")}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold transition-all ${
                effectiveViewMode === "workbook"
                  ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                  : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
              }`}
            >
              <TableProperties className="h-3 w-3" />
              Generated Workbook
            </button>
          </div>

          {/* Horizontal | Vertical Layout Orientation Toggle */}
          <div
            data-testid="excel-layout-toggle"
            role="group"
            aria-label="Comparison layout orientation"
            className="inline-flex items-center rounded-full border border-[var(--rf-border)] bg-[var(--rf-pill)] p-[2px]"
          >
            <button
              type="button"
              data-testid="excel-layout-horizontal"
              aria-pressed={layout === "horizontal"}
              title="Horizontal: Source on left, Target on right"
              onClick={() => {
                handleChangeLayout("horizontal");
                if (effectiveViewMode !== "comparison") {
                  setViewMode("comparison");
                  if (activeSheet !== "Reconciliation Report") {
                    setActiveSheet("Reconciliation Report");
                  }
                }
              }}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold transition-all ${
                layout === "horizontal"
                  ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                  : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
              }`}
            >
              <Columns2 className="h-3 w-3" />
              Horizontal
            </button>
            <button
              type="button"
              data-testid="excel-layout-vertical"
              aria-pressed={layout === "vertical"}
              title="Vertical: Source above Target"
              onClick={() => {
                handleChangeLayout("vertical");
                if (effectiveViewMode !== "comparison") {
                  setViewMode("comparison");
                  if (activeSheet !== "Reconciliation Report") {
                    setActiveSheet("Reconciliation Report");
                  }
                }
              }}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold transition-all ${
                layout === "vertical"
                  ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)]"
                  : "text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
              }`}
            >
              <Rows2 className="h-3 w-3" />
              Vertical
            </button>
          </div>
          <HelpContextLink
            moduleId="module-f"
            searchHint="horizontal comparison"
            compact
            testId="ctx-help-excel-layout"
          />

          <button
            type="button"
            data-testid="excel-failures-only-toggle"
            aria-pressed={onlyFailures}
            onClick={() => setOnlyFailures((prev) => !prev)}
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
              onlyFailures
                ? "border-rose-500/60 bg-rose-500/15 text-rose-700 dark:text-rose-200"
                : "border-[var(--rf-border-strong)] bg-[var(--rf-pill)] text-[var(--rf-text-secondary)] hover:text-[var(--rf-text)]"
            }`}
          >
            <Filter className="h-3 w-3" />
            Highlighted Failures Only
          </button>

          <select
            aria-label="Filter workbook status"
            data-testid="excel-status-filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            disabled={isSummaryOrAggregate && preview?.active_sheet === "Summary"}
            className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2.5 py-1 text-xs text-[var(--rf-text)] disabled:opacity-50"
          >
            <option value="">All Statuses</option>
            <option value="VALUE_MISMATCH">VALUE_MISMATCH</option>
            <option value="ONLY_IN_SRC">ONLY_IN_SRC</option>
            <option value="ONLY_IN_TGT">ONLY_IN_TGT</option>
            <option value="MATCH">MATCH</option>
            <option value="FAIL">FAIL</option>
            <option value="DUPLICATE">DUPLICATE</option>
          </select>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              setAppliedSearch(searchInput.trim());
            }}
            className="flex items-center gap-1"
          >
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-[var(--rf-text-muted)]" />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search key or cell..."
                data-testid="excel-search-input"
                className="w-36 rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] pl-7 pr-2 py-1 font-mono text-xs text-[var(--rf-text)]"
              />
            </div>
            <button
              type="submit"
              data-testid="excel-search-btn"
              className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-pill)] px-2.5 py-1 text-xs font-medium text-[var(--rf-text)] hover:bg-[var(--rf-pill-hover)]"
            >
              Find
            </button>
          </form>

          {preview?.download_url && (
            <a
              href={preview.download_url}
              download={preview.file_name}
              data-testid="excel-preview-download-btn"
              className="inline-flex items-center gap-1 rounded-full bg-[var(--rf-accent)] px-3 py-1 text-[11px] font-semibold text-white hover:brightness-105"
            >
              <Download className="h-3 w-3" />
              Download .xlsx
            </a>
          )}
        </div>
      </div>

      {/* Workbook Sheet Navigation & Row Counter */}
      {preview && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--rf-border)] bg-[var(--rf-surface)] px-4 py-2">
          <div
            className="flex flex-wrap items-center gap-1"
            role="tablist"
            aria-label="Workbook sheets"
            data-testid="excel-sheet-tabs"
          >
            {preview.sheets.map((sh) => {
              const active = sh.name === preview.active_sheet;
              return (
                <button
                  key={sh.name}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  data-testid={`excel-sheet-tab-${sh.name}`}
                  onClick={() => {
                    if (sh.name !== "Reconciliation Report") {
                      setViewMode("workbook");
                      setOnlyFailures(false);
                      setStatusFilter("");
                      setSearchInput("");
                      setAppliedSearch("");
                    }
                    if (sh.name === activeSheet) return;
                    setActiveSheet(sh.name);
                    setRows([]);
                    if (parentRef.current) {
                      parentRef.current.scrollTop = 0;
                    }
                  }}
                  className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition-all ${
                    active
                      ? "bg-[var(--rf-pill-thumb)] text-[var(--rf-text)] shadow-[var(--rf-pill-shadow)] border border-[var(--rf-border-strong)]"
                      : "text-[var(--rf-text-secondary)] hover:bg-[var(--rf-pill)] hover:text-[var(--rf-text)]"
                  }`}
                >
                  {sh.name}
                  <span className="ml-1 font-mono text-[10px] text-[var(--rf-text-muted)]">
                    ({sh.rows})
                  </span>
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-3 text-xs text-[var(--rf-text-muted)]">
            <span data-testid="excel-total-count" className="font-mono">
              Showing {rows.length.toLocaleString()} / {preview.filtered_body_rows.toLocaleString()} rows
              {preview.freeze_rows > 0 ? ` (+${preview.freeze_rows} frozen header)` : ""}
            </span>
            {preview.next_offset !== null && (
              <button
                type="button"
                data-testid="excel-load-more-btn"
                onClick={handleLoadMore}
                disabled={loadingMore}
                className="rounded-lg border border-[var(--rf-accent)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--rf-accent)] hover:bg-[var(--rf-pill)] disabled:opacity-50"
              >
                {loadingMore ? "Loading..." : "Load +200 rows"}
              </button>
            )}
          </div>
        </div>
      )}

      {/* Spreadsheet Viewport (Comparison Split or Unified Generated Workbook) */}
      <div
        ref={parentRef}
        className={`${
          effectiveViewMode === "comparison" ? "p-3 bg-[var(--rf-surface)]" : "h-[500px] overflow-auto bg-[var(--rf-surface-code)]"
        } relative`}
        data-testid="excel-grid-viewport"
        role="region"
        aria-label={`Excel workbook view for pair ${pairIndex}`}
      >
        {loading ? (
          <div
            data-testid="excel-preview-loading"
            className="flex h-[320px] flex-col items-center justify-center gap-2 text-xs text-[var(--rf-text-muted)]"
          >
            <Loader2 className="h-5 w-5 animate-spin text-[var(--rf-accent)]" />
            <span>
              Loading actual Excel output for Pair #{pairIndex} ({feedName ?? "pair"})...
            </span>
          </div>
        ) : errorMsg ? (
          <div
            data-testid="excel-preview-error"
            className="flex h-[320px] flex-col items-center justify-center gap-2 px-6 text-center"
          >
            <AlertCircle
              className={`h-6 w-6 ${
                isMissingArtifact
                  ? "text-amber-600 dark:text-amber-300"
                  : "text-rose-600 dark:text-rose-300"
              }`}
            />
            <div className="text-xs font-bold text-[var(--rf-text)]">
              {isMissingArtifact
                ? !isTerminalRun
                  ? "Excel Workbook Will Appear Once Pair Finishes"
                  : "Excel Workbook Not Generated for This Pair"
                : "Unable to Load Excel Preview"}
            </div>
            <p className="max-w-md text-[11px] text-[var(--rf-text-secondary)]">{errorMsg}</p>
          </div>
        ) : !preview ? (
          <div
            data-testid="excel-preview-empty"
            className="flex h-[320px] items-center justify-center text-xs text-[var(--rf-text-muted)]"
          >
            Select a validated pair to inspect its Excel output workbook.
          </div>
        ) : rows.length === 0 && preview.header_rows.length === 0 ? (
          <div
            data-testid="excel-preview-empty"
            className="flex h-[320px] flex-col items-center justify-center gap-2 text-xs text-[var(--rf-text-muted)]"
          >
            <span>This worksheet has no rows matching your current filters.</span>
            {(onlyFailures || statusFilter || appliedSearch) && (
              <button
                type="button"
                onClick={() => {
                  setOnlyFailures(false);
                  setStatusFilter("");
                  setSearchInput("");
                  setAppliedSearch("");
                }}
                className="rounded-full border border-[var(--rf-border-strong)] px-3 py-1 text-[11px] font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
              >
                Reset Filters
              </button>
            )}
          </div>
        ) : effectiveViewMode === "comparison" && splitComparisonSpec ? (
          rows.length === 0 ? (
            <div
              data-testid="excel-preview-empty"
              className="flex flex-col items-center justify-center gap-2 py-16 text-xs text-[var(--rf-text-muted)]"
            >
              <span>No key-aligned rows match your current filter.</span>
              <button
                type="button"
                onClick={() => {
                  setOnlyFailures(false);
                  setStatusFilter("");
                  setSearchInput("");
                  setAppliedSearch("");
                }}
                className="rounded-full border border-[var(--rf-border-strong)] px-3 py-1 text-[11px] font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
              >
                Clear Filter
              </button>
            </div>
          ) : (
            <div
              data-testid="excel-comparison-panes"
              data-layout={layout}
              className={
                layout === "horizontal"
                  ? "grid grid-cols-1 gap-3 lg:grid-cols-2"
                  : "flex flex-col gap-3"
              }
            >
              {renderSplitSidePane(
                "source",
                splitComparisonSpec.srcCols,
                splitComparisonSpec.srcTotalWidth,
                srcScrollRef,
                srcVirtualizer,
                splitComparisonSpec.statusIdx
              )}
              {renderSplitSidePane(
                "target",
                splitComparisonSpec.tgtCols,
                splitComparisonSpec.tgtTotalWidth,
                tgtScrollRef,
                tgtVirtualizer,
                splitComparisonSpec.statusIdx
              )}
            </div>
          )
        ) : (
          <div style={{ width: `${totalTableWidth}px`, minWidth: "100%" }}>
            {/* Sticky Excel Header Block: Column Letters + Frozen Header Rows */}
            <div
              className="sticky top-0 z-30 shadow-sm"
              data-testid="excel-sticky-header"
            >
              <div className="flex border-b border-[var(--rf-border)] bg-[var(--rf-surface-strong)] text-[10px] font-mono font-semibold text-[var(--rf-text-muted)]">
                <div
                  className="sticky left-0 z-40 flex shrink-0 items-center justify-center border-r border-[var(--rf-border)] bg-[var(--rf-surface-strong)] py-1"
                  style={{ width: `${ROW_NUM_COL_WIDTH}px` }}
                >
                  #
                </div>
                {colLetters.map((letter, idx) => {
                  const widthPx = colWidths[idx] ?? 120;
                  const isFrozen = idx < freezeCols;
                  return (
                    <div
                      key={`col-${letter}`}
                      className="shrink-0 border-r border-[var(--rf-border)] px-2 py-1 text-center select-none bg-[var(--rf-surface-strong)]"
                      style={{
                        width: `${widthPx}px`,
                        position: isFrozen ? "sticky" : undefined,
                        left: isFrozen ? `${frozenLeftOffsets[idx]}px` : undefined,
                        zIndex: isFrozen ? 35 : undefined,
                      }}
                    >
                      {letter}
                    </div>
                  );
                })}
              </div>

              {preview.header_rows.map((hRow) => (
                <div
                  key={`hdr-${hRow.row_num}`}
                  data-testid={`excel-frozen-row-${hRow.row_num}`}
                  className="flex border-b border-[var(--rf-border-strong)] text-xs"
                >
                  <div
                    className="sticky left-0 z-40 flex shrink-0 items-center justify-center border-r border-[var(--rf-border)] bg-[var(--rf-surface-strong)] font-mono text-[10px] text-[var(--rf-text-muted)]"
                    style={{ width: `${ROW_NUM_COL_WIDTH}px` }}
                  >
                    {hRow.row_num}
                  </div>
                  {hRow.cells.map((cell, cIdx) => (
                    <div
                      key={`h-${hRow.row_num}-${cIdx}`}
                      title={cell.v}
                      className="shrink-0 truncate border-r border-[var(--rf-border)]/70 px-2.5 py-2 text-xs leading-tight"
                      style={renderCellStyle(
                        cell,
                        colWidths[cIdx] ?? 120,
                        cIdx < freezeCols,
                        frozenLeftOffsets[cIdx],
                        true
                      )}
                    >
                      {cell.v}
                    </div>
                  ))}
                </div>
              ))}
            </div>

            {rows.length === 0 ? (
              <div
                data-testid="excel-preview-empty"
                className="flex flex-col items-center justify-center gap-2 py-16 text-xs text-[var(--rf-text-muted)]"
              >
                <span>No rows in {preview.active_sheet} match your current filter.</span>
                <button
                  type="button"
                  onClick={() => {
                    setOnlyFailures(false);
                    setStatusFilter("");
                    setSearchInput("");
                    setAppliedSearch("");
                  }}
                  className="rounded-full border border-[var(--rf-border-strong)] px-3 py-1 text-[11px] font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
                >
                  Clear Filter
                </button>
              </div>
            ) : (
              <div
                style={{
                  height: `${Math.max(rowVirtualizer.getTotalSize(), rows.length * 34)}px`,
                  position: "relative",
                  width: `${totalTableWidth}px`,
                }}
              >
                {(rowVirtualizer.getVirtualItems().length > 0
                  ? rowVirtualizer.getVirtualItems()
                  : rows.slice(0, 30).map((_, i) => ({ index: i, size: 34, start: i * 34 }))
                ).map((vRow) => {
                  const rowData = rows[vRow.index];
                  if (!rowData) return null;
                  return (
                    <div
                      key={`r-${rowData.row_num}`}
                      data-testid={`excel-row-${rowData.row_num}`}
                      style={{
                        position: "absolute",
                        top: 0,
                        left: 0,
                        width: `${totalTableWidth}px`,
                        height: `${vRow.size}px`,
                        transform: `translateY(${vRow.start}px)`,
                      }}
                      className="flex border-b border-[var(--rf-border)]/70 text-xs hover:brightness-[0.98] dark:hover:brightness-110"
                    >
                      <div
                        className="sticky left-0 z-20 flex shrink-0 items-center justify-center border-r border-[var(--rf-border)] bg-[var(--rf-surface-strong)] font-mono text-[10px] text-[var(--rf-text-muted)] select-none"
                        style={{ width: `${ROW_NUM_COL_WIDTH}px` }}
                      >
                        {rowData.row_num}
                      </div>
                      {rowData.cells.map((cell, cIdx) => (
                        <div
                          key={`c-${rowData.row_num}-${cIdx}`}
                          title={cell.v}
                          className="shrink-0 truncate border-r border-[var(--rf-border)]/50 px-2.5 py-1.5 font-mono text-[11px] leading-snug flex items-center"
                          style={{
                            ...renderCellStyle(
                              cell,
                              colWidths[cIdx] ?? 120,
                              cIdx < freezeCols,
                              frozenLeftOffsets[cIdx],
                              false
                            ),
                            justifyContent:
                              cell.align === "right"
                                ? "flex-end"
                                : cell.align === "center"
                                ? "center"
                                : "flex-start",
                          }}
                        >
                          {cell.v}
                        </div>
                      ))}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
