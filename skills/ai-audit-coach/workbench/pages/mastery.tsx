import { Link, useRouter } from "@void/react";
import { useEffect, useMemo, useRef, useState, type JSX } from "react";
import { z } from "zod";
import {
  MasteryDashboardResponseSchema,
  PatternWithMasterySchema,
  PublicSessionDetailSchema,
  RuleExportPayloadSchema,
  type MasteryDashboardResponse,
  type PatternLens,
  type PatternWithMastery,
  type RuleExportPayload,
} from "../shared/types";
import { IconAlert, IconCheck, IconCopy, IconLock } from "./_components/Icons";
import {
  LENS_LABELS,
  STAGE_LABELS,
  formatIsoDateJa,
  getStageBadgeClass,
  parseApiError,
  useCopyFeedback,
} from "./_components/types";
import type { Props } from "./mastery.server";

const DojoGenerateResponseSchema = z.object({
  session: PublicSessionDetailSchema,
});

const PatternsListResponseSchema = z.object({
  patterns: z.array(PatternWithMasterySchema),
});

const LENS_ORDER: readonly PatternLens[] = [
  "slop",
  "architecture",
  "security",
  "testing",
];

function stageCompletionScore(stage: PatternWithMastery["mastery"]["stage"]): number {
  switch (stage) {
    case "unseen":
      return 0;
    case "learned":
      return 25;
    case "guided_1":
      return 50;
    case "guided_2":
      return 75;
    case "mastered":
      return 100;
  }
}

export default function MasteryPage(props: Props): JSX.Element {
  const router = useRouter();
  const [dashboard, setDashboard] = useState<MasteryDashboardResponse>(
    props.dashboard,
  );
  const [patterns, setPatterns] = useState<readonly PatternWithMastery[]>(
    props.patterns,
  );
  const [ruleExport, setRuleExport] = useState<RuleExportPayload>(
    props.ruleExport,
  );
  const [exportTab, setExportTab] = useState<"review" | "oxlint" | "ruff">(
    "review",
  );
  const [generatingId, setGeneratingId] = useState<string | null>(null);
  const [resettingMode, setResettingMode] = useState<"demo" | "zero" | null>(
    null,
  );
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [noticeBanner, setNoticeBanner] = useState<string | null>(null);

  const { copiedKey, copyError, copyText } = useCopyFeedback();
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setDashboard(props.dashboard);
    setPatterns(props.patterns);
    setRuleExport(props.ruleExport);
  }, [props.dashboard, props.patterns, props.ruleExport]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const patternsByLens = useMemo(() => {
    const grouped: Record<PatternLens, PatternWithMastery[]> = {
      slop: [],
      architecture: [],
      security: [],
      testing: [],
    };
    const masteryMap = new Map(
      dashboard.mastery.map((record) => [record.patternId, record]),
    );
    for (const pattern of patterns) {
      const latestMastery = masteryMap.get(pattern.id) ?? pattern.mastery;
      grouped[pattern.lens].push({
        ...pattern,
        mastery: latestMastery,
      });
    }
    return grouped;
  }, [patterns, dashboard.mastery]);

  const lockedPatterns = useMemo(() => {
    const masteryMap = new Map(
      dashboard.mastery.map((record) => [record.patternId, record]),
    );
    return patterns
      .map((pattern) => ({
        ...pattern,
        mastery: masteryMap.get(pattern.id) ?? pattern.mastery,
      }))
      .filter((pattern) => pattern.mastery.guidedClears < 2);
  }, [patterns, dashboard.mastery]);

  const handleGenerateDojo = async (patternId: string): Promise<void> => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setGeneratingId(patternId);
    setErrorBanner(null);
    setNoticeBanner(null);

    try {
      const response = await fetch("/api/dojo/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ patternId }),
        signal: controller.signal,
      });

      if (!response.ok) {
        const parsed = await parseApiError(response);
        setErrorBanner(`${parsed.message} (${parsed.code})`);
        return;
      }

      const raw = (await response.json()) as unknown;
      const verified = DojoGenerateResponseSchema.safeParse(raw);
      if (!verified.success) {
        setErrorBanner("生成された Sabotage Dojo セッション形式が不正です。");
        return;
      }

      await router.visit(
        `/?session=${encodeURIComponent(verified.data.session.id)}`,
      );
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setErrorBanner(
        err instanceof Error
          ? `Sabotage Dojo の生成に失敗しました: ${err.message}`
          : "Sabotage Dojo の生成中に通信エラーが発生しました。",
      );
    } finally {
      setGeneratingId(null);
    }
  };

  const handleResetMastery = async (mode: "demo" | "zero"): Promise<void> => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setResettingMode(mode);
    setErrorBanner(null);
    setNoticeBanner(null);

    try {
      const resetRes = await fetch("/api/mastery", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode }),
        signal: controller.signal,
      });

      if (!resetRes.ok) {
        const parsed = await parseApiError(resetRes);
        setErrorBanner(`${parsed.message} (${parsed.code})`);
        return;
      }

      const resetRaw = (await resetRes.json()) as unknown;
      const resetParsed = MasteryDashboardResponseSchema.safeParse(resetRaw);
      if (!resetParsed.success) {
        setErrorBanner("習熟度リセットの応答形式が不正です。");
        return;
      }

      const [patternsRes, exportRes] = await Promise.all([
        fetch("/api/patterns", { signal: controller.signal }),
        fetch("/api/rules/export", { signal: controller.signal }),
      ]);

      if (!patternsRes.ok) {
        const errDetail = await parseApiError(patternsRes);
        setErrorBanner(`${errDetail.message} (${errDetail.code})`);
        return;
      }
      if (!exportRes.ok) {
        const errDetail = await parseApiError(exportRes);
        setErrorBanner(`${errDetail.message} (${errDetail.code})`);
        return;
      }

      const patternsJson = PatternsListResponseSchema.safeParse(
        (await patternsRes.json()) as unknown,
      );
      const exportJson = RuleExportPayloadSchema.safeParse(
        (await exportRes.json()) as unknown,
      );

      if (!patternsJson.success || !exportJson.success) {
        setErrorBanner("関連データの再取得レスポンス形式が不正です。");
        return;
      }

      setDashboard(resetParsed.data);
      setPatterns(patternsJson.data.patterns);
      setRuleExport(exportJson.data);
      setNoticeBanner(
        mode === "demo"
          ? "デモ初期状態（L1-01 / L1-04 が Dojo 解禁・復習待ち）に復元しました。"
          : "全20パターンを未学習 (unseen) に初期化しました。",
      );
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setErrorBanner(
        err instanceof Error
          ? `習熟度更新に失敗しました: ${err.message}`
          : "習熟度更新中に通信エラーが発生しました。",
      );
    } finally {
      setResettingMode(null);
    }
  };

  const activeExportText =
    exportTab === "review"
      ? ruleExport.reviewMd
      : exportTab === "oxlint"
        ? ruleExport.oxlintConfig
        : ruleExport.ruffConfig;

  const { analytics } = dashboard;

  return (
    <div className="wb-stack-md">
      <section className="wb-filter-bar" aria-label="習熟度とルール還元の操作">
        <div>
          <h1 className="wb-session-title">習熟度・ルール還元ダッシュボード</h1>
          <p className="wb-session-summary">
            4観点 × 20パターンの定着状況、Dojo 間隔反復キュー、およびミス履歴に基づく{" "}
            <code>REVIEW.md</code>・静的解析ルール出力を管理します。
          </p>
        </div>

        <div className="wb-row-wrap">
          <button
            type="button"
            className="wb-btn wb-btn-sm"
            disabled={resettingMode !== null}
            onClick={() => void handleResetMastery("demo")}
          >
            {resettingMode === "demo"
              ? "復元中..."
              : "デモ初期状態に戻す (demo)"}
          </button>
          <button
            type="button"
            className="wb-btn wb-btn-sm"
            disabled={resettingMode !== null}
            onClick={() => void handleResetMastery("zero")}
          >
            {resettingMode === "zero"
              ? "初期化中..."
              : "全20パターンを未学習に初期化 (zero)"}
          </button>
        </div>
      </section>

      {errorBanner !== null && (
        <div className="wb-banner wb-banner-error" role="alert">
          <span className="wb-row-wrap">
            <IconAlert />
            <span>{errorBanner}</span>
          </span>
        </div>
      )}

      {copyError !== null && (
        <div className="wb-banner wb-banner-error" role="alert">
          <span>{copyError}</span>
        </div>
      )}

      {noticeBanner !== null && (
        <div className="wb-banner wb-banner-good" role="status">
          <span className="wb-row-wrap">
            <IconCheck />
            <span>{noticeBanner}</span>
          </span>
        </div>
      )}

      <section className="wb-kpi-grid" aria-label="習熟度サマリー指標">
        <div className="wb-kpi-card">
          <div className="wb-kpi-label">学習開始 / Learn 済み</div>
          <div className="wb-kpi-value">
            {analytics.learnedCount} / {analytics.totalPatterns}
          </div>
        </div>
        <div className="wb-kpi-card">
          <div className="wb-kpi-label">Dojo 解禁 (Guided 2回以上)</div>
          <div className="wb-kpi-value">
            {analytics.dojoEligibleCount} / {analytics.totalPatterns}
          </div>
        </div>
        <div className="wb-kpi-card">
          <div className="wb-kpi-label">定着完了 (Mastered)</div>
          <div className="wb-kpi-value">
            {analytics.masteredCount} / {analytics.totalPatterns}
          </div>
        </div>
        <div className="wb-kpi-card">
          <div className="wb-kpi-label">復習待ち Dojo / 累計ミス</div>
          <div className="wb-kpi-value">
            {analytics.dueDojoCount}件 / {analytics.totalDojoMisses}回
          </div>
        </div>
      </section>

      <div className="wb-mastery-grid">
        <section className="wb-pane" aria-label="間隔反復 Dojo キュー">
          <div className="wb-pane-header">
            <h2 className="wb-pane-title">
              間隔反復 Dojo キュー (Guided 2回クリアで解禁)
            </h2>
            <span className="wb-badge wb-badge-dojo">
              解禁 {dashboard.dueDojoQueue.length} 件
            </span>
          </div>

          <div className="wb-pane-body wb-stack-md">
            {dashboard.dueDojoQueue.length === 0 ? (
              <div className="wb-banner wb-banner-warn">
                <span>
                  現在 Dojo が解禁されたパターンはありません。ワークベンチの Guided モードで同じパターンを2回クリアすると解禁されます。
                </span>
              </div>
            ) : (
              <div className="wb-stack-sm">
                {dashboard.dueDojoQueue.map((item) => (
                  <div key={item.patternId} className="wb-trace-item">
                    <div className="wb-row-between">
                      <div className="wb-stack-sm">
                        <div className="wb-row-wrap">
                          <span className="wb-badge wb-badge-mono">
                            {item.patternId}
                          </span>
                          <span className={getStageBadgeClass(item.stage)}>
                            {STAGE_LABELS[item.stage]}
                          </span>
                          <span
                            className={
                              item.isDue
                                ? "wb-badge wb-badge-dojo"
                                : "wb-badge wb-badge-neutral"
                            }
                          >
                            {item.isDue ? "要復習 (Due)" : "待機中"}
                          </span>
                        </div>
                        <strong style={{ fontSize: "0.9rem" }}>
                          {item.title}
                        </strong>
                        <span className="wb-muted">
                          {LENS_LABELS[item.lens]} · 間隔 {item.intervalDays}日 ·
                          次回: {formatIsoDateJa(item.nextReviewAt)}
                        </span>
                      </div>

                      <button
                        type="button"
                        className="wb-btn wb-btn-dojo wb-btn-sm"
                        disabled={generatingId !== null}
                        onClick={() => void handleGenerateDojo(item.patternId)}
                      >
                        {generatingId === item.patternId
                          ? "生成中..."
                          : "Sabotage Dojo を生成して挑む"}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="wb-section-block">
              <h3 className="wb-section-heading">
                <span className="wb-row-wrap">
                  <IconLock />
                  <span>未解禁パターン ({lockedPatterns.length}件)</span>
                </span>
                <span className="wb-muted">鉄則: Guided 2回クリアで解禁</span>
              </h3>
              <div className="wb-row-wrap">
                {lockedPatterns.map((p) => (
                  <Link
                    key={p.id}
                    href={`/atlas?pattern=${encodeURIComponent(p.id)}`}
                    className="wb-badge"
                    title={`${p.title} (Guided ${p.mastery.guidedClears}/2)`}
                  >
                    <span className="wb-mono">{p.id}</span>
                    <span>
                      ({p.mastery.guidedClears}/2)
                    </span>
                  </Link>
                ))}
              </div>
            </div>
          </div>
        </section>

        <section className="wb-pane" aria-label="Rule Reduction エクスポーター">
          <div className="wb-pane-header">
            <h2 className="wb-pane-title">
              Rule Reduction (REVIEW.md &amp; Linter 還元)
            </h2>
            <div className="wb-tabs" role="tablist" aria-label="出力フォーマット">
              <button
                type="button"
                role="tab"
                aria-selected={exportTab === "review"}
                className="wb-tab-btn"
                onClick={() => setExportTab("review")}
              >
                REVIEW.md
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={exportTab === "oxlint"}
                className="wb-tab-btn"
                onClick={() => setExportTab("oxlint")}
              >
                oxlint JSON
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={exportTab === "ruff"}
                className="wb-tab-btn"
                onClick={() => setExportTab("ruff")}
              >
                ruff TOML
              </button>
            </div>
          </div>

          <div className="wb-pane-body wb-stack-md">
            {ruleExport.fallbackUsed && (
              <div className="wb-banner wb-banner-learn">
                <span>
                  まだ Dojo ミスや Guided ヒントの蓄積がないため、ベースライン推奨ルールを出力しています。
                </span>
              </div>
            )}

            <div className="wb-stack-sm">
              <span className="wb-label">優先還元パターン</span>
              {ruleExport.prioritizedPatterns.map((item) => (
                <div key={item.patternId} className="wb-trace-item">
                  <div className="wb-trace-head">
                    <span className="wb-trace-title">
                      <span className="wb-mono">{item.patternId}</span>:{" "}
                      {item.title}
                    </span>
                    <span className="wb-badge wb-badge-mono">
                      スコア {item.priorityScore}
                    </span>
                  </div>
                  <p className="wb-trace-note">{item.reason}</p>
                </div>
              ))}
            </div>

            <div className="wb-stack-sm">
              <div className="wb-row-between">
                <span className="wb-label">
                  {exportTab === "review"
                    ? "REVIEW.md 出力内容"
                    : exportTab === "oxlint"
                      ? ".oxlintrc.json 出力内容"
                      : "ruff.toml 出力内容"}
                </span>
                <button
                  type="button"
                  className="wb-btn wb-btn-sm"
                  onClick={() =>
                    void copyText(`export-${exportTab}`, activeExportText)
                  }
                >
                  {copiedKey === `export-${exportTab}` ? (
                    <>
                      <IconCheck />
                      <span>コピー済</span>
                    </>
                  ) : (
                    <>
                      <IconCopy />
                      <span>コピー</span>
                    </>
                  )}
                </button>
              </div>
              <pre className="wb-pre-export">
                <code>{activeExportText}</code>
              </pre>
            </div>
          </div>
        </section>
      </div>

      <section className="wb-pane" aria-label="4観点×20パターン習熟度マトリクス">
        <div className="wb-pane-header">
          <h2 className="wb-pane-title">
            4観点 × {patterns.length}パターン 習熟度マトリクス
          </h2>
          <span className="wb-muted">
            ヒント合計: {analytics.totalHintsUsed} 回 · Dojo ミス合計:{" "}
            {analytics.totalDojoMisses} 回
          </span>
        </div>

        <div className="wb-pane-body wb-stack-md">
          {LENS_ORDER.map((lensKey) => {
            const group = patternsByLens[lensKey];
            const averageProgress =
              group.length === 0
                ? 0
                : Math.round(
                    group.reduce(
                      (acc, item) =>
                        acc + stageCompletionScore(item.mastery.stage),
                      0,
                    ) / group.length,
                  );

            return (
              <div key={lensKey} className="wb-section-block">
                <div className="wb-row-between" style={{ marginBottom: "8px" }}>
                  <strong style={{ fontSize: "0.94rem" }}>
                    {LENS_LABELS[lensKey]} ({group.length}件)
                  </strong>
                  <div
                    className="wb-row-wrap"
                    style={{ width: "min(280px, 100%)" }}
                  >
                    <div className="wb-progress-track" style={{ flex: 1 }}>
                      <div
                        className="wb-progress-fill"
                        style={{ width: `${String(averageProgress)}%` }}
                      />
                    </div>
                    <span className="wb-badge wb-badge-mono">
                      {averageProgress}%
                    </span>
                  </div>
                </div>

                <div style={{ overflowX: "auto" }}>
                  <table className="wb-matrix-table">
                    <thead>
                      <tr>
                        <th>ID</th>
                        <th>パターン名</th>
                        <th>ステージ</th>
                        <th>Guided</th>
                        <th>Dojo Hit / Miss</th>
                        <th>ヒント</th>
                        <th>次回 Dojo</th>
                      </tr>
                    </thead>
                    <tbody>
                      {group.map((item) => (
                        <tr key={item.id}>
                          <td className="wb-mono">
                            <Link
                              href={`/atlas?pattern=${encodeURIComponent(item.id)}`}
                            >
                              {item.id}
                            </Link>
                          </td>
                          <td>{item.title}</td>
                          <td>
                            <span
                              className={getStageBadgeClass(item.mastery.stage)}
                            >
                              {STAGE_LABELS[item.mastery.stage]}
                            </span>
                          </td>
                          <td className="wb-mono">
                            {item.mastery.guidedClears} 回
                          </td>
                          <td className="wb-mono">
                            {item.mastery.dojoClears} /{" "}
                            {item.mastery.dojoMisses}
                          </td>
                          <td className="wb-mono">
                            {item.mastery.totalHintsUsed} 回
                          </td>
                          <td className="wb-mono">
                            {formatIsoDateJa(item.mastery.nextReviewAt)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
