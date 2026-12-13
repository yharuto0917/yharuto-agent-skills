import { useState, type JSX } from "react";
import type { PatternWithMastery } from "../../shared/types";
import { IconCheck, IconCopy } from "./Icons";
import { MermaidDiagram } from "./MermaidDiagram";
import {
  CLUSTER_LABELS,
  DETECTION_LABELS,
  LENS_LABELS,
  LEVEL_LABELS,
  STAGE_LABELS,
  TIER_LABELS,
  TRACK_LABELS,
  getStageBadgeClass,
  parseUnifiedDiff,
  useCopyFeedback,
} from "./types";

export interface PatternCardViewProps {
  readonly pattern: PatternWithMastery;
  readonly isHighlightedMatch?: boolean;
}

function CodeLinesBlock({ code }: { readonly code: string }): JSX.Element {
  const lines = code.replace(/\r\n/g, "\n").split("\n");
  return (
    <div className="wb-code-lines">
      {lines.map((line, index) => (
        <div key={`cl-${String(index)}`} className="wb-code-line">
          <span className="wb-code-ln">{index + 1}</span>
          <span className="wb-code-text">{line.length > 0 ? line : " "}</span>
        </div>
      ))}
    </div>
  );
}

export function PatternCardView({
  pattern,
  isHighlightedMatch = false,
}: PatternCardViewProps): JSX.Element {
  const [activeTab, setActiveTab] = useState<"card" | "example">("card");
  const { copiedKey, copyError, copyText } = useCopyFeedback();

  const exampleRows = parseUnifiedDiff(pattern.workedExample.diff);
  const standards = pattern.evidence?.standards ?? [];
  const empirical = pattern.evidence?.empirical ?? [];
  const internalGuidelines = pattern.evidence?.internalGuidelines ?? [];
  const hasEvidence =
    standards.length > 0 ||
    empirical.length > 0 ||
    internalGuidelines.length > 0;

  return (
    <div className="wb-pattern-stack">
      <div className="wb-pattern-head">
        <h2 className="wb-pattern-title">{pattern.title}</h2>
        <div className="wb-pattern-meta">
          <span className="wb-badge wb-badge-mono">{pattern.id}</span>
          <span className="wb-badge">{LEVEL_LABELS[pattern.level]}</span>
          {pattern.cluster !== undefined ? (
            <span className="wb-badge wb-badge-mono">
              {CLUSTER_LABELS[pattern.cluster]}
            </span>
          ) : (
            <span className="wb-badge">{LENS_LABELS[pattern.lens]}</span>
          )}
          {pattern.tier !== undefined && (
            <span
              className={
                pattern.tier === "core"
                  ? "wb-badge wb-badge-learn"
                  : "wb-badge wb-badge-neutral"
              }
            >
              {TIER_LABELS[pattern.tier]}
            </span>
          )}
          {pattern.track !== undefined && pattern.track !== "core" && (
            <span className="wb-badge">{TRACK_LABELS[pattern.track]}</span>
          )}
          {pattern.detectionStrategy !== undefined && (
            <span className="wb-badge wb-badge-neutral">
              {DETECTION_LABELS[pattern.detectionStrategy]}
            </span>
          )}
          <span className={getStageBadgeClass(pattern.mastery.stage)}>
            {STAGE_LABELS[pattern.mastery.stage]}
          </span>
          {isHighlightedMatch && (
            <span className="wb-badge wb-badge-good">
              <IconCheck />
              正解パターン
            </span>
          )}
        </div>
        <p className="wb-pattern-summary">{pattern.summary}</p>
      </div>

      <div className="wb-tabs" role="tablist" aria-label="パターンカード表示切替">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "card"}
          className="wb-tab-btn"
          onClick={() => setActiveTab("card")}
        >
          原則カード
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "example"}
          className="wb-tab-btn"
          onClick={() => setActiveTab("example")}
        >
          Thought Trace 例
        </button>
      </div>

      {copyError !== null && (
        <div className="wb-banner wb-banner-error" role="alert">
          <span>{copyError}</span>
        </div>
      )}

      {activeTab === "card" ? (
        <div className="wb-pattern-stack">
          <section className="wb-section-block">
            <h3 className="wb-section-heading">Why: なぜ問題になるのか</h3>
            <p className="wb-prose">{pattern.why.explanation}</p>
            <div style={{ marginTop: "10px" }}>
              <MermaidDiagram
                code={pattern.why.mermaid}
                title={`${pattern.id} 障害連鎖フロー`}
              />
            </div>
          </section>

          <section className="wb-section-block">
            <h3 className="wb-section-heading">
              <span>Contrast: Bad vs Good</span>
              <span className="wb-badge wb-badge-mono">
                {pattern.contrast.language}
              </span>
            </h3>
            <div className="wb-contrast-grid">
              <div className="wb-code-panel wb-code-panel-bad">
                <div className="wb-code-panel-head">
                  <span>{pattern.contrast.badTitle}</span>
                  <span>Bad</span>
                </div>
                <CodeLinesBlock code={pattern.contrast.badCode} />
              </div>

              <div className="wb-code-panel wb-code-panel-good">
                <div className="wb-code-panel-head">
                  <span>{pattern.contrast.goodTitle}</span>
                  <span>Good</span>
                </div>
                <CodeLinesBlock code={pattern.contrast.goodCode} />
              </div>
            </div>
          </section>

          <section className="wb-section-block">
            <h3 className="wb-section-heading">
              <span>Signal: Diff 上の着眼点</span>
              {pattern.applicableLayers !== undefined &&
                pattern.applicableLayers.length > 0 && (
                  <span className="wb-row-wrap">
                    {pattern.applicableLayers.map((layer) => (
                      <span
                        key={layer}
                        className="wb-badge wb-badge-mono wb-badge-neutral"
                      >
                        {layer}
                      </span>
                    ))}
                  </span>
                )}
            </h3>
            <div className="wb-signal-box">
              <p className="wb-signal-question">{pattern.signal.question}</p>
              <div className="wb-token-list">
                {pattern.signal.diffTokens.map((token, idx) => (
                  <code
                    key={`${token}-${String(idx)}`}
                    className="wb-token-chip"
                  >
                    {token}
                  </code>
                ))}
              </div>
            </div>
          </section>

          {hasEvidence && (
            <section className="wb-section-block">
              <h3 className="wb-section-heading">
                Evidence: 二重根拠アンカー（規範・実証・実運用基準）
              </h3>
              <div className="wb-evidence-grid">
                {standards.length > 0 && (
                  <div className="wb-evidence-row">
                    <span className="wb-evidence-label">規範・標準</span>
                    <div className="wb-row-wrap">
                      {standards.map((item, idx) => (
                        <span
                          key={`std-${String(idx)}-${item}`}
                          className="wb-badge wb-badge-dojo"
                        >
                          {item}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {empirical.length > 0 && (
                  <div className="wb-evidence-row">
                    <span className="wb-evidence-label">実証研究・調査</span>
                    <div className="wb-row-wrap">
                      {empirical.map((item, idx) => (
                        <span
                          key={`emp-${String(idx)}-${item}`}
                          className="wb-badge wb-badge-learn"
                        >
                          {item}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {internalGuidelines.length > 0 && (
                  <div className="wb-evidence-row">
                    <span className="wb-evidence-label">実運用ガイドライン</span>
                    <div className="wb-row-wrap">
                      {internalGuidelines.map((item, idx) => (
                        <span
                          key={`guide-${String(idx)}-${item}`}
                          className="wb-badge wb-badge-neutral"
                        >
                          {item}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </section>
          )}

          <section className="wb-section-block">
            <h3 className="wb-section-heading">Primary Sources: 一次情報</h3>
            <ul className="wb-source-list">
              {pattern.primarySources.map((source, idx) => (
                <li key={`${source.url}-${String(idx)}`}>
                  <a
                    href={source.url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {source.label}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        </div>
      ) : (
        <div className="wb-pattern-stack">
          <section className="wb-section-block">
            <h3 className="wb-section-heading">
              <span>ミニ Diff 例</span>
              <span className="wb-badge wb-badge-mono">
                {pattern.workedExample.file}
              </span>
            </h3>
            <div className="wb-diff-scroll">
              <table className="wb-diff-table">
                <tbody>
                  {exampleRows.map((row) => (
                    <tr
                      key={row.id}
                      className={`wb-diff-row wb-diff-row-${row.kind}`}
                    >
                      <td className="wb-diff-ln">
                        {row.oldLine !== null ? row.oldLine : ""}
                      </td>
                      <td className="wb-diff-ln">
                        {row.newLine !== null ? row.newLine : ""}
                      </td>
                      <td className="wb-diff-sigil">{row.sigil}</td>
                      <td className="wb-diff-code">{row.text}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="wb-section-block">
            <h3 className="wb-section-heading">
              シニアエンジニアの思考トレース (Thought Trace)
            </h3>
            <ol className="wb-trace-list">
              {pattern.workedExample.thoughtTrace.map((trace) => (
                <li key={trace.step} className="wb-trace-item">
                  <div className="wb-trace-head">
                    <span className="wb-trace-title">
                      {trace.step}. {trace.title}
                    </span>
                    <span className="wb-badge wb-badge-mono">
                      L{trace.focusLine}
                    </span>
                  </div>
                  <p className="wb-trace-note">{trace.note}</p>
                </li>
              ))}
            </ol>
          </section>

          <section className="wb-section-block">
            <div className="wb-section-heading">
              <span>AI エージェント向け修正指示プロンプト</span>
              <button
                type="button"
                className="wb-btn wb-btn-sm"
                onClick={() =>
                  void copyText("worked-fix-prompt", pattern.workedExample.fixPrompt)
                }
              >
                {copiedKey === "worked-fix-prompt" ? (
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
              <code>{pattern.workedExample.fixPrompt}</code>
            </pre>
          </section>
        </div>
      )}
    </div>
  );
}
