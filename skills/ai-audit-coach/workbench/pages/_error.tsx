import { Link, useRouter, type ErrorPageProps } from "@void/react";
import type { JSX } from "react";

export default function ErrorPage({ error }: ErrorPageProps): JSX.Element {
  const router = useRouter();

  return (
    <section className="wb-pane" aria-label="エラー">
      <div className="wb-pane-header">
        <h1 className="wb-pane-title">
          ページの読み込み中にエラーが発生しました ({error.status})
        </h1>
      </div>
      <div className="wb-pane-body wb-stack-md">
        <div className="wb-banner wb-banner-error" role="alert">
          <span>{error.message}</span>
        </div>
        <div className="wb-row-wrap">
          <button
            type="button"
            className="wb-btn wb-btn-primary"
            onClick={() => void router.refresh()}
          >
            再読み込み
          </button>
          <Link href="/" className="wb-btn">
            ワークベンチへ戻る
          </Link>
        </div>
      </div>
    </section>
  );
}
