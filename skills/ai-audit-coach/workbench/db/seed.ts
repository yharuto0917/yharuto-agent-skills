import { defineSeed } from "void/seed";
import { buildSeedPayload } from "./seed-data";

export default defineSeed<typeof import("./schema")>(async ({ db, schema }) => {
  const payload = buildSeedPayload("demo");

  if (payload.patternRows.length > 0) {
    await db
      .insert(schema.patterns)
      .values(payload.patternRows)
      .onConflictDoNothing();
  }

  if (payload.masteryRows.length > 0) {
    await db
      .insert(schema.mastery)
      .values(payload.masteryRows)
      .onConflictDoNothing();
  }

  if (payload.sessionRows.length > 0) {
    await db
      .insert(schema.sessions)
      .values(payload.sessionRows)
      .onConflictDoNothing();
  }
});
