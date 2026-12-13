import { attempts, mastery, patterns, sessions } from "@schema";
import { and, asc, db, desc, eq } from "void/db";
import type {
  AttemptRecord,
  MasteryDashboardResponse,
  MasteryRecord,
  PatternCard,
  PatternWithMastery,
  PublicSessionDetail,
  RuleExportPayload,
  SessionBundle,
  SessionSummary,
  SubmitAuditPayload,
  SubmitAuditResponse,
  UnlockHintResponse,
} from "../shared/types";
import {
  AttemptFeedbackSchema,
  MasteryStageSchema,
  PatternCardSchema,
  SessionBundleSchema,
  SessionModeSchema,
  SessionStatusSchema,
} from "../shared/types";
import { ensureSeeded, resetSeededMastery } from "./bootstrap";
import { findBundledChallenge } from "./seed-data";
import {
  DomainError,
  applyDojoSubmission,
  applyGuidedHintIncrement,
  applyGuidedSubmission,
  applyLearnCompletion,
  assertDojoEligible,
  buildMasteryAnalytics,
  buildRuleExport,
  buildSabotageSession,
  getEligibleDojoPatternIds,
  gradeAuditSubmission,
  redactSessionForClient,
} from "./domain";
import type { AttemptRow, MasteryRow, PatternRow, SessionRow } from "./schema";

function parseJsonStrict(raw: string, label: string): unknown {
  try {
    return JSON.parse(raw) as unknown;
  } catch (err: unknown) {
    throw new DomainError(
      "CORRUPTED_STORAGE_JSON",
      `${label} の保存データが破損しています。`,
      500,
      { label, reason: err instanceof Error ? err.message : "parse_error" },
    );
  }
}

export function decodePatternRow(row: PatternRow): PatternCard {
  return PatternCardSchema.parse(
    parseJsonStrict(row.payloadJson, `pattern:${row.id}`),
  );
}

export function decodeSessionRow(row: SessionRow): SessionBundle {
  return SessionBundleSchema.parse(
    parseJsonStrict(row.payloadJson, `session:${row.id}`),
  );
}

export function decodeMasteryRow(row: MasteryRow): MasteryRecord {
  return {
    patternId: row.patternId,
    stage: MasteryStageSchema.parse(row.stage),
    learnCompleted: row.learnCompleted,
    guidedClears: row.guidedClears,
    dojoClears: row.dojoClears,
    dojoMisses: row.dojoMisses,
    totalHintsUsed: row.totalHintsUsed,
    intervalDays: row.intervalDays,
    nextReviewAt: row.nextReviewAt,
    updatedAt: row.updatedAt,
  };
}

export function decodeAttemptRow(row: AttemptRow): AttemptRecord {
  return {
    id: row.id,
    sessionId: row.sessionId,
    mode: SessionModeSchema.parse(row.mode),
    selectedPatternId: row.selectedPatternId,
    selectedFile: row.selectedFile,
    selectedLine: row.selectedLine,
    fixPrompt: row.fixPrompt,
    hintsUsed: row.hintsUsed,
    isCorrect: row.isCorrect,
    feedback: AttemptFeedbackSchema.parse(
      parseJsonStrict(row.feedbackJson, `attempt:${String(row.id)}`),
    ),
    createdAt: row.createdAt,
  };
}

async function loadAllPatterns(): Promise<PatternCard[]> {
  const rows = await db
    .select()
    .from(patterns)
    .orderBy(asc(patterns.level), asc(patterns.id));
  return rows.map(decodePatternRow);
}

async function loadAllMastery(): Promise<MasteryRecord[]> {
  const rows = await db
    .select()
    .from(mastery)
    .orderBy(asc(mastery.patternId));
  return rows.map(decodeMasteryRow);
}

function mergePatternsWithMastery(
  patternList: readonly PatternCard[],
  masteryList: readonly MasteryRecord[],
): PatternWithMastery[] {
  const masteryMap = new Map(masteryList.map((m) => [m.patternId, m]));
  const nowIso = new Date().toISOString();

  return patternList.map((card) => {
    const existing = masteryMap.get(card.id);
    const record: MasteryRecord = existing ?? {
      patternId: card.id,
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
    return {
      ...card,
      mastery: record,
    };
  });
}

export async function listPatternsWithMastery(): Promise<PatternWithMastery[]> {
  await ensureSeeded();
  const [patternList, masteryList] = await Promise.all([
    loadAllPatterns(),
    loadAllMastery(),
  ]);
  return mergePatternsWithMastery(patternList, masteryList);
}

export async function getMasteryPageBundle(): Promise<{
  dashboard: MasteryDashboardResponse;
  patterns: PatternWithMastery[];
  ruleExport: RuleExportPayload;
}> {
  await ensureSeeded();
  const [patternList, masteryList] = await Promise.all([
    loadAllPatterns(),
    loadAllMastery(),
  ]);
  const patternsWithMastery = mergePatternsWithMastery(patternList, masteryList);
  const { dueDojoQueue, analytics } = buildMasteryAnalytics(
    patternList,
    masteryList,
  );
  const ruleExport = buildRuleExport(patternList, masteryList);

  return {
    dashboard: {
      mastery: masteryList,
      dueDojoQueue,
      analytics,
    },
    patterns: patternsWithMastery,
    ruleExport,
  };
}

export async function getMasteryDashboard(): Promise<MasteryDashboardResponse> {
  await ensureSeeded();
  const [patternList, masteryList] = await Promise.all([
    loadAllPatterns(),
    loadAllMastery(),
  ]);
  const { dueDojoQueue, analytics } = buildMasteryAnalytics(
    patternList,
    masteryList,
  );
  return {
    mastery: masteryList,
    dueDojoQueue,
    analytics,
  };
}

export async function resetMasteryData(
  mode: "demo" | "zero",
): Promise<MasteryDashboardResponse> {
  await ensureSeeded();
  await resetSeededMastery(mode);
  return getMasteryDashboard();
}

export async function listSessionSummaries(): Promise<SessionSummary[]> {
  await ensureSeeded();
  const rows = await db
    .select()
    .from(sessions)
    .orderBy(desc(sessions.createdAt), asc(sessions.id));

  return rows.map((row) => {
    const bundle = decodeSessionRow(row);
    const status = SessionStatusSchema.parse(row.status);
    const shouldRevealPatterns =
      bundle.mode === "learn" || status === "completed";
    const criticalFileCount = bundle.files.filter(
      (f) => f.importance === "critical",
    ).length;

    return {
      id: bundle.id,
      featureTitle: bundle.featureTitle,
      summary: bundle.summary,
      mode: bundle.mode,
      status,
      unlockedHintLevel: row.unlockedHintLevel,
      fileCount: bundle.files.length,
      criticalFileCount,
      patternCount: bundle.primaryPatternIds.length,
      primaryPatternIds: shouldRevealPatterns ? bundle.primaryPatternIds : [],
      createdAt: row.createdAt,
      completedAt: row.completedAt,
    };
  });
}

export async function getPublicSessionById(
  sessionId: string,
): Promise<PublicSessionDetail> {
  await ensureSeeded();
  const [row] = await db
    .select()
    .from(sessions)
    .where(eq(sessions.id, sessionId))
    .limit(1);

  if (row === undefined) {
    throw new DomainError(
      "SESSION_NOT_FOUND",
      `セッション (${sessionId}) が見つかりません。`,
      404,
    );
  }

  const [masteryList, latestAttemptRows] = await Promise.all([
    loadAllMastery(),
    db
      .select()
      .from(attempts)
      .where(eq(attempts.sessionId, sessionId))
      .orderBy(desc(attempts.id))
      .limit(1),
  ]);

  const bundle = decodeSessionRow(row);
  const status = SessionStatusSchema.parse(row.status);
  const eligibleDojoPatternIds = getEligibleDojoPatternIds(masteryList);
  const latestAttemptRow = latestAttemptRows[0];
  const latestAttempt =
    latestAttemptRow !== undefined ? decodeAttemptRow(latestAttemptRow) : null;

  return redactSessionForClient(
    bundle,
    {
      status,
      unlockedHintLevel: row.unlockedHintLevel,
      createdAt: row.createdAt,
      completedAt: row.completedAt,
    },
    eligibleDojoPatternIds,
    latestAttempt,
  );
}

export async function importSessionBundle(
  bundle: SessionBundle,
): Promise<PublicSessionDetail> {
  await ensureSeeded();

  const [patternList, masteryList, existingRows] = await Promise.all([
    loadAllPatterns(),
    loadAllMastery(),
    db
      .select({ id: sessions.id })
      .from(sessions)
      .where(eq(sessions.id, bundle.id))
      .limit(1),
  ]);

  if (existingRows.length > 0) {
    throw new DomainError(
      "SESSION_ALREADY_EXISTS",
      `同じIDのセッション (${bundle.id}) がすでに存在します。`,
      409,
    );
  }

  const knownPatternIds = new Set(patternList.map((p) => p.id));
  const unknownPatterns = bundle.primaryPatternIds.filter(
    (id) => !knownPatternIds.has(id),
  );
  if (unknownPatterns.length > 0) {
    throw new DomainError(
      "UNKNOWN_PATTERN_ID",
      `未定義のパターンIDが含まれています: ${unknownPatterns.join(", ")}`,
      422,
      { unknownPatterns },
    );
  }

  if (bundle.mode === "dojo") {
    const masteryMap = new Map(masteryList.map((m) => [m.patternId, m]));
    assertDojoEligible(bundle.primaryPatternIds, masteryMap);
  }

  const nowIso = new Date().toISOString();
  await db.insert(sessions).values({
    id: bundle.id,
    featureTitle: bundle.featureTitle,
    mode: bundle.mode,
    status: "active",
    unlockedHintLevel: 0,
    payloadJson: JSON.stringify(bundle),
    createdAt: nowIso,
    completedAt: null,
  });

  const eligibleDojoPatternIds = getEligibleDojoPatternIds(masteryList);
  return redactSessionForClient(
    bundle,
    {
      status: "active",
      unlockedHintLevel: 0,
      createdAt: nowIso,
      completedAt: null,
    },
    eligibleDojoPatternIds,
    null,
  );
}

export async function unlockNextGuidedHint(
  sessionId: string,
): Promise<UnlockHintResponse> {
  await ensureSeeded();

  const [row] = await db
    .select()
    .from(sessions)
    .where(eq(sessions.id, sessionId))
    .limit(1);

  if (row === undefined) {
    throw new DomainError(
      "SESSION_NOT_FOUND",
      `セッション (${sessionId}) が見つかりません。`,
      404,
    );
  }

  const bundle = decodeSessionRow(row);
  if (bundle.mode === "dojo") {
    throw new DomainError(
      "HINTS_FORBIDDEN_IN_DOJO",
      "Dojo モードではヒントを使用できません（鉄則: ヒントなし実践）。",
      403,
    );
  }
  if (bundle.mode !== "guided") {
    throw new DomainError(
      "HINTS_NOT_APPLICABLE",
      "段階ヒントは Guided モードでのみ解放できます。",
      400,
    );
  }

  const sortedHints = [...bundle.guidedHints].sort((a, b) => a.level - b.level);
  const maxLevel = sortedHints.reduce((acc, h) => Math.max(acc, h.level), 0);
  const currentLevel = row.unlockedHintLevel;

  if (currentLevel >= maxLevel) {
    return {
      sessionId,
      unlockedHintLevel: currentLevel,
      hints: sortedHints.filter((h) => h.level <= currentLevel),
      hasMoreHints: false,
    };
  }

  const nextLevel = currentLevel + 1;
  const updatedRows = await db
    .update(sessions)
    .set({ unlockedHintLevel: nextLevel })
    .where(
      and(
        eq(sessions.id, sessionId),
        eq(sessions.unlockedHintLevel, currentLevel),
      ),
    )
    .returning();

  let effectiveLevel = nextLevel;
  if (updatedRows.length === 0) {
    const [reloaded] = await db
      .select()
      .from(sessions)
      .where(eq(sessions.id, sessionId))
      .limit(1);
    effectiveLevel = reloaded?.unlockedHintLevel ?? currentLevel;
  } else {
    const now = new Date();
    const masteryList = await loadAllMastery();
    const masteryMap = new Map(masteryList.map((m) => [m.patternId, m]));

    for (const patternId of bundle.primaryPatternIds) {
      const currentMastery = masteryMap.get(patternId);
      if (currentMastery === undefined) {
        continue;
      }
      const nextMastery = applyGuidedHintIncrement(currentMastery, now);
      await db
        .update(mastery)
        .set({
          totalHintsUsed: nextMastery.totalHintsUsed,
          updatedAt: nextMastery.updatedAt,
        })
        .where(eq(mastery.patternId, patternId));
    }
  }

  return {
    sessionId,
    unlockedHintLevel: effectiveLevel,
    hints: sortedHints.filter((h) => h.level <= effectiveLevel),
    hasMoreHints: effectiveLevel < maxLevel,
  };
}

export async function submitSessionAudit(
  sessionId: string,
  payload: SubmitAuditPayload,
): Promise<SubmitAuditResponse> {
  await ensureSeeded();

  const [row] = await db
    .select()
    .from(sessions)
    .where(eq(sessions.id, sessionId))
    .limit(1);

  if (row === undefined) {
    throw new DomainError(
      "SESSION_NOT_FOUND",
      `セッション (${sessionId}) が見つかりません。`,
      404,
    );
  }

  const bundle = decodeSessionRow(row);
  const isScoredMode = bundle.mode === "guided" || bundle.mode === "dojo";

  if (isScoredMode && row.status === "completed") {
    throw new DomainError(
      "SESSION_ALREADY_COMPLETED",
      "このセッションはすでに採点・完了済みです。同じセッションの二重提出はできません。",
      409,
    );
  }

  const masteryList = await loadAllMastery();
  const masteryMap = new Map(masteryList.map((m) => [m.patternId, m]));

  if (bundle.mode === "dojo") {
    assertDojoEligible(bundle.primaryPatternIds, masteryMap);
  }

  const now = new Date();
  const nowIso = now.toISOString();

  if (isScoredMode) {
    const transitioned = await db
      .update(sessions)
      .set({
        status: "completed",
        completedAt: nowIso,
      })
      .where(and(eq(sessions.id, bundle.id), eq(sessions.status, "active")))
      .returning({ id: sessions.id });

    if (transitioned.length === 0) {
      throw new DomainError(
        "SESSION_ALREADY_COMPLETED",
        "このセッションはすでに採点・完了済みです。同じセッションの二重提出はできません。",
        409,
      );
    }
  } else if (row.status !== "completed") {
    await db
      .update(sessions)
      .set({
        status: "completed",
        completedAt: nowIso,
      })
      .where(and(eq(sessions.id, bundle.id), eq(sessions.status, "active")));
  }

  const { isCorrect, feedback } = gradeAuditSubmission(bundle, payload);

  const [insertedAttempt] = await db
    .insert(attempts)
    .values({
      sessionId: bundle.id,
      mode: bundle.mode,
      selectedPatternId: payload.selectedPatternId ?? null,
      selectedFile: payload.selectedFile ?? null,
      selectedLine: payload.selectedLine ?? null,
      fixPrompt: payload.fixPrompt,
      hintsUsed: row.unlockedHintLevel,
      isCorrect: isCorrect ? 1 : 0,
      feedbackJson: JSON.stringify(feedback),
      createdAt: nowIso,
    })
    .returning();

  if (insertedAttempt === undefined) {
    throw new DomainError(
      "ATTEMPT_PERSIST_FAILED",
      "回答結果の保存に失敗しました。",
      500,
    );
  }

  const updatedMastery: MasteryRecord[] = [];
  for (const patternId of bundle.primaryPatternIds) {
    const current = masteryMap.get(patternId) ?? {
      patternId,
      stage: "unseen" as const,
      learnCompleted: 0,
      guidedClears: 0,
      dojoClears: 0,
      dojoMisses: 0,
      totalHintsUsed: 0,
      intervalDays: 0,
      nextReviewAt: null,
      updatedAt: nowIso,
    };

    const next =
      bundle.mode === "learn"
        ? applyLearnCompletion(current, now)
        : bundle.mode === "guided"
          ? applyGuidedSubmission(current, isCorrect, now)
          : applyDojoSubmission(current, isCorrect, now);

    await db
      .insert(mastery)
      .values(next)
      .onConflictDoUpdate({
        target: mastery.patternId,
        set: {
          stage: next.stage,
          learnCompleted: next.learnCompleted,
          guidedClears: next.guidedClears,
          dojoClears: next.dojoClears,
          dojoMisses: next.dojoMisses,
          totalHintsUsed: next.totalHintsUsed,
          intervalDays: next.intervalDays,
          nextReviewAt: next.nextReviewAt,
          updatedAt: next.updatedAt,
        },
      });

    updatedMastery.push(next);
  }

  return {
    sessionId: bundle.id,
    mode: bundle.mode,
    isCorrect,
    feedback,
    groundTruth: bundle.groundTruth,
    fixPreview: bundle.fixPreview,
    updatedMastery,
    attempt: decodeAttemptRow(insertedAttempt),
  };
}

export async function generateDojoSession(
  patternId: string,
): Promise<PublicSessionDetail> {
  await ensureSeeded();

  const [[patternRow], masteryList] = await Promise.all([
    db
      .select()
      .from(patterns)
      .where(eq(patterns.id, patternId))
      .limit(1),
    loadAllMastery(),
  ]);

  if (patternRow === undefined) {
    throw new DomainError(
      "PATTERN_NOT_FOUND",
      `パターン (${patternId}) が見つかりません。`,
      404,
    );
  }

  const masteryMap = new Map(masteryList.map((m) => [m.patternId, m]));
  assertDojoEligible([patternId], masteryMap);

  const patternCard = decodePatternRow(patternRow);
  const challenge = findBundledChallenge(patternCard.id);
  const now = new Date();
  const bundle = buildSabotageSession(patternCard, now, challenge);
  const nowIso = now.toISOString();

  await db.insert(sessions).values({
    id: bundle.id,
    featureTitle: bundle.featureTitle,
    mode: bundle.mode,
    status: "active",
    unlockedHintLevel: 0,
    payloadJson: JSON.stringify(bundle),
    createdAt: nowIso,
    completedAt: null,
  });

  const eligibleDojoPatternIds = getEligibleDojoPatternIds(masteryList);
  return redactSessionForClient(
    bundle,
    {
      status: "active",
      unlockedHintLevel: 0,
      createdAt: nowIso,
      completedAt: null,
    },
    eligibleDojoPatternIds,
    null,
  );
}

export async function exportRulesFromDb(): Promise<RuleExportPayload> {
  await ensureSeeded();
  const [patternList, masteryList] = await Promise.all([
    loadAllPatterns(),
    loadAllMastery(),
  ]);
  return buildRuleExport(patternList, masteryList);
}
