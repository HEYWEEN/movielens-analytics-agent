"""Build iteration three from a verified iteration-two publication."""
import argparse
import json
from pathlib import Path
from movielens_agent.graph.pipeline import run_graph

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--analysis',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--n-communities',type=int)
    parser.add_argument('--projection-neighbors',type=int)
    parser.add_argument('--quality-recipe',choices=('quality-v1','legacy'),default='quality-v1')
    args=parser.parse_args()
    config={'quality_recipe':args.quality_recipe}
    if args.n_communities is not None:config['n_communities']=args.n_communities
    if args.projection_neighbors is not None:config['projection_neighbors']=args.projection_neighbors
    report=run_graph(args.analysis,args.output,config,
                     on_progress=lambda stage,message:print(f'[{stage}] {message}',flush=True))
    print(json.dumps({'status':report['status'],'graph_version':report['graph_version'],
                     'projection_version':report['projection_version'],'validation':report['validation']},ensure_ascii=False,indent=2))
