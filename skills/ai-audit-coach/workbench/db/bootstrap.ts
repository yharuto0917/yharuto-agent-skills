import { attempts, mastery, patterns, sessions } from "@schema";
import { count, db, sql } from "void/db";
import { buildSeedPayload } from "./seed-data";

async function createTablesIfMissing(): Promise<void> {
  await db.run(sql`
    CREATE TABLE IF NOT EXISTS patterns (
      id TEXT PRIMARY KEY NOT NULL,
      level INTEGER NOT NULL,
      lens TEXT NOT NULL,
      title TEXT NOT NULL,
      payload_json TEXT NOT NULL
    )
  `);

  await db.run(sql`
    CREATE TABLE IF NOT EXISTS sessions (
      id TEXT PRIMARY KEY NOT NULL,
      feature_title TEXT NOT NULL,
      mode TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'active',
      unlocked_hint_level INTEGER NOT NULL DEFAULT 0,
      payload_json TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      completed_at TEXT
    )
  `);

  await db.run(sql`
    CREATE TABLE IF NOT EXISTS mastery (
      pattern_id TEXT PRIMARY KEY NOT NULL,
      stage TEXT NOT NULL DEFAULT 'unseen',
      learn_completed INTEGER NOT NULL DEFAULT 0,
      guided_clears INTEGER NOT NULL DEFAULT 0,
      dojo_clears INTEGER NOT NULL DEFAULT 0,
      dojo_misses INTEGER NOT NULL DEFAULT 0,
      total_hints_used INTEGER NOT NULL DEFAULT 0,
      interval_days INTEGER NOT NULL DEFAULT 0,
      next_review_at TEXT,
      updated_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
  `);

  await db.run(sql`
    CREATE TABLE IF NOT EXISTS attempts (
      id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
      session_id TEXT NOT NULL,
      mode TEXT NOT NULL,
      selected_pattern_id TEXT,
      selected_file TEXT,
      selected_line INTEGER,
      fix_prompt TEXT NOT NULL DEFAULT '',
      hints_used INTEGER NOT NULL DEFAULT 0,
      is_correct INTEGER NOT NULL DEFAULT 0,
      feedback_json TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
  `);
}

function chunkRows<T>(rows: readonly T[], chunkSize: number): T[][] {
  const chunks: T[][] = [];
  for (let idx = 0; idx < rows.length; idx += chunkSize) {
    chunks.push(rows.slice(idx, idx + chunkSize));
  }
  return chunks;
}

// Keep each batch well below Cloudflare D1's 100-bind-parameter limit:
// patterns = 5 cols * 15 = 75 params; mastery = 10 cols * 8 = 80 params.
const PATTERN_BATCH_SIZE = 15;
const MASTERY_BATCH_SIZE = 8;

async function upsertPatternRows(
  rows: ReturnType<typeof buildSeedPayload>["patternRows"],
): Promise<void> {
  for (const batch of chunkRows(rows, PATTERN_BATCH_SIZE)) {
    await db
      .insert(patterns)
      .values(batch)
      .onConflictDoUpdate({
        target: patterns.id,
        set: {
          level: sql`excluded.level`,
          lens: sql`excluded.lens`,
          title: sql`excluded.title`,
          payloadJson: sql`excluded.payload_json`,
        },
      });
  }
}

async function ensureMasteryRows(
  rows: ReturnType<typeof buildSeedPayload>["masteryRows"],
): Promise<void> {
  for (const batch of chunkRows(rows, MASTERY_BATCH_SIZE)) {
    await db
      .insert(mastery)
      .values(batch)
      .onConflictDoNothing({ target: mastery.patternId });
  }
}

let bootstrapPromise: Promise<void> | null = null;

async function runBootstrap(): Promise<void> {
  await createTablesIfMissing();

  const payload = buildSeedPayload("demo");

  await upsertPatternRows(payload.patternRows);
  await ensureMasteryRows(payload.masteryRows);

  const [sessionCountRow] = await db.select({ value: count() }).from(sessions);
  const existingSessionCount = sessionCountRow?.value ?? 0;
  if (existingSessionCount === 0) {
    for (const row of payload.sessionRows) {
      await db.insert(sessions).values(row).onConflictDoNothing();
    }
  }
}

export async function ensureSeeded(): Promise<void> {
  if (bootstrapPromise === null) {
    bootstrapPromise = runBootstrap().catch((err: unknown) => {
      bootstrapPromise = null;
      throw err;
    });
  }
  await bootstrapPromise;
}

export async function resetSeededMastery(mode: "demo" | "zero"): Promise<void> {
  await createTablesIfMissing();
  const payload = buildSeedPayload(mode);

  await db.delete(attempts);
  await db.delete(mastery);

  await upsertPatternRows(payload.patternRows);
  for (const batch of chunkRows(payload.masteryRows, MASTERY_BATCH_SIZE)) {
    await db.insert(mastery).values(batch);
  }
  for (const row of payload.sessionRows) {
    await db.insert(sessions).values(row).onConflictDoNothing();
  }

  await db.update(sessions).set({
    status: "active",
    unlockedHintLevel: 0,
    completedAt: null,
  });
}
