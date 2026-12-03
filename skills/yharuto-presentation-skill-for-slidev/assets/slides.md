---
theme: default
colorSchema: light
aspectRatio: 16/9
canvasWidth: 1280
fonts:
  sans: 'Noto Sans JP'
  serif: 'Shippori Mincho'
  mono: 'Fira Code'
  provider: google
title: フロントエンド設計の原則
layout: cover
class: cover
---

# 小さく始めて、長く育てる<br>フロントエンド設計の原則

複雑さを抑え、変更に強いコンポーネント構造を育てる実践ガイド

Y. Haruto — 2026.04.12

---

## 責務を分けることで見通しを保つ

- **表示と状態の分離**により、UI コンポーネントの単体検証が容易になる
- 外部 API や副作用は境界層へ寄せ、**純粋な変換関数**を中心に据える
- 先に `FilterState` のような型を定義し、呼び出し側の**暗黙の前提**をなくす

```ts
type FilterState = { readonly query: string; readonly onlyActive: boolean }

export function selectVisibleItems<T extends { name: string; active: boolean }>(
  items: readonly T[],
  state: FilterState,
): T[] {
  const keyword = state.query.trim().toLowerCase()
  return items.filter(
    (item) => (!state.onlyActive || item.active) && item.name.toLowerCase().includes(keyword),
  )
}
```

---
layout: two-cols-header
---

## 設計アプローチの比較

::left::

### 画面単位でまとめる構成

- 通信・整形・描画が 1 ファイルに集まりやすい
- 仕様変更のたびに**影響範囲の調査**が必要になる
- テスト時のモック設定が増え、保守が滞りやすい
- 短期のプロトタイプ検証には素早く着手できる

::right::

### 境界を分けた段階的な構成

- 純粋関数と UI を分け、**小さな単位で再利用**できる
- 入出力の型が仕様書になり、レビューが速く進む
- 既存画面を壊さず、必要な箇所から順に移行できる
- 最小限の層から始め、複雑さに応じて拡張しやすい

---
layout: section
---

# 実践と運用のチェックポイント

日々の開発で無理なく設計を保つための判断基準

---

## 層の役割とテスト方針

| 層 | 主な責務 | 推奨する検証方法 |
| --- | --- | --- |
| ドメイン / 変換関数 | 計算・絞り込み・データ整形 | 単体テスト（モック不要） |
| UI コンポーネント | 表示とユーザー操作の通知 | 描画テスト・Storybook |
| 境界 / API クライアント | 通信・エラー変換・キャッシュ | 結合テスト・契約テスト |

> 最初からすべてを分けず、変更頻度の高い箇所から順に境界を引くことで、シンプルさと保守性を両立できます。

---
layout: end
---

# ご清聴ありがとうございました

質問やフィードバックはお気軽にどうぞ
