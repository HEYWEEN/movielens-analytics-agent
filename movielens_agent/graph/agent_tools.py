"""The six graph algorithms have independent tool contracts and comparison tools."""
from .service import PUBLIC_FILES


def tool(name, description, properties=None, required=None):
    return {'type': 'function', 'function': {'name': name, 'description': description,
        'parameters': {'type': 'object', 'properties': properties or {}, 'required': required or []}}}

GRAPH_ID = {'graph_task_id': {'type': 'string', 'description': '当前清洗和迭代二来源的图谱任务 ID；省略则使用匹配来源的最近图谱。'}}
RECOMMEND_PARAMS = {**GRAPH_ID, 'user_id': {'type': 'integer'}, 'limit': {'type': 'integer'},
    'exclude_genres': {'type': 'array', 'items': {'type': 'string'}},
    'exclude_movie_ids': {'type': 'array', 'items': {'type': 'integer'}}}
COMMUNITY_PARAMS = {**GRAPH_ID, 'movie_id': {'type': 'integer'}, 'community_id': {'type': 'integer'},
    'movie_ids': {'type': 'array', 'items': {'type': 'integer'}}, 'genre': {'type': 'string'}, 'n_communities': {'type': 'integer'},
    'include_all_communities': {'type': 'boolean', 'description': '展示全部社区规模，同时突出目标电影并把它纳入对应子图。'}}
COMMUNITY_PARAMS['shared_representation']={'type':'boolean','description':'true表示在同一SVD32表示上控制变量对照；默认false使用各自经验证期选定的表示，仍来自同一图投影。'}
LINK_PARAMS = {**GRAPH_ID, 'topic': {'type': 'string'}, 'user_id': {'type': 'integer'},
    'movie_id': {'type': 'integer'}, 'limit': {'type': 'integer'}, 'alpha': {'type': 'number'}}

GRAPH_AGENT_TOOLS = [
    tool('build_knowledge_graph', '在已验证的迭代二和迭代一来源上构建知识图谱并运行六个图算法。省略群数采用当前选定方案，只有用户指定时才传群数。耗时任务；成功返回任务ID不代表已完成。',
         {'analysis_task_id': {'type': 'string'}, 'n_communities': {'type': 'integer'}}),
    tool('get_graph_status', '查询当前图谱实际构建阶段、失败原因和版本。', GRAPH_ID),
    tool('inspect_knowledge_graph', '读取已验证图谱的实体/关系、覆盖、训练截止、来源和真实可视化样例；entity_id如user:635或movie:1查询节点详情，relation_id查询一条实际关系及来源，两者只能指定一个。',
         {**GRAPH_ID, 'entity_id': {'type': 'string'}, 'relation_id': {'type':'string'}, 'limit': {'type': 'integer'}}),
    tool('read_graph_result', '读取当前会话已登记查询的真实结果与证据，用于讲解或追问第N部电影。不得凭历史文字猜测；不重新计算。query_id可从上下文选择，未给出时使用当前会话最近匹配任务的查询。',
         {**GRAPH_ID, 'query_id': {'type': 'string'}, 'task': {'type': 'string', 'enum': ['recommendation','community','link_analysis']},
          'algorithm': {'type': 'string'}, 'rank': {'type': 'integer'}, 'movie_id': {'type': 'integer'}}),
    tool('recommend_movies', '从同一训练期图谱调用内容推荐和Item-Item两种算法对照，返回排序、分数、评价及每条真实关系路径。未指定推荐算法时用此工具。', RECOMMEND_PARAMS, ['user_id']),
    tool('recommend_content', '独立调用当前内容主导混合推荐：IDF类型偏好、明确的训练支持度校准与MMR多样性重排；历史图谱仍返回原内容方法。使用display_name和实际参数说明，不冒充纯内容余弦。', RECOMMEND_PARAMS, ['user_id']),
    tool('recommend_item_item', '独立调用Item-Item协同过滤。', RECOMMEND_PARAMS, ['user_id']),
    tool('discover_movie_communities', '在同一电影关系投影对照KMeans和凝聚层次社区发现；支持目标电影、社区、类型或MovieID子图范围。未指定算法时用此工具。', COMMUNITY_PARAMS),
    tool('community_kmeans', '独立调用电影图节点表示KMeans社区发现，返回实际选定的表示参数；和迭代二用户画像聚类不同。', COMMUNITY_PARAMS),
    tool('community_agglomerative', '独立调用电影图节点相似度Ward凝聚层次社区发现。', COMMUNITY_PARAMS),
    tool('analyze_movie_links', '对照全局PageRank与主题PageRank。可指定主题、用户历史种子或电影种子之一。省略alpha使用各自已登记的选定参数；显式alpha才是统一参数对照。无主题使用当前图谱默认主题。网络重要性不是质量或喜好。', LINK_PARAMS),
    tool('link_pagerank', '独立调用全局PageRank，均匀跳转，不把用户或主题条件说成已个性化全局分数。', LINK_PARAMS),
    tool('link_topic_pagerank', '独立调用主题PageRank，按指定主题或用户/电影种子跳转。', LINK_PARAMS),
]
GRAPH_TOOL_NAMES = {item['function']['name'] for item in GRAPH_AGENT_TOOLS}
QUERY_MAP = {'inspect_knowledge_graph': ('knowledge_graph', None),
    'recommend_movies': ('recommendation', None), 'recommend_content': ('recommendation', 'content'),
    'recommend_item_item': ('recommendation', 'item_item'),
    'discover_movie_communities': ('community', None), 'community_kmeans': ('community', 'kmeans'),
    'community_agglomerative': ('community', 'agglomerative'),
    'analyze_movie_links': ('link_analysis', None), 'link_pagerank': ('link_analysis', 'pagerank'),
    'link_topic_pagerank': ('link_analysis', 'topic_pagerank')}


def dispatch(service, name, arguments, source_task_id, analysis_task_id, graph_task_id):
    arguments = dict(arguments)
    selected_graph = arguments.pop('graph_task_id', None) or graph_task_id
    if name == 'read_graph_result':
        arguments.pop('task', None)
        return service.read_result(selected_graph, arguments.pop('query_id', ''),
                                   source_task_id, analysis_task_id, **arguments)
    if name == 'get_graph_status':
        target = selected_graph or service.latest(source_task_id, analysis_task_id)
        task = service.status(target)
        if task and ((source_task_id and task['source_task_id'] != source_task_id) or
                     (analysis_task_id and task['analysis_task_id'] != analysis_task_id)):
            return {'status': 'unavailable', 'reason': '图任务与当前前置来源不一致。'}
        return task or {'status': 'unavailable', 'reason': '当前来源没有知识图谱任务。'}
    if name == 'build_knowledge_graph':
        chosen = arguments.pop('analysis_task_id', None) or analysis_task_id
        if analysis_task_id and chosen != analysis_task_id:
            return {'status': 'unavailable', 'error': 'configuration_conflict', 'reason': '问题指定的迭代二任务与页面来源不一致。'}
        return service.start(chosen, arguments, source_task_id)
    family, algorithm = QUERY_MAP[name]
    if algorithm:
        arguments['algorithm'] = algorithm
    return service.query(family, selected_graph, source_task_id, analysis_task_id, **arguments)
