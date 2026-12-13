import { useEffect, useRef, useState, type ChangeEvent, type FormEvent, type JSX } from "react";
import { z } from "zod";
import { PublicSessionDetailSchema } from "../../shared/types";
import { IconAlert, IconClose, IconUpload } from "./Icons";
import { parseApiError, type ParsedErrorDetail } from "./types";

const ImportSessionResponseSchema = z.object({
  session: PublicSessionDetailSchema,
});

export interface BundleImportDrawerProps {
  readonly isOpen: boolean;
  readonly onClose: () => void;
  readonly onImported: (sessionId: string) => void;
}

export function BundleImportDrawer({
  isOpen,
  onClose,
  onImported,
}: BundleImportDrawerProps): JSX.Element | null {
  const [rawJson, setRawJson] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [clientError, setClientError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<ParsedErrorDetail | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    textareaRef.current?.focus();
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen, onClose]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  if (!isOpen) {
    return null;
  }

  const handleFileChange = async (
    event: ChangeEvent<HTMLInputElement>,
  ): Promise<void> => {
    setClientError(null);
    setApiError(null);
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    try {
      const text = await file.text();
      setRawJson(text);
    } catch (err: unknown) {
      setClientError(
        err instanceof Error
          ? `JSON ファイルの読み込みに失敗しました: ${err.message}`
          : "JSON ファイルの読み込みに失敗しました。",
      );
    }
  };

  const handleSubmit = async (
    event: FormEvent<HTMLFormElement>,
  ): Promise<void> => {
    event.preventDefault();
    setClientError(null);
    setApiError(null);

    const trimmed = rawJson.trim();
    if (trimmed.length === 0) {
      setClientError("SessionBundle JSON を貼り付けるか、ファイルを選択してください。");
      return;
    }

    let parsedPayload: unknown;
    try {
      parsedPayload = JSON.parse(trimmed) as unknown;
    } catch (err: unknown) {
      setClientError(
        err instanceof Error
          ? `JSON の構文エラーです: ${err.message}`
          : "有効な JSON として解析できませんでした。",
      );
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setSubmitting(true);

    try {
      const response = await fetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(parsedPayload),
        signal: controller.signal,
      });

      if (!response.ok) {
        const detail = await parseApiError(response);
        setApiError(detail);
        return;
      }

      const raw = (await response.json()) as unknown;
      const verified = ImportSessionResponseSchema.safeParse(raw);
      if (!verified.success) {
        setClientError("取込結果のレスポンス形式が想定と一致しません。");
        return;
      }

      setRawJson("");
      onImported(verified.data.session.id);
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setClientError(
        err instanceof Error
          ? `取り込み送信に失敗しました: ${err.message}`
          : "取り込み送信中に通信エラーが発生しました。",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="wb-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="wb-bundle-drawer-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="wb-drawer">
        <div className="wb-drawer-head">
          <h2 id="wb-bundle-drawer-title" className="wb-pane-title">
            SessionBundle JSON バンドル取込
          </h2>
          <button
            type="button"
            className="wb-btn wb-btn-sm"
            onClick={onClose}
            aria-label="閉じる"
          >
            <IconClose />
            <span>閉じる</span>
          </button>
        </div>

        <form className="wb-drawer-body" onSubmit={(e) => void handleSubmit(e)}>
          <p className="wb-prose">
            <code>coach.py bundle</code> で生成した SessionBundle JSON
            を貼り付けるかファイル選択して取り込みます。未習得パターンを{" "}
            <code>mode: "dojo"</code> で取り込もうとした場合は教育ゲート（HTTP
            422）により拒否されます。
          </p>

          {clientError !== null && (
            <div className="wb-banner wb-banner-error" role="alert">
              <span className="wb-row-wrap">
                <IconAlert />
                <span>{clientError}</span>
              </span>
            </div>
          )}

          {apiError !== null && (
            <div className="wb-banner wb-banner-error" role="alert">
              <div className="wb-stack-sm">
                <strong className="wb-row-wrap">
                  <IconAlert />
                  <span>
                    [{apiError.code}] {apiError.message}
                  </span>
                </strong>
                {apiError.blockedPatternIds.length > 0 && (
                  <span>
                    Dojo 未解禁パターン:{" "}
                    <code className="wb-mono">
                      {apiError.blockedPatternIds.join(", ")}
                    </code>
                  </span>
                )}
                {apiError.issues.length > 0 && (
                  <ul className="wb-source-list">
                    {apiError.issues.map((issue) => (
                      <li key={issue} className="wb-mono">
                        {issue}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          <div className="wb-field-group">
            <label htmlFor="wb-bundle-file" className="wb-label">
              JSON ファイルを選択 (任意)
            </label>
            <input
              id="wb-bundle-file"
              type="file"
              accept=".json,application/json"
              className="wb-input"
              onChange={(e) => void handleFileChange(e)}
            />
          </div>

          <div className="wb-field-group" style={{ flex: 1 }}>
            <label htmlFor="wb-bundle-textarea" className="wb-label">
              SessionBundle JSON 本体
            </label>
            <textarea
              ref={textareaRef}
              id="wb-bundle-textarea"
              className="wb-textarea wb-textarea-mono"
              style={{ minHeight: "260px", flex: 1 }}
              value={rawJson}
              placeholder='{"id": "sess-custom-1", "featureTitle": "...", "mode": "guided", ...}'
              onChange={(e) => setRawJson(e.target.value)}
            />
          </div>

          <div className="wb-row-between">
            <button
              type="button"
              className="wb-btn"
              onClick={() => {
                setRawJson("");
                setClientError(null);
                setApiError(null);
              }}
            >
              クリア
            </button>
            <button
              type="submit"
              className="wb-btn wb-btn-primary"
              disabled={submitting}
            >
              <IconUpload />
              <span>{submitting ? "取込検証中..." : "ワークベンチへ取り込む"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
