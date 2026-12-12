import { defineConfig } from "void/config";

export default defineConfig({
  database: {
    dialect: "sqlite",
  },
  head: {
    title: "AI Code Audit Workbench",
    htmlAttrs: { lang: "ja" },
    meta: [
      { charset: "utf-8" },
      { name: "viewport", content: "width=device-width, initial-scale=1" },
    ],
  },
  routing: {
    typedRoutes: true,
    isr: false,
  },
  inference: {
    bindings: {
      db: true,
    },
  },
});
