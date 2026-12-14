import type { PaletteState } from "../commands";

export function SlashPalette({
  palette,
  selected,
  onSelect,
  onApply,
}: {
  palette: PaletteState;
  selected: number;
  onSelect: (index: number) => void;
  onApply: (index: number) => void;
}) {
  if (!palette.entries.length) return null;
  return (
    <div className="slash-palette" role="listbox" aria-label="Slash commands">
      <div className="slash-head">
        <span>{palette.header}</span>
        <span className="slash-hint">↑↓ select · Tab complete · Esc close</span>
      </div>
      <div className="slash-list">
        {palette.entries.map((entry, index) => (
          <button
            type="button"
            key={`${entry.label}-${index}`}
            className={`slash-item ${index === selected ? "active" : ""}`}
            onMouseEnter={() => onSelect(index)}
            onMouseDown={(event) => {
              event.preventDefault();
              onApply(index);
            }}
          >
            <span className="slash-label">{entry.label}</span>
            <span className="slash-desc">{entry.description}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
