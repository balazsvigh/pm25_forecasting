"""Export held-out TCN versus persistence figures from already aligned scores."""
import os
os.environ.setdefault('MPLCONFIGDIR','/tmp/pm25-matplotlib')
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def plot_heldout(root):
    out=root/'heldout_plots';out.mkdir(exist_ok=False)
    scores=pd.read_csv(root/'tcn_vs_persistence.csv');paired=pd.read_csv(root/'paired_model_comparisons.csv')
    overall=scores.query("rise_bin=='all' and spatial_group=='all'").pivot(index='case',columns='model',values='hourly_mae')
    cases=overall.index.tolist();x=np.arange(len(cases))
    fig,ax=plt.subplots(figsize=(10,5))
    ax.bar(x-.18,overall.tcn,.36,label='TCN',color='#2878b5');ax.bar(x+.18,overall.persistence,.36,label='Persistence',color='#ed9856')
    ax.set_xticks(x,cases,rotation=20);ax.set_ylabel('Common-label hourly MAE (µg/m³)');ax.legend()
    ax.set_title('Saved held-out predictions: all selected usable station-days')
    fig.tight_layout();fig.savefig(out/'all_case_mae.png',dpi=160);plt.close(fig)
    statuses=['shared_majority','partial_support','no_neighbor_rise','unknown_insufficient_neighbors']
    fig,axes=plt.subplots(int(np.ceil(len(cases)/3)),3,figsize=(13,7),squeeze=False,sharey=True)
    for case,ax in zip(cases,axes.flat):
        group=paired[(paired.case==case)&(paired.rise_bin=='all_rises')].set_index('spatial_group').reindex(statuses)
        for i,row in enumerate(group.itertuples()):
            if not np.isfinite(row.mean):continue
            ax.plot(i,row.mean,'o',color='#2878b5')
            if np.isfinite(row.ci_low) and np.isfinite(row.ci_high):ax.vlines(i,row.ci_low,row.ci_high,color='#2878b5')
        ax.axhline(0,color='grey',linestyle=':');ax.set_title(case)
        ax.set_xticks(np.arange(4),['shared','partial','no rise','unknown'],rotation=20)
    for ax in list(axes.flat)[len(cases):]:ax.set_visible(False)
    for ax in axes[:,0]:ax.set_ylabel('Mean station-day MAE: TCN − persistence')
    fig.suptitle('Held-out rise cases by 50 km support; negative favors TCN\n95% crossed station / date-block intervals; no-neighbor-rise is not proof of isolation')
    fig.tight_layout(rect=[0,0,1,.92]);fig.savefig(out/'paired_spatial_mae.png',dpi=160);plt.close(fig)
