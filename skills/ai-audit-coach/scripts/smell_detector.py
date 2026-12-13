"""Deterministic diff smell scanner mapped to 100-pattern Atlas IDs (3-tier precision)."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Literal, Sequence

try:
    from .diff_triage import (
        API_PATH_RE,
        DOMAIN_PATH_RE,
        TEST_PATH_RE,
        UI_PATH_RE,
        DiffLine,
        ParsedDiffFile,
        TriagedFile,
    )
except ImportError:
    from diff_triage import (  # type: ignore[no-redef]
        API_PATH_RE,
        DOMAIN_PATH_RE,
        TEST_PATH_RE,
        UI_PATH_RE,
        DiffLine,
        ParsedDiffFile,
        TriagedFile,
    )

Severity = Literal["high", "medium", "low"]

# Only match actual comments (`//`, `#`, `/* ... */`) so identifiers like `metrics`
# or `analytics` in code NEVER bypass security or quality detectors.
_COMMENT_EXTRACT_RE = re.compile(
    r"(?:^|\s)//\s*(.+)$|(?:^|\s)#\s*(.+)$|/\*\s*(.+?)\s*\*/"
)
EXPLICIT_WAIVER_COMMENT_RE = re.compile(
    r"(?:audit-waiver:|intentionally\s+ignored)",
    re.IGNORECASE,
)
CATCH_WAIVER_COMMENT_RE = re.compile(
    r"(?:audit-waiver:|intentionally\s+ignored|fire-and-forget|\btelemetry\b)",
    re.IGNORECASE,
)

# L1-01: Empty catch & silent fallback catch
EMPTY_JS_CATCH_ONE_LINE_RE = re.compile(
    r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?://[^\n]*)?\s*\}"
)
SILENT_FALLBACK_CATCH_RE = re.compile(
    r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*return\s+(?:\[\s*\]|\{\s*\}|null|undefined|false|\"\"|''|0)\s*;?\s*\}"
)
JS_CATCH_START_RE = re.compile(r"\bcatch\s*(?:\(([^)]*)\))?\s*\{\s*$")
PY_EXCEPT_START_RE = re.compile(r"^(\s*)except(?:\s+[^:]+)?\s*:\s*(pass|\.\.\.)?\s*$")

# L1-06: Type-check bypass inside trust boundaries (non-test files)
TYPE_BYPASS_RE = re.compile(
    r"(?:\bas\s+any\b|@ts-ignore\b|@ts-nocheck\b|#\s*type:\s*ignore(?:\s*$|\s+#))"
)

# L1-07: Production defensive guards accommodating incomplete test mocks
MOCK_DEFENSIVE_GUARD_RE = re.compile(
    r"""typeof\s+[A-Za-z_$][\w$]*(?:(?:\?\.|\.)(?:classList|dataset|style|addEventListener|removeEventListener|querySelector|querySelectorAll|getElementById|setAttribute|getAttribute|appendChild|toggle|add|remove|contains|split|trim|slice)\b)+\s*[!=]==\s*['"]function['"]"""
)

# L1-08: Stringified code embedding / dynamic code execution bypassing typecheck & bundler
STRINGIFIED_CODE_OR_EVAL_RE = re.compile(
    r"(?:\bnew\s+Function\s*\(|(?:(?<![.$\w])|(?:window|globalThis)\.)eval\s*\(|\b(?:setTimeout|setInterval)\s*\(\s*['\"`])"
)

# L1-02: Paraphrasing comments (non-why comments)
COMMENT_LINE_RE = re.compile(r"^\s*(?://|#)\s*(.+)$")
WHY_COMMENT_RE = re.compile(
    r"(?:なぜ|理由|制約|回避|仕様|意図|注意|保証|不変|前提|because|why|workaround|"
    r"invariant|caveat|constraint|rfc\s*\d+|owasp|https?://|todo|fixme|note:|waiver)",
    re.IGNORECASE,
)
PARAPHRASE_COMMENT_RE = re.compile(
    r"^(?:"
    r"(?:increment|decrement|increase|decrease|add|set|get|fetch|load|return|check|loop|iterate|import|define|create|initialize|update)\b"
    r"|(?:カウンタ|ループ|結果|値|変数|配列|ユーザー|データ|セッション).{0,24}(?:増やす|減らす|返す|取得する|設定する|確認する|回す|作成する|初期化する|更新する)"
    r")",
    re.IGNORECASE,
)

# L1-03: Reinventing standard library utilities
MANUAL_QUERY_PARSE_RE = re.compile(r"\.split\(\s*['\"]&['\"]\s*\)")
JSON_DEEP_CLONE_RE = re.compile(r"JSON\.parse\(\s*JSON\.stringify\(")
MANUAL_DATE_PAD_RE = re.compile(
    r"\.getFullYear\(\).*(?:getMonth\(\)\s*\+\s*1).*padStart\("
)

# L1-04: Single-line pass-through wrappers
JS_PASSTHROUGH_FN_RE = re.compile(
    r"^\s*(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)\s*\{\s*return\s+(?:await\s+)?([A-Za-z_$][\w$.]*)\s*\(([^)]*)\)\s*;?\s*\}\s*$"
)
JS_PASSTHROUGH_ARROW_RE = re.compile(
    r"^\s*const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?\(([^)]*)\)\s*=>\s*(?:await\s+)?([A-Za-z_$][\w$.]*)\s*\(([^)]*)\)\s*;?\s*$"
)
PY_PASSTHROUGH_DEF_RE = re.compile(
    r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?:->\s*[^:]+)?:\s*return\s+(?:await\s+)?([A-Za-z_][\w.]*)\s*\(([^)]*)\)\s*$"
)

# L1-05: Deep control nesting (4+ levels)
CONTROL_FLOW_KEYWORD_RE = re.compile(r"^\s*(?:if|else\s+if|for|while|switch)\b")

# L1-15: .filter(Boolean) dropping legitimate 0 / "" boundary values
FILTER_BOOLEAN_RE = re.compile(r"\.filter\(\s*Boolean\s*\)")

# L1-16: .forEach(async ...) unawaited promises
FOREACH_ASYNC_RE = re.compile(r"\.forEach\(\s*async\b")

# L1-17: Quadratic O(N^2) spread inside .reduce()
REDUCE_SPREAD_RE = re.compile(
    r"\.reduce\(\s*\([^)]*\)\s*=>\s*(?:\(\s*\{\s*\.\.\.|\[?\s*\.\.\.)"
)

# L2-01: Direct SQL / DB mutation inside HTTP handlers or UI components
HANDLER_DB_RE = re.compile(
    r"(?:\b(?:SELECT\s+.+\s+FROM|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b"
    r"|\b(?:db|database|sqlite|d1)\.(?:prepare|exec|execute|insert|update|delete|run)\s*\()",
    re.IGNORECASE,
)

# L2-02: Derived state mirrored via useEffect + setState
USE_EFFECT_RE = re.compile(r"\buseEffect\s*\(")
SET_STATE_CALL_RE = re.compile(r"\bset[A-Z][A-Za-z0-9_]*\s*\(")
EFFECT_SIDE_EFFECT_WAIVER_RE = re.compile(
    r"(?:\bfetch\s*\(|\baddEventListener\s*\(|\bsubscribe\s*\(|\bsetInterval\s*\(|\bsetTimeout\s*\(|document\.|window\.)",
)

# L2-03: Deep cross-boundary relative imports / circular risk
DEEP_RELATIVE_IMPORT_RE = re.compile(
    r"""(?:from\s+['"]|import\s*\(\s*['"]|require\s*\(\s*['"])(?:\.\./){3,}"""
)

# L2-04: Framework / HTTP objects leaking into domain layer
HTTP_FRAMEWORK_LEAK_RE = re.compile(
    r"\b(?:req\.headers|req\.query|req\.params|res\.status|NextRequest|NextResponse|H3Event|c\.req\.)\b"
)

# L2-05: Re-throwing without error cause
JS_THROW_NEW_ERROR_RE = re.compile(r"\bthrow\s+new\s+(?:Error|TypeError|RuntimeError)\s*\(([^)]*)\)")
PY_RAISE_ERROR_RE = re.compile(r"^\s*raise\s+[A-Z][A-Za-z0-9_]*\s*\([^)]*\)\s*$")

# L3-01: IDOR (resource lookup by user-supplied id without owner/tenant predicate)
ID_PARAM_ACCESS_RE = re.compile(
    r"(?:params\.id|req\.params|query\.id|searchParams\.get\(\s*['\"]id['\"]\s*\)|event\.context\.params)"
)
OWNER_GUARD_RE = re.compile(
    r"(?:ownerId|owner_id|userId|user_id|tenantId|tenant_id|assertOwner|authorize|session\.user|currentUser)",
    re.IGNORECASE,
)

# L3-02: SSRF
FETCH_DYNAMIC_RE = re.compile(
    r"(?:\bfetch|\baxios\.(?:get|post|put|request)|\burllib\.request\.urlopen|\bhttp\.get|\brequests\.(?:get|post))\s*\(\s*([^)'\"`\s][^)]*)"
)
SSRF_USER_INPUT_RE = re.compile(
    r"(?:req\.|body\.|query\.|params\.|input\.|payload\.|targetUrl|webhookUrl|callbackUrl|remoteUrl|userUrl|url\b)",
    re.IGNORECASE,
)
SSRF_GUARD_RE = re.compile(
    r"(?:ALLOWED_HOSTS|allowlist|validate_local|isAllowedHost|isLocalhost|hostname\s*===|hostname\s+in\s+\{|new\s+URL\()",
    re.IGNORECASE,
)

# L3-03: Path traversal
PATH_JOIN_RE = re.compile(
    r"(?:path\.(?:join|resolve)\s*\(|os\.path\.join\s*\(|Path\s*\([^)]*\)\s*/)"
)
PATH_USER_INPUT_RE = re.compile(
    r"(?:req\.|params\.|query\.|body\.|filePath|filename|relativePath|targetPath|userPath|entryPath)",
    re.IGNORECASE,
)
PATH_CONTAINMENT_WAIVER_RE = re.compile(
    r"(?:realpath|is_relative_to|startsWith\s*\(\s*(?:base|root|resolved)|commonpath)",
    re.IGNORECASE,
)

# L3-04: SQL / Query Injection (strictly separated from L3-14 OS Command & L3-15 DOM XSS)
SQL_TEMPLATE_OR_CONCAT_RE = re.compile(
    r"(?:`[^`]*\b(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b[^`]*\$\{"
    r"|f['\"][^'\"]*\b(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b[^'\"]*\{[^}]+\}"
    r"|['\"][^'\"]*\b(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b[^'\"]*['\"]\s*\+)",
    re.IGNORECASE,
)

# L3-14: OS Command / Argument Injection
CMD_INJECTION_RE = re.compile(
    r"(?:\bshell\s*=\s*True\b|\bos\.system\s*\(|\bexecSync\s*\(\s*`[^`]*\$\{|\bchild_process\.exec\s*\()"
)

# L3-15: DOM XSS & dangerous HTML/URI sinks
XSS_RE = re.compile(
    r"(?:dangerouslySetInnerHTML|\.innerHTML\s*=|\.outerHTML\s*=|document\.write\s*\(|v-html\s*=)"
)

# L3-05: TOCTOU / Read-Modify-Write race condition
RMW_INCREMENT_RE = re.compile(r"\b(?:count|balance|credits|level|version|used)\s*\+\s*1\b")
ATOMIC_GUARD_WAIVER_RE = re.compile(
    r"(?:transaction|BEGIN\s+IMMEDIATE|FOR\s+UPDATE|WHERE\s+.+AND\s+|SET\s+\w+\s*=\s*\w+\s*\+\s*1)",
    re.IGNORECASE,
)

# L3-06: Stack trace / secret exposure
STACK_LEAK_RE = re.compile(
    r"(?:\b(?:err|error|e|ex)\.stack\b|\btraceback\.format_exc\s*\()"
)
SECRET_LOG_RE = re.compile(
    r"(?:console\.(?:log|error|warn|debug)|logger\.(?:info|error|warn|debug))\s*\([^)]*(?:password|secret|apiKey|api_key|authorization|bearer|accessToken|privateKey)",
    re.IGNORECASE,
)

# L4-01: Edge-case truncation (`0` / `""` dropped by `||`)
FALSY_DEFAULT_RE = re.compile(
    r"\b(?:timeout|limit|offset|count|index|score|retry|retries|port|interval|remaining|seconds|price|amount|page)\s*\|\|\s*[0-9A-Za-z_]+"
)

# L4-02: Tautological self-mocking tests
MOCK_RETURN_RE = re.compile(
    r"(?:\b(?:vi|jest)\.mock\s*\(|\bmockReturnValue\s*\(|\bmockResolvedValue\s*\(|\bunittest\.mock\.patch\s*\()"
)
MOCK_CALL_ASSERT_RE = re.compile(
    r"(?:expect\s*\(\s*(?:await\s+)?[A-Za-z_$][\w$]*Mock\w*\s*\(|assert\s+[A-Za-z_]\w*mock\w*\s*\()",
    re.IGNORECASE,
)

# L4-03: Weakened / skipped tests (Reward Hacking)
SKIPPED_TEST_RE = re.compile(
    r"(?:\b(?:test|it|describe)\.skip\s*\(|@unittest\.skip|@pytest\.mark\.skip|\bexpect\s*\(\s*true\s*\)\s*\.toBe\s*\(\s*true\s*\)|\bassert\s+True\b)"
)

# L4-07: Forced type casts on test fixtures causing real DB/API contract drift (resolved from L4-04 split)
TEST_MOCK_CAST_RE = re.compile(r"\bas\s+unknown\s+as\b|\bas\s+any\b")


@dataclass(frozen=True)
class SmellFinding:
    """One deterministic audit signal mapped to a Pattern Atlas ID."""

    pattern_id: str
    file: str
    start_line: int
    end_line: int
    signal_code: str
    matched_text: str
    explanation: str
    fix_suggestion: str
    severity: Severity

    def to_ground_truth_dict(self) -> dict[str, Any]:
        return {
            "patternId": self.pattern_id,
            "file": self.file,
            "startLine": self.start_line,
            "endLine": self.end_line,
            "explanation": self.explanation,
            "fixSuggestion": self.fix_suggestion,
        }


def _strip_param_types(params_str: str) -> list[str]:
    names: list[str] = []
    for raw in params_str.split(","):
        part = raw.strip()
        if not part:
            continue
        name = part.split(":", 1)[0].split("=", 1)[0].strip()
        if name.startswith("..."):
            name = name[3:].strip()
        names.append(name)
    return names


def _strip_arg_names(args_str: str) -> list[str]:
    args: list[str] = []
    for raw in args_str.split(","):
        part = raw.strip()
        if not part:
            continue
        if part.startswith("..."):
            part = part[3:].strip()
        args.append(part)
    return args


def _extract_comment_text(line: str) -> str:
    """Return comment text from `//`, `#`, or `/* */` on `line`, or empty string if none."""
    match = _COMMENT_EXTRACT_RE.search(line)
    if not match:
        return ""
    for group in match.groups():
        if group:
            return group.strip()
    return ""


def _has_waiver(line: str, prev_line: str = "") -> bool:
    """Check ONLY actual comments for explicit waiver directives (`audit-waiver:` / `intentionally ignored`)."""
    for candidate in (line, prev_line):
        comment = _extract_comment_text(candidate)
        if comment and EXPLICIT_WAIVER_COMMENT_RE.search(comment):
            return True
    return False


def _has_catch_waiver(
    line: str,
    prev_line: str = "",
    inner_comments: Sequence[str] = (),
) -> bool:
    """Check actual comments on or inside a catch/except block for explicit or telemetry waivers."""
    if _has_waiver(line, prev_line):
        return True
    for candidate in (line, prev_line, *inner_comments):
        comment = _extract_comment_text(candidate)
        if comment and CATCH_WAIVER_COMMENT_RE.search(comment):
            return True
    return False


def _indent_level(content: str) -> int:
    expanded = content.replace("\t", "    ")
    return len(expanded) - len(expanded.lstrip(" "))


def _scan_single_file(parsed: ParsedDiffFile) -> list[SmellFinding]:
    findings: list[SmellFinding] = []
    path = parsed.path
    is_test = bool(TEST_PATH_RE.search(path))
    is_api = bool(API_PATH_RE.search(path))
    is_ui = bool(UI_PATH_RE.search(path))
    is_domain = bool(DOMAIN_PATH_RE.search(path)) and not is_api and not is_ui and not is_test

    for hunk in parsed.hunks:
        new_lines = hunk.new_lines
        hunk_text = "\n".join(line.content for line in new_lines)
        added_indices = [idx for idx, dl in enumerate(new_lines) if dl.kind == "added"]
        if not added_indices:
            continue

        for pos_idx in added_indices:
            dl = new_lines[pos_idx]
            text = dl.content
            prev_text = new_lines[pos_idx - 1].content if pos_idx > 0 else ""
            next_dl: DiffLine | None = (
                new_lines[pos_idx + 1] if pos_idx + 1 < len(new_lines) else None
            )
            waived = _has_waiver(text, prev_text)
            catch_waived = _has_catch_waiver(text, prev_text)

            # --- L1-01: Empty catch & silent fallback catch ---
            if not catch_waived:
                if EMPTY_JS_CATCH_ONE_LINE_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-01",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="EMPTY_CATCH",
                            matched_text=text.strip(),
                            explanation="空の catch ブロックにより例外が握りつぶされ、障害原因が呼び出し元へ伝わらなくなっています。",
                            fix_suggestion="捕捉が必要な境界だけを対象とし、原因付きで再送出するか明示的なエラー結果型を返してください。",
                            severity="high",
                        )
                    )
                elif SILENT_FALLBACK_CATCH_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-01",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="SILENT_FALLBACK_CATCH",
                            matched_text=text.strip(),
                            explanation="catch 節で根拠なく空値・フォールバック値を返しており、障害と正常な空結果が区別できなくなります。",
                            fix_suggestion="例外を正常値にすり替えず、呼び出し元が異常系として処理できるエラー契約へ変更してください。",
                            severity="high",
                        )
                    )
                elif JS_CATCH_START_RE.search(text):
                    body_lines: list[DiffLine] = []
                    block_comments: list[str] = []
                    closing_line = dl.line_number
                    for look in range(pos_idx + 1, min(len(new_lines), pos_idx + 6)):
                        candidate = new_lines[look]
                        stripped = candidate.content.strip()
                        if stripped == "}":
                            closing_line = candidate.line_number
                            break
                        if stripped.startswith("//") or stripped.startswith("/*"):
                            block_comments.append(candidate.content)
                        elif stripped:
                            body_lines.append(candidate)
                    else:
                        closing_line = dl.line_number

                    if closing_line > dl.line_number and not _has_catch_waiver(
                        text, prev_text, block_comments
                    ):
                        if not body_lines:
                            findings.append(
                                SmellFinding(
                                    pattern_id="L1-01",
                                    file=path,
                                    start_line=dl.line_number,
                                    end_line=closing_line,
                                    signal_code="EMPTY_CATCH_BLOCK",
                                    matched_text=text.strip(),
                                    explanation="複数行の空 catch ブロックが例外を無言で破棄しています。",
                                    fix_suggestion="不要な try/catch を外すか、原因コンテキストを保持したエラーへ変換して送出してください。",
                                    severity="high",
                                )
                            )
                        elif len(body_lines) == 1 and re.match(
                            r"^return\s+(?:\[\s*\]|\{\s*\}|null|undefined|false|\"\"|''|0)\s*;?$",
                            body_lines[0].content.strip(),
                        ):
                            findings.append(
                                SmellFinding(
                                    pattern_id="L1-01",
                                    file=path,
                                    start_line=dl.line_number,
                                    end_line=closing_line,
                                    signal_code="SILENT_RETURN_CATCH_BLOCK",
                                    matched_text=body_lines[0].content.strip(),
                                    explanation="例外捕捉後に空のフォールバック値を返しており、障害がサイレントに隠蔽されています。",
                                    fix_suggestion="障害と正常な空データを混同せず、上位レイヤーで適切にエラーハンドリングしてください。",
                                    severity="high",
                                )
                            )
                        elif (
                            len(body_lines) == 1
                            and JS_THROW_NEW_ERROR_RE.search(body_lines[0].content)
                            and "cause" not in body_lines[0].content
                        ):
                            # L2-05: rethrowing without cause
                            m_err = JS_CATCH_START_RE.search(text)
                            err_var = (m_err.group(1) or "").strip() if m_err else ""
                            if not err_var or err_var not in body_lines[0].content:
                                findings.append(
                                    SmellFinding(
                                        pattern_id="L2-05",
                                        file=path,
                                        start_line=dl.line_number,
                                        end_line=closing_line,
                                        signal_code="RETHROW_WITHOUT_CAUSE",
                                        matched_text=body_lines[0].content.strip(),
                                        explanation="元の例外コンテキスト（cause）を捨てて新しい Error を投げ直しているため、原因追跡が困難になります。",
                                        fix_suggestion="new Error('...', { cause: err }) のように元例外を cause に保持して再送出してください。",
                                        severity="medium",
                                    )
                                )

                m_py_exc = PY_EXCEPT_START_RE.match(text)
                if m_py_exc:
                    if m_py_exc.group(2) in {"pass", "..."}:
                        findings.append(
                            SmellFinding(
                                pattern_id="L1-01",
                                file=path,
                                start_line=dl.line_number,
                                end_line=dl.line_number,
                                signal_code="PYTHON_SILENT_EXCEPT",
                                matched_text=text.strip(),
                                explanation="Python の except 節で pass しており、例外が握りつぶされています。",
                                fix_suggestion="捕捉対象を最小限の具体例外に絞り、ログ記録または `raise ... from exc` で伝播してください。",
                                severity="high",
                            )
                        )
                    elif next_dl is not None and not _has_catch_waiver(
                        text, prev_text, (next_dl.content,)
                    ):
                        next_stripped = next_dl.content.strip()
                        if next_stripped in {"pass", "..."}:
                            findings.append(
                                SmellFinding(
                                    pattern_id="L1-01",
                                    file=path,
                                    start_line=dl.line_number,
                                    end_line=next_dl.line_number,
                                    signal_code="PYTHON_SILENT_EXCEPT_BLOCK",
                                    matched_text=f"{text.strip()} / {next_stripped}",
                                    explanation="except ブロックが pass のみで例外を無言破棄しています。",
                                    fix_suggestion="回復可能な具体例外のみを扱い、原因を保持したエラー送出または明示的フォールバック契約にしてください。",
                                    severity="high",
                                )
                            )
                        elif PY_RAISE_ERROR_RE.match(next_dl.content) and " from " not in next_dl.content:
                            findings.append(
                                SmellFinding(
                                    pattern_id="L2-05",
                                    file=path,
                                    start_line=dl.line_number,
                                    end_line=next_dl.line_number,
                                    signal_code="PYTHON_RAISE_WITHOUT_FROM",
                                    matched_text=next_stripped,
                                    explanation="except 内で `from exc` を付けずに例外を再送出しており、原因チェーンが欠落します。",
                                    fix_suggestion="`raise CustomError('...') from exc` として元の例外コンテキストを連鎖させてください。",
                                    severity="medium",
                                )
                            )

            # --- L1-06 / L1-07 / L1-08: Type bypass, mock-accommodating guards, stringified code/eval ---
            if not waived and not is_test:
                if TYPE_BYPASS_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-06",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="TYPE_BYPASS",
                            matched_text=text.strip(),
                            explanation="as any や型検査無視ディレクティブにより信頼境界内の静的型保証が無効化されています。",
                            fix_suggestion="入力境界では unknown + 実行時バリデーション（Zod 等）で型を絞り込み、型検査バイパスを除去してください。",
                            severity="medium",
                        )
                    )
                if MOCK_DEFENSIVE_GUARD_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-07",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="MOCK_DEFENSIVE_GUARD",
                            matched_text=text.strip(),
                            explanation="標準型・実DOMで必ず存在するメソッドへの typeof 存在判定が本番コードへ混入しています（不完全なテストモックへの迎合）。",
                            fix_suggestion="本番コードから不要な存在ガードを除去し、テスト側で標準準拠の DOM / フィクスチャを用意してください。",
                            severity="medium",
                        )
                    )
                if STRINGIFIED_CODE_OR_EVAL_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-08",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="STRINGIFIED_CODE_OR_EVAL",
                            matched_text=text.strip(),
                            explanation="new Function / eval / 文字列タイマーにより型検査・バンドラ・CSP を素通りする動的コード実行が行われています。",
                            fix_suggestion="文字列化コードを廃止し、型検査とバンドル対象に含まれる通常のモジュール関数・宣言的ディスパッチへ置き換えてください。",
                            severity="high",
                        )
                    )

            # --- L1-02: Paraphrasing comments ---
            m_comment = COMMENT_LINE_RE.match(text)
            if m_comment and not waived:
                comment_body = m_comment.group(1).strip()
                if (
                    comment_body
                    and not WHY_COMMENT_RE.search(comment_body)
                    and PARAPHRASE_COMMENT_RE.search(comment_body)
                ):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-02",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="PARAPHRASE_COMMENT",
                            matched_text=text.strip(),
                            explanation="直後のコードが何をしているかをそのまま言い換えただけのコメントで、保守時に陳腐化しやすいノイズです。",
                            fix_suggestion="コードで自明な What の説明コメントは削除し、制約や設計理由（Why）だけを残してください。",
                            severity="low",
                        )
                    )

            # --- L1-03: Reinventing standard library ---
            if not waived and (
                MANUAL_QUERY_PARSE_RE.search(text)
                or JSON_DEEP_CLONE_RE.search(text)
                or MANUAL_DATE_PAD_RE.search(text)
            ):
                findings.append(
                    SmellFinding(
                        pattern_id="L1-03",
                        file=path,
                        start_line=dl.line_number,
                        end_line=dl.line_number,
                        signal_code="STDLIB_REINVENTION",
                        matched_text=text.strip(),
                        explanation="標準API（URLSearchParams / structuredClone / Intl・toISOString 等）で安全に処理できる操作を手動再実装しています。",
                        fix_suggestion="エッジケースやエンコード漏れを防ぐため、言語標準ライブラリまたは既存ユーティリティへ置き換えてください。",
                        severity="low",
                    )
                )

            # --- L1-04: Thin pass-through wrapper ---
            if not waived and not is_test:
                for rx in (JS_PASSTHROUGH_FN_RE, JS_PASSTHROUGH_ARROW_RE, PY_PASSTHROUGH_DEF_RE):
                    m_wrap = rx.match(text)
                    if m_wrap:
                        params = _strip_param_types(m_wrap.group(2))
                        args = _strip_arg_names(m_wrap.group(4))
                        if params and params == args and m_wrap.group(1) != m_wrap.group(3):
                            findings.append(
                                SmellFinding(
                                    pattern_id="L1-04",
                                    file=path,
                                    start_line=dl.line_number,
                                    end_line=dl.line_number,
                                    signal_code="PASS_THROUGH_WRAPPER",
                                    matched_text=text.strip(),
                                    explanation="引数を変換せずそのまま別関数へ横流しするだけの薄いラッパー関数が追加されています。",
                                    fix_suggestion="独自の抽象境界・検証・公開契約を持たないなら、呼び出し元から対象関数を直接呼び出してください。",
                                    severity="low",
                                )
                            )
                            break

            # --- L1-05 (deep nesting) & L1-15 / L1-16 / L1-17 (orthogonal loop/idiom defects) ---
            if not waived:
                if FILTER_BOOLEAN_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-15",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="FILTER_BOOLEAN",
                            matched_text=text.strip(),
                            explanation=".filter(Boolean) は 0 や空文字 '' などの正当な falsy 値まで黙って除外し、型絞り込みも効きません。",
                            fix_suggestion=".filter((x): x is T => x != null) のように nullish 判定を明示する型述語へ置き換えてください。",
                            severity="medium",
                        )
                    )
                if FOREACH_ASYNC_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-16",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="FOREACH_ASYNC",
                            matched_text=text.strip(),
                            explanation=".forEach(async ...) は生成された Promise を待機せず、例外の取りこぼしや順序崩壊を招きます。",
                            fix_suggestion="直列実行が必要なら `for (const item of items) { await ... }` を使い、並列可能なら上限制御付き Promise.all を使ってください。",
                            severity="high",
                        )
                    )
                if REDUCE_SPREAD_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L1-17",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="REDUCE_SPREAD_QUADRATIC",
                            matched_text=text.strip(),
                            explanation="reduce 内で毎回スプレッドコピーを行っており、入力サイズに対して O(N^2) の計算量劣化を起こします。",
                            fix_suggestion="Map / Object.fromEntries または通常の for...of ループによる線形 O(N) 構築へ書き換えてください。",
                            severity="medium",
                        )
                    )
                if CONTROL_FLOW_KEYWORD_RE.match(text) and _indent_level(text) >= 16:
                    # Respect code-slop Exception #1/#4: ignore simple serial await / early break loops
                    is_serial_await_for = bool(
                        re.match(r"^\s*for\b", text)
                        and next_dl is not None
                        and "await " in next_dl.content
                    )
                    if not is_serial_await_for:
                        findings.append(
                            SmellFinding(
                                pattern_id="L1-05",
                                file=path,
                                start_line=dl.line_number,
                                end_line=dl.line_number,
                                signal_code="DEEP_NESTING",
                                matched_text=text.strip(),
                                explanation="4段以上の深い制御ネストにより分岐条件の追跡と境界値検証が困難になっています。",
                                fix_suggestion="ガード節による早期 return で制御フローを平坦化してください。",
                                severity="low",
                            )
                        )

            # --- L2-01: Business logic / direct DB mutation inside API handlers or UI ---
            if (is_api or is_ui) and not is_test and not waived:
                if HANDLER_DB_RE.search(text) and not SQL_TEMPLATE_OR_CONCAT_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L2-01",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="HANDLER_DB_LEAK",
                            matched_text=text.strip(),
                            explanation="HTTPハンドラまたはUI層に直接DB操作・SQLが記述されており、層責務の分離と単体テスト容易性が損なわれています。",
                            fix_suggestion="永続化と業務ルールを domain/repository モジュールへ切り出し、ハンドラは入力検証とレスポンス変換に徹してください。",
                            severity="medium",
                        )
                    )

            # --- L2-02: Derived state mirrored in React useEffect ---
            if is_ui and not is_test and not waived and USE_EFFECT_RE.search(text):
                window_lines = new_lines[pos_idx : min(len(new_lines), pos_idx + 8)]
                window_text = "\n".join(item.content for item in window_lines)
                if SET_STATE_CALL_RE.search(window_text) and not EFFECT_SIDE_EFFECT_WAIVER_RE.search(window_text):
                    end_line = window_lines[-1].line_number
                    findings.append(
                        SmellFinding(
                            pattern_id="L2-02",
                            file=path,
                            start_line=dl.line_number,
                            end_line=end_line,
                            signal_code="USE_EFFECT_DERIVED_STATE",
                            matched_text=text.strip(),
                            explanation="useEffect 内で別の状態や props から派生値を setState しており、状態の二重管理（SSoT 違反）と不要な再描画を招きます。",
                            fix_suggestion="派生状態は useState + useEffect に保持せず、レンダリング中の純粋な計算値として単一ソースから導出してください。",
                            severity="medium",
                        )
                    )

            # --- L2-03: Deep relative cross-module coupling ---
            if not is_test and not waived and DEEP_RELATIVE_IMPORT_RE.search(text):
                findings.append(
                    SmellFinding(
                        pattern_id="L2-03",
                        file=path,
                        start_line=dl.line_number,
                        end_line=dl.line_number,
                        signal_code="DEEP_CROSS_MODULE_IMPORT",
                        matched_text=text.strip(),
                        explanation="複数階層を遡る相対インポートによりモジュール境界が崩れ、循環依存や変更波及の肥大化リスクが高まります。",
                        fix_suggestion="依存方向を一方向に整理し、公開エントリポイントまたは共有インターフェース経由で参照してください。",
                        severity="low",
                    )
                )

            # --- L2-04: Framework/HTTP types leaking into domain layer ---
            if is_domain and not waived and HTTP_FRAMEWORK_LEAK_RE.search(text):
                findings.append(
                    SmellFinding(
                        pattern_id="L2-04",
                        file=path,
                        start_line=dl.line_number,
                        end_line=dl.line_number,
                        signal_code="INFRA_LEAK_IN_DOMAIN",
                        matched_text=text.strip(),
                        explanation="ドメイン層が HTTP リクエスト/レスポンス等のフレームワーク固有オブジェクトへ直接依存しています。",
                        fix_suggestion="ハンドラ境界で純粋なドメイン型へ変換してからドメイン関数へ渡すアダプタ境界を設けてください。",
                        severity="medium",
                    )
                )

            # --- L3-01: IDOR (lookup/update by id param without owner check) ---
            if is_api and not is_test and not waived:
                if ID_PARAM_ACCESS_RE.search(text) and not OWNER_GUARD_RE.search(hunk_text):
                    if HANDLER_DB_RE.search(hunk_text) or "WHERE id" in hunk_text or "findById" in hunk_text:
                        findings.append(
                            SmellFinding(
                                pattern_id="L3-01",
                                file=path,
                                start_line=dl.line_number,
                                end_line=dl.line_number,
                                signal_code="MISSING_OBJECT_AUTHZ_IDOR",
                                matched_text=text.strip(),
                                explanation="リクエスト由来のリソース ID でデータ取得・更新を行っていますが、所有者・テナント単位の認可条件が欠落しています（IDOR）。",
                                fix_suggestion="認証済みユーザー ID と対象リソースの所有者一致をクエリ条件または認可ガードで必ず検証してください。",
                                severity="high",
                            )
                        )

            # --- L3-02: SSRF ---
            if not is_test and not waived:
                m_fetch = FETCH_DYNAMIC_RE.search(text)
                if m_fetch and SSRF_USER_INPUT_RE.search(m_fetch.group(1)):
                    if not SSRF_GUARD_RE.search(hunk_text):
                        findings.append(
                            SmellFinding(
                                pattern_id="L3-02",
                                file=path,
                                start_line=dl.line_number,
                                end_line=dl.line_number,
                                signal_code="UNVALIDATED_OUTBOUND_URL_SSRF",
                                matched_text=text.strip(),
                                explanation="外部入力由来の URL を許可ホスト検証なしで送信しており、内部ネットワークやメタデータ基盤への SSRF を許す恐れがあります。",
                                fix_suggestion="スキーム・許可ホストの厳格な allowlist 検証と、リダイレクト先での再検証を実装してください。",
                                severity="high",
                            )
                        )

            # --- L3-03: Path traversal ---
            if not is_test and not waived:
                if PATH_JOIN_RE.search(text) and PATH_USER_INPUT_RE.search(text):
                    if not PATH_CONTAINMENT_WAIVER_RE.search(hunk_text):
                        findings.append(
                            SmellFinding(
                                pattern_id="L3-03",
                                file=path,
                                start_line=dl.line_number,
                                end_line=dl.line_number,
                                signal_code="UNGUARDED_PATH_JOIN",
                                matched_text=text.strip(),
                                explanation="ユーザー由来パスを path.join 等で結合しており、`../` やシンボリックリンク経由のパストラバーサルを防げていません。",
                                fix_suggestion="realpath / resolve 後のパスが許可ベースディレクトリ配下にあることを startsWith / is_relative_to で検証してください。",
                                severity="high",
                            )
                        )

            # --- L3-04 (SQLi) / L3-14 (OS Command Injection) / L3-15 (DOM XSS) ---
            if not is_test and not waived:
                if SQL_TEMPLATE_OR_CONCAT_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L3-04",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="SQL_STRING_INTERPOLATION",
                            matched_text=text.strip(),
                            explanation="SQL 文へ文字列結合・テンプレート展開で値を埋め込んでおり、SQL インジェクション脆弱性になります。",
                            fix_suggestion="プレースホルダとバインドパラメータを用いたプリペアドステートメントへ書き換えてください。",
                            severity="high",
                        )
                    )
                if CMD_INJECTION_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L3-14",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="COMMAND_INJECTION_SINK",
                            matched_text=text.strip(),
                            explanation="シェル展開を伴うコマンド実行（shell=True / execSync 文字列連結等）により OS コマンドインジェクションの危険があります。",
                            fix_suggestion="引数配列による実行（subprocess.run([...], shell=False) / execFile）へ変更し、入力値と先頭ハイフン引数を厳格に検証してください。",
                            severity="high",
                        )
                    )
                if XSS_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L3-15",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="DOM_XSS_SINK",
                            matched_text=text.strip(),
                            explanation="未サニタイズの HTML 挿入シンク（dangerouslySetInnerHTML / innerHTML 等）が使われており DOM XSS の危険があります。",
                            fix_suggestion="通常のテキストノード描画または厳格なサニタイザ・構造化コンポーネント描画へ置き換えてください。",
                            severity="high",
                        )
                    )

            # --- L3-05: TOCTOU / Read-Modify-Write race condition ---
            if not is_test and not waived:
                if RMW_INCREMENT_RE.search(text) and (
                    "UPDATE" in hunk_text.upper() or ".update(" in hunk_text
                ):
                    if not ATOMIC_GUARD_WAIVER_RE.search(hunk_text):
                        findings.append(
                            SmellFinding(
                                pattern_id="L3-05",
                                file=path,
                                start_line=dl.line_number,
                                end_line=dl.line_number,
                                signal_code="TOCTOU_READ_MODIFY_WRITE",
                                matched_text=text.strip(),
                                explanation="読み取った現在値にアプリ側で +1 して書き戻しており、並列リクエスト時に更新ロストや上限超過（TOCTOU）が起きます。",
                                fix_suggestion="条件付き原子 UPDATE（WHERE ガード + DB 側インクリメント）またはトランザクションで排他制御してください。",
                                severity="high",
                            )
                        )

            # --- L3-06: Stack trace / secret leakage ---
            if not is_test and not waived:
                if STACK_LEAK_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L3-06",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="STACK_TRACE_EXPOSURE",
                            matched_text=text.strip(),
                            explanation="内部スタックトレースをレスポンスや出力へ露出しており、内部構造やファイルパス漏洩の原因になります。",
                            fix_suggestion="クライアントにはサニタイズ済みのエラーコードと汎用メッセージだけを返し、詳細はサーバーログへ隔離してください。",
                            severity="high",
                        )
                    )
                if SECRET_LOG_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L3-06",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="SECRET_IN_LOG",
                            matched_text=text.strip(),
                            explanation="パスワード・トークン等の機密情報を含む変数をログへ直接出力しています。",
                            fix_suggestion="機密フィールドはログ出力対象から除外するかマスク処理（redaction）を通してください。",
                            severity="high",
                        )
                    )

            # --- L4-01: Edge-case truncation (`0` / `""` via `||`) ---
            if not waived and FALSY_DEFAULT_RE.search(text):
                findings.append(
                    SmellFinding(
                        pattern_id="L4-01",
                        file=path,
                        start_line=dl.line_number,
                        end_line=dl.line_number,
                        signal_code="FALSY_OR_DEFAULT_TRUNCATION",
                        matched_text=text.strip(),
                        explanation="論理和 `||` で既定値を当てているため、正当な境界値 `0` や `""` が既定値で上書きされます。",
                        fix_suggestion="null / undefined のみ既定値を適用する Nullish Coalescing（`??`）へ置き換え、0 の境界テストを追加してください。",
                        severity="medium",
                    )
                )

            # --- L4-02 / L4-03 / L4-07: Test-file smells ---
            if is_test and not waived:
                if MOCK_CALL_ASSERT_RE.search(text) or (
                    MOCK_RETURN_RE.search(text)
                    and next_dl is not None
                    and ("toBe(" in next_dl.content or "toEqual(" in next_dl.content)
                    and "mock" in next_dl.content.lower()
                ):
                    findings.append(
                        SmellFinding(
                            pattern_id="L4-02",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="TAUTOLOGICAL_SELF_MOCK",
                            matched_text=text.strip(),
                            explanation="テスト対象関数やモック自身の戻り値をそのまま検証するトートロジーテストになっており、実装のバグを検知できません。",
                            fix_suggestion="テスト対象の本物ロジックを実行し、外部境界（DB/HTTP）だけを最小限のスタブに留めて振る舞いを検証してください。",
                            severity="high",
                        )
                    )
                if SKIPPED_TEST_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L4-03",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="SKIPPED_OR_HOLLOW_ASSERTION",
                            matched_text=text.strip(),
                            explanation="テストのスキップや常に真となる形骸化アサーションにより、回帰バグ検出が機能していません。",
                            fix_suggestion="スキップを外し、期待仕様に基づく具体的な戻り値・副作用・例外検証へ書き直してください。",
                            severity="high",
                        )
                    )
                if TEST_MOCK_CAST_RE.search(text):
                    findings.append(
                        SmellFinding(
                            pattern_id="L4-07",
                            file=path,
                            start_line=dl.line_number,
                            end_line=dl.line_number,
                            signal_code="FORCED_MOCK_TYPE_CAST",
                            matched_text=text.strip(),
                            explanation="テスト用フィクスチャに `as unknown as` / `as any` を強制しており、実スキーマやAPI契約の破壊変更を見逃します。",
                            fix_suggestion="実スキーマ・公開型に完全準拠したファクトリ関数からテストデータを生成してください。",
                            severity="medium",
                        )
                    )

    # Deduplicate same (pattern_id, file, start_line)
    seen: set[tuple[str, str, int]] = set()
    unique: list[SmellFinding] = []
    for item in findings:
        key = (item.pattern_id, item.file, item.start_line)
        if key not in seen:
            seen.add(key)
            unique.append(item)

    severity_rank = {"high": 0, "medium": 1, "low": 2}
    unique.sort(key=lambda f: (severity_rank[f.severity], f.pattern_id, f.file, f.start_line))
    return unique


def scan_diff_files(
    files: Sequence[ParsedDiffFile | TriagedFile],
    *,
    critical_only: bool = True,
) -> list[SmellFinding]:
    """Scan parsed or triaged diff files for deterministic Pattern Atlas smells."""
    all_findings: list[SmellFinding] = []
    for item in files:
        if isinstance(item, TriagedFile):
            if critical_only and item.importance != "critical":
                continue
            parsed = item.parsed
        else:
            parsed = item
        if parsed.is_binary or parsed.is_deleted:
            continue
        all_findings.extend(_scan_single_file(parsed))

    severity_rank = {"high": 0, "medium": 1, "low": 2}
    all_findings.sort(
        key=lambda f: (severity_rank[f.severity], f.pattern_id, f.file, f.start_line)
    )
    return all_findings
