import { useEffect, useMemo, useState, type JSX } from "react";
import type { PatternLevel } from "../shared/types";
import { PatternCardView } from "./_components/PatternCardView";
import {
  LENS_LABELS,
  LEVEL_LABELS,
  STAGE_LABELS,
  getStageBadgeClass,
} from "./_components/types";
import type { Props } from "./atlas.server";

type LevelFilter = "all" | PatternLevel;

export default function AtlasPage(props: Props): JSX.Element {
  const [levelFilter, setLevelFilter] = useState<LevelFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string>(() => {
    if (
      props.initialPatternId !== null &&
      props.patterns.some((p) => p.id === props.initialPatternId)
    ) {
      return props.initialPatternId;
    }
    return props.patterns[0]?.id ?? "";
  });

  useEffect(() => {
    if (
      props.initialPatternId !== null &&
      props.patterns.some((p) => p.id === props.initialPatternId)
    ) {
      setSelectedId(props.initialPatternId);
    }
  }, [props.initialPatternId, props.patterns]);

  const filteredPatterns = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return props.patterns.filter((pattern) => {
      if (levelFilter !== "all" && pattern.level !== levelFilter) {
        return false;
      }
      if (q.length === 0) {
        return true;
      }
      const haystack = [
        pattern.id,
        pattern.title,
        pattern.summary,
        LENS_LABELS[pattern.lens],
        ...pattern.signal.diffTokens,
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [props.patterns, levelFilter, searchQuery]);

  const activePattern = useMemo(() => {
    return (
      filteredPatterns.find((p) => p.id === selectedId) ??
      filteredPatterns[0] ??
      props.patterns.find((p) => p.id === selectedId) ??
      props.patterns[0] ??
      null
    );
  }, [filteredPatterns, props.patterns, selectedId]);

  return (
    <div className="wb-stack-md">
      <section className="wb-filter-bar" aria-label="アンチパターン図鑑フィルタ">
        <div>
          <h1 className="wb-session-title">
            アンチパターン図鑑 ({props.patterns.length}パターン)
          </h1>
          <p className="wb-session-summary">
            4つの観点（AI Slop / 設計・責務境界 / セキュリティ / 仕様ドリフト）の判断基準と Worked Example を横断参照できます。
          </p>
        </div>

        <div className="wb-row-wrap">
          <div className="wb-tabs" role="tablist" aria-label="レベル別フィルタ">
            <button
              type="button"
              role="tab"
              aria-selected={levelFilter === "all"}
              className="wb-tab-btn"
              onClick={() => setLevelFilter("all")}
            >
              すべて ({props.patterns.length})
            </button>
            {([1, 2, 3, 4] as const).map((lvl) => (
              <button
                key={lvl}
                type="button"
                role="tab"
                aria-selected={levelFilter === lvl}
                className="wb-tab-btn"
                onClick={() => setLevelFilter(lvl)}
              >
                {LEVEL_LABELS[lvl]}
              </button>
            ))}
          </div>

          <input
            type="search"
            className="wb-input"
            style={{ width: "250px" }}
            value={searchQuery}
            placeholder="ID・キーワード・トークンで検索..."
            aria-label="パターン検索"
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>
      </section>

      <div className="wb-atlas-grid">
        <aside className="wb-atlas-list" aria-label="パターン一覧">
          {filteredPatterns.length === 0 ? (
            <div className="wb-banner wb-banner-warn">
              <span>検索条件に一致するパターンがありません。</span>
            </div>
          ) : (
            filteredPatterns.map((pattern) => {
              const isSelected = activePattern?.id === pattern.id;
              return (
                <button
                  key={pattern.id}
                  type="button"
                  className="wb-atlas-item"
                  aria-pressed={isSelected}
                  onClick={() => setSelectedId(pattern.id)}
                >
                  <div className="wb-row-between">
                    <span className="wb-row-wrap">
                      <span className="wb-badge wb-badge-mono">
                        {pattern.id}
                      </span>
                      <span className="wb-muted">
                        {LENS_LABELS[pattern.lens]}
                      </span>
                    </span>
                    <span className={getStageBadgeClass(pattern.mastery.stage)}>
                      {STAGE_LABELS[pattern.mastery.stage]}
                    </span>
                  </div>
                  <strong style={{ fontSize: "0.92rem" }}>
                    {pattern.title}
                  </strong>
                  <span className="wb-muted">{pattern.summary}</span>
                </button>
              );
            })
          )}
        </aside>

        <section className="wb-pane" aria-label="パターン詳細カード">
          <div className="wb-pane-body">
            {activePattern !== null ? (
              <PatternCardView pattern={activePattern} />
            ) : (
              <p className="wb-muted">パターンを選択してください。</p>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
