import { useId, useMemo, useState, type JSX } from "react";
import { IconGraph } from "./Icons";

type FlowDirection = "LR" | "TD";
type NodeShape = "rect" | "diamond" | "round";

export interface ParsedNode {
  readonly id: string;
  label: string;
  shape: NodeShape;
}

export interface ParsedEdge {
  readonly from: string;
  readonly to: string;
  readonly label: string | null;
}

export interface ParsedFlowchart {
  readonly direction: FlowDirection;
  readonly nodes: readonly ParsedNode[];
  readonly edges: readonly ParsedEdge[];
}

function unquote(raw: string): string {
  const trimmed = raw.trim();
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

function consumeBalancedBracket(
  line: string,
  startIdx: number,
  openChar: string,
  closeChar: string,
): { content: string; nextIdx: number } | null {
  if (line[startIdx] !== openChar) {
    return null;
  }
  let inQuotes = false;
  let quoteChar = "";
  let depth = 0;

  for (let i = startIdx; i < line.length; i += 1) {
    const ch = line[i] ?? "";
    if (inQuotes) {
      if (ch === "\\" && i + 1 < line.length) {
        i += 1;
        continue;
      }
      if (ch === quoteChar) {
        inQuotes = false;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      inQuotes = true;
      quoteChar = ch;
      continue;
    }
    if (openChar === closeChar) {
      if (i === startIdx) {
        depth = 1;
        continue;
      }
      if (ch === closeChar) {
        return {
          content: unquote(line.slice(startIdx + 1, i)),
          nextIdx: i + 1,
        };
      }
      continue;
    }
    if (ch === openChar) {
      depth += 1;
      continue;
    }
    if (ch === closeChar) {
      depth -= 1;
      if (depth === 0) {
        return {
          content: unquote(line.slice(startIdx + 1, i)),
          nextIdx: i + 1,
        };
      }
    }
  }
  return null;
}

function parseNodeToken(
  line: string,
  cursor: number,
): { id: string; label: string | null; shape: NodeShape; nextCursor: number } | null {
  let idx = cursor;
  while (idx < line.length && /\s/.test(line[idx] ?? "")) {
    idx += 1;
  }
  const idMatch = /^[A-Za-z0-9_-]+/.exec(line.slice(idx));
  if (!idMatch) {
    return null;
  }
  const id = idMatch[0];
  idx += id.length;

  const ch = line[idx];
  if (ch === "[") {
    if (line[idx + 1] === "(") {
      const inner = consumeBalancedBracket(line, idx, "[", "]");
      if (inner) {
        const cleaned = inner.content.replace(/^\(/, "").replace(/\)$/, "");
        return { id, label: unquote(cleaned), shape: "round", nextCursor: inner.nextIdx };
      }
    }
    const inner = consumeBalancedBracket(line, idx, "[", "]");
    if (inner) {
      return { id, label: inner.content, shape: "rect", nextCursor: inner.nextIdx };
    }
  } else if (ch === "{") {
    const inner = consumeBalancedBracket(line, idx, "{", "}");
    if (inner) {
      const cleaned =
        line[idx + 1] === "{"
          ? unquote(inner.content.replace(/^\{/, "").replace(/\}$/, ""))
          : inner.content;
      return { id, label: cleaned, shape: "diamond", nextCursor: inner.nextIdx };
    }
  } else if (ch === "(") {
    if (line[idx + 1] === "[") {
      const inner = consumeBalancedBracket(line, idx, "(", ")");
      if (inner) {
        const cleaned = inner.content.replace(/^\[/, "").replace(/\]$/, "");
        return { id, label: unquote(cleaned), shape: "round", nextCursor: inner.nextIdx };
      }
    }
    if (line[idx + 1] === "(") {
      const inner = consumeBalancedBracket(line, idx, "(", ")");
      if (inner) {
        const cleaned = inner.content.replace(/^\(/, "").replace(/\)$/, "");
        return { id, label: unquote(cleaned), shape: "round", nextCursor: inner.nextIdx };
      }
    }
    const inner = consumeBalancedBracket(line, idx, "(", ")");
    if (inner) {
      return { id, label: inner.content, shape: "round", nextCursor: inner.nextIdx };
    }
  }

  return { id, label: null, shape: "rect", nextCursor: idx };
}

function parseEdgeOperator(
  line: string,
  cursor: number,
): { label: string | null; nextCursor: number } | null {
  let idx = cursor;
  while (idx < line.length && /\s/.test(line[idx] ?? "")) {
    idx += 1;
  }

  const slice = line.slice(idx);

  // 1. Inline-labeled edges: `-. label .->`, `-- label -->`, `== label ==>`
  const inlineArrowPatterns: readonly RegExp[] = [
    /^-\.(?![.>-])\s*(.+?)\s*\.-+>/,
    /^-\.(?![.>-])\s*(.+?)\s*\.-+/,
    /^==(?![=>])\s*(.+?)\s*==+>/,
    /^--(?![->])\s*(.+?)\s*--+>/,
    /^--(?![->])\s*(.+?)\s*---+/,
  ];
  for (const pattern of inlineArrowPatterns) {
    const match = pattern.exec(slice);
    if (match?.[1] !== undefined) {
      const inlineLabel = unquote(match[1]);
      return {
        label: inlineLabel.length > 0 ? inlineLabel : null,
        nextCursor: idx + match[0].length,
      };
    }
  }

  // 2. Bare arrows (with optional trailing `|label|`): `-->`, `-.->`, `==>`, `---`
  const arrowMatch =
    /^(?:<-\.+->|-\.+->|-\.+-|<==+>|==+>|===+|<--+>|--+>|---+)/.exec(slice);
  if (!arrowMatch) {
    return null;
  }
  idx += arrowMatch[0].length;

  while (idx < line.length && /\s/.test(line[idx] ?? "")) {
    idx += 1;
  }

  let label: string | null = null;
  if (line[idx] === "|") {
    const piped = consumeBalancedBracket(line, idx, "|", "|");
    if (piped) {
      label = piped.content;
      idx = piped.nextIdx;
    }
  }

  return { label, nextCursor: idx };
}

export function parseMermaidFlowchart(source: string): ParsedFlowchart {
  const lines = source
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l.length > 0 && !l.startsWith("%%"));

  let direction: FlowDirection = "LR";
  const nodeMap = new Map<string, ParsedNode>();
  const edges: ParsedEdge[] = [];

  const ensureNode = (
    id: string,
    label: string | null,
    shape: NodeShape,
  ): void => {
    const existing = nodeMap.get(id);
    if (!existing) {
      nodeMap.set(id, {
        id,
        label: label ?? id,
        shape,
      });
      return;
    }
    if (label !== null) {
      existing.label = label;
      existing.shape = shape;
    }
  };

  for (const line of lines) {
    const dirMatch = /^(?:flowchart|graph)\s+(LR|RL|TD|TB)\b/i.exec(line);
    if (dirMatch) {
      const token = (dirMatch[1] ?? "LR").toUpperCase();
      direction = token === "TD" || token === "TB" ? "TD" : "LR";
      continue;
    }

    if (
      line.startsWith("subgraph") ||
      line === "end" ||
      line.startsWith("style ") ||
      line.startsWith("classDef ") ||
      line.startsWith("class ")
    ) {
      continue;
    }

    const first = parseNodeToken(line, 0);
    if (!first) {
      continue;
    }
    ensureNode(first.id, first.label, first.shape);

    let currentId = first.id;
    let cursor = first.nextCursor;

    while (cursor < line.length) {
      const op = parseEdgeOperator(line, cursor);
      if (!op) {
        break;
      }
      const next = parseNodeToken(line, op.nextCursor);
      if (!next) {
        break;
      }
      ensureNode(next.id, next.label, next.shape);
      edges.push({
        from: currentId,
        to: next.id,
        label: op.label,
      });
      currentId = next.id;
      cursor = next.nextCursor;
    }
  }

  return {
    direction,
    nodes: [...nodeMap.values()],
    edges,
  };
}

function wrapTextLines(text: string, maxUnitsPerLine: number): string[] {
  const words = text.split(/\s+/);
  const lines: string[] = [];
  let current = "";

  const measure = (value: string): number => {
    let units = 0;
    for (const ch of value) {
      units += ch.charCodeAt(0) > 127 ? 1.7 : 1;
    }
    return units;
  };

  for (const word of words) {
    if (current.length === 0) {
      if (measure(word) <= maxUnitsPerLine) {
        current = word;
      } else {
        let chunk = "";
        for (const ch of word) {
          if (measure(chunk + ch) > maxUnitsPerLine && chunk.length > 0) {
            lines.push(chunk);
            chunk = ch;
          } else {
            chunk += ch;
          }
        }
        current = chunk;
      }
      continue;
    }

    const candidate = `${current} ${word}`;
    if (measure(candidate) <= maxUnitsPerLine) {
      current = candidate;
    } else {
      lines.push(current);
      if (measure(word) <= maxUnitsPerLine) {
        current = word;
      } else {
        let chunk = "";
        for (const ch of word) {
          if (measure(chunk + ch) > maxUnitsPerLine && chunk.length > 0) {
            lines.push(chunk);
            chunk = ch;
          } else {
            chunk += ch;
          }
        }
        current = chunk;
      }
    }
  }

  if (current.length > 0) {
    lines.push(current);
  }
  return lines.length > 0 ? lines.slice(0, 4) : [text];
}

interface PositionedNode {
  readonly node: ParsedNode;
  readonly lines: readonly string[];
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
  readonly layer: number;
}

interface LayoutResult {
  readonly width: number;
  readonly height: number;
  readonly positioned: ReadonlyMap<string, PositionedNode>;
}

function computeDiagramLayout(parsed: ParsedFlowchart): LayoutResult {
  const inDegree = new Map<string, number>();
  const adj = new Map<string, string[]>();

  for (const node of parsed.nodes) {
    inDegree.set(node.id, 0);
    adj.set(node.id, []);
  }
  for (const edge of parsed.edges) {
    adj.get(edge.from)?.push(edge.to);
    inDegree.set(edge.to, (inDegree.get(edge.to) ?? 0) + 1);
  }

  const layerById = new Map<string, number>();
  const visiting = new Set<string>();
  const visited = new Set<string>();

  const roots = parsed.nodes
    .filter((n) => (inDegree.get(n.id) ?? 0) === 0)
    .map((n) => n.id);
  const seeds =
    roots.length > 0 ? roots : parsed.nodes.slice(0, 1).map((n) => n.id);

  const assignLayer = (nodeId: string, candidateLayer: number): void => {
    const existing = layerById.get(nodeId);
    if (existing === undefined || candidateLayer > existing) {
      layerById.set(nodeId, candidateLayer);
    }
    if (visiting.has(nodeId)) {
      return;
    }
    visiting.add(nodeId);
    visited.add(nodeId);
    const neighbors = adj.get(nodeId) ?? [];
    for (const nextId of neighbors) {
      if (!visiting.has(nextId)) {
        assignLayer(nextId, (layerById.get(nodeId) ?? 0) + 1);
      }
    }
    visiting.delete(nodeId);
  };

  for (const seed of seeds) {
    assignLayer(seed, 0);
  }
  for (const node of parsed.nodes) {
    if (!visited.has(node.id)) {
      assignLayer(node.id, 0);
    }
  }

  const layers = new Map<number, ParsedNode[]>();
  for (const node of parsed.nodes) {
    const layer = layerById.get(node.id) ?? 0;
    const bucket = layers.get(layer);
    if (bucket) {
      bucket.push(node);
    } else {
      layers.set(layer, [node]);
    }
  }

  const sortedLayerIndices = [...layers.keys()].sort((a, b) => a - b);
  const padX = 24;
  const padY = 24;
  const nodeWidth = parsed.direction === "LR" ? 196 : 230;
  const gapMain = parsed.direction === "LR" ? 64 : 48;
  const gapCross = 24;

  const positioned = new Map<string, PositionedNode>();
  let maxRight = 320;
  let maxBottom = 160;

  if (parsed.direction === "LR") {
    for (const layerIdx of sortedLayerIndices) {
      const group = layers.get(layerIdx) ?? [];
      let cursorY = padY;
      const x = padX + layerIdx * (nodeWidth + gapMain);
      for (const node of group) {
        const lines = wrapTextLines(node.label, 22);
        const boxHeight = Math.max(52, 22 + lines.length * 16);
        positioned.set(node.id, {
          node,
          lines,
          x,
          y: cursorY,
          width: nodeWidth,
          height: boxHeight,
          layer: layerIdx,
        });
        maxRight = Math.max(maxRight, x + nodeWidth + padX);
        maxBottom = Math.max(maxBottom, cursorY + boxHeight + padY + 18);
        cursorY += boxHeight + gapCross;
      }
    }
  } else {
    let cursorY = padY;
    for (const layerIdx of sortedLayerIndices) {
      const group = layers.get(layerIdx) ?? [];
      let rowMaxHeight = 52;
      const groupInfo = group.map((node) => {
        const lines = wrapTextLines(node.label, 26);
        const h = Math.max(52, 22 + lines.length * 16);
        rowMaxHeight = Math.max(rowMaxHeight, h);
        return { node, lines, height: h };
      });
      for (let idx = 0; idx < groupInfo.length; idx += 1) {
        const info = groupInfo[idx];
        if (!info) continue;
        const x = padX + idx * (nodeWidth + gapCross);
        positioned.set(info.node.id, {
          node: info.node,
          lines: info.lines,
          x,
          y: cursorY,
          width: nodeWidth,
          height: info.height,
          layer: layerIdx,
        });
        maxRight = Math.max(maxRight, x + nodeWidth + padX);
      }
      maxBottom = Math.max(maxBottom, cursorY + rowMaxHeight + padY + 14);
      cursorY += rowMaxHeight + gapMain;
    }
  }

  return {
    width: maxRight,
    height: maxBottom,
    positioned,
  };
}

export interface MermaidDiagramProps {
  readonly code: string;
  readonly title?: string;
}

export function MermaidDiagram({
  code,
  title = "データフロー図",
}: MermaidDiagramProps): JSX.Element {
  const [showSource, setShowSource] = useState(false);
  const rawMarkerId = useId();
  const markerId = `wb-arrow-${rawMarkerId.replace(/[^a-zA-Z0-9_-]/g, "")}`;

  const parsed = useMemo(() => parseMermaidFlowchart(code), [code]);
  const layout = useMemo(() => computeDiagramLayout(parsed), [parsed]);

  return (
    <div className="wb-mermaid-wrap">
      <div className="wb-mermaid-toolbar">
        <span className="wb-row-wrap">
          <IconGraph />
          <span>{title}</span>
          <span className="wb-badge wb-badge-mono">{parsed.direction}</span>
        </span>
        <button
          type="button"
          className="wb-btn wb-btn-sm"
          onClick={() => setShowSource((prev) => !prev)}
        >
          {showSource ? "図解を表示" : "Mermaid ソース"}
        </button>
      </div>

      {showSource ? (
        <pre className="wb-mermaid-source">
          <code>{code}</code>
        </pre>
      ) : (
        <div className="wb-mermaid-canvas">
          {parsed.nodes.length === 0 ? (
            <p className="wb-muted">図解ノードを解析できませんでした。</p>
          ) : (
            <svg
              className="wb-mermaid-svg"
              viewBox={`0 0 ${String(layout.width)} ${String(layout.height)}`}
              role="img"
              aria-label={title}
            >
              <defs>
                <marker
                  id={markerId}
                  viewBox="0 0 10 10"
                  refX="8.5"
                  refY="5"
                  markerWidth="6.5"
                  markerHeight="6.5"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1.2 L 9 5 L 0 8.8 z" className="wb-mermaid-arrow" />
                </marker>
              </defs>

              {parsed.edges.map((edge, idx) => {
                const src = layout.positioned.get(edge.from);
                const dst = layout.positioned.get(edge.to);
                if (!src || !dst) {
                  return null;
                }

                const isBackEdge = dst.layer <= src.layer;
                let pathD = "";
                let labelX = 0;
                let labelY = 0;

                if (parsed.direction === "LR") {
                  if (isBackEdge) {
                    const x1 = src.x + src.width / 2;
                    const y1 = src.y + src.height;
                    const x2 = dst.x + dst.width / 2;
                    const y2 = dst.y + dst.height;
                    const curveY = Math.max(y1, y2) + 36;
                    pathD = `M ${String(x1)} ${String(y1)} C ${String(x1)} ${String(curveY)}, ${String(x2)} ${String(curveY)}, ${String(x2)} ${String(y2)}`;
                    labelX = (x1 + x2) / 2;
                    labelY = curveY - 8;
                  } else {
                    const x1 = src.x + src.width;
                    const y1 = src.y + src.height / 2;
                    const x2 = dst.x - 2;
                    const y2 = dst.y + dst.height / 2;
                    const midX = (x1 + x2) / 2;
                    pathD = `M ${String(x1)} ${String(y1)} C ${String(midX)} ${String(y1)}, ${String(midX)} ${String(y2)}, ${String(x2)} ${String(y2)}`;
                    labelX = midX;
                    labelY = (y1 + y2) / 2 - 10;
                  }
                } else if (isBackEdge) {
                  const x1 = src.x + src.width;
                  const y1 = src.y + src.height / 2;
                  const x2 = dst.x + dst.width;
                  const y2 = dst.y + dst.height / 2;
                  const curveX = Math.max(x1, x2) + 42;
                  pathD = `M ${String(x1)} ${String(y1)} C ${String(curveX)} ${String(y1)}, ${String(curveX)} ${String(y2)}, ${String(x2)} ${String(y2)}`;
                  labelX = curveX - 6;
                  labelY = (y1 + y2) / 2;
                } else {
                  const x1 = src.x + src.width / 2;
                  const y1 = src.y + src.height;
                  const x2 = dst.x + dst.width / 2;
                  const y2 = dst.y - 2;
                  const midY = (y1 + y2) / 2;
                  pathD = `M ${String(x1)} ${String(y1)} C ${String(x1)} ${String(midY)}, ${String(x2)} ${String(midY)}, ${String(x2)} ${String(y2)}`;
                  labelX = (x1 + x2) / 2;
                  labelY = midY;
                }

                const edgeLabelText =
                  edge.label !== null && edge.label.length > 26
                    ? `${edge.label.slice(0, 25)}…`
                    : edge.label;

                return (
                  <g key={`${edge.from}->${edge.to}-${String(idx)}`}>
                    <path
                      d={pathD}
                      className="wb-mermaid-edge-path"
                      markerEnd={`url(#${markerId})`}
                    />
                    {edgeLabelText !== null && edgeLabelText.length > 0 && (
                      <g>
                        <rect
                          x={labelX - Math.min(96, edgeLabelText.length * 4.6 + 10)}
                          y={labelY - 11}
                          width={Math.min(192, edgeLabelText.length * 9.2 + 20)}
                          height={20}
                          rx={4}
                          className="wb-mermaid-edge-label-bg"
                        />
                        <text
                          x={labelX}
                          y={labelY + 3}
                          textAnchor="middle"
                          className="wb-mermaid-edge-label"
                        >
                          {edgeLabelText}
                        </text>
                      </g>
                    )}
                  </g>
                );
              })}

              {[...layout.positioned.values()].map((item) => {
                const cx = item.x + item.width / 2;
                const cy = item.y + item.height / 2;
                const lineHeight = 16;
                const firstLineY =
                  cy - ((item.lines.length - 1) * lineHeight) / 2 + 4;

                return (
                  <g key={item.node.id}>
                    {item.node.shape === "diamond" ? (
                      <polygon
                        points={`${String(cx)},${String(item.y - 4)} ${String(item.x + item.width + 6)},${String(cy)} ${String(cx)},${String(item.y + item.height + 4)} ${String(item.x - 6)},${String(cy)}`}
                        className="wb-mermaid-node-diamond"
                      />
                    ) : (
                      <rect
                        x={item.x}
                        y={item.y}
                        width={item.width}
                        height={item.height}
                        rx={item.node.shape === "round" ? item.height / 2 : 6}
                        className="wb-mermaid-node-rect"
                      />
                    )}
                    <text
                      x={cx}
                      y={firstLineY}
                      textAnchor="middle"
                      className="wb-mermaid-node-text"
                    >
                      {item.lines.map((lineText, lineIdx) => (
                        <tspan
                          key={`${item.node.id}-l-${String(lineIdx)}`}
                          x={cx}
                          dy={lineIdx === 0 ? 0 : lineHeight}
                        >
                          {lineText}
                        </tspan>
                      ))}
                    </text>
                  </g>
                );
              })}
            </svg>
          )}
        </div>
      )}
    </div>
  );
}
