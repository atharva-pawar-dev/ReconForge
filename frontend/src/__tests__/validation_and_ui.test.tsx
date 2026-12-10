import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { FolderPairProposal } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import {
  formatBytes,
  parseCsvTokens,
  validateColumnMapCollisions,
  validateOneToOnePairs,
} from "../utils/validation";

describe("Frontend validation and operational components", () => {
  it("validates one-to-one folder pair assignments and rejects duplicate target claims", () => {
    const base: FolderPairProposal = {
      pair_id: "p1",
      feed_name: "Orders",
      source_path: "/data/src/orders.csv",
      target_path: "/data/tgt/APT_orders.csv",
      source_name: "orders.csv",
      target_name: "APT_orders.csv",
      confidence: 0.95,
      rule: "AFFIX",
      reason: "Matched",
      status: "AUTO_PAIRED",
      included: true,
      alternatives: [],
      key_override: [],
    };

    expect(validateOneToOnePairs([base])).toEqual([]);

    const colliding: FolderPairProposal = {
      ...base,
      pair_id: "p2",
      feed_name: "Orders_Dup",
      source_path: "/data/src/orders_v2.csv",
      source_name: "orders_v2.csv",
      // Claims the exact same target_path as p1!
    };
    const errs = validateOneToOnePairs([base, colliding]);
    expect(errs.length).toBe(1);
    expect(errs[0]).toContain("APT_orders.csv");
  });

  it("detects column mapping collisions while allowing valid swap cycles", () => {
    const srcCols = ["ID", "AMT_A", "AMT_B"];
    // Collision: AMT_A -> AMT_B while AMT_B is unmapped
    expect(validateColumnMapCollisions({ AMT_A: "AMT_B" }, srcCols).length).toBeGreaterThan(0);

    // Swap cycle: AMT_A -> AMT_B and AMT_B -> AMT_A is collision-free
    expect(validateColumnMapCollisions({ AMT_A: "AMT_B", AMT_B: "AMT_A" }, srcCols)).toEqual([]);

    // Missing source column rejected
    expect(validateColumnMapCollisions({ NON_EXISTENT: "TARGET_X" }, srcCols)[0]).toContain(
      "NON_EXISTENT"
    );
  });

  it("parses multi-delimiter CSV tokens and formats byte sizes cleanly", () => {
    expect(parseCsvTokens(" ORDER_ID, LINE_NUM ; SKU ")).toEqual(["ORDER_ID", "LINE_NUM", "SKU"]);
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
  });

  it("renders accessible StatusBadge text labels alongside icons", () => {
    render(
      <div>
        <StatusBadge status="PASS" />
        <StatusBadge status="VALUE_MISMATCH" />
        <StatusBadge status="NEEDS_REVIEW" />
      </div>
    );
    expect(screen.getByText("PASS")).toBeInTheDocument();
    expect(screen.getByText("VALUE_MISMATCH")).toBeInTheDocument();
    expect(screen.getByText("NEEDS_REVIEW")).toBeInTheDocument();
  });
});
