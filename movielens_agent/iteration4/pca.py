"""Tasks 2.1 / 2.2. Implement prepare() following docs/iteration4.md."""

from . import GENRES

TOOL_NAME = "evaluate_pca"
MEAN_FIELDS = ()
PROMPTS = {
    "2.1": "对 Action 偏好用户完成一次 PCA 评估。保存六个候选的结果，汇总三组人数、"
           "推荐维数、压缩比例、测试保留率、重构 RMSE、验收状态和近邻抽查结果。",
    "2.2": f"按{'、'.join(GENRES)}的顺序逐类调用 PCA 评估工具，每类一次。"
           "每类一行列出三组人数、推荐维数、压缩比例、测试保留率、重构 RMSE、验收状态、"
           "回退候选数、抽查人数、最差用户及其保留数。保留异常类型和原因。",
}


def prepare(data, raw_dir, shared_dir):
    """Build the global split here and return evaluate(genre, directory)."""
    raise NotImplementedError("任务 2 待接入。请阅读 docs/iteration4.md 的 PCA 交接章节。")
