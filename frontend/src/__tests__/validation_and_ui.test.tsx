import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { apiClient } from "../api/client";
import type {
  FolderPairProposal,
  InspectResponse,
  PairExcelPreviewResponse,
  RunRecord,
} from "../api/types";
import { DEFAULT_RULES } from "../api/types";
import { AppShell, NAV_GROUPS } from "../components/AppShell";
import { GlidingSegmented } from "../components/GlidingSegmented";
import { GuidedTourOverlay } from "../components/GuidedTourOverlay";
import { HelpContextLink, HelpNavigationProvider } from "../components/HelpContextLink";
import { OnboardingWelcome } from "../components/OnboardingWelcome";
import { PairExcelPreview } from "../components/PairExcelPreview";
import { ReconForgeLogo } from "../components/ReconForgeLogo";
import { RedoValidationModal } from "../components/RedoValidationModal";
import { StatusBadge } from "../components/StatusBadge";
import { ThemeSelector } from "../components/ThemeSelector";
import { TutorialVideoPlayer } from "../components/TutorialVideoPlayer";
import { GUIDED_TOURS, HELP_MODULES } from "../data/helpContent";
import { FALLBACK_CHAPTERS } from "../data/tutorialData";
import { applyThemeToDom } from "../hooks/useTheme";
import { AboutPage } from "../pages/AboutPage";
import { HelpPage } from "../pages/HelpPage";
import { JobSetupPage } from "../pages/JobSetupPage";
import { OverviewPage } from "../pages/OverviewPage";
import { RunWorkspacePage } from "../pages/RunWorkspacePage";
import { SettingsPage } from "../pages/SettingsPage";
import {
  buildInteractiveFolderProposals,
  formatBytes,
  mergeFolderProposalsWithManualOverrides,
  parseCsvTokens,
  validateColumnMapCollisions,
  validateOneToOnePairs,
} from "../utils/validation";

describe("Frontend validation, theme, onboarding, and pairing recovery", () => {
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
    };
    const errs = validateOneToOnePairs([base, colliding]);
    expect(errs.length).toBe(1);
    expect(errs[0]).toContain("APT_orders.csv");
  });

  it("populates interactive manual rows when automatic pairing finds zero matches", () => {
    const zeroMatchResp: InspectResponse = {
      mode: "folder",
      proposals: [],
      source_files: [
        { name: "alpha_src.csv", path: "/ws/src/alpha_src.csv", size_bytes: 120 },
        { name: "beta_src.csv", path: "/ws/src/beta_src.csv", size_bytes: 240 },
      ],
      target_files: [
        { name: "target_one.csv", path: "/ws/tgt/target_one.csv", size_bytes: 120 },
        { name: "target_two.csv", path: "/ws/tgt/target_two.csv", size_bytes: 240 },
      ],
      unpaired_source: ["/ws/src/alpha_src.csv", "/ws/src/beta_src.csv"],
      unpaired_target: ["/ws/tgt/target_one.csv", "/ws/tgt/target_two.csv"],
      auto_paired_count: 0,
      needs_review_count: 0,
    };
    const rows = buildInteractiveFolderProposals(zeroMatchResp);
    expect(rows).toHaveLength(2);
    expect(rows[0].status).toBe("UNPAIRED");
    expect(rows[0].included).toBe(false);
    expect(rows[0].target_path).toBe("");
    // Cannot run until operator selects target files manually
    expect(validateOneToOnePairs(rows).length).toBeGreaterThan(0);
  });

  it("detects column mapping collisions while allowing valid swap cycles", () => {
    const srcCols = ["ID", "AMT_A", "AMT_B"];
    expect(validateColumnMapCollisions({ AMT_A: "AMT_B" }, srcCols).length).toBeGreaterThan(0);
    expect(validateColumnMapCollisions({ AMT_A: "AMT_B", AMT_B: "AMT_A" }, srcCols)).toEqual([]);
    expect(validateColumnMapCollisions({ NON_EXISTENT: "TARGET_X" }, srcCols)[0]).toContain("NON_EXISTENT");
  });

  it("parses multi-delimiter CSV tokens and formats byte sizes cleanly", () => {
    expect(parseCsvTokens(" ORDER_ID, LINE_NUM ; SKU ")).toEqual(["ORDER_ID", "LINE_NUM", "SKU"]);
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
  });

  it("renders accessible StatusBadge labels and UNPAIRED/MANUAL states", () => {
    render(
      <div>
        <StatusBadge status="PASS" />
        <StatusBadge status="VALUE_MISMATCH" />
        <StatusBadge status="NEEDS_REVIEW" />
        <StatusBadge status="UNPAIRED" />
        <StatusBadge status="MANUAL" />
      </div>
    );
    expect(screen.getByText("PASS")).toBeInTheDocument();
    expect(screen.getByText("VALUE_MISMATCH")).toBeInTheDocument();
    expect(screen.getByText("NEEDS_REVIEW")).toBeInTheDocument();
    expect(screen.getByText("UNPAIRED")).toBeInTheDocument();
    expect(screen.getByText("MANUAL")).toBeInTheDocument();
  });

  it("supports Light, Dark, and System theme selector controls and updates document class", () => {
    const onChange = vi.fn();
    applyThemeToDom("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    applyThemeToDom("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);

    render(<ThemeSelector themeMode="system" resolvedTheme="light" onChange={onChange} />);
    fireEvent.click(screen.getByTestId("theme-option-dark"));
    expect(onChange).toHaveBeenCalledWith("dark");
    fireEvent.click(screen.getByTestId("theme-option-light"));
    expect(onChange).toHaveBeenCalledWith("light");
    fireEvent.click(screen.getByTestId("theme-option-system"));
    expect(onChange).toHaveBeenCalledWith("system");
  });

  it("renders dismissible OnboardingWelcome and exposes all 4 enterprise navigation groups", () => {
    const onStart = vi.fn();
    const onDismiss = vi.fn();
    render(
      <OnboardingWelcome
        canOperate={true}
        generatingDemo={false}
        onStartValidation={onStart}
        onRunDemo={async () => {}}
        onDismiss={onDismiss}
        onOpenHelp={() => {}}
      />
    );
    expect(screen.getByText(/What is Source\?/i)).toBeInTheDocument();
    expect(screen.getByText(/What is Target\?/i)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("onboarding-start-validation-btn"));
    expect(onStart).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByTestId("dismiss-onboarding-btn"));
    expect(onDismiss).toHaveBeenCalledTimes(1);

    expect(NAV_GROUPS.map((g) => g.label)).toEqual([
      "WORKSPACE",
      "CONFIGURATION",
      "ANALYTICS",
      "SYSTEM",
    ]);
    const systemGroup = NAV_GROUPS.find((g) => g.label === "SYSTEM");
    expect(systemGroup?.items.map((item) => item.id)).toEqual(["settings", "help", "about"]);
  });

  it("renders ReconForgeLogo, AboutPage, and TutorialVideoPlayer with 18 chapters and captions", () => {
    render(
      <div>
        <ReconForgeLogo version="2.0.0" subtitle="Test Brand" />
        <AboutPage
          health={{
            status: "ok",
            application: "ReconForge",
            version: "2.0.0",
            duckdb_version: "1.3.0",
            bind_host: "127.0.0.1",
            bind_port: 8000,
            is_loopback_only: true,
            native_picker_available: true,
            auth_required: false,
            authenticated: true,
            role: "operator",
          }}
          readyOk={true}
          authSession={{
            auth_required: false,
            authenticated: true,
            role: "operator",
            method: "loopback",
          }}
        />
        <TutorialVideoPlayer />
      </div>
    );

    expect(screen.getAllByTestId("reconforge-brand-logo").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("Test Brand")).toBeInTheDocument();
    expect(screen.getByTestId("about-page")).toBeInTheDocument();
    expect(screen.getByText(/Available \(Local Windows\)/i)).toBeInTheDocument();

    const video = screen.getByTestId("tutorial-video-element");
    expect(video).toHaveAttribute("src", "/tutorials/reconforge-getting-started.mp4");
    expect(video.querySelector("track")).toHaveAttribute(
      "src",
      "/tutorials/reconforge-getting-started.vtt"
    );
    expect(FALLBACK_CHAPTERS).toHaveLength(18);
    expect(screen.getByTestId("tutorial-chapter-migration-challenge")).toBeInTheDocument();
    expect(screen.getByTestId("tutorial-chapter-bulk-pairing")).toBeInTheDocument();
    expect(screen.getByTestId("tutorial-chapter-troubleshooting-security")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("toggle-transcript-btn"));
    expect(screen.getByPlaceholderText(/Search transcript/i)).toBeInTheDocument();
  });

  it("renders Authorised Input Locations in SettingsPage and supports revoking grants", async () => {
    const getGrantsSpy = vi.spyOn(apiClient, "getFsGrants").mockResolvedValue({
      grants: [
        {
          grant_id: "grant_d_orders",
          path: "D:\\Finance\\orders.csv",
          kind: "file",
          source: "native_picker",
          label: "orders.csv",
          created_at: "2026-12-15T12:00:00Z",
          last_used_at: "2026-12-15T12:05:00Z",
          exists: true,
        },
      ],
      configured_roots: [{ label: "workspace", path: "C:\\ReconForge", exists: true }],
    });
    const revokeSpy = vi
      .spyOn(apiClient, "revokeFsGrant")
      .mockResolvedValue({ revoked: true, grant_id: "grant_d_orders" });

    render(
      <SettingsPage
        themeMode="light"
        resolvedTheme="light"
        setThemeMode={() => {}}
        onboardingCompleted={true}
        onReplayOnboarding={() => {}}
        health={{
          status: "ok",
          application: "ReconForge",
          version: "2.0.0",
          is_loopback_only: true,
          native_picker_available: true,
        }}
        readyOk={true}
        authSession={{
          auth_required: false,
          authenticated: true,
          role: "operator",
        }}
      />
    );

    expect(screen.getByTestId("authorized-locations-section")).toBeInTheDocument();
    expect(await screen.findByText("D:\\Finance\\orders.csv")).toBeInTheDocument();
    expect(screen.getByTestId("authorize-folder-btn")).toBeInTheDocument();
    expect(screen.getByTestId("authorize-file-btn")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("revoke-grant-grant_d_orders"));
    expect(revokeSpy).toHaveBeenCalledWith("grant_d_orders");
    getGrantsSpy.mockRestore();
    revokeSpy.mockRestore();
  });

  it("supports KROMA Sunlit Ceramic, Botanical, and Opal Noir finishes and GlidingSegmented controls", () => {
    expect(applyThemeToDom("light", "ceramic")).toBe("light");
    expect(document.documentElement.dataset.finish).toBe("ceramic");
    expect(applyThemeToDom("light", "botanical")).toBe("light");
    expect(document.documentElement.dataset.finish).toBe("botanical");
    expect(applyThemeToDom("dark", "botanical")).toBe("dark");
    expect(document.documentElement.dataset.finish).toBe("noir");

    const onSeg = vi.fn();
    render(
      <GlidingSegmented
        ariaLabel="Test filter"
        value="all"
        onChange={onSeg}
        options={[
          { id: "all", label: "All", count: 5 },
          { id: "critical", label: "Critical", count: 2 },
        ]}
      />
    );
    fireEvent.click(screen.getByRole("tab", { name: /Critical/i }));
    expect(onSeg).toHaveBeenCalledWith("critical");
  });

  it("renders PairExcelPreview, switches sheets & pairs cleanly without stale leakage, and handles missing workbooks", async () => {
    const makePreview = (pairIdx: number, sheet = "Reconciliation Report"): PairExcelPreviewResponse => ({
      run_id: "run_test_12",
      pair_index: pairIdx,
      feed_name: `FEED_${pairIdx}`,
      source_file_name: `src_${pairIdx}.csv`,
      target_file_name: `tgt_${pairIdx}.csv`,
      artifact_id: `art_${pairIdx}`,
      file_name: `FEED_${pairIdx}_recon.xlsx`,
      download_url: `/api/runs/run_test_12/artifacts/art_${pairIdx}`,
      read_only_streamed: false,
      sheets: [
        { name: "Summary", rows: 2, cols: 2 },
        { name: "Reconciliation Report", rows: 2, cols: 4 },
      ],
      active_sheet: sheet,
      total_rows: 2,
      total_cols: sheet === "Summary" ? 2 : 4,
      filtered_body_rows: 1,
      offset: 0,
      limit: 200,
      next_offset: null,
      freeze_rows: sheet === "Summary" ? 0 : 1,
      freeze_cols: sheet === "Summary" ? 0 : 1,
      col_letters: sheet === "Summary" ? ["A", "B"] : ["A", "B", "C", "D"],
      col_widths: sheet === "Summary" ? [140, 180] : [110, 120, 130, 130],
      header_rows:
        sheet === "Summary"
          ? []
          : [
              {
                row_num: 1,
                cells: [
                  { v: "RECORD_ID", bg: "#D97706", fg: "#FFFFFF", bold: true, italic: false, align: "center", num_fmt: null },
                  { v: "status", bg: "#1E3A5F", fg: "#FFFFFF", bold: true, italic: false, align: "center", num_fmt: null },
                  { v: "source_AMOUNT", bg: "#1E3A5F", fg: "#FFFFFF", bold: true, italic: false, align: "center", num_fmt: null },
                  { v: "target_AMOUNT", bg: "#1E3A5F", fg: "#FFFFFF", bold: true, italic: false, align: "center", num_fmt: null },
                ],
              },
            ],
      rows:
        sheet === "Summary"
          ? [
              {
                row_num: 1,
                cells: [
                  { v: "Feed", bg: null, fg: "#1E3A5F", bold: true, italic: false, align: "left", num_fmt: null },
                  { v: `FEED_${pairIdx} Summary Sheet`, bg: null, fg: null, bold: false, italic: false, align: "left", num_fmt: null },
                ],
              },
            ]
          : [
              {
                row_num: 2,
                cells: [
                  { v: `PK-${pairIdx}-100`, bg: null, fg: null, bold: false, italic: false, align: "left", num_fmt: null },
                  { v: "VALUE_MISMATCH", bg: null, fg: null, bold: true, italic: false, align: "center", num_fmt: null },
                  { v: "100.00", bg: "#FEE2E2", fg: null, bold: true, italic: false, align: "right", num_fmt: "0.00" },
                  { v: "105.00", bg: "#FEE2E2", fg: null, bold: true, italic: false, align: "right", num_fmt: "0.00" },
                ],
              },
            ],
    });

    const previewSpy = vi
      .spyOn(apiClient, "getPairExcelPreview")
      .mockImplementation(async (_runId, pairIndex, params) => {
        if (pairIndex === 99) {
          throw new Error("No Excel workbook artifact was generated for pair #99.");
        }
        return makePreview(pairIndex, params?.sheet ?? "Reconciliation Report");
      });

    const { rerender } = render(
      <PairExcelPreview
        runId="run_test_12"
        pairIndex={1}
        feedName="FEED_1"
      />
    );

    expect(await screen.findByTestId("excel-pair-banner")).toHaveTextContent("Pair #1 • FEED_1");
    expect(screen.getByTestId("excel-preview-download-btn")).toHaveAttribute(
      "href",
      "/api/runs/run_test_12/artifacts/art_1"
    );
    expect(screen.getByTestId("excel-frozen-row-1")).toHaveTextContent("RECORD_ID");

    // Switch to Pair 8 -> Pair 1 workbook identity is completely replaced
    rerender(
      <PairExcelPreview
        runId="run_test_12"
        pairIndex={8}
        feedName="FEED_8"
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId("excel-pair-banner")).toHaveTextContent("Pair #8 • FEED_8");
    });
    expect(screen.getByTestId("excel-preview-download-btn")).toHaveAttribute(
      "href",
      "/api/runs/run_test_12/artifacts/art_8"
    );

    // Switch worksheet to Summary -> verify Summary request
    fireEvent.click(screen.getByTestId("excel-sheet-tab-Summary"));
    await waitFor(() => {
      expect(previewSpy).toHaveBeenCalledWith(
        "run_test_12",
        8,
        expect.objectContaining({ sheet: "Summary" })
      );
    });

    // Missing workbook renders error state cleanly without crashing
    rerender(
      <PairExcelPreview
        runId="run_test_12"
        pairIndex={99}
        feedName="FEED_99"
      />
    );
    expect(await screen.findByTestId("excel-preview-error")).toHaveTextContent(
      "No Excel workbook artifact was generated for pair #99."
    );

    previewSpy.mockRestore();
  });

  it("enforces exactly 5 wizard steps in JobSetupPage with Previous/Next navigation and no Step 6", () => {
    window.sessionStorage.setItem("reconforge_wizard_step", "6");
    const defaultRules = { ...DEFAULT_RULES };
    const setMode = vi.fn();

    render(
      <JobSetupPage
        mode="single"
        setMode={setMode}
        runName="Test Run"
        setRunName={() => {}}
        sourcePath="/ws/src.csv"
        setSourcePath={() => {}}
        targetPath="/ws/tgt.csv"
        setTargetPath={() => {}}
        manifestPath=""
        setManifestPath={() => {}}
        rules={defaultRules}
        setRules={() => {}}
        inspection={null}
        proposals={[]}
        setProposals={() => {}}
        inspecting={false}
        launching={false}
        error={null}
        onInspect={async () => {}}
        onOpenRuleStudio={() => {}}
        onLaunchRun={async () => {}}
      />
    );

    // Exactly 5 steps rendered, no Step 6 button or reference, stored step "6" clamped safely to 5
    const stepper = screen.getByTestId("validation-stepper");
    expect(stepper.querySelectorAll("li")).toHaveLength(5);
    expect(screen.queryByTestId("wizard-step-6")).not.toBeInTheDocument();
    expect(screen.queryByText(/Step 6/i)).not.toBeInTheDocument();
    expect(screen.getByTestId("wizard-step-indicator")).toHaveTextContent("Step 5 of 5");

    // Step backward 5 -> 4 -> 3 -> 2 -> 1, then forward 1 -> 2 -> 3 -> 4 -> 5
    for (const expected of ["Step 4 of 5", "Step 3 of 5", "Step 2 of 5", "Step 1 of 5"]) {
      fireEvent.click(screen.getByTestId("wizard-prev-btn"));
      expect(screen.getByTestId("wizard-step-indicator")).toHaveTextContent(expected);
    }
    expect(screen.getByTestId("wizard-prev-btn")).toBeDisabled();

    for (const expected of ["Step 2 of 5", "Step 3 of 5", "Step 4 of 5", "Step 5 of 5"]) {
      fireEvent.click(screen.getByTestId("wizard-next-btn"));
      expect(screen.getByTestId("wizard-step-indicator")).toHaveTextContent(expected);
    }
    expect(screen.getByTestId("wizard-next-btn")).toBeDisabled();
    expect(screen.getByTestId("step5-launch-run-btn")).toBeEnabled();

    // All 4 validation mode buttons present and clickable
    for (const m of ["single", "folder", "manifest", "shards"] as const) {
      fireEvent.click(screen.getByTestId(`mode-${m}`));
      expect(setMode).toHaveBeenCalledWith(m);
    }
    window.sessionStorage.removeItem("reconforge_wizard_step");
  });

  it("preserves manual assignments across rescan and supports Confirm/Reject suggestion & ambiguous guardrails", () => {
    const revInspection: InspectResponse = {
      mode: "folder",
      source_dir: "C:\\AWS",
      target_dir: "C:\\gcp",
      auto_paired_count: 0,
      needs_review_count: 1,
      ambiguous_count: 1,
      source_files: [
        {
          name: "orders_a.csv",
          path: "C:\\AWS\\orders_a.csv",
          size_bytes: 100,
          unmatched_reason: "Multiple possible target matches",
        },
        {
          name: "legacy_extra.csv",
          path: "C:\\AWS\\legacy_extra.csv",
          size_bytes: 50,
          unmatched_reason: "No matching target filename",
        },
      ],
      target_files: [
        { name: "orders_1.csv", path: "C:\\gcp\\orders_1.csv", size_bytes: 100 },
        { name: "orders_2.csv", path: "C:\\gcp\\orders_2.csv", size_bytes: 100 },
      ],
      unpaired_source: ["C:\\AWS\\orders_a.csv", "C:\\AWS\\legacy_extra.csv"],
      unpaired_target: ["C:\\gcp\\orders_1.csv", "C:\\gcp\\orders_2.csv"],
      unmatched_reasons: {
        "C:\\AWS\\legacy_extra.csv": "No matching target filename",
      },
      effective_normalization: {
        default_prefixes: ["apt", "src", "tgt"],
        custom_prefixes: ["McLiveboard_archives"],
        environment_aliases: ["aws", "gcp"],
      },
      proposals: [
        {
          pair_id: "pair_01",
          feed_name: "Orders",
          source_path: "C:\\AWS\\orders_a.csv",
          target_path: "C:\\gcp\\orders_1.csv",
          source_name: "orders_a.csv",
          target_name: "orders_1.csv",
          confidence: 0.55,
          rule: "AMBIGUOUS_STEM_COLLISION",
          reason: "Ambiguous stem collision",
          status: "NEEDS_REVIEW",
          included: false,
          alternatives: [],
          key_override: [],
          normalized_source_key: "orders",
          normalized_target_key: "orders",
        },
      ],
    };

    const manualEdited: FolderPairProposal[] = [
      {
        pair_id: "pair_01",
        feed_name: "Orders",
        source_path: "C:\\AWS\\orders_a.csv",
        target_path: "C:\\gcp\\orders_2.csv",
        source_name: "orders_a.csv",
        target_name: "orders_2.csv",
        confidence: 1.0,
        rule: "MANUAL_OPERATOR_PAIR",
        reason: "Confirmed by operator",
        status: "MANUAL",
        included: true,
        alternatives: [],
        key_override: ["ORDER_ID"],
      },
    ];
    // Rescan on same folder preserves manual override + key override!
    const mergedSame = mergeFolderProposalsWithManualOverrides(revInspection, manualEdited, true);
    expect(mergedSame[0].status).toBe("MANUAL");
    expect(mergedSame[0].target_path).toBe("C:\\gcp\\orders_2.csv");
    expect(mergedSame[0].key_override).toEqual(["ORDER_ID"]);

    // Switching directories resets stale overrides cleanly
    const mergedDiff = mergeFolderProposalsWithManualOverrides(revInspection, manualEdited, false);
    expect(mergedDiff[0].status).toBe("NEEDS_REVIEW");

    let curProps = buildInteractiveFolderProposals(revInspection);
    const setProps = vi.fn((updater) => {
      curProps = typeof updater === "function" ? updater(curProps) : updater;
    });

    const { rerender } = render(
      <JobSetupPage
        mode="folder"
        setMode={() => {}}
        runName="Review Batch"
        setRunName={() => {}}
        sourcePath="C:\\AWS"
        setSourcePath={() => {}}
        targetPath="C:\\gcp"
        setTargetPath={() => {}}
        manifestPath=""
        setManifestPath={() => {}}
        rules={{ ...DEFAULT_RULES, pair_prefixes: ["McLiveboard_archives"], environment_aliases: ["aws", "gcp"] }}
        setRules={() => {}}
        inspection={revInspection}
        proposals={curProps}
        setProposals={setProps}
        inspecting={false}
        launching={false}
        error={null}
        onInspect={async () => {}}
        onOpenRuleStudio={() => {}}
        onLaunchRun={async () => {}}
      />
    );

    expect(screen.getByTestId("effective-normalization-preview")).toHaveTextContent("McLiveboard_archives");
    expect(screen.getByTestId("effective-normalization-preview")).toHaveTextContent("aws, gcp");
    expect(screen.getByTestId("partial-exclusion-disclosure")).toHaveTextContent("No matching target filename");
    expect(screen.getByTestId("confirm-partial-exclusion-checkbox")).toBeInTheDocument();
    expect(screen.getByTestId("launch-run-btn")).toBeDisabled();

    // Operator clicks Confirm on suggestion -> proposal transitions to MANUAL + included
    fireEvent.click(screen.getByTestId("confirm-suggestion-pair_01"));
    expect(curProps[0].status).toBe("MANUAL");
    expect(curProps[0].included).toBe(true);

    rerender(
      <JobSetupPage
        mode="folder"
        setMode={() => {}}
        runName="Review Batch"
        setRunName={() => {}}
        sourcePath="C:\\AWS"
        setSourcePath={() => {}}
        targetPath="C:\\gcp"
        setTargetPath={() => {}}
        manifestPath=""
        setManifestPath={() => {}}
        rules={{ ...DEFAULT_RULES, pair_prefixes: ["McLiveboard_archives"], environment_aliases: ["aws", "gcp"] }}
        setRules={() => {}}
        inspection={revInspection}
        proposals={curProps}
        setProposals={setProps}
        inspecting={false}
        launching={false}
        error={null}
        onInspect={async () => {}}
        onOpenRuleStudio={() => {}}
        onLaunchRun={async () => {}}
      />
    );
    expect(screen.getByTestId("launch-run-btn")).toBeEnabled();
  });

  it("renders Donezo-inspired Overview bento dashboard with genuine run metrics, gauge math, and global Ctrl+K search", () => {
    const nowIso = new Date().toISOString();
    const mockRuns: RunRecord[] = [
      {
        run_id: "run_pass_01",
        name: "Clean Orders Validation",
        mode: "single",
        status: "SUCCEEDED",
        outcome: "PASS",
        exit_code: 0,
        profile_id: null,
        config_fingerprint: "fp1",
        engine_version: "2.0.0",
        created_at: nowIso,
        started_at: nowIso,
        ended_at: nowIso,
        elapsed_seconds: 1.5,
        total_pairs: 1,
        completed_pairs: 1,
        passed_pairs: 1,
        failed_pairs: 0,
        error_pairs: 0,
        unpaired_count: 0,
        source_rows: 100,
        target_rows: 100,
        unique_keys_evaluated: 100,
        matched_records: 100,
        total_discrepancies: 0,
        overall_match_rate_pct: 100,
        error_message: null,
        config: {},
      },
      {
        run_id: "run_fail_02",
        name: "GCP Migration Mismatch Check",
        mode: "folder",
        status: "SUCCEEDED",
        outcome: "FAIL",
        exit_code: 2,
        profile_id: null,
        config_fingerprint: "fp2",
        engine_version: "2.0.0",
        created_at: nowIso,
        started_at: nowIso,
        ended_at: nowIso,
        elapsed_seconds: 4.2,
        total_pairs: 8,
        completed_pairs: 8,
        passed_pairs: 2,
        failed_pairs: 6,
        error_pairs: 0,
        unpaired_count: 0,
        source_rows: 5000,
        target_rows: 5000,
        unique_keys_evaluated: 5000,
        matched_records: 4500,
        total_discrepancies: 500,
        overall_match_rate_pct: 90,
        error_message: null,
        config: {},
      },
      {
        run_id: "run_active_03",
        name: "Live Running Shard Audit",
        mode: "shards",
        status: "RUNNING",
        outcome: null,
        exit_code: null,
        profile_id: null,
        config_fingerprint: "fp3",
        engine_version: "2.0.0",
        created_at: nowIso,
        started_at: nowIso,
        ended_at: null,
        elapsed_seconds: 8,
        total_pairs: 4,
        completed_pairs: 2,
        passed_pairs: 2,
        failed_pairs: 0,
        error_pairs: 0,
        unpaired_count: 0,
        source_rows: 0,
        target_rows: 0,
        unique_keys_evaluated: 0,
        matched_records: 0,
        total_discrepancies: 0,
        overall_match_rate_pct: 0,
        error_message: null,
        config: {},
      },
    ];

    const onFilter = vi.fn();
    const onImport = vi.fn();
    const onOpenRun = vi.fn();
    const onCancelRun = vi.fn(async () => {});
    const setSection = vi.fn();

    render(
      <AppShell
        section="overview"
        setSection={setSection}
        themeMode="light"
        resolvedTheme="light"
        setThemeMode={() => {}}
        health={{
          status: "ok",
          application: "ReconForge",
          version: "2.0.0",
          duckdb_version: "2.0.1",
          bind_host: "127.0.0.1",
          is_loopback_only: true,
        }}
        readyOk={true}
        authSession={{ auth_required: false, authenticated: true, role: "operator" }}
        generatingDemo={false}
        onGenerateDemo={async () => {}}
        onLogout={async () => {}}
        onOpenOnboarding={() => {}}
        runs={mockRuns}
        onOpenRun={onOpenRun}
      >
        <OverviewPage
          runs={mockRuns}
          totalRuns={3}
          loadingRuns={false}
          showOnboarding={false}
          canOperate={true}
          generatingDemo={false}
          onDismissOnboarding={() => {}}
          onStartValidation={() => setSection("setup")}
          onImportManifest={onImport}
          onReviewPairing={() => setSection("setup")}
          onRunDemo={async () => {}}
          onOpenRun={onOpenRun}
          onCancelRun={onCancelRun}
          onNavigateRunsFilter={onFilter}
          onNavigateHelp={() => setSection("help")}
        />
      </AppShell>
    );

    // 4 KPI cards reflect genuine DB counts (1 passed, 1 failed, 1 active out of 3 total)
    expect(screen.getByTestId("overview-total-runs")).toHaveTextContent("3");
    expect(screen.getByTestId("overview-kpi-succeeded")).toHaveTextContent("1");
    expect(screen.getByTestId("overview-kpi-failed")).toHaveTextContent("1");
    expect(screen.getByTestId("overview-kpi-active")).toHaveTextContent("1");

    // 180-deg Validation Outcomes gauge excludes RUNNING run: 1 / (1 + 1) = 50%
    expect(screen.getByTestId("validation-outcomes-rate")).toHaveTextContent("50%");
    expect(screen.getByTestId("validation-outcomes-gauge")).toHaveTextContent("2 completed run(s)");

    // Bento cards present with real data
    expect(screen.getByTestId("validation-analytics-card")).toBeInTheDocument();
    expect(screen.getByTestId("attention-required-card")).toHaveTextContent("GCP Migration Mismatch Check");
    expect(screen.getByTestId("pair-review-queue-card")).toBeInTheDocument();
    expect(screen.getByTestId("recent-runs-card")).toHaveTextContent("Clean Orders Validation");
    expect(screen.getByTestId("active-validation-card")).toHaveTextContent("Live Running Shard Audit");

    // Clicking KPI navigates to filtered runs
    fireEvent.click(screen.getByTestId("overview-kpi-failed"));
    expect(onFilter).toHaveBeenCalledWith({ outcome: "FAIL" });

    // Import manifest CTA routes cleanly
    fireEvent.click(screen.getByTestId("overview-import-manifest-btn"));
    expect(onImport).toHaveBeenCalledTimes(1);

    // Sidebar Learning Centre promo button navigates to Help & Learning
    fireEvent.click(screen.getByTestId("sidebar-open-help-btn"));
    expect(setSection).toHaveBeenCalledWith("help");

    // Global live search filters real runs and opens selected run
    const searchInput = screen.getByTestId("global-search-input");
    fireEvent.change(searchInput, { target: { value: "GCP Migration" } });
    const dropdown = screen.getByTestId("global-search-results");
    expect(dropdown).toHaveTextContent("GCP Migration Mismatch Check");
    fireEvent.click(screen.getByTestId("global-search-clear-btn"));
    expect(searchInput).toHaveValue("");
  });

  it("handles RedoValidationModal preflight changes, blockers, Start Fresh, and Review Config", async () => {
    const preflightSpy = vi.spyOn(apiClient, "getRerunPreflight").mockResolvedValue({
      original_run: {
        run_id: "run_orig_001",
        name: "Orders Daily Audit",
        mode: "single",
        status: "SUCCEEDED",
        outcome: "PASS",
        created_at: "2026-12-16T09:00:00Z",
        total_pairs: 1,
        source_desc: "src.csv",
        target_desc: "tgt.csv",
      },
      config_snapshot: {
        mode: "single",
        source_path: "/data/src.csv",
        target_path: "/data/tgt.csv",
        manifest_path: null,
        pair_overrides: null,
        rules: { ...DEFAULT_RULES, key_columns: ["ID"], abs_tol: 0.25 },
      },
      can_start_directly: true,
      requires_review: false,
      inputs_changed: true,
      pairing_changed: false,
      blockers: [],
      changes: {
        missing_inputs: [],
        modified_inputs: ["tgt.csv"],
        added_files: [],
        removed_files: [],
      },
      discovered_proposals: [],
    });

    const rerunSpy = vi.spyOn(apiClient, "rerunValidation").mockResolvedValue({
      run_id: "run_fresh_002",
      status: "QUEUED",
      run: {
        run_id: "run_fresh_002",
        name: "Orders Daily Audit (Rerun)",
        mode: "single",
        status: "QUEUED",
        outcome: null,
        exit_code: null,
        profile_id: null,
        rerun_of_run_id: "run_orig_001",
        config_fingerprint: "abc",
        engine_version: "2.0.0",
        created_at: "2026-12-16T10:00:00Z",
        started_at: null,
        ended_at: null,
        elapsed_seconds: 0,
        total_pairs: 1,
        completed_pairs: 0,
        passed_pairs: 0,
        failed_pairs: 0,
        error_pairs: 0,
        unpaired_count: 0,
        source_rows: 0,
        target_rows: 0,
        unique_keys_evaluated: 0,
        matched_records: 0,
        total_discrepancies: 0,
        overall_match_rate_pct: 0,
        error_message: null,
        config: {},
      },
    });

    const onStartedFresh = vi.fn();
    const onReviewConfig = vi.fn();
    render(
      <RedoValidationModal
        runId="run_orig_001"
        onClose={() => {}}
        onStartedFresh={onStartedFresh}
        onReviewConfig={onReviewConfig}
      />
    );

    expect(await screen.findByTestId("redo-changes-banner")).toHaveTextContent("Modified file content: tgt.csv");
    expect(screen.getByTestId("redo-start-fresh-btn")).toBeEnabled();

    fireEvent.click(screen.getByTestId("redo-review-config-btn"));
    expect(onReviewConfig).toHaveBeenCalledTimes(1);

    const openSpy = vi.spyOn(window, "open").mockReturnValue(null);
    fireEvent.click(screen.getByTestId("redo-start-fresh-btn"));
    await waitFor(() => {
      expect(rerunSpy).toHaveBeenCalledWith(
        "run_orig_001",
        expect.objectContaining({ name: "Orders Daily Audit (Rerun)" })
      );
      expect(onStartedFresh).toHaveBeenCalledWith(
        expect.objectContaining({ run_id: "run_fresh_002" }),
        null
      );
    });
    openSpy.mockRestore();

    // Missing file blocker disables direct rerun
    preflightSpy.mockResolvedValueOnce({
      original_run: {
        run_id: "run_blocked",
        name: "Missing Input Run",
        mode: "single",
        status: "FAILED",
        outcome: "ERROR",
        created_at: "2026-12-16T09:00:00Z",
        total_pairs: 1,
        source_desc: "src.csv",
        target_desc: "tgt.csv",
      },
      config_snapshot: {
        mode: "single",
        source_path: "/data/missing.csv",
        target_path: "/data/tgt.csv",
        manifest_path: null,
        pair_overrides: null,
        rules: DEFAULT_RULES,
      },
      can_start_directly: false,
      requires_review: false,
      inputs_changed: true,
      pairing_changed: false,
      blockers: ["Original input file(s) unavailable: missing.csv"],
      changes: {
        missing_inputs: ["missing.csv"],
        modified_inputs: [],
        added_files: [],
        removed_files: [],
      },
      discovered_proposals: [],
    });

    const { unmount } = render(
      <RedoValidationModal
        runId="run_blocked"
        onClose={() => {}}
        onStartedFresh={vi.fn()}
        onReviewConfig={vi.fn()}
      />
    );
    expect(await screen.findByTestId("redo-blockers-alert")).toHaveTextContent("missing.csv");
    const blockedButtons = screen.getAllByTestId("redo-start-fresh-btn");
    expect(blockedButtons[blockedButtons.length - 1]).toBeDisabled();
    unmount();
    preflightSpy.mockRestore();
    rerunSpy.mockRestore();
  });

  it("renders Refresh Cache controls in AppShell & SettingsPage and resets JobSetupPage on fresh draft", () => {
    const onRefreshCache = vi.fn().mockResolvedValue(undefined);
    const onStartFreshDraft = vi.fn();

    const { rerender } = render(
      <AppShell
        section="settings"
        setSection={() => {}}
        themeMode="light"
        resolvedTheme="light"
        setThemeMode={() => {}}
        health={{ status: "ok", application: "ReconForge", version: "2.0.0", is_loopback_only: true }}
        readyOk={true}
        authSession={{ auth_required: false, authenticated: true, role: "operator" }}
        generatingDemo={false}
        onGenerateDemo={async () => {}}
        onRefreshCache={onRefreshCache}
        onLogout={async () => {}}
        onOpenOnboarding={() => {}}
      >
        <SettingsPage
          themeMode="light"
          resolvedTheme="light"
          lightFinish="ceramic"
          setThemeMode={() => {}}
          setLightFinish={() => {}}
          onboardingCompleted={true}
          onReplayOnboarding={() => {}}
          health={{ status: "ok", application: "ReconForge", version: "2.0.0", is_loopback_only: true }}
          readyOk={true}
          authSession={{ auth_required: false, authenticated: true, role: "operator" }}
          onRefreshCache={onRefreshCache}
          lastCacheRefresh={{
            refreshedAt: "2026-12-16T12:00:00Z",
            message: "Frontend state refreshed cleanly.",
            staleTempDirsCleaned: 2,
            activeRunsPreserved: 1,
            backendDerivedCaches: [],
          }}
        />
      </AppShell>
    );

    fireEvent.click(screen.getByTestId("refresh-cache-btn"));
    fireEvent.click(screen.getByTestId("settings-refresh-cache-btn"));
    expect(onRefreshCache).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId("settings-cache-status")).toHaveTextContent("Stale temp dirs cleaned: 2");
    expect(screen.getByTestId("settings-cache-status")).toHaveTextContent("Active runs preserved: 1");

    // JobSetupPage draftId reset + Redo banner
    rerender(
      <JobSetupPage
        mode="single"
        setMode={() => {}}
        runName="Old Draft"
        setRunName={() => {}}
        sourcePath="/a.csv"
        setSourcePath={() => {}}
        targetPath="/b.csv"
        setTargetPath={() => {}}
        manifestPath=""
        setManifestPath={() => {}}
        rules={DEFAULT_RULES}
        setRules={() => {}}
        inspection={null}
        proposals={[]}
        setProposals={() => {}}
        inspecting={false}
        launching={false}
        error={null}
        onInspect={async () => {}}
        onOpenRuleStudio={() => {}}
        onLaunchRun={async () => {}}
        draftId="draft-1"
        initialWizardStep={4}
        rerunOfRunId="run_prev_9"
        onStartFreshDraft={onStartFreshDraft}
      />
    );
    expect(screen.getByTestId("redo-draft-banner")).toHaveTextContent("run_prev_9");
    expect(screen.getByTestId("wizard-step-indicator")).toHaveTextContent("Step 4 of 5");
    fireEvent.click(screen.getByTestId("jobsetup-fresh-draft-btn"));
    expect(onStartFreshDraft).toHaveBeenCalledTimes(1);

    rerender(
      <JobSetupPage
        mode="single"
        setMode={() => {}}
        runName=""
        setRunName={() => {}}
        sourcePath=""
        setSourcePath={() => {}}
        targetPath=""
        setTargetPath={() => {}}
        manifestPath=""
        setManifestPath={() => {}}
        rules={DEFAULT_RULES}
        setRules={() => {}}
        inspection={null}
        proposals={[]}
        setProposals={() => {}}
        inspecting={false}
        launching={false}
        error={null}
        onInspect={async () => {}}
        onOpenRuleStudio={() => {}}
        onLaunchRun={async () => {}}
        draftId="draft-2"
        initialWizardStep={1}
      />
    );
    expect(screen.getByTestId("wizard-step-indicator")).toHaveTextContent("Step 1 of 5");
    expect(screen.queryByTestId("redo-draft-banner")).not.toBeInTheDocument();
  });

  it("restructured RunWorkspacePage omits standalone Diagnostics & bottom strip, renders Run/Input Summary, dynamic tabs, keyboard nav & Horizontal/Vertical Excel panes", async () => {
    const getRunSpy = vi.spyOn(apiClient, "getRun").mockResolvedValue({
      run_id: "run_restructure_1",
      name: "Restructured Tab Audit",
      mode: "folder",
      status: "SUCCEEDED",
      outcome: "FAIL",
      exit_code: 1,
      profile_id: null,
      rerun_of_run_id: "run_parent_0",
      config_fingerprint: "hash1234567890",
      engine_version: "2.0.0",
      created_at: "2026-12-16T10:00:00Z",
      started_at: "2026-12-16T10:00:01Z",
      ended_at: "2026-12-16T10:00:03Z",
      elapsed_seconds: 2.34,
      total_pairs: 1,
      completed_pairs: 1,
      passed_pairs: 0,
      failed_pairs: 1,
      error_pairs: 0,
      unpaired_count: 0,
      source_rows: 2,
      target_rows: 2,
      unique_keys_evaluated: 2,
      matched_records: 1,
      total_discrepancies: 1,
      overall_match_rate_pct: 50,
      error_message: null,
      config: { mode: "folder", rules: { ...DEFAULT_RULES, abs_tol: 0.01, key_columns: ["ID"] } },
      input_manifest: {
        mode: "folder",
        source_label: "AWS",
        target_label: "gcp",
        manifest_sha256: null,
        manifest_size_bytes: null,
        files: [
          {
            role: "source",
            pair_index: 1,
            feed_name: "Orders",
            name: "orders_src.csv",
            file_format: "CSV",
            size_bytes: 512,
            mtime_ns: 1,
            sha256: "aaaaaaaaaaaaaaaa",
            currently_available: true,
          },
          {
            role: "target",
            pair_index: 1,
            feed_name: "Orders",
            name: "orders_tgt.csv",
            file_format: "CSV",
            size_bytes: 540,
            mtime_ns: 2,
            sha256: "bbbbbbbbbbbbbbbb",
            currently_available: false,
          },
        ],
      },
      pairs: [
        {
          index: 1,
          feed_name: "Orders",
          status: "FAIL",
          exit_code: 1,
          error_message: "",
          source_file_name: "orders_src.csv",
          target_file_name: "orders_tgt.csv",
          source_sha256: "aaaaaaaaaaaaaaaa",
          target_sha256: "bbbbbbbbbbbbbbbb",
          config_fingerprint: "cfg123",
          keys: ["ID"],
          source_rows: 2,
          target_rows: 2,
          unique_keys_evaluated: 2,
          matched: 1,
          value_mismatch: 1,
          only_in_src: 0,
          only_in_tgt: 0,
          duplicates_src: 0,
          duplicates_tgt: 0,
          total_discrepancies: 1,
          key_match_rate_pct: 100,
          overall_match_rate_pct: 50,
          schema_drift_count: 1,
          top_mismatched_cols: "AMOUNT (1)",
          elapsed_seconds: 1.5,
          valid_key_rows_src: 2,
          valid_key_rows_tgt: 2,
          distinct_keys_src: 2,
          distinct_keys_tgt: 2,
          aligned_records: 2,
          invalid_keys_src: 0,
          invalid_keys_tgt: 0,
          quarantined_src: 0,
          quarantined_tgt: 0,
          repaired_rows_src: 0,
          repaired_rows_tgt: 0,
          compared_columns: ["AMOUNT", "NOTES"],
          schema_drift: { only_in_source: [], only_in_target: ["EXTRA_COL"] },
          column_mismatches: { AMOUNT: 1 },
          diagnostics: [
            {
              column: "AMOUNT",
              classifier_id: "INSUFFICIENT_EVIDENCE",
              confidence_pct: 25,
              sample_count: 1,
              matched_pattern_count: 1,
              denominator: 1,
              evidence_summary: "Only 1 mismatching row(s) observed (minimum 5 required for statistical pattern classification).",
              example_source: "100.00",
              example_target: "125.00",
              example_transform: "100.00 -> 125.00",
              explanation: "Small sample size (< 5 mismatched rows); no statistical drift pattern asserted.",
              is_advisory: true,
            },
          ],
          aggregates: [
            {
              column: "AMOUNT",
              is_numeric: true,
              distinct_is_approximate: false,
              distinct_method: "exact",
              src_nulls: 0,
              tgt_nulls: 0,
              src_distinct: 2,
              tgt_distinct: 2,
              src_sum: "200.00",
              tgt_sum: "225.00",
              sum_diff: "25.00",
              src_avg: "100.00",
              tgt_avg: "112.50",
              src_min: "100.00",
              src_max: "100.00",
              tgt_min: "100.00",
              tgt_max: "125.00",
            },
            {
              column: "NOTES",
              is_numeric: false,
              distinct_is_approximate: false,
              distinct_method: "exact",
              src_nulls: 0,
              tgt_nulls: 0,
              src_distinct: 2,
              tgt_distinct: 2,
              src_sum: null,
              tgt_sum: null,
              sum_diff: null,
              src_avg: null,
              tgt_avg: null,
              src_min: null,
              src_max: null,
              tgt_min: null,
              tgt_max: null,
            },
          ],
          peak_rss_mb: 64,
        },
      ],
      artifacts: [
        {
          artifact_id: "art_xlsx_1",
          run_id: "run_restructure_1",
          pair_index: 1,
          feed_name: "Orders",
          kind: "pair_excel",
          file_name: "orders_report.xlsx",
          media_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          size_bytes: 20480,
          created_at: "2026-12-16T10:00:03Z",
          download_url: "/api/runs/run_restructure_1/artifacts/art_xlsx_1",
        },
      ],
    });

    const excelSpy = vi.spyOn(apiClient, "getPairExcelPreview").mockResolvedValue({
      run_id: "run_restructure_1",
      pair_index: 1,
      feed_name: "Orders",
      source_file_name: "orders_src.csv",
      target_file_name: "orders_tgt.csv",
      artifact_id: "art_xlsx_1",
      file_name: "orders_report.xlsx",
      download_url: "/api/runs/run_restructure_1/artifacts/art_xlsx_1",
      read_only_streamed: false,
      sheets: [
        { name: "Summary", rows: 5, cols: 2 },
        { name: "Reconciliation Report", rows: 3, cols: 5 },
      ],
      active_sheet: "Reconciliation Report",
      total_rows: 3,
      total_cols: 5,
      filtered_body_rows: 2,
      offset: 0,
      limit: 200,
      next_offset: null,
      freeze_rows: 1,
      freeze_cols: 1,
      col_letters: ["A", "B", "C", "D", "E"],
      col_widths: [100, 120, 120, 32, 120],
      header_rows: [
        {
          row_num: 1,
          cells: [
            { v: "ID", bg: "#D97706", fg: "#FFFFFF", bold: true, italic: false, align: "center", num_fmt: null },
            { v: "status", bg: "#1E3A5F", fg: "#FFFFFF", bold: true, italic: false, align: "center", num_fmt: null },
            { v: "source_AMOUNT", bg: "#1E3A5F", fg: "#FFFFFF", bold: true, italic: false, align: "center", num_fmt: null },
            { v: " ", bg: "#CBD5E1", fg: null, bold: false, italic: false, align: "center", num_fmt: null },
            { v: "target_AMOUNT", bg: "#1E3A5F", fg: "#FFFFFF", bold: true, italic: false, align: "center", num_fmt: null },
          ],
        },
      ],
      rows: [
        {
          row_num: 2,
          cells: [
            { v: "ID-1", bg: null, fg: null, bold: false, italic: false, align: "left", num_fmt: null },
            { v: "VALUE_MISMATCH", bg: null, fg: null, bold: true, italic: false, align: "center", num_fmt: null },
            { v: "100.00", bg: "#FEE2E2", fg: null, bold: true, italic: false, align: "right", num_fmt: "0.00" },
            { v: "", bg: "#CBD5E1", fg: null, bold: false, italic: false, align: "center", num_fmt: null },
            { v: "125.00", bg: "#FEE2E2", fg: null, bold: true, italic: false, align: "right", num_fmt: "0.00" },
          ],
        },
        {
          row_num: 3,
          cells: [
            { v: "ID-2", bg: null, fg: null, bold: false, italic: false, align: "left", num_fmt: null },
            { v: "ONLY_IN_SRC", bg: null, fg: null, bold: true, italic: false, align: "center", num_fmt: null },
            { v: "50.00", bg: "#F1F5F9", fg: null, bold: false, italic: false, align: "right", num_fmt: "0.00" },
            { v: "", bg: "#CBD5E1", fg: null, bold: false, italic: false, align: "center", num_fmt: null },
            { v: "NULL", bg: "#F1F5F9", fg: null, bold: false, italic: false, align: "right", num_fmt: null },
          ],
        },
      ],
    });

    render(
      <RunWorkspacePage
        activeRunId="run_restructure_1"
        recentRuns={[]}
        onSelectRun={() => {}}
        onStartNewValidation={() => {}}
      />
    );

    // Confirm redundant panels DO NOT EXIST anywhere in the DOM
    expect(await screen.findByTestId("run-summary-section")).toBeInTheDocument();
    expect(screen.queryByTestId("kroma-workbench-grid")).not.toBeInTheDocument();
    expect(screen.queryByTestId("workbench-right-diagnostics")).not.toBeInTheDocument();
    expect(screen.queryByTestId("results-next-actions")).not.toBeInTheDocument();

    // Run Summary + Input Summary + Missing historical file notice
    expect(screen.getByTestId("run-summary-name")).toHaveTextContent("Restructured Tab Audit");
    expect(screen.getByTestId("run-summary-match-rate")).toHaveTextContent("50.00%");
    expect(screen.getByTestId("input-availability-warning")).toBeInTheDocument();
    expect(screen.getByTestId("input-summary-table")).toHaveTextContent("Unavailable now");

    // Dynamic tab counts (3 findings: INSUFFICIENT_EVIDENCE + schema_drift + matched subset; 1 artifact)
    expect(screen.getByTestId("pair-tab-excel")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("pair-tab-count-diagnostics")).toHaveTextContent("(3)");
    expect(screen.getByTestId("pair-tab-count-schema_artifacts")).toHaveTextContent("(1)");

    // Horizontal vs Vertical split Source A & Target B comparison
    expect(await screen.findByTestId("excel-source-pane")).toHaveTextContent("100.00");
    expect(screen.getByTestId("excel-target-pane")).toHaveTextContent("125.00");
    expect(screen.getByTestId("excel-target-pane")).toHaveTextContent("— (Not in Target)");
    expect(screen.getByTestId("excel-comparison-panes")).toHaveAttribute("data-layout", "horizontal");

    fireEvent.click(screen.getByTestId("excel-layout-vertical"));
    expect(screen.getByTestId("excel-comparison-panes")).toHaveAttribute("data-layout", "vertical");

    // Keyboard navigation from Tab 1 -> Tab 2 (Drift Diagnostics) shows INSUFFICIENT_EVIDENCE safely
    fireEvent.keyDown(screen.getByTestId("pair-tab-excel"), { key: "ArrowRight" });
    expect(screen.getByTestId("diagnostics-panel")).toHaveTextContent("Insufficient Evidence");

    // Navigate to Control Totals -> numeric diffs shown, text column omits invented numeric sum
    fireEvent.click(screen.getByTestId("pair-tab-totals"));
    expect(screen.getByTestId("control-totals-panel")).toHaveTextContent("225.00");
    expect(screen.getByTestId("control-totals-panel")).toHaveTextContent("N/A");

    // Navigate to Schema & Exports
    fireEvent.click(screen.getByTestId("pair-tab-schema_artifacts"));
    expect(screen.getByTestId("schema-exports-panel")).toHaveTextContent("orders_report.xlsx");
    expect(screen.getByTestId("schema-exports-panel")).toHaveTextContent("EXTRA_COL");

    getRunSpy.mockRestore();
    excelSpy.mockRestore();
  });
});

describe("Help & Learning Centre, Guided Tours, Contextual Links, and Capability Truthfulness", () => {
  it("renders all 9 modules A-I cleanly, searchable docs, interactive PK demo, quizzes, capability matrix, and honest resettable progress", () => {
    window.localStorage.setItem("reconforge_theme_mode", "dark");
    window.localStorage.removeItem("reconforge_help_progress_v1");

    const onStartVal = vi.fn();
    const onReplayOnb = vi.fn();
    const onStartTour = vi.fn();

    render(
      <HelpPage
        onStartValidation={onStartVal}
        onReplayOnboarding={onReplayOnb}
        onStartGuidedTour={onStartTour}
      />
    );

    expect(screen.getByTestId("help-hero-card")).toHaveTextContent("Learn ReconForge");
    expect(screen.getByTestId("help-progress-modules-count")).toHaveTextContent("0 / 9");
    expect(HELP_MODULES).toHaveLength(9);

    // Module A & B stay truthful to 5-step wizard (no removed Step 6 instructions)
    const modA = screen.getByTestId("help-content-module-a");
    expect(modA.textContent).not.toMatch(/Step 6|6-step/i);

    fireEvent.click(screen.getByTestId("help-nav-module-b"));
    const modB = screen.getByTestId("help-content-module-b");
    expect(modB).toHaveTextContent("New Validation: 5-Step User Guide");
    expect(modB.textContent).not.toMatch(/Step 6|6-step/i);

    // Module C interactive primary key table demo
    fireEvent.click(screen.getByTestId("help-nav-module-c"));
    fireEvent.click(screen.getByTestId("pk-demo-choice-Customer_ID"));
    expect(screen.getByTestId("pk-demo-result")).toHaveTextContent(/DUPLICATE_IN_SOURCE_A/i);
    fireEvent.click(screen.getByTestId("pk-demo-choice-Composite"));
    expect(screen.getByTestId("pk-demo-result")).toHaveTextContent(/100% Composite Key/i);

    // Module F interactive Horizontal / Vertical Excel layout showcase
    fireEvent.click(screen.getByTestId("help-nav-module-f"));
    expect(screen.getByTestId("help-content-module-f")).toHaveTextContent("Horizontal");

    // Module I Explicit Platform Capability Matrix (3 categories)
    fireEvent.click(screen.getByTestId("help-nav-module-i"));
    const matrix = screen.getByTestId("platform-capability-matrix");
    expect(matrix).toHaveTextContent("Available now");
    expect(matrix).toHaveTextContent("Available with limitations");
    expect(matrix).toHaveTextContent("Planned / not yet available");

    // Module A knowledge check & progress completion + reset without touching theme setting
    fireEvent.click(screen.getByTestId("help-nav-module-a"));
    fireEvent.click(screen.getByTestId("quiz-q-row-count-opt-1"));
    expect(screen.getByTestId("quiz-q-row-count-feedback")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("mark-complete-module-a"));
    expect(screen.getByTestId("help-progress-modules-count")).toHaveTextContent("1 / 9");

    fireEvent.click(screen.getByTestId("help-reset-progress-btn"));
    expect(screen.getByTestId("help-progress-modules-count")).toHaveTextContent("0 / 9");
    expect(window.localStorage.getItem("reconforge_theme_mode")).toBe("dark");

    // Live Help Search + Empty State
    const searchInput = screen.getByTestId("help-search-input");
    fireEvent.change(searchInput, { target: { value: "prefix" } });
    expect(screen.getByTestId("help-search-results")).toBeInTheDocument();

    fireEvent.change(searchInput, { target: { value: "zzzz_unmatched_query_term_999" } });
    expect(screen.getByTestId("help-search-empty")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("help-tab-tours"));
    fireEvent.click(screen.getByTestId(`start-${GUIDED_TOURS[0].id}`));
    expect(onStartTour).toHaveBeenCalledWith(GUIDED_TOURS[0]);
  });

  it("supports contextual HelpContextLink navigation and GuidedTourOverlay stepping", () => {
    const openSpy = vi.fn();
    const nextSpy = vi.fn();
    const prevSpy = vi.fn();
    const finishSpy = vi.fn();
    const skipSpy = vi.fn();
    const restartSpy = vi.fn();

    render(
      <div>
        <HelpNavigationProvider value={{ openHelpTopic: openSpy }}>
          <HelpContextLink moduleId="module-e" searchHint="redo validation" testId="test-ctx-help" />
        </HelpNavigationProvider>
        <div data-testid={GUIDED_TOURS[0].steps[0].targetTestId}>Target Element</div>
        <GuidedTourOverlay
          tour={GUIDED_TOURS[0]}
          stepIndex={0}
          onNext={nextSpy}
          onPrev={prevSpy}
          onSkip={skipSpy}
          onFinish={finishSpy}
          onRestart={restartSpy}
        />
      </div>
    );

    fireEvent.click(screen.getByTestId("test-ctx-help"));
    expect(openSpy).toHaveBeenCalledWith("module-e", "redo validation");

    const overlay = screen.getByTestId("guided-tour-overlay");
    expect(overlay).toHaveTextContent(GUIDED_TOURS[0].steps[0].title);
    fireEvent.click(screen.getByTestId("tour-next-btn"));
    expect(nextSpy).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByTestId("tour-restart-btn"));
    expect(restartSpy).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByTestId("tour-skip-btn"));
    expect(skipSpy).toHaveBeenCalledTimes(1);
  });
});
