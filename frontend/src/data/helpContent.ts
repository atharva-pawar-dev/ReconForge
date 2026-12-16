import type { TutorialChapter } from "./tutorialData";

export type HelpModuleId =
  | "module-a"
  | "module-b"
  | "module-c"
  | "module-d"
  | "module-e"
  | "module-f"
  | "module-g"
  | "module-h"
  | "module-i";

export interface HelpModuleSummary {
  id: HelpModuleId;
  code: string;
  title: string;
  subtitle: string;
  audience: string;
  estimatedMinutes: number;
  keywords: string[];
  linkedChapterId?: string;
}

export interface GlossaryEntry {
  id: string;
  term: string;
  category: "Core" | "Keys & Matching" | "Rules & Precision" | "Execution & System";
  definition: string;
  example: string;
  whyReconForgeCares: string;
}

export type TroubleCategory =
  | "Input Problems"
  | "Primary-Key Problems"
  | "Validation Problems"
  | "Results Problems"
  | "Cache & Navigation";

export interface TroubleshootingItem {
  id: string;
  category: TroubleCategory;
  title: string;
  symptom: string;
  meaning: string;
  causes: string[];
  investigate: string[];
  safeFix: string[];
  doNotDo: string;
  captureForSupport: string;
  relatedModuleId: HelpModuleId;
  keywords: string[];
}

export interface QuizQuestion {
  id: string;
  moduleId: HelpModuleId;
  question: string;
  options: string[];
  correctIndex: number;
  explanation: string;
}

export interface GuidedTourStep {
  title: string;
  description: string;
  targetTestId: string;
  navSection?: "overview" | "setup" | "workspace" | "rules" | "profiles" | "history" | "reports" | "settings" | "help";
}

export interface GuidedTourDefinition {
  id: string;
  title: string;
  summary: string;
  linkedModuleId: HelpModuleId;
  steps: GuidedTourStep[];
}

export interface PlatformCapabilityItem {
  feature: string;
  status: "Available now" | "Available with limitations" | "Planned / not yet available";
  detail: string;
}

export const HELP_MODULES: HelpModuleSummary[] = [
  {
    id: "module-a",
    code: "Module A",
    title: "Getting Started",
    subtitle: "Understand ReconForge, Source vs Target, the Overview dashboard, your first run, and downloading reports.",
    audience: "First-time analysts & migration testers",
    estimatedMinutes: 5,
    linkedChapterId: "reconforge-overview",
    keywords: ["getting started", "overview", "source", "target", "first validation", "reports", "what is reconforge"],
  },
  {
    id: "module-b",
    code: "Module B",
    title: "New Validation: 5-Step User Guide",
    subtitle: "Master all 4 validation modes, input selection, schema inspection, rules, tolerances, and review.",
    audience: "Migration analysts & data engineers",
    estimatedMinutes: 8,
    linkedChapterId: "creating-new-validation",
    keywords: ["five steps", "wizard", "single file pair", "bulk folder batch", "manifest file", "multi-shard merge", "browse", "tolerance", "pii masking", "normalization"],
  },
  {
    id: "module-c",
    code: "Module C",
    title: "Primary Keys & Duplicate Handling",
    subtitle: "Learn row identity with UID 101/102/103 examples, Duplicate in Source_A / Target_B, and composite keys.",
    audience: "All operators",
    estimatedMinutes: 6,
    linkedChapterId: "choosing-primary-keys",
    keywords: ["primary key", "duplicate in source", "duplicate in target", "composite key", "null key", "uniqueness", "auto-pk"],
  },
  {
    id: "module-d",
    code: "Module D",
    title: "Bulk Folder Pairing & Recovery",
    subtitle: "Prefixes, extract UUIDs, timestamps, environment aliases, zero-pair recovery, and manual 1-to-1 mapping.",
    audience: "Batch & directory migration operators",
    estimatedMinutes: 6,
    linkedChapterId: "bulk-file-pairing",
    keywords: ["bulk folder", "pairing", "prefixes", "uuid", "timestamp", "zero file pairs", "ambiguous", "unmatched", "manual mapping"],
  },
  {
    id: "module-e",
    code: "Module E",
    title: "Run Execution, Freshness & Redo",
    subtitle: "How fresh isolated runs work, Redo Validation lineage, and what Refresh Cache actually does and preserves.",
    audience: "All operators",
    estimatedMinutes: 5,
    linkedChapterId: "redo-validation",
    keywords: ["fresh execution", "redo validation", "refresh cache", "lineage", "idempotency", "input integrity", "sha-256"],
  },
  {
    id: "module-f",
    code: "Module F",
    title: "Understanding the Results Workspace",
    subtitle: "Dedicated browser tabs (/validation-runs/<id>), Run & Input Summary, Horizontal/Vertical Excel Preview, Diagnostics, Control Totals, Schema & Exports.",
    audience: "Validation reviewers & QA leads",
    estimatedMinutes: 9,
    linkedChapterId: "excel-preview-pairs",
    keywords: ["results workspace", "browser tab", "run summary", "input summary", "excel preview", "horizontal comparison", "vertical comparison", "drift diagnostics", "insufficient evidence", "control totals", "schema exports"],
  },
  {
    id: "module-g",
    code: "Module G",
    title: "Technical Glossary",
    subtitle: "26 core data reconciliation & migration concepts explained in plain English with real examples.",
    audience: "All team members",
    estimatedMinutes: 7,
    linkedChapterId: "understanding-dashboard",
    keywords: ["glossary", "definition", "data reconciliation", "schema drift", "disk spilling", "artifact", "control total", "match rate"],
  },
  {
    id: "module-h",
    code: "Module H",
    title: "Troubleshooting & FAQ",
    subtitle: "Searchable error guide for inputs, keys, execution failures, missing workbooks, tabs, and cache issues.",
    audience: "Operators & support engineers",
    estimatedMinutes: 6,
    linkedChapterId: "troubleshooting-best-practices",
    keywords: ["troubleshooting", "faq", "error", "missing workbook", "blocked", "outdated", "stale", "failed", "interrupted"],
  },
  {
    id: "module-i",
    code: "Module I",
    title: "Best Practices & Release Sync",
    subtitle: "Checklist before, during, after validation, during reruns, plus platform capability transparency.",
    audience: "Audit leads & release managers",
    estimatedMinutes: 4,
    linkedChapterId: "troubleshooting-best-practices",
    keywords: ["best practices", "checklist", "audit", "limitations", "capabilities", "governance"],
  },
];

export const PLATFORM_CAPABILITY_MATRIX: PlatformCapabilityItem[] = [
  {
    feature: "5-Step Guided New Validation (Single, Bulk Folder, Manifest, Multi-Shard)",
    status: "Available now",
    detail: "Reads CSV, TSV, pipe-delimited, Excel (.xlsx/.xlsm/.xls), Parquet, JSON/JSONL, plus Gzip and Zstandard extracts locally via DuckDB.",
  },
  {
    feature: "Per-Run Isolated Browser Tabs (/validation-runs/<run_id>)",
    status: "Available now",
    detail: "Each launched or opened run renders in an independent browser tab backed by SQLite WAL and per-run runs/<run_id>/ storage.",
  },
  {
    feature: "Horizontal & Vertical Excel Comparison + Generated 5-Tab Workbook",
    status: "Available now",
    detail: "Aligns Source A vs Target B strictly by reconciliation key, preserves mismatch fills, supports virtualized scrolling, and downloads original .xlsx artifacts.",
  },
  {
    feature: "Fresh Execution Integrity, Redo Validation Lineage & Refresh Cache",
    status: "Available now",
    detail: "Validates pre/post SHA-256 input manifests, supports preflight-checked Redo Validation with parent/child lineage, and refreshes frontend queries without touching history/profiles.",
  },
  {
    feature: "Windows Native File & Folder Picker + Authorised Locations",
    status: "Available with limitations",
    detail: "Opens Windows Explorer dialogs on local Windows sessions without requiring environment variable edits; Linux/Docker environments use the built-in Workspace Browser and configured allowed roots.",
  },
  {
    feature: "Large Workbook Preview Cell Formatting & Row Sample Cap",
    status: "Available with limitations",
    detail: "Interactive Excel Preview displays workbook sheets up to configured sample rows (default 100) and switches >12 MB sheets to read-only streaming without color fills. Full discrepancies remain downloadable in Parquet / .csv.gz.",
  },
  {
    feature: "Scheduled Recurring Validations (Cron UI) & Direct Live-DB Connectors",
    status: "Planned / not yet available",
    detail: "ReconForge currently validates extracted local files and folders on demand; built-in cron scheduling UI and direct live ODBC/JDBC database queries are not yet implemented.",
  },
];

export const GLOSSARY_ENTRIES: GlossaryEntry[] = [
  {
    id: "g-reconciliation",
    term: "Data reconciliation",
    category: "Core",
    definition: "The systematic comparison of two datasets (an original baseline and a migrated copy) to prove every record and value arrived intact.",
    example: "Comparing yesterday's ERP invoice extract against today's newly loaded cloud warehouse export.",
    whyReconForgeCares: "Row counts alone hide swapped rows, silent rounding drift, or truncated customer names; ReconForge proves row-by-row accuracy.",
  },
  {
    id: "g-migration",
    term: "Data migration",
    category: "Core",
    definition: "Moving business records from one storage system, cloud provider, or database schema into another.",
    example: "Moving 8 financial feeds from on-premise AWS S3 CSV dumps into GCP BigQuery tables.",
    whyReconForgeCares: "ETL pipelines frequently introduce type conversions, timezone shifts, or dropped rows that require independent validation before cutover.",
  },
  {
    id: "g-source",
    term: "Source system",
    category: "Core",
    definition: "The authoritative baseline dataset representing the trusted origin state prior to migration or transformation.",
    example: "Legacy billing table export SRC_ORDERS_2026.csv.",
    whyReconForgeCares: "Source A serves as the reference truth when highlighting missing Target rows or computing numeric variances (Target - Source).",
  },
  {
    id: "g-target",
    term: "Target system",
    category: "Core",
    definition: "The newly migrated, converted, or loaded dataset being verified against the Source baseline.",
    example: "Cloud export TGT_ORDERS_2026.csv generated after your ETL pipeline finished.",
    whyReconForgeCares: "Target B is checked for missing keys, extra keys, duplicate rows, schema drift, and column value mismatches.",
  },
  {
    id: "g-pk",
    term: "Primary key",
    category: "Keys & Matching",
    definition: "One column that uniquely identifies every logical record in both Source and Target regardless of physical row order.",
    example: "ORDER_ID = ORD-10023.",
    whyReconForgeCares: "ReconForge matches Source row #412 to Target row #89 using the primary key—never by brittle physical CSV line number.",
  },
  {
    id: "g-composite-key",
    term: "Composite key",
    category: "Keys & Matching",
    definition: "Two or more columns combined together to identify each record uniquely when no single column is unique alone.",
    example: "INVOICE_ID + LINE_NUM (since one invoice has multiple line items).",
    whyReconForgeCares: "Prevents false duplicate-key errors on child detail tables during Step 3 / Step 4 configuration.",
  },
  {
    id: "g-dup-key",
    term: "Duplicate key",
    category: "Keys & Matching",
    definition: "A primary key value that appears two or more times within the same dataset.",
    example: "UID 102 appearing twice in Source A.",
    whyReconForgeCares: "Ambiguous duplicate rows make 1-to-1 equality unreliable; ReconForge isolates duplicates under DUPLICATE_IN_SOURCE_A or DUPLICATE_IN_TARGET_B according to your dup_mode.",
  },
  {
    id: "g-null",
    term: "Null",
    category: "Keys & Matching",
    definition: "An intentionally absent or unknown database value (neither zero nor text).",
    example: "DISCOUNT_AMOUNT is NULL when no discount applies.",
    whyReconForgeCares: "ReconForge never joins two NULL primary keys together as a match, protecting you from false positive alignments.",
  },
  {
    id: "g-empty",
    term: "Empty value",
    category: "Keys & Matching",
    definition: "A zero-length text string (\"\") stored inside a column.",
    example: "NOTES column exported as empty CSV field ,, between commas.",
    whyReconForgeCares: "Some extract tools export NULL as \"\" or \"NaN\"; ReconForge's normalization lets you treat empty/NaN consistently or keep them distinct.",
  },
  {
    id: "g-normalization",
    term: "Normalization",
    category: "Rules & Precision",
    definition: "Converting equivalent surface formatting differences (like whitespace, casing, date formats, or True/Yes booleans) into a canonical value before comparison.",
    example: "Matching \"2026-11-24\" with \"11/24/2026\" when Normalize Dates is enabled.",
    whyReconForgeCares: "Separates harmless regional formatting changes from real business-data corruption without altering original files.",
  },
  {
    id: "g-schema-drift",
    term: "Schema drift",
    category: "Rules & Precision",
    definition: "Structural differences between Source and Target columns, such as added, missing, or renamed columns.",
    example: "Target includes EXTRA_AUDIT_FLAG while Source omits it.",
    whyReconForgeCares: "Surfaces unexpected pipeline schema changes cleanly in Step 3 and Tab 4 (Schema & Exports) while allowing explicit Column Mapping.",
  },
  {
    id: "g-mismatch",
    term: "Data mismatch",
    category: "Core",
    definition: "A record whose primary key exists in both Source and Target, yet one or more non-key values differ beyond configured tolerances (VALUE_MISMATCH).",
    example: "Order ORD-44 shows $100.00 in Source vs $118.00 in Target.",
    whyReconForgeCares: "Every VALUE_MISMATCH cell is highlighted in red inside Excel Preview and profiled inside Drift Diagnostics.",
  },
  {
    id: "g-missing-rec",
    term: "Missing record",
    category: "Core",
    definition: "A record present in Source A whose primary key cannot be found in Target B (ONLY_IN_SRC).",
    example: "Customer #79 exported from legacy DB but dropped before Target load.",
    whyReconForgeCares: "Missing records represent direct data loss during migration and immediately fail strict completeness checks.",
  },
  {
    id: "g-extra-rec",
    term: "Extra record",
    category: "Core",
    definition: "A record present in Target B whose primary key does not exist in Source A (ONLY_IN_TGT).",
    example: "A test or stale record left in the Target staging table prior to load.",
    whyReconForgeCares: "Detects unpurged staging data or unexpected duplicate inserts introduced by ETL retries.",
  },
  {
    id: "g-abs-tol",
    term: "Absolute tolerance",
    category: "Rules & Precision",
    definition: "The maximum fixed numeric difference permitted between two numbers while still counting them as equal.",
    example: "abs_tol = 0.01 treats $100.00 and $100.01 as a match.",
    whyReconForgeCares: "Handles legitimate 1-cent rounding without hiding material dollar errors. Evaluated in high-precision DECIMAL(38,18).",
  },
  {
    id: "g-rel-tol",
    term: "Relative tolerance",
    category: "Rules & Precision",
    definition: "A proportional percentage ratio tolerance scaled by the magnitude of the number being compared.",
    example: "rel_tol = 0.001 permits a 0.1% variance across large totals.",
    whyReconForgeCares: "Helpful for floating-point scientific or FX-converted metrics where scale varies widely across rows.",
  },
  {
    id: "g-control-total",
    term: "Control total",
    category: "Rules & Precision",
    definition: "Dataset-wide numeric sums, distinct key counts, null counts, min/max bounds, and total row counts compared between Source and Target.",
    example: "Total Source GROSS_AMOUNT = $1,420,500.00 vs Target = $1,420,450.00 (-$50.00 variance).",
    whyReconForgeCares: "Confirms overall financial completeness in Tab 3 (Control Totals)—paired with row-level diffing so offsetting +/- errors never hide.",
  },
  {
    id: "g-match-rate",
    term: "Match rate",
    category: "Core",
    definition: "ReconForge's Unique-Key Match Rate %: matched unique keys divided by total evaluated unique keys (matched + mismatched + orphans).",
    example: "90 matched keys out of 100 evaluated keys = 90.00% Unique-Key Match Rate.",
    whyReconForgeCares: "Distinct from Key Alignment Rate (presence of keys) and Run Success Rate (completed runs without engine failure).",
  },
  {
    id: "g-record-count",
    term: "Record count",
    category: "Core",
    definition: "Total rows ingested from each input file excluding header lines and unrecoverable malformed lines.",
    example: "Source 1,000,000 rows vs Target 1,000,000 rows.",
    whyReconForgeCares: "Necessary first sanity check, though never sufficient alone to prove accuracy.",
  },
  {
    id: "g-dtype",
    term: "Data type",
    category: "Rules & Precision",
    definition: "Inferred column representation such as STR, DECIMAL, INT, DATE, or BOOLEAN.",
    example: "ORDER_AMOUNT inferred as DECIMAL vs NOTES inferred as STR.",
    whyReconForgeCares: "ReconForge only computes numeric sums on genuinely numeric columns and warns if Source vs Target schemas diverge.",
  },
  {
    id: "g-pairing",
    term: "Filename pairing",
    category: "Keys & Matching",
    definition: "Matching each file in a Source folder to its corresponding Target counterpart by normalized business stem after stripping prefixes, UUIDs, and timestamps.",
    example: "SRC_CUSTOMER_2026.csv paired to TGT_CUSTOMER_2026.csv.",
    whyReconForgeCares: "Enables automated multi-table batch runs without manually renaming source exports.",
  },
  {
    id: "g-disk-spill",
    term: "Disk spilling",
    category: "Execution & System",
    definition: "DuckDB automatically offloading temporary sort/join buffers from RAM to scratch disk during large dataset runs.",
    example: "Reconciling 2M+ rows safely inside an 8 GB RAM workstation without crashing.",
    whyReconForgeCares: "Keeps memory consumption predictable on desktop hardware; stale spill directories (>2h) are safely cleaned by Refresh Cache when idle.",
  },
  {
    id: "g-run-id",
    term: "Run ID",
    category: "Execution & System",
    definition: "An immutable, unique execution identifier (e.g. run_20261216_221419_09f1177e96) bound to its own folder, browser URL /validation-runs/<run_id>, and SQLite record.",
    example: "Run A and Redo Run B always receive distinct Run IDs.",
    whyReconForgeCares: "Guarantees zero cross-run contamination, accurate URL addressing, and complete audit lineage.",
  },
  {
    id: "g-artifact",
    term: "Artifact",
    category: "Execution & System",
    definition: "A generated output file saved strictly under a run's isolated output directory (Excel report, Master batch workbook, Parquet diffs, CSV.GZ, JSON summary, Audit HTML, log).",
    example: "Orders_recon_report.xlsx downloadable from Schema & Exports.",
    whyReconForgeCares: "Every download is authorized strictly by run_id + artifact_id rather than exposed file paths.",
  },
  {
    id: "g-cache-invalidation",
    term: "Cache invalidation",
    category: "Execution & System",
    definition: "Triggering Refresh Cache so UI state re-queries live SQLite/API records with Cache-Control: no-store and prunes eligible stale scratch directories.",
    example: "Clicking Refresh Cache in the top bar after external updates complete.",
    whyReconForgeCares: "Refreshes stale UI views safely while guaranteeing persistent history, saved profiles, artifacts, auth, and active runs stay untouched.",
  },
  {
    id: "g-pii-mask",
    term: "PII masking",
    category: "Rules & Precision",
    definition: "Redacting sensitive columns (e.g. emails, phone numbers, SSNs) in API diff responses, previews, and exported Excel/HTML reports while keeping exact underlying matching intact.",
    example: "contact.private@example.org rendered as c***g (len=27).",
    whyReconForgeCares: "Allows reconciliation of customer tables while keeping shareable sign-off reports free of raw personal data.",
  },
];

export const TROUBLESHOOTING_ITEMS: TroubleshootingItem[] = [
  // 1. Input Problems
  {
    id: "ts-src-missing",
    category: "Input Problems",
    title: "Source file not found",
    symptom: "Setup banner or preflight alert states the Source path does not exist or cannot be resolved.",
    meaning: "The specified path points to a deleted, renamed, or mistyped file, or lacks read permission.",
    causes: [
      "Typo in a manually typed path.",
      "File was moved or archived by an external process.",
      "Removable/network drive is currently disconnected.",
    ],
    investigate: [
      "Click Browse File (Native Windows Explorer) to pick the live file directly.",
      "Verify the file still exists in Windows Explorer.",
    ],
    safeFix: [
      "Re-select the file using Browse File so a fresh authorized filesystem grant is issued.",
    ],
    doNotDo: "Do not rename or edit historical run records or modify backend SQLite files.",
    captureForSupport: "Copy the exact error text from setup-error-banner and check whether native_picker_available is true in Settings.",
    relatedModuleId: "module-b",
    keywords: ["source file not found", "missing input", "unavailable"],
  },
  {
    id: "ts-tgt-missing",
    category: "Input Problems",
    title: "Target file not found",
    symptom: "Inspection or execution reports Target path unavailable.",
    meaning: "ReconForge cannot locate the migrated Target file at the provided path.",
    causes: [
      "ETL export job has not finished writing the Target file yet.",
      "File extension or timestamp changed since the last validation.",
    ],
    investigate: [
      "Check Windows Explorer to confirm ETL output completed and is no longer locked.",
    ],
    safeFix: [
      "Select the completed Target file cleanly with Browse File.",
      "For Redo Validation on a newer filename, use Review Configuration or start a New Validation.",
    ],
    doNotDo: "Do not point to partial temporary .tmp export files.",
    captureForSupport: "Target filename and mode shown in Step 2.",
    relatedModuleId: "module-b",
    keywords: ["target file not found", "missing target"],
  },
  {
    id: "ts-unsupported-fmt",
    category: "Input Problems",
    title: "File format unsupported or malformed",
    symptom: "Inspection warns of unsupported extension or delimiter/header ambiguity.",
    meaning: "Input file is outside supported formats (CSV, TSV, TXT, XLSX/XLSM/XLS, Parquet, JSON/JSONL, GZ/ZST) or uses unusual delimiters.",
    causes: [
      "Binary proprietary format (.xlsb, .pdf, .docx) or corrupted archive.",
      "Custom delimiter (e.g. semicolon or pipe) needing explicit override.",
    ],
    investigate: [
      "Inspect the detected Format, Encoding, and Delimiter in Step 3.",
    ],
    safeFix: [
      "Export data as standard UTF-8 CSV, Parquet, or Excel .xlsx.",
      "Configure explicit header or delimiter overrides in Validation Rules.",
    ],
    doNotDo: "Do not force binary documents through CSV ingestion.",
    captureForSupport: "Inspection panel format/encoding lines and header warnings.",
    relatedModuleId: "module-b",
    keywords: ["file format unsupported", "encoding", "delimiter", "headerless"],
  },
  {
    id: "ts-folder-access",
    category: "Input Problems",
    title: "Cannot access folder / Permission rejected",
    symptom: "HTTP 403 or filesystem security banner rejecting an unauthorized root or symlink escape.",
    meaning: "Security boundaries only allow workspace directories, configured RECONFORGE_ALLOWED_ROOTS, or folders explicitly picked via the native Windows picker.",
    causes: [
      "Typing a path outside authorized locations directly into the text box instead of using Browse Folder.",
      "Path traverses through a symlink pointing outside allowed bounds.",
    ],
    investigate: [
      "Open Settings & Appearance -> Authorised Input Locations to review active grants.",
    ],
    safeFix: [
      "Use Browse Folder / Browse File to authorize the desired local folder explicitly without restarting.",
    ],
    doNotDo: "Do not disable path security checks or copy sensitive production files into temporary OS folders.",
    captureForSupport: "Exact error code from setup banner and active role shown in Settings.",
    relatedModuleId: "module-b",
    keywords: ["cannot access folder", "permission", "allowed_roots", "symlink"],
  },
  {
    id: "ts-no-files",
    category: "Input Problems",
    title: "No files discovered in folder or shards",
    symptom: "Bulk Folder or Multi-Shard inspection returns 0 discovered input files.",
    meaning: "Selected folder contains no supported data extensions matching your specification.",
    causes: [
      "Selected parent directory instead of the extract leaf folder (or wrong glob pattern like *.csv).",
      "Files have non-data extensions.",
    ],
    investigate: [
      "Verify folder contents in Explorer and inspect glob wildcard syntax for Multi-Shard Merge.",
    ],
    safeFix: [
      "Select the directory containing supported data files or refine your semicolon/glob shard pattern.",
    ],
    doNotDo: "Do not assume subdirectories are valid unless supported files exist inside them.",
    captureForSupport: "Selected mode and folder/glob notice displayed in Step 3.",
    relatedModuleId: "module-d",
    keywords: ["no files discovered", "empty folder", "shards"],
  },
  {
    id: "ts-zero-pairs",
    category: "Input Problems",
    title: "Zero unambiguous file pairs matched",
    symptom: "Validation Setup Notice reports 0 auto-paired feeds while listing Source and Target files.",
    meaning: "Filenames differ by custom prefixes, environment tags, UUIDs, timestamps, or completely unrelated names, and ReconForge refuses to guess blindly.",
    causes: [
      "Custom archive prefix (e.g. McLiveboard_archives_...) or boundary environment identifier (aws_ vs gcp_).",
      "Different naming conventions between legacy and cloud extracts.",
    ],
    investigate: [
      "Inspect normalized keys shown inside the Bulk Folder Pairing table in Step 3.",
    ],
    safeFix: [
      "Add custom prefix tokens (e.g. McLiveboard_archives) or environment aliases in Step 2 and re-inspect.",
      "Or use Suggested matches / 1-to-1 Target dropdowns in Step 3 directly—no file renaming needed.",
    ],
    doNotDo: "Do not rename original Source or Target files just to force matching, and never rely on alphabetical order.",
    captureForSupport: "Normalized source/target key diagnostics shown in Step 3 pairing table.",
    relatedModuleId: "module-d",
    keywords: ["zero file pairs", "zero unambiguous", "mcliveboard", "prefix"],
  },
  {
    id: "ts-ambiguous-pairing",
    category: "Input Problems",
    title: "Ambiguous file pairing / Requires review",
    symptom: "Pairing status shows NEEDS_REVIEW or AMBIGUOUS_STEM_COLLISION.",
    meaning: "Two or more candidate files share similar normalized stems (e.g. multiple snapshot timestamps in the same folder).",
    causes: [
      "Multiple historical extracts stored in the same directory.",
    ],
    investigate: [
      "Review candidate alternatives in the Step 3 pairing table.",
    ],
    safeFix: [
      "Explicitly pick the intended Target file per Source row or exclude stale snapshots from the batch.",
    ],
    doNotDo: "Do not suppress ambiguity alerts without confirming which snapshot belongs to the UAT wave.",
    captureForSupport: "Ambiguous pair feed names and candidate filenames.",
    relatedModuleId: "module-d",
    keywords: ["ambiguous file pairing", "needs review", "stem collision"],
  },
  {
    id: "ts-dup-assign",
    category: "Input Problems",
    title: "Duplicate Target assignment detected",
    symptom: "Launch button is blocked with a 1-to-1 conflict alert naming a Target file.",
    meaning: "Two included Source rows currently point to the exact same Target file.",
    causes: [
      "Manually selecting a Target file that is already claimed by another active Source feed.",
    ],
    investigate: [
      "Check highlighted conflict rows in Step 3's pairing table.",
    ],
    safeFix: [
      "Assign a unique Target file to each included Source file or uncheck the extra Source row.",
    ],
    doNotDo: "Do not attempt to force duplicate targets through API overrides.",
    captureForSupport: "Conflict notice showing the duplicate claimed target filename.",
    relatedModuleId: "module-d",
    keywords: ["duplicate assignment", "one-to-one", "conflict"],
  },
  // 2. Primary-Key Problems
  {
    id: "ts-no-pk",
    category: "Primary-Key Problems",
    title: "No unique single-column candidate key found",
    symptom: "Primary Key Candidates table lists low uniqueness (<100%) across individual columns.",
    meaning: "No single column identifies every record uniquely (common on line-item or ledger detail tables).",
    causes: [
      "Detail rows repeat header IDs (e.g. multiple lines per ORDER_ID).",
      "Table contains genuine duplicate exports.",
    ],
    investigate: [
      "Check multi-column candidate suggestions or review column cardinality in Step 3.",
    ],
    safeFix: [
      "Specify a comma-separated Composite Key (e.g. INVOICE_ID, LINE_NUM) in Step 4 and verify.",
    ],
    doNotDo: "Do not pick a sequential row counter or volatile timestamp if Source and Target order differ.",
    captureForSupport: "Top candidate uniqueness % shown in Step 3.",
    relatedModuleId: "module-c",
    keywords: ["no candidate key", "composite key needed", "uniqueness"],
  },
  {
    id: "ts-dup-src",
    category: "Primary-Key Problems",
    title: "Selected key is duplicated in Source_A (DUPLICATE_IN_SOURCE_A)",
    symptom: "Results report DUPLICATE_IN_SOURCE_A count > 0 or pair fails under dup_mode='error'.",
    meaning: "The selected primary key occurred multiple times in Source A (for example UID 102 appearing twice).",
    causes: [
      "Selected column is not truly unique at Source granularity (e.g. Customer_ID on an Orders table).",
      "Source extract query omitted DISTINCT or joined a 1-to-many child table.",
    ],
    investigate: [
      "Filter Excel Preview by DUPLICATE_IN_SOURCE_A to inspect duplicated keys.",
    ],
    safeFix: [
      "Choose a finer or Composite Key, or intentionally choose multiset (1-to-1) duplicate mode only if repeated keys are expected.",
    ],
    doNotDo: "Do not ignore Source duplicates silently under dup_mode='first' without verifying which rows were excluded.",
    captureForSupport: "Sample duplicate keys from Excel Preview and active dup_mode setting.",
    relatedModuleId: "module-c",
    keywords: ["duplicate in source", "duplicate_in_source_a", "dup_mode"],
  },
  {
    id: "ts-dup-tgt",
    category: "Primary-Key Problems",
    title: "Selected key is duplicated in Target_B (DUPLICATE_IN_TARGET_B)",
    symptom: "Results report DUPLICATE_IN_TARGET_B rows after Target migration.",
    meaning: "Target B contains two or more rows sharing the same primary key (e.g. UID 103 twice).",
    causes: [
      "Migration ETL job ran twice without idempotent upsert/deduplication.",
      "Target table lacked a unique constraint.",
    ],
    investigate: [
      "Filter Excel Preview by DUPLICATE_IN_TARGET_B and inspect Control Totals row counts.",
    ],
    safeFix: [
      "Report the duplicate insert defect to the migration engineering team, then Redo Validation after deduplicating Target.",
    ],
    doNotDo: "Do not change rules to hide genuine duplicate Target loads unless duplicate rows are business-valid.",
    captureForSupport: "Run ID, Target filename, and DUPLICATE_IN_TARGET_B count.",
    relatedModuleId: "module-c",
    keywords: ["duplicate in target", "duplicate_in_target_b"],
  },
  {
    id: "ts-null-pk",
    category: "Primary-Key Problems",
    title: "Key contains null or blank values",
    symptom: "Results report INVALID_KEY_IN_SOURCE_A or INVALID_KEY_IN_TARGET_B rows.",
    meaning: "One or more rows have NULL or empty values in a selected key column and cannot be matched safely.",
    causes: [
      "Optional/nullable column chosen as key.",
      "Trailing blank CSV lines or malformed delimiter rows.",
    ],
    investigate: [
      "Open Excel Preview filtering INVALID_KEY statuses and review Schema/Control Totals null counts.",
    ],
    safeFix: [
      "Pick a mandatory NOT-NULL identifier column or clean malformed blank lines upstream.",
    ],
    doNotDo: "Do not expect NULL keys to match against other NULL keys.",
    captureForSupport: "Invalid key counts shown in Control Totals.",
    relatedModuleId: "module-c",
    keywords: ["null values", "invalid_key", "null primary key"],
  },
  {
    id: "ts-key-mismatch",
    category: "Primary-Key Problems",
    title: "High ONLY_IN_SRC & ONLY_IN_TGT despite identical row counts",
    symptom: "Match rate drops near 0% while Source rows equal Target rows.",
    meaning: "Key values are formatted differently across systems (e.g. leading zeros stripped \"00123\" vs \"123\", casing, or wrong column chosen).",
    causes: [
      "Numeric IDs vs zero-padded string IDs.",
      "Chosen key column renamed or transformed in Target.",
    ],
    investigate: [
      "Compare key strings side-by-side in Horizontal Excel Preview (ONLY_IN_SRC vs ONLY_IN_TGT).",
    ],
    safeFix: [
      "Align formatting upstream, check Case Sensitivity rule, or configure Column Mapping if header names differ.",
    ],
    doNotDo: "Do not weaken tolerances trying to fix unaligned keys.",
    captureForSupport: "Sample Source vs Target key formats from Excel Preview.",
    relatedModuleId: "module-c",
    keywords: ["key mismatch", "leading zeros", "only_in_src", "only_in_tgt"],
  },
  // 3. Validation Problems
  {
    id: "ts-val-failed",
    category: "Validation Problems",
    title: "Validation failed (ERROR)",
    symptom: "Run status becomes FAILED / ERROR with an Execution Notice banner in Run Summary.",
    meaning: "An engine error, file read failure, strict short-row/duplicate failure, or integrity violation stopped the run cleanly.",
    causes: [
      "Missing column referenced in key_columns or col_map.",
      "Strict dup_mode='error' or short_row_policy='error' triggered.",
      "Input file modified mid-run.",
    ],
    investigate: [
      "Read the Execution Notice banner inside Run Summary and download execution_log from Schema & Exports.",
    ],
    safeFix: [
      "Correct the rule/column mismatch via Rule Studio or Redo Validation -> Review Configuration.",
    ],
    doNotDo: "Do not treat a FAILED run as a clean zero-mismatch PASS.",
    captureForSupport: "Run ID, Execution Notice message, and downloaded execution log.",
    relatedModuleId: "module-e",
    keywords: ["validation failed", "error", "execution notice"],
  },
  {
    id: "ts-val-interrupted",
    category: "Validation Problems",
    title: "Validation interrupted / Cancelled",
    symptom: "Run status shows INTERRUPTED or CANCELLED.",
    meaning: "Backend server stopped while the run was active (INTERRUPTED during crash recovery) or operator clicked Cancel Run.",
    causes: [
      "Windows reboot, terminal closed, or explicit Cancel Run action.",
    ],
    investigate: [
      "Check Run Summary timestamps and completed pair counts.",
    ],
    safeFix: [
      "Click Redo Validation to execute a clean, complete isolated run from scratch.",
    ],
    doNotDo: "Do not attempt to resume or patch partial temporary artifacts manually.",
    captureForSupport: "Run ID and lifecycle state.",
    relatedModuleId: "module-e",
    keywords: ["interrupted", "cancelled", "cancel run", "recovery"],
  },
  {
    id: "ts-val-running",
    category: "Validation Problems",
    title: "Validation still running / Active progress",
    symptom: "Status stays RUNNING or QUEUED for a large multi-million-row batch.",
    meaning: "DuckDB worker threads are actively streaming/spilling and sorting datasets.",
    causes: [
      "Large dataset >1M rows spilling to disk or multiple pairs queued under parallel_jobs.",
    ],
    investigate: [
      "Watch live WebSocket progress %, rows/sec throughput, and active phase in Run Summary.",
    ],
    safeFix: [
      "Allow execution to finish—closing the browser tab will NOT corrupt or stop the backend run; reopen anytime from History & Trends.",
    ],
    doNotDo: "Do not click Refresh Cache expecting it to speed up a running calculation, and do not kill uvicorn while a run executes.",
    captureForSupport: "Run ID, phase label, and elapsed seconds.",
    relatedModuleId: "module-e",
    keywords: ["still running", "queued", "slow", "million rows"],
  },
  {
    id: "ts-disk-space",
    category: "Validation Problems",
    title: "Disk space insufficient / Readiness 503",
    symptom: "Health/ready banner warns of low disk capacity.",
    meaning: "Free space under data_root or runs_root fell below configured min_free_disk_mb.",
    causes: [
      "Large temporary files or accumulated old run artifacts filling the drive.",
    ],
    investigate: [
      "Check free disk space on your workstation drive; run Refresh Cache when idle to clean >2h orphaned temp spill folders.",
    ],
    safeFix: [
      "Free space on the workstation volume or archive older exported run folders intentionally after sign-off.",
    ],
    doNotDo: "Do not delete active run directories or reconforge.db while ReconForge is running.",
    captureForSupport: "/api/ready JSON check values.",
    relatedModuleId: "module-e",
    keywords: ["disk space", "503", "spill", "min_free_disk_mb"],
  },
  {
    id: "ts-mid-run-modified",
    category: "Validation Problems",
    title: "Input changed during execution (RUN_INPUT_MODIFIED_WARNING)",
    symptom: "Run fails with 'Input file(s) modified during execution; results invalidated'.",
    meaning: "Post-run SHA-256 checksum verification detected that Source or Target changed on disk while ReconForge was computing.",
    causes: [
      "An automated ETL job overwrote the input CSV mid-validation.",
    ],
    investigate: [
      "Confirm upstream extract jobs have completely stopped writing files.",
    ],
    safeFix: [
      "Wait until exports stabilize, then use Redo Validation -> Start Fresh Validation.",
    ],
    doNotDo: "Never trust mixed-version output from an active writer.",
    captureForSupport: "Run ID and modified filename list in Execution Notice.",
    relatedModuleId: "module-e",
    keywords: ["input changed during execution", "sha-256", "modified during"],
  },
  {
    id: "ts-perms-changed",
    category: "Validation Problems",
    title: "File permissions changed before Redo",
    symptom: "Redo preflight reports blockers or unauthorized path error.",
    meaning: "Previously selected grant was revoked in Settings or OS permissions/drive changed.",
    causes: [
      "User revoked grant in Authorised Input Locations or restarted without persistent file access.",
    ],
    investigate: [
      "Click Review Configuration inside the Redo modal or check Settings -> Authorised Input Locations.",
    ],
    safeFix: [
      "Re-authorize the file or directory via Browse File / Browse Folder.",
    ],
    doNotDo: "Do not weaken auth tokens or expose non-loopback network ports without TLS.",
    captureForSupport: "Blocker text inside Redo modal.",
    relatedModuleId: "module-e",
    keywords: ["permissions changed", "redo blocked", "grant revoked"],
  },
  {
    id: "ts-run-not-loaded",
    category: "Validation Problems",
    title: "Run could not be loaded (404 / Not Found)",
    symptom: "Navigating directly to /validation-runs/<id> shows an error card.",
    meaning: "Requested Run ID does not exist in the active SQLite database or authentication session is required.",
    causes: [
      "Typo in Run ID URL, database switched in environment, or unauthenticated session expired.",
    ],
    investigate: [
      "Verify the Run ID appears under History & Trends.",
    ],
    safeFix: [
      "Open the run directly from History & Trends, or sign in if token mode is active.",
    ],
    doNotDo: "Do not craft synthetic Run IDs manually in the address bar.",
    captureForSupport: "URL path and HTTP status code.",
    relatedModuleId: "module-f",
    keywords: ["run could not be loaded", "404", "direct run url"],
  },
  // 4. Results Problems
  {
    id: "ts-wb-missing",
    category: "Results Problems",
    title: "Workbook missing / Not generated for this pair",
    symptom: "Excel Preview displays 'Excel Workbook Not Generated for This Pair'.",
    meaning: "The pair ended in ERROR before workbook export or an external cleanup deleted the file.",
    causes: [
      "Pair encountered ingestion error or was cancelled mid-run.",
    ],
    investigate: [
      "Check pair status in the Feed Scope scorecard and review Schema & Exports artifact list.",
    ],
    safeFix: [
      "Review the Error notice / execution log, resolve the root issue, and click Redo Validation.",
    ],
    doNotDo: "Do not assume an empty preview means zero discrepancies if the pair status is ERROR.",
    captureForSupport: "Run ID and pair index.",
    relatedModuleId: "module-f",
    keywords: ["workbook missing", "failed to generate", "pair preview unavailable"],
  },
  {
    id: "ts-diag-insufficient",
    category: "Results Problems",
    title: "Diagnostic evidence insufficient (INSUFFICIENT_EVIDENCE)",
    symptom: "Drift Diagnostics shows 'Insufficient Evidence — Only N mismatching row(s) observed; minimum 5 required'.",
    meaning: "Values truly differed, but fewer than 5 mismatched rows exist—too few for ReconForge to claim a reliable mathematical pattern like constant multiplier.",
    causes: [
      "1 to 4 isolated data typos or sporadic rounding deltas.",
    ],
    investigate: [
      "Click 'Inspect in Excel Preview' directly inside the diagnostic card to view the exact mismatched cells.",
    ],
    safeFix: [
      "Inspect the individual differing rows manually in Excel Preview.",
    ],
    doNotDo: "Do NOT mistake 'Insufficient Evidence' for 'Zero Mismatches'—rows still failed reconciliation!",
    captureForSupport: "Exact example transform shown inside the diagnostic card.",
    relatedModuleId: "module-f",
    keywords: ["diagnostic evidence insufficient", "minimum 5", "insufficient_evidence"],
  },
  {
    id: "ts-totals-unavail",
    category: "Results Problems",
    title: "Control totals show N/A for sum columns",
    symptom: "Source Sum and Target Sum display N/A in Control Totals.",
    meaning: "That column was inferred as non-numeric (e.g. text/date/boolean) so numeric summation is intentionally omitted.",
    causes: [
      "String values like notes or codes cannot be summed meaningfully, or currency symbols prevented numeric type inference.",
    ],
    investigate: [
      "Check the Type column (`TEXT / NON-NUM` vs `NUMERIC`) in Control Totals.",
    ],
    safeFix: [
      "Use Distinct and Null counts for text columns, or clean currency symbols upstream if numeric summation is required.",
    ],
    doNotDo: "Do not fabricate sums across string fields.",
    captureForSupport: "Column name and inferred type shown in Control Totals.",
    relatedModuleId: "module-f",
    keywords: ["control totals unavailable", "n/a", "non-numeric"],
  },
  {
    id: "ts-export-failed",
    category: "Results Problems",
    title: "Export / Artifact download failed",
    symptom: "Clicking a download button in Schema & Exports returns 403/404 or interrupted file.",
    meaning: "Session token expired, artifact file was removed from runs_root, or browser blocked file save.",
    causes: [
      "Auth session timed out in token mode, or backend stopped locally.",
    ],
    investigate: [
      "Verify backend indicator shows Ready in the top header and verify session role.",
    ],
    safeFix: [
      "Sign back in if needed, click Refresh Cache, and retry downloading from Schema & Exports.",
    ],
    doNotDo: "Do not bypass download endpoints by guessing internal host paths.",
    captureForSupport: "Artifact filename and HTTP response status.",
    relatedModuleId: "module-f",
    keywords: ["export failed", "download failed", "artifact"],
  },
  // 5. Cache & Navigation
  {
    id: "ts-dash-outdated",
    category: "Cache & Navigation",
    title: "Dashboard appears outdated or recent run not visible",
    symptom: "Another tab started/finished a run, yet an already-open Overview or History tab shows older counts.",
    meaning: "Another browser tab mutated SQLite history without triggering a manual reload in this idle tab.",
    causes: [
      "Working across multiple independent browser tabs.",
    ],
    investigate: [
      "Check Ready status indicator in top bar.",
    ],
    safeFix: [
      "Click Refresh Cache in the top bar (or Refresh inside History & Trends) to pull fresh persisted data cleanly.",
    ],
    doNotDo: "Do not clear browser site data unnecessarily (Refresh Cache preserves preferences & active runs).",
    captureForSupport: "Last Refreshed timestamp in Settings -> Application Cache & Fresh State.",
    relatedModuleId: "module-e",
    keywords: ["dashboard appears outdated", "recent run not visible", "results appear stale", "refresh cache"],
  },
  {
    id: "ts-popup-blocked",
    category: "Cache & Navigation",
    title: "Browser blocked the new validation tab",
    symptom: "Amber banner at bottom-right says 'Pop-up blocked for ...' with Open Results button.",
    meaning: "Browser pop-up settings blocked opening `/validation-runs/<run_id>` automatically in a new tab.",
    causes: [
      "Strict pop-up blocker settings in Chrome/Edge.",
    ],
    investigate: [
      "Check browser address bar pop-up icon.",
    ],
    safeFix: [
      "Click the explicit Open Results button in the banner (opens in a new tab via user click) or click Open Here to inspect in the current tab, and optionally allow pop-ups for http://127.0.0.1.",
    ],
    doNotDo: "Do not re-submit the exact same validation repeatedly—the run was already started cleanly.",
    captureForSupport: "Run ID displayed in the banner.",
    relatedModuleId: "module-f",
    keywords: ["browser blocked", "popup", "new tab", "open results"],
  },
  {
    id: "ts-cache-partial",
    category: "Cache & Navigation",
    title: "Cache refresh skipped cleanup while active runs execute",
    symptom: "Refresh Cache reports scratch cleanup skipped because active runs are in progress.",
    meaning: "Safety guard protected running DuckDB spill directories from deletion while a job was active.",
    causes: [
      "Another validation is currently RUNNING or QUEUED.",
    ],
    investigate: [
      "Check Overview -> Active Validations for running jobs.",
    ],
    safeFix: [
      "Frontend queries still refreshed cleanly. Run Refresh Cache again after active jobs complete if you wish to prune >2h old scratch folders.",
    ],
    doNotDo: "Do not manually delete temp folders while any run is RUNNING.",
    captureForSupport: "Message and Active runs preserved count inside Settings -> Application Cache & Fresh State.",
    relatedModuleId: "module-e",
    keywords: ["cache refresh partially failed", "skipped", "active runs preserved"],
  },
];

export const QUIZ_QUESTIONS: QuizQuestion[] = [
  {
    id: "q-row-count",
    moduleId: "module-a",
    question: "Source and Target both have exactly 100,000 rows. Does that prove the migration succeeded?",
    options: [
      "Yes — identical row counts guarantee accurate data.",
      "No — values can still differ, rows may be swapped or missing/extra keys can offset to 100,000.",
      "Yes, as long as file sizes in bytes are within 5%.",
    ],
    correctIndex: 1,
    explanation: "Matching record counts only check volume. A file with 50 missing records and 50 accidental duplicates still totals 100,000 rows while failing key and value reconciliation.",
  },
  {
    id: "q-pk-why",
    moduleId: "module-c",
    question: "Why does ReconForge align rows using a Primary Key instead of comparing CSV line 1 to line 1?",
    options: [
      "Cloud exports frequently reorder rows; primary keys match the exact logical record regardless of row order.",
      "Line-by-line comparison cannot read numbers.",
      "Primary keys compress CSV files faster.",
    ],
    correctIndex: 0,
    explanation: "Cloud databases (like BigQuery or Snowflake) rarely preserve legacy extract sorting. Primary keys match each logical entity reliably across different row orders.",
  },
  {
    id: "q-dup-src",
    moduleId: "module-c",
    question: "What does `DUPLICATE_IN_SOURCE_A` tell you?",
    options: [
      "The file was uploaded twice in Browser storage.",
      "The chosen Primary Key value appeared two or more times inside your original Source dataset.",
      "Target is missing every row from Source.",
    ],
    correctIndex: 1,
    explanation: "DUPLICATE_IN_SOURCE_A means the Source dataset has repeated occurrences of the selected key (for example UID 102 appearing twice). Verify whether a composite key or Source fix is required.",
  },
  {
    id: "q-redo",
    moduleId: "module-e",
    question: "What happens when you trigger Redo Validation on Run A after fixing a Target CSV?",
    options: [
      "Run A's historical scorecard and workbook are overwritten in place.",
      "A brand-new Run B is executed from current disk files with a new Run ID and lineage back to Run A, leaving Run A untouched.",
      "ReconForge merges old diffs from Run A with new rows.",
    ],
    correctIndex: 1,
    explanation: "Redo Validation always preserves Run A immutably and executes a fresh Run B in its own directory and browser tab while recording rerun_of_run_id lineage.",
  },
  {
    id: "q-refresh-cache",
    moduleId: "module-e",
    question: "Does clicking Refresh Cache delete your saved validation profiles or past run reports?",
    options: [
      "Yes, it resets ReconForge completely.",
      "No — it only invalidates frontend query state cleanly and safely prunes stale (>2h) orphaned scratch dirs when idle.",
      "Yes, it cancels active runs and clears SQLite.",
    ],
    correctIndex: 1,
    explanation: "Refresh Cache strictly preserves SQLite run history, saved profiles, generated Excel/HTML/Parquet artifacts, auth state, active runs, and user source/target files.",
  },
  {
    id: "q-insufficient",
    moduleId: "module-f",
    question: "In Drift Diagnostics, what does 'Insufficient Evidence (minimum 5 required)' mean?",
    options: [
      "Zero differences exist; the dataset passed cleanly.",
      "1–4 mismatches genuinely occurred, which is too small a sample to infer a statistical pattern like constant multiplier.",
      "The workbook failed to export.",
    ],
    correctIndex: 1,
    explanation: "Rows still failed validation, so inspect those 1–4 rows directly in Excel Preview rather than ignoring them.",
  },
];

export const GUIDED_TOURS: GuidedTourDefinition[] = [
  {
    id: "tour-overview",
    title: "Overview Dashboard Tour",
    summary: "KPI cards, 7-day Validation Analytics, Attention Required, Pair Queue, Outcomes Gauge & Active Runs.",
    linkedModuleId: "module-a",
    steps: [
      {
        title: "Real Persisted KPI Cards",
        description: "These 4 cards summarize persisted SQLite totals: Total Validations, Succeeded, Failed, and Active. Clicking any card filters History & Trends.",
        targetTestId: "overview-kpi-total",
        navSection: "overview",
      },
      {
        title: "7-Day Analytics & Outcomes Gauge",
        description: "Track daily execution counts and run completion ratio (Succeeded / Completed Runs) without confusing run success with record match rate.",
        targetTestId: "validation-outcomes-gauge",
        navSection: "overview",
      },
      {
        title: "Attention Required & Pair Queue",
        description: "Surfaces actual unmatched bulk pairs, failed runs, or configuration issues needing operator action.",
        targetTestId: "attention-required-card",
        navSection: "overview",
      },
    ],
  },
  {
    id: "tour-setup",
    title: "5-Step New Validation Tour",
    summary: "Walk through Mode selection, Inputs, Inspection, Rules, and Review & Execute.",
    linkedModuleId: "module-b",
    steps: [
      {
        title: "Guided 5-Step Journey Bar",
        description: "Every new validation starts clean as an isolated draft across exactly five steps: Mode, Inputs, Inspect & Pair, Rules, and Review & Start.",
        targetTestId: "validation-stepper",
        navSection: "setup",
      },
      {
        title: "Select Source & Target Inputs",
        description: "Use native Windows Explorer Browse buttons or enter paths, plus optional Bulk Filename Prefixes to normalize system prefixes.",
        targetTestId: "wizard-section-2",
        navSection: "setup",
      },
      {
        title: "Review & Launch in New Tab",
        description: "Step 5 confirms your run scope, active pair count, keys, and rules before opening the dedicated run tab (/validation-runs/<id>).",
        targetTestId: "review-launch-card",
        navSection: "setup",
      },
    ],
  },
  {
    id: "tour-pk",
    title: "Primary-Key Selection Tour",
    summary: "Auto-PK discovery vs explicit composite keys and duplicate safeguards.",
    linkedModuleId: "module-c",
    steps: [
      {
        title: "Inspect Inputs & Discover Keys",
        description: "Running Step 3 profiles column schemas, encodings, row counts, and verifies full-data uniqueness across candidate primary keys.",
        targetTestId: "inspect-inputs-btn",
        navSection: "setup",
      },
      {
        title: "Primary Key & Duplicate Controls",
        description: "Leave keys empty for verified Auto-PK, specify comma-separated Composite Keys (e.g. ORDER_ID, LINE_NUM), and verify Duplicate Policy explicitly.",
        targetTestId: "step4-key-input",
        navSection: "setup",
      },
    ],
  },
  {
    id: "tour-pairing",
    title: "Bulk File Pairing Tour",
    summary: "How Bulk Folder Batch handles prefixes, UUIDs, and manual 1-to-1 assignments.",
    linkedModuleId: "module-d",
    steps: [
      {
        title: "Switch to Bulk Folder Batch",
        description: "Compare entire directories of Source & Target extracts with one configuration.",
        targetTestId: "mode-folder",
        navSection: "setup",
      },
      {
        title: "Strip Custom Prefixes & Aliases",
        description: "Add custom extract prefixes (e.g. McLiveboard_archives) or boundary environment aliases (aws, gcp) before scanning folders.",
        targetTestId: "pair-prefixes-input",
        navSection: "setup",
      },
    ],
  },
  {
    id: "tour-results",
    title: "Results Workspace & Excel Comparison Tour",
    summary: "Run/Input Summary, 4 segmented tabs, and Horizontal vs Vertical comparison inside a Run tab.",
    linkedModuleId: "module-f",
    steps: [
      {
        title: "Run-Scoped Tab Architecture",
        description: "Open any completed run from Validation Runs or History & Trends to launch `/validation-runs/<run_id>` in its own isolated browser tab containing Run Summary, Input Summary, and the 4 segmented tabs.",
        targetTestId: "nav-workspace",
        navSection: "workspace",
      },
      {
        title: "Excel Preview, Diagnostics, Totals & Schema/Exports",
        description: "Inside every run tab, toggle Horizontal (side-by-side) or Vertical (stacked) Source vs Target comparison aligned by key, switch to Generated Workbook, investigate Drift Diagnostics, Control Totals, and Schema & Exports.",
        targetTestId: "nav-history",
        navSection: "history",
      },
    ],
  },
  {
    id: "tour-redo-cache",
    title: "Redo Validation & Refresh Cache Tour",
    summary: "How to trigger Redo Validation safely and refresh frontend/scratch cache.",
    linkedModuleId: "module-e",
    steps: [
      {
        title: "Header Refresh Cache Action",
        description: "Click Refresh Cache anytime to re-fetch fresh state cleanly (no-store) and prune >2h orphaned temp spill folders without touching saved profiles or run history.",
        targetTestId: "refresh-cache-btn",
        navSection: "overview",
      },
      {
        title: "Redo From Run History or Run Tab",
        description: "Click Redo beside any terminal run in History & Trends (or Redo Validation inside its run tab) to run input preflight checks and launch an isolated rerun with preserved parent lineage.",
        targetTestId: "history-trends-page",
        navSection: "history",
      },
      {
        title: "Cache Management Status in Settings",
        description: "Inspect last refresh timestamps, cleaned temp folder counts, and preserved store assurances in Settings & Appearance.",
        targetTestId: "cache-management-section",
        navSection: "settings",
      },
    ],
  },
];

export const DOCUMENTATION_SYNC_CHECKLIST = [
  "Confirm New Validation wizard remains 5 steps (never document removed Step 6).",
  "Confirm Run Workspace sections match: Run Summary, Input Summary, and 4 segmented tabs (Excel Preview, Drift Diagnostics, Control Totals, Schema & Exports).",
  "Confirm per-run browser tab route `/validation-runs/<run_id>` matches frontend App.tsx and FastAPI SPA fallback.",
  "Confirm Refresh Cache documentation reflects actual no-store headers + >2h idle temp cleanup without claiming cross-run result cache deletion.",
  "Confirm tutorial chapters.json, WebVTT subtitles, video timestamps, and FALLBACK_CHAPTERS are synchronized after any script/UI update.",
];

export interface SearchResultItem {
  id: string;
  sourceType: "Module" | "Glossary" | "Troubleshooting" | "Tutorial Chapter";
  title: string;
  snippet: string;
  matchedKeyword: string;
  targetModuleId?: HelpModuleId;
  targetChapterId?: string;
}

export function searchHelpContent(query: string, chapters: TutorialChapter[]): SearchResultItem[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const results: SearchResultItem[] = [];

  for (const m of HELP_MODULES) {
    const kw = m.keywords.find((k) => k.toLowerCase().includes(q));
    if (m.title.toLowerCase().includes(q) || m.subtitle.toLowerCase().includes(q) || kw) {
      results.push({
        id: `mod-${m.id}`,
        sourceType: "Module",
        title: `${m.code}: ${m.title}`,
        snippet: m.subtitle,
        matchedKeyword: kw ?? q,
        targetModuleId: m.id,
      });
    }
  }

  for (const t of TROUBLESHOOTING_ITEMS) {
    const kw = t.keywords.find((k) => k.toLowerCase().includes(q));
    if (
      t.title.toLowerCase().includes(q) ||
      t.symptom.toLowerCase().includes(q) ||
      t.meaning.toLowerCase().includes(q) ||
      kw
    ) {
      results.push({
        id: `ts-${t.id}`,
        sourceType: "Troubleshooting",
        title: `${t.category} — ${t.title}`,
        snippet: t.symptom,
        matchedKeyword: kw ?? q,
        targetModuleId: "module-h",
      });
    }
  }

  for (const g of GLOSSARY_ENTRIES) {
    if (
      g.term.toLowerCase().includes(q) ||
      g.definition.toLowerCase().includes(q) ||
      g.example.toLowerCase().includes(q)
    ) {
      results.push({
        id: `gl-${g.id}`,
        sourceType: "Glossary",
        title: g.term,
        snippet: g.definition,
        matchedKeyword: g.term.toLowerCase().includes(q) ? g.term : q,
        targetModuleId: "module-g",
      });
    }
  }

  for (const ch of chapters) {
    if (
      ch.title.toLowerCase().includes(q) ||
      ch.summary.toLowerCase().includes(q) ||
      ch.transcript.toLowerCase().includes(q)
    ) {
      results.push({
        id: `ch-${ch.id}`,
        sourceType: "Tutorial Chapter",
        title: `Video Ch. ${ch.index}: ${ch.title} (${ch.timestampLabel})`,
        snippet: ch.summary,
        matchedKeyword: q,
        targetChapterId: ch.id,
      });
    }
  }

  return results;
}
