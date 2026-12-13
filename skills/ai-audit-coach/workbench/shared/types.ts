import { z } from "zod";

export const PatternIdSchema = z
  .string()
  .regex(/^L[1-4]-(?:0[1-9]|[1-9][0-9])$/, {
    message: "Pattern ID must match L1-01..L4-99 format",
  });
export type PatternId = z.infer<typeof PatternIdSchema>;

export const PatternLevelSchema = z.union([
  z.literal(1),
  z.literal(2),
  z.literal(3),
  z.literal(4),
]);
export type PatternLevel = z.infer<typeof PatternLevelSchema>;

export const PatternLensSchema = z.enum([
  "slop",
  "architecture",
  "security",
  "testing",
]);
export type PatternLens = z.infer<typeof PatternLensSchema>;

export const PatternClusterSchema = z.enum([
  "1A",
  "1B",
  "1C",
  "2A",
  "2B",
  "2C",
  "2D",
  "3A",
  "3B",
  "3C",
  "3D",
  "3E",
  "4A",
  "4B",
  "4C",
]);
export type PatternCluster = z.infer<typeof PatternClusterSchema>;

export const PatternTierSchema = z.enum(["core", "specialized"]);
export type PatternTier = z.infer<typeof PatternTierSchema>;

export const PatternTrackSchema = z.enum([
  "core",
  "frontend",
  "backend-db",
  "runtime",
  "supply-chain",
]);
export type PatternTrack = z.infer<typeof PatternTrackSchema>;

export const ApplicableLayerSchema = z.enum([
  "api",
  "ui",
  "domain",
  "db",
  "test",
  "deps",
  "ci",
]);
export type ApplicableLayer = z.infer<typeof ApplicableLayerSchema>;

export const DetectionStrategySchema = z.enum([
  "auto",
  "heuristic",
  "semantic",
]);
export type DetectionStrategy = z.infer<typeof DetectionStrategySchema>;

export const ContrastLanguageSchema = z.enum([
  "typescript",
  "tsx",
  "python",
  "go",
  "rust",
  "sql",
  "json",
  "yaml",
  "bash",
  "hcl",
]);
export type ContrastLanguage = z.infer<typeof ContrastLanguageSchema>;

export const PatternEvidenceSchema = z.object({
  standards: z.array(z.string().min(1)).optional(),
  empirical: z.array(z.string().min(1)).optional(),
  internalGuidelines: z.array(z.string().min(1)).optional(),
});
export type PatternEvidence = z.infer<typeof PatternEvidenceSchema>;

export const PatternLinterRulesSchema = z.object({
  oxlint: z.record(z.string(), z.unknown()).optional(),
  eslint: z
    .union([z.array(z.string()), z.record(z.string(), z.unknown())])
    .optional(),
  ruff: z.array(z.string().min(1)).optional(),
});
export type PatternLinterRules = z.infer<typeof PatternLinterRulesSchema>;

export const ThoughtTraceStepSchema = z.object({
  step: z.number().int().positive(),
  focusLine: z.number().int().nonnegative(),
  title: z.string().min(1),
  note: z.string().min(1),
});
export type ThoughtTraceStep = z.infer<typeof ThoughtTraceStepSchema>;

export const SafeHttpUrlSchema = z
  .string()
  .url()
  .refine(
    (value) => {
      try {
        const parsed = new URL(value);
        return parsed.protocol === "https:" || parsed.protocol === "http:";
      } catch {
        return false;
      }
    },
    { message: "URL must use http:// or https:// scheme" },
  );

export const PrimarySourceSchema = z.object({
  label: z.string().min(1),
  url: SafeHttpUrlSchema,
});
export type PrimarySource = z.infer<typeof PrimarySourceSchema>;

export const PatternCardSchema = z.object({
  id: PatternIdSchema,
  level: PatternLevelSchema,
  lens: PatternLensSchema,
  cluster: PatternClusterSchema.optional(),
  tier: PatternTierSchema.optional(),
  track: PatternTrackSchema.optional(),
  title: z.string().min(1),
  summary: z.string().min(1),
  why: z.object({
    explanation: z.string().min(1),
    mermaid: z.string().min(1),
  }),
  contrast: z.object({
    language: z.string().min(1),
    badTitle: z.string().min(1),
    badCode: z.string().min(1),
    goodTitle: z.string().min(1),
    goodCode: z.string().min(1),
  }),
  signal: z.object({
    question: z.string().min(1),
    diffTokens: z.array(z.string().min(1)),
  }),
  primarySources: z.array(PrimarySourceSchema),
  workedExample: z.object({
    file: z.string().min(1),
    diff: z.string().min(1),
    thoughtTrace: z.array(ThoughtTraceStepSchema),
    fixPrompt: z.string().min(1),
  }),
  applicableLayers: z.array(ApplicableLayerSchema).optional(),
  keywords: z.array(z.string().min(1)).optional(),
  detectionStrategy: DetectionStrategySchema.optional(),
  evidence: PatternEvidenceSchema.optional(),
  linterRules: PatternLinterRulesSchema.optional(),
});
export type PatternCard = z.infer<typeof PatternCardSchema>;

export const SabotageChallengeSchema = z
  .object({
    patternId: PatternIdSchema,
    featureTitle: z.string().min(1),
    summary: z.string().min(1),
    file: z.string().min(1),
    triageReason: z.string().min(1),
    dataflowMermaid: z.string().min(1),
    diff: z.string().min(1),
    startLine: z.number().int().positive(),
    endLine: z.number().int().positive(),
    explanation: z.string().min(1),
    fixSuggestion: z.string().min(1),
    afterCode: z.string().min(1),
    hintL1: z.string().min(1),
    hintL2: z.string().min(1),
  })
  .refine((challenge) => challenge.startLine <= challenge.endLine, {
    message: "startLine must be less than or equal to endLine",
  });
export type SabotageChallenge = z.infer<typeof SabotageChallengeSchema>;

export const SessionModeSchema = z.enum(["learn", "guided", "dojo"]);
export type SessionMode = z.infer<typeof SessionModeSchema>;

export const SessionStatusSchema = z.enum(["active", "completed"]);
export type SessionStatus = z.infer<typeof SessionStatusSchema>;

export const DeterministicCheckSchema = z.object({
  tool: z.string().min(1),
  status: z.enum(["passed", "failed", "warning"]),
  summary: z.string().min(1),
});
export type DeterministicCheck = z.infer<typeof DeterministicCheckSchema>;

export const SessionFileSchema = z.object({
  path: z.string().min(1),
  importance: z.enum(["critical", "boilerplate"]),
  triageReason: z.string().min(1),
  diff: z.string(),
  highlightRange: z
    .object({
      startLine: z.number().int().nonnegative(),
      endLine: z.number().int().nonnegative(),
    })
    .optional(),
});
export type SessionFile = z.infer<typeof SessionFileSchema>;

export const LearnAnnotationSchema = z.object({
  file: z.string().min(1),
  line: z.number().int().nonnegative(),
  phase: z.enum(["open", "signal", "diagnosis", "fix"]),
  title: z.string().min(1),
  body: z.string().min(1),
});
export type LearnAnnotation = z.infer<typeof LearnAnnotationSchema>;

export const FixPreviewSchema = z.object({
  promptTemplate: z.string().min(1),
  afterCode: z.string(),
});
export type FixPreview = z.infer<typeof FixPreviewSchema>;

export const GuidedHintLevelSchema = z.union([
  z.literal(1),
  z.literal(2),
  z.literal(3),
]);
export type GuidedHintLevel = z.infer<typeof GuidedHintLevelSchema>;

export const GuidedHintSchema = z.object({
  level: GuidedHintLevelSchema,
  title: z.string().min(1),
  body: z.string().min(1),
});
export type GuidedHint = z.infer<typeof GuidedHintSchema>;

export const GroundTruthItemSchema = z.object({
  patternId: z.string().min(1),
  file: z.string().min(1),
  startLine: z.number().int().nonnegative(),
  endLine: z.number().int().nonnegative(),
  explanation: z.string().min(1),
  fixSuggestion: z.string().min(1),
});
export type GroundTruthItem = z.infer<typeof GroundTruthItemSchema>;

export const SessionBundleSchema = z.object({
  id: z.string().min(1),
  featureTitle: z.string().min(1),
  summary: z.string().min(1),
  mode: SessionModeSchema,
  dataflowMermaid: z.string().min(1),
  deterministicChecks: z.array(DeterministicCheckSchema),
  files: z.array(SessionFileSchema).min(1),
  primaryPatternIds: z.array(z.string().min(1)).min(1),
  candidatePatternIds: z.array(z.string().min(1)),
  learnAnnotations: z.array(LearnAnnotationSchema),
  fixPreview: FixPreviewSchema,
  guidedHints: z.array(GuidedHintSchema),
  groundTruth: z.array(GroundTruthItemSchema).min(1),
});
export type SessionBundle = z.infer<typeof SessionBundleSchema>;

export const MasteryStageSchema = z.enum([
  "unseen",
  "learned",
  "guided_1",
  "guided_2",
  "mastered",
]);
export type MasteryStage = z.infer<typeof MasteryStageSchema>;

export const MasteryRecordSchema = z.object({
  patternId: z.string().min(1),
  stage: MasteryStageSchema,
  learnCompleted: z.number().int().min(0).max(1),
  guidedClears: z.number().int().min(0),
  dojoClears: z.number().int().min(0),
  dojoMisses: z.number().int().min(0),
  totalHintsUsed: z.number().int().min(0),
  intervalDays: z.number().int().min(0),
  nextReviewAt: z.string().nullable(),
  updatedAt: z.string().min(1),
});
export type MasteryRecord = z.infer<typeof MasteryRecordSchema>;

export const PatternWithMasterySchema = PatternCardSchema.extend({
  mastery: MasteryRecordSchema,
});
export type PatternWithMastery = z.infer<typeof PatternWithMasterySchema>;

export const AttemptFeedbackSchema = z.object({
  patternMatched: z.boolean(),
  fileMatched: z.boolean(),
  lineMatched: z.boolean(),
  summary: z.string().min(1),
  matchedPatternIds: z.array(z.string()),
  expectedPatternIds: z.array(z.string()),
  generatedFixPrompt: z.string(),
});
export type AttemptFeedback = z.infer<typeof AttemptFeedbackSchema>;

export const AttemptRecordSchema = z.object({
  id: z.number().int().positive(),
  sessionId: z.string().min(1),
  mode: SessionModeSchema,
  selectedPatternId: z.string().nullable(),
  selectedFile: z.string().nullable(),
  selectedLine: z.number().int().nullable(),
  fixPrompt: z.string(),
  hintsUsed: z.number().int().min(0),
  isCorrect: z.number().int().min(0).max(1),
  feedback: AttemptFeedbackSchema,
  createdAt: z.string().min(1),
});
export type AttemptRecord = z.infer<typeof AttemptRecordSchema>;

export const SessionSummarySchema = z.object({
  id: z.string().min(1),
  featureTitle: z.string().min(1),
  summary: z.string().min(1),
  mode: SessionModeSchema,
  status: SessionStatusSchema,
  unlockedHintLevel: z.number().int().min(0).max(3),
  fileCount: z.number().int().nonnegative(),
  criticalFileCount: z.number().int().nonnegative(),
  patternCount: z.number().int().nonnegative(),
  primaryPatternIds: z.array(z.string()),
  createdAt: z.string().min(1),
  completedAt: z.string().nullable(),
});
export type SessionSummary = z.infer<typeof SessionSummarySchema>;

export const PublicSessionDetailSchema = z.object({
  id: z.string().min(1),
  featureTitle: z.string().min(1),
  summary: z.string().min(1),
  mode: SessionModeSchema,
  status: SessionStatusSchema,
  unlockedHintLevel: z.number().int().min(0).max(3),
  totalHintLevels: z.number().int().min(0).max(3),
  dataflowMermaid: z.string().min(1),
  deterministicChecks: z.array(DeterministicCheckSchema),
  files: z.array(SessionFileSchema),
  primaryPatternIds: z.array(z.string()),
  candidatePatternIds: z.array(z.string()),
  eligibleDojoPatternIds: z.array(z.string()),
  learnAnnotations: z.array(LearnAnnotationSchema),
  fixPreview: FixPreviewSchema.nullable(),
  guidedHints: z.array(GuidedHintSchema),
  groundTruth: z.array(GroundTruthItemSchema).nullable(),
  createdAt: z.string().min(1),
  completedAt: z.string().nullable(),
  latestAttempt: AttemptRecordSchema.nullable(),
});
export type PublicSessionDetail = z.infer<typeof PublicSessionDetailSchema>;

export const SubmitAuditSchema = z.object({
  selectedPatternId: z.string().min(1).optional(),
  selectedFile: z.string().min(1).optional(),
  selectedLine: z.number().int().nonnegative().optional(),
  fixPrompt: z.string().max(4000).optional().default(""),
});
export type SubmitAuditPayload = z.infer<typeof SubmitAuditSchema>;

export const SubmitAuditResponseSchema = z.object({
  sessionId: z.string().min(1),
  mode: SessionModeSchema,
  isCorrect: z.boolean(),
  feedback: AttemptFeedbackSchema,
  groundTruth: z.array(GroundTruthItemSchema),
  fixPreview: FixPreviewSchema,
  updatedMastery: z.array(MasteryRecordSchema),
  attempt: AttemptRecordSchema,
});
export type SubmitAuditResponse = z.infer<typeof SubmitAuditResponseSchema>;

export const UnlockHintResponseSchema = z.object({
  sessionId: z.string().min(1),
  unlockedHintLevel: z.number().int().min(0).max(3),
  hints: z.array(GuidedHintSchema),
  hasMoreHints: z.boolean(),
});
export type UnlockHintResponse = z.infer<typeof UnlockHintResponseSchema>;

export const DojoGenerateSchema = z.object({
  patternId: z.string().min(1),
});
export type DojoGeneratePayload = z.infer<typeof DojoGenerateSchema>;

export const ResetMasterySchema = z.object({
  mode: z.enum(["demo", "zero"]),
});
export type ResetMasteryPayload = z.infer<typeof ResetMasterySchema>;

export const MasteryDueItemSchema = z.object({
  patternId: z.string().min(1),
  title: z.string().min(1),
  lens: PatternLensSchema,
  level: PatternLevelSchema,
  stage: MasteryStageSchema,
  intervalDays: z.number().int().min(0),
  nextReviewAt: z.string().nullable(),
  isDue: z.boolean(),
});
export type MasteryDueItem = z.infer<typeof MasteryDueItemSchema>;

export const MasteryAnalyticsSchema = z.object({
  totalPatterns: z.number().int().nonnegative(),
  learnedCount: z.number().int().nonnegative(),
  dojoEligibleCount: z.number().int().nonnegative(),
  masteredCount: z.number().int().nonnegative(),
  dueDojoCount: z.number().int().nonnegative(),
  totalDojoMisses: z.number().int().nonnegative(),
  totalHintsUsed: z.number().int().nonnegative(),
  weakestPatterns: z.array(
    z.object({
      patternId: z.string().min(1),
      title: z.string().min(1),
      dojoMisses: z.number().int().nonnegative(),
      totalHintsUsed: z.number().int().nonnegative(),
      priorityScore: z.number().int().nonnegative(),
    }),
  ),
});
export type MasteryAnalytics = z.infer<typeof MasteryAnalyticsSchema>;

export const MasteryDashboardResponseSchema = z.object({
  mastery: z.array(MasteryRecordSchema),
  dueDojoQueue: z.array(MasteryDueItemSchema),
  analytics: MasteryAnalyticsSchema,
});
export type MasteryDashboardResponse = z.infer<
  typeof MasteryDashboardResponseSchema
>;

export const RuleExportItemSchema = z.object({
  patternId: z.string().min(1),
  title: z.string().min(1),
  lens: PatternLensSchema,
  level: PatternLevelSchema,
  dojoMisses: z.number().int().nonnegative(),
  totalHintsUsed: z.number().int().nonnegative(),
  priorityScore: z.number().int().nonnegative(),
  reason: z.string().min(1),
});
export type RuleExportItem = z.infer<typeof RuleExportItemSchema>;

export const RuleExportPayloadSchema = z.object({
  reviewMd: z.string().min(1),
  oxlintConfig: z.string().min(1),
  ruffConfig: z.string().min(1),
  prioritizedPatterns: z.array(RuleExportItemSchema),
  fallbackUsed: z.boolean(),
});
export type RuleExportPayload = z.infer<typeof RuleExportPayloadSchema>;

export const ApiErrorBodySchema = z.object({
  error: z.object({
    code: z.string().min(1),
    message: z.string().min(1),
    details: z.record(z.string(), z.unknown()).optional(),
  }),
});
export type ApiErrorBody = z.infer<typeof ApiErrorBodySchema>;
