# 迭代三实验与复现

2026-12-01 已完成当前机器上的实现及已列主流程测试。数据均由本地课程输入和前两轮产物生成，演示视频中的成绩不作为本项目成绩。逐项结论见 [要求清单](iteration3-requirements.md)，精简执行证据见 [验收摘要](evidence/iteration3/validation-summary.json)。该摘要记录当时已列用例的通过情况，不覆盖后续发现的组合问法缺陷。

当前代码检查点尚有组合回答完整性缺陷：同时返回推荐和社区结果时，社区事实摘要可能省略推荐部分；原始结构化卡片仍保留。问题已通过本地函数复现，尚未修复，也未完成组合场景的真实模型和浏览器回归。现有71项后端、9项前端及其他通过记录不能据此解释为所有自然语言组合均正确。

## 实现

知识图谱保存为 SQLite 关系库，实体和关系均有图谱版本、训练截止和来源外键。来源目录记录输入文件哈希，区分原始数据记录与算法派生结果。用户、电影、类型之外，继承迭代二的用户群体；画像和完整坐标按来源保存。分类模型的版本、参数和文件由迭代二清单递归核验。数据库只读查询，任务发布采用临时目录校验后原子移动。

六个独立工具为内容推荐、Item-Item、电影图节点相似度 KMeans、Ward 凝聚层次、PageRank 和主题 PageRank。比较工具调用同一图谱版本。电影社区使用同一有记录的电影投影；图谱中的孤立电影保留，但不强行分配社区，返回明确状态。每次查询可登记为不可覆盖的 JSON 结果，并带请求参数、结果版本及摘要。

内容推荐使用训练期最近高分行为形成类型向量；Item-Item 使用训练期共同高分用户余弦及支持度收缩。排除所有训练期已评分项，支持排除电影和类型。每个推荐都附有实际关系 ID 和节点路径。推荐分数不是评分概率。

社区使用行归一化电影投影的最多32维 SVD 相似度表示。KMeans 和 Ward 使用相同表示、范围和社区数；报告原投影模块度、割边比例、嵌入空间轮廓和资源。子图范围和参数变化生成不同查询版本，不能把跨算法编号相同当成划分一致。

全局 PageRank 均匀跳转；主题 PageRank 支持类型、用户训练历史或电影种子之一。孤立节点质量和跳转向量分别处理，给出实际残差、收敛和内存量。网络分数不代表电影质量或用户喜好。

## 工具逻辑、输入输出与参数

六个算法都有独立 Agent 工具；不指定算法时相应对照工具调用两种算法。工具先验证当前来源和图谱，然后才计算结果。

| 独立工具 | 输入与计算 | 输出、参数与解释 |
|---|---|---|
| recommend_content | UserID、数量、排除电影/类型；每部电影类型向量归一化，按训练期最后一次高分的 rating−3 加权得到用户向量，再求余弦 | 排除所有训练期已评分项；分数、实际类型路径、评价与资源；至少5部高分历史，类型相同容易同分 |
| recommend_item_item | 相同请求；训练共同高分用户余弦乘 support/(support+10)，最低共同用户数2；按用户历史加权聚合 | 近邻候选20/40由验证 NDCG@10 选择，本次40；输出共同用户路径、支持度与相似度，分数不是评分概率 |
| community_kmeans | 电影/社区/类型/电影集范围、社区数；同一训练电影投影按行归一化、SVD最多32维并归一化后聚类 | 默认8群、random_state=42；归属、规模、类型分布、加权度代表影片、真实子图与指标；孤立节点不分配 |
| community_agglomerative | 与 KMeans 相同范围及表示，使用 Ward 的类内平方误差增量合并 | 默认8群；编号只在本算法内有效；指标在同一原图投影计算，嵌入轮廓注明空间和抽样数 |
| link_pagerank | 电影投影加权转移，均匀跳转；可查询目标电影名次 | 默认 alpha=0.85，容差1e−10，最多500次；输出稳态排序、分数总和/残差/迭代/耗时/矩阵字节数；请求主题不改变全局跳转 |
| link_topic_pagerank | 同一投影，按所选类型、用户高分历史或电影种子设置个性化跳转，三者互斥 | 同样默认参数；输出主题/关联排序及实际种子；分数表示指定跳转下的重要性，不能转述为电影质量或喜好 |

电影投影为每部电影保留共同高分相似度最高的12个邻居后取双向最大值，所有任务记录此构造和投影版本。PageRank 迭代计算 alpha×图转移贡献加上跳转贡献；悬空质量按相同跳转向量分配，直到相邻迭代 L1 差满足容差。实现以 NetworkX 独立结果交叉核验。

推荐报告 Precision/Recall/NDCG@10，群落报告原图加权模块度与割边比例、嵌入空间抽样轮廓、规模和孤立点。跨算法 ARI 按本次实际社区数重算，属于经随机一致性校正的分区指标，不是配对重合比例或重复运行稳定性。社区回答由这些实际工具事实生成，避免模型混用默认配置和当前配置。

资源统计给出可复核的范围：推荐记录查询评分/过滤/证据计算时间及对应数组字节数，共享拟合与评价时间包含两种算法、热门基线和选参；社区记录拟合时间，链接分析记录迭代时间和稀疏投影存储量。它们不包含全部服务启动时间，也不是进程峰值内存。

## 复现命令

在项目根目录运行：

~~~bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-analysis.txt
./start.sh --hadoop
~~~

启动脚本优先使用项目虚拟环境。若需要自然语言模型对话，在本机环境变量或未跟踪的 .env 中配置 DEEPSEEK_API_KEY。没有 Key 时仍可构建图谱和使用页面算法表单；模型对话返回明确不可用。密钥不随代码或证据提交。

纯命令行按实际任务 ID 运行：

~~~bash
.venv/bin/python graph_pipeline.py \
  --analysis runs/iteration2/<analysis_task_id> \
  --output runs/iteration3/<new_12_hex_id> --n-communities 8
.venv/bin/python verify_iteration3.py runs/iteration3/<new_12_hex_id>
.venv/bin/python -m unittest discover -p 'test_*.py' -v
node --test tests/frontend-history.test.cjs
~~~

核心 API：

- POST /api/graph/tasks：analysis_task_id、source_task_id 和可选 graph_config。
- GET /api/graph/tasks/<id> / report / artifacts：实际状态、报告和公开文件。
- POST /api/graph/tasks/<id>/query：task 为 knowledge_graph、recommendation、community 或 link_analysis，附对应参数。
- GET /api/graph/tasks/<id>/node?entity_id=movie:1：节点、原始及派生来源、邻接关系。
- GET /api/graph/tasks/<id>/queries/<query_id>：已登记且摘要通过验证的完整结果。
- 前端通过原有 /api/agent/stream 使用真实模型选择图谱和六算法工具。

## 当前全量结果与口径

最新三轮联合运行来源为清洗 f097d827b317 → 分析 113811663261 → 图谱 b52bc29df799。清洗数据版本 8891cc6d797569c0；图谱版本 4ba53e04a21a1dd35b1a，投影版本 8133b664570b171f1413。T1=2000-12-02T14:52:18Z，T2=2000-12-29T23:43:34Z；三轮独立验证器均通过。

该课程全量图谱包含 5,400 位训练用户、3,662 部训练电影、18 类类型、10 个迭代二用户群体；800,168 条训练评分、6,142 条类型关系和10,602条用户群体派生关系。100,021 条验证评分与100,020条测试评分未作为图关系输入。

电影投影 3,662 个节点、36,080 条无向边；367 个孤立电影未分配社区。社区数为8。静态属性没有历史生效时间，只把训练期出现实体的提供快照作为观察记录；183个用户、96部电影在图中保留同频冲突未核验标记。

推荐测试评价955位可评价用户；另195位无训练用户、37位正向历史不足、1位没有训练目录内未见相关项，均从该口径排除。候选为整个训练电影目录，排除训练期已评分项，没有抽样负例。Item-Item 近邻数只由验证 NDCG@10 选择。

| 方法 | 测试 Precision@10 | 测试 Recall@10 | 测试 NDCG@10 |
|---|---:|---:|---:|
| 内容推荐 | 0.0206 | 0.0052 | 0.0212 |
| Item-Item | 0.1987 | 0.0582 | 0.2185 |
| 训练热门基线 | 0.1803 | 0.0533 | 0.1957 |

这些是单次离线时间切分下的结果。内容类型特征较粗，当前效果弱于热门基线；不据此宣称两种算法都改善了推荐。没有在线、显著性、概率校准或独立用户研究结论。

## 验证记录

- backend-tests.log：71项 Python 回归通过，含未来记录隔离、前置/图谱/查询篡改、未完成/跨来源阻断、六算法、HTTP 与解释修复；没有跳过项。
- frontend-tests.log：9项 Node 回归通过，含历史卡片、来源自动切换、旧绑定解除与清洗明细保留。
- three-iterations/summary.json：真实 Chrome + DeepSeek 由新清洗依次创建新分析和新图谱；5项检查通过，无手填任务 ID；包括构建中阻断、实体定位、SVG 下载及同图谱双算法推荐。
- three-iterations/verify-iteration1/2/3.json：对最新三轮产物分别独立核验；图谱验证逐条回查18条推荐路径，并把两种 PageRank 与 NetworkX 对照。
- live-agent/summary.json：14组真实 DeepSeek 工具调用/状态/结构化结果检查通过，涵盖六算法独立调用、双算法对照与异常用户。原始模型解释中发现的社区参数混用保留为失败分析证据，不能把该14组称作全文语义正确。
- current-configuration-ari.json：修复后实际4社区查询的 ARI=0.4164171943，最终答复使用本次事实并说明指标定义；不再引用默认8社区的0.553384。已知解释检查及社区事实摘要不构成其他回复的通用正确性保证。
- browser/summary.json：8项真实 Chrome 图谱节点、推荐、社区子图、链接结果、下载、刷新和来源解绑通过。
- final-http.json：29项实际 HTTP 检查通过，含未配置模型、无 Key 图谱构建和六算法、三任务缺图/跨来源、未知目标、历史不足、候选不足、孤立电影、参数错误与文件下载边界。
- no-key-browser/summary.json：4项真实 Chrome 检查通过，模型未配置提示、双算法排除条件、分数不折行及实体图谱查询均已核对。

上列原始证据位于 runs/iteration3-evidence/，大文件不进入 Git；摘要和最新三轮独立校验结果保存于 docs/evidence/iteration3/。测试证据是自动化运行和代理操作的浏览器记录，不等于教师验收、独立用户研究或线上效果。

## 算法资料

实现类型取自实验说明和演示示例。Slides2026 阅读材料包括《Community detection in graphs》的划分/层次/模块度章节、《PAGERANK BEYOND THE WEB》的跳转分布定义，以及 KGAT 论文中用户行为与电影关系的共同图组织方式。没有把本项目称为 KGAT。

官方实现资料：
- [NetworkX PageRank](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.link_analysis.pagerank_alg.pagerank.html)
- [scikit-learn KMeans](https://scikit-learn.org/stable/modules/generated/sklearn.cluster.KMeans.html)
- [scikit-learn AgglomerativeClustering](https://scikit-learn.org/stable/modules/generated/sklearn.cluster.AgglomerativeClustering.html)

本地缺少相关授课 PPT，不能据课前阅读冒充完成了授课 PPT 逐页核对。六种算法属于书面实验说明明确列举的类型；视频链接分析演示 PageRank + 随机游走，本实现选择 PageRank + 主题 PageRank，其他两类组合贴近视频。课程验收仍以教师实际要求为准。
