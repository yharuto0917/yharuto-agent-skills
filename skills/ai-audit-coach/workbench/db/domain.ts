import type {
  AttemptFeedback,
  AttemptRecord,
  MasteryAnalytics,
  MasteryDueItem,
  MasteryRecord,
  MasteryStage,
  PatternCard,
  PublicSessionDetail,
  RuleExportItem,
  RuleExportPayload,
  SabotageChallenge,
  SessionBundle,
  SessionStatus,
  SubmitAuditPayload,
} from "../shared/types";

export const DOJO_INTERVALS_DAYS = [1, 3, 7, 14, 30] as const;
export const MIN_GUIDED_CLEARS_FOR_DOJO = 2;

export class DomainError extends Error {
  public readonly code: string;
  public readonly statusCode: number;
  public readonly details?: Record<string, unknown>;

  constructor(
    code: string,
    message: string,
    statusCode: number,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = "DomainError";
    this.code = code;
    this.statusCode = statusCode;
    this.details = details;
  }
}

export class DojoGateError extends DomainError {
  public readonly blockedPatternIds: readonly string[];

  constructor(blockedPatternIds: readonly string[]) {
    super(
      "DOJO_GATE_LOCKED",
      `鉄則違反: Guidedモードを2回以上クリアしていないパターン (${blockedPatternIds.join(", ")}) は Dojo（ヒントなし実践）に出題できません。先に Learn / Guided で習得してください。`,
      422,
      {
        blockedPatternIds: [...blockedPatternIds],
        requiredGuidedClears: MIN_GUIDED_CLEARS_FOR_DOJO,
      },
    );
    this.name = "DojoGateError";
    this.blockedPatternIds = blockedPatternIds;
  }
}

export function addDaysIso(base: Date, days: number): string {
  const next = new Date(base.getTime() + days * 24 * 60 * 60 * 1000);
  return next.toISOString();
}

export function addHoursIso(base: Date, hours: number): string {
  const next = new Date(base.getTime() + hours * 60 * 60 * 1000);
  return next.toISOString();
}

export function isLocalOrigin(originHeader: string): boolean {
  try {
    const parsed = new URL(originHeader);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return false;
    }
    const host = parsed.hostname.toLowerCase();
    return host === "localhost" || host === "127.0.0.1" || host === "[::1]" || host === "::1";
  } catch {
    return false;
  }
}

export function isDojoEligibleRecord(record: MasteryRecord | undefined): boolean {
  return record !== undefined && record.guidedClears >= MIN_GUIDED_CLEARS_FOR_DOJO;
}

export function getEligibleDojoPatternIds(
  masteryRows: readonly MasteryRecord[],
): string[] {
  return masteryRows
    .filter((row) => isDojoEligibleRecord(row))
    .map((row) => row.patternId)
    .sort((a, b) => a.localeCompare(b));
}

export function assertDojoEligible(
  patternIds: readonly string[],
  masteryMap: ReadonlyMap<string, MasteryRecord>,
): void {
  if (patternIds.length === 0) {
    throw new DomainError(
      "INVALID_DOJO_PATTERNS",
      "Dojo セッションには少なくとも1つの対象パターンIDが必要です。",
      422,
    );
  }

  const blocked = patternIds.filter((id) => {
    const record = masteryMap.get(id);
    return !isDojoEligibleRecord(record);
  });

  if (blocked.length > 0) {
    throw new DojoGateError(blocked);
  }
}

export function createInitialMasteryRecords(
  patternIds: readonly string[],
  mode: "demo" | "zero",
  now: Date = new Date(),
): MasteryRecord[] {
  const nowIso = now.toISOString();
  const oneHourAgoIso = addHoursIso(now, -1);

  return patternIds.map((patternId): MasteryRecord => {
    if (mode === "demo" && (patternId === "L1-01" || patternId === "L1-04")) {
      return {
        patternId,
        stage: "guided_2",
        learnCompleted: 1,
        guidedClears: 2,
        dojoClears: 0,
        dojoMisses: 0,
        totalHintsUsed: 0,
        intervalDays: 1,
        nextReviewAt: oneHourAgoIso,
        updatedAt: nowIso,
      };
    }

    if (mode === "demo" && (patternId === "L2-02" || patternId === "L3-03")) {
      return {
        patternId,
        stage: "learned",
        learnCompleted: 1,
        guidedClears: 0,
        dojoClears: 0,
        dojoMisses: 0,
        totalHintsUsed: 0,
        intervalDays: 0,
        nextReviewAt: null,
        updatedAt: nowIso,
      };
    }

    return {
      patternId,
      stage: "unseen",
      learnCompleted: 0,
      guidedClears: 0,
      dojoClears: 0,
      dojoMisses: 0,
      totalHintsUsed: 0,
      intervalDays: 0,
      nextReviewAt: null,
      updatedAt: nowIso,
    };
  });
}

export function nextSpacedRepetitionInterval(currentIntervalDays: number): number {
  for (const step of DOJO_INTERVALS_DAYS) {
    if (step > currentIntervalDays) {
      return step;
    }
  }
  return DOJO_INTERVALS_DAYS[4];
}

export function applyLearnCompletion(
  record: MasteryRecord,
  now: Date = new Date(),
): MasteryRecord {
  const nextStage: MasteryStage =
    record.stage === "unseen" ? "learned" : record.stage;
  return {
    ...record,
    stage: nextStage,
    learnCompleted: 1,
    updatedAt: now.toISOString(),
  };
}

export function applyGuidedHintIncrement(
  record: MasteryRecord,
  now: Date = new Date(),
): MasteryRecord {
  return {
    ...record,
    totalHintsUsed: record.totalHintsUsed + 1,
    updatedAt: now.toISOString(),
  };
}

export function applyGuidedSubmission(
  record: MasteryRecord,
  isCorrect: boolean,
  now: Date = new Date(),
): MasteryRecord {
  const nowIso = now.toISOString();
  if (!isCorrect) {
    return {
      ...record,
      learnCompleted: 1,
      stage: record.stage === "unseen" ? "learned" : record.stage,
      updatedAt: nowIso,
    };
  }

  const nextGuidedClears = record.guidedClears + 1;
  let nextStage: MasteryStage = record.stage;
  if (nextGuidedClears >= MIN_GUIDED_CLEARS_FOR_DOJO) {
    if (
      record.stage === "unseen" ||
      record.stage === "learned" ||
      record.stage === "guided_1"
    ) {
      nextStage = "guided_2";
    }
  } else if (nextGuidedClears === 1) {
    if (record.stage === "unseen" || record.stage === "learned") {
      nextStage = "guided_1";
    }
  }

  const unlockedDojo = nextGuidedClears >= MIN_GUIDED_CLEARS_FOR_DOJO;
  const intervalDays = unlockedDojo
    ? Math.max(record.intervalDays, DOJO_INTERVALS_DAYS[0])
    : record.intervalDays;
  const nextReviewAt = unlockedDojo
    ? record.nextReviewAt ?? nowIso
    : record.nextReviewAt;

  return {
    ...record,
    stage: nextStage,
    learnCompleted: 1,
    guidedClears: nextGuidedClears,
    intervalDays,
    nextReviewAt,
    updatedAt: nowIso,
  };
}

export function applyDojoSubmission(
  record: MasteryRecord,
  isCorrect: boolean,
  now: Date = new Date(),
): MasteryRecord {
  const nowIso = now.toISOString();
  if (isCorrect) {
    const intervalDays = nextSpacedRepetitionInterval(record.intervalDays);
    return {
      ...record,
      stage: "mastered",
      learnCompleted: 1,
      dojoClears: record.dojoClears + 1,
      intervalDays,
      nextReviewAt: addDaysIso(now, intervalDays),
      updatedAt: nowIso,
    };
  }

  return {
    ...record,
    stage: record.stage === "mastered" ? "guided_2" : record.stage,
    learnCompleted: 1,
    dojoMisses: record.dojoMisses + 1,
    intervalDays: DOJO_INTERVALS_DAYS[0],
    nextReviewAt: addDaysIso(now, DOJO_INTERVALS_DAYS[0]),
    updatedAt: nowIso,
  };
}

export interface SessionRuntimeState {
  status: SessionStatus;
  unlockedHintLevel: number;
  createdAt: string;
  completedAt: string | null;
}

export function redactSessionForClient(
  bundle: SessionBundle,
  state: SessionRuntimeState,
  eligibleDojoPatternIds: readonly string[],
  latestAttempt: AttemptRecord | null,
): PublicSessionDetail {
  const sortedHints = [...bundle.guidedHints].sort((a, b) => a.level - b.level);
  const totalHintLevels = sortedHints.length;
  const isCompleted = state.status === "completed";

  if (bundle.mode === "dojo" && !isCompleted) {
    const sanitizedFiles = bundle.files.map(
      ({ highlightRange: _omittedHighlightRange, ...fileWithoutRange }) =>
        fileWithoutRange,
    );
    return {
      id: bundle.id,
      featureTitle: bundle.featureTitle,
      summary: bundle.summary,
      mode: bundle.mode,
      status: state.status,
      unlockedHintLevel: 0,
      totalHintLevels: 0,
      dataflowMermaid: bundle.dataflowMermaid,
      deterministicChecks: bundle.deterministicChecks,
      files: sanitizedFiles,
      primaryPatternIds: [],
      candidatePatternIds: [],
      eligibleDojoPatternIds: [...eligibleDojoPatternIds],
      learnAnnotations: [],
      fixPreview: null,
      guidedHints: [],
      groundTruth: null,
      createdAt: state.createdAt,
      completedAt: state.completedAt,
      latestAttempt,
    };
  }

  if (bundle.mode === "guided" && !isCompleted) {
    const visibleHints = sortedHints.filter(
      (hint) => hint.level <= state.unlockedHintLevel,
    );
    return {
      id: bundle.id,
      featureTitle: bundle.featureTitle,
      summary: bundle.summary,
      mode: bundle.mode,
      status: state.status,
      unlockedHintLevel: state.unlockedHintLevel,
      totalHintLevels,
      dataflowMermaid: bundle.dataflowMermaid,
      deterministicChecks: bundle.deterministicChecks,
      files: bundle.files,
      primaryPatternIds: [],
      candidatePatternIds: bundle.candidatePatternIds,
      eligibleDojoPatternIds: [...eligibleDojoPatternIds],
      learnAnnotations: [],
      fixPreview: null,
      guidedHints: visibleHints,
      groundTruth: null,
      createdAt: state.createdAt,
      completedAt: state.completedAt,
      latestAttempt,
    };
  }

  return {
    id: bundle.id,
    featureTitle: bundle.featureTitle,
    summary: bundle.summary,
    mode: bundle.mode,
    status: state.status,
    unlockedHintLevel: state.unlockedHintLevel,
    totalHintLevels,
    dataflowMermaid: bundle.dataflowMermaid,
    deterministicChecks: bundle.deterministicChecks,
    files: bundle.files,
    primaryPatternIds: bundle.primaryPatternIds,
    candidatePatternIds: bundle.candidatePatternIds,
    eligibleDojoPatternIds: [...eligibleDojoPatternIds],
    learnAnnotations: bundle.learnAnnotations,
    fixPreview: bundle.fixPreview,
    guidedHints: sortedHints,
    groundTruth: bundle.groundTruth,
    createdAt: state.createdAt,
    completedAt: state.completedAt,
    latestAttempt,
  };
}

const LINE_TOLERANCE = 3;

export function gradeAuditSubmission(
  bundle: SessionBundle,
  payload: SubmitAuditPayload,
): { isCorrect: boolean; feedback: AttemptFeedback } {
  const expectedPatternIds = [...bundle.primaryPatternIds];

  if (bundle.mode === "learn") {
    return {
      isCorrect: true,
      feedback: {
        patternMatched: true,
        fileMatched: true,
        lineMatched: true,
        summary:
          "Learn ウォークスルーを完了しました。次は Guided モード（1分ルール＋段階ヒント）で自力発見に挑戦しましょう。",
        matchedPatternIds: expectedPatternIds,
        expectedPatternIds,
        generatedFixPrompt:
          payload.fixPrompt.trim().length > 0
            ? payload.fixPrompt.trim()
            : bundle.fixPreview.promptTemplate,
      },
    };
  }

  const selectedPatternId = payload.selectedPatternId?.trim() ?? "";
  const selectedFile = payload.selectedFile?.trim() ?? "";
  const selectedLine = payload.selectedLine;

  const matchingTruths = bundle.groundTruth.filter(
    (item) => item.patternId === selectedPatternId,
  );
  const patternMatched =
    selectedPatternId.length > 0 &&
    bundle.primaryPatternIds.includes(selectedPatternId);

  const fileTruth = matchingTruths.find((item) => item.file === selectedFile);
  const anyFileTruth = bundle.groundTruth.find(
    (item) => item.file === selectedFile,
  );
  const fileMatched = patternMatched
    ? fileTruth !== undefined
    : anyFileTruth !== undefined;

  const targetTruth = fileTruth ?? anyFileTruth;
  const lineMatched =
    targetTruth !== undefined &&
    selectedLine !== undefined &&
    selectedLine >= Math.max(0, targetTruth.startLine - LINE_TOLERANCE) &&
    selectedLine <= targetTruth.endLine + LINE_TOLERANCE;

  const isCorrect = patternMatched && fileMatched && lineMatched;

  let summary: string;
  if (isCorrect) {
    summary =
      bundle.mode === "dojo"
        ? `Dojo クリア！欠陥パターン (${selectedPatternId}) と問題箇所 (${selectedFile}:${String(selectedLine)}) をヒントなしで正確に特定しました。`
        : `Guided クリア！欠陥パターン (${selectedPatternId}) と問題箇所 (${selectedFile}:${String(selectedLine)}) を正確に特定しました。`;
  } else if (patternMatched && fileMatched && !lineMatched) {
    summary = `パターン (${selectedPatternId}) とファイル (${selectedFile}) は正解ですが、選択行 (${selectedLine === undefined ? "未指定" : String(selectedLine)}) が該当範囲から外れています。解説で注目行を確認してください。`;
  } else if (patternMatched && !fileMatched) {
    summary = `パターン (${selectedPatternId}) は正解ですが、選択ファイルが異なります。問題箇所は別のクリティカルファイルにあります。`;
  } else if (!patternMatched && fileMatched && lineMatched) {
    summary = `問題箇所 (${selectedFile}:${String(selectedLine)}) への着眼は正確ですが、該当する欠陥パターンは ${expectedPatternIds.join(", ")} です。`;
  } else {
    summary = `今回は不一致でした。正解パターンは ${expectedPatternIds.join(", ")} です。Ground Truth と思考トレースを確認し、次回リトライしましょう。`;
  }

  return {
    isCorrect,
    feedback: {
      patternMatched,
      fileMatched,
      lineMatched,
      summary,
      matchedPatternIds: patternMatched ? [selectedPatternId] : [],
      expectedPatternIds,
      generatedFixPrompt:
        payload.fixPrompt.trim().length > 0
          ? payload.fixPrompt.trim()
          : bundle.fixPreview.promptTemplate,
    },
  };
}

export function buildMasteryAnalytics(
  patterns: readonly PatternCard[],
  masteryRows: readonly MasteryRecord[],
  now: Date = new Date(),
): {
  dueDojoQueue: MasteryDueItem[];
  analytics: MasteryAnalytics;
} {
  const patternMap = new Map(patterns.map((p) => [p.id, p]));
  const nowMs = now.getTime();

  const dueDojoQueue: MasteryDueItem[] = [];
  let learnedCount = 0;
  let dojoEligibleCount = 0;
  let masteredCount = 0;
  let totalDojoMisses = 0;
  let totalHintsUsed = 0;

  const weakestCandidates: Array<{
    patternId: string;
    title: string;
    dojoMisses: number;
    totalHintsUsed: number;
    priorityScore: number;
  }> = [];

  for (const row of masteryRows) {
    const pattern = patternMap.get(row.patternId);
    if (!pattern) {
      continue;
    }

    if (row.learnCompleted > 0 || row.stage !== "unseen") {
      learnedCount += 1;
    }
    if (isDojoEligibleRecord(row)) {
      dojoEligibleCount += 1;
      const reviewMs =
        row.nextReviewAt !== null ? Date.parse(row.nextReviewAt) : NaN;
      const isDue = Number.isNaN(reviewMs) ? true : reviewMs <= nowMs;
      dueDojoQueue.push({
        patternId: row.patternId,
        title: pattern.title,
        lens: pattern.lens,
        level: pattern.level,
        stage: row.stage,
        intervalDays: row.intervalDays,
        nextReviewAt: row.nextReviewAt,
        isDue,
      });
    }
    if (row.stage === "mastered") {
      masteredCount += 1;
    }

    totalDojoMisses += row.dojoMisses;
    totalHintsUsed += row.totalHintsUsed;

    const priorityScore = row.dojoMisses * 5 + row.totalHintsUsed * 2;
    if (priorityScore > 0) {
      weakestCandidates.push({
        patternId: row.patternId,
        title: pattern.title,
        dojoMisses: row.dojoMisses,
        totalHintsUsed: row.totalHintsUsed,
        priorityScore,
      });
    }
  }

  dueDojoQueue.sort((a, b) => {
    if (a.isDue !== b.isDue) {
      return a.isDue ? -1 : 1;
    }
    const aTime = a.nextReviewAt ? Date.parse(a.nextReviewAt) : 0;
    const bTime = b.nextReviewAt ? Date.parse(b.nextReviewAt) : 0;
    return aTime - bTime;
  });

  weakestCandidates.sort((a, b) => {
    if (b.priorityScore !== a.priorityScore) {
      return b.priorityScore - a.priorityScore;
    }
    return a.patternId.localeCompare(b.patternId);
  });

  const dueDojoCount = dueDojoQueue.filter((item) => item.isDue).length;

  return {
    dueDojoQueue,
    analytics: {
      totalPatterns: patterns.length,
      learnedCount,
      dojoEligibleCount,
      masteredCount,
      dueDojoCount,
      totalDojoMisses,
      totalHintsUsed,
      weakestPatterns: weakestCandidates.slice(0, 6),
    },
  };
}

const OXLINT_RULE_BY_PATTERN: Readonly<Record<string, Record<string, string>>> = {
  "L1-01": { "no-empty": "error", "typescript/no-explicit-any": "error" },
  "L1-02": { "no-warning-comments": "warn" },
  "L1-03": { "unicorn/prefer-array-find": "warn", "unicorn/prefer-includes": "warn" },
  "L1-04": { "no-useless-return": "warn" },
  "L1-05": { "max-depth": "warn", "no-plusplus": "off" },
  "L2-01": { "max-lines-per-function": "warn" },
  "L2-02": { "react-hooks/exhaustive-deps": "error" },
  "L2-03": { "import/no-cycle": "error" },
  "L2-04": { "typescript/consistent-type-imports": "error" },
  "L2-05": { "preserve-caught-error": "error" },
  "L3-01": { "no-restricted-syntax": "warn" },
  "L3-02": { "no-eval": "error", "no-new-func": "error" },
  "L3-03": { "security/detect-non-literal-fs-filename": "error" },
  "L3-04": { "no-eval": "error", "react/no-danger": "error" },
  "L3-05": { "require-atomic-updates": "error" },
  "L3-06": { "no-console": "warn" },
  "L4-01": { "eqeqeq": "error" },
  "L4-02": { "vitest/no-disabled-tests": "error" },
  "L4-03": { "vitest/expect-expect": "error" },
  "L4-04": { "vitest/no-conditional-expect": "error" },
};

const RUFF_RULE_BY_PATTERN: Readonly<Record<string, readonly string[]>> = {
  "L1-01": ["E722", "BLE001"],
  "L1-02": ["ERA001"],
  "L1-03": ["SIM", "PIE"],
  "L1-04": ["PLR0913"],
  "L1-05": ["PLR0912", "C901"],
  "L2-01": ["PLR0915"],
  "L2-05": ["B904"],
  "L3-02": ["S310"],
  "L3-03": ["PTH"],
  "L3-04": ["S602", "S608"],
  "L3-06": ["T201", "S105"],
  "L4-01": ["B006"],
  "L4-02": ["PT011"],
};

const FALLBACK_RULE_IDS = ["L3-01", "L3-03", "L1-01", "L2-01"] as const;

export function buildRuleExport(
  patterns: readonly PatternCard[],
  masteryRows: readonly MasteryRecord[],
): RuleExportPayload {
  const masteryMap = new Map(masteryRows.map((row) => [row.patternId, row]));

  const scored: RuleExportItem[] = patterns
    .map((pattern) => {
      const row = masteryMap.get(pattern.id);
      const dojoMisses = row?.dojoMisses ?? 0;
      const totalHintsUsed = row?.totalHintsUsed ?? 0;
      const priorityScore = dojoMisses * 5 + totalHintsUsed * 2;
      const reason =
        dojoMisses > 0
          ? `Dojo ミス ${String(dojoMisses)} 回・ヒント使用 ${String(totalHintsUsed)} 回のため自動ガードへ還元`
          : totalHintsUsed > 0
            ? `Guided ヒント使用 ${String(totalHintsUsed)} 回のためレビュー規約へ還元`
            : "ベースライン推奨ガード";
      return {
        patternId: pattern.id,
        title: pattern.title,
        lens: pattern.lens,
        level: pattern.level,
        dojoMisses,
        totalHintsUsed,
        priorityScore,
        reason,
      };
    })
    .filter((item) => item.priorityScore > 0)
    .sort((a, b) => {
      if (b.priorityScore !== a.priorityScore) {
        return b.priorityScore - a.priorityScore;
      }
      if (b.dojoMisses !== a.dojoMisses) {
        return b.dojoMisses - a.dojoMisses;
      }
      return a.patternId.localeCompare(b.patternId);
    });

  const fallbackUsed = scored.length === 0;
  const selectedItems: RuleExportItem[] = fallbackUsed
    ? FALLBACK_RULE_IDS.map((id) => patterns.find((p) => p.id === id))
        .filter((p): p is PatternCard => p != null)
        .map((pattern) => ({
          patternId: pattern.id,
          title: pattern.title,
          lens: pattern.lens,
          level: pattern.level,
          dojoMisses: 0,
          totalHintsUsed: 0,
          priorityScore: 0,
          reason:
            "まだミス・ヒント履歴がないため、高優先度の基本セキュリティ／AIスロップ防止ルールを推奨出力しています。",
        }))
    : scored.slice(0, 8);

  const selectedPatterns = selectedItems
    .map((item) => patterns.find((p) => p.id === item.patternId))
    .filter((p): p is PatternCard => p != null);

  const headerNote = fallbackUsed
    ? "> 注記: まだ Dojo ミスや Guided ヒントの蓄積がないため、ベースライン推奨ルールを出力しています。監査を進めるほど自分の弱点に特化したルールへ最適化されます。"
    : "> 生成元: AI Code Audit Workbench の Dojo ミス・ヒント使用履歴から優先順位付けされたカスタム監査ルール。";

  const reviewSections = selectedItems
    .map((item) => {
      const card = selectedPatterns.find((p) => p.id === item.patternId);
      if (!card) {
        return null;
      }
      const tokens = card.signal.diffTokens.map((t) => `\`${t}\``).join(", ");
      return [
        `## [${card.id}] ${card.title}`,
        `- 優先理由: ${item.reason}`,
        `- Diff チェック質問: ${card.signal.question}`,
        `- 危険トークン: ${tokens}`,
        `- エージェント修正指示テンプレート: ${card.workedExample.fixPrompt}`,
      ].join("\n");
    })
    .filter((section): section is string => section != null);

  const reviewMd = [
    "# REVIEW.md — AI Code Audit Guardrails",
    "",
    headerNote,
    "",
    ...reviewSections.flatMap((section) => [section, ""]),
  ].join("\n");

  const oxlintRules: Record<string, unknown> = {
    "no-empty": "error",
    eqeqeq: "error",
  };
  const ruffCodes = new Set<string>(["E722", "B904"]);

  for (const item of selectedItems) {
    const oxMap = OXLINT_RULE_BY_PATTERN[item.patternId];
    if (oxMap) {
      for (const [ruleName, severity] of Object.entries(oxMap)) {
        oxlintRules[ruleName] = severity;
      }
    }
    const ruffList = RUFF_RULE_BY_PATTERN[item.patternId];
    if (ruffList) {
      for (const code of ruffList) {
        ruffCodes.add(code);
      }
    }

    const card = selectedPatterns.find((p) => p.id === item.patternId);
    if (card?.linterRules?.oxlint) {
      for (const [ruleName, ruleConfig] of Object.entries(
        card.linterRules.oxlint,
      )) {
        if (ruleName.trim().length > 0 && ruleConfig !== undefined) {
          oxlintRules[ruleName] = ruleConfig;
        }
      }
    }
    if (card?.linterRules?.ruff) {
      for (const code of card.linterRules.ruff) {
        const trimmed = code.trim();
        if (trimmed.length > 0) {
          ruffCodes.add(trimmed);
        }
      }
    }
  }

  const oxlintConfig = JSON.stringify(
    {
      $schema: "./node_modules/oxlint/configuration_schema.json",
      plugins: ["typescript", "unicorn", "react", "import"],
      rules: oxlintRules,
    },
    null,
    2,
  );

  const sortedRuffCodes = [...ruffCodes].sort((a, b) => a.localeCompare(b));
  const ruffConfig = [
    "# Generated by AI Code Audit Workbench (Rule Reduction)",
    "[lint]",
    `select = [${sortedRuffCodes.map((c) => `"${c}"`).join(", ")}]`,
    'ignore = []',
  ].join("\n");

  return {
    reviewMd,
    oxlintConfig,
    ruffConfig,
    prioritizedPatterns: selectedItems,
    fallbackUsed,
  };
}

function extractAddedLineRange(diff: string, fallbackLine: number): {
  startLine: number;
  endLine: number;
} {
  const lines = diff.split("\n");
  let currentNewLine = 0;
  let firstAdded: number | null = null;
  let lastAdded: number | null = null;

  for (const line of lines) {
    const hunkMatch = /^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
    if (hunkMatch?.[1]) {
      currentNewLine = Number.parseInt(hunkMatch[1], 10);
      continue;
    }
    if (line.startsWith("+++") || line.startsWith("---")) {
      continue;
    }
    if (line.startsWith("+")) {
      if (firstAdded === null) {
        firstAdded = currentNewLine;
      }
      lastAdded = currentNewLine;
      currentNewLine += 1;
    } else if (!line.startsWith("-")) {
      if (currentNewLine > 0) {
        currentNewLine += 1;
      }
    }
  }

  if (firstAdded !== null && lastAdded !== null) {
    return { startLine: firstAdded, endLine: lastAdded };
  }
  const safe = Math.max(1, fallbackLine);
  return { startLine: safe, endLine: safe + 3 };
}

function createOpaqueToken(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID().replace(/-/g, "").slice(0, 8);
  }
  return Math.random().toString(36).slice(2, 10).padEnd(8, "0");
}

function buildNeutralDataflowMermaid(filePath: string): string {
  const safeFileLabel = filePath
    .split("/")
    .slice(-2)
    .join("/")
    .replace(/["<>]/g, "");
  return [
    "flowchart LR",
    '  A["Input Boundary"] --> B["Changed Module: ' + safeFileLabel + '"]',
    '  B --> C["State / I/O Boundary"]',
    '  C --> D["Caller / Response"]',
  ].join("\n");
}

export function buildSabotageSession(
  pattern: PatternCard,
  now: Date = new Date(),
  challenge?: SabotageChallenge,
): SessionBundle {
  const stamp = now.getTime().toString(36);
  const opaqueToken = createOpaqueToken();
  const id = `sess-dojo-${stamp}-${opaqueToken}`;

  const boilerplateDiff = [
    "--- a/.void/routes.d.ts",
    "+++ b/.void/routes.d.ts",
    "@@ -1,4 +1,5 @@",
    " // Auto-generated by Void TS — do not edit manually",
    " export interface GeneratedRoutes {",
    '   "/api/health": { GET: { ok: boolean } };',
    '+  "/api/audit/session": { POST: { ok: boolean } };',
    " }",
  ].join("\n");

  const deterministicChecks = [
    {
      tool: "typecheck",
      status: "passed" as const,
      summary: "tsc --noEmit passed (型エラーなし — 設計・意味レベルの欠陥は通過)",
    },
    {
      tool: "test",
      status: "passed" as const,
      summary: "既存スモークテスト通過（エッジケース・セキュリティ観点は未検証）",
    },
  ];

  if (challenge !== undefined) {
    const challengeRange = {
      startLine: challenge.startLine,
      endLine: challenge.endLine,
    };

    return {
      id,
      featureTitle: challenge.featureTitle,
      summary: challenge.summary,
      mode: "dojo",
      dataflowMermaid: challenge.dataflowMermaid,
      deterministicChecks,
      files: [
        {
          path: challenge.file,
          importance: "critical",
          triageReason: challenge.triageReason,
          diff: challenge.diff,
          highlightRange: challengeRange,
        },
        {
          path: ".void/routes.d.ts",
          importance: "boilerplate",
          triageReason:
            "フレームワーク自動生成の型宣言ファイルであり、手動ロジックを含まないため監査優先度は低です。",
          diff: boilerplateDiff,
        },
      ],
      primaryPatternIds: [pattern.id],
      candidatePatternIds: [],
      learnAnnotations: [
        {
          file: challenge.file,
          line: challenge.startLine,
          phase: "diagnosis",
          title: `${pattern.id}: ${pattern.title}`,
          body: challenge.explanation,
        },
        {
          file: challenge.file,
          line: challenge.endLine,
          phase: "fix",
          title: "推奨修正方針",
          body: challenge.fixSuggestion,
        },
      ],
      fixPreview: {
        promptTemplate: challenge.fixSuggestion,
        afterCode: challenge.afterCode,
      },
      guidedHints: [
        {
          level: 1,
          title: "データフローと入出力境界",
          body: challenge.hintL1,
        },
        {
          level: 2,
          title: "対象ファイルと確認観点",
          body: challenge.hintL2,
        },
        {
          level: 3,
          title: "問題行・原則・修正方針",
          body: `${pattern.id} (${pattern.title}): ${challenge.fixSuggestion}`,
        },
      ],
      groundTruth: [
        {
          patternId: pattern.id,
          file: challenge.file,
          startLine: challenge.startLine,
          endLine: challenge.endLine,
          explanation: challenge.explanation,
          fixSuggestion: challenge.fixSuggestion,
        },
      ],
    };
  }

  const firstTraceLine = pattern.workedExample.thoughtTrace[0]?.focusLine ?? 1;
  const range = extractAddedLineRange(pattern.workedExample.diff, firstTraceLine);

  return {
    id,
    featureTitle: `Sabotage Dojo: ${pattern.workedExample.file} の実装監査`,
    summary:
      "AIエージェントが追加した差分に、習得済みカテゴリの欠陥が1箇所混入しています。ヒントなしで欠陥パターン・対象ファイル・問題行を予測ロックしてください。",
    mode: "dojo",
    dataflowMermaid: buildNeutralDataflowMermaid(pattern.workedExample.file),
    deterministicChecks,
    files: [
      {
        path: pattern.workedExample.file,
        importance: "critical",
        triageReason:
          "ビジネスロジックまたは入出力境界を変更しているため最優先で監査する対象です。",
        diff: pattern.workedExample.diff,
        highlightRange: range,
      },
      {
        path: ".void/routes.d.ts",
        importance: "boilerplate",
        triageReason:
          "フレームワーク自動生成の型宣言ファイルであり、手動ロジックを含まないため監査優先度は低です。",
        diff: boilerplateDiff,
      },
    ],
    primaryPatternIds: [pattern.id],
    candidatePatternIds: [],
    learnAnnotations: pattern.workedExample.thoughtTrace.map((trace, index) => ({
      file: pattern.workedExample.file,
      line: trace.focusLine,
      phase:
        index === 0
          ? "open"
          : index === 1
            ? "signal"
            : index === 2
              ? "diagnosis"
              : "fix",
      title: trace.title,
      body: trace.note,
    })),
    fixPreview: {
      promptTemplate: pattern.workedExample.fixPrompt,
      afterCode: pattern.contrast.goodCode,
    },
    guidedHints: [
      {
        level: 1,
        title: "データフローと入出力境界",
        body: pattern.why.explanation,
      },
      {
        level: 2,
        title: "対象ファイルと確認観点",
        body: pattern.signal.question,
      },
      {
        level: 3,
        title: "問題行・原則・修正方針",
        body: `${pattern.id} (${pattern.title}): ${pattern.workedExample.fixPrompt}`,
      },
    ],
    groundTruth: [
      {
        patternId: pattern.id,
        file: pattern.workedExample.file,
        startLine: range.startLine,
        endLine: range.endLine,
        explanation: `${pattern.title}: ${pattern.why.explanation}`,
        fixSuggestion: pattern.workedExample.fixPrompt,
      },
    ],
  };
}
