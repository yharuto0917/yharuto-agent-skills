import { useCallback, useEffect, useRef, useState } from "react";
import { z } from "zod";
import type {
  ApiErrorBody,
  LearnAnnotation,
  MasteryStage,
  PatternLens,
  PatternLevel,
  SessionMode,
} from "../../shared/types";
import { ApiErrorBodySchema } from "../../shared/types";

export const LENS_LABELS: Readonly<Record<PatternLens, string>> = {
  slop: "AI Slop 除去",
  architecture: "設計・責務境界",
  security: "セキュリティ・信頼境界",
  testing: "仕様ドリフト・嘘のテスト",
};

export const LEVEL_LABELS: Readonly<Record<PatternLevel, string>> = {
  1: "Level 1 · AI Slop",
  2: "Level 2 · 設計・責務境界",
  3: "Level 3 · セキュリティ",
  4: "Level 4 · 検証・テスト",
};

export const MODE_LABELS: Readonly<Record<SessionMode, string>> = {
  learn: "Learn（導入）",
  guided: "Guided（練習）",
  dojo: "Dojo（実戦定着）",
};

export const STAGE_LABELS: Readonly<Record<MasteryStage, string>> = {
  unseen: "未学習",
  learned: "Learn済",
  guided_1: "Guided 1回",
  guided_2: "Guided 2回・Dojo解禁",
  mastered: "定着済",
};

export const PHASE_LABELS: Readonly<Record<LearnAnnotation["phase"], string>> = {
  open: "1. 観察 (Open)",
  signal: "2. 兆候 (Signal)",
  diagnosis: "3. 診断 (Diagnosis)",
  fix: "4. 修正 (Fix)",
};

export interface ParsedErrorDetail {
  readonly code: string;
  readonly message: string;
  readonly blockedPatternIds: readonly string[];
  readonly issues: readonly string[];
}

const DetailIssueSchema = z.object({
  path: z.string().optional(),
  message: z.string(),
});

const VoidValidationErrorSchema = z.object({
  error: z.string(),
  issues: z
    .array(
      z.object({
        slot: z.string().optional(),
        issues: z.array(DetailIssueSchema),
      }),
    )
    .optional(),
});

export async function parseApiError(response: Response): Promise<ParsedErrorDetail> {
  const fallback: ParsedErrorDetail = {
    code: `HTTP_${String(response.status)}`,
    message: `API リクエストに失敗しました (HTTP ${String(response.status)})。`,
    blockedPatternIds: [],
    issues: [],
  };

  let rawBody: unknown;
  try {
    rawBody = (await response.json()) as unknown;
  } catch (err: unknown) {
    return {
      ...fallback,
      message:
        err instanceof Error
          ? `${fallback.message} (${err.message})`
          : fallback.message,
    };
  }

  const parsed = ApiErrorBodySchema.safeParse(rawBody);
  if (parsed.success) {
    const body: ApiErrorBody = parsed.data;
    const details = body.error.details;
    const blockedParsed = z.array(z.string()).safeParse(details?.["blockedPatternIds"]);
    const blockedPatternIds = blockedParsed.success ? blockedParsed.data : [];

    const issuesParsed = z.array(DetailIssueSchema).safeParse(details?.["issues"]);
    const issues = issuesParsed.success
      ? issuesParsed.data.map((issue) =>
          issue.path && issue.path.length > 0
            ? `${issue.path}: ${issue.message}`
            : issue.message,
        )
      : [];

    return {
      code: body.error.code,
      message: body.error.message,
      blockedPatternIds,
      issues,
    };
  }

  const voidParsed = VoidValidationErrorSchema.safeParse(rawBody);
  if (voidParsed.success) {
    const { error, issues: slotGroups } = voidParsed.data;
    if (slotGroups !== undefined && slotGroups.length > 0) {
      const flatIssues = slotGroups.flatMap((group) =>
        group.issues.map((issue) => {
          const prefix =
            group.slot && group.slot.length > 0 ? `[${group.slot}] ` : "";
          const field =
            issue.path && issue.path.length > 0 ? `${issue.path}: ` : "";
          return `${prefix}${field}${issue.message}`;
        }),
      );
      return {
        code: "VALIDATION_ERROR",
        message: "入力データの形式が不正です。",
        blockedPatternIds: [],
        issues: flatIssues,
      };
    }

    if (error === "Invalid JSON body") {
      return {
        code: "INVALID_JSON_BODY",
        message: "JSON リクエストボディの形式が不正です。",
        blockedPatternIds: [],
        issues: [],
      };
    }

    if (error === "Invalid form body") {
      return {
        code: "INVALID_FORM_BODY",
        message: "フォームリクエストの形式が不正です。",
        blockedPatternIds: [],
        issues: [],
      };
    }

    return {
      code: `HTTP_${String(response.status)}`,
      message: error,
      blockedPatternIds: [],
      issues: [],
    };
  }

  return fallback;
}

export function useCopyFeedback(): {
  copiedKey: string | null;
  copyError: string | null;
  copyText: (key: string, text: string) => Promise<void>;
} {
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [copyError, setCopyError] = useState<string | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const copyText = useCallback(async (key: string, text: string) => {
    setCopyError(null);
    try {
      if (typeof navigator === "undefined" || !navigator.clipboard) {
        throw new Error("このブラウザ環境ではクリップボード API を利用できません。");
      }
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      timerRef.current = window.setTimeout(() => {
        setCopiedKey(null);
        timerRef.current = null;
      }, 2200);
    } catch (err: unknown) {
      setCopyError(
        err instanceof Error
          ? `コピーに失敗しました: ${err.message}`
          : "クリップボードへのコピーに失敗しました。",
      );
    }
  }, []);

  return { copiedKey, copyError, copyText };
}

export interface DiffLineRow {
  readonly id: string;
  readonly kind: "hunk" | "add" | "del" | "context" | "meta";
  readonly oldLine: number | null;
  readonly newLine: number | null;
  readonly sigil: string;
  readonly text: string;
}

export function parseUnifiedDiff(diffText: string): DiffLineRow[] {
  const rawLines = diffText.replace(/\r\n/g, "\n").split("\n");
  const rows: DiffLineRow[] = [];
  let oldLine = 0;
  let newLine = 0;
  let inHunk = false;

  for (let index = 0; index < rawLines.length; index += 1) {
    const line = rawLines[index] ?? "";

    if (line.startsWith("--- ") || line.startsWith("+++ ")) {
      continue;
    }

    const hunkMatch = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/.exec(
      line,
    );
    if (hunkMatch) {
      oldLine = Number.parseInt(hunkMatch[1] ?? "1", 10);
      newLine = Number.parseInt(hunkMatch[2] ?? "1", 10);
      inHunk = true;
      rows.push({
        id: `h-${String(index)}`,
        kind: "hunk",
        oldLine: null,
        newLine: null,
        sigil: "⋮",
        text: line,
      });
      continue;
    }

    if (!inHunk) {
      if (line.trim().length === 0 && index === rawLines.length - 1) {
        continue;
      }
      rows.push({
        id: `m-${String(index)}`,
        kind: "meta",
        oldLine: null,
        newLine: null,
        sigil: " ",
        text: line,
      });
      continue;
    }

    if (line.startsWith("\\ No newline")) {
      rows.push({
        id: `m-${String(index)}`,
        kind: "meta",
        oldLine: null,
        newLine: null,
        sigil: "\\",
        text: line,
      });
      continue;
    }

    if (line.startsWith("+")) {
      rows.push({
        id: `a-${String(index)}-${String(newLine)}`,
        kind: "add",
        oldLine: null,
        newLine,
        sigil: "+",
        text: line.slice(1),
      });
      newLine += 1;
      continue;
    }

    if (line.startsWith("-")) {
      rows.push({
        id: `d-${String(index)}-${String(oldLine)}`,
        kind: "del",
        oldLine,
        newLine: null,
        sigil: "-",
        text: line.slice(1),
      });
      oldLine += 1;
      continue;
    }

    if (index === rawLines.length - 1 && line.length === 0) {
      continue;
    }

    const contextText = line.startsWith(" ") ? line.slice(1) : line;
    rows.push({
      id: `c-${String(index)}-${String(newLine)}`,
      kind: "context",
      oldLine,
      newLine,
      sigil: " ",
      text: contextText,
    });
    oldLine += 1;
    newLine += 1;
  }

  return rows;
}

export function formatIsoDateJa(iso: string | null): string {
  if (iso === null) {
    return "未設定";
  }
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) {
    return iso;
  }
  return new Date(ms).toLocaleDateString("ja-JP", {
    timeZone: "Asia/Tokyo",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
}

export function getStageBadgeClass(stage: MasteryStage): string {
  switch (stage) {
    case "mastered":
      return "wb-badge wb-badge-good";
    case "guided_2":
      return "wb-badge wb-badge-guided";
    case "guided_1":
      return "wb-badge wb-badge-guided";
    case "learned":
      return "wb-badge wb-badge-learn";
    case "unseen":
      return "wb-badge wb-badge-neutral";
  }
}

export function getModeBadgeClass(mode: SessionMode): string {
  switch (mode) {
    case "learn":
      return "wb-badge wb-badge-learn";
    case "guided":
      return "wb-badge wb-badge-guided";
    case "dojo":
      return "wb-badge wb-badge-dojo";
  }
}
