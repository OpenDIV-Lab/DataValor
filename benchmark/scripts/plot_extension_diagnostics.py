#!/usr/bin/env python3
"""Plot completion beside licensing utility on declared matched supports."""
import csv
import hashlib
import json
from pathlib import Path
import argparse
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--study',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
rows=list(csv.DictReader((args.study/'quality_cost.csv').open()))
methods=list(dict.fromkeys(r['method_id'] for r in rows));caps=[16,64,256]
counts=np.array([[int(next(r['completed_cases'] for r in rows if r['method_id']==m and int(r['query_cap'])==c)) for c in caps] for m in methods])
license_rows=list(map(json.loads,(args.study/'licensing/outcomes.jsonl').open()))
lookup={(r['case_id'],r['method_id']):r for r in license_rows}
pair_methods=['single_use','rights_aware_greedy']
cases=sorted({r['case_id'] for r in license_rows if not r['exclusive'] and r['oracle_utility']>1e-12})
assert all(lookup[(c,m)]['valid'] for c in cases for m in pair_methods)
means=[np.mean([lookup[(c,m)]['utility_ratio'] for c in cases]) for m in pair_methods]
fig,axes=plt.subplots(1,2,figsize=(10,5.3),gridspec_kw={'width_ratios':[1.6,1]},layout='constrained')
axes[0].imshow(counts,vmin=0,vmax=56,cmap='Blues',aspect='auto')
axes[0].set(xticks=range(3),xticklabels=caps,yticks=range(len(methods)),yticklabels=[m.replace('_',' ') for m in methods],xlabel='Method utility-read cap',title='Completed cases / 56 (all required seeds)')
for i in range(len(methods)):
    for j in range(3):axes[0].text(j,i,str(counts[i,j]),ha='center',va='center',color='white' if counts[i,j]>30 else 'black',fontsize=8)
axes[0].tick_params(axis='y',labelsize=8)
axes[1].bar([0,1],means,color=['#999999','#2879ad'],width=.65)
axes[1].set(xticks=[0,1],xticklabels=['Single use','Reuse allowed'],ylim=(0,1.05),ylabel='Incremental utility / feasible oracle gain',title=f'Same {len(cases)} nonexclusive\npositive-gain cases')
for i,value in enumerate(means):axes[1].text(i,value+.02,f'{value:.3f}',ha='center')
axes[1].text(.5,.15,'Both controls satisfy\nall tested constraints',ha='center',transform=axes[1].transAxes,fontsize=10)
path=args.output/'figure_extension_diagnostics.pdf';fig.savefig(path);plt.close(fig)
manifest={'figure_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
          'input_sha256':{n:hashlib.sha256((args.study/n).read_bytes()).hexdigest() for n in ['quality_cost.csv','licensing/outcomes.jsonl']},
          'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'paired_nonexclusive_positive_gain_cases':len(cases)}
(args.output/'figure_manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
