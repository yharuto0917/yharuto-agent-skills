import { defineHandler } from "void";
import { ensureSeeded } from "../../db/bootstrap";

export const GET = defineHandler(async () => {
  await ensureSeeded();
  return {
    ok: true,
    service: "ai-audit-coach-workbench",
    timestamp: new Date().toISOString(),
  };
});
