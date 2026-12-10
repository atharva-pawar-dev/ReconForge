/** Pure validation and presentation utilities for pairing, column maps, and diff cells. */
import type { FolderPairProposal } from "../api/types";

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

  // Simulate post-rename names to detect collisions while allowing valid swap cycles (A->B, B->A)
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
