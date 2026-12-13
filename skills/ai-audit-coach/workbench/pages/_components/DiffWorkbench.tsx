import { Fragment, useMemo, useState, type JSX } from "react";
import type { PublicSessionDetail, SessionFile } from "../../shared/types";
import { IconAlert, IconCheck } from "./Icons";
import { MermaidDiagram } from "./MermaidDiagram";
import { PHASE_LABELS, parseUnifiedDiff } from "./types";

export interface DiffWorkbenchProps {
  readonly session: PublicSessionDetail;
  readonly activeFilePath: string;
  readonly selectedLine: number | null;
  readonly onSelectFile: (filePath: string) => void;
  readonly onSelectLine: (filePath: string, lineNumber: number) => void;
}

function getEffectiveFile(
  files: readonly SessionFile[],
  activePath: string,
): SessionFile | undefined {
  return files.find((f) => f.path === activePath) ?? files[0];
}

export function DiffWorkbench({
  session,
  activeFilePath,
  selectedLine,
  onSelectFile,
  onSelectLine,
}: DiffWorkbenchProps): JSX.Element {
  const [showDataflow, setShowDataflow] = useState(false);

  const activeFile = getEffectiveFile(session.files, activeFilePath);
  const diffRows = useMemo(
    () => (activeFile ? parseUnifiedDiff(activeFile.diff) : []),
    [activeFile],
  );

  const isLineSelectable =
    (session.mode === "guided" || session.mode === "dojo") &&
    session.status !== "completed";

  const showHighlightRange =
    session.mode === "guided" || session.status === "completed";

  const showAnnotations =
    session.mode === "learn" || session.status === "completed";

  const annotationsForFile = useMemo(() => {
    if (!activeFile || !showAnnotations) {
      return new Map<number, typeof session.learnAnnotations>();
    }
    const grouped = new Map<number, typeof session.learnAnnotations>();
    for (const ann of session.learnAnnotations) {
      if (ann.file !== activeFile.path) {
        continue;
      }
      const list = grouped.get(ann.line);
      if (list) {
        list.push(ann);
      } else {
        grouped.set(ann.line, [ann]);
      }
    }
    return grouped;
  }, [activeFile, session.learnAnnotations, showAnnotations]);

  return (
    <div>
      <div className="wb-file-triage-bar">
        <div className="wb-row-between">
          <div className="wb-tabs" role="tablist" aria-label="変更ファイルトリアージ">
            {session.files.map((file) => {
              const isSelected = activeFile?.path === file.path;
              return (
                <button
                  key={file.path}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  className="wb-tab-btn"
                  onClick={() => onSelectFile(file.path)}
                  title={file.triageReason}
                >
                  <span
                    className={
                      file.importance === "critical"
                        ? "wb-badge wb-badge-dojo"
                        : "wb-badge wb-badge-neutral"
                    }
                  >
                    {file.importance === "critical" ? "重要監査対象" : "ボイラープレート"}
                  </span>
                  <span className="wb-mono">{file.path}</span>
                </button>
              );
            })}
          </div>

          <button
            type="button"
            className="wb-btn wb-btn-sm"
            onClick={() => setShowDataflow((prev) => !prev)}
            aria-expanded={showDataflow}
          >
            {showDataflow ? "変更データフロー図を閉じる" : "変更データフロー図"}
          </button>
        </div>

        {activeFile && (
          <div className="wb-file-reason">
            {activeFile.importance === "critical" ? (
              <IconAlert />
            ) : (
              <IconCheck />
            )}
            <span>{activeFile.triageReason}</span>
          </div>
        )}

        {isLineSelectable && (
          <div className="wb-muted">
            問題と思われる Diff の行をクリックすると、下のフォームへ行番号が自動入力されます。
          </div>
        )}
      </div>

      {showDataflow && (
        <div style={{ padding: "12px 16px", borderBottom: "1px solid var(--border-subtle)" }}>
          <MermaidDiagram
            code={session.dataflowMermaid}
            title="変更データフロー図"
          />
        </div>
      )}

      <div className="wb-diff-scroll">
        {diffRows.length === 0 ? (
          <p className="wb-muted" style={{ padding: "16px" }}>
            表示できる Diff がありません。
          </p>
        ) : (
          <table className="wb-diff-table">
            <tbody>
              {diffRows.map((row) => {
                const lineNum = row.newLine ?? row.oldLine;
                const isInHighlight =
                  showHighlightRange &&
                  activeFile?.highlightRange !== undefined &&
                  lineNum !== null &&
                  lineNum >= activeFile.highlightRange.startLine &&
                  lineNum <= activeFile.highlightRange.endLine;

                const isSelectedRow =
                  activeFile !== undefined &&
                  selectedLine !== null &&
                  lineNum !== null &&
                  selectedLine === lineNum &&
                  row.kind !== "del" &&
                  row.kind !== "hunk";

                const clickable =
                  isLineSelectable &&
                  activeFile !== undefined &&
                  lineNum !== null &&
                  row.kind !== "hunk" &&
                  row.kind !== "meta";

                const rowClasses = [
                  "wb-diff-row",
                  `wb-diff-row-${row.kind}`,
                  isInHighlight ? "wb-diff-row-highlight" : "",
                  isSelectedRow ? "wb-diff-row-selected" : "",
                  clickable ? "wb-diff-row-clickable" : "",
                ]
                  .filter((cls) => cls.length > 0)
                  .join(" ");

                const matchedAnnotations =
                  row.newLine !== null
                    ? annotationsForFile.get(row.newLine) ?? []
                    : [];

                return (
                  <Fragment key={row.id}>
                    <tr
                      className={rowClasses}
                      onClick={
                        clickable && activeFile && lineNum !== null
                          ? () => onSelectLine(activeFile.path, lineNum)
                          : undefined
                      }
                      title={
                        clickable && lineNum !== null
                          ? `行 ${String(lineNum)} を監査対象として選択`
                          : undefined
                      }
                    >
                      <td className="wb-diff-ln">
                        {row.oldLine !== null ? row.oldLine : ""}
                      </td>
                      <td className="wb-diff-ln">
                        {row.newLine !== null ? row.newLine : ""}
                      </td>
                      <td className="wb-diff-sigil">{row.sigil}</td>
                      <td className="wb-diff-code">
                        {row.text.length > 0 ? row.text : " "}
                      </td>
                    </tr>

                    {matchedAnnotations.length > 0 && (
                      <tr>
                        <td colSpan={4} className="wb-diff-annotation-cell">
                          <div className="wb-stack-sm">
                            {matchedAnnotations.map((ann, idx) => (
                              <div
                                key={`${ann.file}-${String(ann.line)}-${String(idx)}`}
                                className="wb-annotation-card"
                              >
                                <span className="wb-badge wb-badge-learn">
                                  {PHASE_LABELS[ann.phase]}
                                </span>
                                <h4 className="wb-annotation-title">
                                  {ann.title}
                                </h4>
                                <p className="wb-annotation-body">{ann.body}</p>
                              </div>
                            ))}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
