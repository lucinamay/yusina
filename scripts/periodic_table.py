"""Periodic table in plotnine with the yusina theme; writes gallery/periodic_table.png.

Element data from ``mendeleev`` (run with ``uv run --with mendeleev``).
"""

from importlib.metadata import version
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # theme_yusina's rc_context fails on the auto-backend sentinel

import pandas as pd
from matplotlib import font_manager
from mendeleev.fetch import fetch_table
from plotnine import (
    aes,
    annotate,
    coord_equal,
    element_blank,
    element_rect,
    element_text,
    geom_rect,
    geom_segment,
    geom_text,
    ggplot,
    labs,
    scale_color_identity,
    scale_fill_manual,
    theme,
)
from yusina.backends import theme_yusina
from yusina.palettes import _oklch, ladder

FONT = "Atkinson Hyperlegible Next"  # legible at small sizes; has the light weight the gas symbols use
FONT_DIR = (
    Path.home() / ".local/share/fonts/atkinson-hyperlegible-next"
)  # static TTFs from googlefonts/atkinson-hyperlegible-next
FONT_FILES = sorted(
    FONT_DIR.glob("AtkinsonHyperlegibleNext-*.ttf")
)  # static weights: matplotlib reads a variable font as 400 only
assert len(FONT_FILES) >= 5, (
    f"static {FONT} weights (Regular, Italic, Light, Bold, BoldItalic) missing in {FONT_DIR}"
)
for f in FONT_FILES:
    font_manager.fontManager.addfont(f)
geom_text.DEFAULT_AES["family"] = FONT  # every geom_text and annotate("text") layer

INK, MUTED, PAPER = "#211F1E", "#5E5853", "#FBF9F4"
XS = YS = 1.25  # horizontal and vertical tile pitch: square tiles
GAP = 0.035  # tile inset per side
DIVIDER, DIVIDER_PT = "#A39D97", 2.2
PT_PER_UNIT = (
    72 * 29.5 / 23.4
)  # ≈ panel width (in) / x range (units) at figure_size width 30 in
LW = DIVIDER_PT / PT_PER_UNIT  # divider width in data units
SX = SY = 2.5 * GAP + LW  # metal offset: non-metal | gap | line | 1.5 gap | metal
T_STATE, P_STATE = 273.15, 101.325  # K, kPa; conditions of the state of matter
TONE_LC = {  # tile-text tone -> OKLCH (lightness, chroma) at the tile's own hue
    "ink": (0.24, 0.035),  # number, name, known-state symbols
    "shade": (0.40, 0.06),  # mass, en, config
    "deep": (0.56, 0.07),  # unknown-state symbols
}


def _tone(hex_: str, lc: tuple[float, float]) -> str:
    """The hue of *hex_* at OKLCH lightness and chroma *lc*."""
    return ladder([_oklch(hex_)[2]], lc[1], [lc[0]])[0]


FAMILY = {  # name -> (fill, is metal); yusina palette colours; the strongest (metalloid olive) on a small group
    "alkali metal": ("#EBA18B", True),  # Dancheong
    "alkaline earth metal": ("#DDA97C", True),  # Oltenia
    "transition metal": ("#A9C1DC", True),  # Dancheong
    "post-transition metal": ("#C3B6D6", True),  # tint of Bidan #845B92
    "lanthanoid": ("#ECDABB", True),  # Bidan
    "actinoid": ("#D0CE7E", True),  # Vermeer
    "metalloid": ("#B5AD65", False),  # Nuenen
    "other non-metal": ("#9EC79F", False),  # Dancheong
    "halogen": ("#9EDCDD", False),  # Bidan
    "noble gas": ("#F1BDCC", False),  # Bidan
}
FILL = {f: c for f, (c, _) in FAMILY.items()}
TONE = {
    t: {f: _tone(c, lc) for f, c in FILL.items()} for t, lc in TONE_LC.items()
}  # tone -> family -> colour
SERIES = {  # mendeleev series name -> FAMILY key
    "Alkali metals": "alkali metal",
    "Alkaline earth metals": "alkaline earth metal",
    "Transition metals": "transition metal",
    "Poor metals": "post-transition metal",
    "Lanthanides": "lanthanoid",
    "Actinides": "actinoid",
    "Metalloids": "metalloid",
    "Nonmetals": "other non-metal",
    "Halogens": "halogen",
    "Noble gases": "noble gas",
}
STANDARD_WEIGHT_RADIOACTIVE = {
    90,
    91,
    92,
}  # Th, Pa, U: radioactive but with an IUPAC standard atomic weight


def _state(transitions: pd.DataFrame) -> pd.Series:
    """solid/liquid/gas at T_STATE per atomic number; allotropes take the highest melting/boiling point.
    No melting point (C sublimes, He) counts as not liquid."""
    t = transitions.groupby("atomic_number")[["melting_point", "boiling_point"]].max()
    liquid = t["melting_point"] <= T_STATE
    gas = t["boiling_point"] < T_STATE
    return pd.Series("solid", t.index).mask(liquid, "liquid").mask(gas, "gas")


def _mass(z: int, weight: float, radioactive: int) -> str:
    """Standard atomic weight to 3 decimals; mass number of the longest-lived isotope in brackets otherwise."""
    if radioactive and z not in STANDARD_WEIGHT_RADIOACTIVE:
        return f"[{weight:.0f}]"
    return f"{weight:.3f}"


def _place(cells: pd.DataFrame) -> pd.DataFrame:
    """x, y and tile bounds from grid `col` and `row`; metal tiles sit SX left and SY down of the grid."""
    metal = cells["family"].map(lambda f: FAMILY[f][1])
    x, y = cells["col"] * XS - SX * metal, cells["row"] * YS - SY * metal
    return cells.assign(
        metal=metal,
        x=x,
        y=y,
        xmin=x - XS / 2 + GAP,
        xmax=x + XS / 2 - GAP,
        ymin=y - YS / 2 + GAP,
        ymax=y + YS / 2 - GAP,
    )


def _divider(cells: pd.DataFrame) -> pd.DataFrame:
    """row: one staircase segment between a metal tile and the non-metal tile right of or above it, centred in
    the gap; x, y, xend, yend."""
    metal, other = set(), set()
    for c, r, m in cells[["col", "row", "metal"]].itertuples(index=False):
        (metal if m else other).add((c, r))

    def gx(
        c: int,
    ) -> (
        float
    ):  # line x right of metal column c: one grid gap left of the non-metal tile
        return (c + 0.5) * XS - GAP - LW / 2

    def gy(
        r: float,
    ) -> float:  # line y above metal row r: one grid gap below the non-metal tile
        return (r + 0.5) * YS - GAP - LW / 2

    def riser(c: int, r: float) -> bool:  # vertical piece right of metal (c, r)
        return (c, r) in metal and (c + 1, r) in other

    def tread(c: int, r: float) -> bool:  # horizontal piece above metal (c, r)
        return (c, r) in metal and (c, r + 1) in other

    cap = LW / 2  # the projecting line end extends each end by half the line width
    segs = []
    for c, r in metal:
        if riser(c, r):  # free ends stop flush with the non-metal tile's edge
            top = (
                gy(r) if riser(c, r + 1) or tread(c, r) else (r + 0.5) * YS - GAP - cap
            )
            bottom = (
                gy(r - 1)
                if riser(c, r - 1) or tread(c + 1, r - 1)
                else (r - 0.5) * YS + GAP + cap
            )
            segs.append((gx(c), bottom, gx(c), top))
        if tread(c, r):  # spans the non-metal tile above
            left = gx(c - 1) if riser(c - 1, r + 1) else (c - 0.5) * XS + GAP + cap
            right = gx(c) if riser(c, r) else (c + 0.5) * XS - GAP - cap
            segs.append((left, gy(r), right, gy(r)))
    return pd.DataFrame(segs, columns=["x", "y", "xend", "yend"])


el = fetch_table("elements")
series = fetch_table("series").set_index("id")["name"].map(SERIES)
z = el["atomic_number"]
lan, act = z.between(57, 71), z.between(89, 103)  # IUPAC: La–Lu and Ac–Lr, 15 each
f_row = lan | act
f_col = z - 54 - 32 * act  # La, Ac -> column 3; Lu, Lr -> column 17
valence = el["electronic_configuration"].str.replace(r"^\[\w+\]\s*", "", regex=True)
for (
    block,
    shell,
) in (  # inner subshells dropped: always full there, so implied by the period
    (el["group_id"].between(13, 18), r"\d[df]\d+"),  # p-block keeps ns np
    (el["group_id"].between(3, 12) & ~f_row, r"\df\d+"),  # d-block keeps (n-1)d ns
):
    assert (
        valence[block]
        .str.findall(shell)
        .explode()
        .dropna()
        .str.fullmatch(r"\dd10|\df14")
        .all()
    )
    valence = valence.mask(block, valence.str.replace(shell + r"\s*", "", regex=True))
df = el.assign(
    family=el["series_id"].map(series).mask(lan, "lanthanoid").mask(act, "actinoid"),
    col=el["group_id"].where(~f_row, f_col),
    row=-el["period"].astype(float).where(~f_row, el["period"] + 2.5),
    number=z.astype(str),
    name=el["name"].replace(
        {"Aluminum": "Aluminium", "Cesium": "Caesium"}
    ),  # IUPAC/British; sulfur stays (IUPAC)
    mass=[
        _mass(*r)
        for r in el[["atomic_number", "atomic_weight", "is_radioactive"]].itertuples(
            index=False
        )
    ],
    en=el["en_pauling"].map(lambda v: "" if pd.isna(v) else f"{v:.2f}"),
    config=valence.str.replace(r"([spdf])(?=\s|$)", r"\g<1>1", regex=True).str.replace(
        r"([spdf])(\d+)", r"\g<1>$^{\g<2>}$", regex=True
    ),  # mathtext superscript electron counts
    state=z.map(_state(fetch_table("phasetransitions"))).fillna("unknown"),
)
assert (
    df[["col", "row", "family"]].notna().all().all()
    and not df.duplicated(["col", "row"]).any()
)

placeholders = pd.DataFrame(
    {
        "col": [3, 3],
        "row": [-6.0, -7.0],
        "family": ["lanthanoid", "actinoid"],
        "range": ["57–71", "89–103"],
        "span": ["La–Lu", "Ac–Lr"],
    }
)
cells = _place(pd.concat([df, placeholders], ignore_index=True))
cells = cells.assign(**{t: cells["family"].map(c) for t, c in TONE.items()})
main = cells[cells["row"] >= -7]
GROUP_X = (
    main.sort_values("row").groupby("col")["x"].last()
)  # x of each group's top tile
PERIOD_Y = main[main["col"] == 1].set_index("row")[
    "y"
]  # y of each period's group-1 tile
df, placeholders = cells.iloc[: len(df)], cells.iloc[len(df) :]

SYMBOL = {  # state -> (tone, geom_text style) of the element symbol
    "solid": ("ink", {"fontweight": "bold"}),
    "liquid": ("ink", {"fontweight": "bold", "fontstyle": "italic"}),
    "gas": ("ink", {"fontweight": 300}),  # the Light file's weight
    "unknown": ("deep", {"fontweight": "bold"}),
}
LAYOUT = {  # field -> (x, y as fractions of the tile's half-width/half-height from its centre, ha, va, font size)
    "number": (-0.86, 0.64, "left", "baseline", 17),  # top corners share one baseline
    "mass": (0.86, 0.64, "right", "baseline", 14),
    "symbol": (0, 0.14, "center", "center", 35),
    "name": (0, -0.37, "center", "center", 14.5),
    "en": (-0.86, -0.82, "left", "baseline", 11.5),  # bottom corners share one baseline
    "config": (0.86, -0.82, "right", "baseline", 11.5),
}
COLOUR = {
    "number": "ink",
    "mass": "shade",
    "en": "shade",
    "name": "ink",
    "config": "shade",
}  # field -> tone
KEY_LABELS = {
    "number": "atomic number",
    "mass": "atomic mass (u); [ ] = longest-lived isotope",
    "en": "electronegativity (Pauling)",
    "config": "valence electrons",
}


def _pos(fx: float, fy: float) -> tuple[str, str]:
    """aes expressions for a point at fractions (fx, fy) of a tile's half-width/half-height from its centre."""
    return (
        f"(xmin + xmax) / 2 + {fx} * (xmax - xmin) / 2",
        f"(ymin + ymax) / 2 + {fy} * (ymax - ymin) / 2",
    )


def tile(data: pd.DataFrame, k: float = 1.0) -> list:
    """Tile and text layers for cells with xmin/xmax/ymin/ymax; k scales fonts (key tile)."""
    layers = [
        geom_rect(aes(xmin="xmin", xmax="xmax", ymin="ymin", ymax="ymax", fill="family"), data=data, color="none"),
    ]  # fmt: skip
    for field, tone in COLOUR.items():
        fx, fy, ha, va, size = LAYOUT[field]
        layers.append(
            geom_text(
                aes(*_pos(fx, fy), label=field, color=tone),
                data=data,
                size=size * k,
                ha=ha,
                va=va,
            )
        )
    fx, fy, ha, _, size = LAYOUT["symbol"]
    for state, (tone, style) in SYMBOL.items():
        sub = data[data["state"] == state]
        if len(sub):
            layers.append(
                geom_text(
                    aes(*_pos(fx, fy), label="symbol", color=tone),
                    data=sub,
                    size=size * k,
                    ha=ha,
                    **style,
                )
            )
    return layers


def dash_aligned(
    data: pd.DataFrame, field: str, tone: str, dy: float, size: float, **style
) -> list:
    """Text layers for "a–b" labels in *field*, coloured by column *tone*, with the en dash centred on x so
    stacked labels line up at it."""
    half = (
        0.5 * size / 2 / PT_PER_UNIT
    )  # en dash ≈ 0.5 em wide in Atkinson Hyperlegible Next
    parts = data.assign(
        a=data[field].str.split("–").str[0],
        b=data[field].str.split("–").str[1],
        dash="–",
    )
    y = f"y + {dy}"
    return [
        geom_text(
            aes(f"x + {dx}", y, label=label, color=tone),
            data=parts,
            size=size,
            ha=ha,
            **style,
        )
        for dx, label, ha in (
            (-half, "a", "right"),
            (0, "dash", "center"),
            (half, "b", "left"),
        )
    ]


def _left(c: int) -> float:
    """x of the left edge of a metal tile in group c."""
    return (c - 0.5) * XS - SX + GAP


KEY_X, KEY_Y, KEY_K = 4.3, -1.95 * YS, 1.8
KEY_HH = KEY_K * (YS / 2 - GAP)  # key tile half-height
key = df[df["symbol"] == "Fe"].assign(
    xmin=KEY_X - KEY_K * (XS / 2 - GAP),
    xmax=KEY_X + KEY_K * (XS / 2 - GAP),
    ymin=KEY_Y - KEY_HH,
    ymax=KEY_Y + KEY_HH,
)
LABEL_X = KEY_X + KEY_K * XS / 2 + 0.2
CAP = 0.668  # cap height of the font, in em (OS/2 sCapHeight / unitsPerEm)
KEY_SIZE = 13  # pt, key label font
KEY_LINES: dict[
    float, tuple[str, list[float]]
] = {}  # baseline fraction -> (label, cap centres of its fields)
for field, text in KEY_LABELS.items():
    fy, size = LAYOUT[field][1], LAYOUT[field][4]
    centre = KEY_Y + KEY_HH * fy + CAP * size * KEY_K / 2 / PT_PER_UNIT
    label, centres = KEY_LINES.get(fy, ("", []))
    KEY_LINES[fy] = (f"{label}  •  {text}" if label else text, [*centres, centre])
KEY_TEXT = [  # (label baseline y, label): label cap centre on the mean cap centre of the corners it describes
    (sum(c) / len(c) - CAP * KEY_SIZE / 2 / PT_PER_UNIT, s)
    for s, c in KEY_LINES.values()
]
STATE_Y, STATE_HH = KEY_Y - KEY_HH - 0.38, 0.2  # swatch row under the key tile
SAMPLE_X = [
    _left(c) for c in range(5, 5 + len(SYMBOL))
]  # swatch left edges on groups 5–8
LEG_SQ, LEG_ROW = 0.29, 0.31  # colour-legend square side and row pitch
LEGEND = pd.DataFrame(  # row: one family; metals under group 9, non-metals under group 11, one row above the key top
    [
        {
            "family": f,
            "x": _left(c),
            "y": KEY_Y + KEY_HH - LEG_SQ / 2 - (i - 1) * LEG_ROW,
        }
        for c, metal in ((9, True), (11, False))
        for i, f in enumerate(f for f, (_, m) in FAMILY.items() if m == metal)
    ]
)
CONDITIONS = [  # under the key tile's right edge, flush with the swatches' top and bottom
    (STATE_Y + STATE_HH, f"{T_STATE:g} K", "top"),
    (STATE_Y - STATE_HH, f"{P_STATE:g} kPa", "bottom"),
]
SAMPLE_BG = key["family"].iloc[0]  # state samples sit on the key element's colour
LOOK = theme_yusina()
LOOK._rcParams.update(  # added themes merge themeables only, so the mathtext font goes on the base theme
    {"mathtext.fontset": "custom", "mathtext.rm": FONT, "mathtext.default": "regular"}
)

plot = (
    ggplot()
    + tile(df)
    + tile(key, k=KEY_K)
    + geom_rect(aes(xmin="xmin", xmax="xmax", ymin="ymin", ymax="ymax", fill="family"), data=placeholders, color="none")
    + geom_segment(aes("x", "y", xend="xend", yend="yend"), data=_divider(main), size=DIVIDER_PT, color=DIVIDER, lineend="projecting")
    + dash_aligned(placeholders, "range", "ink", 0.15, 19)  # regular, as atomic numbers; two lines centred on the tile
    + dash_aligned(placeholders, "span", "ink", -0.15, 19, fontweight="bold")  # bold, as symbols; same size as 57–71
    + [annotate("text", x=LABEL_X, y=y, label=s, size=KEY_SIZE, ha="left", va="baseline", color=MUTED) for y, s in KEY_TEXT]
    + geom_rect(aes(xmin="x", xmax=f"x + {LEG_SQ}", ymin=f"y - {LEG_SQ / 2}", ymax=f"y + {LEG_SQ / 2}", fill="family"), data=LEGEND)
    + geom_text(aes(f"x + {LEG_SQ + 0.1}", "y", label="family"), data=LEGEND, size=14, ha="left", color=INK)
    + [annotate("text", x=key["xmax"].iloc[0], y=y, label=s, size=13, ha="right", va=va, color=MUTED) for y, s, va in CONDITIONS]
    + annotate("rect", xmin=SAMPLE_X, xmax=[x + 2 * STATE_HH for x in SAMPLE_X], ymin=STATE_Y - STATE_HH, ymax=STATE_Y + STATE_HH, fill=FILL[SAMPLE_BG])
    + [
        annotate("text", x=x + STATE_HH, y=STATE_Y, label="Aa", size=20, ha="center", color=TONE[tone][SAMPLE_BG], **style)
        for x, (tone, style) in zip(SAMPLE_X, SYMBOL.values())
    ]
    + [annotate("text", x=x + 2 * STATE_HH + 0.1, y=STATE_Y, label=s, size=13, ha="left", color=MUTED) for x, s in zip(SAMPLE_X, SYMBOL)]
    + annotate("text", x=GROUP_X.tolist(), y=-YS / 2 + 0.14, label=[str(int(g)) for g in GROUP_X.index], size=15, color=MUTED)
    + annotate("text", x=0.3 - SX, y=PERIOD_Y.tolist(), label=[str(int(-p)) for p in PERIOD_Y.index], size=15, color=MUTED)
    + annotate("text", x=2.5 * XS - SX, y=[-8.5 * YS - SY, -9.5 * YS - SY], label=["lanthanoids", "actinoids"], size=13, ha="right", color=MUTED)
    + scale_fill_manual(values=FILL, guide=None)
    + scale_color_identity()
    + coord_equal(expand=False, xlim=(0.1 - SX, 18.7 * XS), ylim=(-10 * YS - SY - 0.6, -YS / 2 + 0.35))
    + annotate("text", x=18.5 * XS - GAP, y=-10 * YS - SY - 0.35, label=f"Data: mendeleev {version('mendeleev')} (Ł. M. Mentel)", size=12, ha="right", color=MUTED)
    + labs(fill=None, title="Periodic table of the elements", subtitle="after D. I. Mendeleev, 1869")
    + LOOK
    + theme(
        axis_text=element_blank(),
        axis_title=element_blank(),
        axis_ticks=element_blank(),
        axis_line=element_blank(),
        panel_grid_major=element_blank(),
        plot_background=element_rect(fill=PAPER, color="none"),
        text=element_text(family=FONT),
        plot_title=element_text(size=34, color=INK, ha="center"),
        plot_subtitle=element_text(size=17, color=MUTED, ha="center"),
        figure_size=(30, 30 / 2**0.5),  # A3 landscape proportions; prints to A3 at scale 420 mm / 30 in ≈ 0.55
    )
)  # fmt: skip
out = Path(__file__).parents[1] / "gallery" / "periodic_table.png"
plot.save(
    out, dpi=300 * (420 / 25.4) / 30, verbose=False, limitsize=False
)  # 300 dpi once printed on A3
plot.save(out.with_suffix(".pdf"), verbose=False, limitsize=False)
print(out)
