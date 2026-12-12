import { describe, expect, it } from "vitest";
import { buildSeedPayload, loadBundledPatterns, loadBundledSessions } from "../db/seed-data";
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
import {
  DojoGenerateSchema,
  PatternCardSchema,
  PrimarySourceSchema,
  ResetMasterySchema,
  SessionBundleSchema,
  SubmitAuditSchema,
  type MasteryRecord,
  type PatternCard,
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
  });
});

describe("Bundled Atlas & Sample Sessions Seed Integration", () => {
  it("parses all 20 real patterns and 6 real sessions and builds valid demo mastery seed", () => {
    const patterns = loadBundledPatterns();
    const sessions = loadBundledSessions();
    expect(patterns).toHaveLength(20);
    expect(sessions).toHaveLength(6);

    const payload = buildSeedPayload("demo", new Date("2026-06-01T12:00:00.000Z"));
    expect(payload.patternRows).toHaveLength(20);
    expect(payload.sessionRows).toHaveLength(6);
    expect(payload.masteryRows).toHaveLength(20);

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
});
