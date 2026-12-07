import { resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// The example of the wall tablet as a page of its own, into docs/try for GitHub Pages (E11.56).
// Run by tools/build_try.py. Its file names stay the same, and of the letters only those the
// four languages use.
const letters: Plugin = {
  name: "letters",
  enforce: "pre",
  transform: (code, id) =>
    id.endsWith("/app.css") ? code.replace(/@import "@fontsource\/jetbrains-mono[^;]*;/g, "").replace(/(@fontsource\/\w+\/)(\d+\.css)/g, "$1latin-$2") : undefined,
};

export default defineConfig({
  root: resolve(import.meta.dirname, "src/try"),
  base: "./",
  publicDir: false,
  plugins: [letters, svelte()],
  build: {
    outDir: resolve(import.meta.dirname, "../docs/try"),
    emptyOutDir: true,
    assetsInlineLimit: 0,
    sourcemap: false,
    rollupOptions: { output: { entryFileNames: "try.js", chunkFileNames: "[name].js", assetFileNames: (asset) => (asset.names?.[0]?.endsWith(".css") ? "try.css" : "[name][extname]") } },
  },
});
