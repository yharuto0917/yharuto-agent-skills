import { useEffect, useRef, useState, type JSX } from "react";
import type {
  MasteryRecord,
  PublicSessionDetail,
  SubmitAuditResponse,
} from "../../shared/types";
import { SubmitAuditResponseSchema } from "../../shared/types";
import { IconCheck, IconCopy } from "./Icons";
import {
  PHASE_LABELS,
  STAGE_LABELS,
  getStageBadgeClass,
  parseApiError,
  useCopyFeedback,
} from "./types";

export interface LearnActionPanelProps {
  readonly session: PublicSessionDetail;
  readonly onSubmitted: (response: SubmitAuditResponse) => void;
}

export function LearnActionPanel({
  session,
  onSubmitted,
}: LearnActionPanelProps): JSX.Element {
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [completedMastery, setCompletedMastery] = useState<
    readonly MasteryRecord[]
  >([]);
  const { copiedKey, copyError, copyText } = useCopyFeedback();
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setErrorMsg(null);
    setCompletedMastery([]);
    return () => {
      abortRef.current?.abort();
    };
  }, [session.id]);

  const handleCompleteLearn = async (): Promise<void> => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setSubmitting(true);
    setErrorMsg(null);

    try {
      const response = await fetch(
        `/api/sessions/${encodeURIComponent(session.id)}/submit`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            fixPrompt: session.fixPreview?.promptTemplate ?? "",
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
      const result = SubmitAuditResponseSchema.safeParse(raw);
      if (!result.success) {
        setErrorMsg("サーバー応答の形式が想定と一致しませんでした。");
        return;
      }

      setCompletedMastery(result.data.updatedMastery);
      onSubmitted(result.data);
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setErrorMsg(
        err instanceof Error
          ? `完了処理中に通信エラーが発生しました: ${err.message}`
          : "完了処理中に通信エラーが発生しました。",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="wb-action-panel">
      <div className="wb-row-between">
        <h3 className="wb-pane-title">
          シニアエンジニアの思考トレース (Open → Signal → Diagnosis → Fix)
        </h3>
        {session.status === "completed" && (
          <span className="wb-badge wb-badge-good">
            <IconCheck />
            Learn 完了済み
          </span>
        )}
      </div>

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

      <ol className="wb-trace-list">
        {session.learnAnnotations.map((ann, idx) => (
          <li
            key={`${ann.file}-${String(ann.line)}-${String(idx)}`}
            className="wb-trace-item"
          >
            <div className="wb-trace-head">
              <span className="wb-trace-title">
                {idx + 1}. {ann.title}
              </span>
              <span className="wb-row-wrap">
                <span className="wb-badge wb-badge-learn">
                  {PHASE_LABELS[ann.phase]}
                </span>
                <span className="wb-badge wb-badge-mono">
                  {ann.file}:{ann.line}
                </span>
              </span>
            </div>
            <p className="wb-trace-note">{ann.body}</p>
          </li>
        ))}
      </ol>

      {session.fixPreview !== null && (
        <>
          <div className="wb-stack-sm">
            <div className="wb-row-between">
              <span className="wb-label">AI リファクタリング指示プロンプト</span>
              <button
                type="button"
                className="wb-btn wb-btn-sm"
                onClick={() =>
                  void copyText(
                    `learn-prompt-${session.id}`,
                    session.fixPreview?.promptTemplate ?? "",
                  )
                }
              >
                {copiedKey === `learn-prompt-${session.id}` ? (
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

          <div className="wb-stack-sm">
            <span className="wb-label">改善後コード (After Preview)</span>
            <div className="wb-code-panel wb-code-panel-good">
              <div className="wb-code-panel-head">
                <span>原則に沿った修正後実装</span>
                <span>Good</span>
              </div>
              <pre className="wb-code-lines" style={{ padding: "10px 12px" }}>
                <code>{session.fixPreview.afterCode}</code>
              </pre>
            </div>
          </div>
        </>
      )}

      {session.latestAttempt !== null && (
        <div className="wb-banner wb-banner-good">
          <div className="wb-stack-sm">
            <strong>{session.latestAttempt.feedback.summary}</strong>
            {completedMastery.length > 0 && (
              <div className="wb-row-wrap">
                {completedMastery.map((m) => (
                  <span
                    key={m.patternId}
                    className={getStageBadgeClass(m.stage)}
                  >
                    {m.patternId}: {STAGE_LABELS[m.stage]}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      <div className="wb-row-between">
        <span className="wb-muted">
          思考トレースと修正方針を確認したら完了を記録し、Guided モードへ進みましょう。
        </span>
        <button
          type="button"
          className="wb-btn wb-btn-learn"
          disabled={submitting}
          onClick={() => void handleCompleteLearn()}
        >
          <IconCheck />
          <span>
            {submitting
              ? "記録中..."
              : session.status === "completed"
                ? "もう一度 Learn 完了を記録"
                : "お手本を確認して Learn 完了"}
          </span>
        </button>
      </div>
    </div>
  );
}
