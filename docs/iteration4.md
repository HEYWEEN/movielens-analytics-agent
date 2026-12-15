# 迭代四交接 · 分类与 PCA

接手任务 2 的同学先跑一次分类自检，再打开 [pca.py](../movielens_agent/iteration4/pca.py)。你的工作是实现 2.1 的单类评估，复用同一函数完成 2.2 的十类对照，最后写降维结果与 Token 分析。公共入口负责调用、留档、统计和核对。分类的样本单位是电影，降维的样本单位是用户。

| 部分 | 当前进度 | 负责人下一步 |
|---|---|---|
| 公共 Harness | 标准工具调用、受限 TypeScript 执行、逐轮用量、汇总和验收已接入 | 两人使用相同版本和模型配置 |
| 1.1、1.2 | 已用课程全量数据跑通四组离线核查，见[分类结果](iteration4-classification.md) | 分类负责人配置密钥后跑 `--task 1 --mode live`，补齐实测用量和轨迹 |
| 2.1、2.2 | 已注册 `evaluate_pca`，提供两条 Prompt 草案。调用时会提示待接入 | 降维负责人实现 `pca.prepare`，按本页验收后跑四组实测 |

## 1. 从干净的仓库开始

在仓库根目录操作。建议 Python 3.11–3.14，先建虚拟环境。两种模式的对照还需要 Deno，下面用 npm 将它装在本地忽略目录。已有同版本 Deno 时可跳过 npm 命令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-iteration4.txt
npm install --prefix .runtime --no-save --no-package-lock deno@2.9.9
python -m unittest test_iteration4 -v
```

Windows PowerShell 使用 `py -m venv .venv` 和 `.\.venv\Scripts\Activate.ps1`，后续命令相同。测试只用小样本和模拟的提供方响应。装好 Deno 后应有 8 项通过且无跳过。

将课程发放的 `users.dat`、`movies.dat`、`ratings.dat` 放到根目录 `ml-1m/`。课程原始三表版本为 `04a56a90fa50af01`，清洗版本为 `8891cc6d797569c0`。Git 仓库只提供代码和汇总证据，三张表需从课程包取得。已有通过核验的迭代一目录时，可直接使用它。

```bash
python runner.py --engine local
```

从最后一行 JSON 复制 `task_id`，把下方所有 `SOURCE_ID` 换成自己的 ID。本地模式复用相同清洗规则。要核对 Hadoop 运行记录，按根目录 README 使用 `./hadoop_local.sh run`，验收时去掉 `--allow-local`。

```bash
python verify_iteration1.py runs/SOURCE_ID --allow-local
python iteration4.py --source runs/SOURCE_ID --task 1 --mode check --output runs/iteration4/class-check
python verify_iteration4.py runs/iteration4/class-check --source runs/SOURCE_ID
```

第二条会训练 22 次随机森林并实际运行 TypeScript，第三条应显示 `business_calls=22`、`source_checked=true`。对照 [十类汇总](evidence/iteration4/classification.json)，Action 测试集 98 部，混淆矩阵为 `[[88,2],[3,5]]`。这一步可以离线完成。重跑请换新的输出目录，或省略 `--output` 让程序生成唯一目录。若三表位于别处，清洗时传 `--data-dir`，分类时传 `--raw-dir`，两者指向同一目录。

## 2. PCA 交接

### 接口与文件

只需在 [pca.py](../movielens_agent/iteration4/pca.py) 实现下列接口，在根目录增加自己的 `test_iteration4_pca.py`。可参考[分类工具](../movielens_agent/iteration4/classification.py)的组织方式。现有 `--task 2` 会先调用一次 `prepare`，再依次执行 2.1 和 2.2。模型只看到单个类型参数 `genre`。

```python
def prepare(data, raw_dir, shared_dir):
    # 在这里生成一次画像和全局名单，将两者写入 shared_dir。
    profiles, split = build_profiles_and_split(data, shared_dir)

    def evaluate(genre, directory):
        # 在当前类型自己的 directory 内保存模型、候选结果、核查明细。
        return evaluate_pca(genre, profiles, split, directory)

    return evaluate
```

上例中的 `build_profiles_and_split` 和 `evaluate_pca` 由降维负责人实现。参数 `data` 是已校验的 [Dataset](../movielens_agent/analysis/common.py)，`data.split["train"]` 存放截至 T1 的评分行索引，`data.movies[mid]["genres"]` 是类型列表。PCA 使用清洗表即可。直接使用迭代二的 37 维缩放画像会改变本轮要求的距离。

每次 `evaluate` 返回 Python 字典，要求可由标准 JSON 编码。将 NumPy 标量和数组转为原生数值和列表。两种模式分别独立拟合，报告与明细用稳定顺序和相对路径，耗时只写调用轨迹。公共入口将返回值保存成该类的 `report.json`。

| 键 | 内容 |
|---|---|
| `summary` | 一行汇总。必须包含 `genre` 和 `status`。成功时用 `ok`，建议其余字段为 `fit_n, val_n, test_n, dimensions, compression, test_retention, test_rmse, verdict, fallback_n, audit_n, worst_user, worst_kept`。比例用 0 到 1 的数值。 |
| `details` | 六个候选的指标、选维依据、完整核查记录和明细文件名。逐用户记录可另外落在该类目录。 |
| 样本不足 | 在 `summary` 内写 `status="insufficient"`、`genre` 和 `reason`，保留一行。运行错误正常抛出，入口记录失败。 |

### 2.1 的验收顺序

1. 从 `timestamp <= T1` 的有效评分选出至少有 20 条评分、至少一次评分 ≥ 4 的用户。多标签电影在每个类型各计一次高分。按英文类型名排序构造 18 维画像，建议分母取该用户各类型高分数之和，保存所用定义。直接用占比计算距离。
2. 用户编号升序后采用 `np.random.default_rng(42).permutation(ids)`。在 ⌊0.64N⌋ 和 ⌊0.80N⌋ 处切分并保存全局名单，然后在每份名单内筛选当前类型高分 ≥ 5 次的用户。本版数据预检有 5,299 人，全局为 3,391 / 848 / 1,060，Action 为 2,578 / 620 / 751。若人数不符先查 T1、随机数生成器和筛选顺序。
3. 在拟合集训练 PCA，以拟合用户为库，按欧氏距离检索前 10 名，距离相同按用户编号升序。逐一记录 2、4、6、8、10、12 维的累计解释方差比、验证近邻保留率和重构 RMSE。每个查询的保留率为原始与降维近邻交集大小除以 10。前两项均 ≥ 80% 时取最小维数，无候选达标则保留原始 18 维。
4. 固定后在全测试集计算保留率、RMSE 和压缩比例 `1-d/18`。保留率达到 80% 记为通过，否则记为需复核。再按测试用户编号升序取 `m=min(32,n)` 人。m 大于 1 时索引为 `i*(n-1)//(m-1)`，i 从 0 到 m−1。仅 1 人取索引 0，空集注明原因。
5. 保存每位抽查用户的编号、保留数和两份近邻名单。少于 8 人标为回退候选。最差者先按保留数、再按用户编号升序确定。把全测试集指标与抽查统计分开。

### 2.2 的验收命令

```bash
python iteration4.py --source runs/SOURCE_ID --task 2.1 --mode local
python iteration4.py --source runs/SOURCE_ID --task 2 --mode check --output runs/iteration4/pca-check
python verify_iteration4.py runs/iteration4/pca-check --source runs/SOURCE_ID
```

2.2 沿用 [GENRES](../movielens_agent/iteration4/__init__.py) 顺序，每类重新拟合，允许用户跨类出现。用 `--task 2` 在一次运行中共享划分。两条路径的十类结果应相同，专项和批量中的 Action 也应相同。给 PCA 补充等距近邻、无维数达标、抽查人数边界和相同保留数时的排序测试。公共验收会检查跨模式报告、文件和计量，算法正确性仍需靠这些专项测试。

## 3. 正式对照

先在项目根目录的本地 `.env` 配置 `DEEPSEEK_API_KEY`。两人约定相同的 `DEEPSEEK_MODEL`，默认 `deepseek-flash`。温度 0.2、关闭思考、单次输出上限 8,192。每组独立会话，业务 Prompt 来自对应模块的 `PROMPTS`，同一任务两种模式逐字相同。模型必须亲自发出直接调用或生成程序。

```bash
python iteration4.py --source runs/SOURCE_ID --task 1 --mode live --output runs/iteration4/class-live
python verify_iteration4.py runs/iteration4/class-live --source runs/SOURCE_ID
```

降维负责人将任务改成 `--task 2`，输出改为 `runs/iteration4/pca-live`。可用 `--task 1.1` 等编号独立重跑一对实验，保留原目录及原因。每个方向完整运行是四组，两人合计八组。

| 模式 | 调用方式 | 能提供的证据 |
|---|---|---|
| `local` | Python 直接调用业务工具 | 样本、模型、指标与明细 |
| `check` | 逐类直接执行，与固定的 TypeScript 示例循环对照 | 工具调用次数、报告一致性、回传字符数。模型请求为 0，Token 为空 |
| `live` | DeepSeek 直接发起工具调用，或生成 TypeScript 程序 | 逐轮 API 用量、模型回答、实际代码和调用轨迹 |

标准模式允许一次回答发起多个调用。PTC 的程序在独立 Deno 进程中执行，通过标准输入输出请求 Python 工具，进程不继承 API 密钥。每种模式对专项调用 1 次、批量调用 10 次，单类完整报告均落盘。程序回传 `summary` 数组。可参考 [Deno 权限说明](https://docs.deno.com/runtime/fundamentals/security/) 和 [DeepSeek 工具调用](https://api-docs.deepseek.com/guides/tool_calls)。

## 4. 验收与合稿

- 每次运行的 `manifest.json` 记录上游、代码摘要、参数和产物校验值。`comparison.json` 按任务记录两种模式的请求次数、业务调用次数、回传字符数、三项 Token、差异类型和节省率。
- `任务号/模式/table.csv` 和 `table.json` 是按真实业务结果生成的表。`trace.json` 保存 Prompt、工具定义、各轮响应、回传内容与用量，最后一次响应保存模型实际回答。PTC 另存 `program.ts`。各类型子目录保存完整报告和明细。
- 退出码 1 表示运行出错，优先看失败目录中的 `trace.json` 或根清单。退出码 2 表示需要核对模型汇总、用量、模型版本或跨模式差异。验收允许数值按四位小数显示，逐行核对字段与均值。分析文字需要人工复核。
- 正式用量按 API 各请求的 `prompt_tokens`、`completion_tokens`、`total_tokens` 分别求和，重发的历史也计入。节省率为 `100 × (标准总量 − PTC 总量) / 标准总量`。结果不一致或用量缺失时保留记录，节省率为空。[API 用量字段](https://api-docs.deepseek.com/api/create-chat-completion/)
- 各自交两条 Prompt、四组用量、业务结果图表、完整调用轨迹与本方向的分析。合稿时比较专项与十类批量，结合生成代码开销、回传量和请求轮数解释差异。PDF 以组号命名，组员在文内署名。

提交时带上 PCA 源码、专项测试、实验说明和汇总证据。原始数据、`.env`、`.runtime/` 和 `runs/` 留在本地。仓库中的分类结果可作为写作和复核格式的参考。
