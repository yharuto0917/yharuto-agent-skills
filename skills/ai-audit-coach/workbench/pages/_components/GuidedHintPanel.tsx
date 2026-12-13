import { useEffect, useRef, useState, type FormEvent, type JSX } from "react";
import type {
  GuidedHint,
  PatternWithMastery,
  PublicSessionDetail,
  SubmitAuditResponse,
  UnlockHintResponse,
} from "../../shared/types";
import {
  SubmitAuditResponseSchema,
  UnlockHintResponseSchema,
} from "../../shared/types";
import { IconAlert, IconCheck, IconClock, IconCopy } from "./Icons";
import {
  STAGE_LABELS,
  getStageBadgeClass,
  parseApiError,
  useCopyFeedback,
} from "./types";

export interface GuidedHintPanelProps {
  readonly session: PublicSessionDetail;
  readonly patternsMap: ReadonlyMap<string, PatternWithMastery>;
  readonly selectedFile: string;
  readonly selectedLine: number | null;
  readonly onSelectFile: (file: string) => void;
  readonly onSelectLine: (line: number | null) => void;
  readonly onHintsUnlocked: (data: UnlockHintResponse) => void;
  readonly onSubmitted: (data: SubmitAuditResponse) => void;
}

const HINT_BUTTON_LABELS: Readonly<Record<number, string>> = {
  1: "ヒント1（データフロー・境界）",
  2: "ヒント2（対象関数・観点）",
  3: "ヒント3（問題行・原則・修正方針）",
};

function formatClock(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function GuidedHintPanel({
  session,
  patternsMap,
  selectedFile,
  selectedLine,
  onSelectFile,
  onSelectLine,
  onHintsUnlocked,
  onSubmitted,
}: GuidedHintPanelProps): JSX.Element {
  const [secondsLeft, setSecondsLeft] = useState(60);
  const [timerRunning, setTimerRunning] = useState(session.status !== "completed");
  const [unlockingHint, setUnlockingHint] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [selectedPatternId, setSelectedPatternId] = useState<string>(
    session.latestAttempt?.selectedPatternId ??
      session.candidatePatternIds[0] ??
      "",
  );
  const [fixPrompt, setFixPrompt] = useState<string>(
    session.latestAttempt?.fixPrompt ?? "",
  );
  const [lastSubmitResult, setLastSubmitResult] =
    useState<SubmitAuditResponse | null>(null);

  const { copiedKey, copyError, copyText } = useCopyFeedback();
  const hintAbortRef = useRef<AbortController | null>(null);
  const submitAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setSecondsLeft(60);
    setTimerRunning(session.status !== "completed");
    setErrorMsg(null);
    setLastSubmitResult(null);
    setSelectedPatternId(
      session.latestAttempt?.selectedPatternId ??
        session.candidatePatternIds[0] ??
        "",
    );
    setFixPrompt(session.latestAttempt?.fixPrompt ?? "");
  }, [session.id, session.status, session.candidatePatternIds, session.latestAttempt]);

  useEffect(() => {
    return () => {
      hintAbortRef.current?.abort();
      submitAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!timerRunning || secondsLeft <= 0) {
      return;
    }
    const id = window.setInterval(() => {
      setSecondsLeft((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => {
      window.clearInterval(id);
    };
  }, [timerRunning, secondsLeft]);

  const handleUnlockHint = async (): Promise<void> => {
    hintAbortRef.current?.abort();
    const controller = new AbortController();
    hintAbortRef.current = controller;

    setUnlockingHint(true);
    setErrorMsg(null);

    try {
      const response = await fetch(
        `/api/sessions/${encodeURIComponent(session.id)}/hint`,
        {
          method: "POST",
          signal: controller.signal,
        },
      );

      if (!response.ok) {
        const parsed = await parseApiError(response);
        setErrorMsg(`${parsed.message} (${parsed.code})`);
        return;
      }

      const raw = (await response.json()) as unknown;
      const parsed = UnlockHintResponseSchema.safeParse(raw);
      if (!parsed.success) {
        setErrorMsg("ヒント取得レスポンスの形式が不正です。");
        return;
      }
      onHintsUnlocked(parsed.data);
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setErrorMsg(
        err instanceof Error
          ? `ヒント取得に失敗しました: ${err.message}`
          : "ヒント取得中に通信エラーが発生しました。",
      );
    } finally {
      setUnlockingHint(false);
    }
  };

  const isCompleted = session.status === "completed";

  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (isCompleted) {
      return;
    }
    if (!selectedPatternId) {
      setErrorMsg("候補パターンを1つ選択してください。");
      return;
    }
    if (!selectedFile) {
      setErrorMsg("問題箇所のファイルを選択してください。");
      return;
    }
    if (selectedLine === null) {
      setErrorMsg("Diff の行をクリックするか、問題行番号を入力してください。");
      return;
    }

    submitAbortRef.current?.abort();
    const controller = new AbortController();
    submitAbortRef.current = controller;

    setSubmitting(true);
    setErrorMsg(null);

    try {
      const response = await fetch(
        `/api/sessions/${encodeURIComponent(session.id)}/submit`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            selectedPatternId,
            selectedFile,
            selectedLine,
            fixPrompt: fixPrompt.trim(),
          }),
          signal: controller.signal,
        },
      );

      if (!response.ok) {
        const parsed = await parseApiError(response);
        setErrorMsg(`${parsed.message} (${parsed.code})`);
        return;
      }

      const raw = (await response.json()) as unknown;
      const parsed = SubmitAuditResponseSchema.safeParse(raw);
      if (!parsed.success) {
        setErrorMsg("採点レスポンスの形式が不正です。");
        return;
      }
      setTimerRunning(false);
      setLastSubmitResult(parsed.data);
      onSubmitted(parsed.data);
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setErrorMsg(
        err instanceof Error
          ? `提出処理に失敗しました: ${err.message}`
          : "提出処理中に通信エラーが発生しました。",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const nextHintLevel = session.unlockedHintLevel + 1;
  const canUnlockMore =
    session.unlockedHintLevel < session.totalHintLevels &&
    session.status !== "completed";

  const activeFeedback =
    lastSubmitResult?.feedback ?? session.latestAttempt?.feedback ?? null;
  const activeIsCorrect =
    lastSubmitResult?.isCorrect ??
    (session.latestAttempt !== null
      ? session.latestAttempt.isCorrect === 1
      : null);

  return (
    <div className="wb-action-panel">
      <div className="wb-timer-bar">
        <div className="wb-timer-readout">
          <IconClock />
          <span className="wb-label">1分ルール タイマー</span>
          <span className="wb-timer-clock" aria-live="polite">
            {formatClock(secondsLeft)}
          </span>
        </div>

        <div className="wb-row-wrap">
          <button
            type="button"
            className="wb-btn wb-btn-sm"
            onClick={() => setTimerRunning((prev) => !prev)}
            disabled={secondsLeft === 0}
          >
            {timerRunning ? "一時停止" : "再開"}
          </button>
          <button
            type="button"
            className="wb-btn wb-btn-sm"
            onClick={() => {
              setSecondsLeft(60);
              setTimerRunning(true);
            }}
          >
            60秒リセット
          </button>
        </div>
      </div>

      {secondsLeft === 0 && session.status !== "completed" && (
        <div className="wb-banner wb-banner-warn" role="status">
          <span>
            1分経過しました。手が止まっているなら、すぐヒント1を開いてプロの着眼点を吸収しましょう。
          </span>
        </div>
      )}

      {errorMsg !== null && (
        <div className="wb-banner wb-banner-error" role="alert">
          <span>{errorMsg}</span>
        </div>
      )}

      {copyError !== null && (
        <div className="wb-banner wb-banner-error" role="alert">
          <span>{copyError}</span>
        </div>
      )}

      <div className="wb-stack-sm">
        <div className="wb-row-between">
          <span className="wb-label">
            3段階ヒント（現在 {session.unlockedHintLevel} /{" "}
            {session.totalHintLevels} 解放）
          </span>
          <div className="wb-row-wrap">
            {([1, 2, 3] as const).map((level) => {
              const isUnlocked = session.unlockedHintLevel >= level;
              const isNext = nextHintLevel === level && canUnlockMore;
              return (
                <button
                  key={level}
                  type="button"
                  className={
                    isNext ? "wb-btn wb-btn-guided wb-btn-sm" : "wb-btn wb-btn-sm"
                  }
                  disabled={!isNext || unlockingHint}
                  onClick={() => void handleUnlockHint()}
                >
                  {isUnlocked ? (
                    <>
                      <IconCheck />
                      <span>{HINT_BUTTON_LABELS[level]}</span>
                    </>
                  ) : (
                    <span>{HINT_BUTTON_LABELS[level]}</span>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {session.guidedHints.length > 0 && (
          <div className="wb-stack-sm">
            {session.guidedHints.map((hint: GuidedHint) => (
              <div key={hint.level} className="wb-trace-item">
                <div className="wb-trace-head">
                  <span className="wb-trace-title">
                    ヒント {hint.level}: {hint.title}
                  </span>
                </div>
                <p className="wb-trace-note">{hint.body}</p>
              </div>
            ))}
          </div>
        )}
      </div>

      <form className="wb-stack-md" onSubmit={(e) => void handleSubmit(e)}>
        <div className="wb-field-group">
          <span className="wb-label">
            1. 該当するアンチパターンを選択（候補3つから絞り込み）
          </span>
          <div className="wb-radio-list">
            {session.candidatePatternIds.map((patternId) => {
              const card = patternsMap.get(patternId);
              const checked = selectedPatternId === patternId;
              return (
                <label
                  key={patternId}
                  className={`wb-radio-option ${checked ? "wb-radio-option-active" : ""}`}
                >
                  <input
                    type="radio"
                    name={`guided-pattern-${session.id}`}
                    value={patternId}
                    checked={checked}
                    disabled={isCompleted}
                    onChange={() => setSelectedPatternId(patternId)}
                  />
                  <div className="wb-stack-sm">
                    <span className="wb-trace-title">
                      <span className="wb-mono">{patternId}</span>{" "}
                      {card ? `(${card.title})` : ""}
                    </span>
                    {card && <span className="wb-muted">{card.summary}</span>}
                  </div>
                </label>
              );
            })}
          </div>
        </div>

        <div className="wb-field-row">
          <div className="wb-field-group">
            <label htmlFor={`guided-file-${session.id}`} className="wb-label">
              2. 問題ファイル
            </label>
            <select
              id={`guided-file-${session.id}`}
              className="wb-select wb-input-mono"
              value={selectedFile}
              disabled={isCompleted}
              onChange={(e) => onSelectFile(e.target.value)}
            >
              {session.files.map((f) => (
                <option key={f.path} value={f.path}>
                  {f.path} ({f.importance === "critical" ? "重要" : "補欠"})
                </option>
              ))}
            </select>
          </div>

          <div className="wb-field-group">
            <label htmlFor={`guided-line-${session.id}`} className="wb-label">
              3. 問題行番号 (Diff クリック可)
            </label>
            <input
              id={`guided-line-${session.id}`}
              type="number"
              min={0}
              className="wb-input wb-input-mono"
              value={selectedLine === null ? "" : String(selectedLine)}
              disabled={isCompleted}
              placeholder="例: 12"
              onChange={(e) => {
                const raw = e.target.value.trim();
                if (raw.length === 0) {
                  onSelectLine(null);
                  return;
                }
                const num = Number.parseInt(raw, 10);
                if (!Number.isNaN(num) && num >= 0) {
                  onSelectLine(num);
                }
              }}
            />
          </div>
        </div>

        <div className="wb-field-group">
          <label htmlFor={`guided-prompt-${session.id}`} className="wb-label">
            4. AI エージェントへの原則ベース修正指示
          </label>
          <textarea
            id={`guided-prompt-${session.id}`}
            className="wb-textarea"
            value={fixPrompt}
            disabled={isCompleted}
            placeholder="どの責務・境界違反をどう修正すべきか（例: 派生状態は useState/useEffect で二重管理せずレンダー中に直接導出してください）"
            onChange={(e) => setFixPrompt(e.target.value)}
          />
        </div>

        <div className="wb-row-between">
          <span className="wb-muted">
            {isCompleted
              ? "この Guided セッションは提出完了済みです。再提出はできません。"
              : "Guided を 2 回クリアすると該当パターンの Dojo（ヒントなし実践）が解禁されます。"}
          </span>
          <button
            type="submit"
            className="wb-btn wb-btn-guided"
            disabled={submitting || isCompleted}
          >
            {submitting
              ? "採点中..."
              : isCompleted
                ? "提出完了済み"
                : "回答を提出して検証する"}
          </button>
        </div>
      </form>

      {activeFeedback !== null && activeIsCorrect !== null && (
        <div
          className={
            activeIsCorrect
              ? "wb-banner wb-banner-good"
              : "wb-banner wb-banner-warn"
          }
          role="status"
        >
          <div className="wb-stack-sm" style={{ width: "100%" }}>
            <div className="wb-row-between">
              <strong className="wb-row-wrap">
                {activeIsCorrect ? <IconCheck /> : <IconAlert />}
                <span>{activeFeedback.summary}</span>
              </strong>
              <div className="wb-row-wrap">
                <span
                  className={
                    activeFeedback.patternMatched
                      ? "wb-badge wb-badge-good"
                      : "wb-badge wb-badge-dojo"
                  }
                >
                  パターン: {activeFeedback.patternMatched ? "一致" : "不一致"}
                </span>
                <span
                  className={
                    activeFeedback.fileMatched
                      ? "wb-badge wb-badge-good"
                      : "wb-badge wb-badge-dojo"
                  }
                >
                  ファイル: {activeFeedback.fileMatched ? "一致" : "不一致"}
                </span>
                <span
                  className={
                    activeFeedback.lineMatched
                      ? "wb-badge wb-badge-good"
                      : "wb-badge wb-badge-dojo"
                  }
                >
                  行範囲: {activeFeedback.lineMatched ? "一致" : "不一致"}
                </span>
              </div>
            </div>

            {lastSubmitResult !== null && (
              <div className="wb-row-wrap">
                {lastSubmitResult.updatedMastery.map((m) => (
                  <span
                    key={m.patternId}
                    className={getStageBadgeClass(m.stage)}
                  >
                    {m.patternId}: {STAGE_LABELS[m.stage]} (Guided{" "}
                    {m.guidedClears}回)
                  </span>
                ))}
              </div>
            )}

            {session.groundTruth !== null && (
              <div className="wb-stack-sm">
                {session.groundTruth.map((truth, idx) => (
                  <div
                    key={`${truth.patternId}-${String(idx)}`}
                    className="wb-trace-item"
                  >
                    <div className="wb-trace-head">
                      <span className="wb-trace-title">
                        Ground Truth: {truth.patternId}
                      </span>
                      <span className="wb-badge wb-badge-mono">
                        {truth.file}:{truth.startLine}-{truth.endLine}
                      </span>
                    </div>
                    <p className="wb-trace-note">{truth.explanation}</p>
                    <p className="wb-trace-note" style={{ marginTop: "4px" }}>
                      <strong>修正方針:</strong> {truth.fixSuggestion}
                    </p>
                  </div>
                ))}
              </div>
            )}

            {session.fixPreview !== null && (
              <div className="wb-stack-sm">
                <div className="wb-row-between">
                  <span className="wb-label">模範修正プロンプト</span>
                  <button
                    type="button"
                    className="wb-btn wb-btn-sm"
                    onClick={() =>
                      void copyText(
                        `guided-fix-${session.id}`,
                        session.fixPreview?.promptTemplate ?? "",
                      )
                    }
                  >
                    {copiedKey === `guided-fix-${session.id}` ? (
                      <>
                        <IconCheck />
                        <span>コピー済</span>
                      </>
                    ) : (
                      <>
                        <IconCopy />
                        <span>プロンプトをコピー</span>
                      </>
                    )}
                  </button>
                </div>
                <pre className="wb-pre-export">
                  <code>{session.fixPreview.promptTemplate}</code>
                </pre>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
