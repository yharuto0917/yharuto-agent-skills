import { defineMiddleware } from "void";
import { ZodError } from "zod";
import { DomainError, isLocalOrigin } from "../db/domain";

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function applySecurityHeaders(headers: Headers): void {
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("X-Frame-Options", "DENY");
  headers.set("Referrer-Policy", "no-referrer");
}

function buildSanitizedErrorResponse(err: unknown): Response {
  if (err instanceof DomainError) {
    const body = {
      error: {
        code: err.code,
        message: err.message,
        ...(err.details !== undefined ? { details: err.details } : {}),
      },
    };
    const res = Response.json(body, { status: err.statusCode });
    applySecurityHeaders(res.headers);
    return res;
  }

  if (err instanceof ZodError) {
    const res = Response.json(
      {
        error: {
          code: "VALIDATION_ERROR",
          message: "入力データの形式が不正です。",
          details: {
            issues: err.issues.map((issue) => ({
              path: issue.path.join("."),
              message: issue.message,
            })),
          },
        },
      },
      { status: 400 },
    );
    applySecurityHeaders(res.headers);
    return res;
  }

  const res = Response.json(
    {
      error: {
        code: "INTERNAL_ERROR",
        message: "サーバー内部でエラーが発生しました。",
      },
    },
    { status: 500 },
  );
  applySecurityHeaders(res.headers);
  return res;
}

export default defineMiddleware(async (c, next) => {
  if (MUTATING_METHODS.has(c.req.method.toUpperCase())) {
    const origin = c.req.header("origin");
    if (origin !== undefined && !isLocalOrigin(origin)) {
      const forbidden = Response.json(
        {
          error: {
            code: "FORBIDDEN_ORIGIN",
            message:
              "許可されていない Origin からの変更リクエストは拒否されました。",
          },
        },
        { status: 403 },
      );
      applySecurityHeaders(forbidden.headers);
      return forbidden;
    }
  }

  try {
    await next();
  } catch (err: unknown) {
    return buildSanitizedErrorResponse(err);
  }

  if (c.error !== undefined) {
    c.res = buildSanitizedErrorResponse(c.error);
    return;
  }

  c.header("X-Content-Type-Options", "nosniff");
  c.header("X-Frame-Options", "DENY");
  c.header("Referrer-Policy", "no-referrer");
});
