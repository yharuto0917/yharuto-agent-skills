import { describe, expect, it } from "vitest";
import {
  buildSeedPayload,
  findBundledChallenge,
  loadBundledChallenges,
  loadBundledPatterns,
  loadBundledSessions,
} from "../db/seed-data";
import {
  DojoGateError,
  DomainError,
  applyDojoSubmission,
  applyGuidedHintIncrement,
  applyGuidedSubmission,
  applyLearnCompletion,
  assertDojoEligible,
  buildMasteryAnalytics,
  buildRuleExport,
  buildSabotageSession,
  createInitialMasteryRecords,
  gradeAuditSubmission,
  isLocalOrigin,
  redactSessionForClient,
} from "../db/domain";
import { parseMermaidFlowchart } from "../pages/_components/MermaidDiagram";
import { matchesPatternQuery } from "../pages/_components/types";
import {
  DojoGenerateSchema,
  PatternCardSchema,
  PatternIdSchema,
  PrimarySourceSchema,
  ResetMasterySchema,
  SabotageChallengeSchema,
  SessionBundleSchema,
  SubmitAuditSchema,
  type MasteryRecord,
  type PatternCard,
  type SabotageChallenge,
  type SessionBundle,
} from "../shared/types";

function makeSamplePattern(overrides: Partial<PatternCard> = {}): PatternCard {
  return {
    id: "L1-01",
    level: 1,
    lens: "slop",
    title: "過剰防御とエラー握りつぶし",
    summary: "失敗を空 catch で握りつぶし、障害を隠蔽するパターン。",
    why: {
      explanation: "例外を握りつぶすと原因追跡が不可能になり、不正データが後段へ流れる。",
      mermaid: 'flowchart LR\n  A["DB Error"] --> B["Empty Catch"] --> C["Silent Failure"]',
    },
    contrast: {
      language: "typescript",
      badTitle: "Bad: 空 catch で [] を返す",
      badCode: "try { return await load(); } catch { return []; }",
      goodTitle: "Good: 構造化エラーを伝播",
      goodCode: "return await load();",
    },
    signal: {
      question: "catch ブロック内でログや再送出なしにフォールバック値を返していないか？",
      diffTokens: ["catch {}", "catch (e) {}"],
    },
    primarySources: [
      {
        label: "MDN try...catch",
        url: "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Statements/try...catch",
      },
    ],
    workedExample: {
      file: "workbench/db/loader.ts",
      diff: [
        "--- a/workbench/db/loader.ts",
        "+++ b/workbench/db/loader.ts",
        "@@ -10,4 +10,8 @@ export async function fetchItems() {",
        "   const rows = await queryDb();",
        "+  try {",
        "+    return parseRows(rows);",
        "+  } catch {",
        "+    return [];",
        "+  }",
        " }",
      ].join("\n"),
      thoughtTrace: [
        {
          step: 1,
          focusLine: 11,
          title: "try/catch の範囲を確認",
          note: "parseRows の例外を握りつぶしている。",
        },
        {
          step: 2,
          focusLine: 13,
          title: "空 catch を発見",
          note: "エラー原因を捨てて空配列を返している。",
        },
      ],
      fixPrompt: "L1-01 に従い空 catch を削除し、呼び出し元へ構造化エラーを伝播させてください。",
    },
    ...overrides,
  };
}

function makeSampleSession(overrides: Partial<SessionBundle> = {}): SessionBundle {
  return {
    id: "sess-test-1",
    featureTitle: "監査セッション取得の差分レビュー",
    summary: "サンプル差分に対する監査テスト。",
    mode: "guided",
    dataflowMermaid: 'flowchart LR\n  A["Route"] --> B["Domain"] --> C["D1"]',
    deterministicChecks: [
      { tool: "typecheck", status: "passed", summary: "0 errors" },
    ],
    files: [
      {
        path: "workbench/db/loader.ts",
        importance: "critical",
        triageReason: "データ読み込み境界を変更しているため最優先。",
        diff: [
          "--- a/workbench/db/loader.ts",
          "+++ b/workbench/db/loader.ts",
          "@@ -10,3 +10,7 @@",
          " const rows = await queryDb();",
          "+try {",
          "+  return parseRows(rows);",
          "+} catch {",
          "+  return [];",
          "+}",
        ].join("\n"),
        highlightRange: { startLine: 11, endLine: 15 },
      },
      {
        path: "package-lock.json",
        importance: "boilerplate",
        triageReason: "自動生成 lockfile のため低優先。",
        diff: "@@ -1,2 +1,2 @@\n- \"version\": \"1.0.0\"\n+ \"version\": \"1.0.1\"",
      },
    ],
    primaryPatternIds: ["L1-01"],
    candidatePatternIds: ["L1-01", "L1-04", "L2-05"],
    learnAnnotations: [
      {
        file: "workbench/db/loader.ts",
        line: 13,
        phase: "signal",
        title: "空 catch",
        body: "失敗を隠蔽するシグナル。",
      },
    ],
    fixPreview: {
      promptTemplate: "SECRET_FIX_PROMPT_DO_NOT_LEAK",
      afterCode: "return parseRows(rows);",
    },
    guidedHints: [
      { level: 1, title: "L1 Hint", body: "入出力境界を確認" },
      { level: 2, title: "L2 Hint", body: "loader.ts の例外処理を確認" },
      { level: 3, title: "L3 Hint", body: "SECRET_L3_HINT_ANSWER" },
    ],
    groundTruth: [
      {
        patternId: "L1-01",
        file: "workbench/db/loader.ts",
        startLine: 11,
        endLine: 15,
        explanation: "SECRET_GROUND_TRUTH_EXPLANATION",
        fixSuggestion: "SECRET_GROUND_TRUTH_FIX",
      },
    ],
    ...overrides,
  };
}

describe("redactSessionForClient", () => {
  it("redacts groundTruth, primaryPatternIds, hints, annotations, and fixPreview in active dojo sessions", () => {
    const dojoBundle = makeSampleSession({
      mode: "dojo",
      primaryPatternIds: ["L3-03"],
      candidatePatternIds: [],
      groundTruth: [
        {
          patternId: "L3-03",
          file: "workbench/db/loader.ts",
          startLine: 11,
          endLine: 15,
          explanation: "SECRET_DOJO_EXPLANATION",
          fixSuggestion: "SECRET_DOJO_FIX",
        },
      ],
    });

    const redacted = redactSessionForClient(
      dojoBundle,
      {
        status: "active",
        unlockedHintLevel: 2,
        createdAt: "2026-01-01T00:00:00.000Z",
        completedAt: null,
      },
      ["L1-01", "L1-04"],
      null,
    );

    expect(redacted.groundTruth).toBeNull();
    expect(redacted.primaryPatternIds).toEqual([]);
    expect(redacted.candidatePatternIds).toEqual([]);
    expect(redacted.guidedHints).toEqual([]);
    expect(redacted.learnAnnotations).toEqual([]);
    expect(redacted.fixPreview).toBeNull();
    expect(redacted.eligibleDojoPatternIds).toEqual(["L1-01", "L1-04"]);
    expect(redacted.files.every((f) => f.highlightRange === undefined)).toBe(
      true,
    );

    const serialized = JSON.stringify(redacted);
    expect(serialized).not.toContain("highlightRange");
    expect(serialized).not.toContain("SECRET_DOJO_EXPLANATION");
    expect(serialized).not.toContain("SECRET_DOJO_FIX");
    expect(serialized).not.toContain("SECRET_FIX_PROMPT_DO_NOT_LEAK");
    expect(serialized).not.toContain("SECRET_L3_HINT_ANSWER");
    expect(serialized).not.toContain("L3-03");
  });

  it("slices guidedHints strictly up to unlockedHintLevel in active guided sessions", () => {
    const guidedBundle = makeSampleSession({ mode: "guided" });

    const level0 = redactSessionForClient(
      guidedBundle,
      {
        status: "active",
        unlockedHintLevel: 0,
        createdAt: "2026-01-01T00:00:00.000Z",
        completedAt: null,
      },
      ["L1-01"],
      null,
    );
    expect(level0.guidedHints).toEqual([]);
    expect(level0.groundTruth).toBeNull();
    expect(level0.fixPreview).toBeNull();
    expect(level0.primaryPatternIds).toEqual([]);
    expect(level0.candidatePatternIds).toEqual(["L1-01", "L1-04", "L2-05"]);

    const level1 = redactSessionForClient(
      guidedBundle,
      {
        status: "active",
        unlockedHintLevel: 1,
        createdAt: "2026-01-01T00:00:00.000Z",
        completedAt: null,
      },
      ["L1-01"],
      null,
    );
    expect(level1.guidedHints.map((h) => h.level)).toEqual([1]);
    expect(JSON.stringify(level1)).not.toContain("SECRET_L3_HINT_ANSWER");

    const level2 = redactSessionForClient(
      guidedBundle,
      {
        status: "active",
        unlockedHintLevel: 2,
        createdAt: "2026-01-01T00:00:00.000Z",
        completedAt: null,
      },
      ["L1-01"],
      null,
    );
    expect(level2.guidedHints.map((h) => h.level)).toEqual([1, 2]);
  });

  it("reveals full groundTruth and fixPreview in learn mode or completed sessions", () => {
    const learnBundle = makeSampleSession({ mode: "learn" });
    const learnView = redactSessionForClient(
      learnBundle,
      {
        status: "active",
        unlockedHintLevel: 0,
        createdAt: "2026-01-01T00:00:00.000Z",
        completedAt: null,
      },
      [],
      null,
    );
    expect(learnView.groundTruth).toHaveLength(1);
    expect(learnView.fixPreview?.promptTemplate).toBe(
      "SECRET_FIX_PROMPT_DO_NOT_LEAK",
    );
    expect(learnView.primaryPatternIds).toEqual(["L1-01"]);

    const dojoCompleted = redactSessionForClient(
      makeSampleSession({ mode: "dojo" }),
      {
        status: "completed",
        unlockedHintLevel: 0,
        createdAt: "2026-01-01T00:00:00.000Z",
        completedAt: "2026-01-01T00:05:00.000Z",
      },
      ["L1-01"],
      null,
    );
    expect(dojoCompleted.groundTruth).toHaveLength(1);
    expect(dojoCompleted.primaryPatternIds).toEqual(["L1-01"]);
  });
});

describe("assertDojoEligible (Iron Pedagogical Rule)", () => {
  const now = new Date("2026-06-01T12:00:00.000Z");
  const demoRecords = createInitialMasteryRecords(
    ["L1-01", "L1-04", "L2-02", "L3-03", "L4-01"],
    "demo",
    now,
  );
  const masteryMap = new Map<string, MasteryRecord>(
    demoRecords.map((r) => [r.patternId, r]),
  );

  it("allows patterns with guidedClears >= 2", () => {
    expect(() => assertDojoEligible(["L1-01", "L1-04"], masteryMap)).not.toThrow();
  });

  it("rejects unseen or guidedClears < 2 patterns with DojoGateError (HTTP 422)", () => {
    expect(() => assertDojoEligible(["L2-02"], masteryMap)).toThrowError(
      DojoGateError,
    );
    try {
      assertDojoEligible(["L1-01", "L3-03", "L4-01"], masteryMap);
    } catch (err: unknown) {
      expect(err).toBeInstanceOf(DojoGateError);
      if (err instanceof DojoGateError) {
        expect(err.statusCode).toBe(422);
        expect(err.code).toBe("DOJO_GATE_LOCKED");
        expect(err.blockedPatternIds).toEqual(["L3-03", "L4-01"]);
      }
    }
  });

  it("rejects empty pattern list with DomainError (HTTP 422)", () => {
    expect(() => assertDojoEligible([], masteryMap)).toThrowError(DomainError);
  });
});

describe("Mastery transitions & Spaced Repetition", () => {
  const t0 = new Date("2026-06-01T00:00:00.000Z");

  it("seeds demo mastery with L1-01 and L1-04 due for Dojo, L2-02 and L3-03 learned", () => {
    const records = createInitialMasteryRecords(
      ["L1-01", "L1-04", "L2-02", "L3-03", "L4-04"],
      "demo",
      t0,
    );
    const byId = new Map(records.map((r) => [r.patternId, r]));

    expect(byId.get("L1-01")?.stage).toBe("guided_2");
    expect(byId.get("L1-01")?.guidedClears).toBe(2);
    expect(Date.parse(byId.get("L1-01")?.nextReviewAt ?? "")).toBeLessThan(
      t0.getTime(),
    );
    expect(byId.get("L1-04")?.stage).toBe("guided_2");
    expect(byId.get("L2-02")?.stage).toBe("learned");
    expect(byId.get("L3-03")?.stage).toBe("learned");
    expect(byId.get("L4-04")?.stage).toBe("unseen");
  });

  it("progresses unseen -> learned -> guided_1 -> guided_2 -> mastered with 1->3->7->14->30d intervals and resets to 1d on miss", () => {
    const initial = createInitialMasteryRecords(["L2-01"], "zero", t0)[0];
    expect(initial).toBeDefined();
    if (!initial) return;

    const afterLearn = applyLearnCompletion(initial, t0);
    expect(afterLearn.stage).toBe("learned");
    expect(afterLearn.learnCompleted).toBe(1);

    const afterHint = applyGuidedHintIncrement(afterLearn, t0);
    expect(afterHint.totalHintsUsed).toBe(1);

    const afterGuidedFail = applyGuidedSubmission(afterHint, false, t0);
    expect(afterGuidedFail.guidedClears).toBe(0);
    expect(afterGuidedFail.stage).toBe("learned");

    const afterGuided1 = applyGuidedSubmission(afterGuidedFail, true, t0);
    expect(afterGuided1.guidedClears).toBe(1);
    expect(afterGuided1.stage).toBe("guided_1");

    const afterGuided2 = applyGuidedSubmission(afterGuided1, true, t0);
    expect(afterGuided2.guidedClears).toBe(2);
    expect(afterGuided2.stage).toBe("guided_2");
    expect(afterGuided2.intervalDays).toBe(1);

    // Dojo hits: current intervalDays=1 -> next 3 -> 7 -> 14 -> 30 -> 30
    const hit1 = applyDojoSubmission(afterGuided2, true, t0);
    expect(hit1.stage).toBe("mastered");
    expect(hit1.intervalDays).toBe(3);
    expect(hit1.dojoClears).toBe(1);

    const hit2 = applyDojoSubmission(hit1, true, t0);
    expect(hit2.intervalDays).toBe(7);

    const hit3 = applyDojoSubmission(hit2, true, t0);
    expect(hit3.intervalDays).toBe(14);

    const hit4 = applyDojoSubmission(hit3, true, t0);
    expect(hit4.intervalDays).toBe(30);

    const hit5 = applyDojoSubmission(hit4, true, t0);
    expect(hit5.intervalDays).toBe(30);

    // Miss resets interval to 1 day and demotes mastered -> guided_2
    const miss = applyDojoSubmission(hit5, false, t0);
    expect(miss.intervalDays).toBe(1);
    expect(miss.dojoMisses).toBe(1);
    expect(miss.stage).toBe("guided_2");
  });
});

describe("gradeAuditSubmission", () => {
  it("grades Guided and Dojo submissions accurately with line tolerance", () => {
    const bundle = makeSampleSession({ mode: "dojo" });

    const exact = gradeAuditSubmission(bundle, {
      selectedPatternId: "L1-01",
      selectedFile: "workbench/db/loader.ts",
      selectedLine: 13,
      fixPrompt: "空 catch を削除してください",
    });
    expect(exact.isCorrect).toBe(true);
    expect(exact.feedback.patternMatched).toBe(true);
    expect(exact.feedback.fileMatched).toBe(true);
    expect(exact.feedback.lineMatched).toBe(true);

    const wrongLine = gradeAuditSubmission(bundle, {
      selectedPatternId: "L1-01",
      selectedFile: "workbench/db/loader.ts",
      selectedLine: 80,
      fixPrompt: "",
    });
    expect(wrongLine.isCorrect).toBe(false);
    expect(wrongLine.feedback.patternMatched).toBe(true);
    expect(wrongLine.feedback.fileMatched).toBe(true);
    expect(wrongLine.feedback.lineMatched).toBe(false);

    const wrongPattern = gradeAuditSubmission(bundle, {
      selectedPatternId: "L1-04",
      selectedFile: "workbench/db/loader.ts",
      selectedLine: 13,
      fixPrompt: "",
    });
    expect(wrongPattern.isCorrect).toBe(false);
    expect(wrongPattern.feedback.patternMatched).toBe(false);
  });
});

describe("buildRuleExport & buildSabotageSession & buildMasteryAnalytics", () => {
  it("prioritizes patterns by dojoMisses and totalHintsUsed and outputs valid oxlint JSON + ruff TOML", () => {
    const p1 = makeSamplePattern({ id: "L1-01", title: "空 catch" });
    const p2 = makeSamplePattern({
      id: "L3-03",
      level: 3,
      lens: "security",
      title: "パストラバーサル",
    });
    const nowIso = "2026-06-01T00:00:00.000Z";
    const rows: MasteryRecord[] = [
      {
        patternId: "L1-01",
        stage: "guided_2",
        learnCompleted: 1,
        guidedClears: 2,
        dojoClears: 0,
        dojoMisses: 1,
        totalHintsUsed: 2,
        intervalDays: 1,
        nextReviewAt: nowIso,
        updatedAt: nowIso,
      },
      {
        patternId: "L3-03",
        stage: "guided_2",
        learnCompleted: 1,
        guidedClears: 2,
        dojoClears: 0,
        dojoMisses: 3,
        totalHintsUsed: 1,
        intervalDays: 1,
        nextReviewAt: nowIso,
        updatedAt: nowIso,
      },
    ];

    const exported = buildRuleExport([p1, p2], rows);
    expect(exported.fallbackUsed).toBe(false);
    expect(exported.prioritizedPatterns[0]?.patternId).toBe("L3-03");
    expect(exported.prioritizedPatterns[1]?.patternId).toBe("L1-01");
    expect(exported.reviewMd).toContain("[L3-03]");
    expect(exported.ruffConfig).toContain("PTH");
    const parsedOxlint = JSON.parse(exported.oxlintConfig) as {
      rules: Record<string, string>;
    };
    expect(parsedOxlint.rules["no-empty"]).toBe("error");
  });

  it("falls back to baseline security/slop rules when stats are empty", () => {
    const p1 = makeSamplePattern({ id: "L1-01" });
    const p2 = makeSamplePattern({ id: "L3-01", level: 3, lens: "security" });
    const rows = createInitialMasteryRecords(["L1-01", "L3-01"], "zero");
    const exported = buildRuleExport([p1, p2], rows);
    expect(exported.fallbackUsed).toBe(true);
    expect(exported.prioritizedPatterns.length).toBeGreaterThan(0);
    expect(exported.reviewMd).toContain("ベースライン推奨ルール");
  });

  it("merges dynamic pattern.linterRules.oxlint and pattern.linterRules.ruff cleanly", () => {
    const pCustom = makeSamplePattern({
      id: "L3-18",
      level: 3,
      lens: "security",
      cluster: "3C",
      tier: "core",
      track: "core",
      title: "ソース・設定ファイルへのシークレット混入",
      linterRules: {
        oxlint: { "security/no-hardcoded-secrets": "error" },
        eslint: ["no-secrets/no-secrets"],
        ruff: ["S105", "S106"],
      },
    });
    const nowIso = "2026-06-01T00:00:00.000Z";
    const rows: MasteryRecord[] = [
      {
        patternId: "L3-18",
        stage: "guided_2",
        learnCompleted: 1,
        guidedClears: 2,
        dojoClears: 0,
        dojoMisses: 2,
        totalHintsUsed: 0,
        intervalDays: 1,
        nextReviewAt: nowIso,
        updatedAt: nowIso,
      },
    ];

    const exported = buildRuleExport([pCustom], rows);
    expect(exported.fallbackUsed).toBe(false);
    expect(exported.prioritizedPatterns[0]?.patternId).toBe("L3-18");
    const parsedOxlint = JSON.parse(exported.oxlintConfig) as {
      rules: Record<string, unknown>;
    };
    expect(parsedOxlint.rules["security/no-hardcoded-secrets"]).toBe("error");
    expect(exported.ruffConfig).toContain('"S105"');
    expect(exported.ruffConfig).toContain('"S106"');
  });

  it("uses unseen SabotageChallenge instead of workedExample so Dojo never leaks Learn scenarios", () => {
    const card = makeSamplePattern({
      id: "L3-31",
      level: 3,
      lens: "security",
      title: "IaC削除保護欠落と最小権限違反",
    });
    const unseenChallenge: SabotageChallenge = SabotageChallengeSchema.parse({
      patternId: "L3-31",
      featureTitle: "実戦演習: 本番RDSプロビジョニング定義の更新",
      summary: "Terraform モジュールの DB インスタンス定義変更を監査します。",
      file: "infra/terraform/rds.tf",
      triageReason: "本番データストア構成変更のため最優先監査対象",
      dataflowMermaid:
        'flowchart LR\n  CI["CI Apply"] --> TF["Terraform: rds.tf"] --> DB["Prod RDS"]',
      diff: [
        "--- a/infra/terraform/rds.tf",
        "+++ b/infra/terraform/rds.tf",
        "@@ -8,4 +8,5 @@ resource \"aws_db_instance\" \"prod\" {",
        "   allocated_storage = 100",
        "+  deletion_protection = false",
        "+  skip_final_snapshot = true",
        " }",
      ].join("\n"),
      startLine: 9,
      endLine: 10,
      explanation: "本番 DB で deletion_protection が無効化され最終スナップショットもスキップされています。",
      fixSuggestion: "deletion_protection = true と skip_final_snapshot = false を強制してください。",
      afterCode: "  deletion_protection = true\n  skip_final_snapshot = false",
      hintL1: "破棄時のデータ保護設定を確認してください。",
      hintL2: "rds.tf の保護フラグを確認してください。",
    });

    const session = buildSabotageSession(
      card,
      new Date("2026-06-01T00:00:00.000Z"),
      unseenChallenge,
    );
    const parsed = SessionBundleSchema.parse(session);

    expect(parsed.files[0]?.path).toBe("infra/terraform/rds.tf");
    expect(parsed.files[0]?.path).not.toBe(card.workedExample.file);
    expect(parsed.files[0]?.diff).not.toContain("parseRows");
    expect(parsed.groundTruth[0]?.file).toBe("infra/terraform/rds.tf");
    expect(parsed.groundTruth[0]?.startLine).toBe(9);
    expect(parsed.groundTruth[0]?.endLine).toBe(10);

    const redacted = redactSessionForClient(
      parsed,
      {
        status: "active",
        unlockedHintLevel: 0,
        createdAt: "2026-06-01T00:00:00.000Z",
        completedAt: null,
      },
      ["L1-01", "L3-31"],
      null,
    );
    const serialized = JSON.stringify({
      id: redacted.id,
      featureTitle: redacted.featureTitle,
      summary: redacted.summary,
      files: redacted.files,
      groundTruth: redacted.groundTruth,
      fixPreview: redacted.fixPreview,
      guidedHints: redacted.guidedHints,
      learnAnnotations: redacted.learnAnnotations,
      primaryPatternIds: redacted.primaryPatternIds,
    });
    expect(serialized.toLowerCase()).not.toContain("l3-31");
    expect(serialized).not.toContain("highlightRange");
    expect(serialized).not.toContain(card.workedExample.file);
  });

  it("builds a schema-valid sabotage dojo session with opaque ID, neutral dataflow, and zero pre-lock spoiler leaks", () => {
    const card = makeSamplePattern({ id: "L1-01" });
    const session = buildSabotageSession(card, new Date("2026-06-01T00:00:00.000Z"));
    const parsed = SessionBundleSchema.parse(session);
    expect(parsed.mode).toBe("dojo");
    expect(parsed.primaryPatternIds).toEqual(["L1-01"]);
    expect(parsed.id.toLowerCase()).not.toContain("l1-01");
    expect(parsed.files.some((f) => f.importance === "critical")).toBe(true);
    expect(parsed.files.some((f) => f.importance === "boilerplate")).toBe(true);
    const boilerplate = parsed.files.find((f) => f.importance === "boilerplate");
    expect(boilerplate?.diff.toLowerCase()).not.toContain("l1-01");
    expect(parsed.dataflowMermaid).toMatch(/^flowchart LR/);
    expect(parsed.dataflowMermaid).not.toContain("Empty Catch");
    expect(parsed.dataflowMermaid).not.toContain("Silent Failure");
    expect(parsed.groundTruth[0]?.startLine).toBe(11);
    expect(parsed.groundTruth[0]?.endLine).toBe(15);

    const redacted = redactSessionForClient(
      parsed,
      {
        status: "active",
        unlockedHintLevel: 0,
        createdAt: "2026-06-01T00:00:00.000Z",
        completedAt: null,
      },
      ["L1-01", "L1-04"],
      null,
    );
    expect(redacted.files.every((f) => f.highlightRange === undefined)).toBe(true);
    expect(JSON.stringify(redacted)).not.toContain("highlightRange");
  });

  it("computes dueDojoQueue and analytics accurately", () => {
    const now = new Date("2026-06-01T12:00:00.000Z");
    const patterns = [
      makeSamplePattern({ id: "L1-01" }),
      makeSamplePattern({ id: "L2-02", level: 2, lens: "architecture" }),
    ];
    const records = createInitialMasteryRecords(["L1-01", "L2-02"], "demo", now);
    const { dueDojoQueue, analytics } = buildMasteryAnalytics(
      patterns,
      records,
      now,
    );
    expect(analytics.dueDojoCount).toBe(1);
    expect(analytics.dojoEligibleCount).toBe(1);
    expect(dueDojoQueue[0]?.patternId).toBe("L1-01");
    expect(dueDojoQueue[0]?.isDue).toBe(true);
  });
});

describe("Security Origin Validation & Zod Schema Rejection", () => {
  it("allows only localhost / 127.0.0.1 / ::1 origins", () => {
    expect(isLocalOrigin("http://localhost:5173")).toBe(true);
    expect(isLocalOrigin("http://127.0.0.1:5173")).toBe(true);
    expect(isLocalOrigin("http://[::1]:5173")).toBe(true);
    expect(isLocalOrigin("https://evil.example.com")).toBe(false);
    expect(isLocalOrigin("https://localhost.evil.com")).toBe(false);
    expect(isLocalOrigin("javascript:alert(1)")).toBe(false);
    expect(isLocalOrigin("not-a-url")).toBe(false);
  });

  it("rejects malformed PatternCard, SessionBundle, DojoGenerate, ResetMastery, and SubmitAudit payloads", () => {
    expect(
      PatternCardSchema.safeParse({
        ...makeSamplePattern(),
        level: 5,
      }).success,
    ).toBe(false);

    expect(
      PatternCardSchema.safeParse({
        ...makeSamplePattern(),
        primarySources: [{ label: "Bad", url: "not-a-url" }],
      }).success,
    ).toBe(false);

    expect(
      PrimarySourceSchema.safeParse({
        label: "XSS Scheme",
        url: "javascript:alert(1)",
      }).success,
    ).toBe(false);

    expect(
      PrimarySourceSchema.safeParse({
        label: "Data Scheme",
        url: "data:text/html,<script>alert(1)</script>",
      }).success,
    ).toBe(false);

    expect(
      PrimarySourceSchema.safeParse({
        label: "MDN Docs",
        url: "https://developer.mozilla.org/en-US/docs/Web/JavaScript",
      }).success,
    ).toBe(true);

    expect(
      SessionBundleSchema.safeParse({
        ...makeSampleSession(),
        mode: "invalid-mode",
      }).success,
    ).toBe(false);

    expect(
      SessionBundleSchema.safeParse({
        ...makeSampleSession(),
        files: [],
      }).success,
    ).toBe(false);

    expect(DojoGenerateSchema.safeParse({ patternId: "" }).success).toBe(false);
    expect(ResetMasterySchema.safeParse({ mode: "nuke" }).success).toBe(false);
    expect(
      SubmitAuditSchema.safeParse({ selectedLine: -5 }).success,
    ).toBe(false);

    expect(PatternIdSchema.safeParse("L1-01").success).toBe(true);
    expect(PatternIdSchema.safeParse("L2-28").success).toBe(true);
    expect(PatternIdSchema.safeParse("L3-32").success).toBe(true);
    expect(PatternIdSchema.safeParse("L4-20").success).toBe(true);
    expect(PatternIdSchema.safeParse("L1-00").success).toBe(false);
    expect(PatternIdSchema.safeParse("L5-01").success).toBe(false);
    expect(PatternIdSchema.safeParse("L1-100").success).toBe(false);

    const extendedCard = PatternCardSchema.safeParse({
      ...makeSamplePattern({ id: "L3-31", level: 3, lens: "security" }),
      cluster: "3E",
      tier: "specialized",
      track: "supply-chain",
      applicableLayers: ["ci", "deps"],
      keywords: ["terraform", "deletion_protection", "IaC", "最小権限"],
      detectionStrategy: "heuristic",
      evidence: {
        standards: ["OWASP LLM06:2025", "CWE-250"],
        empirical: ["DataTalksClub 2026 Postmortem"],
        internalGuidelines: ["security.md"],
      },
      linterRules: {
        oxlint: { "no-eval": "error" },
        ruff: ["S602"],
      },
    });
    expect(extendedCard.success).toBe(true);
    if (extendedCard.success) {
      expect(matchesPatternQuery(extendedCard.data, "deletion_protection")).toBe(
        true,
      );
      expect(matchesPatternQuery(extendedCard.data, "3e")).toBe(true);
      expect(matchesPatternQuery(extendedCard.data, "nonexistent_xyz")).toBe(
        false,
      );
    }

    expect(
      SabotageChallengeSchema.safeParse({
        patternId: "L1-01",
        featureTitle: "t",
        summary: "s",
        file: "a.ts",
        triageReason: "r",
        dataflowMermaid: 'flowchart LR\n  A["1"] --> B["2"]',
        diff: "@@ -1,1 +1,1 @@\n+const a = 1;",
        startLine: 10,
        endLine: 5,
        explanation: "e",
        fixSuggestion: "f",
        afterCode: "const a = 2;",
        hintL1: "h1",
        hintL2: "h2",
      }).success,
    ).toBe(false);
  });
});

describe("Bundled Atlas, Sabotage Challenges & Sample Sessions Seed Integration", () => {
  it("parses all 100 real patterns, 100 unseen challenges, and 6 sample sessions with zero workedExample spoiler leaks", () => {
    const patterns = loadBundledPatterns();
    const challenges = loadBundledChallenges();
    const sessions = loadBundledSessions();
    expect(patterns).toHaveLength(100);
    expect(challenges).toHaveLength(100);
    expect(sessions).toHaveLength(6);

    const byLevel = { 1: 0, 2: 0, 3: 0, 4: 0 };
    let coreCount = 0;
    let specializedCount = 0;
    for (const card of patterns) {
      byLevel[card.level] += 1;
      if (card.tier === "core") coreCount += 1;
      if (card.tier === "specialized") specializedCount += 1;
      expect(card.cluster).toBeDefined();
      expect(card.track).toBeDefined();
      expect(card.detectionStrategy).toBeDefined();
      const nonEmptyEvidenceAxes = [
        card.evidence?.standards?.length ?? 0,
        card.evidence?.empirical?.length ?? 0,
        card.evidence?.internalGuidelines?.length ?? 0,
      ].filter((count) => count > 0).length;
      expect(nonEmptyEvidenceAxes).toBeGreaterThanOrEqual(2);
    }
    expect(byLevel).toEqual({ 1: 20, 2: 28, 3: 32, 4: 20 });
    expect(coreCount).toBe(40);
    expect(specializedCount).toBe(60);

    const payload = buildSeedPayload("demo", new Date("2026-06-01T12:00:00.000Z"));
    expect(payload.patternRows).toHaveLength(100);
    expect(payload.sessionRows).toHaveLength(6);
    expect(payload.masteryRows).toHaveLength(100);

    for (const card of patterns) {
      const challenge = findBundledChallenge(card.id);
      expect(challenge).toBeDefined();
      if (!challenge) continue;
      expect(challenge.file).not.toBe(card.workedExample.file);
      expect(challenge.diff).not.toBe(card.workedExample.diff);
      const dojoBundle = buildSabotageSession(
        card,
        new Date("2026-06-01T12:00:00.000Z"),
        challenge,
      );
      expect(SessionBundleSchema.safeParse(dojoBundle).success).toBe(true);
      expect(dojoBundle.files[0]?.path).toBe(challenge.file);
      expect(dojoBundle.id.toLowerCase()).not.toContain(card.id.toLowerCase());

      const redacted = redactSessionForClient(
        dojoBundle,
        {
          status: "active",
          unlockedHintLevel: 0,
          createdAt: "2026-06-01T12:00:00.000Z",
          completedAt: null,
        },
        ["L1-01", "L1-04"],
        null,
      );
      const preLockJson = JSON.stringify({
        id: redacted.id,
        featureTitle: redacted.featureTitle,
        summary: redacted.summary,
        dataflowMermaid: redacted.dataflowMermaid,
        files: redacted.files,
        groundTruth: redacted.groundTruth,
        fixPreview: redacted.fixPreview,
        guidedHints: redacted.guidedHints,
        learnAnnotations: redacted.learnAnnotations,
        primaryPatternIds: redacted.primaryPatternIds,
      });
      expect(preLockJson.toLowerCase()).not.toContain(card.id.toLowerCase());
      expect(preLockJson).not.toContain("highlightRange");
    }

    const masteryMap = new Map(payload.masteryRows.map((m) => [m.patternId, m]));
    for (const s of sessions) {
      if (s.mode === "dojo") {
        // Every seeded demo dojo session MUST satisfy the Iron Pedagogical Rule!
        expect(() => assertDojoEligible(s.primaryPatternIds, masteryMap)).not.toThrow();

        // Active dojo session must never leak groundTruth or primaryPatternIds
        const redacted = redactSessionForClient(
          s,
          {
            status: "active",
            unlockedHintLevel: 0,
            createdAt: "2026-06-01T12:00:00.000Z",
            completedAt: null,
          },
          ["L1-01", "L1-04"],
          null,
        );
        expect(redacted.groundTruth).toBeNull();
        expect(redacted.primaryPatternIds).toEqual([]);
        expect(redacted.guidedHints).toEqual([]);
      }
    }
  });

  it("parses all 100 pattern why.mermaid, 100 challenge dataflowMermaid, and sample session diagrams without dropping edges or node labels", () => {
    const patterns = loadBundledPatterns();
    const challenges = loadBundledChallenges();
    const sessions = loadBundledSessions();

    for (const card of patterns) {
      const parsed = parseMermaidFlowchart(card.why.mermaid);
      expect(
        parsed.nodes.length,
        `pattern ${card.id} why.mermaid nodes`,
      ).toBeGreaterThanOrEqual(2);
      expect(
        parsed.edges.length,
        `pattern ${card.id} why.mermaid edges`,
      ).toBeGreaterThanOrEqual(1);
    }

    for (const ch of challenges) {
      const parsed = parseMermaidFlowchart(ch.dataflowMermaid);
      expect(
        parsed.nodes.length,
        `challenge ${ch.patternId} dataflowMermaid nodes`,
      ).toBeGreaterThanOrEqual(2);
      expect(
        parsed.edges.length,
        `challenge ${ch.patternId} dataflowMermaid edges`,
      ).toBeGreaterThanOrEqual(1);
    }

    for (const sess of sessions) {
      const parsed = parseMermaidFlowchart(sess.dataflowMermaid);
      expect(
        parsed.nodes.length,
        `session ${sess.id} dataflowMermaid nodes`,
      ).toBeGreaterThanOrEqual(2);
      expect(
        parsed.edges.length,
        `session ${sess.id} dataflowMermaid edges`,
      ).toBeGreaterThanOrEqual(1);
    }

    // Regression assertions for piped labels (`-->|"..."|`) and inline dotted labels (`-. label .->`)
    const l213 = patterns.find((p) => p.id === "L2-13");
    expect(l213).toBeDefined();
    if (l213) {
      const parsedL213 = parseMermaidFlowchart(l213.why.mermaid);
      expect(parsedL213.edges).toHaveLength(3);
      const nodeB = parsedL213.nodes.find((n) => n.id === "B");
      expect(nodeB?.label).toBe("RSC シリアライズ境界");
    }

    const l105 = patterns.find((p) => p.id === "L1-05");
    expect(l105).toBeDefined();
    if (l105) {
      const parsedL105 = parseMermaidFlowchart(l105.why.mermaid);
      expect(parsedL105.edges).toHaveLength(4);
      expect(parsedL105.nodes.some((n) => n.id === "E")).toBe(true);
    }

    const l203 = patterns.find((p) => p.id === "L2-03");
    expect(l203).toBeDefined();
    if (l203) {
      const parsedL203 = parseMermaidFlowchart(l203.why.mermaid);
      expect(parsedL203.edges).toHaveLength(3);
    }

    const chL402 = findBundledChallenge("L4-02");
    expect(chL402).toBeDefined();
    if (chL402) {
      const parsedChL402 = parseMermaidFlowchart(chL402.dataflowMermaid);
      expect(parsedChL402.nodes).toHaveLength(2);
      expect(parsedChL402.edges).toHaveLength(1);
      expect(parsedChL402.edges[0]?.label).toBe("検証");
    }
  });
});
