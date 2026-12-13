import { defineHandler } from "void";
import { z } from "zod";
import { submitSessionAudit } from "../../../../db/repository";
import { SubmitAuditSchema } from "../../../../shared/types";

const SessionIdParamsSchema = z.object({
  id: z.string().min(1),
});

export const POST = defineHandler.withValidator({
  params: SessionIdParamsSchema,
  body: SubmitAuditSchema,
})(async (_c, { params, body }) => {
  return submitSessionAudit(params.id, body);
});
