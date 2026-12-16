# ReconForge — Complete 18-Chapter Narration Script (v2.1 ElevenLabs Edition)

**Target Speed:** `115–125` spoken words per minute (`~14–16 minutes` complete 1x demonstration with real UI observation pauses)  
**Total Script Words:** `1,425` spoken words (`9,943` speech-normalized characters across 18 chapters)  
**Audio Format:** Generated via ElevenLabs `POST /v1/text-to-speech/{voice_id}/with-timestamps`, standardized to `48 kHz` `24-bit` WAV in `assets/tutorial/narration/` and mastered to `-16 LUFS` mono `48 kHz` AAC.

---

## Pronunciation Guide

Speech normalization rules inside [`scripts/elevenlabs_narrator.py`](../scripts/elevenlabs_narrator.py) automatically expand tricky technical identifiers for TTS synthesis while preserving clean spelling in WebVTT captions:

- **ReconForge** -> `"Reckon Forge"`
- **DuckDB** -> `"Duck D B"`
- **SQLite** -> `"S Q Lite"`
- **CSV / PSV / TSV** -> `"C S V"` / `"P S V"` / `"T S V"`
- **JSONL** -> `"JSON Lines"`
- **BigQuery** -> `"Big Query"`
- **Parquet** -> `"Parquet"` (*par-KAY*)
- **UUID** -> `"U U I D"`
- **SHA-256** -> `"shah two fifty six"`
- **`ORDER_ID`, `LINE_NUM`, `TAX_AMOUNT`, `ORDER_AMOUNT`** -> `"Order ID"`, `"Line Num"`, `"Tax Amount"`, `"Order Amount"`
- **`CMP_`** -> `"C M P underscore"`
- **`.xlsx` / `.vtt`** -> `"Excel workbook"` / `"V T T"`

---

## Master 18-Chapter Track List

1. `01-introduction.wav` (`introduction`) — Welcome & Why Reconciliation Matters
2. `02-overview.wav` (`overview`) — Overview Dashboard, Activity & Appearance
3. `03-getting-started.wav` (`getting-started`) — Getting Started & Source vs Target
4. `04-validation-modes.wav` (`validation-modes`) — All Four Validation Modes & 5-Step Flow
5. `05-input-selection.wav` (`select-inputs`) — Selecting Inputs & Inspecting Schemas
6. `06-file-pairing.wav` (`bulk-pairing`) — Automatic & Manual File Pairing and Normalization
7. `07-primary-keys.wav` (`primary-keys`) — Primary Keys, Duplicate Detection & Composite Keys
8. `08-validation-rules.wav` (`validation-rules`) — Validation Rules, Precision & Tolerances
9. `09-review-and-execute.wav` (`review-and-execute`) — Step 5 Review, Fresh Isolation & Launch
10. `10-run-workspace.wav` (`run-workspace`) — Dedicated Run Workspace, Summary & Input Ledger
11. `11-excel-preview.wav` (`excel-preview`) — Pair-Specific Excel Preview & Layout Views
12. `12-drift-diagnostics.wav` (`drift-diagnostics`) — Investigating Root Causes with Drift Diagnostics
13. `13-control-totals.wav` (`control-totals`) — Aggregate Control Totals & Balance Verification
14. `14-schema-and-exports.wav` (`schema-and-exports`) — Schema Governance & Export Deliverables
15. `15-redo-validation.wav` (`redo-validation`) — Re-Running Safely with Redo Validation & Lineage
16. `16-refresh-cache.wav` (`refresh-cache`) — Refresh Cache & Storage Separation
17. `17-history-and-reports.wav` (`history-and-reports`) — Saved Profiles, History & Trends & Reports Hub
18. `18-best-practices-and-conclusion.wav` (`best-practices-and-conclusion`) — Best Practices, Security & Conclusion

---

## Chapter-by-Chapter Narration Cues

*(Every sentence matches `CHAPTER_SPECS` inside `scripts/build_tutorial_video.py` and maps verbatim to WebVTT alignment timestamps.)*

### 01 — `01-introduction.wav` (`introduction`)
> Welcome to ReconForge. Over the next several minutes, we will walk through the application together from your very first validation all the way to reviewing discrepancies and exporting reports.
> Whenever engineering teams migrate data between relational databases or cloud platforms like BigQuery, simple row counts aren't enough. Two files can have identical row counts and still hide rounding drift, missing records, or swapped values underneath.
> ReconForge catches those exact cell-level differences directly on your workstation. Nothing leaves your machine — everything runs locally with DuckDB and SQLite.
> Let's dismiss this welcome dialog and explore the main workspace.

### 02 — `02-overview.wav` (`overview`)
> Here is the main Overview dashboard. Across the top, these cards summarize actual validation activity stored in your local SQLite database — total runs, succeeded jobs, failed validations, and anything currently active.
> Down the left sidebar, navigation is organized into four clear sections: Workspace, Configuration, Analytics, and System.
> You can also switch seamlessly between Light mode, Dark mode, or your Windows System theme without interrupting your session.
> Next, let's clarify Source and Target data before starting a new validation.

### 03 — `03-getting-started.wav` (`getting-started`)
> In any reconciliation check, you are comparing two sides. Your Source file is the trusted baseline — typically an extract from your legacy database. Your Target file is the newly migrated or transformed dataset you want to certify.
> Instead of comparing line one to line one sequentially, ReconForge aligns every record deterministically by its primary key. That way, reordered rows from cloud warehouses never create false alarms.
> The engine also normalizes dates, booleans, whitespace, and exact decimals automatically. With that clear, let's open New Validation and walk through the five-step flow.

### 04 — `04-validation-modes.wav` (`validation-modes`)
> Across the top of New Validation, ReconForge guides you cleanly through five steps: choose type, select inputs, inspect and pair, configure rules, and review and start.
> Step one lets you pick the validation mode matching your files. Single File Pair compares one Source extract against one Target file. Bulk Folder Batch compares two entire directories of matching tables in one pass.
> Manifest File executes a repeatable YAML or JSON feed schedule, while Multi-Shard Merge combines partitioned file chunks cleanly before reconciliation begins.
> For our initial run, let's keep Single File Pair selected and proceed to step two.

### 05 — `05-input-selection.wav` (`select-inputs`)
> In step two, let's give our validation a descriptive name so we can spot it easily in history later.
> To choose files from anywhere on disk, click the native Windows Browse buttons. Selecting a file or directory through Explorer grants scoped access automatically without editing environment variables, and ReconForge reads every CSV, PSV, Excel, Parquet, or JSONL extract strictly read-only.
> Once both inputs are in place, clicking Inspect Inputs profiles encoding, delimiter, exact row counts, and any Source-only or Target-only columns right here in step three.
> Next, let's see how ReconForge handles folders of files that don't share identical names.

### 06 — `06-file-pairing.wav` (`bulk-pairing`)
> Real enterprise extracts rarely have clean, identical names. Source exports might begin with AWS or system prefixes like CMP_, followed by UUID strings and timestamps, while Target extracts carry custom archive prefixes.
> Inside Bulk Folder Batch, enter custom prefixes or environment aliases such as McLiveboard_archives, aws, and gcp so ReconForge strips noise cleanly at token boundaries while preserving table names.
> High-confidence UUID matches pair automatically, probable pairs appear for quick confirmation, and any uniquely named file can be mapped one-to-one using its Target dropdown.
> That ensures every file in your directory batch runs cleanly together.

### 07 — `07-primary-keys.wav` (`primary-keys`)
> Selecting the right primary key is critical to an accurate comparison. Right under schema profiling, ReconForge analyzes uniqueness across your data and recommends candidate keys.
> Take an order line-item file as a practical example: because multiple lines share one order header, ORDER_ID repeats across rows. If we check ORDER_ID by itself, ReconForge properly raises duplicate-key warnings instead of making silent assumptions.
> In situations like this, configure a Composite Key in step four by entering multiple comma-separated column names — such as ORDER_ID, LINE_NUM.
> You can also review the Duplicate Handling setting explicitly so duplicate keys flag clearly rather than being silently ignored.

### 08 — `08-validation-rules.wav` (`validation-rules`)
> Both step four and the Validation Rules page let you refine how records are compared.
> Core choices — primary keys, duplicate policy, and numeric tolerances — stay prominently at the top. Because ReconForge uses high-precision decimals instead of imprecise floating-point math, an absolute tolerance like zero point zero one cleanly accommodates legitimate rounding.
> When you need column remapping for renamed fields, whitespace trimming, case-insensitive text comparisons, or PII column redaction, expand Advanced Rules right below.

### 09 — `09-review-and-execute.wav` (`review-and-execute`)
> Step five presents a clear pre-flight review before execution — confirming your mode, Source and Target inputs, primary keys, and rules.
> Every time you click Start Validation, ReconForge creates a unique run ID, isolated DuckDB working directories, and independent SQLite metadata so prior runs never contaminate fresh results.
> Your execution launches straight into its own dedicated browser tab routed to that run's exact URL, allowing concurrent validations without confusion.

### 10 — `10-run-workspace.wav` (`run-workspace`)
> Inside the dedicated run browser tab, the Run Summary banner surfaces verified metrics persisted on disk: lifecycle status, execution time, pair tally, overall match rate, and discrepancy total.
> Directly beneath it, the Input Summary ledger preserves the exact Source and Target file paths, formats, and sizes audited by this execution.
> Below the summary sits your complete four-tab investigation workspace: Excel Preview, Drift Diagnostics, Control Totals, and Schema and Exports.

### 11 — `11-excel-preview.wav` (`excel-preview`)
> Excel Preview displays row-level comparison results strictly scoped to the selected file pair. In batch runs, switching pairs updates this preview immediately with zero stale carryover.
> Horizontal layout places Source columns side by side with Target columns aligned by primary key, highlighting every mismatched tax rate or missing orphan record clearly.
> When examining wide tables, switch to Vertical layout to stack the Source record right above its Target counterpart. Use Failures Only or search a specific key to focus fast.
> Switch to Generated Workbook anytime to inspect formatted sheets like Summary and Diffs, or click Download to save the `.xlsx` file.

### 12 — `12-drift-diagnostics.wav` (`drift-diagnostics`)
> Once you notice failing values, open the Drift Diagnostics tab to understand why differences occurred.
> Rather than leaving you to read hundreds of mismatched cells manually, ReconForge scans for systemic patterns — such as identifying that TAX_AMOUNT is consistently five percent higher across a group of records.
> And when only one to four rows fail, ReconForge explicitly states Insufficient Evidence rather than fabricating a statistical rule, prompting you to verify those few keys directly in Excel Preview.

### 13 — `13-control-totals.wav` (`control-totals`)
> Financial and QA sign-off usually requires column-wide balance totals alongside row-level results, which is what Control Totals provides.
> Across every column, check null counts, distinct keys, minimum and maximum bounds, and exact Source versus Target numeric sums.
> Notice how total variance across TAX_AMOUNT or ORDER_AMOUNT stands out immediately in the Difference column with your configured tolerance result right beside it.

### 14 — `14-schema-and-exports.wav` (`schema-and-exports`)
> Next to Control Totals, open Schema and Exports to review structural changes and download shareable reports.
> Source-only and Target-only column differences are listed side by side, ensuring no unmapped field slips into production unnoticed.
> Below schema details, export your formatted `.xlsx` workbook, complete Parquet or compressed CSV discrepancies, interactive HTML audit summary, or structured JSON report.

### 15 — `15-redo-validation.wav` (`redo-validation`)
> Once engineering fixes an extract issue, you want to validate again without overwriting your earlier proof.
> Click Redo Validation on any completed run. ReconForge inspects live files on disk using SHA-256 checksums and clearly reports whether inputs stayed identical or changed.
> Starting fresh creates an isolated rerun in a new browser tab linked cleanly via Parent Run lineage, keeping both original and remediated results intact.

### 16 — `16-refresh-cache.wav` (`refresh-cache`)
> Whenever directories change outside the browser, click Refresh Cache in the top utility bar to clear stale query state and fetch fresh backend data.
> Behind the scenes, Refresh Cache also prunes older orphaned temporary DuckDB spill folders from inactive runs cleanly.
> Critically, it never deletes your completed run history, generated reports, saved validation profiles, authorized locations, or appearance preferences.

### 17 — `17-history-and-reports.wav` (`history-and-reports`)
> To standardize ongoing testing, three workspace pages support repeatable governance across sprints.
> In Saved Profiles, store approved primary keys and tolerance thresholds as named templates so weekly runs launch with identical criteria.
> Use History and Trends to monitor long-term match-rate convergence and reopen any previous run in its dedicated tab, and visit Reports and Exports whenever you need centralized report downloads.

### 18 — `18-best-practices-and-conclusion.wav` (`best-practices-and-conclusion`)
> As a regular habit, verify schemas before executing large files, confirm composite keys whenever duplicates appear, and preserve immutable baselines before using Redo Validation.
> Whenever you hit an unfamiliar message, check Troubleshooting inside Help and Learning, or visit Authorised Input Locations under Settings and Appearance to audit or revoke folder access grants.
> With loopback-only local architecture and transparent reconciliation diagnostics, you're ready to certify data migrations confidently with ReconForge. Thanks for watching.
