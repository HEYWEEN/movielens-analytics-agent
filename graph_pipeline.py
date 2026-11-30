"""Build iteration three from a verified iteration-two publication."""
import argparse
import json
from pathlib import Path
from movielens_agent.graph.pipeline import run_graph

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--analysis',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--n-communities',type=int,default=8)
    parser.add_argument('--projection-neighbors',type=int,default=12)
    args=parser.parse_args()
    report=run_graph(args.analysis,args.output,{'n_communities':args.n_communities,'projection_neighbors':args.projection_neighbors},
                     on_progress=lambda stage,message:print(f'[{stage}] {message}',flush=True))
    print(json.dumps({'status':report['status'],'graph_version':report['graph_version'],
                     'projection_version':report['projection_version'],'validation':report['validation']},ensure_ascii=False,indent=2))
