import { defineHandler } from "void";
import { listPatternsWithMastery } from "../../db/repository";

export const GET = defineHandler(async () => {
  const patterns = await listPatternsWithMastery();
  return { patterns };
});
