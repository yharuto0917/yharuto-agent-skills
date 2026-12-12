import { defineHandler } from "void";
import { exportRulesFromDb } from "../../../db/repository";

export const GET = defineHandler(async () => {
  return exportRulesFromDb();
});
