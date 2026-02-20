import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // CSP backend hanya mengizinkan file dari server sendiri, jadi jangan sisipkan data: URL.
  build: { assetsInlineLimit: 0 },
});
