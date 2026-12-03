# Risk, resource prices and progressive grants

Each offered frame first runs an MCU head. At the gateway, successive contiguous bit-plane slices reveal 2, 4 and 8 bits per feature. After each completed fast head, the controller sees that prefix's margin. A later margin or label is unavailable when the preceding slice is requested. A frame's *timely correct yield* is one if it receives a correct answer by its deadline and zero otherwise. System yield uses all offered frames. P99 is the smallest response time whose empirical or population CDF reaches 0.99, including terminal abstentions. Energy includes mandatory device work and the transmitted slices.

## 1. Accepted risk under delayed labels and arbitrary shifts

For one device and one exit ledger, let the fixed top-label prediction have a quantized margin $m\in\{0,\ldots,255\}$. The MCU and fast gateway use separate ledgers. The fast ledger pools all fast prefixes on that device. A prediction is eligible if

```text
m ≥ floor       and       k x ≤ m .
```

Here $k>0$, and the risk debt $x$ starts at zero. The integer kernel stores $10^6x$ and a target $10^6\alpha$. A nested prediction set consists of the singleton top label when eligible and the whole label space otherwise. The scheduler may veto a singleton, seek a refinement, choose heavy inference or abstain. Only a singleton actually returned to the caller creates an obligation in this ledger. Exactly one correctly joined audit supplies $y=1$ for a wrong label or $y=0$ for a correct label and updates $x\leftarrow[x+y-\alpha]^+$. These definitions permit reordering and adjudication after a decision deadline. They require eventual labels for all accepted exits. Adaptive adjustment of prediction thresholds under distribution shift motivates this mechanism. [*Adaptive Conformal Inference Under Distribution Shift*](https://arxiv.org/abs/2106.00170)

**Theorem 1.** Fix $0\le\alpha\le1$ and let $P$ bound the simultaneously outstanding audits, counting a newly admitted one. Write $C=255/k$. In a prefix of the full event history let $A$ be the number of accepted exits and $E$ their eventual number of mistakes, including labels outstanding at the cut. For every possible sequence of observations, labels, vetoes and feedback times,

$$
E-\alpha A\le b_0=C+(1-\alpha)P .
$$

On any contiguous interval of admissions, $E-\alpha A\le b_I=C+P$. Thus if $A>0$, the accepted error fraction is at most $\min(1,\alpha+b/A)$ using the appropriate constant. Finite delay of at most $D$ slots and at most $m_0$ acceptances per slot gives the conservative $P=m_0(D+1)$. An observed high-water mark gives a post-run certificate. For a predeployment bound, specify a guaranteed cap.

*Proof.* Assign credit $1-\alpha$ to every pending audit and let $M=x+(1-\alpha)\,n_{pending}$. At admission $x\le C$, hence $M\le b_0$. Each audit removes a credit and increases debt by at most that credit. Now define the analysis potential $F=x+\sum_{pending}(y-\alpha)$ using eventual labels. At admission $F$ increases by the signed loss. An audit can only increase $F$ because projection clips negative debt. It follows that accumulated excess error between two cuts is at most $F_{end}-F_{start}$. Initially $F=0$. Always $-\alpha P\le F\le M\le b_0$. Substitution gives the claims. ∎

For a fleet, sum excess errors and constants across its participating ledgers, with a separate $\alpha_j A_j$ for each target. A shift requires no reset. Intentional resets incur a new prefix constant. A guarantee for the pooled fast ledger does not imply the same bound for a selected codec or the timely-only subset. The reduced singleton/whole-space construction controls an empirical selective error frequency. Its proof supplies neither an individual posterior correctness probability nor ordinary exchangeable split-conformal coverage.

**Abstention forced by a surge.** Consider $n$ offers at the same ledger and define $H$ as the number whose current top candidate would be wrong if returned. This is a counterfactual evaluation quantity. For $\alpha<1$, the number $n-A$ that cannot be returned through this exit satisfies

$$
n-A\ge \max\left(0,\left\lceil\frac{H-\alpha n-b}{1-\alpha}\right\rceil\right).
$$

Indeed, at most $n-H$ accepted candidates could be correct, so $E\ge A-(n-H)$. Combine this with Theorem 1. A declined early exit may still receive a correct downstream answer. If all other routes are unavailable, every such decline is a system abstention. A prompt abstention can improve response time while contributing zero timely correct yield.

On an all-wrong interval, $A\le\lfloor b/(1-\alpha)\rfloor$. For an empty ledger, synchronous audits, margin 255, no scheduler veto and an unbounded supply of such errors, the *exact* number accepted is $\lfloor C/(1-\alpha)\rfloor+1$. The last audit takes $x>C$. The gate then remains closed even if every subsequent candidate would be correct. This attains the synchronous prefix bound $P=1$, up to integer rounding. It rules out a positive universal coverage lower bound under arbitrary shifts.

A sufficient condition for a positive result is an audit-burst bound. Suppose that in resolution order, every contiguous block of accepted labels has total signed loss at most $b_a\ge0$. Expanding the projected debt recurrence as the maximum suffix excess gives $x\le b_a$ at every cut. If at least $\rho n$ offers have margin at least $\max(floor,k b_a)$, and at most $v$ of those fail to return for other reasons, then $A\ge\rho n-v$. This condition covers a verified low-error stream even if occasional mistakes arrive together. More generally, whenever $A\ge\rho' n>0$, the excess selective rate is at most $b/(\rho' n)$. Without such an assumption the rate is $O(1/A)$. The universally valid offered-item statement is $E/n\le\alpha A/n+b/n$. At $A=0$ selective risk is undefined.

**Corollary 1.1. Timely correctness during simultaneous surges.** For any interval of $n$ original frames, suppose its ledger counts correspond to contiguous admission intervals at each ledger, or take a prefix of fully drained bursts with no earlier unaccounted frames. Let $A_j$ be its accepted count per ledger, $b_j$ the applicable prefix or interval constant, $L_a$ the total number of accepted results delivered late, and $K_h$ the number of timely correct heavy returns. All are disjoint terminal accounting categories except that late and wrong accepted results can overlap. The sample-path yield satisfies

$$
 nY_c\ \ge\ K_h+\max\{0,\sum_j [(1-\alpha_j)A_j-b_j]-L_a\}.
$$

At least $\sum_j A_j-\sum_j E_j-L_a$ accepted results are both correct and timely by a union bound. Terminal abstentions never add to the numerator. If shared service permits at most $K_b$ total on-time answers from a blind comparator during that interval, then a right side strictly above $K_b$ implies strict timely-yield separation, without independence of labels or predictions. For instance, suppose synchronized cohorts all produce certified compact results by deadline and a fixed rich escalation can deliver at most half its offered results in time. For a common target $\alpha<1/2$, no heavy returns and a fully drained prefix of $n>\sum_j b_j/(1/2-\alpha)$ such offers, $Y_c>1/2\ge Y_b$. The hypotheses explicitly require sufficient compact-stage coverage and capacity. An arrival-time cohort whose exits interleave with unrelated frames at the same ledger does not inherit an interval certificate without further bookkeeping.

## 2. The grant index, joint stability and the penalty gap

At a reached prefix, evaluate the best available retirement cost $C_i^{r}$, comprising an eligible prediction or explicit abstention, and, when available, the priced heavy alternative. Let $p_i^+,a_i,g_i,e_i$ describe the next slice's forecast penalty, radio work, fast GPU work and incremental device energy. For radio, GPU and device prices $Q,H,Z_i$, define

$$
s_i=C_i^{r}-(V p_i^++Q a_i+H g_i+Z_i e_i).
$$

The nonradio gain omits $Qa_i$. At the last prefix a heavy-only option consumes zero radio and competes directly against retirement. A zero-surplus tie retires. Gate eligibility changes the retirement menu. Every charged slice includes its own header and another fast scan. Scores use only currently available information.

**Lemma 2.1.** In the single-decision relaxed arm, paying a subsidy $\lambda$ for passivity at that opportunity makes passivity optimal exactly when $s_i\le\lambda$. The passive set therefore increases with subsidy and the critical subsidy is $s_i$. On a one-grant decision with additive independent retirement alternatives, the sum of quoted costs when arm $i$ activates equals $\sum_j C_j^{r}-s_i$. The idle alternative costs $\sum_j C_j^{r}$. A single scan chooses the largest strictly positive surplus, with FIFO readiness and frame ID breaking positive ties. The scan is exact for this opportunity. It uses $O(N)$ time and $O(1)$ extra memory over an already constructed head array, for at most one ready head per device. Building the array and updating device prices require $O(N)$ space and time. A decision slot with one grant costs $O(N)$. A fixed service slot also costs $O(N)$ if the number of searches is uniformly bounded independent of fleet size. A slot with $J$ grant searches can cost $O(JN)$, including rechecks after retiring expired offers.

With positive radio work the quotient of the nonradio gain by $a_i$ is the break-even **airtime price** at fixed other prices. Ranking this quotient can choose a different arm. For unpriced gains $(6,10)$, airtimes $(2,5)$, and $Q=1$, the net gains are $(4,5)$. The second arm is optimal for one grant.

**Multiple decisions.** For a finite rested chain with fixed prices, quitting worth zero and deterministic incremental activation rewards $r_1,\ldots,r_m$, a consecutive activation prefix of length $j$ has subsidized advantage $\sum_{k=1}^j r_k-j\lambda$. Backward induction gives the critical subsidy $\max_{1\le j\le m}(\sum_{k=1}^jr_k)/j$. For $(-1,6)$ this is $5/2$, while the first-stage surplus is $-1$. In the live system, waiting changes deadlines, queue prices, contention and future observations. The one-step forecast approximates the continuation value in that system. Lemma 2.1 proves neither full restless-arm indexability nor optimal end-to-end scheduling. A loser at arbitration can wait and be re-quoted, so charging every loser its hypothetical retirement cost would misstate the physical trace. [*Restless bandits: activity allocation in a changing world*](https://www.jstor.org/stable/3214163)

### Coupled radio, GPU and device energy

In slot $t$, let $A,G$ be total newly reserved radio and GPU work, $R,S$ their offered service, $e_i$ the energy charged to node $i$, and $b_i$ its allowance. In the replay $b_i=110$ energy units times the number of MCU completions for that node that slot. Each unit is 0.1 mJ. The energy updates round each charged component upward. Let $u_i=e_i-b_i$. Shared prices use service before new admissions, and all prices are frozen between ticks.

$$
 Q'=[Q-R]^++A,\qquad H'=[H-S]^++G,\qquad
 Z_i'=[Z_i+u_i]^+ .
$$

Use units matching each service clock. Assume bounded $A\le A_m,\ G\le G_m,\ R\le R_m,\ S\le S_m,\ |u_i|\le d_i$, bounded aggregate additive penalty $p_\ell\le p\le p_u$, and finite initial expected quadratic potential. Write

$$
 L=(Q^2+H^2+\sum_i Z_i^2)/2,\quad
 B=(A_m^2+R_m^2+G_m^2+S_m^2+\sum_i d_i^2)/2.
$$

**Theorem 2.** Condition on slot-start history before fresh offers and service. Assume a feasible comparator has conditional expected penalty at most $p^\star$ and componentwise nonpositive expected net work $(A-R,G-S,(u_i)_i)$. A second comparator has penalty at most $p_\epsilon$ and all expected net work at most $-\epsilon$ for fixed $\epsilon>0$. For each comparator assume the selected slot action has conditional expected weighted score

$$
 Vp+Q(A-R)+H(G-S)+\sum_i Z_i u_i
$$

at most the comparator's score in conditional expectation plus $\Gamma$. Then, for all $T\ge1$,

$$
\frac{1}{T}\sum_{t<T}\mathbb E p_t
 \le p^\star+\frac{B+\Gamma}{V}+\frac{\mathbb E L_0}{VT},
\quad
\frac{1}{T}\sum_{t<T}\mathbb E[Q_t+H_t+\sum_i Z_{it}]
 \le\frac{B+\Gamma+V(p_\epsilon-p_\ell)}{\epsilon}
   +\frac{\mathbb E L_0}{\epsilon T}.
$$

The penalty bound needs only the first comparator. With fixed system size and $B,\Gamma$ uniform in $V$, these are a long-run $O(1/V)$ additive-penalty gap and $O(V)$ strong stability bound. The constants can grow with fleet size.

*Proof.* For a work queue use $([q-s]^++w)^2\le q^2+s^2+w^2+2q(w-s)$. For energy use $([z+u]^+)^2\le z^2+u^2+2zu$. Summation bounds $L'-L$ by $B+Q(A-R)+H(G-S)+\sum_i Z_i u_i$. Add $Vp$ and condition. The first comparator bounds expected drift plus penalty by $B+\Gamma+Vp^\star$. The second also subtracts $\epsilon(Q+H+\sum_i Z_i)$ from $B+\Gamma+Vp_\epsilon$. Sum over time, use $L_T\ge0$ and $p\ge p_\ell$, and rearrange. ∎ [*Queue Stability and Probability 1 Convergence via Lyapunov Optimization*](https://arxiv.org/abs/1008.3519)

**When score comparison holds.** For an independent bounded menu at each node, the sum of priced action scores separates, giving $\Gamma=0$ by a per-node scan. For at most one grant with additive activation-versus-passive differences, Lemma 2.1 gives $\Gamma=0$ even though grants are mutually exclusive. One sufficient stochastic setting is bounded i.i.d. exogenous opportunities and stationary randomized comparators on those menus satisfying feasibility and strict slack. For a slot with several opportunities at frozen prices, eventwise comparisons sum if the competitor is evaluated on the same reached menus, fixed services and mandatory charges. An exact slot surrogate may charge only selected grants their incremental forecast costs, with passive work and energy equal to zero. The objective must price the actual incremental resource reservations. In particular, if a heavy alternative is priced into the retirement quote and losers wait without paying it, one cannot use the sum of hypothetical heavy reservations as actual GPU arrivals. The Appendix below states an explicit compatible surrogate.

A policy using its own counterfactual prefix histories can reach different menus. Finite nonstationary traces, long fades and approximate downstream forecasts do not establish a stationary optimality gap against that policy or a label-aware oracle. A service model with unbounded work, persistent saturation or no strictly feasible policy requires different hypotheses. For example, forced admissions of one radio unit per slot with zero service give $Q_t=Q_0+t$. A timely-accuracy, P99 or all-system risk objective requires a separate argument.

**Energy and physical work.** Telescoping gives $\sum_{t<T}e_{it}\le\sum_{t<T}b_{it}+Z_i(T)-Z_i(0)$. Bounded increments and strong stability imply $\mathbb E Z_i(T)/T\to0$. Otherwise, a subsequence with $\mathbb E Z_i(T)\ge\delta T$ and bounded upward growth yields a preceding interval of length proportional to $T$ with expected debt at least $\delta T/2$, violating bounded mean backlog. The same argument gives rate stability of the work queues. Hence the expected time-average energy excess is nonpositive asymptotically. The pathwise per-frame certificate divides total energy by actual MCU completions. A long-run per-frame average needs a positive frame rate and debt sublinear in that frame count.

Radio/GPU prices represent reservations. Consider a matching slotted serial tandem. Write $U$ for reserved GPU work held upstream and $J$ for ready GPU work. Partition admissions as $G=G_u+G_d$, where $G_d$ is a heavy reservation ready at admission. When radio departures release $D$ work units, $J'\le[J-S]^++D+G_d$ and $U'=U+G_u-D$. Thus $W'=J'+U'\le\max(W-S,U)+G$, where $W=J+U$. If $U\le U_m$ and $W_0\le H_0+U_m$, induction gives $J+U\le H+U_m$. This transfers strong stability to the physical GPU under conservative reservations, consistent clocks and a bounded upstream workload. In continuous replay the radio serializes grants, only completed transfers release GPU work, and price updates occur at 100 ms ticks. Waiting ungranted devices and unfinished MCU frames are outside the reservation queues. Physical delays and queues are therefore measured separately.

## 3. When synchronized hard frames separate the Pareto frontiers

**Theorem 3.** Suppose several MCU-rejected devices request refinement together. They reach an eligible coarse prefix before a common deadline $D$. Let a hidden congestion state be clear with probability $h\in(0,1)$. Shared prices reveal the state. The following sufficient conditions concern the *residual* request after the coarse transfer.

1. Returning the coarse prediction yields conditional timely correctness $r\in(0,1)$. This holds given the state and whatever device-local information a comparator uses to choose its action. The residual produces a correct rich result when served. In clear, all requested residuals can complete by $L\le D$. In busy, a requested residual terminates no earlier than $U>D$, while a coarse return still meets $L$. These conditions may describe finite grants left by older jobs at a deadline. Prices and causal forecasts give positive residual surplus in clear and nonpositive surplus in busy. Coarse retirement chooses the eligible prediction.
2. Each attempted residual costs $e>0$ above a common device cost $e_0$. The score-only and queue-blind comparators at this cut can choose coarse return or request that same residual. Given their local history and decision randomness, the chance of clear remains $h$. Their marginal enrichment frequency is $f$. Device choices may be correlated. Preset confidence gates and online selective gates are both covered when they have this information and use these options. A controller that can infer the state via waiting time, an earlier audit, link telemetry or another signal needs a new comparison.

Writing $Y,E_d$ for timely correct yield and expected device energy, the state-aware controller satisfies

$$
Y_c=h+(1-h)r,\qquad E_{d,c}=e_0+h e .
$$

For any such blind comparator,

$$
Y_c-Y_b \ge h(1-f)(1-r)+(1-h)fr>0,\qquad
E_{d,b}-E_{d,c}=(f-h)e .
$$

Furthermore if $(1-h)f>0.01$, the coupled P99 is at most $L$ while the comparator P99 is at least $U$. Thus $f>h$ and $(1-h)f>0.01$ imply strict simultaneous improvements in all three coordinates. The boundary $f=h$ ties expected energy, and smaller $f$ saves the blind comparator energy. The equality case of the quantile mass criterion matters. Exactly 1% above $L$ can still meet P99 at $L$.

*Proof.* A blind frame requests a residual with probability $f$ in each state. Clear-state yield is at most $f+(1-f)r$. In busy the rich requests are late and yield is at most $(1-f)r$. Subtraction gives the first inequality. Linearity of the per-frame resource charge gives the energy equality. The coupled response time never exceeds $L$. The comparator places at least $(1-h)f$ mass at times $\ge U$, proving the P99 claim by the quantile definition. Equality in the yield calculation holds when rich packets do not delay other returns. ∎

Corollary 1.1 additionally supplies a finite-sample yield certificate when every counted exit satisfies its ledger and accounting hypotheses. The gain in Theorem 3 comes from conditioning continuation on available service.

**Exact two-device distribution.** Set $h=1/4, r=15/16, D=300$ ms. Two synchronized devices may return a coarse result at 75 or 111 ms. A residual gives terminal times 150 or 186 ms in clear, and 450 or 486 ms in busy. These are stipulated service windows in the theorem, separate from the full replay below. A coarse mistake is independent of the predecision information. Start the two ledgers empty. One residual after 4,096 two-bit features costs another 1,056 bytes including its header. In the shipped integer quote with $V=480,H=Z=0$, zero forecast lateness and observed margins $(100,200,255)$, the initial base is admitted at $Q=0$ and $Q=6000$. The 2→4-bit residual's net gain is 28,320 in clear and −1,680 in busy. The 4→8-bit surplus is negative in both. The exercise checks feasibility of the stages and the strict sign crossing at supplied prices. It does not establish that a 6,000-unit price arises on a fresh two-node run. In the full replay witness, prices start at zero and physical timing generates the distinct actions.

| Strategy | Timely correct yield | Extra slices per frame | P99 |
|---|---:|---:|---:|
| Price-conditioned | 61/64 | 1/4 | 186 ms |
| Blind, both refine | 1/4 | 1 | 486 ms |
| Blind, first refines | 19/32 | 1/2 | 450 ms |
| Blind, second refines | 19/32 | 1/2 | 486 ms |
| Blind, neither refines | 15/16 | 0 | 111 ms |

A zero-coverage policy can be even faster by abstaining immediately. Unlimited bandwidth, identical coarse and rich predictions, or a fully observable clear/busy signal can remove one or more strict gaps.

### Full event replay and a sharp mixture bound

A second construction starts with empty physical queues, zero prices and no outstanding audits. It uses the actual progressive controller and the named one-shot baselines. An episode offers two 4,096-element frames simultaneously at time zero on separate devices. Both local predictions are wrong with margin 100. Fast margins at 2/4/8 bits are 180/255/255. In a tight episode the server receives 1,280 bytes per 100 ms and all remote predictions are correct. In a loose episode it receives 4,096 bytes per 100 ms, coarse fast and heavy predictions are wrong, and 4-bit and 8-bit predictions are correct. The PHY energy state is good in both. The fixed half split assigns the first device to local. The experiment comprises one episode of each kind with equal probability, initialized separately. All nonoracle decisions are causal. The different stage correctness across states is an explicit construction, not a fit to the statistical benchmark.

In tight, each 1,056-byte slice requires 82.5 ms of radio time and the fast scan takes 36 ms. The progressive controller sends one slice per frame. The first pending residual retires on re-evaluation, and the two answers return at 198.8 and 234.8 ms. The fixed-confidence controller sends two 2,080-byte packets and returns at 231.9 and 394.4 ms. Queue-blind online conformal sends two 4,128-byte packets and returns at 391.9 and 714.4 ms. In loose, the progressive controller sends a base and one residual per frame and answers both correctly by 203.182 ms. All times include the shared queues, 33 ms MCU work and packet construction. The coarse and prefix outcomes are explicit model inputs in this example.

| Policy | Eventual correct / 4 | Timely correct / 4 | P99 (ms) | Count above 234.8 ms | Device energy (µJ/4 frames) | Bytes/4 frames |
|---|---:|---:|---:|---:|---:|---:|
| ASH-Offload-B | 4 | 4 | 234.800 | 0 | 44,838 | 6,336 |
| Always-Local-MCU | 0 | 0 | 33.000 | 0 | 34,848 | 0 |
| Always-Edge-Heavy | 4 | 0 | 860.400 | 4 | 54,576 | 16,512 |
| Static-Confidence-Exit | 4 | 3 | 394.400 | 1 | 45,744 | 8,320 |
| Online-Conformal-NoQueue | 4 | 2 | 714.400 | 3 | 54,576 | 16,512 |
| Lyapunov-NoConformal | 4 | 2 | 714.400 | 3 | 54,576 | 16,512 |
| Greedy-Energy-Min | 2 | 2 | 234.400 | 0 | 41,508 | 4,224 |
| Static-Split-50 | 2 | 0 | 537.900 | 2 | 44,712 | 8,256 |
| Hindsight-Oracle | 4 | 4 | 234.400 | 0 | 43,626 | 6,272 |

The progressive controller gives strict P99, energy and timely-yield gains over each named confidence and queue-blind conformal baseline. Eventual accuracy ties those two baselines. The energy-minimizing and local policies still use less energy. The hindsight comparator exploits future correctness and beats the progressive policy on cost at the same yield.

For every implementable baseline in the table, let $y$ be its timely count per four frames and $t$ its count above 234.8 ms. Each row obeys $y\le2+t$. Linearity extends this inequality to any random choice of one baseline per episode with probabilities independent of the episode state. Matching the candidate's P99 requires $t/4\le0.01$. Therefore the best possible mixture yield is at most $(2+0.04)/4=0.51$. Equality is attained by using Greedy-Energy-Min with probability 24/25 and Static-Confidence-Exit with probability 1/25. This mixture also meets both the device energy and byte budgets, hence the sharp separation is **49 percentage points** under those simultaneous budgets. A selector that maps the observed episode state to a baseline has a different information constraint. The table measures the combined effect of the progressive representation, stage decisions, timing forecast and grants. The first construction isolates the residual decision on common prefixes.

For a workload-independent half split, there is also a simple count bound. Among eight synchronously offered frames let two uniformly located ones require an offload for correctness. Six local answers are correct. An independent fixed four-device offload mask covers one hard device in expectation, so even with unlimited server service its expected correct count is at most seven. A controller that identifies and serves both hard jobs can return eight. The checker enumerates all 1,960 mask and hardness-set pairs. Device energy or tail improvements for such a split require separate assumptions on transmission sizes and service.

### Appendix. An additive surrogate consistent with actual waiting

At each grant opportunity on its observed FIFO heads, define the forecast penalty for waiting one more search as $p^{wait}_i=C_i^{r}/V$, with zero incremental work and energy. Returning the eligible head or abstaining incurs its quoted stop penalty. Choosing heavy incurs its own quoted penalty and actual GPU reservation. Each feasible no-radio alternative then has weighted score at least $C_i^{r}$, and waiting and best retirement both attain it. Choosing a new slice incurs $p_i^+$ and its actual incremental radio, fast GPU and energy reservations. The selected maximum-positive surplus therefore minimizes the sum of *these* weighted scores over an at-most-one-grant menu. Losers who wait do not contribute hypothetical heavy work. On a readiness event before a physical grant, the available alternatives are wait and feasible retirement, attaining the same minimal quote. Fixed MCU cost, per-frame allowance and exogenous service are common terms. If price updates happen at completed slot cuts, summing these comparisons at the frozen prices gives the weighted-score hypothesis in Theorem 2 against counterfactual choices on the same sequence of reached menus and clock. Per-slot bounds require bounded decision counts and aggregate charges.

Repeated visits may accrue more than one waiting penalty for a frame. The waiting surrogate depends on $H/V$ through the retirement quote, and is bounded by the explicit stop/abstain forecast. A uniform-in-$V$ comparison requires a common feasible benchmark for this family of objectives. The construction identifies a compatible additive objective and the conditions needed to compare it. End-to-end selective accuracy, physical P99, empirical optimality on other reachable histories and the synthetic workload's satisfaction of Slater slack are separate questions.

### Verification

Run the command below from the repository root. It requires only Python's standard library and the repository's integer controller and event simulator.

```sh
python3 scripts/verify_theorems.py --output results/theorem_checks.json
```

The checker exhausts nine finite risk graphs, exercises non-FIFO feedback, verifies every contiguous interval of a delayed shifted stream, and confirms permanent gate closure on confident mistakes. It compares single-grant choices to exhaustive feasible choices, checks finite-chain indexability in a rested model, checks the scalar drift inequalities and finite-horizon resource bounds, enumerates the synthetic residual decisions and reruns all named policies in the fully specified two-episode construction. The mixture upper bound and its attaining weights use exact rational arithmetic. These finite tests check implementation alignment and boundary cases. The arbitrary-horizon statements follow from the proofs. [Theorem verifier](../scripts/verify_theorems.py) · [Machine-readable results](../results/theorem_checks.json)

## 4. Retained predictions, deadline escrow and compatible launch

The final controller holds a local candidate and may replace it with a certified prefix or heavy prediction. It adjudicates one terminal action per offered frame. The original grant rule and four-offer physical witness above remain regression tests.

### Escrow and protected timely yield

Each device has separate early-draft, deadline-draft, fast-prefix and heavy accounts. Write $alpha$ for the branch allowance per committed result, $B$ for its initial error allowance, $A$ for the number committed, $K$ for the number with audited wrong outcomes, and $U$ for open reservations. A reservation first spends $1-alpha$. Cancellation repays that sum. A verified correct result repays one unit and a verified wrong result leaves its worst-case charge outstanding. If $A_r$ counts settled commitments, the account equals

```text
balance = B + α A_r − K − (1 − α) U ≥ 0.
```

Treating each pending terminal commitment as wrong gives $K + U_t \le B + \alpha(A_r+U_t)$, where $U_t$ counts elected unresolved reservations. This pathwise statement holds for arbitrary error sequences with the stated ledger transitions. It places no positive lower bound on coverage.

For an immutable offer cohort, choose a time cut before or at its first offer. Let $C$ be cash at the cut, $I$ the number of pre-cut reserves owned by the cohort, and $X$ the sum of credits released after the cut by external IDs. An external cancellation releases $1-\alpha$ and an externally audited correct result releases one. Dropping nonpositive external debits gives the conservative cohort bound

$$K_{\mathrm{cohort}} + U_{t,\mathrm{cohort}} \le C + (1-\alpha) I + X + \alpha A_{\mathrm{cohort}}.$$

The identity follows by summing every ledger transition for members through final drain. A member cancellation reverses its reserve. A settled correct member adds one and a settled wrong or unresolved member retains the initial charge. Pre-cut external liabilities are recorded separately and count toward $X$ only when they release cash. Separate bounds apply to each device and branch.

For example, with $B=1$ and $\alpha=0.1$, a pre-cut terminal can leave 0.1 cash and a pending reservation. Its correct receipt releases one unit after the cut. A new result can then reserve 0.9 and settle wrong. The inherited cash alone would allow 0.2 errors, while inherited cash plus the external credit allows 1.2. The fault check executes this example, enumerates finite bank histories and rejects evidence with missing, duplicated or mis-keyed transitions. [Offer-cohort checker](../scripts/rescue_evidence.py) · [Fault evidence](../results/rescue_faults.json)

### Joint resource accounting and finite lookahead

At time $t$, the reserved accelerator clock is the sum of singleton upper bounds for uploaded or ready work. A launch removes its singleton reservations and creates one physical occupied interval. Its physical work is the singleton work minus the compatible batch savings. A canceled request removes its unlaunched service reservation. The consumed radio bytes and transmit energy remain charged. Through any cutoff, issued service equals outstanding reservations plus reconciled physical work, batch savings and canceled service. The physical leftover of the running launch plus outstanding singleton reservations bounds the already admitted accelerator work under those service bounds. Waiting for a new radio arrival uses its estimated completion in the current epoch. The actual launch uses ready jobs and checks every member's deadline against its reserved service bound.

The dispatcher compares remaining EDF singleton completions before and after a proposed launch or hold. Every ready job that would meet its deadline under the baseline order still meets it under the proposed schedule. This comparison protects already-ready competing models when evaluating compatible arrivals. It assumes the declared service upper bounds and the gateway clock. Deadline delivery of a retained candidate uses the device clock and zero accelerator work. The audit includes a two-ready-job case in which a tempting compatible arrival would delay a competing model past its latest feasible start.

Continuation evaluates the at-most-two remaining residual decisions against the better of the retained draft and observed prefix. At each hypothetical margin, the evaluator counts only positive incremental value after energy, airtime, and service charges and discounts future positive value by a factor of two per transition. In exact arithmetic with the identical forecast tree and quotations, removing the discounts can only increase each continuation value. Its increase is at most $1-2^{-r}$ of the undiscounted continuation when at most $r$ transitions remain. The fixed-point implementation truncates after each expectation or discount, so a positive one-unit continuation can become zero. The relative bound covers the exact-arithmetic forecast only. The dispatcher and future queue arrivals define a larger online decision problem.

### Equal-information separation at 12 devices

All devices offer one frame together and have the same initial information. All local labels are wrong. Exactly two uniformly hidden frames require four bits. Two bits suffice for the other ten. The heavy model on the two-bit prefix supplies the same potential label as the two-bit fast model. Four or eight bits supply the correct label on all frames. Radio capacity first fits twelve base grants and later fits two residuals. The late window begins after three four-member compatible batches could have completed. Every policy sees the same windows, deadlines and singleton bounds. A four-member batch takes one singleton plus three quarter-singleton increments. These are the explicit assumptions of the witness.

The progressive dispatcher completes the three base batches, identifies the two frames that require more detail from their observed prefix margins and transmits exactly two residuals. The final two-member batch meets the deadline. The appendix verifier checks this schedule and counts all hidden pair placements. For a one-shot controller, early rich requests consume two grant units, while early compact requests consume one. Even revealing the entire hard pair for free at the late window, early compact choices cannot be revised. Enumerating each feasible number of early rich and compact requests yields an exact upper bound below twelve. A state-aware singleton controller has insufficient accelerator time for twelve sequential predictions even with free airtime. The proof uses added airtime and batching slack under this fixed episode. Sparse or faded workloads can favor an immediate draft or a one-shot rich packet. The final report gives the signed comparisons on replay. [Executable witness](../scripts/rescue_witness.py) · [Theorem checks](../results/theorem_checks.json) · [Full causal frontier](../results/rescue_frontier.json)


The executable calendar also charges epoch broadcasts and 400 µs of serial setup per slice, exercises one-use rotating grants, and compares each launch with the native dispatcher. Both windows use an instantaneous rate of one byte per microsecond while open. The replay records the base-stage margins of 48 for the two hard frames and 224 for the rest when each batch completes. The late window admits a residual only after those observations. Direct eight-bit upload is dominated by four-bit upload on the declared one-shot menu because both produce the same label and the eight-bit packet is larger. Waiving energy relaxes the one-shot bound. The charged calendar still completes all 12 predictions in every world by 287.816 ms, giving 12.184 ms of deadline slack. [All 66 charged calendars](../results/rescue_witness.json)
