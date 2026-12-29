"""Render a deep-dive manifest as one self-contained presentation HTML file."""

from __future__ import annotations

import html
import math
from urllib.parse import quote, quote_plus
from typing import Any, Mapping

from mtg.bracket_rules import bracket_name
from mtg.deck_brief import COMMANDER_ROLES, WIN_PLANS

_CSS = """
:root{--ink:#1f2328;--muted:#57606a;--line:#d8dee4;--bg:#ffffff;--soft:#f6f8fa;--accent:#0969da;--good:#1a7f37;--warn:#9a6700;--bad:#cf222e;--page-bg:#eef1f4;--hover:#e7edf5;--bar-bg:#e7edf5;--note-bg:#ddf4ff;--note-line:#0969da;--note-warn-bg:#fff8c5;--note-warn-line:#bf8700;--note-bad-bg:#ffebe9;--note-bad-line:#cf222e;--pill-good-bg:#dafbe1;--pill-good-line:#4ac26b;--pill-good-ink:#116329;--pill-warn-bg:#fff8c5;--pill-warn-line:#eac54f;--pill-warn-ink:#7d4e00;--pill-bad-bg:#ffebe9;--pill-bad-line:#ff8182;--pill-bad-ink:#a40e26}
:root[data-theme="dark"]{--ink:#e6edf3;--muted:#8b949e;--line:#30363d;--bg:#0d1117;--soft:#161b22;--accent:#58a6ff;--good:#3fb950;--warn:#d29922;--bad:#f85149;--page-bg:#010409;--hover:#21262d;--bar-bg:#21262d;--note-bg:#0c2d6b;--note-line:#1f6feb;--note-warn-bg:#2d2300;--note-warn-line:#9e6a03;--note-bad-bg:#3d1214;--note-bad-line:#da3633;--pill-good-bg:#12261e;--pill-good-line:#2ea043;--pill-good-ink:#3fb950;--pill-warn-bg:#2d2300;--pill-warn-line:#9e6a03;--pill-warn-ink:#d29922;--pill-bad-bg:#3d1214;--pill-bad-line:#da3633;--pill-bad-ink:#f85149}
*{box-sizing:border-box}
body{margin:0;background:var(--page-bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.page{max-width:1120px;margin:24px auto;background:var(--bg);box-shadow:0 10px 40px rgba(31,35,40,.12);border-radius:12px;overflow:visible}
.hero{display:flex;gap:28px;align-items:center;padding:34px 38px;background:linear-gradient(135deg,#0b1f3a,#123b6d 55%,#1f5f8b);color:#fff;border-radius:12px 12px 0 0}
.hero-art img{width:220px;border-radius:12px;box-shadow:0 8px 24px rgba(0,0,0,.4);display:block}
.hero-art .ph{width:220px;height:308px;border:1px dashed rgba(255,255,255,.4);border-radius:12px;display:grid;place-items:center;color:rgba(255,255,255,.7)}
.hero-copy{flex:1;min-width:0}
.eyebrow{text-transform:uppercase;letter-spacing:.14em;font-size:12px;color:#b9d6f2;font-weight:700}
h1{margin:.2rem 0 .3rem;font-size:2.1rem;line-height:1.1}
.commander{font-size:1.05rem;color:#dbeafe;margin:0 0 .7rem}
.badges{display:flex;flex-wrap:wrap;gap:.45rem;margin:.7rem 0}
.badge{background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.22);padding:.18rem .55rem;border-radius:999px;font-size:.78rem}
.generated{color:#b9d6f2;font-size:.78rem;margin:.2rem 0 0}
nav.toc{display:flex;flex-wrap:wrap;gap:.35rem;padding:.8rem 38px;border-bottom:1px solid var(--line);background:var(--soft);font-size:.78rem;position:sticky;top:0;z-index:30;box-shadow:0 1px 0 rgba(31,35,40,.04)}
nav.toc a{color:var(--muted);text-decoration:none;padding:.25rem .5rem;border-radius:999px}
nav.toc a:hover{background:var(--hover);color:var(--accent)}
main{padding:8px 38px 34px}
section{padding:22px 0;border-bottom:1px solid var(--line);scroll-margin-top:3.4rem}
section:last-child{border-bottom:0}
h2{margin:0 0 .8rem;font-size:1.25rem}
h3{margin:1rem 0 .4rem;font-size:.98rem;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
p{margin:.4rem 0}
.muted{color:var(--muted)}
.small{font-size:.78rem}
.grid{display:grid;gap:12px}
.grid.four{grid-template-columns:repeat(4,minmax(0,1fr))}
.grid.three{grid-template-columns:repeat(3,minmax(0,1fr))}
.grid.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.stat{background:var(--soft);border:1px solid var(--line);border-radius:9px;padding:.7rem .8rem}
.stat span{display:block;font-size:.7rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.stat strong{font-size:1.35rem}
.card{background:var(--soft);border:1px solid var(--line);border-radius:9px;padding:.8rem}
.card svg{display:block;margin:0 auto;max-width:100%;height:auto}
ul{margin:.35rem 0 .6rem;padding-left:1.1rem}
li{margin:.22rem 0}
.radar{display:flex;justify-content:center;margin:.4rem 0 .8rem}
.radar svg{max-width:100%;height:auto}
.commentary{background:var(--soft);border:1px solid var(--line);border-radius:9px;padding:.8rem 1rem;margin:.6rem 0}
.commentary h3{margin-top:0}
.commentary li{margin:.4rem 0}
table{width:100%;border-collapse:collapse;font-size:.82rem;margin:.5rem 0}
th,td{text-align:left;padding:.35rem .4rem;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:.68rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
td.num{text-align:left;white-space:nowrap;font-variant-numeric:tabular-nums}
.bar{height:8px;border-radius:99px;background:var(--bar-bg);overflow:hidden;min-width:80px}
.bar i{display:block;height:100%;background:var(--accent)}
.bar.under i{background:var(--warn)}
.bar.surplus i{background:var(--good)}
.pill{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:.08rem .45rem;font-size:.7rem;color:var(--muted)}
.pill.warn{border-color:var(--pill-warn-line);background:var(--pill-warn-bg);color:var(--pill-warn-ink)}
.pill.bad{border-color:var(--pill-bad-line);background:var(--pill-bad-bg);color:var(--pill-bad-ink)}
.pill.good{border-color:var(--pill-good-line);background:var(--pill-good-bg);color:var(--pill-good-ink)}
.note{border-left:3px solid var(--note-line);background:var(--note-bg);padding:.55rem .75rem;border-radius:0 7px 7px 0;margin:.6rem 0;font-size:.85rem}
.note.warn{border-left-color:var(--note-warn-line);background:var(--note-warn-bg)}
.note.bad{border-left-color:var(--note-bad-line);background:var(--note-bad-bg)}
.help{background:var(--soft);border:1px solid var(--line);border-radius:9px;padding:.7rem .85rem;margin:.5rem 0 .9rem;font-size:.8rem;line-height:1.55;color:var(--muted)}
.help strong{color:var(--ink)}
.help p{margin:.25rem 0}
.help ul{margin:.3rem 0 0;padding-left:1.1rem}
.help li{margin:.25rem 0}

.card-grid{display:flex;flex-wrap:wrap;gap:.55rem;margin:.5rem 0}
.card-chip{width:118px;font-size:.7rem;text-align:center;color:var(--muted)}
.card-chip img{width:118px;border-radius:7px;display:block;box-shadow:0 2px 8px rgba(31,35,40,.15)}
.card-chip .card-ph{width:118px;height:165px;border:1px dashed var(--line);border-radius:7px;display:grid;place-items:center;font-size:.65rem;color:var(--muted);background:var(--soft)}
.card-chip span{display:block;margin-top:.25rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
footer{padding:18px 38px 34px;color:var(--muted);font-size:.75rem}
.axis-legend{margin:.5rem 0 .9rem;border:1px solid var(--line);border-radius:9px;background:var(--soft);padding:.7rem .85rem}
.axis-legend h3{margin:0 0 .4rem;font-size:.76rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.axis-legend dl{margin:0;display:grid;grid-template-columns:8rem minmax(0,1fr);gap:.35rem .6rem;font-size:.8rem}
.axis-legend dt{font-weight:600;color:var(--ink)}
.axis-legend dd{margin:0;color:var(--muted);line-height:1.5}
.axis-legend .feeds{display:block;font-size:.72rem;margin-top:.1rem}
a.card-link{color:var(--accent);text-decoration:none}
a.card-link:hover{text-decoration:underline}
.theme-toggle{margin-left:auto;border:1px solid var(--line);background:var(--bg);color:var(--ink);border-radius:999px;padding:.2rem .55rem;font:inherit;font-size:.72rem;cursor:pointer}
.theme-toggle:hover{border-color:var(--accent);color:var(--accent)}
.radar-grid{stroke:var(--line)}
.radar-value{fill:var(--accent);stroke:var(--accent)}
.radar-label{fill:var(--ink)}
.radar-label-sub{fill:var(--muted)}
.curve-bar{fill:var(--accent)}
.curve-label{fill:var(--muted)}
.curve-axis{stroke:var(--line)}
[data-theme="dark"] .page{box-shadow:0 10px 40px rgba(0,0,0,.65)}
[data-theme="dark"] .hero{background:linear-gradient(135deg,#050d18,#0b2340 55%,#123b5c)}
@media print{:root[data-theme="dark"]{--ink:#1f2328;--muted:#57606a;--line:#d8dee4;--bg:#fff;--soft:#f6f8fa;--accent:#0969da;--good:#1a7f37;--warn:#9a6700;--bad:#cf222e;--page-bg:#fff;--hover:#e7edf5;--bar-bg:#e7edf5;--note-bg:#ddf4ff;--note-line:#0969da;--note-warn-bg:#fff8c5;--note-warn-line:#bf8700;--note-bad-bg:#ffebe9;--note-bad-line:#cf222e;--pill-good-bg:#dafbe1;--pill-good-line:#4ac26b;--pill-good-ink:#116329;--pill-warn-bg:#fff8c5;--pill-warn-line:#eac54f;--pill-warn-ink:#7d4e00;--pill-bad-bg:#ffebe9;--pill-bad-line:#ff8182;--pill-bad-ink:#a40e26}.theme-toggle{display:none}body{background:#fff}.page{box-shadow:none;margin:0;max-width:none;border-radius:0}.hero{background:#0b1f3a!important;-webkit-print-color-adjust:exact;print-color-adjust:exact}nav.toc{display:none}section{break-inside:avoid}}
"""


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _scryfall_url(card_or_name: Any) -> str:
    """Direct card page when the printing is known, otherwise an exact-name search."""
    if isinstance(card_or_name, Mapping):
        code = str(card_or_name.get("setCode") or "").strip()
        number = str(card_or_name.get("number") or "").strip()
        name = str(card_or_name.get("name") or "").strip()
        if code and number:
            return (
                "https://scryfall.com/card/"
                + quote(code.lower(), safe="")
                + "/"
                + quote(number, safe="")
            )
    else:
        name = str(card_or_name or "").strip()
    if not name:
        return ""
    return "https://scryfall.com/search?q=" + quote_plus(f'!"{name}"')


def _card_link(card_or_name: Any, *, bold: bool = False) -> str:
    if isinstance(card_or_name, Mapping):
        name = str(card_or_name.get("name") or "").strip()
    else:
        name = str(card_or_name or "").strip()
    if not name:
        return ""
    href = _scryfall_url(card_or_name)
    esc_name = _esc(name)
    if not href:
        return f"<strong>{esc_name}</strong>" if bold else esc_name
    link = (
        f"<a class='card-link' href='{_esc(href)}' target='_blank' "
        f"rel='noopener noreferrer'>{esc_name}</a>"
    )
    return f"<strong>{link}</strong>" if bold else link


def _pct(value: Any, digits: int = 0) -> str:
    number = _num(value)
    return "—" if number is None else f"{number:.{digits}%}"


def _num(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _list(items: Any) -> list[str]:
    if isinstance(items, str):
        return [items.strip()] if items.strip() else []
    if isinstance(items, (list, tuple)):
        return [str(item).strip() for item in items if str(item).strip()]
    return []


def _radar_svg(axes: list[Mapping[str, Any]]) -> str:
    if not axes:
        return ""
    # Extra canvas padding keeps long axis labels (Consistency, Interaction,
    # Resilience) inside the viewBox instead of clipping at the edges.
    width, height = 480, 420
    cx, cy = width / 2, height / 2
    radius = 130
    count = len(axes)

    def point(index: int, value: float) -> tuple[float, float]:
        angle = -math.pi / 2 + index * (2 * math.pi / count)
        return cx + math.cos(angle) * radius * value, cy + math.sin(angle) * radius * value

    def polygon(getter, color: str, dashed: bool = False, cls: str = "radar-value") -> str:
        pts = []
        for index, axis in enumerate(axes):
            value = _num(getter(axis)) or 0.0
            x, y = point(index, max(0.0, min(1.0, value)))
            pts.append(f"{x:.1f},{y:.1f}")
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        return (
            f'<polygon class="{cls}" points="{" ".join(pts)}" fill="{color}" '
            f'fill-opacity="0.16" stroke="{color}" stroke-width="1.7"{dash}/>'
        )

    rings = ""
    for level in (0.25, 0.5, 0.75, 1.0):
        pts = []
        for index in range(count):
            x, y = point(index, level)
            pts.append(f"{x:.1f},{y:.1f}")
        rings += (
            f'<polygon class="radar-grid" points="{" ".join(pts)}" fill="none" '
            'stroke="#d8dee4" stroke-width="1"/>'
        )
    spokes = ""
    labels = ""
    for index, axis in enumerate(axes):
        x, y = point(index, 1.0)
        spokes += (
            f'<line class="radar-grid" x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" '
            'stroke="#d8dee4" stroke-width="1"/>'
        )
        lx, ly = point(index, 1.22)
        anchor = "middle" if abs(lx - cx) < 10 else ("start" if lx > cx else "end")
        value = _num(axis.get("value"))
        value_text = "—" if value is None else f"{value:.0%}"
        labels += (
            f'<text class="radar-label" x="{lx:.1f}" y="{ly:.1f}" '
            f'text-anchor="{anchor}" fill="#1f2328" font-size="11" '
            f'font-weight="600">{_esc(axis.get("label"))}</text>'
            f'<text class="radar-label-sub" x="{lx:.1f}" y="{ly + 13:.1f}" '
            f'text-anchor="{anchor}" fill="#57606a" font-size="10">'
            f'{value_text}</text>'
        )
    return (
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        'role="img" aria-label="Power profile radar">'
        + rings
        + spokes
        + polygon(lambda axis: axis.get("value"), "#0969da", cls="radar-value")
        + labels
        + "</svg>"
    )


def _curve_svg(buckets: Mapping[str, Any]) -> str:
    values = [int(buckets.get(str(i), 0) or 0) for i in range(8)]
    maximum = max(values) or 1
    width, height = 640, 180
    left, bottom, top = 34, 26, 18
    plot_w = width - left - 12
    plot_h = height - bottom - top
    bar_w = plot_w / len(values) * 0.64
    gap = plot_w / len(values)
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        'role="img" aria-label="Mana curve">'
    ]
    for index, value in enumerate(values):
        x = left + index * gap + (gap - bar_w) / 2
        h = (value / maximum) * plot_h
        y = top + plot_h - h
        parts.append(
            f'<rect class="curve-bar" x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" '
            f'height="{h:.1f}" rx="3" fill="#0969da" fill-opacity="0.82"/>'
        )
        parts.append(
            f'<text class="curve-label" x="{x + bar_w / 2:.1f}" y="{y - 4:.1f}" '
            f'text-anchor="middle" fill="#57606a" font-size="10">{value}</text>'
        )
        label = "7+" if index == 7 else str(index)
        parts.append(
            f'<text class="curve-label" x="{x + bar_w / 2:.1f}" y="{height - 7}" '
            f'text-anchor="middle" fill="#57606a" font-size="10">{label}</text>'
        )
    parts.append(
        f'<line class="curve-axis" x1="{left}" y1="{top + plot_h}" '
        f'x2="{width - 12}" y2="{top + plot_h}" stroke="#d8dee4" stroke-width="1"/>'
    )
    parts.append("</svg>")
    return "".join(parts)


def _role_rows(audit: Mapping[str, Any]) -> str:
    rows = []
    for gap in audit.get("roleGaps") or []:
        if not isinstance(gap, Mapping):
            continue
        role = _esc(gap.get("role"))
        target = int(gap.get("target") or 0)
        actual = int(gap.get("actual") or 0)
        deficit = int(gap.get("deficit") or 0)
        surplus = int(gap.get("surplus") or 0)
        if target:
            pct = max(0, min(100, round(actual / target * 100)))
            cls = "surplus" if surplus else ("under" if deficit else "")
        else:
            pct = 100 if actual else 0
            cls = "surplus" if surplus else ""
        state = (
            f'<span class="pill good">+{surplus}</span>' if surplus
            else (f'<span class="pill warn">−{deficit}</span>' if deficit else '<span class="pill">ok</span>')
        )
        rows.append(
            f"<tr><td>{role}</td><td class='num'>{actual} / {target or '—'}</td>"
            f"<td><div class='bar {cls}'><i style='width:{pct}%'></i></div></td>"
            f"<td>{state}</td></tr>"
        )
    if not rows:
        return "<p class='muted'>No role-target data.</p>"
    return (
        "<table><thead><tr><th>Role</th><th>Actual / target</th><th>Coverage</th>"
        "<th>State</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _signal_rows(bracket: Mapping[str, Any]) -> str:
    rows = []
    for signal in bracket.get("signals") or []:
        if not isinstance(signal, Mapping):
            continue
        severity = str(signal.get("severity") or "info")
        cards = ", ".join(_list(signal.get("cards"))[:6])
        rows.append(
            f"<tr><td>{_esc(signal.get('label'))}</td>"
            f"<td class='num'>{int(signal.get('count') or 0)}</td>"
            f"<td><span class='pill {severity}'>{_esc(severity)}</span></td>"
            f"<td class='muted small'>{_esc(cards)}</td></tr>"
        )
    if not rows:
        return "<p class='muted'>No bracket signals.</p>"
    return (
        "<table><thead><tr><th>Signal</th><th>Count</th><th>Severity</th>"
        "<th>Cards</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _analysis_section(review: Mapping[str, Any]) -> str:
    analysis = review.get("analysis") if isinstance(review.get("analysis"), Mapping) else None
    error = str(review.get("llmError") or "").strip()
    cuts = review.get("cuts") if isinstance(review.get("cuts"), list) else []
    parts = []
    if error:
        parts.append(f"<div class='note bad'>AI review note: {_esc(error)}</div>")
    if not analysis:
        parts.append(
            "<div class='note'>No AI narrative in this report. The deterministic "
            "audit and candidate pool are included below; run the deep dive with "
            "AI commentary to add the written review.</div>"
        )
        if cuts:
            parts.append("<h3>Deterministic cut shortlist</h3><ul>")
            for item in cuts[:10]:
                if isinstance(item, Mapping):
                    reason = f" — {_esc(item.get('reason'))}" if item.get("reason") else ""
                    parts.append(f"<li>{_card_link(item, bold=True)}{reason}</li>")
            parts.append("</ul>")
        return "".join(parts)

    if analysis.get("verdict"):
        parts.append(f"<h3>Verdict</h3><p><strong>{_esc(analysis['verdict'])}</strong></p>")
    if analysis.get("summary"):
        parts.append(f"<p>{_esc(analysis['summary'])}</p>")
    for key, label in (("strengths", "Strengths"), ("weaknesses", "Weaknesses")):
        items = _list(analysis.get(key))
        if items:
            parts.append(f"<h3>{label}</h3><ul>")
            parts.extend(f"<li>{_esc(item)}</li>" for item in items)
            parts.append("</ul>")

    adds = analysis.get("adds") if isinstance(analysis.get("adds"), list) else []
    cuts = analysis.get("cuts") if isinstance(analysis.get("cuts"), list) else []
    if adds:
        parts.append("<h3>Recommended adds</h3><ul>")
        for item in adds:
            if isinstance(item, Mapping):
                reason = f" — {_esc(item.get('reason'))}" if item.get("reason") else ""
                replaces = f" <span class='muted'>(replaces {_esc(item.get('replaces'))})</span>" if item.get("replaces") else ""
                parts.append(f"<li>{_card_link(item, bold=True)}{replaces}{reason}</li>")
        parts.append("</ul>")
    if cuts:
        parts.append("<h3>Recommended cuts</h3><ul>")
        for item in cuts:
            if isinstance(item, Mapping):
                reason = f" — {_esc(item.get('reason'))}" if item.get("reason") else ""
                parts.append(f"<li>{_card_link(item, bold=True)}{reason}</li>")
        parts.append("</ul>")
    validation = review.get("validation") if isinstance(review.get("validation"), Mapping) else {}
    warnings = _list(validation.get("warnings"))
    rejected = validation.get("rejected") if isinstance(validation.get("rejected"), list) else []
    if warnings or rejected:
        parts.append("<h3>Validation</h3><ul>")
        parts.extend(f"<li>{_esc(item)}</li>" for item in warnings)
        for item in rejected:
            if isinstance(item, Mapping):
                parts.append(
                    f"<li>Rejected {_esc(item.get('type'))}: {_esc(item.get('name'))} "
                    f"({_esc(item.get('reason'))})</li>"
                )
        parts.append("</ul>")
    return "".join(parts)


def _candidates_section(review: Mapping[str, Any]) -> str:
    candidates = review.get("candidates") if isinstance(review.get("candidates"), Mapping) else {}
    parts = []
    for role in sorted(candidates):
        bucket = candidates.get(role)
        if not isinstance(bucket, list) or not bucket:
            continue
        parts.append(f"<h3>{_esc(role)}</h3><ul>")
        for card in bucket[:5]:
            if not isinstance(card, Mapping):
                continue
            mv = _num(card.get("manaValue"))
            meta = []
            if mv is not None:
                meta.append(f"MV {mv:g}")
            if card.get("type"):
                meta.append(str(card.get("type")))
            suffix = f" <span class='muted small'>({_esc(' · '.join(meta))})</span>" if meta else ""
            parts.append(f"<li>{_card_link(card, bold=True)}{suffix}</li>")
        parts.append("</ul>")
    if not parts:
        return "<p class='muted'>No candidate upgrades were retrieved.</p>"
    return "".join(parts)


def _commander_eval_section(eval_data: Mapping[str, Any] | None) -> str:
    if not eval_data:
        return (
            "<div class='note'>No saved Commander Eval was found for this commander. "
            "Run Commander Eval from the card page to populate this section.</div>"
        )
    parts = []
    if eval_data.get("verdict"):
        parts.append(f"<p><strong>{_esc(eval_data['verdict'])}</strong></p>")
    if eval_data.get("summary"):
        parts.append(f"<p>{_esc(eval_data['summary'])}</p>")
    for key, label in (("strengths", "Strengths"), ("weaknesses", "Weaknesses")):
        items = _list(eval_data.get(key))
        if items:
            parts.append(f"<h3>{label}</h3><ul>")
            parts.extend(f"<li>{_esc(item)}</li>" for item in items)
            parts.append("</ul>")
    if eval_data.get("bracket") not in (None, ""):
        parts.append(f"<p class='muted'>Commander bracket: {_esc(eval_data['bracket'])}</p>")
    return "".join(parts) if parts else "<p class='muted'>Saved commander evaluation is empty.</p>"


def _key_card_grid(images: Mapping[str, Any]) -> str:
    cards = images.get("keyCards") if isinstance(images.get("keyCards"), list) else []
    if not cards:
        return ""
    chips = []
    for card in cards[:8]:
        if not isinstance(card, Mapping):
            continue
        name = _esc(card.get("name"))
        uri = str(card.get("image") or "")
        art = (
            f"<img src='{_esc(uri)}' alt='{name}'>" if uri
            else "<div class='card-ph'>No cached art</div>"
        )
        chips.append(f"<div class='card-chip'>{art}<span>{name}</span></div>")
    return "<div class='card-grid'>" + "".join(chips) + "</div>"


def render_html(manifest: Mapping[str, Any]) -> str:
    deck = manifest.get("deck") if isinstance(manifest.get("deck"), Mapping) else {}
    audit = manifest.get("audit") if isinstance(manifest.get("audit"), Mapping) else {}
    profile = manifest.get("profile") if isinstance(manifest.get("profile"), Mapping) else {}
    review = manifest.get("review") if isinstance(manifest.get("review"), Mapping) else {}
    images = manifest.get("images") if isinstance(manifest.get("images"), Mapping) else {}
    provenance = manifest.get("provenance") if isinstance(manifest.get("provenance"), Mapping) else {}
    brief = manifest.get("brief") if isinstance(manifest.get("brief"), Mapping) else {}
    health = audit.get("health") if isinstance(audit.get("health"), Mapping) else {}
    bracket = audit.get("bracket") if isinstance(audit.get("bracket"), Mapping) else {}
    salt = bracket.get("salt") if isinstance(bracket.get("salt"), Mapping) else {}
    curve = audit.get("curve") if isinstance(audit.get("curve"), Mapping) else {}
    counts = audit.get("counts") if isinstance(audit.get("counts"), Mapping) else {}
    commander = deck.get("commander") if isinstance(deck.get("commander"), Mapping) else {}
    commander_mv = _num(commander.get("manaValue"))
    sim = profile.get("sim") if isinstance(profile.get("sim"), Mapping) else None
    axes = profile.get("axes") if isinstance(profile.get("axes"), list) else []
    commentary = profile.get("commentary") if isinstance(profile.get("commentary"), list) else []
    warnings = audit.get("warnings") if isinstance(audit.get("warnings"), list) else []

    title = f"Deep Dive — {deck.get('name') or 'Deck'}"
    hero_img = images.get("commander") or ""
    hero_art = (
        f"<img src='{_esc(hero_img)}' alt='{_esc(commander.get('name'))}'>"
        if hero_img
        else f"<div class='ph'>{_esc(commander.get('name') or 'No commander art')}</div>"
    )

    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>{_esc(title)}</title>",
        "<script>(function(){try{var s=localStorage.getItem('mtg-deep-dive-theme');"
        "var d=s?s==='dark':(window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches);"
        "document.documentElement.setAttribute('data-theme',d?'dark':'light');}"
        "catch(e){document.documentElement.setAttribute('data-theme','light');}})();</script>",
        f"<style>{_CSS}</style></head><body>",
        "<div class='page'>",
        "<header class='hero'>",
        f"<div class='hero-art'>{hero_art}</div>",
        "<div class='hero-copy'><div class='eyebrow'>Deck Deep Dive</div>",
        f"<h1>{_esc(deck.get('name') or 'Untitled deck')}</h1>",
        f"<p class='commander'>{_esc(commander.get('name') or 'No commander')}</p>",
        "<div class='badges'>",
        f"<span class='badge'>Health {_esc(health.get('score', '—'))}/100</span>",
        f"<span class='badge'>Bracket {_esc(bracket.get('estimate', '—'))}"
        f"{(' — ' + _esc(bracket.get('name') or bracket_name(bracket.get('estimate')))) if bracket.get('estimate') is not None else ''}</span>",
        f"<span class='badge'>Salt {_esc(salt.get('score', '—'))}</span>",
        f"<span class='badge'>{_esc(counts.get('total', '—'))} cards</span>",
        "</div>",
        f"<p class='generated'>Generated {_esc(manifest.get('generatedAt'))}</p>",
        "</div></header>",
        "<nav class='toc'>",
        "<a href='#summary'>Summary</a><a href='#power'>Power Profile</a>",
        "<a href='#mana'>Mana</a><a href='#roles'>Roles</a>",
        "<a href='#bracket'>Bracket &amp; Salt</a><a href='#review'>Deck Doctor</a>",
        "<a href='#commander'>Commander</a><a href='#upgrades'>Upgrades</a>",
        "<a href='#method'>Method</a>",
        "<button type='button' id='theme-toggle' class='theme-toggle' "
        "aria-label='Toggle dark mode'>Dark mode</button>",
        "</nav><main>",
    ]

    # Summary
    parts.append("<section id='summary'><h2>Executive summary</h2>")
    parts.append("<div class='grid four'>")
    parts.append(f"<div class='stat'><span>Health</span><strong>{_esc(health.get('score', '—'))}</strong></div>")
    parts.append(f"<div class='stat'><span>Bracket</span><strong>{_esc(bracket.get('estimate', '—'))}"
                 f"{(' — ' + _esc(bracket.get('name') or bracket_name(bracket.get('estimate')))) if bracket.get('estimate') is not None else ''}</strong></div>")
    parts.append(f"<div class='stat'><span>Average MV</span><strong>{_esc(curve.get('averageMv', '—'))}</strong></div>")
    parts.append(f"<div class='stat'><span>Lands / ramp</span><strong>{_esc(curve.get('landCount', '—'))} / {_esc(curve.get('rampCount', '—'))}</strong></div>")
    parts.append("</div>")
    if brief:
        parts.append("<p class='muted small'>")
        bits = []
        if brief.get("archetype"):
            bits.append("Archetype: " + _esc(brief["archetype"]))
        if brief.get("win_plans"):
            bits.append("Win plan: " + _esc(", ".join(WIN_PLANS.get(p, p) for p in brief["win_plans"])))
        if brief.get("commander_role"):
            bits.append("Commander: " + _esc(COMMANDER_ROLES.get(brief["commander_role"], brief["commander_role"])))
        if bits:
            parts.append(" · ".join(bits))
        parts.append("</p>")
    if provenance.get("goldfishStale"):
        parts.append(
            "<div class='note warn'>The saved goldfish was run against a "
            "different deck list. Rerun it in the Power tab; Speed and the "
            "simulated part of Consistency were omitted from this report.</div>"
        )
    elif not sim:
        parts.append(
            "<div class='note warn'>No goldfish result was available. Speed and the "
            "simulated part of Consistency are blank. Run the goldfish in the Power "
            "tab, then regenerate this report.</div>"
        )
    if warnings:
        parts.append("<h3>Warnings</h3><ul>")
        parts.extend(f"<li>{_esc(item.get('message') if isinstance(item, Mapping) else item)}</li>" for item in warnings[:8])
        parts.append("</ul>")
    parts.append(
        "<div class='help'><strong>How to read this report</strong>"
        "<p><strong>Measured</strong> values are counted directly from the deck list. "
        "<strong>Simulated</strong> values come from a goldfish that plays thousands of "
        "pretend games with no opponents; they show what the mana could do, not what "
        "will happen. <strong>Declared</strong> values are the intent you entered in the "
        "deck brief. <strong>AI commentary</strong>, when present, is a written opinion "
        "built from the analysis, not a calculation.</p></div>"
    )
    parts.append("</section>")

    # Power profile
    parts.append("<section id='power'><h2>Power profile</h2>")
    parts.append(
        "<div class='help'><strong>How to read the radar:</strong> further from "
        "the center means more of that quality. More is not always better — "
        "<strong>Warp</strong> is a caution axis, not a quality. The shape is this "
        "deck; each axis is defined below the chart.</div>"
    )
    if axes:
        parts.append(f"<div class='radar'>{_radar_svg(axes)}</div>")
        parts.append("<div class='axis-legend'><h3>What each axis means</h3><dl>")
        for axis in axes:
            if not isinstance(axis, Mapping):
                continue
            parts.append(
                f"<dt>{_esc(axis.get('label'))}</dt><dd>{_esc(axis.get('description'))}"
                f"<span class='feeds'>Counts/uses: {_esc(axis.get('feeds'))}</span></dd>"
            )
        parts.append("</dl></div>")
    else:
        parts.append("<p class='muted'>No profile axes available.</p>")
    if commentary:
        parts.append("<div class='commentary'><h3>Why these scores?</h3><ul>")
        for item in commentary:
            if isinstance(item, Mapping):
                parts.append(f"<li><strong>{_esc(item.get('label'))}:</strong> {_esc(item.get('text'))}</li>")
        parts.append("</ul></div>")
    if profile.get("caveats"):
        parts.append("<h3>Caveats</h3><ul>")
        parts.extend(f"<li>{_esc(item)}</li>" for item in profile["caveats"])
        parts.append("</ul>")
    parts.append("</section>")

    # Mana
    parts.append("<section id='mana'><h2>Mana and consistency</h2>")
    parts.append(
        "<div class='help'><strong>How to read Mana Development</strong>"
        "<ul>"
        "<li><strong>Mana curve</strong> is deck composition: how many nonland "
        "cards sit at each mana value.</li>"
        "<li><strong>Goldfish</strong> is a best-case mana test: it plays lands, "
        "draws one card per turn, and ignores opponents, interaction, ramp, and "
        "spending on other spells.</li>"
        "<li><strong>Land drop</strong> is the share of games where you had a land "
        "to play on that turn. It is a per-turn number, not a running total.</li>"
        "<li><strong>Average mana</strong> is the average number of untapped lands "
        "in play after that turn's land drop. One land is one mana; a land that "
        "enters tapped does not count until the next turn.</li>"
        "<li><strong>P(mana ≥ turn)</strong> is the share of games with at least "
        "that much mana on that turn. At turn 4, it means having 4 mana on turn 4, "
        "not reaching 4 mana eventually.</li>"
        "</ul>"
        "<p>"
        + (
            f"The commander costs {commander_mv:g} mana, so judge its timing "
            f"against the turn-{int(commander_mv)} row and earlier. "
            if commander_mv is not None
            else "Judge the commander's timing against the row for its mana value. "
        )
        + "A best-case castability rate will be lower in a real game where you "
        "also cast other spells.</p></div>"
    )
    parts.append(f"<div class='grid two'><div class='card'>")
    parts.append(_curve_svg(curve.get("buckets") or {}))
    parts.append("</div><div class='card'><h3>Goldfish</h3>")
    if sim:
        rows = [
            ("Commander castable by T4", _pct(sim.get("commanderCastableBy4"))),
            ("Commander median turn", sim.get("commanderMedianTurn")),
            ("Commander color-block rate", _pct(sim.get("commanderColorScrewRate"))),
            ("Keep rate (2-land rule)", _pct(sim.get("keepRate"))),
            ("Plan online by T6", _pct(sim.get("planOnlineBy6"))),
            ("Plan median turn", sim.get("planMedianTurn")),
        ]
        parts.append("<table><tbody>")
        for label, value in rows:
            parts.append(f"<tr><td>{_esc(label)}</td><td class='num'>{_esc(value if value is not None else '—')}</td></tr>")
        parts.append("</tbody></table>")
        if provenance.get("simulations"):
            parts.append(
                f"<p class='muted small'>{_esc(provenance.get('simulations'))} games"
                f"{', seed ' + _esc(provenance.get('simSeed')) if provenance.get('simSeed') is not None else ''}</p>"
            )
    else:
        parts.append("<p class='muted'>No saved goldfish result.</p>")
    parts.append("</div></div>")
    if sim:
        mana = sim.get("mana")
        if isinstance(mana, list) and mana:
            parts.append("<h3>Land drops and available mana</h3><table><thead><tr>"
                         "<th>Turn</th><th>Land drop</th><th>Average mana</th>"
                         "<th>P(mana ≥ turn)</th></tr></thead><tbody>")
            for row in mana[:8]:
                if not isinstance(row, Mapping):
                    continue
                parts.append(
                    f"<tr><td class='num'>T{_esc(row.get('turn'))}</td>"
                    f"<td class='num'>{_pct(row.get('pLandDrop'))}</td>"
                    f"<td class='num'>{_esc(round(_num(row.get('avgMana')) or 0, 2))}</td>"
                    f"<td class='num'>{_pct(row.get('pManaAtLeast'))}</td></tr>"
                )
            parts.append("</tbody></table>")
    parts.append("</section>")

    # Roles
    parts.append("<section id='roles'><h2>Roles and interaction</h2>")
    parts.append(
        "<div class='help'><strong>Actual / target</strong> compares the deck's "
        "count with a typical guideline. Being under or over is a prompt to look, "
        "not an automatic verdict.</div>"
    )
    parts.append(_role_rows(audit))
    parts.append("</section>")

    # Bracket
    parts.append("<section id='bracket'><h2>Bracket and social signals</h2>")
    parts.append(
        "<div class='help'>Signals are conversation starters for the pre-game "
        "talk, not an official ruling. Salt is a community sentiment score, not a "
        "measure of power.</div>"
    )
    parts.append(_signal_rows(bracket))
    gc_categories = bracket.get("gameChangerCategories")
    if isinstance(gc_categories, Mapping) and gc_categories:
        parts.append("<h3>Game Changer categories</h3><ul>")
        for category, names in gc_categories.items():
            if isinstance(names, list) and names:
                parts.append(
                    f"<li><strong>{_esc(category)}:</strong> "
                    f"{_esc(', '.join(str(name) for name in names))}</li>"
                )
        parts.append("</ul>")
    if salt.get("top"):
        parts.append("<h3>Saltiest cards</h3><ul>")
        for item in salt["top"][:8]:
            if isinstance(item, Mapping):
                parts.append(f"<li>{_esc(item.get('name'))} — {_esc(item.get('score'))}</li>")
        parts.append("</ul>")
    parts.append("</section>")

    # Deck Doctor
    parts.append("<section id='review'><h2>Deck Doctor</h2>")
    parts.append(
        "<div class='help'>The audit is calculated directly from the deck list. "
        "The AI review, when present, is an opinion built from the audit and real "
        "candidate cards. Nothing here is applied to the deck automatically.</div>"
    )
    parts.append(_analysis_section(review))
    parts.append("</section>")

    # Commander Eval
    parts.append("<section id='commander'><h2>Commander deep dive</h2>")
    parts.append(_commander_eval_section(manifest.get("commanderEval")))
    parts.append("</section>")

    # Upgrades
    parts.append("<section id='upgrades'><h2>Upgrade candidates</h2>")
    parts.append(
        "<div class='help'>These are candidate cards retrieved from the local "
        "database. They are suggestions for consideration, not a requirement, and "
        "they do not account for your budget or collection. Card names link "
        "to Scryfall for the full rules text.</div>"
    )
    parts.append(_candidates_section(review))
    key_grid = _key_card_grid(images)
    if key_grid:
        parts.append("<h3>Key cards</h3>" + key_grid)
    parts.append("</section>")

    # Method
    parts.append("<section id='method'><h2>Method and provenance</h2>")
    parts.append(
        "<p class='muted small'>This report composes deterministic deck analysis, "
        "the Power Profile, the saved turn goldfish, Deck Doctor candidate retrieval, "
        "and optional saved commander evaluation. It is advisory, not an official "
        "bracket ruling or a prediction of a real game.</p>"
    )
    parts.append(
        "<div class='help'>The technical details below are for reproducibility. "
        "In short: this report was generated from the saved deck, the saved "
        "goldfish, and the configuration shown at the timestamp above. You can "
        "ignore the fingerprints and version numbers unless you are comparing "
        "reports or troubleshooting.</div>"
    )
    parts.append("<ul class='small muted'>")
    parts.append(f"<li>Deck fingerprint: <code>{_esc(str(provenance.get('deckHash') or '')[:16])}</code></li>")
    parts.append(f"<li>Brief fingerprint: <code>{_esc(str(provenance.get('briefHash') or '')[:16])}</code></li>")
    parts.append(f"<li>Roles version {_esc(provenance.get('rolesVersion'))} · "
                 f"Profile version {_esc(provenance.get('profileVersion'))}</li>")
    if provenance.get("goldfishSignature"):
        parts.append(f"<li>Goldfish saved {_esc(provenance.get('goldfishUpdatedAt') or '—')}; "
                     f"{_esc(provenance.get('simulations') or '—')} games"
                     f"{', seed ' + _esc(provenance.get('simSeed')) if provenance.get('simSeed') is not None else ''}</li>")
    llm_label = "yes" if provenance.get("llmUsed") else "no"
    if provenance.get("llmModel"):
        llm_label += f" ({provenance['llmModel']})"
    parts.append(f"<li>LLM narrative: {_esc(llm_label)}</li>")
    parts.append("</ul>")
    parts.append("</section>")

    parts.append("</main>")
    parts.append("<footer>Generated by MTG Search. Card images are cached locally; "
                 "Magic: The Gathering is a trademark of Wizards of the Coast.</footer>")
    parts.append("</div>")
    parts.append("<script>(function(){var b=document.getElementById('theme-toggle');"
                 "var root=document.documentElement;"
                 "function label(){var dark=root.getAttribute('data-theme')==='dark';"
                 "b.textContent=dark?'Light mode':'Dark mode';"
                 "b.setAttribute('aria-pressed',dark?'true':'false');}"
                 "b.addEventListener('click',function(){var next=root.getAttribute('data-theme')==='dark'?'light':'dark';"
                 "root.setAttribute('data-theme',next);try{localStorage.setItem('mtg-deep-dive-theme',next);}catch(e){}label();});"
                 "label();})();</script>")
    parts.append("</body></html>")
    return "".join(parts)
