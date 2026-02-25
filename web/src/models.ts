/** Model embedding yang ditawarkan. Kuncinya sama dengan MODELS di rag/search.py. */
export const MODELS: Record<string, { name: string; note: string }> = {
  qwen: { name: "Qwen3 8B", note: "Lewat OpenRouter, di bawah 1 sen dolar per 1.000 halaman." },
  openai: { name: "OpenAI 3 small", note: "Lewat OpenRouter, sekitar 1 sen dolar per 1.000 halaman." },
};
