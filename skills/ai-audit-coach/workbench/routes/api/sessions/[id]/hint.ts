import { defineHandler } from "void";
import { z } from "zod";
import { unlockNextGuidedHint } from "../../../../db/repository";

const SessionIdParamsSchema = z.object({
  id: z.string().min(1),
});

export const POST = defineHandler.withValidator({
  params: SessionIdParamsSchema,
})(async (_c, { params }) => {
  return unlockNextGuidedHint(params.id);
});
