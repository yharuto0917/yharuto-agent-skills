import { sql } from "void/db";
import { defineSeed } from "void/seed";
import { buildSeedPayload } from "./seed-data";

function chunkRows<T>(rows: readonly T[], chunkSize: number): T[][] {
  const chunks: T[][] = [];
  for (let idx = 0; idx < rows.length; idx += chunkSize) {
    chunks.push(rows.slice(idx, idx + chunkSize));
  }
  return chunks;
}

export default defineSeed<typeof import("./schema")>(async ({ db, schema }) => {
  const payload = buildSeedPayload("demo");

  for (const batch of chunkRows(payload.patternRows, 15)) {
    await db
      .insert(schema.patterns)
      .values(batch)
      .onConflictDoUpdate({
        target: schema.patterns.id,
        set: {
          level: sql`excluded.level`,
          lens: sql`excluded.lens`,
          title: sql`excluded.title`,
          payloadJson: sql`excluded.payload_json`,
        },
      });
  }

  for (const batch of chunkRows(payload.masteryRows, 8)) {
    await db
      .insert(schema.mastery)
      .values(batch)
      .onConflictDoNothing({ target: schema.mastery.patternId });
  }

  for (const row of payload.sessionRows) {
    await db.insert(schema.sessions).values(row).onConflictDoNothing();
  }
});
