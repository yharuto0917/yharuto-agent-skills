import { useEffect, useMemo, useRef, useState, type JSX } from "react";
import { z } from "zod";
import type {
  PatternWithMastery,
  PublicSessionDetail,
  SessionMode,
  SessionSummary,
  SubmitAuditResponse,
  UnlockHintResponse,
} from "../shared/types";
import { PublicSessionDetailSchema } from "../shared/types";
import { DiffWorkbench } from "./_components/DiffWorkbench";
import { DojoLockPanel } from "./_components/DojoLockPanel";
import { GuidedHintPanel } from "./_components/GuidedHintPanel";
import { IconAlert, IconCheck } from "./_components/Icons";
import { LearnActionPanel } from "./_components/LearnActionPanel";
import { PatternCardView } from "./_components/PatternCardView";
import {
  MODE_LABELS,
  getModeBadgeClass,
  parseApiError,
} from "./_components/types";
import type { Props } from "./index.server";

const SessionResponseSchema = z.object({
  session: PublicSessionDetailSchema,
});

function pickDefaultFile(session: PublicSessionDetail | null): string {
  if (!session || session.files.length === 0) {
    return "";
  }
  const critical = session.files.find((f) => f.importance === "critical");
  return critical?.path ?? session.files[0]?.path ?? "";
}

function pickInitialLeftTab(session: PublicSessionDetail | null): string {
  if (!session) {
    return "";
  }
  if (session.mode === "learn") {
    return session.primaryPatternIds[0] ?? "";
  }
  if (session.mode === "guided") {
    if (session.groundTruth !== null) {
      return (
        session.groundTruth[0]?.patternId ??
        session.candidatePatternIds[0] ??
        ""
      );
    }
    return session.candidatePatternIds[0] ?? "";
  }
  if (session.groundTruth !== null) {
    return session.groundTruth[0]?.patternId ?? "NONE";
  }
  return session.eligibleDojoPatternIds[0] ?? "NONE";
}

function getDeterministicBadgeClass(status: "passed" | "failed" | "warning"): string {
  switch (status) {
    case "passed":
      return "wb-badge wb-badge-good";
    case "warning":
      return "wb-badge wb-badge-guided";
    case "failed":
      return "wb-badge wb-badge-dojo";
  }
}

export default function WorkbenchPage(props: Props): JSX.Element {
  const [sessions, setSessions] = useState<readonly SessionSummary[]>(
    props.sessions,
  );
  const [activeSession, setActiveSession] =
    useState<PublicSessionDetail | null>(props.activeSession);
  const [patterns, setPatterns] = useState<readonly PatternWithMastery[]>(
    props.patterns,
  );
  const [activeFilePath, setActiveFilePath] = useState<string>(
    pickDefaultFile(props.activeSession),
  );
  const [selectedLine, setSelectedLine] = useState<number | null>(null);
  const [leftTabId, setLeftTabId] = useState<string>(
    pickInitialLeftTab(props.activeSession),
  );
  const [loadingSessionId, setLoadingSessionId] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(
    props.initialLoadError,
  );

  const sessionAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setSessions(props.sessions);
    setActiveSession(props.activeSession);
    setPatterns(props.patterns);
    setActiveFilePath(pickDefaultFile(props.activeSession));
    setSelectedLine(null);
    setLeftTabId(pickInitialLeftTab(props.activeSession));
    setErrorBanner(props.initialLoadError);
  }, [props.sessions, props.activeSession, props.patterns, props.initialLoadError]);

  useEffect(() => {
    return () => {
      sessionAbortRef.current?.abort();
    };
  }, []);

  const patternsMap = useMemo(
    () => new Map(patterns.map((p) => [p.id, p])),
    [patterns],
  );

  const sessionsByMode = useMemo(() => {
    const groups: Record<SessionMode, SessionSummary[]> = {
      learn: [],
      guided: [],
      dojo: [],
    };
    for (const s of sessions) {
      groups[s.mode].push(s);
    }
    return groups;
  }, [sessions]);

  const handleSelectSession = async (sessionId: string): Promise<void> => {
    if (activeSession?.id === sessionId) {
      return;
    }

    sessionAbortRef.current?.abort();
    const controller = new AbortController();
    sessionAbortRef.current = controller;

    setLoadingSessionId(sessionId);
    setErrorBanner(null);

    try {
      const response = await fetch(
        `/api/sessions/${encodeURIComponent(sessionId)}`,
        { signal: controller.signal },
      );

      if (!response.ok) {
        const parsed = await parseApiError(response);
        setErrorBanner(`${parsed.message} (${parsed.code})`);
        return;
      }

      const raw = (await response.json()) as unknown;
      const verified = SessionResponseSchema.safeParse(raw);
      if (!verified.success) {
        setErrorBanner("セッション詳細データの形式が不正です。");
        return;
      }

      const loaded = verified.data.session;
      setActiveSession(loaded);
      setActiveFilePath(pickDefaultFile(loaded));
      setSelectedLine(null);
      setLeftTabId(pickInitialLeftTab(loaded));

      if (typeof window !== "undefined") {
        const url = new URL(window.location.href);
        url.searchParams.set("session", loaded.id);
        window.history.replaceState(null, "", url.toString());
      }
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setErrorBanner(
        err instanceof Error
          ? `セッションの読み込みに失敗しました: ${err.message}`
          : "セッションの読み込み中に通信エラーが発生しました。",
      );
    } finally {
      setLoadingSessionId(null);
    }
  };

  const handleHintsUnlocked = (data: UnlockHintResponse): void => {
    setActiveSession((prev) => {
      if (!prev || prev.id !== data.sessionId) {
        return prev;
      }
      return {
        ...prev,
        unlockedHintLevel: data.unlockedHintLevel,
        guidedHints: data.hints,
      };
    });
    setSessions((prev) =>
      prev.map((s) =>
        s.id === data.sessionId
          ? { ...s, unlockedHintLevel: data.unlockedHintLevel }
          : s,
      ),
    );
  };

  const handleAuditSubmitted = (data: SubmitAuditResponse): void => {
    const updatedMap = new Map(
      data.updatedMastery.map((record) => [record.patternId, record]),
    );

    setPatterns((prev) =>
      prev.map((pattern) => {
        const nextRecord = updatedMap.get(pattern.id);
        return nextRecord ? { ...pattern, mastery: nextRecord } : pattern;
      }),
    );

    const revealedPatternIds = data.groundTruth.map((g) => g.patternId);

    setSessions((prev) =>
      prev.map((s) =>
        s.id === data.sessionId
          ? {
              ...s,
              status: "completed",
              primaryPatternIds: revealedPatternIds,
              completedAt: data.attempt.createdAt,
            }
          : s,
      ),
    );

    setActiveSession((prev) => {
      if (!prev || prev.id !== data.sessionId) {
        return prev;
      }
      return {
        ...prev,
        status: "completed",
        primaryPatternIds: revealedPatternIds,
        groundTruth: data.groundTruth,
        fixPreview: data.fixPreview,
        latestAttempt: data.attempt,
        completedAt: data.attempt.createdAt,
      };
    });

    if (revealedPatternIds[0]) {
      setLeftTabId(revealedPatternIds[0]);
    }
  };

  const handleSelectLineFromDiff = (
    filePath: string,
    lineNumber: number,
  ): void => {
    setActiveFilePath(filePath);
    setSelectedLine(lineNumber);
  };

  const leftPanePatternIds = useMemo(() => {
    if (!activeSession) {
      return [] as string[];
    }
    if (activeSession.mode === "learn") {
      return activeSession.primaryPatternIds;
    }
    if (activeSession.mode === "guided") {
      return activeSession.candidatePatternIds;
    }
    if (activeSession.groundTruth !== null) {
      const uniqueIds = new Set(
        activeSession.groundTruth.map((item) => item.patternId),
      );
      return [...uniqueIds];
    }
    return activeSession.eligibleDojoPatternIds;
  }, [activeSession]);

  const groundTruthPatternSet = useMemo(() => {
    if (!activeSession?.groundTruth) {
      return new Set<string>();
    }
    return new Set(activeSession.groundTruth.map((item) => item.patternId));
  }, [activeSession]);

  const selectedLeftPattern =
    leftTabId !== "NONE" ? patternsMap.get(leftTabId) ?? null : null;

  return (
    <div className="wb-stack-md">
      {errorBanner !== null && (
        <div className="wb-banner wb-banner-error" role="alert">
          <span className="wb-row-wrap">
            <IconAlert />
            <span>{errorBanner}</span>
          </span>
        </div>
      )}

      <section className="wb-session-strip" aria-label="学習セッション選択">
        <div className="wb-session-groups">
          {(["learn", "guided", "dojo"] as const).map((modeKey) => {
            const groupSessions = sessionsByMode[modeKey];
            return (
              <div key={modeKey} className="wb-session-group">
                <div className="wb-session-group-label">
                  <span>{MODE_LABELS[modeKey]}</span>
                  <span className="wb-badge wb-badge-mono">
                    {groupSessions.length}件
                  </span>
                </div>
                <div className="wb-session-list">
                  {groupSessions.map((item) => {
                    const isSelected = activeSession?.id === item.id;
                    const isBusy = loadingSessionId === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        className="wb-session-tab"
                        aria-pressed={isSelected}
                        disabled={isBusy}
                        onClick={() => void handleSelectSession(item.id)}
                      >
                        <span className="wb-session-tab-title">
                          {isBusy ? "読込中..." : item.featureTitle}
                        </span>
                        <span
                          className={
                            item.status === "completed"
                              ? "wb-badge wb-badge-good"
                              : getModeBadgeClass(item.mode)
                          }
                        >
                          {item.status === "completed" ? (
                            <>
                              <IconCheck size={12} />
                              <span>完了</span>
                            </>
                          ) : (
                            <span>未完了</span>
                          )}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>

        {activeSession !== null && (
          <div className="wb-session-meta-row">
            <div className="wb-session-headline">
              <div className="wb-row-wrap" style={{ marginBottom: "4px" }}>
                <span className={getModeBadgeClass(activeSession.mode)}>
                  {MODE_LABELS[activeSession.mode]}
                </span>
                <span className="wb-badge wb-badge-mono">
                  {activeSession.id}
                </span>
                {activeSession.status === "completed" && (
                  <span className="wb-badge wb-badge-good">
                    <IconCheck />
                    完了済み
                  </span>
                )}
              </div>
              <h1 className="wb-session-title">{activeSession.featureTitle}</h1>
              <p className="wb-session-summary">{activeSession.summary}</p>
            </div>

            <div className="wb-gate-pills" aria-label="決定論的チェックゲート">
              {activeSession.deterministicChecks.map((check) => (
                <div
                  key={`${check.tool}-${check.summary}`}
                  className="wb-gate-pill"
                  title={check.summary}
                >
                  <span>{check.tool}</span>
                  <span className={getDeterministicBadgeClass(check.status)}>
                    {check.status}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {activeSession === null ? (
        <div className="wb-banner wb-banner-warn">
          <span>
            表示可能なセッションがありません。右上の「JSON バンドル取込」または「習熟度・ルール還元」からセッションを追加してください。
          </span>
        </div>
      ) : (
        <div className="wb-workspace-grid">
          <section className="wb-pane" aria-label="原則パターンペイン">
            <div className="wb-pane-header">
              <h2 className="wb-pane-title">
                {activeSession.mode === "learn"
                  ? "学習ターゲット・パターンカード"
                  : activeSession.mode === "guided"
                    ? "候補パターン比較 (3仮説から特定)"
                    : activeSession.groundTruth !== null
                      ? "Dojo 解答パターンカード"
                      : "Dojo 参照カード（解禁済みパターン＋Clean）"}
              </h2>

              <div className="wb-tabs" role="tablist" aria-label="パターン切替">
                {leftPanePatternIds.map((pid) => {
                  const isTruth = groundTruthPatternSet.has(pid);
                  return (
                    <button
                      key={pid}
                      type="button"
                      role="tab"
                      aria-selected={leftTabId === pid}
                      className="wb-tab-btn"
                      onClick={() => setLeftTabId(pid)}
                    >
                      <span className="wb-mono">{pid}</span>
                      {isTruth && (
                        <span className="wb-badge wb-badge-good">正解</span>
                      )}
                    </button>
                  );
                })}
                {activeSession.mode === "dojo" &&
                  activeSession.groundTruth === null && (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={leftTabId === "NONE"}
                      className="wb-tab-btn"
                      onClick={() => setLeftTabId("NONE")}
                    >
                      欠陥なし (Clean Diff)
                    </button>
                  )}
              </div>
            </div>

            <div className="wb-pane-body">
              {leftTabId === "NONE" &&
              activeSession.mode === "dojo" &&
              activeSession.groundTruth === null ? (
                <div className="wb-stack-md">
                  <div className="wb-banner wb-banner-learn">
                    <span>
                      <strong>Clean Diff（欠陥なし）の検証基準:</strong>{" "}
                      すべての変更行が「信頼境界での入力検証」「単一責務」「エラー伝播」「現実データでの境界テスト」を満たし、AI スロップが含まれない場合に選択します。
                    </span>
                  </div>
                  <p className="wb-prose">
                    Dojo では正解パターンの事前ヒントは表示されません。まず右ペインの「変更ファイルトリアージ」と Diff を読み、自分の知識で仮説を立てて予測ロックしてください。
                  </p>
                </div>
              ) : selectedLeftPattern !== null ? (
                <PatternCardView
                  pattern={selectedLeftPattern}
                  isHighlightedMatch={groundTruthPatternSet.has(
                    selectedLeftPattern.id,
                  )}
                />
              ) : (
                <p className="wb-muted">
                  該当するパターンカードを読み込めませんでした。
                </p>
              )}
            </div>
          </section>

          <section className="wb-pane" aria-label="Diff 監査と解答ペイン">
            <div className="wb-pane-header">
              <h2 className="wb-pane-title">Diff 監査スタジオ</h2>
              <span className="wb-badge wb-badge-mono">
                重要ファイル{" "}
                {
                  activeSession.files.filter((f) => f.importance === "critical")
                    .length
                }{" "}
                / {activeSession.files.length}
              </span>
            </div>

            <DiffWorkbench
              session={activeSession}
              activeFilePath={activeFilePath}
              selectedLine={selectedLine}
              onSelectFile={(path) => setActiveFilePath(path)}
              onSelectLine={handleSelectLineFromDiff}
            />

            {activeSession.mode === "learn" && (
              <LearnActionPanel
                session={activeSession}
                onSubmitted={handleAuditSubmitted}
              />
            )}

            {activeSession.mode === "guided" && (
              <GuidedHintPanel
                session={activeSession}
                patternsMap={patternsMap}
                selectedFile={activeFilePath}
                selectedLine={selectedLine}
                onSelectFile={(path) => setActiveFilePath(path)}
                onSelectLine={(line) => setSelectedLine(line)}
                onHintsUnlocked={handleHintsUnlocked}
                onSubmitted={handleAuditSubmitted}
              />
            )}

            {activeSession.mode === "dojo" && (
              <DojoLockPanel
                session={activeSession}
                patternsMap={patternsMap}
                selectedFile={activeFilePath}
                selectedLine={selectedLine}
                onSelectFile={(path) => setActiveFilePath(path)}
                onSelectLine={(line) => setSelectedLine(line)}
                onSubmitted={handleAuditSubmitted}
              />
            )}
          </section>
        </div>
      )}
    </div>
  );
}
