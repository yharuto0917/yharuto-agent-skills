import { defineHandler } from "void";
import {
  importSessionBundle,
  listSessionSummaries,
} from "../../../db/repository";
import { SessionBundleSchema } from "../../../shared/types";

export const GET = defineHandler(async () => {
  const sessions = await listSessionSummaries();
  return { sessions };
});

export const POST = defineHandler.withValidator({
  body: SessionBundleSchema,
})(async (c, { body }) => {
  const session = await importSessionBundle(body);
  return c.json({ session }, 201);
});
