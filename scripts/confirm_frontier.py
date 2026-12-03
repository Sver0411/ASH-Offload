"""Held-out four-device replication of the exploratory low-load surge finding."""
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from itertools import combinations
import json
from pathlib import Path
import numpy as np

from analyze import REPLICATES
from check_release import BASELINES, CANDIDATE
from frontier import best_mix
from run_experiments import write_csv
from stress_sweep import cell

ROOT = Path(__file__).resolve().parents[1]
POLICIES = (CANDIDATE, *(p for p in BASELINES if p != 'Hindsight-Oracle'))
SEEDS = range(200,224)


def optimize(late, resource, utility, tail_cap, budget):
    """Batched vertices of a simplex cut by a tail and resource halfspace.

    All inputs are counts/totals by bootstrap replicate and policy. Convert to
    dimensionless slacks before computing intersections for numerical conditioning.
    """
    p = late / np.maximum(tail_cap[:,None],1.) - 1.
    c = resource / np.maximum(budget[:,None],1.) - 1.
    tol = 1e-10
    best = np.max(np.where((p <= tol) & (c <= tol), utility, -np.inf),axis=1)

    def consider(weights, idx):
        nonlocal best
        valid = np.ones(len(best),dtype=bool)
        for w in weights:
            valid &= np.isfinite(w) & (w >= -tol) & (w <= 1+tol)
        with np.errstate(invalid='ignore'):
            for mat in (p,c):
                valid &= sum(w*mat[:,i] for w,i in zip(weights,idx,strict=True)) <= tol
            score = sum(w*utility[:,i] for w,i in zip(weights,idx,strict=True))
        best = np.maximum(best,np.where(valid,score,-np.inf))

    for i,j in combinations(range(p.shape[1]),2):
        for constraint in (p,c):
            den = constraint[:,i]-constraint[:,j]
            w = np.divide(-constraint[:,j],den,out=np.full(len(best),np.nan),where=np.abs(den)>1e-14)
            consider((w,1.-w),(i,j))
    for i,j,k in combinations(range(p.shape[1]),3):
        a,b = p[:,i]-p[:,k],p[:,j]-p[:,k]
        d,e = c[:,i]-c[:,k],c[:,j]-c[:,k]
        det = a*e-b*d
        x = np.divide(c[:,k]*b-p[:,k]*e,det,out=np.full(len(best),np.nan),where=np.abs(det)>1e-14)
        y = np.divide(p[:,k]*d-c[:,k]*a,det,out=np.full(len(best),np.nan),where=np.abs(det)>1e-14)
        consider((x,y,1-x-y),(i,j,k))
    if not np.isfinite(best).all():
        raise ArithmeticError('No feasible baseline mixture in a resample')
    return best


def main():
    with ProcessPoolExecutor(max_workers=4) as pool:
        groups = list(pool.map(cell,[('surge',4,s) for s in SEEDS]))
    runs = [row for group in groups for row,_ in group]
    write_csv(ROOT/'results/four_node_runs.csv',runs,())
    data = [{r['policy']:(r,np.sort(np.asarray(t,dtype=np.int64))) for r,t in group} for group in groups]
    def total(field):
        return np.asarray([[g[p][0][field] for p in POLICIES] for g in data],dtype=np.int64)
    frames = total('frames')[:,0]
    nseeds = len(frames)
    # First replicate is the observed dataset. All subsequent rows resample entire seeds.
    rng = np.random.default_rng(0x4E4F4445)
    draws = rng.multinomial(nseeds,np.full(nseeds,1/nseeds),size=REPLICATES)
    weights = np.vstack([np.ones(nseeds,dtype=np.int64),draws])
    count = weights @ frames
    rank = (99*count+99)//100
    grid = np.unique(np.concatenate([g[CANDIDATE][1] for g in data]))
    cdf = np.stack([np.searchsorted(g[CANDIDATE][1],grid,side='right') for g in data],axis=1)
    left,right = np.zeros(len(count),dtype=int),np.full(len(count),len(grid)-1,dtype=int)
    while np.any(left<right):
        mid = (left+right)//2
        reaches = np.sum(cdf[mid]*weights,axis=1)>=rank
        left,right = np.where(reaches,left,mid+1),np.where(reaches,mid,right)
    q99 = grid[left]
    late = np.stack([sum(weights[:,s]*(frames[s]-np.searchsorted(g[p][1],q99,side='right'))
                         for s,g in enumerate(data)) for p in POLICIES],axis=1)
    assert np.all(late[:,0] <= .01*count)
    result = dict(scenario='surge',nodes=4,seed_start=200,seeds=nseeds,slots=450,
                  frames=int(count[0]),candidate_p99_ms=int(q99[0])/1000,resamples=REPLICATES,
                  random_seed=0x4E4F4445,interval='paired whole-seed percentile bootstrap; fresh candidate P99, '
                  'resource budget, baseline tail probabilities and optimal mixture in every draw',contrasts=[])
    for resource in ('total_uplink_bytes','energy_uj'):
        costs = weights @ total(resource)
        for outcome in ('correct','timely_correct'):
            scores = weights @ total(outcome)
            best = optimize(late[:,1:],costs[:,1:],scores[:,1:],.01*count,costs[:,0])
            gap = 100*(scores[:,0]-best)/count
            low,high = np.quantile(gap[1:],[.025,.975])
            points = {p:(int(late[0,i]),int(costs[0,i]),int(scores[0,i])) for i,p in enumerate(POLICIES) if i}
            exact,mix,*_ = best_mix(points,Fraction(int(count[0]),100),int(costs[0,0]))
            assert abs(float(exact)-best[0])<1e-7
            # Check batched optimization independently on deterministic resamples.
            for j in (1,16,128,len(count)-1):
                points = {p:(int(late[j,i]),int(costs[j,i]),int(scores[j,i])) for i,p in enumerate(POLICIES) if i}
                reference,*_ = best_mix(points,Fraction(int(count[j]),100),int(costs[j,0]))
                assert abs(float(reference)-best[j])<1e-7
            result['contrasts'].append(dict(outcome=outcome,resource=resource,candidate=scores[0,0]/count[0],
                        mixture_best=best[0]/count[0],candidate_resource_per_frame=costs[0,0]/count[0],
                        margin_pp=gap[0],ci_low_pp=low,ci_high_pp=high,
                        mixture_weights={p:str(w) for p,w in mix.items()}))
    (ROOT/'results/four_node_replication.json').write_text(json.dumps(result,indent=2)+'\n')
    for r in result['contrasts']:
        print(r['outcome'],r['resource'],f"{r['margin_pp']:+.2f} pp [{r['ci_low_pp']:+.2f}, {r['ci_high_pp']:+.2f}]")


if __name__ == '__main__':
    main()
