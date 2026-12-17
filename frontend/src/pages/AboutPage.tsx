import React from "react";
import { Cpu, Database, FolderLock, HardDrive, ShieldCheck } from "lucide-react";
import type { AuthSessionResponse, HealthResponse } from "../api/types";
import { ReconForgeLogo } from "../components/ReconForgeLogo";

interface AboutPageProps {
  health: HealthResponse | null;
  readyOk: boolean | null;
  authSession: AuthSessionResponse | null;
}

export const AboutPage: React.FC<AboutPageProps> = ({ health, readyOk, authSession }) => {
  return (
    <div className="space-y-5" data-testid="about-page">
      <section className="rf-ceramic rounded-2xl p-5 flex flex-wrap items-center justify-between gap-4">
        <ReconForgeLogo
          size="lg"
          version={health?.version ?? "2.0.0"}
          subtitle="Local-First Out-of-Core Data Reconciliation & Migration Validation Platform"
        />
        <div className="text-xs font-mono text-slate-500 dark:text-slate-400">
          FastAPI + DuckDB + SQLite WAL + React 18
        </div>
      </section>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 text-xs">
        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-1.5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-1.5 font-bold text-slate-800 dark:text-slate-200">
            <Cpu className="h-4 w-4 text-sky-600" /> Analytical Engine
          </div>
          <p className="text-slate-600 dark:text-slate-400">
            DuckDB v{health?.duckdb_version ?? "2.x"} streaming ingestion, <code>DECIMAL(38,18)</code> numeric comparison,
            out-of-core disk-spill diff persistence, and deterministic auto-PK verification.
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-1.5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-1.5 font-bold text-slate-800 dark:text-slate-200">
            <ShieldCheck className="h-4 w-4 text-emerald-600" /> Security &amp; Access Scope
          </div>
          <p className="text-slate-600 dark:text-slate-400">
            Bind host: <code>{health?.bind_host ?? "127.0.0.1"}</code> (
            {health?.is_loopback_only ? "Loopback-only" : "Network-bound"}). Auth:{" "}
            <code>{authSession?.auth_required ? `Token (${authSession.role ?? "guest"})` : "Local Loopback"}</code>.
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-1.5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-1.5 font-bold text-slate-800 dark:text-slate-200">
            <FolderLock className="h-4 w-4 text-sky-600" /> Filesystem &amp; Native Dialogs
          </div>
          <p className="text-slate-600 dark:text-slate-400">
            Native Windows picker:{" "}
            <strong>{health?.native_picker_available ? "Available (Local Windows)" : "Fallback Browser"}</strong>. All
            paths undergo canonical allowlist and symlink-escape verification on the backend.
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-1.5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-1.5 font-bold text-slate-800 dark:text-slate-200">
            <Database className="h-4 w-4 text-sky-600" /> Persistence &amp; Auditability
          </div>
          <p className="text-slate-600 dark:text-slate-400">
            SQLite WAL metadata (<code>data/reconforge.sqlite3</code>), per-pair DuckDB diff stores, SHA-256 digests,
            Excel/HTML exports, and encrypted online backups (<code>RFENC1</code>).
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-1.5 dark:border-slate-800 dark:bg-slate-900 sm:col-span-2">
          <div className="flex items-center gap-1.5 font-bold text-slate-800 dark:text-slate-200">
            <HardDrive className="h-4 w-4 text-emerald-600" /> System Status &amp; Data Guarantees
          </div>
          <p className="text-slate-600 dark:text-slate-400">
            Readiness status: <strong>{readyOk ? "Ready" : "Unavailable"}</strong>. ReconForge executes 100% locally,
            never modifies original input datasets, and never uploads user data to external telemetry endpoints.
          </p>
        </div>
      </div>
    </div>
  );
};
