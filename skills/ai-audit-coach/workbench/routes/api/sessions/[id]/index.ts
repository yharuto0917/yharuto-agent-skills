import { defineHandler } from "void";
import { z } from "zod";
import { getPublicSessionById } from "../../../../db/repository";

const SessionIdParamsSchema = z.object({
  id: z.string().min(1),
});

export const GET = defineHandler.withValidator({
  params: SessionIdParamsSchema,
})(async (_c, { params }) => {
  const session = await getPublicSessionById(params.id);
  return { session };
});
