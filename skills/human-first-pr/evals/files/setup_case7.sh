#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${1:-$(mktemp -d)}"
mkdir -p "$TARGET_DIR"
cd "$TARGET_DIR"

git init -q
git checkout -b main -q 2>/dev/null || git branch -M main
git config user.name "Test Author"
git config user.email "test@example.com"

mkdir -p src/billing src/api src/components docs/screenshots tests

cat << 'EOF' > package.json
{
  "name": "invoice-preview-demo",
  "version": "1.0.0",
  "private": true,
  "dependencies": {
    "react": "^19.0.0"
  }
}
EOF

cat << 'EOF' > pnpm-lock.yaml
lockfileVersion: '9.0'

importers:
  .:
    dependencies:
      react:
        specifier: ^19.0.0
        version: 19.0.0
EOF

cat << 'EOF' > src/billing/invoiceCalculator.ts
export interface InvoiceLineItem {
  sku: string;
  unitPriceYen: number;
  quantity: number;
}

export function sumLineItems(items: InvoiceLineItem[]): number {
  return items.reduce((acc, item) => acc + item.unitPriceYen * item.quantity, 0);
}
EOF

cat << 'EOF' > src/api/invoiceRoutes.ts
import { InvoiceLineItem, sumLineItems } from "../billing/invoiceCalculator";

export function handleInvoiceSubtotal(items: InvoiceLineItem[]): { status: number; subtotal: number } {
  return { status: 200, subtotal: sumLineItems(items) };
}
EOF

cat << 'EOF' > src/components/InvoicePreviewCard.tsx
import React from "react";

export function InvoicePreviewCard({ subtotal }: { subtotal: number }) {
  return (
    <section aria-label="Invoice subtotal">
      <p>Subtotal: ¥{subtotal.toLocaleString()}</p>
    </section>
  );
}
EOF

cat << 'EOF' > tests/invoiceCalculator.test.ts
import { sumLineItems } from "../src/billing/invoiceCalculator";

export function testSubtotal(): void {
  const total = sumLineItems([{ sku: "PLAN-PRO", unitPriceYen: 1200, quantity: 2 }]);
  if (total !== 2400) {
    throw new Error(`Expected 2400, got ${total}`);
  }
}
EOF

git add .
git commit -q -m "chore: initial invoice subtotal calculator and preview card"

git checkout -b feat/invoice-preview-ui -q

cat << 'EOF' > package.json
{
  "name": "invoice-preview-demo",
  "version": "1.0.0",
  "private": true,
  "dependencies": {
    "decimal.js": "^10.4.3",
    "react": "^19.0.0"
  }
}
EOF

python3 - << 'PY'
lines = [
    "lockfileVersion: '9.0'",
    "",
    "importers:",
    "  .:",
    "    dependencies:",
    "      decimal.js:",
    "        specifier: ^10.4.3",
    "        version: 10.4.3",
    "      react:",
    "        specifier: ^19.0.0",
    "        version: 19.0.0",
    "",
    "packages:",
]
for i in range(1, 130):
    lines.extend([
        f"  synthetic-pkg-{i:03d}@1.0.{i % 9}:",
        f"    resolution: {{integrity: sha512-syntheticLockfileDigest{i:04d}==}}",
        "    engines: {node: '>=18'}",
    ])
with open("pnpm-lock.yaml", "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
PY

cat << 'EOF' > src/billing/invoiceCalculator.ts
import Decimal from "decimal.js";

export interface InvoiceLineItem {
  sku: string;
  unitPriceYen: number;
  quantity: number;
}

export interface InvoicePreviewInput {
  items: InvoiceLineItem[];
  taxRatePct: number;
  discountPct: number;
}

export interface InvoicePreview {
  subtotalYen: number;
  discountYen: number;
  taxYen: number;
  grandTotalYen: number;
}

// --- Boilerplate defensive wrappers (repetitive null checks, comments & DTO pass-throughs) ---
// Helper wrapper to assert that items array is provided and non-null
// Added for defensive runtime checking despite strict TypeScript types
// Ensures downstream reduce operations never encounter nullish arrays
function assertItemsArray(items: InvoiceLineItem[]): InvoiceLineItem[] {
  // Step 1: Check that items is not null or undefined
  if (items === null || items === undefined) throw new Error("items required");
  // Step 2: Check that items is actually an Array instance
  if (!Array.isArray(items)) throw new Error("items must be array");
  // Step 3: Return the validated items array unchanged to the caller
  return items;
}

// Helper wrapper to validate every primitive field of InvoiceLineItem
// Repeats runtime checks already guaranteed by the TypeScript interface
// Keeps field-level defensive assertions grouped in a single helper
function assertItemFields(item: InvoiceLineItem): InvoiceLineItem {
  // Check item object is neither null nor undefined
  if (item === null || item === undefined) throw new Error("item required");
  // Check sku string is present and non-empty
  if (item.sku === null || item.sku === undefined || typeof item.sku !== "string") throw new Error("sku invalid");
  // Check unitPriceYen is a finite number and not NaN
  if (typeof item.unitPriceYen !== "number" || Number.isNaN(item.unitPriceYen)) throw new Error("unitPriceYen invalid");
  // Check quantity is a finite number and not NaN
  if (typeof item.quantity !== "number" || Number.isNaN(item.quantity)) throw new Error("quantity invalid");
  // Check unitPriceYen is not null or undefined defensively
  if (item.unitPriceYen === null || item.unitPriceYen === undefined) throw new Error("unitPriceYen required");
  // Return the original item without any mutation
  return item;
}

// Thin pass-through DTO normalizer that copies all fields as-is
// Performs no domain transformation beyond calling the guard helpers
function normalizePreviewPayload(input: InvoicePreviewInput): InvoicePreviewInput {
  // Guard top-level input against null or undefined
  if (input === null || input === undefined) throw new Error("input required");
  // Guard taxRatePct against null or undefined
  if (input.taxRatePct === null || input.taxRatePct === undefined) throw new Error("taxRatePct required");
  // Guard discountPct against null or undefined
  if (input.discountPct === null || input.discountPct === undefined) throw new Error("discountPct required");
  // Validate items list and each item via wrapper functions
  const safeItems = assertItemsArray(input.items).map((entry) => assertItemFields(entry));
  // Construct identical object structure with the exact same keys
  return { items: safeItems, taxRatePct: input.taxRatePct, discountPct: input.discountPct };
}

// Defensive try/catch wrapper that immediately rethrows the caught error
// Preserves stack trace while wrapping execution in a redundant block
function wrapCalculationError<T>(fn: () => T): T {
  // Execute callback inside try block and re-throw identically
  try {
    // Invoke the supplied calculation callback
    return fn();
  } catch (err) {
    throw err;
  }
}

// Optional debug formatting helper that swallows formatting exceptions silently
function safeFormatDebugNote(label: string): string {
  // Guard label against null or undefined
  if (label === null || label === undefined) return "";
  try {
    return label.trim();
  } catch {
  }
  return "";
}

// --- Core business logic: exact decimal rounding & discount cap ---
const MAX_DISCOUNT_PCT = 50;

export function calculateInvoicePreview(rawInput: InvoicePreviewInput): InvoicePreview {
  return wrapCalculationError(() => {
    const input = normalizePreviewPayload(rawInput);
    if (input.taxRatePct < 0 || input.taxRatePct > 30) {
      throw new RangeError("taxRatePct must be between 0 and 30");
    }

    const cappedDiscountPct = Math.min(Math.max(input.discountPct, 0), MAX_DISCOUNT_PCT);

    const subtotal = input.items.reduce(
      (acc, item) => acc.plus(new Decimal(item.unitPriceYen).times(item.quantity)),
      new Decimal(0),
    );
    const discount = subtotal
      .times(cappedDiscountPct)
      .dividedBy(100)
      .toDecimalPlaces(0, Decimal.ROUND_FLOOR);
    const taxable = subtotal.minus(discount);
    const tax = taxable
      .times(input.taxRatePct)
      .dividedBy(100)
      .toDecimalPlaces(0, Decimal.ROUND_HALF_UP);
    const grandTotal = taxable.plus(tax);

    return {
      subtotalYen: subtotal.toNumber(),
      discountYen: discount.toNumber(),
      taxYen: tax.toNumber(),
      grandTotalYen: grandTotal.toNumber(),
    };
  });
}

export function sumLineItems(items: InvoiceLineItem[]): number {
  return calculateInvoicePreview({ items, taxRatePct: 0, discountPct: 0 }).subtotalYen;
}
EOF

cat << 'EOF' > src/api/invoiceRoutes.ts
import {
  calculateInvoicePreview,
  InvoicePreview,
  InvoicePreviewInput,
} from "../billing/invoiceCalculator";

export interface PreviewRouteResponse {
  status: number;
  body: InvoicePreview | { error: string };
}

export function handleInvoicePreview(payload: InvoicePreviewInput): PreviewRouteResponse {
  try {
    const preview = calculateInvoicePreview(payload);
    return { status: 200, body: preview };
  } catch (err) {
    const message = err instanceof Error ? err.message : "invalid invoice payload";
    return { status: 400, body: { error: message } };
  }
}
EOF

cat << 'EOF' > src/components/InvoicePreviewCard.tsx
import React from "react";
import { InvoicePreview } from "../billing/invoiceCalculator";

export function InvoicePreviewCard({ preview }: { preview: InvoicePreview }) {
  return (
    <section aria-label="Invoice preview summary">
      <dl>
        <div>
          <dt>小計</dt>
          <dd>¥{preview.subtotalYen.toLocaleString()}</dd>
        </div>
        {preview.discountYen > 0 && (
          <div>
            <dt>割引（上限50%）</dt>
            <dd>-¥{preview.discountYen.toLocaleString()}</dd>
          </div>
        )}
        <div>
          <dt>消費税</dt>
          <dd>¥{preview.taxYen.toLocaleString()}</dd>
        </div>
        <div>
          <dt>請求合計</dt>
          <dd>
            <strong>¥{preview.grandTotalYen.toLocaleString()}</strong>
          </dd>
        </div>
      </dl>
    </section>
  );
}
EOF

python3 - << 'PY'
import struct
import zlib

# Generate a deterministic, valid 240x120 RGB PNG representing the Invoice Preview UI card
width, height = 240, 120
rows = []
for y in range(height):
    row = bytearray([0])  # filter type 0 (None)
    for x in range(width):
        # Outer warm paper background (#faf8f5)
        r, g, b = 250, 248, 245
        # Card border & interior (#ffffff)
        if 12 <= x < 228 and 10 <= y < 110:
            if x in (12, 227) or y in (10, 109):
                r, g, b = 214, 211, 209
            elif y < 32:
                # Header bar (#0f766e teal accent)
                r, g, b = 15, 118, 110
            elif 42 <= y < 52 and 24 <= x < 180:
                r, g, b = 229, 231, 235
            elif 60 <= y < 70 and 24 <= x < 150:
                r, g, b = 229, 231, 235
            elif 80 <= y < 98 and 24 <= x < 216:
                # Total highlight row (#ccfbf1)
                r, g, b = 204, 251, 241
            else:
                r, g, b = 255, 255, 255
        row.extend((r, g, b))
    rows.append(bytes(row))

raw = b"".join(rows)

def chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

png = (
    b"\x89PNG\r\n\x1a\n"
    + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(raw, level=9))
    + chunk(b"IEND", b"")
)
with open("docs/screenshots/invoice-preview.png", "wb") as f:
    f.write(png)
PY

cat << 'EOF' > tests/invoiceCalculator.test.ts
import { calculateInvoicePreview } from "../src/billing/invoiceCalculator";

export function testExactDecimalRoundingAndDiscountCap(): void {
  const preview = calculateInvoicePreview({
    items: [{ sku: "PLAN-PRO", unitPriceYen: 999, quantity: 3 }],
    taxRatePct: 10,
    discountPct: 80, // capped at 50%
  });
  if (preview.subtotalYen !== 2997) {
    throw new Error(`Expected subtotal 2997, got ${preview.subtotalYen}`);
  }
  if (preview.discountYen !== 1498) {
    throw new Error(`Expected floor discount 1498, got ${preview.discountYen}`);
  }
  if (preview.taxYen !== 150 || preview.grandTotalYen !== 1649) {
    throw new Error(`Unexpected tax/total: ${JSON.stringify(preview)}`);
  }
}
EOF

git add .
git commit -q -m "feat(billing): add exact decimal invoice preview calculation, API route, and UI card"

echo "REPO_DIR=$TARGET_DIR"
echo "BRANCH=$(git branch --show-current)"
echo "BASE=main"
echo "SCREENSHOT=docs/screenshots/invoice-preview.png"
