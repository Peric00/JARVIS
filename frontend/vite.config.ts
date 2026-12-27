import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Shown discreetly in the settings next to the server's commit.
function commit() {
  try {
    return execFileSync("git", ["rev-parse", "--short=8", "HEAD"], { encoding: "utf8" }).trim();
  } catch {
    return "okänd";
  }
}

export default defineConfig({
  define: { __JARVIS_COMMIT__: JSON.stringify(commit()) },
  plugins: [
    react(),
    {
      name: "jarvis-offline-shell",
      apply: "build",
      generateBundle: {
        order: "post",
        handler(_, bundle) {
          const files = [
            "/index.html",
            "/favicon.svg",
            "/manifest.webmanifest",
            "/icon-192.png",
            "/icon-512.png",
            "/live-microphone.js",
            ...Object.keys(bundle).filter((file) => file.startsWith("assets/"))
              .map((file) => "/" + file).sort(),
          ];
          const template = readFileSync(new URL("./service-worker.js", import.meta.url), "utf8");
          const hash = createHash("sha256").update(template)
            .update(readFileSync(new URL("./index.html", import.meta.url)));
          for (const file of files) {
            hash.update(file);
            if (file !== "/index.html" && !file.startsWith("/assets/")) {
              hash.update(readFileSync(new URL("./public" + file, import.meta.url)));
            }
          }
          this.emitFile({
            type: "asset",
            fileName: "service-worker.js",
            source: template.replace("__SHELL_FILES__", JSON.stringify(files))
              .replace("__SHELL_CACHE__", "jarvis-shell-" + hash.digest("hex").slice(0, 16)),
          });
        },
      },
    },
  ],
  server: {
    host: "127.0.0.1",
    port: Number(process.env.JARVIS_FRONTEND_PORT ?? 5174),
    strictPort: true,
    proxy: { "/api": { target: "http://127.0.0.1:8787", ws: true } },
  },
});
