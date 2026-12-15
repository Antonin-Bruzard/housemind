import { resolve } from "node:path";
import { defineConfig } from "vite";

const outDir = resolve(__dirname, "../custom_components/housemind/frontend");

export default defineConfig(({ mode }) => {
  const target = mode === "panel" ? "panel" : "card";
  const entry = target === "panel" ? "src/panel/index.ts" : "src/card/index.ts";
  return {
    build: {
      outDir,
      emptyOutDir: target === "card",
      sourcemap: false,
      minify: true,
      lib: {
        entry: resolve(__dirname, entry),
        formats: ["es"],
        fileName: () => `housemind-${target}.js`,
      },
      rollupOptions: {
        output: {
          inlineDynamicImports: true,
        },
      },
    },
  };
});
