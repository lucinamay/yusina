"""Hydrogen-like atomic orbitals in periodic-table order and the two-centre bonds they form, as 3D |ψ|
isosurfaces on a portrait A3 sheet; writes gallery/atomic_orbitals.png.

Run with ``uv run --extra orbitals`` (scikit-image for marching cubes).
"""

from collections.abc import Callable
from math import factorial
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.colors import to_rgb
from matplotlib.lines import Line2D
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from scipy.linalg import eigh
from scipy.special import genlaguerre, sph_harm_y
from skimage.measure import marching_cubes
from yusina.palettes import _oklch, ladder
from yusina.style import set_style

Psi = Callable[[np.ndarray, np.ndarray, np.ndarray], np.ndarray]
CART = {  # (ℓ, m) -> Cartesian form of the real spherical harmonic; checked against scipy's complex Y_ℓ^m
    (0, 0): "",
    (1, 1): "x", (1, -1): "y", (1, 0): "z",
    (2, -2): "xy", (2, 1): "xz", (2, -1): "yz", (2, 2): "x^2-y^2", (2, 0): "z^2",
    (3, 0): "z^3", (3, 1): "xz^2", (3, -1): "yz^2", (3, -2): "xyz", (3, 2): "z(x^2-y^2)",
    (3, 3): "x(x^2-3y^2)", (3, -3): "y(3x^2-y^2)",
}  # fmt: skip


def real_harmonic(l: int, m: int, theta: np.ndarray, phi: np.ndarray) -> np.ndarray:
    """Real spherical harmonic Y_ℓm from scipy's complex one (Condon–Shortley phase)."""
    y = sph_harm_y(l, abs(m), theta, phi)
    if m == 0:
        return y.real
    return np.sqrt(2) * (-1) ** m * (y.real if m > 0 else y.imag)


def radial(n: int, l: int, r: np.ndarray) -> np.ndarray:
    """Normalised hydrogen radial function R_nℓ(r), r in Bohr radii."""
    rho = 2 * r / n
    norm = np.sqrt((2 / n) ** 3 * factorial(n - l - 1) / (2 * n * factorial(n + l)))
    return norm * rho**l * np.exp(-rho / 2) * genlaguerre(n - l - 1, 2 * l + 1)(rho)


def extent(n: int, l: int, q: float = 0.995) -> float:
    """Radius (Bohr) holding fraction *q* of the radial probability r²R²."""
    r = np.linspace(0, 6 * n * n + 10, 4000)
    p = np.cumsum((r * radial(n, l, r)) ** 2)
    return float(r[np.searchsorted(p / p[-1], q)])


def hydrogen(n: int, l: int, m: int, cx: float = 0.0) -> Psi:
    """ψ_nℓm of a hydrogen atom centred at (cx, 0, 0)."""

    def psi(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        x = x - cx
        r = np.sqrt(x**2 + y**2 + z**2) + 1e-12
        return radial(n, l, r) * real_harmonic(l, m, np.arccos(z / r), np.arctan2(y, x))

    return psi


def surface(
    psi: Psi,
    half: tuple[float, float, float],
    k: int,
    enclosed: float,
    cut: bool = False,
):
    """Triangles of the surface |ψ| = c enclosing fraction *enclosed* of ψ² inside the box ±*half*, k voxels
    across its widest side; *cut* keeps the half x ≤ 0 and closes it on the plane x = 0.
    Returns triangles (F, 3, 3), sign of ψ per triangle, and whether it lies on the cut face."""
    step = 2 * max(half) / k
    axes = [np.arange(-h, h + step / 2, step) for h in half]
    x, y, z = np.meshgrid(*axes, indexing="ij")
    value = psi(x, y, z)
    density = np.sort((value**2).ravel())[::-1]
    c = np.sqrt(density[np.searchsorted(np.cumsum(density) / density.sum(), enclosed)])
    field = np.abs(value) - c
    if cut:
        field = np.minimum(
            field, -x / half[0] * c
        )  # intersect with the half-space x ≤ 0
    verts, faces, _, _ = marching_cubes(field, 0.0, spacing=(step, step, step))
    tri = verts[faces] + np.array([a[0] for a in axes])
    centre = tri.mean(axis=1)
    return tri, np.sign(psi(*centre.T)), cut & (np.abs(centre[:, 0]) < step / 2)


def midplane_sign(a: Psi, b: Psi, half: tuple[float, float, float]) -> float:
    """Sign of ∫ψ_a ψ_b over the plane x = 0 between the nuclei: +1 if a + b piles up density there (bonding).
    The full overlap integral would not do: for p–p σ it changes sign with the nuclear separation."""
    y, z = np.meshgrid(
        np.linspace(-half[1], half[1], 96),
        np.linspace(-half[2], half[2], 96),
        indexing="ij",
    )
    x = np.zeros_like(y)
    return float(np.sign((a(x, y, z) * b(x, y, z)).sum()))


def two_level(
    alpha_a: float, alpha_b: float, beta: float, s: float
) -> tuple[np.ndarray, np.ndarray]:
    """Two-orbital Hückel model with overlap s: energies (bonding, antibonding) and coefficients (c_A, c_B) per
    row, c_A > 0. Overlap raises the antibonding level more than it lowers the bonding one; unequal α put the
    bonding orbital mostly on the lower atomic orbital and the antibonding one on the higher."""
    e, c = eigh([[alpha_a, beta], [beta, alpha_b]], [[1, s], [s, 1]])
    return e, (c * np.sign(c[0])).T


def shade(tri: np.ndarray, base: np.ndarray, light: np.ndarray) -> np.ndarray:
    """Per-triangle RGB: *base* (F, 3) dimmed by two-sided Lambert lighting from direction *light*."""
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normal /= np.linalg.norm(normal, axis=1, keepdims=True) + 1e-12
    return np.clip(base * (0.62 + 0.38 * np.abs(normal @ light))[:, None], 0, 1)


def main() -> None:
    font, font_dir = (
        "Atkinson Hyperlegible Next",
        Path.home() / ".local/share/fonts/atkinson-hyperlegible-next",
    )
    for f in sorted(font_dir.glob("AtkinsonHyperlegibleNext-*.ttf")):
        font_manager.fontManager.addfont(f)
    set_style()
    plt.rcParams.update({
        "font.family": font, "mathtext.fontset": "custom", "mathtext.rm": font,
        "mathtext.default": "regular", "mathtext.fallback": "stixsans",  # Atkinson has no σ, δ, φ
    })  # fmt: skip
    ink, muted, paper = "#211F1E", "#5E5853", "#FBF9F4"
    block_fill = (
        "#EBA18B",
        "#C3B6D6",
        "#A9C1DC",
        "#D0CE7E",
    )  # periodic-table fills: alkali, post-transition,
    # transition metal, actinoid; their hues mark ℓ = s, p, d, f and λ = σ, π, δ
    tone = {  # ℓ -> (ψ > 0: dark, saturated; ψ < 0: light, desaturated)
        l: (
            np.array(to_rgb(ladder([_oklch(c)[2]], 0.10, [0.55])[0])),
            np.array(to_rgb(ladder([_oklch(c)[2]], 0.035, [0.86])[0])),
        )
        for l, c in enumerate(block_fill)
    }
    k, k_s, enclosed = (
        96,
        128,
        0.9,
    )  # voxels across a box (s: finer, for the nodal shells); enclosed probability
    width, height = 30 / 2**0.5, 30  # A3 portrait

    def light_for(elev: float, azim: float) -> np.ndarray:
        """Light direction: the camera direction tilted up and to the left."""
        e, a = np.radians(elev), np.radians(azim)
        v = np.array(
            [np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)]
        ) + np.array([-0.4, 0.0, 0.7])
        return v / np.linalg.norm(v)

    def draw(
        rect: tuple[float, float, float, float],
        parts,
        half,
        elev: float,
        azim: float,
        zoom: float,
    ) -> None:
        """3D axes at *rect* (inches: x0, y0, w, h) holding surfaces *parts*: (tri, sign, on_cut, ℓ or λ)."""
        light = light_for(elev, azim)
        tris, colours = [], []
        for tri, sign, on_cut, l in parts:
            base = np.where(sign[:, None] > 0, tone[l][0], tone[l][1])
            base = np.where(
                on_cut[:, None], 1 - 0.6 * (1 - base), base
            )  # cut face: paler than its phase
            tris.append(tri)
            colours.append(shade(tri, base, light))
        tri, colour = np.concatenate(tris), np.concatenate(colours)
        x0, y0, w, h = rect
        ax = fig.add_axes(
            (x0 / width, y0 / height, w / width, h / height), projection="3d"
        )
        ax.add_collection3d(
            Poly3DCollection(tri, facecolors=colour, edgecolors=colour, linewidths=0.15)
        )
        ax.set(
            xlim=(-half[0], half[0]), ylim=(-half[1], half[1]), zlim=(-half[2], half[2])
        )
        ax.set_box_aspect(half, zoom=zoom)
        ax.view_init(elev=elev, azim=azim)
        ax.set_axis_off()
        ax.patch.set_alpha(0)

    def text(x: float, y: float, s: str, **kw) -> None:
        """Figure text at (x, y) inches from the top-left corner."""
        fig.text(
            x / width,
            1 - y / height,
            s,
            **{"ha": "center", "va": "top", "color": ink, **kw},
        )

    fig = plt.figure(figsize=(width, height), facecolor=paper)

    # atomic orbitals laid out as the periodic table: each orbital holds two electrons, so it spans two group
    # columns (s 2, p 6, d 10, f 14), and each row shows the subshell that fills in that period
    col_w, top0, row_h = (width - 0.6) / 18, 2.0, 1.4  # inches
    first_col = {
        0: 1,
        1: 13,
        2: 3,
        3: 3,
    }  # ℓ -> first group column of its block (f: the row below, from 3)
    n_of = {
        0: 0,
        1: 0,
        2: -1,
        3: -2,
    }  # ℓ -> n relative to the period: ns, np, (n−1)d, (n−2)f
    side = min(2 * col_w, row_h - 0.28)  # orbital box

    def row_top(period: int, l: int) -> float:
        """Top (inches) of the row holding the ℓ subshell of *period*; f rows sit below the table."""
        if l == 3:
            return top0 + 7 * row_h + 0.4 + (period - 6) * row_h
        return top0 + (period - 1) * row_h

    text(width / 2, 0.35, "Atomic orbitals", size=30)
    text(
        width / 2,
        0.92,
        f"hydrogen-like, {enclosed:.0%} of probability",
        size=14,
        color=muted,
    )
    for period in range(1, 8):
        for l in range(4):
            n = period + n_of[l]
            if n <= l:
                continue
            for i, m in enumerate(m for (ll, m) in CART if ll == l):
                half = (extent(n, l),) * 3
                tri, sign, on_cut = surface(
                    hydrogen(n, l, m), half, k_s if l == 0 else k, enclosed, cut=l == 0
                )
                cx = 0.3 + (first_col[l] - 1 + 2 * i + 1) * col_w
                y = row_top(period, l)
                draw((cx - side / 2, height - y - side, side, side), [(tri / half[0], sign, on_cut, l)],
                     (1, 1, 1), 20, -60, 2.0)  # fmt: skip
                label = f"{n}{'spdf'[l]}" + (f"$_{{{CART[(l, m)]}}}$" if l else "")
                text(cx, y + side - 0.02, label, size=12)
    headers = {  # ℓ -> (x, y) in empty cells of the table: s above it, p over He's row, d in period 3, f beside its rows
        0: (0.3 + col_w, top0 - 0.35),
        1: (0.3 + 15 * col_w, top0 + row_h - 0.5),
        2: (0.3 + 7 * col_w, top0 + 3 * row_h - 0.5),
        3: (0.3 + col_w, row_top(6, 3) + row_h - 0.2),
    }
    for l, (x, y) in headers.items():
        text(x, y, f"{'spdf'[l]}  ·  ℓ = {l}", size=17, color=tone[l][0])

    # bonds: two atomic orbitals on the x axis combine in phase (bonding) or out of phase (antibonding)
    bonds = [  # (λ, symbol, header, (orbital, atom, electrons) A and B, (α_A, α_B, β, S) in eV)
        (0, r"\sigma", "s + s", ((1, 0, 0), "H", 1), ((1, 0, 0), "H", 1), (-13.6, -13.6, -6.0, 0.25)),
        (0, r"\sigma", "s + p", ((1, 0, 0), "H", 1), ((2, 1, 1), "F", 1), (-13.6, -18.6, -5.0, 0.2)),
        (0, r"\sigma", "p + p, end-on", ((2, 1, 1), "F", 1), ((2, 1, 1), "F", 1), (-18.6, -18.6, -4.0, 0.2)),
        (1, r"\pi", "p + p, side-on", ((2, 1, 0), "C", 1), ((2, 1, 0), "C", 1), (-11.3, -11.3, -2.5, 0.12)),
        (0, r"\sigma", "d + p, donation", ((3, 2, 2), "Ti", 0), ((3, 1, 1), "Cl", 2), (-9.0, -13.0, -3.0, 0.1)),
        (1, r"\pi", "d + p, back-donation (M–CO)", ((3, 2, 1), "Fe", 2), ((2, 1, 0), "C", 0),
         (-9.0, -6.0, -1.5, 0.05)),
        (2, r"\delta", "d + d,  as in Re$_2$Cl$_8^{2-}$", ((3, 2, -1), "Re", 1), ((3, 2, -1), "Re", 1),
         (-9.0, -9.0, -0.6, 0.03)),
    ]  # fmt: skip
    centres = [0.3 + (width - 0.6) / 4 * (j + 0.5) for j in range(4)]
    elev, azim, kb = 28, -78, 80
    mol_zoom, atom_zoom = (
        0.56,
        1.15,
    )  # molecule zoom per unit box aspect (x over z); atom zoom
    text(width / 2, 15.35, "Bonds", size=30)
    text(width / 2, 15.92, "bonding (Hückel model and orbitals)", size=14, color=muted)

    def line(xs, ys, **kw) -> None:
        """Figure line through points (inches from the top-left corner)."""
        fig.add_artist(
            Line2D(
                [x / width for x in xs],
                [1 - y / height for y in ys],
                transform=fig.transFigure,
                **kw,
            )
        )

    def level(x0: float, x1: float, y: float, electrons: int, up: bool = True) -> None:
        """Energy level from x0 to x1 at height y, holding 0–2 electrons as half-arrows (↿ up, ⇂ down); *up* sets
        the spin of a single electron."""
        line([x0, x1], [y, y], color=ink, lw=2.4, solid_capstyle="butt")
        xc, h = (x0 + x1) / 2, 0.17
        spins = {0: [], 1: [(xc, up)], 2: [(xc - 0.07, True), (xc + 0.07, False)]}[
            electrons
        ]
        for x, spin_up in spins:
            line([x, x], [y + h, y - h], color=ink, lw=1.6)
            if spin_up:  # barb left of the top
                line([x, x - 0.07], [y - h, y - h + 0.1], color=ink, lw=1.6)
            else:  # barb right of the bottom
                line([x, x + 0.07], [y + h, y + h - 0.1], color=ink, lw=1.6)

    def connect(x0: float, y0: float, x1: float, y1: float) -> None:
        """Dashed connector from an atomic level end to a molecular level end, under the shapes."""
        line([x0, x1], [y0, y1], color="#A39D97", lw=1.1, ls=(0, (3, 3)), zorder=-1)

    def shape(cx: float, cy: float, side: float, parts, half, zoom: float) -> None:
        """3D surfaces centred at (cx, cy) inches from the top-left, in a square axes of *side*."""
        draw(
            (cx - side / 2, height - cy - side / 2, side, side),
            parts,
            half,
            elev,
            azim,
            zoom,
        )

    def bond_box(
        a: tuple[int, int, int], b: tuple[int, int, int]
    ) -> tuple[float, tuple[float, float, float]]:
        """Nuclear separation (0.95 × mean ⟨r⟩, H₂: 1.4 Bohr) and box half-widths for orbitals *a*, *b*."""
        mean_r = [(3 * n * n - l * (l + 1)) / 2 for n, l, _ in (a, b)]
        d = 0.95 * sum(mean_r) / 2
        e = 0.8 * max(extent(n, l) for n, l, _ in (a, b))
        return d, (d / 2 + e, e, e)

    def pair_at(
        a: tuple[int, int, int],
        b: tuple[int, int, int],
        d: float,
        half,
    ) -> tuple[Psi, Psi]:
        """(φ_A, φ_B) at x = ∓d/2, φ_B's sign chosen so that φ_A + φ_B is the bonding sum."""
        pa, pb = hydrogen(*a, cx=-d / 2), hydrogen(*b, cx=d / 2)
        s = midplane_sign(pa, pb, half)
        return pa, lambda x, y, z: s * pb(x, y, z)

    # one energy diagram per bond type: atomic levels left and right, bonding below, antibonding above
    rows = [
        (16.8, 18.5, 22.0),
        (23.2, 24.9, 28.4),
    ]  # (header, antibonding, bonding) heights, inches from the top
    places = [(cx, row) for row in rows for cx in centres]
    for (cx, (y_head, y_anti, y_bond)), bond in zip(places, bonds):
        lam, sym, pair, (a, atom_a, e_a), (b, atom_b, e_b), huckel = bond
        d, half = bond_box(a, b)
        pa, pb = pair_at(a, b, d, half)
        (e_bond, e_anti), coef = two_level(*huckel)
        y_of = lambda e, e_bond=e_bond, e_anti=e_anti, y_bond=y_bond, y_anti=y_anti: (
            y_bond + (e - e_bond) / (e_anti - e_bond) * (y_anti - y_bond)
        )  # energy (eV) -> inches, bonding and antibonding at fixed heights
        text(cx, y_head, f"${sym}$  ·  {pair}", size=17, color=tone[lam][0])
        atoms = [  # (side, orbital, atom, electrons, α, ψ moved to the origin, spin of a single electron)
            (-1, a, atom_a, e_a, huckel[0], lambda x, y, z, pa=pa, d=d: pa(x - d / 2, y, z), True),
            (1, b, atom_b, e_b, huckel[1], lambda x, y, z, pb=pb, d=d: pb(x + d / 2, y, z), False),
        ]  # fmt: skip
        for side, (n, l, m), atom, electrons, alpha, psi, up in atoms:
            ax_, y_ao = cx + side * 1.55, y_of(alpha)
            atom_half = (half[1],) * 3
            shape(
                ax_,
                y_ao - 0.55,
                1.2,
                [surface(psi, atom_half, kb, enclosed) + (l,)],
                atom_half,
                atom_zoom,
            )
            level(ax_ - 0.35, ax_ + 0.35, y_ao, electrons, up=up)
            label = f"{n}{'spdf'[l]}" + (f"$_{{{CART[(l, m)]}}}$" if l else "")
            text(ax_, y_ao + 0.25, f"{atom} {label}", size=13, color=muted)
            for y in (y_anti, y_bond):
                connect(ax_ - side * 0.35, y_ao, cx + side * 0.5, y)
        n_bond = min(e_a + e_b, 2)
        for y, (ca, cb), star, electrons in (
            (y_bond, coef[0], "", n_bond),
            (y_anti, coef[1], "^*", e_a + e_b - n_bond),
        ):
            mo_psi = lambda x, y, z, pa=pa, pb=pb, ca=ca, cb=cb: (
                ca * pa(x, y, z) + cb * pb(x, y, z)
            )
            shape(cx, y - 0.62, 2.6, [surface(mo_psi, half, kb, enclosed) + (lam,)], half,
                  mol_zoom * half[0] / half[2])  # fmt: skip
            level(cx - 0.5, cx + 0.5, y, electrons)
            text(cx, y + 0.27, f"${sym}{star}$", size=17)

    # multiple bonds: σ along the axis plus one or two π
    d, half = bond_box((2, 1, 1), (2, 1, 1))
    m_x, (m_head, _, m_bond) = centres[3], rows[1]
    m_y = (m_head + m_bond) / 2
    text(m_x, m_head, "multiple bonds", size=17)
    orbitals = {
        0: (2, 1, 1),
        1: (2, 1, 0),
        2: (2, 1, -1),
    }  # σ from p_x, π from p_z and p_y
    in_phase = {i: pair_at(o, o, d, half) for i, o in orbitals.items()}
    thin = 0.75  # enclosed fraction here: a slimmer σ leaves the π lobes visible
    for j, (name, used) in enumerate(
        [("double: σ + π", [0, 1]), ("triple: σ + 2π", [0, 1, 2])]
    ):
        parts = [
            surface(
                lambda x, y, z, i=i: in_phase[i][0](x, y, z) + in_phase[i][1](x, y, z),
                half,
                kb,
                thin,
            )
            + (min(i, 1),)
            for i in used
        ]
        mx = m_x + (j - 0.5) * 2.5
        shape(mx, m_y, 2.5, parts, half, mol_zoom * half[0] / half[2])
        text(
            mx,
            m_y + 0.7,
            name.replace("σ", r"$\sigma$").replace("π", r"$\pi$"),
            size=16,
        )

    out = Path(__file__).parents[1] / "gallery" / "atomic_orbitals.png"
    plt.rcParams["savefig.bbox"] = (
        "standard"  # set_style saves tight; keep the full A3 page
    )
    fig.savefig(out, dpi=300 * (420 / 25.4) / width, facecolor=paper)
    print(out)


if __name__ == "__main__":
    main()
