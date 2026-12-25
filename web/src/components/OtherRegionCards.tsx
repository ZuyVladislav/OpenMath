import React, { useState } from "react";
import type { Region } from "../types";

interface CardProps {
  region: Region;
  selected: boolean;
  onChange: (updated: Region) => void;
}

export const TextRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  return (
    <div className={`om-text-card om-text-${region.text_style}`}>
      <textarea
        className="om-text-area"
        rows={Math.max(1, (region.text || "").split("\n").length)}
        value={region.text}
        placeholder="Введите пояснительный текст или заголовок..."
        onChange={(e) => onChange({ ...region, text: e.target.value })}
      />
      {selected && (
        <div className="om-region-inspector" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Стиль:
            <select
              value={region.text_style}
              onChange={(e) =>
                onChange({ ...region, text_style: e.target.value as Region["text_style"] })
              }
            >
              <option value="title">Заголовок листа</option>
              <option value="heading">Заголовок раздела</option>
              <option value="body">Обычный текст</option>
              <option value="note">Примечание</option>
            </select>
          </label>
        </div>
      )}
    </div>
  );
};

export const TableRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  const updateCell = (rIdx: number, cIdx: number, val: string) => {
    const nextRows = region.rows.map((row, ri) =>
      ri === rIdx ? row.map((cell, ci) => (ci === cIdx ? val : cell)) : row
    );
    onChange({ ...region, rows: nextRows });
  };

  const updateHeader = (cIdx: number, val: string) => {
    const next = region.headers.map((h, i) => (i === cIdx ? val : h));
    onChange({ ...region, headers: next });
  };

  const addRow = () => {
    const cols = Math.max(region.headers.length, region.rows[0]?.length || 2);
    onChange({ ...region, rows: [...region.rows, Array(cols).fill("")] });
  };

  const addCol = () => {
    onChange({
      ...region,
      headers: [...region.headers, `Col ${region.headers.length + 1}`],
      rows: region.rows.map((r) => [...r, ""]),
    });
  };

  return (
    <div className="om-table-card">
      <div className="om-table-header-row">
        <input
          type="text"
          className="om-table-title-input"
          value={region.table_name}
          placeholder="Название таблицы / матрицы"
          onChange={(e) => onChange({ ...region, table_name: e.target.value })}
        />
        {selected && (
          <div className="om-table-actions">
            <button type="button" className="om-mini-btn" onClick={addRow}>
              + Строка
            </button>
            <button type="button" className="om-mini-btn" onClick={addCol}>
              + Столбец
            </button>
          </div>
        )}
      </div>
      <table className="om-eng-table">
        {region.headers.length > 0 && (
          <thead>
            <tr>
              {region.headers.map((h, ci) => (
                <th key={ci}>
                  <input
                    className="om-cell-input om-cell-hdr"
                    value={h}
                    onChange={(e) => updateHeader(ci, e.target.value)}
                  />
                </th>
              ))}
            </tr>
          </thead>
        )}
        <tbody>
          {region.rows.map((row, ri) => (
            <tr key={ri}>
              {row.map((cell, ci) => (
                <td key={ci}>
                  <input
                    className="om-cell-input"
                    value={String(cell)}
                    onChange={(e) => updateCell(ri, ci, e.target.value)}
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

export const PlotRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  const [hoverInfo, setHoverInfo] = useState<{
    pctX: number;
    xVal: number;
    readings: Array<{ label: string; y: number }>;
  } | null>(null);

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const series = region.result?.plot_series;
    if (!series || series.length === 0 || !series[0].x.length) return;
    const rect = e.currentTarget.getBoundingClientRect();
    // SVG inner plot margins (64/560 left, 24/560 right)
    const leftRatio = 64 / 560;
    const rightRatio = 1 - 24 / 560;
    const rel = (e.clientX - rect.left) / rect.width;
    if (rel < leftRatio || rel > rightRatio) {
      setHoverInfo(null);
      return;
    }
    const norm = (rel - leftRatio) / (rightRatio - leftRatio);
    const xs = series[0].x;
    const idx = Math.max(0, Math.min(xs.length - 1, Math.round(norm * (xs.length - 1))));
    const readings = series.map((s) => ({
      label: s.label,
      y: s.y[Math.min(idx, s.y.length - 1)] ?? 0,
    }));
    setHoverInfo({ pctX: rel * 100, xVal: xs[idx], readings });
  };

  return (
    <div className="om-plot-card">
      {region.result?.plot_svg ? (
        <div
          className="om-plot-interactive"
          onMouseMove={handleMouseMove}
          onMouseLeave={() => setHoverInfo(null)}
        >
          <div
            className="om-plot-svg"
            dangerouslySetInnerHTML={{ __html: region.result.plot_svg }}
          />
          {hoverInfo && (
            <>
              <div className="om-plot-crosshair" style={{ left: `${hoverInfo.pctX}%` }} />
              <div className="om-plot-tooltip">
                <span>
                  {region.plot_var || "x"} = <strong>{hoverInfo.xVal.toPrecision(4)}</strong>
                  {region.x_unit ? ` ${region.x_unit}` : ""}
                </span>
                {hoverInfo.readings.map((rd) => (
                  <span key={rd.label}>
                    {rd.label} = <strong>{rd.y.toPrecision(4)}</strong>
                    {region.y_unit ? ` ${region.y_unit}` : ""}
                  </span>
                ))}
              </div>
            </>
          )}
        </div>
      ) : (
        <div className="om-plot-empty">График будет построен после пересчёта...</div>
      )}
      {region.result && !region.result.ok && region.result.error && (
        <div className="om-error-banner">{region.result.error}</div>
      )}
      {selected && (
        <div className="om-region-inspector om-inspector-wrap" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Заголовок:
            <input
              className="om-mini-input om-w-140"
              value={region.plot_title}
              onChange={(e) => onChange({ ...region, plot_title: e.target.value })}
            />
          </label>
          <label>
            Функции (через ;):
            <input
              className="om-mini-input om-w-140"
              value={region.plot_exprs.join("; ")}
              onChange={(e) =>
                onChange({
                  ...region,
                  plot_exprs: e.target.value
                    .split(";")
                    .map((s) => s.trim())
                    .filter(Boolean),
                })
              }
            />
          </label>
          <label>
            Аргумент:
            <input
              className="om-mini-input om-w-45"
              value={region.plot_var}
              onChange={(e) => onChange({ ...region, plot_var: e.target.value })}
            />
          </label>
          <label>
            От:
            <input
              className="om-mini-input om-w-65"
              value={region.x_min}
              onChange={(e) => onChange({ ...region, x_min: e.target.value })}
            />
          </label>
          <label>
            До:
            <input
              className="om-mini-input om-w-65"
              value={region.x_max}
              onChange={(e) => onChange({ ...region, x_max: e.target.value })}
            />
          </label>
          <label>
            Ед. X:
            <input
              className="om-mini-input om-w-55"
              value={region.x_unit}
              onChange={(e) => onChange({ ...region, x_unit: e.target.value })}
            />
          </label>
          <label>
            Ед. Y:
            <input
              className="om-mini-input om-w-55"
              value={region.y_unit}
              onChange={(e) => onChange({ ...region, y_unit: e.target.value })}
            />
          </label>
          <label className="om-check-label">
            <input
              type="checkbox"
              checked={Boolean(region.log_x)}
              onChange={(e) => onChange({ ...region, log_x: e.target.checked })}
            />
            Log X
          </label>
          <label className="om-check-label">
            <input
              type="checkbox"
              checked={Boolean(region.log_y)}
              onChange={(e) => onChange({ ...region, log_y: e.target.checked })}
            />
            Log Y
          </label>
        </div>
      )}
    </div>
  );
};

export const SolveRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  const guessesText = Object.entries(region.guesses)
    .map(([k, v]) => `${k} := ${v}`)
    .join("\n");

  const handleGuessesChange = (txt: string) => {
    const next: Record<string, string> = {};
    const targets: string[] = [];
    for (const line of txt.split("\n")) {
      const idx = line.indexOf(":=");
      if (idx > 0) {
        const k = line.slice(0, idx).trim();
        const v = line.slice(idx + 2).trim();
        if (k) {
          next[k] = v;
          targets.push(k);
        }
      }
    }
    onChange({ ...region, guesses: next, targets });
  };

  return (
    <div className="om-solve-card">
      <div className="om-block-badge">Solve Block ({region.solve_mode.toUpperCase()})</div>
      <div className="om-solve-grid">
        <div>
          <div className="om-sublabel">Начальные приближения (Guess):</div>
          <textarea
            className="om-code-area"
            rows={Math.max(2, Object.keys(region.guesses).length)}
            value={guessesText}
            onChange={(e) => handleGuessesChange(e.target.value)}
          />
        </div>
        <div>
          <div className="om-sublabel">Ограничения (Constraints):</div>
          <textarea
            className="om-code-area"
            rows={Math.max(2, region.constraints.length)}
            value={region.constraints.join("\n")}
            onChange={(e) =>
              onChange({
                ...region,
                constraints: e.target.value.split("\n").map((s) => s.trim()).filter(Boolean),
              })
            }
          />
        </div>
      </div>

      {region.solve_mode !== "find" && (
        <div className="om-solve-obj">
          <span className="om-sublabel">Целевая функция:</span>
          <input
            className="om-raw-input"
            value={region.objective}
            onChange={(e) => onChange({ ...region, objective: e.target.value })}
          />
        </div>
      )}

      {region.result?.ok && region.result.display_value && (
        <div className="om-solve-result">Решение: {region.result.display_value}</div>
      )}
      {region.result && !region.result.ok && region.result.error && (
        <div className="om-error-banner">{region.result.error}</div>
      )}

      {selected && (
        <div className="om-region-inspector" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Режим:
            <select
              value={region.solve_mode}
              onChange={(e) =>
                onChange({ ...region, solve_mode: e.target.value as Region["solve_mode"] })
              }
            >
              <option value="find">Find (система уравнений)</option>
              <option value="minimize">Minimize</option>
              <option value="maximize">Maximize</option>
            </select>
          </label>
        </div>
      )}
    </div>
  );
};

export const ProgramRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  return (
    <div className="om-program-card">
      <div className="om-program-header">
        <span className="om-block-badge">
          {region.program_lang === "mathcad" ? "Program (Mathcad)" : "Script (Python)"}
        </span>
        <input
          className="om-mini-input"
          placeholder="Переменная результата"
          value={region.program_target}
          onChange={(e) => onChange({ ...region, program_target: e.target.value })}
        />
        <span className="om-prog-assign">:=</span>
      </div>
      <div className="om-program-body">
        <div className="om-program-bar" />
        <textarea
          className="om-code-area"
          rows={Math.max(4, (region.program_code || "").split("\n").length + 2)}
          value={region.program_code}
          onChange={(e) => onChange({ ...region, program_code: e.target.value })}
        />
      </div>
      {region.result?.ok && region.result.display_value && (
        <div className="om-solve-result">
          ⇒ {region.result.display_value} {region.result.unit}
        </div>
      )}
      {region.result && !region.result.ok && region.result.error && (
        <div className="om-error-banner">{region.result.error}</div>
      )}
      {selected && (
        <div className="om-region-inspector" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Язык:
            <select
              value={region.program_lang}
              onChange={(e) =>
                onChange({ ...region, program_lang: e.target.value as Region["program_lang"] })
              }
            >
              <option value="mathcad">Mathcad (←, if/for/while)</option>
              <option value="python">Python (Prime 11-12)</option>
            </select>
          </label>
          <label>
            Ед. вывода:
            <input
              className="om-mini-input"
              placeholder="mm, MPa"
              value={region.program_result_unit}
              onChange={(e) => onChange({ ...region, program_result_unit: e.target.value })}
            />
          </label>
        </div>
      )}
    </div>
  );
};
