import { defineHandler, defineHead, type InferProps } from "void";
import { listPatternsWithMastery } from "../db/repository";

export type Props = InferProps<typeof loader>;

export const loader = defineHandler(async (c) => {
  const initialPatternId = c.req.query("pattern")?.trim() ?? null;
  const patterns = await listPatternsWithMastery();
  return {
    patterns,
    initialPatternId,
  };
});

export const head = defineHead<Props>(() => ({
  title: "アンチパターン図鑑 (20) | AI Audit Workbench",
  link: [{ rel: "icon", type: "image/svg+xml", href: "/favicon.svg" }],
}));
