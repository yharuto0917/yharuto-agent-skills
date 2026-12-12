import { defineHandler } from "void";
import { getMasteryDashboard, resetMasteryData } from "../../db/repository";
import { ResetMasterySchema } from "../../shared/types";

export const GET = defineHandler(async () => {
  return getMasteryDashboard();
});

export const POST = defineHandler.withValidator({
  body: ResetMasterySchema,
})(async (_c, { body }) => {
  return resetMasteryData(body.mode);
});
