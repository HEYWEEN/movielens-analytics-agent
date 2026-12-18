"""Plot recorded classification scores and live Token comparison. Optional dependency: matplotlib."""

import json
from pathlib import Path

from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter

from iteration4_tokens import plot_tokens

folder = Path(__file__).resolve().parents[1] / "docs/evidence/iteration4"
record = json.loads((folder / "classification.json").read_text(encoding="utf-8"))
rows = record["classification"]["rows"]
fig, ax = plt.subplots(figsize=(10, 5.4))
fig.subplots_adjust(left=0.14, right=0.85, top=0.86, bottom=0.11)
ax.set(xlim=(-0.015, 1.015), ylim=(len(rows) - 0.45, -0.55))
ax.set_yticks(range(len(rows)), [r["genre"] for r in rows], fontsize=11)
ax.xaxis.set_major_formatter(PercentFormatter(1))
ax.tick_params(length=0, pad=8, colors="#253447")
ax.spines[:].set_visible(False)
ax.grid(axis="x", color="#E0E6EC")
ax.set_axisbelow(True)
for i, row in enumerate(rows):
    ax.plot([row["recall"], row["accuracy"]], [i, i], color="#C1CBD5", lw=2, zorder=1)
    positives = row["test_positive"]
    detected = row["confusion_matrix"][1][1]
    ax.text(1.12, i, f"{detected} / {positives}", ha="center", va="center", color="#253447")
ax.scatter([r["accuracy"] for r in rows], range(len(rows)), label="Accuracy",
           color="#18688F", s=85, zorder=2)
ax.scatter([r["recall"] for r in rows], range(len(rows)), label="High-reputation recall",
           color="#D65B30", s=44, marker="D", edgecolors="white", lw=0.6, zorder=3)
ax.legend(loc="lower left", bbox_to_anchor=(-0.03, 1.01), ncol=2, frameon=False, fontsize=11)
ax.text(1.12, -1.1, "Found / actual", ha="center", va="center", fontsize=10, color="#253447")
fig.savefig(folder / "classification.png", dpi=180, facecolor="white")
plt.close(fig)
plot_tokens(record, folder / "classification-tokens.png")
