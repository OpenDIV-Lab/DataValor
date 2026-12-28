#!/usr/bin/env python3
"""Render the declared decision-impact and assignment-sensitivity results."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    source=args.results/'summary.json'
    data=json.loads(source.read_text())
    platforms=sorted({r['platform'] for r in data['platform_transfers']})
    short={'AWS Data Exchange':'AWS','Beijing International Data Exchange':'Beijing',
           'Zhejiang Big Data Exchange':'Zhejiang','Datarade':'Datarade','Snowflake':'Snowflake'}
    fig,axes=plt.subplots(1,2,figsize=(7.1,2.55),layout='constrained')
    plt.rcParams.update({'font.size':8})
    for offset,policy,color,label in [(-.18,'performance_only','#D55E00','Utility only'),
                                     (.18,'constraint_qualified','#0072B2','Constraints on training')]:
        rows=[next(r for r in data['platform_transfers'] if r['platform']==p and r['policy']==policy)
              for p in platforms]
        rates=[100*r.get('ineligible_cases',0)/r['target_cases'] for r in rows]
        bars=axes[0].bar(np.arange(len(rows))+offset,rates,.34,color=color,label=label)
        for bar,row in zip(bars,rows,strict=True):
            axes[0].text(bar.get_x()+bar.get_width()/2,
                         bar.get_height()+(.6 if offset < 0 else 1.9),
                         f"{row.get('ineligible_cases',0)}/{row['target_cases']}",
                         ha='center',fontsize=6.8)
    axes[0].set_xticks(np.arange(len(platforms)),[short[p] for p in platforms],rotation=25)
    axes[0].set_ylabel('Target cases failing constraints (%)',fontsize=8)
    axes[0].set_ylim(0,25)
    axes[0].set_title('Selection on other platforms',fontsize=9)
    axes[0].legend(fontsize=7,frameon=False,loc='upper left')
    for key,label,color in [('optimistic_regret','Best tied choice','#009E73'),
                            ('pessimistic_regret','Worst tied choice','#CC79A7')]:
        values=sorted(100*r[key] for r in data['assignment_transfers'] if r[key] is not None)
        axes[1].plot(np.linspace(0,100,len(values)),values,label=label,color=color,lw=1.6)
    axes[1].axhline(1,color='#555555',linestyle='--',lw=.8,label='0.01 ratio tolerance')
    axes[1].set_xlabel('Matched assignment transfers (%)',fontsize=8)
    axes[1].set_ylabel('Qualified utility-ratio regret (pp)',fontsize=8)
    axes[1].set_title('Reassigning the same listed-price shape',fontsize=9)
    axes[1].legend(fontsize=7,frameon=False,loc='upper left')
    for ax in axes:
        ax.spines[['top','right']].set_visible(False)
        ax.tick_params(labelsize=7)
    args.output.mkdir(parents=True,exist_ok=True)
    outputs=[]
    for extension in ['pdf','png']:
        target=args.output/f'figure_market_decisions.{extension}'
        fig.savefig(target,dpi=220,metadata={'CreationDate':None} if extension=='pdf' else {})
        outputs.append(target)
    binding={'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
             'outputs':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in outputs}}
    (args.output/'figure_manifest.json').write_text(json.dumps(binding,sort_keys=True,indent=2)+'\n')


if __name__=='__main__': main()
