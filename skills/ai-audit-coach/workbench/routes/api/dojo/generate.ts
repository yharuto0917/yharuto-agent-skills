import { defineHandler } from "void";
import { generateDojoSession } from "../../../db/repository";
import { DojoGenerateSchema } from "../../../shared/types";

export const POST = defineHandler.withValidator({
  body: DojoGenerateSchema,
})(async (c, { body }) => {
  const session = await generateDojoSession(body.patternId);
  return c.json({ session }, 201);
});
