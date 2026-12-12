import { z } from "zod";
import rawPatterns from "../../atlas/patterns.json";
import rawSessions from "../../samples/sessions.json";
import {
  PatternCardSchema,
  SessionBundleSchema,
  type MasteryRecord,
  type PatternCard,
  type SessionBundle,
} from "../shared/types";
import { createInitialMasteryRecords } from "./domain";

const PatternListSchema = z.array(PatternCardSchema);
const SessionListSchema = z.array(SessionBundleSchema);

let cachedPatterns: readonly PatternCard[] | null = null;
let cachedSessions: readonly SessionBundle[] | null = null;

export function loadBundledPatterns(): readonly PatternCard[] {
  if (cachedPatterns === null) {
    cachedPatterns = PatternListSchema.parse(rawPatterns);
  }
  return cachedPatterns;
}

export function loadBundledSessions(): readonly SessionBundle[] {
  if (cachedSessions === null) {
    cachedSessions = SessionListSchema.parse(rawSessions);
  }
  return cachedSessions;
}

export interface SeedPayload {
  patternRows: Array<{
    id: string;
    level: number;
    lens: string;
    title: string;
    payloadJson: string;
  }>;
  sessionRows: Array<{
    id: string;
    featureTitle: string;
    mode: string;
    status: string;
    unlockedHintLevel: number;
    payloadJson: string;
    createdAt: string;
    completedAt: null;
  }>;
  masteryRows: MasteryRecord[];
}

export function buildSeedPayload(
  mode: "demo" | "zero" = "demo",
  now: Date = new Date(),
): SeedPayload {
  const patternList = loadBundledPatterns();
  const sessionList = loadBundledSessions();

  const patternRows = patternList.map((card) => ({
    id: card.id,
    level: card.level,
    lens: card.lens,
    title: card.title,
    payloadJson: JSON.stringify(card),
  }));

  const sessionRows = sessionList.map((bundle, idx) => ({
    id: bundle.id,
    featureTitle: bundle.featureTitle,
    mode: bundle.mode,
    status: "active",
    unlockedHintLevel: 0,
    payloadJson: JSON.stringify(bundle),
    createdAt: new Date(
      now.getTime() - (sessionList.length - idx) * 60_000,
    ).toISOString(),
    completedAt: null,
  }));

  const masteryRows = createInitialMasteryRecords(
    patternList.map((p) => p.id),
    mode,
    now,
  );

  return { patternRows, sessionRows, masteryRows };
}
