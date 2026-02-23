import "@fontsource-variable/hanken-grotesk";
import { createRoot, type Root } from "react-dom/client";
import { App } from "../../src/App";
import "../../src/style.css";
import { type State, states } from "../states";
import { Controls } from "./Controls";
import { serve } from "./server";
import "./gallery.css";

const find = <T extends Element>(selector: string) =>
  [...document.querySelectorAll<T>(selector)].find((element) => element.checkVisibility());

async function until<T>(get: () => T | undefined | null | false): Promise<T> {
  for (let i = 0; i < 400; i++) {
    const value = get();
    if (value) return value;
    await new Promise((done) => setTimeout(done, 25));
  }
  throw new Error(`Langkah galeri tidak selesai: ${get}`);
}

const button = (name: string) =>
  until(() =>
    [...document.querySelectorAll<HTMLButtonElement>("#root button, [role=dialog] button")].find(
      (one) => one.checkVisibility() && !one.disabled && (one.ariaLabel ?? one.innerText).trim().startsWith(name),
    ),
  );

function type(field: HTMLInputElement | HTMLTextAreaElement, value: string) {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value")!.set!.call(field, value);
  field.dispatchEvent(new Event("input", { bubbles: true }));
}

const narrow = () => innerWidth < 768;

async function play(state: State) {
  for (const step of state.steps ?? []) {
    if ("password" in step) {
      const field = await until(() => find<HTMLInputElement>("#password"));
      type(field, step.password);
      (await button("Masuk")).click();
    } else if ("menu" in step) {
      if (narrow()) (await button("Buka daftar topik")).click();
    } else if ("newTopic" in step) {
      if (narrow()) (await button("Buka daftar topik")).click();
      (await button("Topik baru")).click();
      const field = await until(() => find<HTMLInputElement>("#topic-name"));
      if (!step.newTopic) continue;
      type(field, step.newTopic);
      (await button("Buat topik")).click();
    } else if ("view" in step) {
      (await button(step.view)).click();
    } else if ("files" in step) {
      const field = await until(() =>
        find<HTMLElement>("section input[type=file]")?.closest("label")?.querySelector("input"),
      );
      const data = new DataTransfer();
      for (const [name, size] of step.files) data.items.add(new File([new Uint8Array(size)], name));
      field.files = data.files;
      field.dispatchEvent(new Event("change", { bubbles: true }));
      if (step.send) (await button("Upload 1")).click();
    } else if ("pay" in step) {
      (await button("Lanjutkan berbayar")).click();
    } else if ("source" in step) {
      (await button(`Buka sumber ${step.source}`)).click();
    } else {
      const before = document.querySelectorAll("article").length;
      const field = await until(() => find<HTMLTextAreaElement>("textarea:not(:disabled)"));
      type(field, step.ask);
      (await button("Tanya")).click();
      await until(() => document.querySelectorAll("article").length > before);
      if (step !== state.steps!.at(-1) && !("pay" in state.steps!.at(-1)!))
        await until(() =>
          [...document.querySelectorAll("[role=status]")].some((e) => e.textContent === "Jawaban selesai"),
        );
    }
  }
  document.documentElement.dataset.ready = state.id;
}

const options = new URLSearchParams(location.search);
const page = document.documentElement.dataset;

let root: Root | undefined;
function show(state: State) {
  root?.unmount();
  delete page.ready;
  serve(state, options.has("bare") ? 0 : 350);
  root = createRoot(document.getElementById("root")!);
  root.render(<App />);
  play(state);
}

const first =
  states.find((state) => state.id === options.get("state")) ?? states.find((state) => state.id === "bersumber")!;
if (!options.has("bare"))
  createRoot(document.getElementById("controls")!).render(<Controls first={first} onShow={show} />);
show(first);
