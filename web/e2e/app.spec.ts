import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const SECRET = "The permata zamrud key is kept in the laci hijau behind the old clock.";
const QUESTION = "Di mana kunci permata zamrud disimpan?";

/** PDF dua halaman; kalimat uniknya ada di halaman 2. */
function pdf(): Buffer {
  const pages = ["This first page only describes the garden and its visitors.", SECRET];
  const objects = [
    "<</Type/Catalog/Pages 2 0 R>>",
    "<</Type/Pages/Kids[4 0 R 6 0 R]/Count 2>>",
    "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
  ];
  pages.forEach((text, index) => {
    const stream = `BT /F1 14 Tf 60 700 Td (${text}) Tj ET`;
    objects.push(
      `<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents ${5 + index * 2} 0 R>>`,
      `<</Length ${stream.length}>>stream\n${stream}\nendstream`,
    );
  });
  let out = "%PDF-1.4\n";
  const offsets = objects.map((body, index) => {
    const at = out.length;
    out += `${index + 1} 0 obj${body}endobj\n`;
    return at;
  });
  const start = out.length;
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  out += offsets.map((at) => `${String(at).padStart(10, "0")} 00000 n \n`).join("");
  out += `trailer<</Size ${objects.length + 1}/Root 1 0 R>>\nstartxref\n${start}\n%%EOF`;
  return Buffer.from(out);
}

async function accessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);
  // Tidak ada yang melebar keluar layar.
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
}

/** Tekan Tab sampai elemen itu terfokus, seperti pengguna tanpa mouse. */
async function tabTo(page: Page, name: string | RegExp, role: "button" | "textbox" = "button") {
  const target = page.getByRole(role, { name, exact: typeof name === "string" });
  for (let i = 0; i < 40; i++) {
    if (await target.evaluate((el) => el === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`${name} tidak bisa dicapai dengan Tab`);
}

async function signIn(page: Page) {
  await page.goto("/");
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD!);
  await page.keyboard.press("Enter");
  // Di ponsel daftar topik ada di balik tombol.
  const topics = page.getByRole("navigation", { name: "Topik" });
  await expect(topics.or(page.getByRole("button", { name: "Buka daftar topik" }))).toBeVisible();
}

async function createTopic(page: Page, name: string, model: string) {
  const menu = page.getByRole("button", { name: "Buka daftar topik" });
  if (await menu.isVisible()) {
    await tabTo(page, "Buka daftar topik");
    await page.keyboard.press("Enter");
  }
  await tabTo(page, "Topik baru");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Topik baru" })).toBeVisible();
  await tabTo(page, "Nama topik", "textbox");
  await page.keyboard.type(name);
  await page.keyboard.press("Tab");
  const choice = page.getByRole("radio", { name: new RegExp(`^${model}`) });
  for (let i = 0; i < 3 && !(await choice.isChecked()); i++) await page.keyboard.press("ArrowDown");
  await expect(choice).toBeChecked();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name, level: 2 })).toBeVisible();
}

const documentRow = (page: Page, topic: string, file: string) =>
  page
    .getByRole("list", { name: `Dokumen ${topic}` })
    .getByRole("listitem")
    .filter({ hasText: file });

async function uploadFile(page: Page, topic: string, name: string, mimeType: string, buffer: Buffer) {
  const area = page.getByRole("region", { name: `Topik ${topic}` });
  await expect(area.getByText("Jangan upload dokumen pribadi atau rahasia.")).toBeVisible();
  await area.getByLabel(`Tambah dokumen ke ${topic}`).setInputFiles({ name, mimeType, buffer });
  await tabTo(page, "Upload 1 dokumen");
  await page.keyboard.press("Enter");
}

test("salah password ditolak", async ({ page }) => {
  await page.goto("/");
  await accessible(page);
  await page.getByLabel("Password").fill("salah");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toHaveText("Password salah");
});

test("dari topik baru sampai jawaban bersumber, tanpa mouse", async ({ page }, info) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (entry) => entry.type() === "error" && problems.push(entry.text()));
  const run = `${info.project.name}-${Date.now().toString(36)}`;
  const [filled, other] = [`uji-a-${run}`, `uji-b-${run}`];

  await signIn(page);
  problems.length = 0; // 401 sebelum masuk memang tercatat di konsol.

  await createTopic(page, filled, "Qwen3 8B");
  await accessible(page);
  await uploadFile(page, filled, "kunci.pdf", "application/pdf", pdf());
  await expect(page.getByRole("region", { name: `Topik ${filled}` })).toContainText("Model pencarian: Qwen3 8B");
  const row = documentRow(page, filled, "kunci.pdf");
  await expect(row).toContainText("Siap ditanya", { timeout: 10 * 60_000 });
  await accessible(page);

  await page.keyboard.press("Shift+Tab");
  await tabTo(page, "Chat");
  await page.keyboard.press("Enter");
  await tabTo(page, `Pertanyaan untuk ${filled}`, "textbox");
  await page.keyboard.type(QUESTION);
  await page.keyboard.press("Enter");
  await expect(page.getByText("Jawaban selesai")).toBeAttached({ timeout: 60_000 });
  const answer = page.getByRole("article").last();
  await expect(answer).toContainText("laci hijau");
  await expect(answer).not.toContainText("Bukan dari dokumen");
  await tabTo(page, "Buka sumber 1");
  await page.keyboard.press("Enter");
  const source = page.getByRole("complementary", { name: "Isi sumber" });
  await expect(source.locator("blockquote")).toBeFocused();
  await expect(source).toContainText("kunci.pdf");
  await expect(source).toContainText(/hal\. .*2/);
  await expect(source.locator("blockquote")).toContainText(SECRET);
  await accessible(page);
  await page.screenshot({ path: info.outputPath("jawaban.png") });
  await page.keyboard.press("Escape");
  await expect(source).toBeHidden();
  await expect(answer.getByRole("button", { name: "Buka sumber 1" }).first()).toBeFocused();

  // Topik lain tidak pernah melihat kalimat itu.
  await createTopic(page, other, "OpenAI 3 small");
  await uploadFile(page, other, "lain.md", "text/markdown", Buffer.from("# Kebun\n\nMawar disiram setiap pagi."));
  await expect(documentRow(page, other, "lain.md")).toContainText("Siap ditanya", {
    timeout: 5 * 60_000,
  });
  const area = page.getByRole("region", { name: `Topik ${other}` });
  await area.getByRole("button", { name: "Chat" }).press("Enter");
  await area.getByRole("textbox", { name: `Pertanyaan untuk ${other}` }).fill(QUESTION);
  await page.keyboard.press("Enter");
  await expect(area.getByText("Jawaban selesai")).toBeAttached({ timeout: 60_000 });
  await expect(area.getByRole("article").last()).toContainText("Bukan dari dokumen.");
  expect(await area.innerText()).not.toContain("laci hijau");
  await accessible(page);
  await page.screenshot({ path: info.outputPath("bukan-dari-dokumen.png") });

  // Pertanyaan di luar topik ditolak, tanpa isi jawabannya.
  await area.getByRole("textbox", { name: `Pertanyaan untuk ${other}` }).fill("Bagaimana kode looping Python?");
  await page.keyboard.press("Enter");
  const refused = area.getByRole("article").last();
  await expect(refused).toContainText(`Tidak relevan dengan topik ${other}.`);
  await expect(refused).not.toContainText("Kunci biasanya");

  // Kuota gratis habis: model berbayar baru dipakai setelah tombolnya ditekan.
  await area.getByRole("textbox", { name: `Pertanyaan untuk ${other}` }).fill("Di mana kunci kuota?");
  await page.keyboard.press("Enter");
  const paid = area.getByRole("article").last();
  await expect(paid.getByRole("alert")).toContainText("Batas chat gratis tercapai");
  await expect(paid).not.toContainText("Kunci biasanya");
  await paid.getByRole("button", { name: "Lanjutkan berbayar" }).press("Enter");
  await expect(paid).toContainText("Kunci biasanya");
  await expect(paid).toContainText("lewat OpenRouter (berbayar)");

  await expect(page).toHaveTitle("Rak Dokumen");
  expect(problems).toEqual([]);
});

test("file rusak menampilkan alasannya", async ({ page }, info) => {
  const topic = `uji-c-${info.project.name}-${Date.now().toString(36)}`;
  await signIn(page);
  await createTopic(page, topic, "Qwen3 8B");
  await uploadFile(page, topic, "palsu.pdf", "application/pdf", Buffer.from("bukan pdf"));
  await expect(page.getByRole("alert").filter({ hasText: "palsu.pdf" })).toContainText(
    "Isi file tidak sesuai dengan jenisnya",
  );
  await uploadFile(page, topic, "rusak.pdf", "application/pdf", Buffer.from("%PDF-1.4 terpotong"));
  await expect(documentRow(page, topic, "rusak.pdf")).toContainText("Gagal:", {
    timeout: 60_000,
  });
});

test("semua data ditolak tanpa login", async ({ request }) => {
  const origin = process.env.E2E_URL!;
  expect((await request.get("/api/topics")).status()).toBe(401);
  for (const path of ["topics", "topics/x/documents", "chat"])
    expect((await request.post(`/api/${path}`, { headers: { origin }, data: {} })).status()).toBe(401);
});
