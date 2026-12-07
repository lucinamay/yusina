"""yusina style for libraries other than matplotlib.

Every adapter reads ``yusina.tokens`` so one edit there restyles all backends.
Optional imports happen inside each function: install the extra you use
(``pip install yusina[plotly]`` / ``[plotnine]`` / ``[shade]`` / ``[protein]``).
"""

from __future__ import annotations

import matplotlib as mpl
import polars as pl

from yusina import tokens as t
from yusina._rcparams import build_rc
from yusina.colours import colourDict
from yusina.figures import _rgba

_WEIGHT = {"regular": "normal"}  # matplotlib -> CSS/plotnine weight names
_plotnine_defaults: dict[str, type] = {}  # strong refs: plotnine's Registry is a WeakValueDictionary


# ----------------------------------------------------------------- palettes ----
def ordinal_palette(n: int | None = None) -> dict[str, str]:
    """biosynfoni's continuous-discrete scale: ordinal steps ("1".."4") on YlGnBu
    samples, control/"-1" at the pale end. Returns the mapping every adapter
    below consumes (mpl ListedColormap, plotly discrete colorscale, plotnine
    scale_colour_manual, viewer colour commands). ``n`` keeps the first n
    ordinal steps; the control entry is always included."""
    steps = {k: v for k, v in colourDict["continuous"].items() if k != "-1"}
    if n is not None:
        steps = dict(list(steps.items())[:n])
    return {**steps, "-1": colourDict["continuous"]["-1"]}


# -------------------------------------------------------------------- plotly ----
def plotly_template(scale: float | str = 1.0, register: str = t.DEFAULT_REGISTER):
    """Build ``go.layout.Template`` from tokens (register font stack and cycle,
    transparent paper/plot background, grid alpha, INK axes), register it as
    ``pio.templates["yusina"]`` and make it the default template.
    ``generate.write_plotly_template`` dumps it to JSON."""
    import plotly.graph_objects as go
    import plotly.io as pio

    if isinstance(scale, str):
        scale = t.CONTEXTS[scale]
    reg = t.REGISTERS[register]
    pt = t.FONT_PT * scale
    axis = {
        "showgrid": reg["grid_alpha"] > 0, "gridcolor": _rgba(t.GRID, reg["grid_alpha"]),
        "gridwidth": t.LINEWIDTH["grid"] * scale, "zeroline": False,
        "showline": reg["spine_lw"] > 0, "linecolor": t.RULE, "linewidth": reg["spine_lw"] * scale or 1,
        "ticks": "outside", "tickcolor": t.RULE, "ticklen": t.TICK_LEN["major"] * scale,
        "tickwidth": t.LINEWIDTH["tick_major"] * scale, "tickfont": {"size": t.FONT_SCALE["tick_label"] * pt},
        "title": {"font": {"size": t.FONT_SCALE["axes_label"] * pt}},
    }
    layout = go.Layout(
        font={"family": ", ".join(reg["sans"]), "size": pt, "color": t.INK},
        colorway=list(reg["cycle"]),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        xaxis=axis, yaxis=axis,
        title={"font": {"size": t.FONT_SCALE["axes_title"] * pt,
                             "weight": _WEIGHT.get(reg["title_weight"], reg["title_weight"])}},
        legend={"bgcolor": "rgba(0,0,0,0)", "borderwidth": 0, "font": {"size": t.FONT_SCALE["legend"] * pt}},
    )
    template = go.layout.Template(layout=layout)
    pio.templates["yusina"] = template
    pio.templates.default = "yusina"  # call once, done, like set_style
    return template


# ------------------------------------------------------------------ plotnine ----
def theme_yusina(scale: float | str = 1.0, register: str = t.DEFAULT_REGISTER):
    """plotnine look: the register rcParams as a ``theme_matplotlib`` base plus
    fixes for what plotnine overrides (strip background, legend key, panel
    border, grid, spines). Returns a ``theme`` to add to a ggplot. Also makes
    the register cycle plotnine's default discrete colour/fill scale, globally,
    like ``set_style`` does for matplotlib; plotnine ignores ``axes.prop_cycle``."""
    from plotnine import (
        element_blank,
        element_line,
        element_text,
        scale_color_manual,
        scale_fill_manual,
        theme,
        theme_matplotlib,
    )
    from plotnine._utils.registry import Registry

    if isinstance(scale, str):
        scale = t.CONTEXTS[scale]
    reg = t.REGISTERS[register]
    valid = set(mpl.rcParams)
    rc = {k: v for k, v in build_rc(scale, register).items() if k in valid}
    grid = (element_line(color=t.GRID, alpha=reg["grid_alpha"], size=t.LINEWIDTH["grid"] * scale)
            if reg["grid_alpha"] > 0 else element_blank())
    spine = (element_line(color=t.RULE, size=reg["spine_lw"] * scale)
             if reg["spine_lw"] > 0 else element_blank())
    look = theme_matplotlib(rc=rc) + theme(
        panel_background=element_blank(), panel_border=element_blank(), plot_background=element_blank(),
        panel_grid_major=grid, panel_grid_minor=element_blank(), axis_line=spine,
        strip_background=element_blank(), strip_text=element_text(weight=reg["title_weight"]),
        legend_background=element_blank(), legend_key=element_blank(),
    )
    cycle = list(reg["cycle"])

    def default(base):  # ``make_scale`` looks defaults up by name in Registry
        class scale_yusina_discrete(base):
            def __init__(self, values=cycle, **kwargs):
                super().__init__(values=values, **kwargs)
        return scale_yusina_discrete

    colour, fill = default(scale_color_manual), default(scale_fill_manual)
    _plotnine_defaults.update(scale_color_discrete=colour, scale_colour_discrete=colour, scale_fill_discrete=fill)
    Registry.update(_plotnine_defaults)
    return look


# ------------------------------------------------------------- datashader ----
def _stream_agg(lf: pl.LazyFrame, cvs, x: str, y: str, value: str | None):
    """Stream ``lf`` through one ``ds.Canvas`` in ``collect_batches`` chunks; the
    full frame never materialises. Returns ``(count, total)`` xarrays, ``total``
    the per-pixel sum of *value* (None when no value) with NaN where count == 0."""
    import datashader as ds
    import pandas as pd

    cols = [c for c in (x, y, value) if c]
    count = total = None
    for batch in lf.select(cols).collect_batches():
        pdf = pd.DataFrame({c: batch[c].to_numpy() for c in cols})  # to_pandas() needs pyarrow
        n = cvs.points(pdf, x, y, ds.count())
        count = n if count is None else count + n
        if value:
            s = cvs.points(pdf, x, y, ds.sum(value)).fillna(0)
            total = s if total is None else total + s
    if count is None:
        raise ValueError("empty frame")
    if total is not None:
        total = total.where(count > 0)
    return count, total


def _cmap(cmap):
    return mpl.colormaps[cmap or t.CMAP] if isinstance(cmap or t.CMAP, str) else cmap


def _extent(lf: pl.LazyFrame, x: str, y: str) -> tuple[tuple[float, float], tuple[float, float]]:
    lo_x, hi_x, lo_y, hi_y = lf.select(pl.col(x).min().alias("x0"), pl.col(x).max().alias("x1"),
                                       pl.col(y).min().alias("y0"), pl.col(y).max().alias("y1")).collect().row(0)
    return (lo_x, hi_x), (lo_y, hi_y)


def shade_points(lf: pl.LazyFrame, x: str, y: str, agg: str | None = None,
                 width: int = 800, height: int = 600, cmap=None):
    """Rasterise >1e5 points: per-pixel count, or the sum of column *agg*.
    datashader 0.19 accepts pandas/dask/cuDF only, so ``lf`` is streamed in
    batches (see ``_stream_agg``). Returns a ``datashader.transfer_functions.Image``
    (xarray RGBA; ``.to_pil()`` for matplotlib ``imshow``) in the register cmap."""
    import datashader as ds
    import datashader.transfer_functions as tf

    x_range, y_range = _extent(lf, x, y)
    cvs = ds.Canvas(plot_width=width, plot_height=height, x_range=x_range, y_range=y_range)
    count, total = _stream_agg(lf, cvs, x, y, agg)
    return tf.shade(total if agg else count, cmap=_cmap(cmap))


def shade_heatmap(lf: pl.LazyFrame, row: str, col: str, value: str,
                  agg: str = "mean", cmap=None):
    """Same streaming path for dense long-form matrices (e.g. pairwise distances):
    integer *row*/*col* indices, one pixel per cell, *agg* in mean/sum/count."""
    import datashader as ds
    import datashader.transfer_functions as tf

    (_, n_col), (_, n_row) = _extent(lf, col, row)
    cvs = ds.Canvas(plot_width=int(n_col) + 1, plot_height=int(n_row) + 1,
                    x_range=(-0.5, n_col + 0.5), y_range=(-0.5, n_row + 0.5))
    count, total = _stream_agg(lf, cvs, col, row, value)
    assert total is not None
    cell = {"mean": total / count, "sum": total, "count": count}[agg]
    return tf.shade(cell, cmap=_cmap(cmap), how="linear")


# ---------------------------------------------------------- protein viewers ----
def viewer_colours(viewer: str = "pymol") -> str:
    """Emit the CYCLE / ordinal palette as colour commands for one viewer
    (``pymol`` ``set_color``, ``chimerax`` ``color name``, ``py3dmol`` hex list),
    so chains/ligands match the paper's figures. Which viewer do you use?"""
    raise NotImplementedError
