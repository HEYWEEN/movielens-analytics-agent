# 迭代三实施与验收清单

本轮以同级《迭代三_推荐图挖掘链接分析与知识图谱Agent.md》和 97.22 秒演示视频为依据；视频中的数字是示例，不用作本项目结果。每项完成必须有当前代码和执行证据，不以本清单的计划代替验收。

## 顺序与状态

2026-12-01 已按“先修复前两轮，再实现第三轮，最后联合验证”的顺序完成本地实现及已列主流程测试。提交前复核发现的组合回答遗漏尚待修复，当前状态不能视为全部要求已无遗漏验收通过。

1. 已修复新清洗来源衔接、旧分析/图谱解绑、清洗明细入口及已复现的解释错误；真实浏览器三轮连续运行通过。
2. 已实现前置清单递归核验、训练期图谱及其投影；图谱成功校验是三个任务的共同前置条件。
3. 六个独立算法、对照调用、评价、实际证据与前端均已接入。
4. 自动回归、全量独立校验、真实 DeepSeek、真实 Chrome、无 Key 及故障路径已执行。精简证据索引见 [验收摘要](evidence/iteration3/validation-summary.json)，原始证据在本地 runs/iteration3-evidence/。

当前检查点保留一项已知缺陷：同一次回答包含推荐和电影社区结果时，社区事实摘要的替换逻辑可能漏掉推荐部分，结构化结果卡片仍保留。该缺陷已在本地说明函数复现；修复及组合场景的模型、浏览器回归尚未完成。授课 PPT 的最终对应核查也仍受本地资料缺失限制。

## 功能与证据要求

下表 graph/ 模块位于 movielens_agent/graph/，registry.py 指 movielens_agent/tools/registry.py；测试文件位于项目根目录。未写前缀的执行证据均位于 runs/iteration3-evidence/。通过表示当前机器、记录配置与测试范围下有执行证据。

| 编号 | 要求 | 实现与已通过的证据 |
|---|---|---|
| G01 | 前两轮输入、报告、模型、参数、版本和 T1/T2 | graph/knowledge.py 的 verified_inputs；test_graph_pipeline.py 上游篡改测试；three-iterations/verify-iteration1/2/3.json 三轮独立校验 |
| G02 | 训练期图谱；原始观察与派生结果分开 | knowledge.py 的来源表、实体/关系外键；未来记录变更测试；verify_iteration3.py 独立 SQL 时间检查 |
| G03 | 三类基本实体、评分/类型关系、覆盖/异常/校验 | 全量 5400 用户、3662 电影、18 类型、800168 评分；verify-iteration3.json；节点 API 的未核验与派生来源 |
| G04 | 缺失、未完成或失配时三个任务拒绝运行 | test_graph_service.py pending / cross-source / tamper；final-http.json 三任务缺图与跨来源；three-iterations/summary.json 构建中阻断 |
| R01 | 双算法默认对照、独立工具、数量/排除、异常 | registry.py 的两个工具；live-agent/03–05；final-http.json 未知/历史不足/候选不足；no-key-browser/summary.json |
| R02 | 每条推荐有图谱证据 | queries.py 发布前拒绝无路径推荐；test_graph_pipeline.py 逐条关系校验；独立验证器回查18条路径 |
| C01 | 同投影双算法、目标/范围/参数、社区/子图/指标 | live-agent/06–08、14；pipeline 范围与参数版本测试；browser/summary.json 实际子图和节点；current-configuration-ari.json 当前4社区指标复测 |
| L01 | 双算法、电影/用户/主题/数量/参数、资源与边界 | live-agent/09–11；test_graph_algorithms.py 的独立 PageRank 与悬空点测试；verify_iteration3.py 对照 NetworkX；final-http.json 孤立目标与参数检查 |
| U01 | 自然语言、实际进度、失败/证据/追问，无 Key 可用 | live-agent/summary.json 14组真实模型；three-iterations/summary.json；final-http.json 实际无 Key 构建、六算法与缺钥提示 |
| U02 | 图谱/节点来源、对照、子图、JSON 和图形下载 | browser/summary.json 8项；three-iterations/summary.json 实体定位与真实 SVG 下载；no-key-browser/summary.json 4项及分数排版 |
| U03 | 保留结果、刷新恢复、三轮来源自动衔接 | frontend-tests.log 9项；browser/summary.json 历史/刷新/解绑；three-iterations/summary.json 5项无手填 ID 联合流程 |
| E01 | 验证选参、测试仅最终评价、明确候选与排除 | algorithms.py 的 fit_recommenders / evaluate_recommender；未来记录隔离测试；全量报告的验证选参记录、955位测试用户口径及热门基线 |

## 视频参照

- 0–25 秒：图谱构建/状态、实体与关系数量、覆盖、来源、解释范围；用户/电影/类型不同颜色；点击节点查看属性和来源。
- 25–60 秒：推荐输入 UserID、数量和排除类型，双算法调用、排序/分数/指标，推荐与用户历史和类型的关系。
- 60–85 秒：社区数、两个算法、社区摘要、代表影片、子图、指标与资源。
- 85–97 秒：说明输入输出、数据范围、实际配置、参数及效果；链接分析展示节点重要性排序。

视频示例使用内容推荐 + Item-Item、节点相似度 KMeans + 凝聚层次，链接分析示例为 PageRank + 随机游走。本实现的链接组合选择书面说明明确列出的 PageRank + Topic-Sensitive PageRank；三个任务均选用书面说明允许的类型，不复制演示成绩。

视频还强调应能说明每个工具的输入输出、数据范围、计算逻辑、参数作用和指标含义。对应说明与实际参数见 [实验记录](iteration3-experiment.md)。视频以间隔帧、关键全分辨率画面及本地逐秒字幕 OCR 交叉阅读；OCR 用于定位内容，算法名称等结论回看画面确认。

## 数据与评价约定

- 评分关系只取 timestamp <= T1。验证期 (T1,T2] 和测试期 >T2 只进入评价函数，不能生成图关系、偏好向量、相似度或社区。
- 静态电影/用户文件没有逐属性生效时间。只纳入训练期出现的实体，保留数据集快照假设和未核验标记；不能宣称已证明属性历史时点正确。视频也明确说明该限制。
- 使用版本化关系库与投影；三个任务只读取关系库或其有记录的投影。图谱和任务结果必须返回版本、配置、来源与指标。
- 推荐评价采用训练期候选电影、排除所有训练期已评分项；高分 >=4 为离线相关性。报告 Precision/Recall/NDCG@10、可评价人数、排除原因、基线和限制，不冒充线上效果。
- 图社区分别报告投影上的加权模块度、割边、规模、孤立节点与嵌入空间抽样轮廓，不把跨算法编号相等当一致性，不从一次划分推断稳定性。
- 链接分数说明随机游走稳态含义，报告归一化、收敛残差、主题/种子、运行耗时和投影存储量，不把重要性称为电影质量。

## 课程材料与算法依据

Slides2026 当前有课前阅读，尚无 Graph Mining/链接分析/推荐系统授课 PPT。本轮选型采用实验说明允许的示例类别，并查阅：

- `Class13 Link Prediction/Community detection in graphs.pdf`：4.2 层次、4.3 划分、4.4 谱方法，社区评价与模块度。
- `Class13 Link Prediction/PAGERANK BEYOND THE WEB.pdf`：2 节 PageRank、个性化/主题 teleportation。
- `Class14 Recommender Systems/KGAT Knowledge Graph Attention Network for recommendation.pdf`：2 节用户行为三元组与电影知识关系构成共同图谱。仅借鉴数据组织，不宣称实现 KGAT。
- NetworkX PageRank、scikit-learn KMeans / AgglomerativeClustering 官方实现文档。

授课 PPT 范围不能据阅读材料冒充已核对；将此项保留为课程资料限制，不虚构教师批准。
