"""Plot recorded PCA retention/compression metrics and live Token comparison. Optional dependency: matplotlib."""

import json
from pathlib import Path

from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter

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

# Figure 2: Standard vs PTC live Token consumption (2.1 single-genre vs 2.2 ten-genre batch).
comp = record["comparison"]
labels = ["2.1 Single\nStandard", "2.1 Single\nPTC", "2.2 Batch (10)\nStandard", "2.2 Batch (10)\nPTC"]
entries = [
    comp["2.1"]["modes"]["standard"]["usage"],
    comp["2.1"]["modes"]["ptc"]["usage"],
    comp["2.2"]["modes"]["standard"]["usage"],
    comp["2.2"]["modes"]["ptc"]["usage"],
]
prompts_tok = [e["prompt_tokens"] for e in entries]
completions_tok = [e["completion_tokens"] for e in entries]
totals = [e["total_tokens"] for e in entries]

fig, ax = plt.subplots(figsize=(9.2, 5.4))
fig.subplots_adjust(left=0.12, right=0.96, top=0.80, bottom=0.15)
x = [0, 0.85, 2.2, 3.05]
bar_w = 0.56
ax.bar(x, prompts_tok, width=bar_w, color="#18688F", label="Prompt tokens")
ax.bar(x, completions_tok, width=bar_w, bottom=prompts_tok, color="#D65B30", label="Completion tokens")
ax.set_xticks(x, labels, fontsize=10.5)
ax.set_ylabel("Tokens", fontsize=11, color="#253447")
ax.set_ylim(0, max(totals) * 1.18)
ax.tick_params(length=0, pad=8, colors="#253447")
ax.spines["top"].set_visible(False)
ax.spines["right"].set_visible(False)
ax.spines["left"].set_color("#C1CBD5")
ax.spines["bottom"].set_color("#C1CBD5")
ax.grid(axis="y", color="#E0E6EC")
ax.set_axisbelow(True)

for xi, tot in zip(x, totals):
    ax.text(xi, tot + max(totals) * 0.018, f"{tot:,}", ha="center", va="bottom",
            fontsize=10.5, fontweight="bold", color="#253447")

s21 = comp["2.1"]["savings_percent"]
s22 = comp["2.2"]["savings_percent"]
ax.annotate(
    f"-{s21:.2f}%",
    xy=(x[1], totals[1] + max(totals) * 0.08),
    xytext=(x[1], totals[0] + max(totals) * 0.08),
    ha="center", va="bottom", fontsize=10.5, fontweight="bold", color="#18688F",
    arrowprops=dict(arrowstyle="->", color="#18688F", lw=1.4),
)
ax.annotate(
    f"-{s22:.2f}%",
    xy=(x[3], totals[3] + max(totals) * 0.08),
    xytext=(x[3], totals[2] * 0.62),
    ha="center", va="bottom", fontsize=11, fontweight="bold", color="#18688F",
    arrowprops=dict(arrowstyle="->", color="#18688F", lw=1.5),
)

model_name = (record.get("settings") or {}).get("model", "deepseek-flash")
ax.set_title(f"PCA Tasks (2.1 & 2.2) Token Usage: Standard vs PTC ({model_name})",
             loc="left", fontsize=12, fontweight="bold", color="#253447", pad=32)
ax.legend(loc="upper left", bbox_to_anchor=(0.0, 1.11), ncol=2, frameon=False, fontsize=10)
fig.savefig(folder / "pca-tokens.png", dpi=180, facecolor="white")
plt.close(fig)
print("Saved pca.png and pca-tokens.png")
