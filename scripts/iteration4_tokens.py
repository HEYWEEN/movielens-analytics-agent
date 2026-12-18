"""Shared standard/PTC token chart. Show audited failures without a savings rate."""

from matplotlib import pyplot as plt


def plot_tokens(record, output):
    if record["experiment"] != "live":
        return
    comp = record["comparison"]
    single, batch = sorted(comp)
    title = "Classification" if single == "1.1" else "PCA"
    labels = [f"{task} {size}\n{mode}" for task, size in ((single, "Single"), (batch, "Batch (10)"))
              for mode in ("Standard", "PTC")]
    entries = []
    for task in (single, batch):
        pair = comp[task]
        flagged_modes = set()
        if task == "1.2" and record.get("status") == "review":
            flagged_modes = set(record["model_means"])
        if pair["different_genres"] or (pair["savings_percent"] is None) != bool(flagged_modes):
            raise ValueError(f"{task} 尚未通过两种模式的对照验收")
        for mode in ("standard", "ptc"):
            run = pair["modes"][mode]
            usage = run["usage"]
            if mode in flagged_modes:
                valid = run["status"] == "review" and run["problems"] == ["平均指标不符"]
            else:
                valid = run["status"] == "completed"
            if (not valid or not usage
                    or usage["prompt_tokens"] + usage["completion_tokens"] != usage["total_tokens"]):
                raise ValueError(f"{task}/{mode} 缺少有效的 API 用量")
            entries.append(usage)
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

    for task, i in ((single, 1), (batch, 3)):
        if comp[task]["savings_percent"] is None:
            ax.text((x[i - 1] + x[i]) / 2, max(totals) * 1.11,
                    "Model means failed validation", ha="center", color="#A74321", fontsize=10)
            continue
        change = -comp[task]["savings_percent"]
        target = totals[i] + max(totals) * 0.08
        height = totals[i - 1] + max(totals) * 0.08 if i == 1 else totals[i - 1] * 0.62
        # Small savings or increased cost leave no space for a downward arrow.
        arrow = height - target > max(totals) * 0.06
        color = "#18688F" if change <= 0 else "#D65B30"
        ax.annotate(
            f"{change:+.2f}%" if change else "0.00%", xy=(x[i], target),
            xytext=(x[i], height if arrow else target),
            ha="center", va="bottom", fontsize=10.5 if i == 1 else 11, fontweight="bold", color=color,
            arrowprops=dict(arrowstyle="->", color=color, lw=1.4 if i == 1 else 1.5) if arrow else None,
        )
    model_name = record["settings"]["model"]
    ax.set_title(f"{title} Tasks ({single} & {batch}) Token Usage: Standard vs PTC ({model_name})",
                 loc="left", fontsize=12, fontweight="bold", color="#253447", pad=32)
    ax.legend(loc="upper left", bbox_to_anchor=(0.0, 1.11), ncol=2, frameon=False, fontsize=10)
    fig.savefig(output, dpi=180, facecolor="white")
    plt.close(fig)
