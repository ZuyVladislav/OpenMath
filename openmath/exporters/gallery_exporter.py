"""Offline monochrome HTML calculations gallery/portal exporter (`openmath gallery`).

Scans a directory of `.omath.json` worksheets, evaluates each sheet, runs quality audit and
design checks, extracts key output results and mini SVG plots, and builds a self-contained
zero-CDN offline HTML portal with live search and grade/check filtering.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import html
import pathlib
from typing import Any

from openmath.exporters.html_exporter import _sanitize_inline_svg


def _pick_key_outputs(ws: Any, limit: int = 5) -> list[tuple[str, str]]:
    """Extract concise (name, formatted_value) pairs for a gallery card."""
    preferred: list[tuple[str, str]] = []
    fallback: list[tuple[str, str]] = []

    for r in ws.sorted_regions():
        if r.kind != "math" or r.result is None or not r.result.ok:
            continue
        disp = (r.result.display_value or "").strip()
        if not disp:
            continue
        unit = (r.result.unit or "").strip()
        val_str = f"{disp} {unit}".strip() if unit else disp
        label = (r.alias or "").strip()
        if not label:
            expr = (r.expression or "").strip()
            if ":=" in expr:
                label = expr.split(":=", 1)[0].strip()
            elif "=" in expr:
                label = expr.split("=", 1)[0].strip()
            else:
                label = expr[:24]
        if not label or "(" in label:
            continue
        pair = (label, val_str)
        if r.alias_role == "output":
            preferred.append(pair)
        elif r.operator in ("define_eval", "eval"):
            fallback.append(pair)

    chosen = preferred if preferred else fallback
    # Deduplicate keeping last value per variable
    seen: dict[str, str] = {}
    order: list[str] = []
    for k, v in chosen:
        if k not in seen:
            order.append(k)
        seen[k] = v
    return [(k, seen[k]) for k in order[:limit]]


def _extract_first_svg(ws: Any) -> str:
    for r in ws.sorted_regions():
        if r.kind == "plot" and r.result is not None and r.result.ok and r.result.plot_svg:
            svg = r.result.plot_svg.strip()
            if "<svg" in svg:
                return svg
    return ""


def _render_gallery_html(title: str, summary: dict[str, Any], items: list[dict[str, Any]]) -> str:
    cards_html: list[str] = []
    for it in items:
        grade = html.escape(str(it["grade"]))
        score = int(it["score"])
        chk_tot = int(it["checks_total"])
        chk_pass = int(it["checks_passed"])
        chk_ok = bool(it["checks_ok"])
        chk_badge = (
            f"Checks {chk_pass}/{chk_tot} PASS"
            if chk_tot > 0 and chk_ok
            else (f"Checks {chk_pass}/{chk_tot} FAIL" if chk_tot > 0 else "No checks")
        )
        doc_code = html.escape(str(it.get("document_code") or ""))
        code_pill = f'<span class="pill">{doc_code}</span>' if doc_code else ""
        chk_cls = "pill pill-ok" if (chk_tot == 0 or chk_ok) else "pill pill-warn"

        rows_html = "".join(
            f"<tr><td class='k'>{html.escape(k)}</td><td class='v'>{html.escape(v)}</td></tr>"
            for k, v in it["outputs"]
        )
        table_html = (
            f"<table class='kv'><tbody>{rows_html}</tbody></table>"
            if rows_html
            else "<p class='muted'>No scalar outputs</p>"
        )
        svg_block = f"<div class='svg-box'>{_sanitize_inline_svg(str(it['plot_svg']))}</div>" if it.get("plot_svg") else ""
        search_blob = html.escape(
            f"{it['title']} {it['filename']} {it.get('description', '')} {doc_code} {grade}".lower()
        )

        cards_html.append(
            f"""<article class="card" data-search="{search_blob}" data-grade="{grade}" data-checks="{'pass' if chk_ok else 'fail'}">
  <header class="card-head">
    <div>
      <h2>{html.escape(str(it['title']))}</h2>
      <div class="meta">{html.escape(str(it['filename']))} &middot; {it['regions']} regions</div>
    </div>
    <div class="badges">
      {code_pill}
      <span class="pill pill-grade">Grade {grade} ({score}/100)</span>
      <span class="{chk_cls}">{html.escape(chk_badge)}</span>
    </div>
  </header>
  <p class="desc">{html.escape(str(it.get('description') or ''))}</p>
  {table_html}
  {svg_block}
</article>"""
        )

    cards_joined = "\n".join(cards_html)
    esc_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{esc_title}</title>
<style>
  :root {{ --bg:#ffffff; --fg:#111111; --muted:#555555; --line:#111111; --soft:#d8d8d8; --panel:#fafafa; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:28px 32px; background:var(--bg); color:var(--fg); font-family:"Segoe UI", -apple-system, BlinkMacSystemFont, "Liberation Sans", sans-serif; line-height:1.42; }}
  .wrap {{ max-width:1260px; margin:0 auto; }}
  header.top {{ border-bottom:2px solid var(--line); padding-bottom:16px; margin-bottom:20px; display:flex; flex-wrap:wrap; justify-content:space-between; align-items:flex-end; gap:16px; }}
  header.top h1 {{ margin:0; font-size:24px; letter-spacing:-0.01em; }}
  .subtitle {{ color:var(--muted); font-size:13px; margin-top:4px; }}
  .kpi-row {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:12px; margin-bottom:18px; }}
  .kpi {{ border:1px solid var(--line); padding:10px 14px; background:var(--bg); }}
  .kpi .num {{ font-size:22px; font-weight:700; font-variant-numeric:tabular-nums; }}
  .kpi .lbl {{ font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:0.04em; }}
  .toolbar {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:18px; }}
  .toolbar input[type="search"] {{ flex:1 1 280px; padding:8px 11px; border:1px solid var(--line); font-size:14px; background:#fff; color:#111; }}
  .toolbar select {{ padding:8px 10px; border:1px solid var(--line); font-size:13px; background:#fff; color:#111; }}
  .count {{ font-size:13px; color:var(--muted); }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(370px, 1fr)); gap:16px; }}
  .card {{ border:1px solid var(--line); padding:14px 16px; background:var(--bg); display:flex; flex-direction:column; gap:10px; }}
  .card.hidden {{ display:none; }}
  .card-head {{ display:flex; flex-direction:column; gap:8px; border-bottom:1px solid var(--soft); padding-bottom:8px; }}
  .card-head h2 {{ margin:0; font-size:16px; line-height:1.3; }}
  .meta {{ font-size:12px; color:var(--muted); font-family:ui-monospace, Consolas, monospace; }}
  .badges {{ display:flex; flex-wrap:wrap; gap:6px; }}
  .pill {{ display:inline-block; border:1px solid var(--line); padding:2px 7px; font-size:11px; font-weight:600; background:#fff; }}
  .pill-grade {{ background:#111; color:#fff; }}
  .pill-warn {{ border-style:dashed; }}
  .desc {{ margin:0; font-size:13px; color:#222; }}
  table.kv {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
  table.kv td {{ border-top:1px solid var(--soft); padding:4px 6px; }}
  table.kv td.k {{ font-family:ui-monospace, Consolas, monospace; font-weight:600; width:44%; }}
  table.kv td.v {{ font-family:ui-monospace, Consolas, monospace; text-align:right; }}
  .svg-box {{ border:1px solid var(--soft); padding:6px; background:#fff; overflow:hidden; }}
  .svg-box svg {{ width:100%; height:auto; max-height:190px; display:block; }}
  .muted {{ color:var(--muted); font-size:12px; margin:0; }}
  footer {{ margin-top:26px; padding-top:12px; border-top:1px solid var(--soft); font-size:12px; color:var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <div>
      <h1>{esc_title}</h1>
      <div class="subtitle">Offline engineering worksheet catalog &middot; OpenMath standalone portal</div>
    </div>
    <div class="count" id="visible-count">Shown: {summary['total_sheets']} / {summary['total_sheets']}</div>
  </header>

  <section class="kpi-row">
    <div class="kpi"><div class="num">{summary['total_sheets']}</div><div class="lbl">Worksheets</div></div>
    <div class="kpi"><div class="num">{summary['grade_a_pct']}%</div><div class="lbl">Grade A ({summary['grade_a_count']}/{summary['total_sheets']})</div></div>
    <div class="kpi"><div class="num">{summary['checks_passed_sheets']}/{summary['total_sheets']}</div><div class="lbl">Design Checks OK</div></div>
    <div class="kpi"><div class="num">{summary['plots_count']}</div><div class="lbl">Embedded SVG Plots</div></div>
  </section>

  <section class="toolbar">
    <input id="q" type="search" placeholder="Search by title, code, filename, or topic..." aria-label="Search worksheets" />
    <select id="grade-filter" aria-label="Filter by audit grade">
      <option value="all">All grades</option>
      <option value="A">Grade A only</option>
      <option value="B">Grade B</option>
      <option value="C">Grade C / lower</option>
    </select>
    <select id="checks-filter" aria-label="Filter by checks">
      <option value="all">All check states</option>
      <option value="pass">Checks PASS</option>
      <option value="fail">Checks FAIL</option>
    </select>
  </section>

  <main class="grid" id="cards">
{cards_joined}
  </main>

  <footer>Generated locally by OpenMath CLI (<code>openmath gallery</code>) &middot; 100% offline, zero external assets.</footer>
</div>
<script>
(function() {{
  var q = document.getElementById('q');
  var gf = document.getElementById('grade-filter');
  var cf = document.getElementById('checks-filter');
  var cards = Array.prototype.slice.call(document.querySelectorAll('.card'));
  var cnt = document.getElementById('visible-count');
  function apply() {{
    var needle = (q.value || '').trim().toLowerCase();
    var g = gf.value;
    var c = cf.value;
    var shown = 0;
    cards.forEach(function(el) {{
      var hay = el.getAttribute('data-search') || '';
      var eg = el.getAttribute('data-grade') || '';
      var ec = el.getAttribute('data-checks') || '';
      var okQ = !needle || hay.indexOf(needle) !== -1;
      var okG = (g === 'all') || (g === 'C' ? (eg !== 'A' && eg !== 'B') : eg === g);
      var okC = (c === 'all') || (ec === c);
      if (okQ && okG && okC) {{ el.classList.remove('hidden'); shown++; }}
      else {{ el.classList.add('hidden'); }}
    }});
    cnt.textContent = 'Shown: ' + shown + ' / ' + cards.length;
  }}
  q.addEventListener('input', apply);
  gf.addEventListener('change', apply);
  cf.addEventListener('change', apply);
}})();
</script>
</body>
</html>
"""


def render_gallery_html_string(
    source_dir: str | pathlib.Path,
    *,
    title: str = "OpenMath Engineering Calculations Gallery",
) -> tuple[str, dict[str, Any]]:
    """Scan ``source_dir`` for ``*.omath.json`` worksheets and return ``(html_str, summary_dict)``."""
    from openmath.audit_sheet import audit_worksheet
    from openmath.checks import extract_design_checks
    from openmath.engine.evaluator import evaluate_worksheet
    from openmath.sdk import Sheet

    src = pathlib.Path(source_dir)
    if not src.is_dir():
        raise FileNotFoundError(f"Gallery source directory not found: {src}")

    files = sorted(src.glob("*.omath.json"), key=lambda p: (0 if p.stem.startswith("beam_bending_sopromat") else 1, p.name.lower()))
    items: list[dict[str, Any]] = []

    for fpath in files:
        ws = evaluate_worksheet(Sheet.from_file(fpath).worksheet)
        aud = audit_worksheet(ws)
        chk = extract_design_checks(ws, auto_evaluate=False)
        outputs = _pick_key_outputs(ws, limit=5)
        svg = _extract_first_svg(ws)
        doc_code = ""
        if ws.page_settings and ws.page_settings.gost_stamp:
            doc_code = str(ws.page_settings.gost_stamp.document_code or "")
        items.append(
            {
                "filename": fpath.name,
                "title": ws.title or fpath.stem,
                "description": ws.description or "",
                "document_code": doc_code,
                "regions": len(ws.regions),
                "grade": aud.grade,
                "score": int(aud.score),
                "checks_total": int(chk.total_checks),
                "checks_passed": int(chk.passed),
                "checks_ok": bool(chk.ok),
                "outputs": outputs,
                "plot_svg": svg,
            }
        )

    total = len(items)
    grade_a_n = sum(1 for it in items if it["grade"] == "A")
    checks_ok_n = sum(1 for it in items if it["checks_ok"])
    plots_n = sum(1 for it in items if it["plot_svg"])
    summary = {
        "ok": True,
        "total_sheets": total,
        "grade_a_count": grade_a_n,
        "grade_a_pct": round((grade_a_n / total) * 100.0, 1) if total else 0.0,
        "checks_passed_sheets": checks_ok_n,
        "plots_count": plots_n,
    }

    html_doc = _render_gallery_html(title, summary, items)
    meta = {
        **summary,
        "sheets": [
            {
                "filename": it["filename"],
                "title": it["title"],
                "grade": it["grade"],
                "score": it["score"],
                "checks_total": it["checks_total"],
                "checks_passed": it["checks_passed"],
                "checks_ok": it["checks_ok"],
                "has_plot": bool(it["plot_svg"]),
            }
            for it in items
        ],
    }
    return html_doc, meta


def build_gallery_html(
    source_dir: str | pathlib.Path,
    out_html: str | pathlib.Path,
    *,
    title: str = "OpenMath Engineering Calculations Gallery",
) -> dict[str, Any]:
    """Scan ``source_dir`` for ``*.omath.json`` worksheets and export a standalone offline HTML gallery."""
    html_doc, meta = render_gallery_html_string(source_dir, title=title)
    out = pathlib.Path(out_html)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_doc, encoding="utf-8", newline="\n")
    return {**meta, "output_path": str(out.resolve())}
