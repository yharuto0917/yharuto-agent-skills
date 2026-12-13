import { useEffect, useMemo, useRef, useState, type JSX } from "react";
import type {
  PatternCluster,
  PatternLevel,
  PatternTier,
  PatternTrack,
  PatternWithMastery,
} from "../shared/types";
import { PatternCardView } from "./_components/PatternCardView";
import {
  CLUSTERS_BY_LEVEL,
  CLUSTER_LABELS,
  LENS_LABELS,
  LEVEL_LABELS,
  STAGE_LABELS,
  TIER_LABELS,
  TRACK_LABELS,
  getStageBadgeClass,
  matchesPatternQuery,
} from "./_components/types";
import type { Props } from "./atlas.server";

type LevelFilter = "all" | PatternLevel;
type TierFilter = "all" | PatternTier;
type ClusterFilter = "all" | PatternCluster;
type TrackFilter = "all" | PatternTrack;
type StageBucketFilter = "all" | "unseen" | "in_progress" | "mastered";

function matchesStageBucket(
  stage: PatternWithMastery["mastery"]["stage"],
  bucket: StageBucketFilter,
): boolean {
  if (bucket === "all") {
    return true;
  }
  if (bucket === "unseen") {
    return stage === "unseen";
  }
  if (bucket === "mastered") {
    return stage === "mastered";
  }
  return (
    stage === "learned" || stage === "guided_1" || stage === "guided_2"
  );
}

export default function AtlasPage(props: Props): JSX.Element {
  const [levelFilter, setLevelFilter] = useState<LevelFilter>("all");
  const [tierFilter, setTierFilter] = useState<TierFilter>("all");
  const [clusterFilter, setClusterFilter] = useState<ClusterFilter>("all");
  const [trackFilter, setTrackFilter] = useState<TrackFilter>("all");
  const [stageFilter, setStageFilter] = useState<StageBucketFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const detailPaneRef = useRef<HTMLElement | null>(null);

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

  const levelCounts = useMemo(() => {
    const counts: Record<PatternLevel, number> = { 1: 0, 2: 0, 3: 0, 4: 0 };
    for (const p of props.patterns) {
      counts[p.level] += 1;
    }
    return counts;
  }, [props.patterns]);

  const handleSelectLevel = (nextLevel: LevelFilter): void => {
    setLevelFilter(nextLevel);
    if (
      nextLevel !== "all" &&
      clusterFilter !== "all" &&
      !CLUSTERS_BY_LEVEL[nextLevel].includes(clusterFilter)
    ) {
      setClusterFilter("all");
    }
  };

  const hasActiveFilters =
    levelFilter !== "all" ||
    tierFilter !== "all" ||
    clusterFilter !== "all" ||
    trackFilter !== "all" ||
    stageFilter !== "all" ||
    searchQuery.trim().length > 0;

  const resetAllFilters = (): void => {
    setLevelFilter("all");
    setTierFilter("all");
    setClusterFilter("all");
    setTrackFilter("all");
    setStageFilter("all");
    setSearchQuery("");
  };

  const filteredPatterns = useMemo(() => {
    return props.patterns.filter((pattern) => {
      if (levelFilter !== "all" && pattern.level !== levelFilter) {
        return false;
      }
      const effectiveTier: PatternTier = pattern.tier ?? "core";
      if (tierFilter !== "all" && effectiveTier !== tierFilter) {
        return false;
      }
      if (clusterFilter !== "all" && pattern.cluster !== clusterFilter) {
        return false;
      }
      const effectiveTrack: PatternTrack = pattern.track ?? "core";
      if (trackFilter !== "all" && effectiveTrack !== trackFilter) {
        return false;
      }
      if (!matchesStageBucket(pattern.mastery.stage, stageFilter)) {
        return false;
      }
      return matchesPatternQuery(pattern, searchQuery);
    });
  }, [
    props.patterns,
    levelFilter,
    tierFilter,
    clusterFilter,
    trackFilter,
    stageFilter,
    searchQuery,
  ]);

  const activePattern = useMemo(() => {
    return (
      filteredPatterns.find((p) => p.id === selectedId) ??
      filteredPatterns[0] ??
      props.patterns.find((p) => p.id === selectedId) ??
      props.patterns[0] ??
      null
    );
  }, [filteredPatterns, props.patterns, selectedId]);

  const handleSelectPattern = (patternId: string): void => {
    setSelectedId(patternId);
    detailPaneRef.current?.scrollTo({ top: 0, behavior: "auto" });
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("pattern", patternId);
      window.history.replaceState(null, "", url.toString());
    }
  };

  return (
    <div className="wb-stack-md">
      <section className="wb-filter-bar wb-atlas-filter-card" aria-label="アンチパターン図鑑フィルタ">
        <div className="wb-row-between" style={{ width: "100%" }}>
          <div>
            <h1 className="wb-session-title">
              アンチパターン図鑑 ({props.patterns.length}パターン)
            </h1>
            <p className="wb-session-summary">
              4つの観点（AI Slop / 設計・責務境界 / セキュリティ / 仕様ドリフト）× クラスタ・Tier 別の判断基準と Worked Example を横断参照できます。
            </p>
          </div>

          <div className="wb-row-wrap">
            <span className="wb-badge wb-badge-mono">
              表示 {filteredPatterns.length} / {props.patterns.length} 件
            </span>
            {hasActiveFilters && (
              <button
                type="button"
                className="wb-btn wb-btn-sm"
                onClick={resetAllFilters}
              >
                条件リセット
              </button>
            )}
          </div>
        </div>

        <div className="wb-atlas-filters">
          <div className="wb-tabs" role="tablist" aria-label="レベル別フィルタ">
            <button
              type="button"
              role="tab"
              aria-selected={levelFilter === "all"}
              className="wb-tab-btn"
              onClick={() => handleSelectLevel("all")}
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
                onClick={() => handleSelectLevel(lvl)}
              >
                {LEVEL_LABELS[lvl]} ({levelCounts[lvl]})
              </button>
            ))}
          </div>

          <div className="wb-picker-row">
            <div className="wb-pill-group" role="group" aria-label="Tier フィルタ">
              <button
                type="button"
                className="wb-pill-btn"
                aria-pressed={tierFilter === "all"}
                onClick={() => setTierFilter("all")}
              >
                Tier: すべて
              </button>
              <button
                type="button"
                className="wb-pill-btn"
                aria-pressed={tierFilter === "core"}
                onClick={() => setTierFilter("core")}
              >
                Core 必修
              </button>
              <button
                type="button"
                className="wb-pill-btn"
                aria-pressed={tierFilter === "specialized"}
                onClick={() => setTierFilter("specialized")}
              >
                Specialized 特化
              </button>
            </div>

            <select
              className="wb-select wb-filter-select"
              value={clusterFilter}
              aria-label="クラスタフィルタ"
              onChange={(e) =>
                setClusterFilter(e.target.value as ClusterFilter)
              }
            >
              <option value="all">クラスタ: すべて</option>
              {(levelFilter === "all"
                ? ([1, 2, 3, 4] as const)
                : ([levelFilter] as const)
              ).map((lvl) => (
                <optgroup key={lvl} label={LEVEL_LABELS[lvl]}>
                  {CLUSTERS_BY_LEVEL[lvl].map((clusterId) => (
                    <option key={clusterId} value={clusterId}>
                      {CLUSTER_LABELS[clusterId]}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>

            <select
              className="wb-select wb-filter-select"
              value={trackFilter}
              aria-label="トラックフィルタ"
              onChange={(e) => setTrackFilter(e.target.value as TrackFilter)}
            >
              <option value="all">トラック: すべて</option>
              {(
                [
                  "core",
                  "frontend",
                  "backend-db",
                  "runtime",
                  "supply-chain",
                ] as const
              ).map((trk) => (
                <option key={trk} value={trk}>
                  {TRACK_LABELS[trk]}
                </option>
              ))}
            </select>

            <select
              className="wb-select wb-filter-select"
              value={stageFilter}
              aria-label="習得ステージフィルタ"
              onChange={(e) =>
                setStageFilter(e.target.value as StageBucketFilter)
              }
            >
              <option value="all">習得段階: すべて</option>
              <option value="unseen">未学習</option>
              <option value="in_progress">学習中 (Learn / Guided)</option>
              <option value="mastered">定着済 (Mastered)</option>
            </select>

            <input
              type="search"
              className="wb-input wb-filter-search"
              value={searchQuery}
              placeholder="ID・キーワード・トークンで検索..."
              aria-label="パターン検索"
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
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
                  onClick={() => handleSelectPattern(pattern.id)}
                >
                  <div className="wb-row-between">
                    <span className="wb-row-wrap">
                      <span className="wb-badge wb-badge-mono">
                        {pattern.id}
                      </span>
                      {pattern.cluster !== undefined && (
                        <span className="wb-badge wb-badge-mono wb-badge-neutral">
                          {pattern.cluster}
                        </span>
                      )}
                      {pattern.tier !== undefined ? (
                        <span
                          className={
                            pattern.tier === "core"
                              ? "wb-badge wb-badge-learn"
                              : "wb-badge wb-badge-neutral"
                          }
                        >
                          {TIER_LABELS[pattern.tier]}
                        </span>
                      ) : (
                        <span className="wb-muted">
                          {LENS_LABELS[pattern.lens]}
                        </span>
                      )}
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

        <section
          ref={detailPaneRef}
          className="wb-pane wb-atlas-detail"
          aria-label="パターン詳細カード"
        >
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
