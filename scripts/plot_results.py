"""Regenerate vector figures from release measurements."""
import csv
import gzip
import json
import os

from check_release import CANDIDATE, ROOT

os.environ.setdefault("MPLCONFIGDIR", str(ROOT/".build"/"mpl"))
os.environ.setdefault("MPLBACKEND", "Agg")
import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np

RESULTS = ROOT/"results"
ASSETS = ROOT/"assets"
TEAL = "#00655d"
BLUE = "#34668d"
GREY = "#647681"
INK = "#172f3d"
RUST = "#ab482e"
NAMES = {CANDIDATE: "Progressive controller", "Online-Conformal-NoQueue": "Conformal, no queue",
         "Static-Confidence-Exit": "Static confidence", "Greedy-Energy-Min": "Greedy energy",
         "Lyapunov-NoConformal": "Lyapunov, no conformal", "Always-Local-MCU": "Always local",
         "Always-Edge-Heavy": "Always heavy", "Static-Split-50": "Static 50/50",
         "Hindsight-Oracle": "Hindsight oracle"}


def save(fig, name, title, description):
    fig.savefig(ASSETS/(name+".svg"), format="svg", metadata={"Date": None, "Title": title,
                "Description": description, "Creator": "ASH-Offload"})
    plt.close(fig)


def style(ax):
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color("#a3abb0")
    ax.tick_params(length=0, pad=6)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color="#dfe5e7", lw=.6)


def tradeoff():
    with (RESULTS/"summary.csv").open() as f:
        summary = {(r["policy"], r["metric"]):r for r in csv.DictReader(f) if r["scenario"] == "surge"}
    order = [CANDIDATE, "Online-Conformal-NoQueue", "Lyapunov-NoConformal", "Static-Confidence-Exit",
             "Greedy-Energy-Min", "Always-Local-MCU", "Always-Edge-Heavy", "Static-Split-50", "Hindsight-Oracle"]
    fig, axes = plt.subplots(1,4,figsize=(11.4,4.7),sharey=True,gridspec_kw={"wspace":.2})
    fig.subplots_adjust(left=.205, right=.975, top=.77, bottom=.17)
    fig.text(.024,.93,"Policy tradeoffs during the difficulty surge", size=17, weight="bold", color=INK)
    fig.text(.024,.862,"Points are means of 24 seed-level estimates. Whiskers show 95% bootstrap intervals.",
             size=10, color=GREY)
    cols = [("timely_accuracy","Timely correct (%)",100), ("p99_ms","P99 (s, log scale)",.001),
            ("energy_mj_frame","Energy (mJ/frame)",1), ("uplink_kbps","Uplink (kbit/s)",1)]
    for ax,(field,title,scale) in zip(axes,cols):
        style(ax)
        ax.axhspan(-.45,.45,color="#e5f3ef")
        for i,p in enumerate(order):
            row = summary[p,field]
            m, lo, hi = [float(row[k])*scale for k in ("mean","ci_low","ci_high")]
            color = TEAL if i == 0 else GREY if p != "Hindsight-Oracle" else RUST
            ax.plot([lo,hi],[i,i],color=color,lw=2.1)
            ax.plot(m,i,marker="D" if i==0 else "o",color=color,ms=5.3,linestyle="none")
        ax.set_title(title,fontsize=10.5,pad=11,loc="left",weight="bold")
        if field == "p99_ms":
            ax.set_xscale("log")
            ax.set_xticks([.1,1,10,100], labels=["0.1","1","10","100"])
        elif field in ("uplink_kbps","timely_accuracy"):
            ax.set_xlim(left=-4)
        ax.tick_params(labelsize=9)
    axes[0].set_yticks(range(len(order)),[NAMES[p] for p in order],fontsize=10)
    axes[0].get_yticklabels()[0].set_weight("bold")
    axes[0].get_yticklabels()[0].set_color(TEAL)
    axes[0].set_ylim(len(order)-.5,-.5)
    fig.text(.205,.055,"All offered frames count. Hindsight observes model correctness before routing.",
             fontsize=9,color=GREY)
    save(fig,"surge","Difficulty surge policy tradeoffs","Four aligned dot and interval plots for all nine policies.")


def mix_figure():
    rows = json.loads((RESULTS/"frontier.json").read_text())
    groups = [("nominal","full","Nominal"),("surge","full","Surge"),("surge","middle","Surge, middle third"),
              ("fade","full","Wireless fade"),("high_fanin","full","High fan-in")]
    fig,ax = plt.subplots(figsize=(8.8,4.25))
    fig.subplots_adjust(left=.24,right=.955,bottom=.22,top=.75)
    style(ax)
    fig.text(.04,.91,"Timely correctness at a matched tail and resource budget",weight="bold",size=15,color=INK)
    fig.text(.04,.838,"the progressive controller minus the best feasible mixture of seven deployable baselines",size=10,color=GREY)
    for off,cost,marker,col,lab in [(-.13,"bytes","o",TEAL,"Matched uplink bytes"),(.13,"energy","s",BLUE,"Matched MCU energy")]:
        vals=[next(r["margin_pp"] for r in rows if (r["scenario"],r["period"],r["resource"])==(s,p,cost))
              for s,p,_ in groups]
        ax.scatter(vals, np.arange(len(groups))+off,s=41,marker=marker,color=col,label=lab,zorder=4)
    ax.axvline(0,lw=1,color=INK)
    ax.set_yticks(np.arange(len(groups)),[g[2] for g in groups])
    ax.set_ylim(len(groups)-.5,-.5)
    ax.set_xlabel("Paired empirical frontier margin (percentage points)",labelpad=9)
    ax.legend(loc="upper center",bbox_to_anchor=(.46,-.29),ncol=2,frameon=False,fontsize=9)
    save(fig,"frontier","Empirical frontier by regime","Two constrained mixture comparisons at the candidate pooled P99.")


def risk_figure():
    # Bin by frame arrival. Show accepted labels after the audit delay has elapsed.
    counts = np.zeros((2,45,3),dtype=np.int64)
    with gzip.open(RESULTS/"evidence.csv.gz","rt") as f:
        for r in csv.DictReader(f):
            if r["scenario"]!="surge" or r["policy"]!=CANDIDATE:
                continue
            t=int(r["arrival_us"])//1_000_000
            counts[:,t,0]+=1
            if r["outcome"] in ("local","tier1"):
                i=int(r["outcome"]=="tier1")
                counts[i,t,1]+=1
                counts[i,t,2]+=1-int(r["correct"])
    fig,axes = plt.subplots(2,1,figsize=(8.5,4.8),sharex=True)
    fig.subplots_adjust(left=.12,right=.96,bottom=.15,top=.76,hspace=.4)
    fig.text(.045,.92,"Coverage and error through a difficulty shift",weight="bold",size=16,color=INK)
    fig.text(.045,.85,"One-second arrival cohorts pooled across 24 seeds. Shading marks the 15-second surge.",
             size=10,color=GREY)
    x=np.arange(45)+.5
    for j,(ax,title) in enumerate(zip(axes,("Exit coverage (%)","Accepted error (%)"))):
        style(ax)
        ax.grid(axis="x",visible=False)
        ax.grid(axis="y",color="#dfe5e7",lw=.6)
        ax.axvspan(15,30,color="#e5f0ee",lw=0)
        for i,lab,c in [(0,"MCU",TEAL),(1,"Fast gateway",RUST)]:
            den=counts[i,:,j].astype(float)
            den[den==0]=np.nan
            ax.plot(x,100*counts[i,:,j+1]/den, lw=1.65,color=c,label=lab)
        ax.set_title(title,loc="left",fontsize=10.5,weight="bold",pad=5)
        ax.set_ylim(bottom=0)
    axes[0].legend(loc="upper right",frameon=False,ncol=2,fontsize=9)
    axes[1].set(xlim=(0,45),xticks=[0,5,10,15,20,25,30,35,40,45],xlabel="Frame arrival time (s)")
    save(fig,"risk_coverage","Coverage and accepted error through a shift","Local and fast-tier rates by arrival cohort.")


if __name__ == "__main__":
    mpl.rcParams.update({"font.family":"DejaVu Sans","text.color":INK,"axes.labelcolor":INK,
                         "xtick.color":GREY,"ytick.color":INK,"svg.fonttype":"none","svg.hashsalt":"ash-b"})
    ASSETS.mkdir(exist_ok=True)
    tradeoff()
    mix_figure()
    risk_figure()
