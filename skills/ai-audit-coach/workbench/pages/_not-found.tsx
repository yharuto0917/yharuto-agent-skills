import { Link, type ErrorPageProps } from "@void/react";
import type { JSX } from "react";

export default function NotFoundPage({ error }: ErrorPageProps): JSX.Element {
  return (
    <section className="wb-pane" aria-label="ページが見つかりません">
      <div className="wb-pane-header">
        <h1 className="wb-pane-title">
          指定されたページが見つかりません ({error.status})
        </h1>
      </div>
      <div className="wb-pane-body wb-stack-md">
        <p className="wb-prose">
          URL をご確認のうえ、学習ワークベンチまたは図鑑ページへお戻りください。
        </p>
        <div className="wb-row-wrap">
          <Link href="/" className="wb-btn wb-btn-primary">
            学習ワークベンチへ
          </Link>
          <Link href="/atlas" className="wb-btn">
            アンチパターン図鑑へ
          </Link>
        </div>
      </div>
    </section>
  );
}
