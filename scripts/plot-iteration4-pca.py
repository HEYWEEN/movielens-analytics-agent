"""Plot recorded PCA retention/compression metrics and live Token comparison. Optional dependency: matplotlib."""

import json
from pathlib import Path

from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter

from iteration4_tokens import plot_tokens

folder = Path(__file__).resolve().parents[1] / "docs/evidence/iteration4"
record = json.loads((folder / "pca.json").read_text(encoding="utf-8"))
rows = record["pca"]["rows"]

# Figure 1: Ten-genre PCA test retention, compression ratio, and fallback count.
fig, ax = plt.subplots(figsize=(10.2, 5.5))
fig.subplots_adjust(left=0.14, right=0.80, top=0.85, bottom=0.11)
ax.set(xlim=(0.40, 0.90), ylim=(len(rows) - 0.45, -0.55))
ax.set_yticks(range(len(rows)), [r["genre"] for r in rows], fontsize=11)
ax.xaxis.set_major_formatter(PercentFormatter(1))
ax.tick_params(length=0, pad=8, colors="#253447")
ax.spines[:].set_visible(False)
ax.grid(axis="x", color="#E0E6EC")
ax.set_axisbelow(True)
ax.axvline(0.80, color="#D65B30", lw=1.4, ls="--", alpha=0.85, zorder=1, label="80% pass threshold")

for i, row in enumerate(rows):
    ax.plot([row["compression"], row["test_retention"]], [i, i], color="#C1CBD5", lw=2, zorder=1)
    color = "#18688F" if row["verdict"] == "通过" else "#D65B30"
    ax.scatter([row["test_retention"]], [i], color=color, s=85, zorder=3)
    ax.scatter([row["compression"]], [i], color="#64748B", s=44, marker="D", edgecolors="white", lw=0.6, zorder=2)
    status = "PASS" if row["verdict"] == "通过" else "REVIEW"
    ax.text(
        0.92, i,
        f"d={row['dimensions']}  |  {status}  |  {row['fallback_n']}/{row['audit_n']} fb",
        ha="left", va="center", fontsize=9.8, color="#253447",
    )

# Legend proxy handles
ax.scatter([], [], color="#18688F", s=85, label="Test retention (PASS)")
ax.scatter([], [], color="#D65B30", s=85, label="Test retention (REVIEW)")
ax.scatter([], [], color="#64748B", s=44, marker="D", label="Compression ratio (1 - d/18)")
ax.legend(loc="lower left", bbox_to_anchor=(-0.03, 1.01), ncol=2, frameon=False, fontsize=10)
ax.text(0.92, -1.05, "Dim | Verdict | Fallback", ha="left", va="center", fontsize=9.5, color="#253447")
fig.savefig(folder / "pca.png", dpi=180, facecolor="white")
plt.close(fig)

plot_tokens(record, folder / "pca-tokens.png")
