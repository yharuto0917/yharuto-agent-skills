import { defineHandler, defineHead, type InferProps } from "void";
import {
  exportRulesFromDb,
  getMasteryDashboard,
  listPatternsWithMastery,
} from "../db/repository";

export type Props = InferProps<typeof loader>;

export const loader = defineHandler(async () => {
  const [dashboard, patterns, ruleExport] = await Promise.all([
    getMasteryDashboard(),
    listPatternsWithMastery(),
    exportRulesFromDb(),
  ]);

  return {
    dashboard,
    patterns,
    ruleExport,
  };
});

export const head = defineHead<Props>(() => ({
  title: "習熟度・ルール還元 | AI Audit Workbench",
  link: [{ rel: "icon", type: "image/svg+xml", href: "/favicon.svg" }],
}));
