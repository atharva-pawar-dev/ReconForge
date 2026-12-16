/** Pure validation and presentation utilities for pairing, column maps, and diff cells. */
import type { FolderCandidateFile, FolderPairProposal, InspectResponse } from "../api/types";

export function parseCsvTokens(raw: string): string[] {
  return raw
    .split(/[,;|]/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const idx = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  const val = bytes / Math.pow(1024, idx);
  return `${val >= 100 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
}

export function validateOneToOnePairs(proposals: FolderPairProposal[]): string[] {
  const included = proposals.filter((p) => p.included);
  const errors: string[] = [];
  if (included.length === 0) {
    errors.push("Select at least one file pair to execute batch reconciliation.");
    return errors;
  }

  const seenSrc = new Map<string, string>();
  const seenTgt = new Map<string, string>();

  for (const p of included) {
    const sKey = p.source_path.trim().toLowerCase();
    const tKey = p.target_path.trim().toLowerCase();
    if (!sKey || !tKey) {
      errors.push(`Feed "${p.feed_name}" is missing a Source or Target file assignment.`);
      continue;
    }
    const prevS = seenSrc.get(sKey);
    if (prevS) {
      errors.push(`Source file "${p.source_name}" is assigned to both "${prevS}" and "${p.feed_name}".`);
    } else {
      seenSrc.set(sKey, p.feed_name);
    }

    const prevT = seenTgt.get(tKey);
    if (prevT) {
      errors.push(`Target file "${p.target_name}" is assigned to both "${prevT}" and "${p.feed_name}".`);
    } else {
      seenTgt.set(tKey, p.feed_name);
    }
  }
  return errors;
}

/**
 * Build interactive 1-to-1 rows covering EVERY discovered Source file — including
 * files that received zero automatic matches or suggestions — so operators always
 * have a manual pairing table in Bulk Folder mode.
 */
export function buildInteractiveFolderProposals(inspection: InspectResponse): FolderPairProposal[] {
  const proposals: FolderPairProposal[] = (inspection.proposals ?? []).map((p) => ({
    ...p,
    key_override: p.key_override ?? [],
  }));
  const coveredSources = new Set(proposals.map((p) => p.source_path.trim().toLowerCase()));

  const extraSrcFiles: FolderCandidateFile[] =
    inspection.source_files && inspection.source_files.length > 0
      ? inspection.source_files
      : (inspection.unpaired_source ?? []).map((p) => ({
          name: p.split(/[\\/]/).pop() ?? p,
          path: p,
          size_bytes: 0,
        }));

  let idx = proposals.length;
  for (const sf of extraSrcFiles) {
    if (coveredSources.has(sf.path.trim().toLowerCase())) continue;
    idx += 1;
    proposals.push({
      pair_id: `manual_${idx}`,
      feed_name: sf.name.replace(/\.[^.]+$/, ""),
      source_path: sf.path,
      target_path: "",
      source_name: sf.name,
      target_name: "",
      confidence: 0,
      rule: "NO_AUTO_MATCH",
      reason: "No unambiguous automatic match found. Select the matching Target file manually.",
      status: "UNPAIRED",
      included: false,
      alternatives: [],
      key_override: [],
    });
  }
  return proposals;
}

/**
 * Re-apply confirmed manual assignments when re-scanning the same source/target directories
 * so operator-curated mappings survive a folder rescan unless target/source paths no longer exist.
 */
export function mergeFolderProposalsWithManualOverrides(
  inspection: InspectResponse,
  previousProposals: FolderPairProposal[],
  preserveManual: boolean
): FolderPairProposal[] {
  const nextRows = buildInteractiveFolderProposals(inspection);
  if (!preserveManual || previousProposals.length === 0) {
    return nextRows;
  }

  const validSrc = new Set((inspection.source_files ?? []).map((f) => f.path.trim().toLowerCase()));
  const validTgt = new Set((inspection.target_files ?? []).map((f) => f.path.trim().toLowerCase()));
  const manualBySrc = new Map<string, FolderPairProposal>();

  for (const prev of previousProposals) {
    if (prev.status !== "MANUAL" || !prev.source_path) continue;
    const sKey = prev.source_path.trim().toLowerCase();
    const tKey = prev.target_path.trim().toLowerCase();
    if (!validSrc.has(sKey)) continue;
    if (prev.target_path && !validTgt.has(tKey)) continue;
    manualBySrc.set(sKey, prev);
  }

  if (manualBySrc.size === 0) return nextRows;

  return nextRows.map((row) => {
    const manual = manualBySrc.get(row.source_path.trim().toLowerCase());
    if (!manual) return row;
    return {
      ...row,
      feed_name: manual.feed_name || row.feed_name,
      target_path: manual.target_path,
      target_name: manual.target_name,
      status: manual.target_path ? "MANUAL" : "UNPAIRED",
      included: manual.included && Boolean(manual.target_path),
      confidence: manual.target_path ? 1.0 : 0,
      rule: manual.rule || "MANUAL_OPERATOR_PAIR",
      reason: manual.reason || "Confirmed 1-to-1 by operator (preserved across rescan)",
      key_override: manual.key_override.length > 0 ? manual.key_override : row.key_override,
    };
  });
}

export function validateColumnMapCollisions(
  colMap: Record<string, string>,
  sourceColumns: string[]
): string[] {
  const errors: string[] = [];
  const entries = Object.entries(colMap).map(([s, t]) => [s.trim().toUpperCase(), t.trim().toUpperCase()] as const);
  if (entries.length === 0) return errors;

  const srcSet = new Set(sourceColumns.map((c) => c.trim().toUpperCase()));
  if (srcSet.size > 0) {
    for (const [s] of entries) {
      if (!srcSet.has(s)) {
        errors.push(`Mapped source column "${s}" does not exist in inspected Source schema.`);
      }
    }
  }

  const mapObj = new Map<string, string>(entries);
  const activeCols = srcSet.size > 0 ? Array.from(srcSet) : entries.map(([s]) => s);
  const seenDest = new Map<string, string>();

  for (const orig of activeCols) {
    const dest = mapObj.get(orig) ?? orig;
    const prev = seenDest.get(dest);
    if (prev && prev !== orig) {
      errors.push(`Column collision: "${prev}" and "${orig}" both resolve to "${dest}".`);
    } else {
      seenDest.set(dest, orig);
    }
  }
  return errors;
}
