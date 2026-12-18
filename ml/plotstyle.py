"""One figure style for the whole report (Times New Roman, to match the document)."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# fixed categorical order (validated palette, light surface), never cycled
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
METHOD_COLOR = {"PCA": SERIES[0], "DPCA": SERIES[1], "AE1": SERIES[2], "AE2": SERIES[3]}
METHOD_NAME = {"PCA": "PCA", "DPCA": "DPCA", "AE1": "AE one-stage", "AE2": "AE two-stage"}
BLUE_RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
NEUTRAL = "#9c9c9c"
INK, INK2 = "#191919", "#666666"
DIVERGING = "RdBu_r"   # blue <-> red through a light neutral; used only for signed correlations

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "DejaVu Serif"],
    "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9, "legend.fontsize": 8,
    "xtick.labelsize": 8, "ytick.labelsize": 8, "axes.edgecolor": INK2, "axes.labelcolor": INK,
    "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.6, "axes.axisbelow": True,
    "lines.linewidth": 1.6, "figure.dpi": 110, "savefig.dpi": 300, "savefig.bbox": "tight",
    "legend.frameon": False,
})


def save(fig, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
