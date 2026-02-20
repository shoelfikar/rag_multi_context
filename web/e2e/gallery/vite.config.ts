import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

/** Galeri semua keadaan layar: komponen asli dengan server palsu. Tidak ikut ke web/dist. */
export default defineConfig({
  root: import.meta.dirname,
  base: "./",
  publicDir: "../../public",
  plugins: [react(), tailwindcss()],
  build: { assetsInlineLimit: 0, outDir: "../../test-results/gallery", emptyOutDir: true },
});
