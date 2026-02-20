import { useState } from "react";
import { type State, states } from "../states";

const GROUPS = ["Masuk", "Topik", "Dokumen", "Chat"] as const;

export function Controls({ first, onShow }: { first: State; onShow: (state: State) => void }) {
  const [current, setCurrent] = useState(first.id);
  return (
    <form aria-label="Kendali prototipe">
      <strong>Prototipe, data contoh</strong>
      <label>
        Layar
        <select
          value={current}
          onChange={(event) => {
            setCurrent(event.target.value);
            onShow(states.find((state) => state.id === event.target.value)!);
          }}
        >
          {GROUPS.map((group) => (
            <optgroup key={group} label={group}>
              {states
                .filter((state) => state.group === group)
                .map((state) => (
                  <option key={state.id} value={state.id}>
                    {state.label}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
      </label>
    </form>
  );
}
