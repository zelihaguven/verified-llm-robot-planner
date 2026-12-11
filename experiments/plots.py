"""Bağımlılıksız (saf Python) SVG grafikleri: A ve B koşullarının yan yana karşılaştırması.

Renkler: A = mavi, B = turuncu (iki kategorili palet; renk körlüğü ayrımı doğrulanmış ilk iki
slot). Kimlik yalnız renge bırakılmaz: her grafikte lejant var, çubukların üstünde değer yazar,
B çubukları ayrıca taralıdır. Her çubuğun <title> öğesi tarayıcıda üstüne gelince pay/paydayı
gösterir. Tablo görünümü aynı klasördeki CSV/Markdown dosyalarıdır.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

COLORS = {"A_llm_only": "#257de0", "B_llm_verified": "#f47230"}
TEXT, TEXT_2, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"


def grouped_bar_chart(path: Path, title: str, categories: list[str],
                      series: dict[str, list[tuple[float | None, str]]],
                      labels: dict[str, str], subtitle: str = "") -> Path:
    """Gruplu yatay olmayan çubuk grafik (0-100 %). series: {koşul: [(oran 0-1 | None, ipucu)]}.

    Oranı tanımsız (None) olan çubuk çizilmez, yerine "tanımsız" yazılır.
    """
    n_cat, n_ser = len(categories), len(series)
    bar_w, gap, group_gap = 26, 2, 34
    group_w = n_ser * bar_w + (n_ser - 1) * gap
    left, right, top, bottom = 56, 24, 100, 76
    plot_h = 260
    width = max(left + right + n_cat * group_w + (n_cat - 1) * group_gap, 520)
    height = top + plot_h + bottom

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" font-family="system-ui, -apple-system, Segoe UI, sans-serif" '
           f'role="img" aria-label="{escape(title)}">',
           '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" '
           'patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="#ffffff" '
           'stroke-width="1.5" stroke-opacity="0.55"/></pattern></defs>',
           f'<rect width="100%" height="100%" fill="{SURFACE}"/>',
           f'<text x="{left}" y="26" font-size="16" font-weight="600" fill="{TEXT}">{escape(title)}</text>']
    if subtitle:
        out.append(f'<text x="{left}" y="46" font-size="12" fill="{TEXT_2}">{escape(subtitle)}</text>')

    # Lejant
    lx = left
    for key in series:
        out.append(f'<rect x="{lx}" y="58" width="12" height="12" rx="2" fill="{COLORS.get(key, TEXT_2)}"/>')
        if key == "B_llm_verified":
            out.append(f'<rect x="{lx}" y="58" width="12" height="12" rx="2" fill="url(#hatch)"/>')
        out.append(f'<text x="{lx + 18}" y="69" font-size="12" fill="{TEXT}">{escape(labels.get(key, key))}</text>')
        lx += 18 + 8 * len(labels.get(key, key)) + 24

    # Izgara ve eksen (recessive)
    for pct in (0, 25, 50, 75, 100):
        y = top + plot_h - plot_h * pct / 100
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        out.append(f'<text x="{left - 8}" y="{y + 4:.1f}" font-size="11" fill="{TEXT_2}" text-anchor="end">%{pct}</text>')

    for ci, category in enumerate(categories):
        gx = left + ci * (group_w + group_gap)
        for si, (key, values) in enumerate(series.items()):
            value, tip = values[ci]
            x = gx + si * (bar_w + gap)
            if value is None:
                out.append(f'<text x="{x + bar_w / 2}" y="{top + plot_h - 6}" font-size="10" fill="{TEXT_2}" '
                           f'text-anchor="middle">–</text>')
                continue
            h = plot_h * value
            y = top + plot_h - h
            radius = min(4, h / 2)
            color = COLORS.get(key, TEXT_2)
            tooltip = escape(f"{labels.get(key, key)} · {category}: {tip}")
            out.append(f'<g><title>{tooltip}</title>')
            out.append(f'<path d="{_top_rounded(x, y, bar_w, h, radius)}" fill="{color}"/>')
            if key == "B_llm_verified":
                out.append(f'<path d="{_top_rounded(x, y, bar_w, h, radius)}" fill="url(#hatch)"/>')
            out.append('</g>')
            out.append(f'<text x="{x + bar_w / 2}" y="{y - 5:.1f}" font-size="10" fill="{TEXT}" '
                       f'text-anchor="middle">{100 * value:.0f}</text>')
        if all(values[ci][0] is None for values in series.values()):
            out.append(f'<text x="{gx + group_w / 2}" y="{top + plot_h - 22}" font-size="10" fill="{TEXT_2}" '
                       f'text-anchor="middle">tanımsız</text>')
        # Kategori etiketi (çok satırlı)
        cx = gx + group_w / 2
        for li, line in enumerate(_wrap(category, 16)):
            out.append(f'<text x="{cx}" y="{top + plot_h + 18 + 14 * li}" font-size="11" fill="{TEXT}" '
                       f'text-anchor="middle">{escape(line)}</text>')
    out.append(f'<line x1="{left}" y1="{top + plot_h}" x2="{width - right}" y2="{top + plot_h}" stroke="{TEXT_2}" stroke-width="1"/>')
    out.append("</svg>")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def _top_rounded(x: float, y: float, w: float, h: float, r: float) -> str:
    """Yalnız üst köşeleri yuvarlatılmış çubuk (taban düz, eksene oturur)."""
    if h <= 0:
        return f"M{x},{y} h{w}"
    return (f"M{x},{y + h} V{y + r} Q{x},{y} {x + r},{y} H{x + w - r} "
            f"Q{x + w},{y} {x + w},{y + r} V{y + h} Z")


def _wrap(text: str, width: int) -> list[str]:
    words, lines, current = text.split(), [], ""
    for word in words:
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines[:4]
