"""Training-only representations and explicit quality measurements for graph tools.

Held-out ratings enter evaluation functions only. Metadata are the versioned
dataset snapshot already stored in the graph, including its uncertainty flags.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
from scipy import sparse
from scipy.spatial.distance import jensenshannon
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.decomposition import TruncatedSVD
from sklearn.manifold import SpectralEmbedding
from sklearn.preprocessing import normalize

from .knowledge import open_graph


def training_signals(path, state, cutoff):
    rows, cols, values, timestamps = [], [], [], []
    with open_graph(path) as db:
        sql = """SELECT source,target,rating,timestamp FROM (
          SELECT source,target,rating,timestamp,ROW_NUMBER() OVER(
            PARTITION BY source,target ORDER BY timestamp DESC,id DESC) rn
          FROM relations WHERE type='rated') WHERE rn=1"""
        for uid, mid, rating, timestamp in db.execute(sql):
            if timestamp > cutoff:
                raise ValueError('训练特征读取到截止时间之后的评分。')
            rows.append(state['user_index'][int(uid.split(':')[1])])
            cols.append(state['movie_index'][int(mid.split(':')[1])])
            values.append(rating); timestamps.append(timestamp)
    rows, cols = np.asarray(rows), np.asarray(cols)
    values, timestamps = np.asarray(values), np.asarray(timestamps)
    positive, negative = values >= 4, values <= 2
    shape = state['seen'].shape
    return {'negative': sparse.csr_matrix(((3-values[negative]).astype(np.float32), (rows[negative], cols[negative])), shape=shape),
            'positive_times': sparse.csr_matrix((timestamps[positive], (rows[positive], cols[positive])), shape=shape),
            'negative_times': sparse.csr_matrix((timestamps[negative], (rows[negative], cols[negative])), shape=shape),
            'cutoff': cutoff}


def histories(state, signals, half_life_days=0):
    positive, negative = state['weighted'].copy(), signals['negative'].copy()
    if half_life_days:
        for matrix, times in ((positive, signals['positive_times']), (negative, signals['negative_times'])):
            if not np.array_equal(matrix.indptr, times.indptr) or not np.array_equal(matrix.indices, times.indices):
                raise ValueError('训练历史时间坐标不匹配。')
            matrix.data *= np.exp2(-(signals['cutoff']-times.data)/(half_life_days*86400)).astype(np.float32)
    return positive, negative


def metadata_blocks(state):
    ids = state['movie_ids']
    genres = np.array([[g in state['movies'][int(mid)]['genres'] for g in state['genres']] for mid in ids], dtype=np.float32)
    genre_idf = np.log((1+len(ids))/(1+genres.sum(axis=0)))+1
    years = np.array([state['movies'][int(mid)].get('year') or 0 for mid in ids], dtype=float)
    known = years > 0
    lo = int(np.floor(years[known].min()/5)*5) if known.any() else 1900
    hi = int(np.ceil(years.max()/5)*5) if known.any() else 2000
    centers = np.arange(lo, hi+1, 5)
    year = np.exp(-.5*((years[:,None]-centers[None,:])/8.)**2).astype(np.float32)
    year[~known] = 0
    titles = [re.sub(r'\(\d{4}\)\s*$', '', state['movies'][int(mid)]['title']) for mid in ids]
    vectorizer = TfidfVectorizer(stop_words='english', ngram_range=(1,2), min_df=1, max_features=4000,
                                strip_accents='unicode', dtype=np.float32)
    try:
        title = vectorizer.fit_transform(titles)
    except ValueError:
        vectorizer = None; title = sparse.csr_matrix((len(ids),1), dtype=np.float32)
    return {'genre': sparse.csr_matrix(normalize(genres)),
            'genre_idf': sparse.csr_matrix(normalize(genres*genre_idf)),
            'year': sparse.csr_matrix(normalize(year)), 'title': title.tocsr(),
            'title_vectorizer': vectorizer, 'year_centers': centers.tolist(), 'genre_idf_weights': genre_idf.tolist()}


def content_model(state, signals, blocks, config):
    genre = blocks['genre_idf' if config.get('genre_idf') else 'genre']
    components = [('genre', genre, 1.)]
    for name in ('year','title'):
        weight = float(config.get(name+'_weight',0))
        if weight:
            components.append((name, blocks[name], weight))
    features = normalize(sparse.hstack([matrix*np.sqrt(weight) for _,matrix,weight in components], format='csr'), norm='l2')
    positive, negative = histories(state, signals, config.get('half_life_days',0))
    profile = normalize(positive@features, norm='l2')
    negative_weight = float(config.get('negative_weight',0))
    if negative_weight:
        profile = normalize(profile-negative_weight*normalize(negative@features,norm='l2'), norm='l2')
    support = np.log1p(state['positive_counts']).astype(np.float32)
    support /= max(float(support.max()),1.)
    return {'features': features.tocsr(), 'profiles': profile.tocsr(),
            'genre_gate': normalize(positive@blocks['genre'], norm='l2').tocsr(),
            'positive': positive, 'negative': negative, 'support_prior': support,
            'params': dict(config), 'component_names': [name for name,_,_ in components]}


def content_scores(model, blocks, user_index):
    values = np.asarray((model['profiles'][user_index]@model['features'].T).toarray()).ravel()
    gate = (np.asarray((model['genre_gate'][user_index]@blocks['genre'].T).toarray()).ravel()>1e-12) & (values>0)
    prior = float(model['params'].get('support_prior',0))
    values = values + prior*model['support_prior']
    values[~gate] = 0
    return values


def similarity_matrix(state, activity_power=0., shrinkage=10., minimum_common=2, asymmetry=.5):
    binary = state['binary']
    if activity_power:
        activity = np.maximum(np.asarray(binary.sum(axis=1)).ravel(),1)
        weighted = sparse.diags(activity.astype(float)**(-activity_power/2))@binary
    else:
        weighted = binary
    common = (weighted.T@weighted).tocsr().astype(np.float32)
    counts = np.asarray(weighted.power(2).sum(axis=0)).ravel()
    support = (binary.T@binary).tocsr()
    common.setdiag(0); common.eliminate_zeros()
    for i in range(common.shape[0]):
        start,end = common.indptr[i:i+2]; ids=common.indices[start:end]
        raw = np.asarray(support[i,ids].toarray()).ravel()
        denominator = counts[i]**asymmetry*counts[ids]**(1-asymmetry)
        common.data[start:end] = np.divide(common.data[start:end], denominator,
            out=np.zeros_like(raw,dtype=np.float32),where=denominator>0)*(raw/(raw+shrinkage))
        common.data[start:end][raw<minimum_common]=0
    common.eliminate_zeros()
    return common


def item_scores(model, user_index):
    positive, negative = model['positive'], model['negative']
    matrix=model['neighbors'];config=model['params']
    values=np.asarray((positive[user_index]@matrix).toarray()).ravel()/max(float(positive[user_index].sum()),1e-12)
    if config.get('negative_weight',0):
        values -= config['negative_weight']*np.asarray((negative[user_index]@matrix).toarray()).ravel()/max(float(negative[user_index].sum()),1e-12)
    if config.get('normalization_power',0):
        support=np.asarray((model['binary'][user_index]@matrix).toarray()).ravel()
        values=np.divide(values,support**config['normalization_power'],out=np.zeros_like(values),where=support>0)
    if config.get('popularity_penalty',0):
        values /= (model['positive_counts']+1.)**config['popularity_penalty']
    return values


def diversify_content_scores(state, scores, strength=1., pool_size=200, limit=50):
    """MMR with an equivalent nonnegative diversity bonus and recorded base scores.

    Greedy scores are nonincreasing because maximum similarity to the selected
    set can only grow. The candidate pool is drawn from positive base scores.
    """
    if strength>=1:return np.asarray(scores).copy()
    from .algorithms import ranked_indices
    pool=ranked_indices(scores,state['movie_ids'],limit=pool_size)
    result=np.zeros(len(scores),dtype=float)
    if not len(pool):return result
    relevance=np.asarray(scores[pool],dtype=float)/max(float(np.max(scores[pool])),1e-12)
    vectors=state['movie_content'][pool]
    similarity=np.asarray(vectors@vectors.T)
    maximum=np.zeros(len(pool));available=np.ones(len(pool),dtype=bool)
    for _ in range(min(limit,len(pool))):
        marginal=strength*relevance+(1-strength)*(1-maximum)
        marginal[~available]=-np.inf
        i=int(np.lexsort((state['movie_ids'][pool],-marginal))[0])
        result[pool[i]]=marginal[i];available[i]=False
        maximum=np.maximum(maximum,similarity[:,i])
    return result


def period_targets(state, data, period):
    targets={}
    for index in data.split[period]:
        if data.ratings[index]>=4:
            targets.setdefault(int(data.user_ids[index]),set()).add(int(data.movie_ids[index]))
    roster=[];excluded=Counter()
    for uid,mids in sorted(targets.items()):
        ui=state['user_index'].get(uid)
        if ui is None:
            excluded['no_training_user']+=1;continue
        if state['history_counts'][ui]<5:
            excluded['fewer_than_5_positive_training_movies']+=1;continue
        seen=set(map(int,state['seen'][ui].indices))
        relevant={state['movie_index'][mid] for mid in mids if mid in state['movie_index'] and state['movie_index'][mid] not in seen}
        if not relevant:
            excluded['no_unseen_relevant_movie_in_training_catalog']+=1;continue
        roster.append((uid,ui,relevant))
    return roster,{'users_with_positive_heldout_ratings':len(targets),'excluded_users':dict(excluded),'period':period}


def evaluate_scores(state, roster, scorer, keep_users=False):
    from .algorithms import ranked_indices,ranking_metrics
    rows=[];lists=[];ties=[];diversity=[];novelty=[]
    for uid,ui,relevant in roster:
        values=scorer(ui)
        selected=ranked_indices(values,state['movie_ids'],state['seen'][ui].indices,limit=10)
        metrics=ranking_metrics(selected,relevant)
        rows.append({'user_id':uid,**metrics,'ranked_movie_ids':[int(state['movie_ids'][i]) for i in selected],
                     'relevant_movie_ids':[int(state['movie_ids'][i]) for i in sorted(relevant)]})
        lists.append(set(map(int,selected)))
        ties.append(1-len(np.unique(np.round(values[selected],7)))/len(selected) if len(selected) else 0.)
        if len(selected)>1:
            x=state['movie_content'][selected];cosine=np.asarray(x@x.T)
            diversity.append(float((len(selected)**2-cosine.sum())/(len(selected)*(len(selected)-1))))
        novelty.extend(-np.log2((state['positive_counts'][selected]+1)/(len(state['user_ids'])+1)))
    pairs=[]
    if len(lists)>1:
        rng=np.random.default_rng(42)
        for _ in range(min(10000,len(lists)*(len(lists)-1)//2)):
            a,b=rng.choice(len(lists),2,replace=False);union=lists[a]|lists[b]
            if union:pairs.append(len(lists[a]&lists[b])/len(union))
    result={key:float(np.mean([r[key] for r in rows])) if rows else None for key in ('precision_at_10','recall_at_10','ndcg_at_10')}
    result.update({'evaluated_users':len(rows),'mean_tie_rate_at_10':float(np.mean(ties)) if ties else None,
        'catalog_coverage_at_10':len(set().union(*lists))/len(state['movie_ids']) if lists else 0.,
        'genre_intra_list_diversity':float(np.mean(diversity)) if diversity else None,
        'mean_cross_user_jaccard_at_10':float(np.mean(pairs)) if pairs else None,
        'mean_training_novelty_bits':float(np.mean(novelty)) if novelty else None,
        'candidate_policy':'all training-observed movies minus all training-rated pairs; no sampled negatives',
        'relevance':'held-out rating >=4; repeated items deduplicated; macro average; missing ratings are not known dislikes'})
    if keep_users:result['users']=rows
    return result


def community_quality(state, labels, roster, smoothing=10.):
    valid=labels>=0;k=int(labels[valid].max()+1)
    counts=np.zeros(k)
    for c in range(k):counts[c]=float(state['positive_counts'][labels==c].sum())
    prior=(counts+1)/(counts.sum()+k)
    gains=[]
    for uid,ui,relevant in roster:
        history=state['weighted'][ui];mass=np.zeros(k)
        for i,w in zip(history.indices,history.data):
            if labels[i]>=0:mass[labels[i]]+=w
        probabilities=(mass+smoothing*prior)/(mass.sum()+smoothing)
        values=[float(np.log(probabilities[labels[i]]/prior[labels[i]])) if labels[i]>=0 else 0. for i in relevant]
        gains.append(float(np.mean(values)))
    genre=np.asarray(state['movie_content']>0,dtype=float)
    distributions=[];sizes=[]
    for c in range(k):
        summed=genre[labels==c].sum(axis=0)+1e-12
        distributions.append(summed/summed.sum());sizes.append(int((labels==c).sum()))
    distances=[float(jensenshannon(distributions[a],distributions[b],base=2)) for a in range(k) for b in range(a+1,k)]
    return {'validation_community_log_lift':float(np.mean(gains)) if gains else None,
            'community_genre_js_distance_mean':float(np.mean(distances)),
            'community_genre_js_distance_min':float(np.min(distances)),
            'largest_community_fraction':max(sizes)/int(valid.sum()),'community_sizes':sizes,
            'log_lift_scope':'macro average over the fixed eligible held-out users; log user training-community affinity / training-popularity community prior, smoothing=10; unassigned target contributes zero',
            'genre_scope':'auxiliary semantic difference, no ground-truth community labels; multi-label genre counts normalized within each community'}


def topic_folds(movie_ids):
    return np.array([int(hashlib.sha256(('topic-fold-v1:'+str(int(mid))).encode()).hexdigest()[:8],16)%10 for mid in movie_ids])


def global_exposure_targets(state,data,period):
    seen=set();counts=np.zeros(len(state['movie_ids']))
    for i in data.split[period]:
        if data.ratings[i]>=4:
            uid,mid=int(data.user_ids[i]),int(data.movie_ids[i]);pair=(uid,mid)
            if mid in state['movie_index'] and pair not in seen:
                counts[state['movie_index'][mid]]+=1;seen.add(pair)
    return counts


def exposure_quality(scores, movie_ids, relevance, k=20):
    order=np.lexsort((movie_ids,-np.asarray(scores)))[:k]
    gains=np.log1p(relevance);ideal=np.sort(gains)[::-1][:k]
    discount=1/np.log2(np.arange(len(order))+2)
    denominator=float((ideal*discount[:len(ideal)]).sum())
    return {'future_positive_exposure_ndcg_at_20':float((gains[order]*discount).sum()/denominator) if denominator else None,
            'future_positive_exposure_share_at_20':float(relevance[order].sum()/relevance.sum()) if relevance.sum() else None,
            'scope':'graded relevance log1p(distinct held-out high-rating users per training-catalog movie); a future-attention proxy, not film quality or personal preference'}


def community_features(projection, genre_vectors, config):
    active=np.flatnonzero(np.diff(projection.indptr)>0)
    if len(active)<3:raise ValueError('有连接的电影不足，无法生成社区表示。')
    dimensions=min(int(config.get('dimensions',32)),len(active)-2)
    sub=projection[active][:,active]
    method=config.get('embedding','svd')
    if method=='svd':
        embedded=TruncatedSVD(n_components=dimensions,random_state=42).fit_transform(normalize(sub))
    elif method=='spectral':
        embedded=SpectralEmbedding(n_components=dimensions,affinity='precomputed',eigen_solver='arpack',
                                  eigen_tol=1e-5,random_state=42).fit_transform(sub)
    else:raise ValueError('未知社区表示。')
    embedded=normalize(embedded,norm='l2').astype(np.float32)
    genre_weight=float(config.get('genre_weight',0))
    if genre_weight:
        embedded=normalize(np.hstack([embedded*np.sqrt(1-genre_weight),
                                     genre_vectors[active]*np.sqrt(genre_weight)]),norm='l2')
    features=np.zeros((projection.shape[0],embedded.shape[1]),dtype=np.float32);features[active]=embedded
    return features


def topic_probe_quality(projection,state,alpha,seed_power=0.,period='validation',topics=None):
    from .algorithms import pagerank
    if period not in ('validation','test'):raise ValueError('主题探针仅支持validation或test。')
    folds=topic_folds(state['movie_ids'])
    probe=np.flatnonzero(np.isin(folds,[6,7] if period=='validation' else [8,9]))
    topics=topics or [g for g in ('Sci-Fi','Drama','Animation','Action','Horror','Romance') if g in state['genres']]
    rows=[]
    for topic in topics:
        flags=np.array([topic in state['movies'][int(mid)]['genres'] for mid in state['movie_ids']])
        seed=flags&(folds<6);relevant=flags[probe]
        if seed.sum()<2 or relevant.sum()<2:continue
        distribution=seed*(state['positive_counts']+1.)**seed_power
        scores,_=pagerank(projection,distribution,alpha=alpha)
        order=np.lexsort((state['movie_ids'][probe],-scores[probe]))[:20]
        hits=relevant[order].astype(float);discount=1/np.log2(np.arange(len(hits))+2)
        ideal=(1/np.log2(np.arange(min(20,int(relevant.sum())))+2)).sum()
        rows.append({'topic':topic,'seed_movies':int(seed.sum()),'probe_movies':len(probe),
                     'relevant_probe_movies':int(relevant.sum()),'precision_at_20':float(hits.sum()/20),
                     'recall_at_20':float(hits.sum()/relevant.sum()),'ndcg_at_20':float((hits*discount).sum()/ideal)})
    return {'period':period,'macro_ndcg_at_20':float(np.mean([r['ndcg_at_20'] for r in rows])) if rows else None,
            'macro_precision_at_20':float(np.mean([r['precision_at_20'] for r in rows])) if rows else None,
            'topics':rows,'scope':'topic labels of probe movies are excluded from the teleport vector; '
                    'ranking candidates are the fixed movie-hash probe fold only; graph edges use training behaviors only. '
                    'This is transductive topic-label retrieval, not a human relevance judgment.'}


def reference_partition_quality(graph,reference_features,labels):
    import networkx as nx
    from sklearn.metrics import silhouette_score
    active=np.flatnonzero(labels>=0)
    groups=[set(map(int,np.flatnonzero(labels==c))) for c in sorted(set(labels[active]))]
    isolated=[{int(i)} for i in np.flatnonzero(labels<0)]
    within=sum(graph.subgraph(group).size(weight='weight') for group in groups)
    total=graph.size(weight='weight')
    sample=np.sort(np.random.default_rng(42).choice(active,min(1200,len(active)),replace=False))
    return {'reference_modularity':float(nx.community.modularity(graph,groups+isolated,weight='weight')),
            'reference_weighted_cut_ratio':float((total-within)/total),
            'reference_silhouette':float(silhouette_score(reference_features[sample],labels[sample])),
            'reference_scope':'fixed original cosine/top12 projection and its fixed SVD32 view; same 1200-movie sample for all configurations'}


def load_recipe():
    path=Path(__file__).with_name('quality_recipe.json')
    payload=path.read_bytes();recipe=json.loads(payload)
    return recipe,hashlib.sha256(payload).hexdigest()


def make_item_model(state,signals,config):
    from .algorithms import top_neighbors
    matrix=top_neighbors(similarity_matrix(state,config.get('activity_power',0),config.get('shrinkage',10),
        config.get('minimum_common',2),config.get('asymmetry',.5)),config['neighbors'])
    matrix.data **=config.get('similarity_power',1.)
    positive,negative=histories(state,signals,config.get('half_life_days',0))
    return {'neighbors':matrix,'positive':positive,'negative':negative,'binary':state['binary'],
            'positive_counts':state['positive_counts'],'params':dict(config)}


def fit_quality_recommenders(state,data,graph_path,recipe,neighbor_options=None):
    import time
    from .algorithms import scores_for
    began=time.perf_counter();signals=training_signals(graph_path,state,data.t1);blocks=metadata_blocks(state)
    state['content_blocks']=blocks;state['content_model']=content_model(state,signals,blocks,recipe['content']['params'])
    roster,scope=period_targets(state,data,'validation')
    options=neighbor_options or [recipe['item']['params']['neighbors']]
    candidates=[]
    for n in options:
        cfg={**recipe['item']['params'],'neighbors':n};model=make_item_model(state,signals,cfg)
        metrics=evaluate_scores(state,roster,lambda ui:item_scores(model,ui))
        candidates.append((n,metrics,model))
    best=max(candidates,key=lambda row:(row[1]['ndcg_at_10'] if row[1]['ndcg_at_10'] is not None else -1,-row[0]))
    state['item_model']=best[2];state['item_neighbors']=best[2]['neighbors']
    state['quality_version']=recipe['version']
    report={'selection':'Frozen validation-selected quality recipe. Explicit neighbor-option overrides are compared on this source validation period only; test is evaluated after selection.',
            'selected_neighbors':best[0],'item_item_candidates':[{'neighbors':n,'validation':metrics} for n,metrics,_ in candidates],
            'algorithms':{},'validation_scope':scope}
    for algorithm in ('content','item_item','popularity_baseline'):
        if algorithm=='content':
            params={**recipe['content']['params'],'profile':'IDF genre content, explicit training-support calibration and genre MMR',
                    'min_positive_history':5,'score':'MMR relevance term plus nonnegative genre diversity bonus; base score contains content cosine and training support'}
            label=recipe['content']['display_name']
        elif algorithm=='item_item':
            params={**state['item_model']['params'],'score':'activity-weighted shrunk co-like cosine; time-weighted positive history aggregation with candidate-support normalization'}
            label=recipe['item']['display_name']
        else:params={'score':'number of training users with latest rating >=4'};label='训练热门基线'
        validation=evaluate_scores(state,roster,lambda ui:scores_for(state,algorithm,ui))
        # The real course recipe must replay its frozen validation result before
        # the new test labels can be evaluated. Synthetic fixtures use their own
        # labels and do not claim to replay the course experiment.
        if data.source_manifest.get('clean_data_version')==recipe['selected_for_clean_data_version'] and options==[recipe['item']['params']['neighbors']] and algorithm!='popularity_baseline':
            expected=recipe['content' if algorithm=='content' else 'item']['validation']['ndcg_at_10']
            if abs(validation['ndcg_at_10']-expected)>1e-8:raise ValueError('冻结方案的验证期指标未复现：'+algorithm)
        report['algorithms'][algorithm]={'params':params,'display_name':label,
            'validation':{**validation,**scope}}
    test_roster,test_scope=period_targets(state,data,'test')
    for algorithm in report['algorithms']:
        test=evaluate_scores(state,test_roster,lambda ui:scores_for(state,algorithm,ui))
        report['algorithms'][algorithm]['test']={**test,**test_scope}
    observations={}
    for i in data.split['validation']:
        if data.ratings[i]<4:continue
        uid,mid=int(data.user_ids[i]),int(data.movie_ids[i]);ui=state['user_index'].get(uid)
        if ui is None or mid not in state['movie_index'] or state['seen'][ui,state['movie_index'][mid]]:continue
        row={'movie_id':mid,'rating':int(data.ratings[i]),'timestamp':int(data.timestamps[i])}
        bucket=observations.setdefault(str(uid),{})
        if mid not in bucket or bucket[mid]['timestamp']<row['timestamp']:bucket[mid]=row
    report['validation_observations']={uid:list(values.values()) for uid,values in observations.items()}
    report['validation_observation_scope']='evaluation evidence only: T1 < timestamp <= T2, rating>=4, unseen training-catalog movies; never a model feature or graph edge'
    report['fit_and_evaluation_seconds']=time.perf_counter()-began
    return report


def fit_quality_communities(state,projection,k,recipe,data):
    from .algorithms import community_partition,film_projection,movie_similarities,graph_from_projection
    from sklearn.metrics import adjusted_rand_score
    reference=film_projection(movie_similarities(state['binary']),12)
    ref_features=community_features(reference,state['movie_content'],{'embedding':'svd','dimensions':32})
    reference_graph=graph_from_projection(reference)
    state['reference_projection']=reference;state['reference_community_features']=ref_features
    state['shared_community_features']=community_features(projection,state['movie_content'],{'embedding':'svd','dimensions':32})
    state['community_features']={};state['community_views']={};labels={};details={}
    validation,_=period_targets(state,data,'validation');test,_=period_targets(state,data,'test')
    for algorithm in ('kmeans','agglomerative'):
        view=recipe['community'][algorithm]['view'];features=community_features(projection,state['movie_content'],view)
        fitted,metrics,_=community_partition(projection,k,algorithm,features)
        metrics.update(community_quality(state,fitted,validation))
        metrics['test_community_log_lift']=community_quality(state,fitted,test)['validation_community_log_lift']
        metrics.update(reference_partition_quality(reference_graph,ref_features,fitted))
        labels[algorithm]=fitted;state['community_features'][algorithm]=features;state['community_views'][algorithm]=view
        params={'n_clusters':k,'view':view,'embedding_dimensions':features.shape[1],
                **({'n_init':10,'random_state':42} if algorithm=='kmeans' else {'linkage':'ward'})}
        details[algorithm]={'params':params,'metrics':metrics}
    active=(labels['kmeans']>=0)&(labels['agglomerative']>=0)
    return labels,{'algorithms':details,'between_algorithm_ari':float(adjusted_rand_score(labels['kmeans'][active],labels['agglomerative'][active])),
        'interpretation':'Same behavioral projection, independently validation-selected node views; ARI is partition agreement, not accuracy or repeated-run stability. Geometry metrics refer to each view; fixed-reference metrics are reported separately.'}


def baseline_comparison(state,data):
    from .algorithms import (movie_similarities,top_neighbors,scores_for,community_partition,pagerank,graph_from_projection)
    legacy={k:v for k,v in state.items() if k not in ('content_model','item_model','quality_version')}
    rosters={period:period_targets(state,data,period)[0] for period in ('validation','test')}
    similarity=movie_similarities(state['binary'])
    options=[]
    for n in (20,40):
        matrix=top_neighbors(similarity,n)
        metric=evaluate_scores(legacy,rosters['validation'],lambda ui:scores_for(legacy,'item_item',ui,matrix))
        options.append((n,metric,matrix))
    best=max(options,key=lambda x:(x[1]['ndcg_at_10'] if x[1]['ndcg_at_10'] is not None else -1,-x[0]))
    legacy['item_neighbors']=best[2]
    result={'recommendation':{},'community':{},'link':{},'scope':'legacy algorithms re-evaluated on this exact source, catalog, held-out roster and topic folds; no scores copied from a different task'}
    for algorithm in ('content','item_item','popularity_baseline'):
        result['recommendation'][algorithm]={period:evaluate_scores(legacy,rosters[period],lambda ui:scores_for(legacy,algorithm,ui)) for period in rosters}
    reference=state['reference_projection'];ref_features=state['reference_community_features'];ref_graph=graph_from_projection(reference)
    k=min(8,int((np.diff(reference.indptr)>0).sum())-1)
    for algorithm in ('kmeans','agglomerative'):
        labels,metrics,_=community_partition(reference,k,algorithm,ref_features)
        metrics.update(community_quality(state,labels,rosters['validation']))
        metrics['test_community_log_lift']=community_quality(state,labels,rosters['test'])['validation_community_log_lift']
        metrics.update(reference_partition_quality(ref_graph,ref_features,labels))
        result['community'][algorithm]={'n_communities':k,'metrics':metrics}
    global_scores,_=pagerank(reference,alpha=.85)
    result['link']['pagerank']={period:exposure_quality(global_scores,state['movie_ids'],global_exposure_targets(state,data,period)) for period in rosters}
    result['link']['topic_pagerank']={period:topic_probe_quality(reference,state,.85,0.,period) for period in rosters}
    return result


def choose_demo_cases(state,data):
    from .algorithms import scores_for,ranked_indices
    roster,_=period_targets(state,data,'validation')
    counts=np.bincount(data.user_ids[data.split['train']],minlength=max(data.users)+1)
    mask=np.array(['Horror' not in state['movies'][int(mid)]['genres'] for mid in state['movie_ids']])
    candidates=[]
    for uid,ui,relevant in roster:
        if counts[uid]<20:continue
        eligible={i for i in relevant if mask[i]}
        if len(eligible)<5:continue
        lists={};hits={}
        for algorithm in ('content','item_item'):
            scores=scores_for(state,algorithm,ui,candidate_mask=mask)
            ranked=ranked_indices(scores,state['movie_ids'],state['seen'][ui].indices,10,mask)
            lists[algorithm]=set(map(int,ranked));hits[algorithm]=len(lists[algorithm]&eligible)
        if min(hits.values())<2 or len(lists['content']&lists['item_item'])>6:continue
        genre_mass=np.asarray(state['weighted'][ui]@state['movie_content']).ravel()
        favorite=state['genres'][int(np.argmax(genre_mass))]
        candidates.append({'user_id':uid,'validation_hits_at_10':hits,'eligible_validation_positives':len(eligible),
                           'favorite_genre':favorite,'shared_recommendations':len(lists['content']&lists['item_item']),
                           '_lists':lists})
    if candidates:
        first=candidates[0]
        others=[r for r in candidates[1:] if r['favorite_genre']!=first['favorite_genre']]
        if not others:others=candidates[1:]
        second=min(others,key=lambda r:len(r['_lists']['item_item']&first['_lists']['item_item'])) if others else first
        selected=[{k:v for k,v in row.items() if k!='_lists'} for row in (first,second)]
    else:
        user=int(state['user_ids'][np.flatnonzero(state['history_counts']>=5)[0]])
        selected=[{'user_id':user,'validation_hits_at_10':None,'reason':'no user satisfied the declared validation-case rule'}]
    movie=260 if 260 in state['movie_index'] and state['projection'][state['movie_index'][260]].nnz else int(state['movie_ids'][np.flatnonzero(np.diff(state['projection'].indptr)>0)[0]])
    return {'cases':selected,'defaults':{'user':selected[0]['user_id'],'count':10,'exclude':'Horror','movie':movie,'topic':'Sci-Fi' if 'Sci-Fi' in state['genres'] else state['genres'][0],'alpha':None},
            'selection_scope':'validation-only demonstration cases: >=20 training events, >=5 eligible validation positives, >=2 observed Top10 hits per method, overlap<=6; first qualifying UserID, then a different preference/low-overlap example. These selected cases are not an unbiased performance sample.'}
