import { sql } from "void/db";
import { integer, sqliteTable, text } from "void/schema-d1";

export const patterns = sqliteTable("patterns", {
  id: text("id").primaryKey(),
  level: integer("level").notNull(),
  lens: text("lens").notNull(),
  title: text("title").notNull(),
  payloadJson: text("payload_json").notNull(),
});

export const sessions = sqliteTable("sessions", {
  id: text("id").primaryKey(),
  featureTitle: text("feature_title").notNull(),
  mode: text("mode").notNull(),
  status: text("status").notNull().default("active"),
  unlockedHintLevel: integer("unlocked_hint_level").notNull().default(0),
  payloadJson: text("payload_json").notNull(),
  createdAt: text("created_at")
    .notNull()
    .default(sql`(datetime('now'))`),
  completedAt: text("completed_at"),
});

export const mastery = sqliteTable("mastery", {
  patternId: text("pattern_id").primaryKey(),
  stage: text("stage").notNull().default("unseen"),
  learnCompleted: integer("learn_completed").notNull().default(0),
  guidedClears: integer("guided_clears").notNull().default(0),
  dojoClears: integer("dojo_clears").notNull().default(0),
  dojoMisses: integer("dojo_misses").notNull().default(0),
  totalHintsUsed: integer("total_hints_used").notNull().default(0),
  intervalDays: integer("interval_days").notNull().default(0),
  nextReviewAt: text("next_review_at"),
  updatedAt: text("updated_at")
    .notNull()
    .default(sql`(datetime('now'))`),
});

export const attempts = sqliteTable("attempts", {
  id: integer("id").primaryKey({ autoIncrement: true }),
  sessionId: text("session_id").notNull(),
  mode: text("mode").notNull(),
  selectedPatternId: text("selected_pattern_id"),
  selectedFile: text("selected_file"),
  selectedLine: integer("selected_line"),
  fixPrompt: text("fix_prompt").notNull().default(""),
  hintsUsed: integer("hints_used").notNull().default(0),
  isCorrect: integer("is_correct").notNull().default(0),
  feedbackJson: text("feedback_json").notNull(),
  createdAt: text("created_at")
    .notNull()
    .default(sql`(datetime('now'))`),
});

export type PatternRow = typeof patterns.$inferSelect;
export type SessionRow = typeof sessions.$inferSelect;
export type MasteryRow = typeof mastery.$inferSelect;
export type AttemptRow = typeof attempts.$inferSelect;
