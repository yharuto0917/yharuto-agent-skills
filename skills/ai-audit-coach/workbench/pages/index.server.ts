import { defineHandler, defineHead, type InferProps } from "void";
import { DomainError } from "../db/domain";
import {
  getPublicSessionById,
  listPatternsWithMastery,
  listSessionSummaries,
} from "../db/repository";
import type { PublicSessionDetail } from "../shared/types";

export type Props = InferProps<typeof loader>;

export const loader = defineHandler(async (c) => {
  const requestedSessionId = c.req.query("session")?.trim();
  const [sessions, patterns] = await Promise.all([
    listSessionSummaries(),
    listPatternsWithMastery(),
  ]);

  let activeSession: PublicSessionDetail | null = null;
  let initialLoadError: string | null = null;

  if (requestedSessionId && requestedSessionId.length > 0) {
    try {
      activeSession = await getPublicSessionById(requestedSessionId);
    } catch (err: unknown) {
      if (err instanceof DomainError) {
        initialLoadError = `${err.message} (${err.code})`;
      } else {
        throw err;
      }
    }
  }

  if (activeSession === null && sessions.length > 0) {
    const defaultSummary =
      sessions.find((s) => s.status === "active" && s.mode === "learn") ??
      sessions.find((s) => s.status === "active") ??
      sessions[0];
    if (defaultSummary) {
      activeSession = await getPublicSessionById(defaultSummary.id);
    }
  }

  return {
    sessions,
    activeSession,
    patterns,
    initialLoadError,
  };
});

export const head = defineHead<Props>((_c, props) => ({
  title: props.activeSession
    ? `${props.activeSession.featureTitle} | AI Audit Workbench`
    : "学習ワークベンチ | AI Audit Workbench",
  link: [{ rel: "icon", type: "image/svg+xml", href: "/favicon.svg" }],
}));
