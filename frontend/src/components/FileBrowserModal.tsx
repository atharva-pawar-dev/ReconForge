import React, { useEffect, useState } from "react";
import { ArrowUp, FileText, Folder, FolderOpen, HardDrive, X } from "lucide-react";
import { apiClient } from "../api/client";
import type { FsBrowseResponse } from "../api/types";
import { formatBytes } from "../utils/validation";

interface FileBrowserModalProps {
  open: boolean;
  selectKind: "file" | "directory";
  title: string;
  initialPath?: string;
  nativePickerAvailable?: boolean;
  filterPreset?: "data" | "manifest" | "any";
  onSelect: (selectedPath: string) => void;
  onClose: () => void;
}

export const FileBrowserModal: React.FC<FileBrowserModalProps> = ({
  open,
  selectKind,
  title,
  initialPath,
  nativePickerAvailable = false,
  filterPreset = "data",
  onSelect,
  onClose,
}) => {
  const [data, setData] = useState<FsBrowseResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [pickingNative, setPickingNative] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadPath = async (targetPath?: string) => {
    setLoading(true);
    setError(null);
    try {
      const resp = await apiClient.browseFs(targetPath);
      setData(resp);
    } catch (err: any) {
      setError(err?.message ?? "Unable to browse directory.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      void loadPath(initialPath || undefined);
    }
  }, [open, initialPath]);

  const handleNativePick = async () => {
    setPickingNative(true);
    setError(null);
    try {
      const res = await apiClient.pickNativePath({
        kind: selectKind,
        filter_preset: selectKind === "directory" ? "any" : filterPreset,
        initial_path: initialPath || data?.current_path || undefined,
        title,
      });
      if (!res.cancelled && res.path) {
        onSelect(res.path);
        onClose();
      }
    } catch (err: any) {
      setError(err?.message ?? "Unable to open native Windows Explorer dialog.");
    } finally {
      setPickingNative(false);
    }
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div className="w-full max-w-2xl rounded-lg border border-slate-200 bg-white shadow-xl dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">{title}</h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Navigate workspace roots and user-authorised local locations across Windows drives
            </p>
          </div>
          <div className="flex items-center gap-2">
            {nativePickerAvailable && (
              <button
                type="button"
                data-testid="modal-open-native-picker-btn"
                disabled={pickingNative}
                onClick={() => void handleNativePick()}
                className="inline-flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
              >
                <FolderOpen className="h-3.5 w-3.5" />
                {pickingNative ? "Opening Explorer..." : "Open Native Windows Explorer"}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close browser"
              className="rounded p-1 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="space-y-3 p-4">
          {data?.allowed_roots && data.allowed_roots.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-xs font-medium text-slate-500">Authorised Roots:</span>
              {data.allowed_roots.map((r) => (
                <button
                  key={r.path}
                  type="button"
                  onClick={() => void loadPath(r.path)}
                  className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-mono text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                  title={r.path}
                >
                  <HardDrive className="h-3 w-3 text-sky-600" />
                  {r.label}
                </button>
              ))}
            </div>
          )}

          {selectKind === "file" && data?.authorized_files && data.authorized_files.length > 0 && (
            <div className="rounded border border-slate-200 bg-slate-50/70 p-2.5 space-y-1.5 dark:border-slate-800 dark:bg-slate-950/60">
              <div className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                Explicitly Authorised Individual Files
              </div>
              <div className="flex flex-wrap gap-1.5">
                {data.authorized_files.map((af) => (
                  <button
                    key={af.path}
                    type="button"
                    onClick={() => {
                      onSelect(af.path);
                      onClose();
                    }}
                    title={af.path}
                    className="inline-flex items-center gap-1.5 rounded border border-sky-200 bg-white px-2 py-1 text-[11px] font-mono text-slate-800 hover:bg-sky-50 dark:border-sky-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-sky-950"
                  >
                    <FileText className="h-3 w-3 text-sky-600" />
                    {af.name}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="flex items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 px-3 py-1.5 dark:border-slate-800 dark:bg-slate-950">
            <code className="truncate text-xs text-slate-700 dark:text-slate-300">
              {data?.current_path ?? "Loading..."}
            </code>
            <div className="flex items-center gap-2 shrink-0">
              {data?.parent_path && (
                <button
                  type="button"
                  onClick={() => void loadPath(data.parent_path!)}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800"
                >
                  <ArrowUp className="h-3 w-3" /> Up
                </button>
              )}
              {selectKind === "directory" && data?.current_path && (
                <button
                  type="button"
                  onClick={() => {
                    onSelect(data.current_path);
                    onClose();
                  }}
                  className="rounded bg-sky-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-sky-500"
                >
                  Select Current Folder
                </button>
              )}
            </div>
          </div>

          {error && (
            <div className="rounded border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
              {error}
            </div>
          )}

          <div className="max-h-72 overflow-y-auto rounded border border-slate-200 dark:border-slate-800">
            {loading ? (
              <div className="p-6 text-center text-xs text-slate-500">Loading directory entries...</div>
            ) : !data || data.entries.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">No matching files or folders in this directory.</div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                  <tr>
                    <th className="px-3 py-1.5 font-semibold">Name</th>
                    <th className="px-3 py-1.5 font-semibold text-right">Size</th>
                    <th className="px-3 py-1.5 font-semibold text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {data.entries.map((ent) => (
                    <tr key={ent.path} className="hover:bg-slate-50 dark:hover:bg-slate-800/50">
                      <td className="px-3 py-1.5 font-mono">
                        {ent.kind === "directory" ? (
                          <button
                            type="button"
                            onClick={() => void loadPath(ent.path)}
                            className="inline-flex items-center gap-1.5 font-medium text-sky-700 hover:underline dark:text-sky-400"
                          >
                            <Folder className="h-3.5 w-3.5 shrink-0" />
                            {ent.name}
                          </button>
                        ) : (
                          <span className="inline-flex items-center gap-1.5 text-slate-800 dark:text-slate-200">
                            <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                            {ent.name}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-1.5 text-right font-mono text-slate-500 tabular-nums">
                        {ent.kind === "file" ? formatBytes(ent.size_bytes) : "—"}
                      </td>
                      <td className="px-3 py-1.5 text-right">
                        {ent.kind === "directory" && selectKind === "directory" && (
                          <button
                            type="button"
                            onClick={() => {
                              onSelect(ent.path);
                              onClose();
                            }}
                            className="rounded border border-sky-600 px-2 py-0.5 text-xs font-medium text-sky-700 hover:bg-sky-50 dark:text-sky-300 dark:hover:bg-sky-950"
                          >
                            Choose Folder
                          </button>
                        )}
                        {ent.kind === "file" && selectKind === "file" && (
                          <button
                            type="button"
                            onClick={() => {
                              onSelect(ent.path);
                              onClose();
                            }}
                            className="rounded bg-sky-600 px-2 py-0.5 text-xs font-medium text-white hover:bg-sky-500"
                          >
                            Select File
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
