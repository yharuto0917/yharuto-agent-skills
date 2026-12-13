import { defineHandler, defineHead, type InferProps } from "void";
import { getMasteryPageBundle } from "../db/repository";

export type Props = InferProps<typeof loader>;

export const loader = defineHandler(async () => {
  return getMasteryPageBundle();
});

export const head = defineHead<Props>(() => ({
  title: "習熟度・ルール還元 | AI Audit Workbench",
  link: [{ rel: "icon", type: "image/svg+xml", href: "/favicon.svg" }],
}));
