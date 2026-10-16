#!/usr/bin/env python3
"""Export replication summary figures; plots descriptive retrospective evidence."""
import os
os.environ.setdefault('MPLCONFIGDIR','/tmp/pm25-matplotlib')
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def plot_comparison(root):
    out=root/'comparison_plots'
    out.mkdir(exist_ok=False)
    spatial=pd.read_csv(root/'spatial_summary.csv');cases=sorted(spatial.case.unique())
    fig,axes=plt.subplots(int(np.ceil(len(cases)/3)),3,figsize=(13,7),sharey=True,squeeze=False)
    statuses=['shared_majority','partial_support','no_neighbor_rise','unknown_insufficient_neighbors']
    colors=['#2878b5','#7eb0d5','#ed9856','#b5b5b5']
    for case,ax in zip(cases,axes.flat):
        bottom=np.zeros(3)
        for status,color in zip(statuses,colors):
            data=spatial[(spatial.case==case)&(spatial.status==status)].set_index('radius_km').reindex([25,50,100])
            y=data['mean'].to_numpy()*100
            ax.bar(['25','50','100'],y,bottom=bottom,label=status,color=color);bottom+=y
        ax.set_title(case);ax.set_xlabel('Radius (km)');ax.set_ylim(0,100)
    for ax in list(axes.flat)[len(cases):]:ax.set_visible(False)
    for ax in axes[:,0]:ax.set_ylabel('% of all source rises')
    handles,labels=axes[0,0].get_legend_handles_labels();fig.legend(handles,labels,loc='lower center',ncol=2)
    fig.suptitle('Retrospective neighboring-station support (same-country only)')
    fig.tight_layout(rect=[0,.10,1,.95]);fig.savefig(out/'spatial_support.png',dpi=160);plt.close(fig)
    controls=pd.read_csv(root/'matched_associations.csv')
    fig,axes=plt.subplots(1,3,figsize=(13,5),sharey=True)
    for feature,ax in zip(['pm10','no2','o3'],axes):
        data=controls[controls.feature==feature].set_index('case').reindex(cases)
        for i,row in enumerate(data.itertuples()):
            if not np.isfinite(row.mean):
                ax.text(.03,i,'no valid pairs',transform=ax.get_yaxis_transform(),fontsize=8);continue
            ax.plot(row.mean,i,'o',color='#2878b5')
            if np.isfinite(row.ci_low) and np.isfinite(row.ci_high):ax.hlines(i,row.ci_low,row.ci_high,color='#2878b5')
        ax.axvline(0,color='grey',linestyle=':');ax.set_title(feature.upper());ax.set_xlabel('Mean event − control change (µg/m³)')
    axes[0].set_yticks(np.arange(len(cases)),cases);axes[0].invert_yaxis()
    fig.suptitle('Matched equal-horizon associations; crossed station / 3-day-block 95% intervals')
    fig.tight_layout();fig.savefig(out/'matched_pollutant_changes.png',dpi=160);plt.close(fig)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);args=p.parse_args();plot_comparison(args.root)
