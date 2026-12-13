import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type JSX,
} from "react";
import type {
  PatternLevel,
  PatternWithMastery,
  PublicSessionDetail,
  SubmitAuditResponse,
} from "../../shared/types";
import { SubmitAuditResponseSchema } from "../../shared/types";
import { IconAlert, IconCheck, IconCopy, IconLock } from "./Icons";
import {
  LEVEL_LABELS,
  SHORT_LEVEL_LABELS,
  STAGE_LABELS,
  formatIsoDateJa,
  getStageBadgeClass,
  matchesPatternQuery,
  parseApiError,
  useCopyFeedback,
} from "./types";

export interface DojoLockPanelProps {
  readonly session: PublicSessionDetail;
  readonly patternsMap: ReadonlyMap<string, PatternWithMastery>;
  readonly selectedFile: string;
  readonly selectedLine: number | null;
  readonly selectedPatternId?: string;
  readonly onSelectPatternId?: (patternId: string) => void;
  readonly onInspectPattern?: (patternId: string) => void;
  readonly onSelectFile: (file: string) => void;
  readonly onSelectLine: (line: number | null) => void;
  readonly onSubmitted: (data: SubmitAuditResponse) => void;
}

export function DojoLockPanel({
  session,
  patternsMap,
  selectedFile,
  selectedLine,
  selectedPatternId: controlledPatternId,
  onSelectPatternId,
  onInspectPattern,
  onSelectFile,
  onSelectLine,
  onSubmitted,
}: DojoLockPanelProps): JSX.Element {
  const [internalPatternId, setInternalPatternId] = useState<string>(
    session.latestAttempt?.selectedPatternId ??
      session.eligibleDojoPatternIds[0] ??
      "NONE",
  );
  const [lensLevelFilter, setLensLevelFilter] = useState<"all" | PatternLevel>(
    "all",
  );
  const [patternSearch, setPatternSearch] = useState<string>("");
  const [fixPrompt, setFixPrompt] = useState<string>(
    session.latestAttempt?.fixPrompt ?? "",
  );
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [lastSubmitResult, setLastSubmitResult] =
    useState<SubmitAuditResponse | null>(null);

  const selectedPatternId = controlledPatternId ?? internalPatternId;
  const handleChangePatternId = (nextId: string): void => {
    setInternalPatternId(nextId);
    onSelectPatternId?.(nextId);
  };

  const { copiedKey, copyError, copyText } = useCopyFeedback();
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setInternalPatternId(
      session.latestAttempt?.selectedPatternId ??
        session.eligibleDojoPatternIds[0] ??
        "NONE",
    );
    setLensLevelFilter("all");
    setPatternSearch("");
    setFixPrompt(session.latestAttempt?.fixPrompt ?? "");
    setErrorMsg(null);
    setLastSubmitResult(null);
  }, [session.id, session.eligibleDojoPatternIds, session.latestAttempt]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const isCompleted = session.status === "completed";

  const filteredEligibleIds = useMemo(() => {
    return session.eligibleDojoPatternIds.filter((pid) => {
      const card = patternsMap.get(pid);
      if (!card) {
        return (
          lensLevelFilter === "all" &&
          pid.toLowerCase().includes(patternSearch.trim().toLowerCase())
        );
      }
      if (lensLevelFilter !== "all" && card.level !== lensLevelFilter) {
        return false;
      }
      return matchesPatternQuery(card, patternSearch);
    });
  }, [
    session.eligibleDojoPatternIds,
    patternsMap,
    lensLevelFilter,
    patternSearch,
  ]);

  const groupedEligibleByLevel = useMemo(() => {
    const groups: Record<PatternLevel, string[]> = {
      1: [],
      2: [],
      3: [],
      4: [],
    };
    for (const pid of filteredEligibleIds) {
      const lvl = patternsMap.get(pid)?.level ?? 1;
      groups[lvl].push(pid);
    }
    return groups;
  }, [filteredEligibleIds, patternsMap]);

  const isSelectedFilteredOut =
    selectedPatternId !== "NONE" &&
    selectedPatternId.length > 0 &&
    !filteredEligibleIds.includes(selectedPatternId);

  const handleLockAndSubmit = async (
    event: FormEvent<HTMLFormElement>,
  ): Promise<void> => {
    event.preventDefault();
    if (isCompleted) {
      return;
    }

    if (!selectedPatternId) {
      setErrorMsg("予測するパターン（または欠陥なし）を選択してください。");
      return;
    }

    if (selectedPatternId !== "NONE") {
      if (!selectedFile) {
        setErrorMsg("問題箇所のファイルを選択してください。");
        return;
      }
      if (selectedLine === null) {
        setErrorMsg("Diff の行をクリックするか、予測行番号を入力してください。");
        return;
      }
    }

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
            selectedPatternId,
            selectedFile: selectedFile || undefined,
            selectedLine: selectedLine ?? undefined,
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
        setErrorMsg("Dojo 採点レスポンスの形式が不正です。");
        return;
      }

      setLastSubmitResult(parsed.data);
      onSubmitted(parsed.data);
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setErrorMsg(
        err instanceof Error
          ? `Dojo 判定送信に失敗しました: ${err.message}`
          : "Dojo 判定送信中に通信エラーが発生しました。",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const activeFeedback =
    lastSubmitResult?.feedback ?? session.latestAttempt?.feedback ?? null;
  const activeIsCorrect =
    lastSubmitResult?.isCorrect ??
    (session.latestAttempt !== null
      ? session.latestAttempt.isCorrect === 1
      : null);

  return (
    <div className="wb-action-panel">
      <div className="wb-row-between">
        <span className="wb-row-wrap">
          <IconLock />
          <h3 className="wb-pane-title">
            Dojo Prediction-First Lock（ヒントなし実戦判定）
          </h3>
        </span>
        <span className="wb-badge wb-badge-dojo">鉄則: ヒント不可</span>
      </div>

      {session.eligibleDojoPatternIds.length === 0 && (
        <div className="wb-banner wb-banner-warn" role="status">
          <span>
            現在 Guided を2回以上クリアしたパターンがありません。先に Learn / Guided
            で習得すると出題候補が解禁されます。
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

      <form className="wb-stack-md" onSubmit={(e) => void handleLockAndSubmit(e)}>
        <div className="wb-field-row">
          <div className="wb-field-group">
            <label htmlFor={`dojo-file-${session.id}`} className="wb-label">
              1. 疑わしいファイル
            </label>
            <select
              id={`dojo-file-${session.id}`}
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
            <label htmlFor={`dojo-line-${session.id}`} className="wb-label">
              2. 問題行番号 (Diff クリックで自動入力)
            </label>
            <input
              id={`dojo-line-${session.id}`}
              type="number"
              min={0}
              className="wb-input wb-input-mono"
              value={selectedLine === null ? "" : String(selectedLine)}
              disabled={isCompleted || selectedPatternId === "NONE"}
              placeholder={selectedPatternId === "NONE" ? "不要" : "例: 25"}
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
          <div className="wb-row-between">
            <label htmlFor={`dojo-pattern-${session.id}`} className="wb-label">
              3. 予測する欠陥パターン（解禁済み {session.eligibleDojoPatternIds.length}件）
            </label>
            {onInspectPattern !== undefined && selectedPatternId.length > 0 && (
              <button
                type="button"
                className="wb-btn wb-btn-sm"
                onClick={() => onInspectPattern(selectedPatternId)}
              >
                左ペインで参照カードを開く
              </button>
            )}
          </div>

          {session.eligibleDojoPatternIds.length > 0 && (
            <div className="wb-picker-row">
              <div
                className="wb-pill-group"
                role="group"
                aria-label="予測パターン観点フィルタ"
              >
                <button
                  type="button"
                  className="wb-pill-btn"
                  aria-pressed={lensLevelFilter === "all"}
                  disabled={isCompleted}
                  onClick={() => setLensLevelFilter("all")}
                >
                  すべて
                </button>
                {([1, 2, 3, 4] as const).map((lvl) => (
                  <button
                    key={lvl}
                    type="button"
                    className="wb-pill-btn"
                    aria-pressed={lensLevelFilter === lvl}
                    disabled={isCompleted}
                    onClick={() => setLensLevelFilter(lvl)}
                  >
                    {SHORT_LEVEL_LABELS[lvl]}
                  </button>
                ))}
              </div>

              <input
                type="search"
                className="wb-input wb-picker-search"
                value={patternSearch}
                disabled={isCompleted}
                placeholder="ID・タイトル・トークンで絞り込み..."
                aria-label="予測パターン絞り込み"
                onChange={(e) => setPatternSearch(e.target.value)}
              />

              <span className="wb-badge wb-badge-mono">
                {filteredEligibleIds.length} / {session.eligibleDojoPatternIds.length}件
              </span>
            </div>
          )}

          <select
            id={`dojo-pattern-${session.id}`}
            className="wb-select"
            value={selectedPatternId}
            disabled={isCompleted}
            onChange={(e) => handleChangePatternId(e.target.value)}
          >
            {isSelectedFilteredOut && (
              <optgroup label="現在の選択（絞り込み条件外）">
                <option value={selectedPatternId}>
                  {selectedPatternId}:{" "}
                  {patternsMap.get(selectedPatternId)?.title ?? selectedPatternId}
                </option>
              </optgroup>
            )}
            {([1, 2, 3, 4] as const).map((lvl) => {
              const ids = groupedEligibleByLevel[lvl];
              if (ids.length === 0) {
                return null;
              }
              return (
                <optgroup key={lvl} label={LEVEL_LABELS[lvl]}>
                  {ids.map((pid) => {
                    const card = patternsMap.get(pid);
                    return (
                      <option key={pid} value={pid}>
                        {pid}: {card ? card.title : pid}
                      </option>
                    );
                  })}
                </optgroup>
              );
            })}
            <option value="NONE">NONE: 欠陥なし（Clean Diff）</option>
          </select>
        </div>

        <div className="wb-field-group">
          <label htmlFor={`dojo-prompt-${session.id}`} className="wb-label">
            4. 具体的な修正指示（AI エージェントへ渡すレビューコメント）
          </label>
          <textarea
            id={`dojo-prompt-${session.id}`}
            className="wb-textarea"
            value={fixPrompt}
            disabled={isCompleted}
            placeholder="例: 該当行の問題点・適用する原則名・期待する修正方針を具体的に記述してください。"
            onChange={(e) => setFixPrompt(e.target.value)}
          />
        </div>

        <div className="wb-row-between">
          <span className="wb-muted">
            {isCompleted
              ? "この Dojo セッションは判定完了済みです。再挑戦する場合は新しい Sabotage Dojo を生成してください。"
              : "ロックして判定すると、間隔反復スケジュール（1→3→7→14→30日）が更新されます。"}
          </span>
          <button
            type="submit"
            className="wb-btn wb-btn-dojo"
            disabled={submitting || isCompleted}
          >
            <IconLock />
            <span>
              {submitting
                ? "判定中..."
                : isCompleted
                  ? "判定完了済み"
                  : "予測をロックして判定する"}
            </span>
          </button>
        </div>
      </form>

      {activeFeedback !== null && activeIsCorrect !== null && (
        <div
          className={
            activeIsCorrect
              ? "wb-banner wb-banner-good"
              : "wb-banner wb-banner-error"
          }
          role="status"
        >
          <div className="wb-stack-sm" style={{ width: "100%" }}>
            <div className="wb-row-between">
              <strong className="wb-row-wrap">
                {activeIsCorrect ? <IconCheck /> : <IconAlert />}
                <span>
                  {activeIsCorrect ? "Hit (Dojo クリア)" : "Miss (再復習)"}:{" "}
                  {activeFeedback.summary}
                </span>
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
                    {m.patternId}: {STAGE_LABELS[m.stage]} · 次回間隔{" "}
                    {m.intervalDays}日 ({formatIsoDateJa(m.nextReviewAt)})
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
                        `dojo-fix-${session.id}`,
                        session.fixPreview?.promptTemplate ?? "",
                      )
                    }
                  >
                    {copiedKey === `dojo-fix-${session.id}` ? (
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
