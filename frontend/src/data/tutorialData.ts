export interface TutorialChapter {
  id: string;
  index: number;
  title: string;
  summary: string;
  startSeconds: number;
  durationSeconds: number;
  timestampLabel: string;
  transcript: string;
}

export const TUTORIAL_VIDEO_URL = "/tutorials/reconforge-getting-started.mp4";
export const TUTORIAL_CAPTIONS_URL = "/tutorials/reconforge-getting-started.vtt";
export const TUTORIAL_CHAPTERS_URL = "/tutorials/chapters.json";

export function formatVideoTime(sec: number): string {
  const safe = Math.max(0, Math.floor(sec));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export const FALLBACK_CHAPTERS: TutorialChapter[] = [
  {
    id: "migration-challenge",
    index: 1,
    title: "Why Data Reconciliation Matters",
    summary: "The Problem: why cloud and ERP migrations break when validated by fragile row counts or line diffs.",
    startSeconds: 0.0,
    durationSeconds: 22.2,
    timestampLabel: "00:00",
    transcript:
      "Every critical data migration carries the same silent risk — two tables can report identical row counts while hiding shifted currencies, rounded decimals, or orphaned accounts underneath. Traditional text diffs break the moment rows arrive out of order, and manual spreadsheet spot checks leave thousands of records unexamined. Teams need mathematical certainty before cutover, with repeatable proof that every Source record landed intact in the Target environment. ReconForge was built to close that confidence gap directly on your workstation, without uploading a single sensitive extract to the cloud.",
  },
  {
    id: "meet-reconforge",
    index: 2,
    title: "Introducing ReconForge & Workspace",
    summary: "The Vision & Workspace: Donezo-inspired emerald interface, local DuckDB engine, and Light/Dark/System themes.",
    startSeconds: 22.2,
    durationSeconds: 23.0,
    timestampLabel: "00:22",
    transcript:
      "Meet ReconForge — an enterprise data reconciliation studio engineered for speed, precision, and complete local privacy. Inside the Overview dashboard, real metrics summarize your total validations, pass rates, active runs, and any jobs awaiting attention. The organized sidebar places Workspace, Configuration, Analytics, and System views one click away, with instant Light, Dark, and Windows System appearance switching. Everything runs in local DuckDB and SQLite storage on your machine, delivering transparent audit trails from first validation to final sign-off.",
  },
  {
    id: "source-target-architecture",
    index: 3,
    title: "Source vs Target & Key Alignment",
    summary: "Core concept: baseline Source vs migrated Target aligned strictly by deterministic Primary Keys.",
    startSeconds: 45.2,
    durationSeconds: 25.56,
    timestampLabel: "00:45",
    transcript:
      "Let us anchor on two core concepts: Source is your trusted baseline extract from the legacy system, and Target is the newly migrated dataset you want to certify. Instead of fragile line-by-line comparisons, ReconForge aligns every row strictly by its Primary Key so row ordering never triggers false alarms. Before comparing values, the engine normalizes dates, booleans, whitespace, and exact fixed-point decimals across formats from CSV and Excel to Parquet and compressed JSON. The result is crystal clear classification: matched records, missing Source rows, extra Target rows, duplicates, and exact cell-level drift.",
  },
  {
    id: "five-step-workflow",
    index: 4,
    title: "The Five-Step Guided Validation",
    summary: "New Validation 5-step flow and choosing among Single Pair, Bulk Folder Batch, Manifest, and Multi-Shard Merge.",
    startSeconds: 70.76,
    durationSeconds: 21.4,
    timestampLabel: "01:11",
    transcript:
      "When you open New Validation, ReconForge guides you through a clean five-step journey: Mode, Inputs, Inspect and Pair, Rules, and Review and Start. Step one helps you match the validation mode to your migration feed architecture. Choose Single File Pair for one focused extract, Bulk Folder Batch to reconcile entire directories simultaneously, or Manifest File for governed multi-feed specs. When source extracts arrive split across storage partitions, Multi-Shard Merge unifies your shards safely before reconciliation begins.",
  },
  {
    id: "select-inputs",
    index: 5,
    title: "Selecting Source & Target Inputs",
    summary: "Step 2: Using native Windows Explorer Browse dialogs, user-authorized folders, and clean path inputs.",
    startSeconds: 92.16,
    durationSeconds: 19.32,
    timestampLabel: "01:32",
    transcript:
      "In step two, name your validation clearly and pick your Source and Target inputs using native Windows Explorer Browse buttons. Every location you select through the native picker is explicitly authorized for your workspace while respecting backend path validation and symlink safeguards. ReconForge reads your datasets strictly in read-only mode — your original extracts on disk are never modified or overwritten. Once both inputs are in place, you are ready to inspect schemas and discover candidate keys.",
  },
  {
    id: "inspect-discover-keys",
    index: 6,
    title: "Inspecting Schemas & Primary Keys",
    summary: "Step 3: Format profiling, encoding, schema differences, and verified full-data Primary Key discovery.",
    startSeconds: 111.48,
    durationSeconds: 20.36,
    timestampLabel: "01:51",
    transcript:
      "Clicking Inspect Inputs and Discover Keys launches step three, giving you immediate clarity before committing compute time. ReconForge profiles format, encoding, delimiter, header placement, exact row counts, and any Source-only or Target-only column drift. Beneath the schema profile, the Primary Key Candidates analyzer checks column uniqueness across full datasets and scores composite alternatives automatically. Confirming a genuine unique key here prevents misleading Cartesian mismatches when values change.",
  },
  {
    id: "rules-tolerances",
    index: 7,
    title: "Validation Rules, Duplicates & Tolerances",
    summary: "Step 4 & Validation Rules: Auto-PK, composite keys, duplicate safeguards, and numeric/date normalization.",
    startSeconds: 131.84,
    durationSeconds: 22.52,
    timestampLabel: "02:12",
    transcript:
      "Step four puts essential validation rules right up front — primary key selection, duplicate key policy, and exact numeric tolerances. Notice duplicate handling defaults safely rather than silently dropping records, ensuring real data-quality issues surface transparently. Need to compare currencies with sub-cent rounding or normalize heterogeneous date formats? Adjust tolerances cleanly in the Rules view without touching engine code. Advanced settings for case sensitivity, column mappings, and PII redaction remain tucked neatly inside an expandable drawer until required.",
  },
  {
    id: "fresh-execution-launch",
    index: 8,
    title: "Fresh Execution & Dedicated Run Tabs",
    summary: "Step 5 Review & Start: isolated run workspaces and launching each execution into its own browser tab.",
    startSeconds: 154.36,
    durationSeconds: 21.8,
    timestampLabel: "02:34",
    transcript:
      "Step five presents a crisp pre-flight summary showing your validation mode, key strategy, inputs, and rule configuration. Every execution creates a brand-new unique run ID, isolated DuckDB working directories, and independent SQLite metadata so prior runs never bleed into new results. When you click Launch Fresh Validation, ReconForge opens your execution directly inside its own dedicated browser tab routed to the exact run URL. You can launch and monitor multiple validations concurrently across separate tabs with complete URL portability.",
  },
  {
    id: "run-input-summary",
    index: 9,
    title: "Run Summary & Input Summary",
    summary: "Inside the run tab: inspecting verified lifecycle status, match rate, discrepancy counts, and input metadata.",
    startSeconds: 176.16,
    durationSeconds: 20.88,
    timestampLabel: "02:56",
    transcript:
      "Inside every dedicated run browser tab, the Run Summary header surfaces authoritative metrics persisted on disk. At a glance, inspect the run lifecycle status, execution duration, pair completion tally, discrepancy total, and overall record match rate. Directly beneath it, the Input Summary ledger records exact Source and Target file paths, formats, sizes, and pair coverage for auditability. Notice how the workspace organizes all investigation tools into four focused tabs right below the summary header.",
  },
  {
    id: "excel-comparison-layouts",
    index: 10,
    title: "Excel Preview: Horizontal vs Vertical Comparison",
    summary: "Pair-specific spreadsheet comparison switching smoothly between side-by-side Horizontal and stacked Vertical views.",
    startSeconds: 197.04,
    durationSeconds: 20.0,
    timestampLabel: "03:17",
    transcript:
      "The centerpiece of your results tab is the embedded Excel Preview, scoped strictly to the selected file pair. In Horizontal comparison mode, Source cells sit cleanly beside matching Target cells aligned by primary key, with color-coded highlights pinpointing every mismatch or orphan. Prefer examining wide tables without wide scrolling? Toggle Vertical layout to stack the Source row immediately above its Target counterpart. Filter to Failures Only or search any primary key directly to isolate anomalies in milliseconds.",
  },
  {
    id: "workbooks-exports",
    index: 11,
    title: "Generated Workbooks, Sheets & Exports",
    summary: "Switching to Generated Workbook mode, browsing worksheet tabs, and downloading styled `.xlsx` outputs.",
    startSeconds: 217.04,
    durationSeconds: 20.52,
    timestampLabel: "03:37",
    transcript:
      "Need to see the exact formatted spreadsheet deliverable produced by the reconciliation engine? Switch the preview mode to Generated Workbook. Navigate multi-sheet tabs such as Summary, Diffs, Mismatches, and Orphans with frozen header rows and original backend cell styling intact. When ready to share findings with finance or audit teams, click Download Excel Workbook right from the toolbar. Every sheet in the downloaded `.xlsx` file matches the preview row for row because both are powered by the exact same backend artifact.",
  },
  {
    id: "bulk-pairing",
    index: 12,
    title: "Bulk Folder Batch & Zero-Pair Recovery",
    summary: "Bulk Folder Validation: stripping system prefixes, UUIDs, timestamps, environment aliases, and 1-to-1 manual pairing.",
    startSeconds: 237.56,
    durationSeconds: 23.96,
    timestampLabel: "03:58",
    transcript:
      "Real enterprise extracts rarely share clean names — AWS files might begin with CMP prefixes and embedded UUIDs while GCP targets carry archive wrappers. In Bulk Folder Validation, specify custom filename prefixes and environment aliases so ReconForge strips noise cleanly at token boundaries while preserving table names. High-confidence UUID matches pair automatically, probable pairs surface for one-click approval, and unmatched extracts can be assigned one-to-one manually. One batch run then generates pair-isolated Excel previews and workbooks across your entire folder collection simultaneously.",
  },
  {
    id: "drift-diagnostics",
    index: 13,
    title: "Investigating Drift Diagnostics",
    summary: "Using the dedicated Drift Diagnostics tab inside Results Workspace with severity filtering and diff jumps.",
    startSeconds: 261.52,
    durationSeconds: 20.0,
    timestampLabel: "04:22",
    transcript:
      "Next to Excel Preview sits the dedicated Drift Diagnostics tab — one clean investigation home replacing cluttered side panels. Filter diagnostic checks by All, Critical, Warning, or Passed severity to distinguish systematic transformation bugs from isolated data typos. For instance, ReconForge highlights when numeric variance clusters inside one tax column across dozens of records. Click Inspect in Excel right from a diagnostic card to jump straight to those affected rows inside the preview.",
  },
  {
    id: "control-totals-schema",
    index: 14,
    title: "Control Totals & Schema Governance",
    summary: "Verifying aggregate numeric sums, row parity, column schema drift, and downloadable artifacts.",
    startSeconds: 281.52,
    durationSeconds: 22.04,
    timestampLabel: "04:42",
    transcript:
      "Audit teams need both row precision and aggregate balance proof, which is where Control Totals and Schema and Exports come in. Control Totals compares aggregate sums, averages, minimums, maximums, and record counts across numeric columns so you see total financial variance immediately. Switching to Schema and Exports reveals Source-only or Target-only columns side by side alongside per-pair Excel, CSV, HTML, and JSON reports. Together, these four tabs give engineering, operations, and governance teams complete end-to-end evidence.",
  },
  {
    id: "redo-validation",
    index: 15,
    title: "Re-Running Safely with Redo Validation",
    summary: "Immutable baselines, SHA-256 preflight input verification, and linked parent/child fresh reruns.",
    startSeconds: 303.56,
    durationSeconds: 19.52,
    timestampLabel: "05:04",
    transcript:
      "Once engineering fixes a pipeline defect, you never want a rerun to overwrite your historical proof. Click Redo Validation on any completed run to inspect live inputs with SHA-256 checksums before starting a brand-new execution. ReconForge tells you instantly whether inputs are unchanged or modified, lets you review rules if needed, and launches a fresh isolated run linked to its parent ID. Your original baseline stays untouched forever while parent-to-child lineage tracks every remediation cycle.",
  },
  {
    id: "refresh-cache-isolation",
    index: 16,
    title: "Refresh Cache & Storage Hygiene",
    summary: "Safely clearing UI caches and stale scratch temp spills without deleting profiles, themes, or history.",
    startSeconds: 323.08,
    durationSeconds: 22.4,
    timestampLabel: "05:23",
    transcript:
      "If folders changed on disk outside the app, click Refresh Cache in the top utility bar to clear stale client caches and request fresh backend state. Behind the scenes, cache refresh also prunes expired temporary DuckDB spill artifacts while strictly protecting active jobs. Just as important is what Refresh Cache leaves completely untouched — your Saved Profiles, authorized locations, theme preferences, and completed run history stay safe. That clear boundary between disposable scratch state and durable audit storage keeps ReconForge dependable under heavy load.",
  },
  {
    id: "profiles-history-reports",
    index: 17,
    title: "Saved Profiles, History & Reports Hub",
    summary: "Reusing validation templates in Saved Profiles, monitoring UAT trends, and downloading consolidated reports.",
    startSeconds: 345.48,
    durationSeconds: 22.24,
    timestampLabel: "05:45",
    transcript:
      "Across multiple UAT cycles, three workspace hubs tie your operations together: Saved Profiles, History and Trends, and Reports and Exports. Save verified primary key rules and numeric tolerances as a named profile so recurring weekly runs launch with identical governance. Monitor long-term migration convergence in History and Trends, clicking any past run to reopen its dedicated results browser tab. Visit Reports and Exports anytime for a centralized library of certified `.xlsx`, HTML, and audit JSON deliverables.",
  },
  {
    id: "troubleshooting-security",
    index: 18,
    title: "Troubleshooting, Best Practices & Security",
    summary: "Help & Learning searchable troubleshooting, loopback-only security model, and Authorized Input Locations.",
    startSeconds: 367.72,
    durationSeconds: 24.32,
    timestampLabel: "06:08",
    transcript:
      "Whenever an unexpected extract quirk arises, the redesigned Help and Learning Centre offers interactive guides, searchable troubleshooting steps, and an explicit capability matrix. Check Authorized Input Locations under Settings and Appearance whenever you want to audit or revoke folder access grants. By design, ReconForge binds locally to loopback, verifies operator tokens when enabled, validates paths cleanly, and guarantees zero silent mutations. With confidence in your datasets, your primary keys, and every discrepancy explained — you are ready to certify your next migration cleanly with ReconForge.",
  },
];
