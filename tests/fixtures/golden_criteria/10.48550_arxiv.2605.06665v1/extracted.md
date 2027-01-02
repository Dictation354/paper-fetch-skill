---
title: "UniPool: A Globally Shared Expert Pool for Mixture-of-Experts"
authors: "Minbin Huang, Han Shi, Chuanyang Zheng, Yimeng Wu, Guoxuan Chen, Xingtong Yu, Yichun Yin, Hong Cheng"
journal: "arXiv"
doi: "10.48550/arxiv.2605.06665v1"
publication_dates: [{"kind": "unspecified", "value": "2026-05-07", "source": "arxiv:watermark"}]
source: "arxiv_html"
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 16169
---

# UniPool: A Globally Shared Expert Pool for Mixture-of-Experts

## Author notes

Minbin Huang Han Shi Chuanyang Zheng Yimeng Wu:

Affiliation: The Chinese University of Hong Kong

Affiliation: Huawei Technologies

## Author notes

Guoxuan Chen Xingtong Yu Yichun Yin Hong Cheng:

Affiliation: The Chinese University of Hong Kong

Affiliation: Huawei Technologies

Affiliation: The University of Hong Kong

## Abstract

Modern Mixture-of-Experts (MoE) \[[22](https://arxiv.org/html/2605.06665v1#bib.bib1), [42](https://arxiv.org/html/2605.06665v1#bib.bib3)\] architectures allocate expert capacity through a rigid per-layer rule: each transformer layer owns a separate expert set. This convention couples depth scaling with linear expert-parameter growth and assumes that every layer needs isolated expert capacity. However, recent analyses and our routing probe challenge this allocation rule: replacing a deeper layer’s learned top-$k$ router with uniform random routing drops downstream accuracy by only 1.0–1.6 points across multiple production MoE models. Motivated by this redundancy, we propose UniPool, an MoE architecture that treats expert capacity as a global architectural budget by replacing per-layer expert ownership with a single shared pool accessed by independent per-layer routers. To enable stable and balanced training under sharing, we introduce a pool-level auxiliary loss that balances expert utilization across the entire pool, and adopt NormRouter to provide sparse and scale-stable routing into the shared expert pool. Across five LLaMA-architecture model scales (182M, 469M, 650M, 830M, and 978M parameters) trained on 30B tokens from the Pile, UniPool consistently improves validation loss and perplexity over the matched vanilla MoE baselines. Across these scales, UniPool reduces validation loss by up to 0.0386 relative to vanilla MoE. Beyond raw loss improvement, our results identify pool size as an explicit depth-scaling hyperparameter: reduced-pool UniPool variants using only 41.6%–66.7% of the vanilla expert-parameter budget match or outperform layer-wise MoE at the tested scales. This shows that, under a shared-pool design, expert parameters need not grow linearly with depth; they can grow sublinearly while remaining more efficient and effective than vanilla MoE. Further analysis shows that UniPool’s benefits compose with finer-grained expert decomposition. The code is open-sourced at [https://github.com/Centaurus-Alpha/UniPool](https://github.com/Centaurus-Alpha/UniPool).

## 1 Introduction

Mixture-of-Experts (MoE) models have become a mainstream technique for scaling large language models (LLMs), enabling substantial parameter growth while maintaining nearly constant per-token computation \[[22](https://arxiv.org/html/2605.06665v1#bib.bib1), [42](https://arxiv.org/html/2605.06665v1#bib.bib3), [28](https://arxiv.org/html/2605.06665v1#bib.bib4), [11](https://arxiv.org/html/2605.06665v1#bib.bib2)\]. Conventional MoE design follows a rigid expert-budget allocation rule: each transformer layer owns its own set of expert FFNs, and a layer-specific router selects a sparse subset of those private experts for each token. This design, widely adopted in state-of-the-art MoE systems \[[23](https://arxiv.org/html/2605.06665v1#bib.bib5), [8](https://arxiv.org/html/2605.06665v1#bib.bib7), [9](https://arxiv.org/html/2605.06665v1#bib.bib8), [7](https://arxiv.org/html/2605.06665v1#bib.bib6)\], hard-codes a linear relationship between transformer depth and total expert parameters: adding layers necessarily allocates new private expert capacity.

![Figure 1](acquisition/asset-evidence-2026-09-18/d531deeb6f4dbf847b.svg)

**Figure 1:** **UniPool** **overview.** Vanilla MoE allocates a private expert set to each transformer layer, tying expert parameters to depth and preventing cross-layer reuse. UniPool replaces layer-private ownership with a single global expert pool while keeping independent per-layer routers. Pool-level balancing aggregates utilization over the shared pool, preventing globally unused experts without forcing every layer to use every expert.

Despite its widespread adoption, this allocation rule can be wasteful: *experts at different layers cannot be shared or reused*, even when they learn similar transformations. Section [3](https://arxiv.org/html/2605.06665v1#S3) synthesizes recent analyses of within-layer expert redundancy with our own routing-randomization probe on three production MoE models, where replacing the learned router in a single deep-half MoE layer with uniform random assignment drops downstream accuracy by only $1.0$–$1.6$ points. These observations suggest that standard MoE training may duplicate expert functions across layer-private budgets rather than allocating expert capacity where it is most useful. This raises a fundamental question: *can expert capacity be treated as a global architectural budget shared across depth, while preserving layer-specific routing?* In this work, we propose **UniPool** (<strong>Uni</strong>fied Expert **Pool**), a MoE architecture with a globally shared expert pool, as illustrated in Fig. [1](https://arxiv.org/html/2605.06665v1#S1.F1). This is non-trivial due to two key challenges.

First, **what is the right load-balancing objective when expert ownership becomes global?** In standard MoE \[[23](https://arxiv.org/html/2605.06665v1#bib.bib5), [7](https://arxiv.org/html/2605.06665v1#bib.bib6)\], auxiliary losses are applied independently at each layer to avoid *dead experts*: if a layer-private expert receives no tokens, its parameters are wasted. Under a shared pool, this layer-local notion of deadness is no longer aligned with where parameters are actually allocated. An expert unused by one layer may be frequently selected by other layers, so forcing every layer to use every shared expert conflicts with the goal of cross-layer reuse and layer-specific routing. We introduce a **pool-level auxiliary loss** that balances utilization at the granularity where parameters are actually owned: the global expert pool. Instead of computing utilization statistics independently for each layer, we aggregate token-to-expert assignments across layers and apply a single objective over the shared pool. This design prevents globally dead experts while allowing different layers to specialize on different subsets of experts.

Second, **how to maintain stable and effective routing into a global expert budget?** Conventional softmax-based routers are designed for layer-specific experts. In UniPool, routers at different depths all select from the same larger expert pool, so layer-dependent logit scales can translate into inconsistent routing sharpness and unstable competition among shared experts. We therefore adopt **NormRouter** \[[62](https://arxiv.org/html/2605.06665v1#bib.bib37)\], which replaces softmax gating with an L2-normalize-then-ReLU \[[34](https://arxiv.org/html/2605.06665v1#bib.bib62)\] scoring function combined with a learnable scaling factor. This formulation is well matched to shared-pool routing: normalization makes scores less sensitive to layer-specific hidden-state scale, ReLU induces sparse competition over the large pool, and the learnable scale lets each router adjust routing strength during training.

In summary, our contributions are as follows:

- **Redundancy in layer-wise experts.** We identify per-layer expert ownership as a rigid MoE allocation rule that ties expert parameters linearly to depth, and show through a routing-randomization probe that deeper layer-private experts can be substantially redundant.
- **A global expert pool.** We propose UniPool, which replaces layer-private expert sets with a single shared expert pool accessed by independent per-layer routers, enabling cross-layer expert reuse while preserving layer-specific routing.
- **Pool-level balancing and routing.** We introduce a pool-level auxiliary loss and adopt NormRouter as a co-design for shared-pool MoE, balancing utilization over the shared pool while providing sparse, scale-stable routing that is well suited to a larger expert pool.
- **Sublinear expert scaling.** Across five model scales trained on 30B tokens, UniPool consistently improves over vanilla MoE; reduced-pool variants using only 41.6%–66.7% of the vanilla expert-parameter budget match or outperform layer-wise MoE.

## 2 Related Work

#### Sparse MoE and scaling.

The modern MoE paradigm for language models was established by sparsely gated expert layers \[[42](https://arxiv.org/html/2605.06665v1#bib.bib3)\], then scaled through top-1 routing in Switch Transformer \[[11](https://arxiv.org/html/2605.06665v1#bib.bib2)\], expert-parallel distributed training in GShard \[[28](https://arxiv.org/html/2605.06665v1#bib.bib4)\], and stability improvements such as ST-MoE’s router z-loss \[[66](https://arxiv.org/html/2605.06665v1#bib.bib13)\]. Recent large-scale systems including Mixtral \[[23](https://arxiv.org/html/2605.06665v1#bib.bib5)\] and the DeepSeek series \[[7](https://arxiv.org/html/2605.06665v1#bib.bib6), [8](https://arxiv.org/html/2605.06665v1#bib.bib7), [9](https://arxiv.org/html/2605.06665v1#bib.bib8)\] further show that sparse expert capacity is an effective way to scale language models. Complementary work studies expert granularity and scaling laws, finding that a larger number of smaller experts can improve performance when paired with appropriate routing \[[25](https://arxiv.org/html/2605.06665v1#bib.bib16)\], with extreme variants considering up to a million experts \[[17](https://arxiv.org/html/2605.06665v1#bib.bib21)\]. These works largely retain per-layer expert ownership; UniPool instead studies whether expert capacity can be reused across depth through a global shared pool.

#### Routing and load balancing.

Effective MoE training depends on routing mechanisms that select useful experts while keeping utilization balanced. The standard approach uses softmax routing with the Switch auxiliary loss, which penalizes correlation between per-expert token fractions and routing probabilities within each layer \[[11](https://arxiv.org/html/2605.06665v1#bib.bib2)\]. Other routing designs enforce or encourage balance through expert choice \[[64](https://arxiv.org/html/2605.06665v1#bib.bib20)\], linear assignment in BASE layers \[[29](https://arxiv.org/html/2605.06665v1#bib.bib18)\], deterministic hash routing \[[40](https://arxiv.org/html/2605.06665v1#bib.bib19)\], sigmoid gating \[[9](https://arxiv.org/html/2605.06665v1#bib.bib8)\], or ReLU-based sparse routing \[[32](https://arxiv.org/html/2605.06665v1#bib.bib30)\]. UniPool addresses a different balancing regime: once experts are shared across layers, dead-expert prevention should be defined over the global pool rather than within every layer, so we combine a pool-level auxiliary loss with NormRouter’s L2-normalized ReLU scores.

#### Parameter sharing and expert reuse.

Cross-layer parameter sharing has been explored as a way to improve parameter efficiency in Transformers, including Universal Transformers \[[10](https://arxiv.org/html/2605.06665v1#bib.bib10)\] and ALBERT \[[27](https://arxiv.org/html/2605.06665v1#bib.bib11)\]. Those models share broad parameters across depth, whereas UniPool applies sharing selectively to MoE expert FFNs while retaining layer-specific attention blocks and routers. A closer line of work, MoEUT \[[6](https://arxiv.org/html/2605.06665v1#bib.bib66)\], cyclically repeats a small group of shared transformer blocks across depth with per-layer entropy balancing; UniPool instead shares only the FFN experts as a single global pool, leaves routers and attention per-layer, and balances utilization at the pool level. This targeted sharing matches the structure of sparse MoE models: expert FFNs constitute a large fraction of stored parameters, but routers at different depths can still learn distinct token-to-expert policies.

## 3 Motivating Observation: Expert Redundancy in Deep MoE Layers

Recent analyses of trained MoEs document substantial within-layer expert redundancy from multiple angles: same-layer expert weight matrices in Qwen and DeepSeek MoEs share a dominant subspace with pairwise cosine similarity above $0.9$ \[[20](https://arxiv.org/html/2605.06665v1#bib.bib40)\], tokens re-routed to the most-similar same-layer expert preserve accuracy with up to $2{\times}$ decoding speedup on Qwen1.5-MoE, DeepSeek-V2-Lite, Qwen3-30B-A3B, and OLMoE \[[54](https://arxiv.org/html/2605.06665v1#bib.bib39)\], and pruning roughly half the experts in Mixtral 8$\times$7B costs only $\sim$8% relative quality, with the strongest intra-layer similarity concentrated in deep layers \[[1](https://arxiv.org/html/2605.06665v1#bib.bib41)\]. These works characterize redundancy in expert *parameters* and *outputs*, but treat it as a target for post-hoc compression while keeping per-layer expert ownership intact. We complement this picture by probing the *router* itself: if a deep layer’s experts carry distinct specializations, randomizing the routing decision should noticeably hurt accuracy. On three production MoEs (Qwen1.5-MoE, DeepSeek-V2-Lite, Qwen3-30B-A3B) we replace the learned top-$k$ router in a single deep-half MoE layer with uniform random assignment, sweep the intervention over every deep-half layer, and report the average downstream accuracy in Table [1](https://arxiv.org/html/2605.06665v1#S3.T1), where Top-K denotes the original learned router and Random the single-layer deep-half randomization.

**Table 1:** Routing redundancy under single-layer randomization in production MoE models. Accuracy (%) is reported on five downstream benchmarks. Top-K: original learned top-$k$ routing; Random: mean accuracy after randomizing one deep-half MoE layer at a time and averaging across layers. Avg is the unweighted mean, with drops measured relative to Top-K.

<table>
<thead>
<tr><th><strong>Model</strong></th><th><strong>Routing</strong></th><th><strong>ARC-E</strong></th><th><strong>ARC-C</strong></th><th><strong>PIQA</strong></th><th><strong>HellaSwag</strong></th><th><strong>WinoGrande</strong></th><th><strong>Avg</strong></th></tr>
<tr><th colspan="8"><em>Production MoE models</em></th></tr>
</thead>
<tbody>
<tr><th rowspan="2">Qwen1.5-MoE</th><th>Top-K</th><td>69.23</td><td>44.20</td><td>80.47</td><td>77.30</td><td>68.43</td><td>67.92</td></tr>
<tr><th>Random</th><td>66.76</td><td>42.19</td><td>79.07</td><td>76.08</td><td>67.34</td><td>66.29 ($-1.6$)</td></tr>
<tr><th rowspan="2">DeepSeek-V2-Lite</th><th>Top-K</th><td>58.59</td><td>33.02</td><td>67.57</td><td>56.82</td><td>54.93</td><td>54.19</td></tr>
<tr><th>Random</th><td>57.23</td><td>32.08</td><td>65.88</td><td>55.41</td><td>54.57</td><td>53.03 ($-1.2$)</td></tr>
<tr><th rowspan="2">Qwen3-30B-A3B</th><th>Top-K</th><td>79.50</td><td>55.97</td><td>80.79</td><td>77.70</td><td>71.11</td><td>73.02</td></tr>
<tr><th>Random</th><td>78.67</td><td>54.98</td><td>79.71</td><td>76.85</td><td>70.10</td><td>72.06 ($-1.0$)</td></tr>
</tbody>
</table>

**The drop is only $1.0$–$1.6$ points across all three models**: the choice among same-layer experts carries limited local information at depth, indicating that the per-layer router is not committing to a sharp functional partition over its private expert set. This routing observation aligns with the parameter- and output-level evidence above: same-layer expert parameters and outputs are highly similar \[[20](https://arxiv.org/html/2605.06665v1#bib.bib40), [54](https://arxiv.org/html/2605.06665v1#bib.bib39), [1](https://arxiv.org/html/2605.06665v1#bib.bib41)\] with the strongest similarity in deep layers \[[1](https://arxiv.org/html/2605.06665v1#bib.bib41)\], and the router that selects among them adds little task-level signal at those depths (Table [1](https://arxiv.org/html/2605.06665v1#S3.T1)). Together, these signals suggest that strict per-layer ownership encourages every block to independently rediscover similar transformations from a thin gradient signal, producing the deep-layer redundancy that pruning and similar-expert re-routing methods then remove post hoc—addressing the symptom rather than the cause. The structural alternative is to drop the ownership constraint entirely and route every layer into a single shared pool of experts: each expert then accumulates gradients from $L$ layers rather than one, depth-induced redundancy is converted into architectural reuse instead of being trimmed away after training, and the total expert-parameter count decouples from depth. We return to this question empirically in Section [6.1](https://arxiv.org/html/2605.06665v1#S6.SS1), where the same routing-randomization probe applied to our own UniPool models shows a substantially larger drop than on vanilla MoE—consistent with the view that sharing actively breaks the redundancy that single-layer randomization fails to disrupt; Appendix Table [11](https://arxiv.org/html/2605.06665v1#A6.T11) reports per-task results.

## 4 Method

We describe the three components of UniPool: the shared expert pool architecture (Section [4.1](https://arxiv.org/html/2605.06665v1#S4.SS1)), the pool-level auxiliary loss (Section [4.2](https://arxiv.org/html/2605.06665v1#S4.SS2)), and our use of NormRouter for shared-pool routing (Section [4.3](https://arxiv.org/html/2605.06665v1#S4.SS3)).

### 4.1 Global Shared Expert Pool

In a standard MoE transformer with $L$ layers and $E$ experts per layer, each layer $l$ maintains its own set of expert FFNs $\{e_{l,1},\ldots,e_{l,E}\}$ and a router $r_{l}$. The FFN output at layer $l$ for token $x$ is:

$$
\begin{aligned}
\text{FFN}_{l}(x)=\sum_{i\in\text{Top-}k(r_{l}(x))}\;g_{l,i}(x)\cdot e_{l,i}(x),
\end{aligned}\tag{1}
$$

where $g_{l,i}(x)$ is the gating weight assigned by router $r_{l}$ to expert $i$ for token $x$.

In UniPool, we replace the $L$ separate expert sets with a single *global shared pool* $\mathcal{E}=\{e_{1},\ldots,e_{M}\}$ of $M$ expert FFNs. Each layer retains its own router $r_{l}$, which routes tokens into this shared pool:

$$
\begin{aligned}
\text{FFN}_{l}(x)=\sum_{i\in\text{Top-}k(r_{l}(x))}\;g_{l,i}(x)\cdot e_{i}(x).
\end{aligned}\tag{2}
$$

The key difference from Eq. ([1](https://arxiv.org/html/2605.06665v1#S4.E1)) is that *expert parameters are shared*: $e_{i}$ in Eq. ([2](https://arxiv.org/html/2605.06665v1#S4.E2)) is the same module regardless of which layer $l$ invokes it. Routers $r_{l}$ remain per-layer because different depths in the residual stream require different routing patterns, even though the underlying expert computations are shared. The pool size $M$ is a configuration choice; in the main experiments it is set to match the vanilla MoE expert-parameter budget while preserving dense-equivalent active FFN compute (Section [5.1](https://arxiv.org/html/2605.06665v1#S5.SS1)).

### 4.2 Pool-Level Auxiliary Loss

#### Mismatch of per-layer auxiliary loss under sharing.

The standard Switch Transformer auxiliary loss \[[11](https://arxiv.org/html/2605.06665v1#bib.bib2)\] for a single layer $l$ is:

$$
\begin{aligned}
\mathcal{L}_{\text{aux}}^{(l)}=\alpha\cdot E\cdot\sum_{i=1}^{E}f_{i}^{(l)}\cdot P_{i}^{(l)},
\end{aligned}\tag{3}
$$

where $f_{i}^{(l)}$ is the fraction of tokens dispatched to expert $i$ and $P_{i}^{(l)}$ is the mean routing probability for expert $i$, both within layer $l$. In layer-private MoE, this layer-local objective matches the parameter ownership structure: a dead expert within layer $l$ means that layer’s private expert parameters are unused. Under a shared pool, however, expert parameters are owned globally rather than by a single layer. An expert that is unused by layer $l$ may be frequently used by other layers, so treating it as dead within layer $l$ violates the original purpose of load balancing and unnecessarily forces every layer to spread traffic over the entire pool. The appropriate dead-expert criterion is therefore global pool utilization, not per-layer utilization.

#### Pool auxiliary loss.

For a shared pool of $M$ experts, we define the *global average* token fraction across all $L$ sharing layers:

$$
\begin{aligned}
\overline{f}_{i}=\frac{1}{L}\sum_{l=1}^{L}f_{i}^{(l)},
\end{aligned}\tag{4}
$$

and the pool-level loss as:

$$
\begin{aligned}
\mathcal{L}_{\text{pool}}=\alpha_{\text{pool}}\cdot M\cdot\sum_{i=1}^{M}\overline{f}_{i}\cdot\overline{P}_{i},
\end{aligned}\tag{5}
$$

where $\overline{P}_{i}=\frac{1}{L}\sum_{l}P_{i}^{(l)}$ is the global average routing probability. Because $\overline{f}_{i}$ is the same for all layers, the pool loss decomposes into per-layer contributions that can be computed independently:

$$
\begin{aligned}
\mathcal{L}_{\text{pool}}=\frac{1}{L}\sum_{l=1}^{L}\alpha_{\text{pool}}\cdot M\cdot\sum_{i=1}^{M}\overline{f}_{i}\cdot P_{i}^{(l)}.
\end{aligned}\tag{6}
$$

In practice, we compute the global token-distribution statistic one micro-batch behind to avoid cross-layer tensor dependencies while retaining the decomposed objective; Appendix [G](https://arxiv.org/html/2605.06665v1#A7) gives the implementation details.

### 4.3 NormRouter

Standard MoE routers compute gating weights via softmax over logits $z=Wh$, where $W\in\mathbb{R}^{E\times d}$ and $h\in\mathbb{R}^{d}$ is the token hidden state. We adopt NormRouter (KERN) \[[62](https://arxiv.org/html/2605.06665v1#bib.bib37)\] in place of softmax routing, computing scores as:

$$
\begin{aligned}
s_{i}=\sigma\cdot c\cdot\max\!\left(0,\;\frac{z_{i}}{\|z\|_{2}+\epsilon}\right),
\end{aligned}\tag{7}
$$

where $\sigma$ is a learnable scalar (initialized to 1), $c$ is a fixed constant determined by Monte Carlo estimation (Appendix [H](https://arxiv.org/html/2605.06665v1#A8)), and $\epsilon$ is a small constant for numerical stability.

#### Score function properties.

The L2 normalization ensures that score magnitudes are bounded regardless of the input scale. This is particularly useful in UniPool because routers at different depths all select from the same large expert pool, while their hidden-state norms and logit scales can differ substantially. Softmax routing can make such scale differences translate into inconsistent routing sharpness across layers; NormRouter instead makes routing depend primarily on the logit direction, with the learnable scale $\sigma$ absorbing the desired magnitude. The ReLU activation produces naturally sparse scores—roughly half of the experts receive zero score for any given token—which sharpens the routing distribution without requiring explicit sparsification. The fixed constant $c$ calibrates the initial top-$k$ score scale so that selected routing scores have approximately unit magnitude; Appendix [H](https://arxiv.org/html/2605.06665v1#A8) gives the expectation and sampling procedure.

#### Top-$k$ selection and auxiliary losses.

After computing scores via Eq. ([7](https://arxiv.org/html/2605.06665v1#S4.E7)), top-$k$ experts are selected based on the highest scores. The NormRouter is fully compatible with both the standard per-layer auxiliary loss and our pool-level auxiliary loss, which operate on the routing scores $s_{i}$ in place of the softmax probabilities.

## 5 Experiments

### 5.1 Experimental Setup

<table>
<thead>
<tr><th><strong>Scale</strong></th><th><strong>Arch.</strong></th><th><strong>Method</strong></th><th><strong>Loss</strong> $\downarrow$</th><th><strong>PPL</strong> $\downarrow$</th></tr>
</thead>
<tbody>
<tr><td rowspan="3">182M</td><td rowspan="3">12/768</td><td>Dense</td><td>2.042</td><td>7.708</td></tr>
<tr><td>Vanilla MoE</td><td>1.9317</td><td>6.9012</td></tr>
<tr><td>UniPool</td><td><strong>1.9029</strong></td><td><strong>6.7058</strong></td></tr>
<tr><td rowspan="3">469M</td><td rowspan="3">24/1024</td><td>Dense</td><td>1.886</td><td>6.593</td></tr>
<tr><td>Vanilla MoE</td><td>1.7982</td><td>6.0388</td></tr>
<tr><td>UniPool</td><td><strong>1.7636</strong></td><td><strong>5.8334</strong></td></tr>
<tr><td rowspan="3">650M</td><td rowspan="3">36/1024</td><td>Dense</td><td>1.8318</td><td>6.2453</td></tr>
<tr><td>Vanilla MoE</td><td>1.7568</td><td>5.7940</td></tr>
<tr><td>UniPool</td><td><strong>1.7260</strong></td><td><strong>5.6186</strong></td></tr>
<tr><td rowspan="3">830M</td><td rowspan="3">48/1024</td><td>Dense</td><td>1.8032</td><td>6.0694</td></tr>
<tr><td>Vanilla MoE</td><td>1.7309</td><td>5.6458</td></tr>
<tr><td>UniPool</td><td><strong>1.6923</strong></td><td><strong>5.4320</strong></td></tr>
<tr><td rowspan="3">978M</td><td rowspan="3">24/1536</td><td>Dense</td><td>1.822</td><td>6.184</td></tr>
<tr><td>Vanilla MoE</td><td>1.7171</td><td>5.5683</td></tr>
<tr><td>UniPool</td><td><strong>1.6999</strong></td><td><strong>5.4736</strong></td></tr>
</tbody>
</table>

<br>

**Table 2:** Main results after 30B training tokens under the default 8E/top-1 MoE configuration.

![Figure 2](acquisition/asset-evidence-2026-09-18/c4a3f9db641cdf25fe.svg)

**(a)**

![Figure 2](acquisition/asset-evidence-2026-09-18/05c0442a98b884663b.svg)

**(b)**

**Figure 2:** Efficiency and granularity sweeps for UniPool.

#### Model architecture.

We use LLaMA-style transformer backbones \[[49](https://arxiv.org/html/2605.06665v1#bib.bib12)\] and evaluate five active-parameter scales from 182M to 978M. Full architectural details, including layer counts, hidden sizes, attention heads, and FFN dimensions, are provided in Table [6](https://arxiv.org/html/2605.06665v1#A2.T6) (Appendix [B](https://arxiv.org/html/2605.06665v1#A2)).

#### MoE configurations and parameter matching.

The vanilla MoE baseline uses 8 private expert FFNs per layer with top-1 softmax routing. UniPool replaces these private layer-wise experts with a single global pool of $M=8L$ shared experts while preserving top-1 active expert computation per layer. Thus vanilla MoE and UniPool are matched in total expert FFNs and per-token expert FLOPs; the comparison isolates expert ownership, routing, and balancing rather than changing active compute. Unless otherwise stated, vanilla MoE uses the standard per-layer auxiliary loss, while UniPool uses the pool-level auxiliary loss and NormRouter. Table [7](https://arxiv.org/html/2605.06665v1#A2.T7) (Appendix [B](https://arxiv.org/html/2605.06665v1#A2)) gives the full configuration comparison.

#### Implementation and Training details

We implement UniPool in Megatron-LM \[[45](https://arxiv.org/html/2605.06665v1#bib.bib14)\] by instantiating the expert pool once and reusing the same `experts` module across MoE layers, while keeping routers layer-specific. All models are trained on the Pile dataset \[[15](https://arxiv.org/html/2605.06665v1#bib.bib27)\] for 60,000 iterations with batch size 512 and sequence length 1,024, totaling approximately 30B tokens. We use AdamW \[[31](https://arxiv.org/html/2605.06665v1#bib.bib26)\] with a cosine learning-rate schedule and bf16 Megatron-LM training \[[45](https://arxiv.org/html/2605.06665v1#bib.bib14)\]; Appendix [D](https://arxiv.org/html/2605.06665v1#A4) reports the complete optimizer and systems settings. For variance checks, the 182M main results are averaged over three random seeds, while larger-scale results use one run per configuration due to training cost.

#### Expert-size scaling experiment.

To test whether UniPool composes with finer expert granularity, we run an additional granularity sweep based on 182M model over 16E/top-2 and 32E/top-4 MoE configurations. These settings change total and active expert parameters, so they are analyzed separately from the matched main comparisons.

### 5.2 Main Results: UniPool vs. Vanilla MoE

**Table 3:** Zero-shot downstream evaluation (accuracy %). The top block reports default 8E/top-1 results across model scales; the bottom block reports expert-granularity sweeps on the 182M backbone. **Bold** marks the better method; “Avg” is the unweighted mean.

<table>
<tbody>
<tr><td><strong>Setting</strong></td><td><strong>Scale</strong></td><td><strong>Method</strong></td><td><strong>ARC-E</strong> $\uparrow$</td><td><strong>ARC-C</strong> $\uparrow$</td><td><strong>PIQA</strong> $\uparrow$</td><td><strong>HellaSwag</strong> $\uparrow$</td><td><strong>WinoGrande</strong> $\uparrow$</td><td><strong>LAMBADA</strong> $\uparrow$</td><td><strong>RACE</strong> $\uparrow$</td><td><strong>Avg</strong> $\uparrow$</td></tr>
<tr><td colspan="11"><em>Main scales (default 8E / top-1 MoE)</em></td></tr>
<tr><td rowspan="2">8E / top-1</td><td rowspan="2">182M</td><td>Vanilla MoE</td><td>45.71</td><td>19.97</td><td>63.11</td><td>29.98</td><td><strong>50.99</strong></td><td>32.78</td><td>28.61</td><td>38.74</td></tr>
<tr><td>UniPool</td><td><strong>46.72</strong></td><td><strong>20.48</strong></td><td><strong>64.36</strong></td><td><strong>30.66</strong></td><td><strong>50.99</strong></td><td><strong>34.56</strong></td><td><strong>29.47</strong></td><td><strong>39.61</strong></td></tr>
<tr><td rowspan="2">8E / top-1</td><td rowspan="2">469M</td><td>Vanilla MoE</td><td>50.51</td><td>21.08</td><td>66.32</td><td>32.72</td><td>51.14</td><td>40.21</td><td>29.38</td><td>41.62</td></tr>
<tr><td>UniPool</td><td><strong>53.16</strong></td><td><strong>21.42</strong></td><td><strong>67.30</strong></td><td><strong>33.90</strong></td><td><strong>52.72</strong></td><td><strong>42.19</strong></td><td><strong>31.10</strong></td><td><strong>43.11</strong></td></tr>
<tr><td rowspan="2">8E / top-1</td><td rowspan="2">650M</td><td>Vanilla MoE</td><td>51.94</td><td>21.25</td><td>67.03</td><td>34.53</td><td><strong>53.04</strong></td><td>43.74</td><td>29.76</td><td>43.04</td></tr>
<tr><td>UniPool</td><td><strong>52.02</strong></td><td><strong>22.61</strong></td><td><strong>67.90</strong></td><td><strong>35.55</strong></td><td>52.49</td><td><strong>44.28</strong></td><td><strong>31.67</strong></td><td><strong>43.79</strong></td></tr>
<tr><td rowspan="2">8E / top-1</td><td rowspan="2">830M</td><td>Vanilla MoE</td><td>52.53</td><td>23.89</td><td><strong>68.93</strong></td><td>35.36</td><td>52.33</td><td>43.14</td><td>30.53</td><td>43.82</td></tr>
<tr><td>UniPool</td><td><strong>56.57</strong></td><td><strong>25.00</strong></td><td>68.77</td><td><strong>36.90</strong></td><td><strong>52.49</strong></td><td><strong>47.37</strong></td><td><strong>32.63</strong></td><td><strong>45.67</strong></td></tr>
<tr><td rowspan="2">8E / top-1</td><td rowspan="2">978M</td><td>Vanilla MoE</td><td>53.24</td><td><strong>23.21</strong></td><td>68.01</td><td>35.83</td><td>52.01</td><td>44.63</td><td><strong>30.43</strong></td><td>43.91</td></tr>
<tr><td>UniPool</td><td><strong>54.34</strong></td><td>22.27</td><td><strong>69.21</strong></td><td><strong>36.19</strong></td><td><strong>52.17</strong></td><td><strong>44.94</strong></td><td>29.38</td><td><strong>44.07</strong></td></tr>
<tr><td colspan="11"><em>Expert-granularity sweep at 182M</em></td></tr>
<tr><td rowspan="2">16E / top-2</td><td rowspan="2">182M</td><td>Vanilla MoE</td><td>48.82</td><td><strong>21.59</strong></td><td>65.07</td><td>31.83</td><td>49.72</td><td>36.48</td><td>28.80</td><td>40.33</td></tr>
<tr><td>UniPool</td><td><strong>49.24</strong></td><td>20.22</td><td><strong>65.45</strong></td><td><strong>32.33</strong></td><td><strong>54.22</strong></td><td><strong>37.86</strong></td><td><strong>29.19</strong></td><td><strong>41.22</strong></td></tr>
<tr><td rowspan="2">32E / top-4</td><td rowspan="2">182M</td><td>Vanilla MoE</td><td>50.08</td><td>21.08</td><td>66.43</td><td>32.91</td><td><strong>51.54</strong></td><td>39.41</td><td>29.00</td><td>41.49</td></tr>
<tr><td>UniPool</td><td><strong>52.44</strong></td><td><strong>22.27</strong></td><td><strong>67.41</strong></td><td><strong>34.32</strong></td><td>50.51</td><td><strong>40.77</strong></td><td><strong>30.62</strong></td><td><strong>42.62</strong></td></tr>
</tbody>
</table>

Table [2](https://arxiv.org/html/2605.06665v1#S5.T2) reports the validation loss and perplexity for the dense baseline, vanilla MoE, and UniPool at five model scales. UniPool consistently outperforms both baselines across all scales.

#### Consistent improvement across scales.

The improvement from UniPool over vanilla MoE is consistent at all five scales, with validation loss reductions of 0.0288 (182M), 0.0346 (469M), 0.0308 (650M), 0.0386 (830M), and 0.0172 (978M). Both MoE methods substantially outperform the dense baseline (e.g., 1.9029 vs. 2.042 at 182M), confirming that sparse expert routing is effective, and UniPool further widens this gap by making better use of the shared expert capacity. The 830M/978M pair is especially informative because it changes the architecture shape rather than only the nominal scale. The 978M model allocates capacity primarily to width (24 layers, hidden size 1536), whereas the 830M model uses a deeper stack (48 layers, hidden size 1024) with fewer active parameters and fewer stored UniPool parameters.<sup>1</sup> UniPool achieves both its largest loss reduction over vanilla MoE in the deeper 830M model ($-0.0386$) and a lower absolute validation loss than the wider 978M UniPool model (1.6923 vs. 1.6999), despite the latter having a larger active and stored parameter budget. This supports a budget-allocation view of shared-pool MoE: for this architecture family, allocating capacity toward depth and reusable expert pools can be more effective than allocating it primarily to width, because additional layers create more sites that can reuse the global expert pool. Under this view, the smaller 978M gap is expected rather than contradictory; it suggests that UniPool’s marginal gain is strongest when the architecture exposes more cross-layer expert-reuse opportunities, not merely when the total parameter count increases.

## Notes

<sup>1</sup>   Appendix Table [6](https://arxiv.org/html/2605.06665v1#A2.T6) reports the stored UniPool parameter counts: 5.081B/5.742B for the 830M/978M configurations.

#### Total-parameter efficiency: matching the baseline with a smaller pool.

Figure [2](https://arxiv.org/html/2605.06665v1#S5.F2)(a) plots validation-loss change against the fraction of vanilla expert parameters retained in the shared pool. The key pattern is that UniPool can beat the layer-private baseline before reaching the matched expert budget: the smallest winning pools use $66.7\%$ of vanilla expert parameters at 182M, $50\%$ at 469M and 650M, and $41.6\%$ at 830M. Thus, under the same top-1 active expert compute, pool size becomes a practical depth-scaling knob rather than forcing expert parameters to grow linearly with the number of layers.

We further test whether the shared pool can be shrunk below the matched vanilla budget by training reduced-pool UniPool variants at 182M ($M{=}64,\,48$; $66.7\%/50\%$ of the matched expert parameters), 469M ($M{=}128,\,96,\,64$; $66.7\%/50\%/33.3\%$), 650M ($M{=}144,\,128,\,96$; $50\%/44.4\%/33.3\%$), and 830M ($M{=}160,\,128$; $41.6\%/33.3\%$), keeping top-1 routing so active parameters stay matched. Figure [2](https://arxiv.org/html/2605.06665v1#S5.F2)(a) reports validation-loss change relative to each scale’s vanilla MoE baseline. **At every tested scale, a sub-vanilla pool surpasses the layer-private baseline**: $66.7\%$ at 182M ($1.9215$ vs. $1.9317$), $50\%$ at 469M ($-0.007$) and 650M ($-0.011$), and $41.6\%$ at 830M ($-0.013$); the smallest winning fraction shrinks monotonically with depth, so deeper backbones tolerate progressively smaller shared pools. This directly tests the budget-allocation view motivated in Section [3](https://arxiv.org/html/2605.06665v1#S3): if vanilla MoE’s layer-private expert sets duplicate useful functions, then a smaller globally shared pool should be able to match or surpass the larger per-layer allocation. The reduced-pool results support this prediction, suggesting that the vanilla organization is over-provisioned at the tested scales and that sharing can turn redundant private capacity into reusable global capacity. These reduced-pool results turn pool size into an *explicit scaling hyperparameter*: at the tested scales, expert parameters can grow sublinearly with the number of layers while preserving or improving quality, freeing budget that can be reinvested into a deeper backbone or a larger pool.

#### Granularity scaling.

Figure [2](https://arxiv.org/html/2605.06665v1#S5.F2)(b) further shows that the gain composes with finer-grained MoE: at the 182M scale, UniPool outperforms the matched vanilla MoE baseline under all three configurations (8E/top-1, 16E/top-2, 32E/top-4), and both methods improve with larger expert counts, consistent with prior scaling results for fine-grained MoE \[[25](https://arxiv.org/html/2605.06665v1#bib.bib16)\].

#### Training dynamics.

The endpoint gains are also visible throughout optimization: after warmup, UniPool remains below vanilla MoE at the 182M, 469M, and 650M scales, and the sharing-scope sweep follows the same ordering as the final validation losses. Because these curves support rather than define the main result, we place them in Appendix [C](https://arxiv.org/html/2605.06665v1#A3); Appendix Figure [4](https://arxiv.org/html/2605.06665v1#A3.F4) gives the scale-wise trajectories and Appendix Figure [4(d)](https://arxiv.org/html/2605.06665v1#A3.F4.sf4) shows the sharing-scope trajectory.

### 5.3 Downstream Evaluation

To verify that the perplexity improvements translate to task-level gains, we evaluate all models on seven standard zero-shot benchmarks: ARC-Easy and ARC-Challenge \[[5](https://arxiv.org/html/2605.06665v1#bib.bib31)\], PIQA \[[2](https://arxiv.org/html/2605.06665v1#bib.bib32)\], HellaSwag \[[57](https://arxiv.org/html/2605.06665v1#bib.bib33)\], WinoGrande \[[41](https://arxiv.org/html/2605.06665v1#bib.bib44)\], LAMBADA \[[36](https://arxiv.org/html/2605.06665v1#bib.bib34)\], and RACE \[[26](https://arxiv.org/html/2605.06665v1#bib.bib36)\]. Table [3](https://arxiv.org/html/2605.06665v1#S5.T3) reports raw accuracy (`acc`) for each task.

### 5.4 Ablation Studies

To understand the contribution of each component, we conduct ablation studies at the 182M scale. For the sharing-scope variants, $G$ denotes the number of expert-pool groups across depth: $G{=}12$ recovers layer-private vanilla MoE at 12 layers, while $G{=}1$ is the fully shared UniPool pool.

Table [5](https://arxiv.org/html/2605.06665v1#S6.T5) summarizes the component ablations and sharing-scope variants. The main takeaway is that sharing requires a matched routing and balancing design: a shared pool with the original per-layer auxiliary loss underperforms vanilla MoE (1.9480 vs. 1.9317), while replacing it with the pool-level auxiliary loss improves the loss to 1.9180. Replacing the vanilla softmax router with NormRouter alone slightly worsens validation loss (1.9375 vs. 1.9317), indicating that the gains of UniPool are not explained by a stronger router in the layer-private MoE setting. We hypothesize that NormRouter is more useful when routing over a larger and effectively sparser candidate set, as in the shared-pool setting where all layers compete for the same global expert pool. The aux-free vanilla baseline reaches 1.9239, so simply loosening load balancing is not enough to match the full shared-pool design. Combining the shared pool, pool-level auxiliary loss, and NormRouter gives the best result in the table (1.9029). The sharing-scope rows further show that intermediate grouping already improves over vanilla MoE, with global sharing ($G{=}1$) performing best; the corresponding training trajectories are shown in Appendix Figure [4(d)](https://arxiv.org/html/2605.06665v1#A3.F4.sf4).

## 6 Analysis

<table>
<thead>
<tr><th><strong>Model</strong></th><th><strong>Routing</strong></th><th><strong>Avg</strong></th></tr>
</thead>
<tbody>
<tr><td rowspan="2">Vanilla MoE (469M)</td><td>Top-K</td><td>45.10</td></tr>
<tr><td>Random</td><td>43.83 ($-1.3$)</td></tr>
<tr><td rowspan="2">UniPool (469M)</td><td>Top-K</td><td>47.16</td></tr>
<tr><td>Random<sup>†</sup></td><td>43.10 ($-4.1$)</td></tr>
<tr><td rowspan="2">Vanilla MoE (978M)</td><td>Top-K</td><td>48.13</td></tr>
<tr><td>Random</td><td>46.64 ($-1.5$)</td></tr>
<tr><td rowspan="2">UniPool (978M)</td><td>Top-K</td><td>48.35</td></tr>
<tr><td>Random<sup>†</sup></td><td>44.25 ($-4.1$)</td></tr>
</tbody>
</table>

<br>

**Table 4:** Avg-only routing-randomization results on our trained models. <sup>†</sup> denotes the matched top-8 random protocol for UniPool. Full per-task values are in Appendix Table [11](https://arxiv.org/html/2605.06665v1#A6.T11).

<table>
<tbody>
<tr><th>Configuration</th><td>Loss</td><td>$\Delta$</td></tr>
<tr><th colspan="3"><em>Components and sharing endpoints</em></th></tr>
<tr><th>Vanilla MoE + softmax ($G{=}12$)</th><td>1.9317</td><td>-</td></tr>
<tr><th>Vanilla MoE + NormRouter</th><td>1.9375</td><td>+0.0058</td></tr>
<tr><th>V-MoE, sigmoid, aux-free</th><td>1.9239</td><td>-0.0078</td></tr>
<tr><th>Shared + layer aux + softmax</th><td>1.9480</td><td>+0.0163</td></tr>
<tr><th>Shared + pool aux + softmax</th><td>1.9180</td><td>-0.0137</td></tr>
<tr><th>UniPool ($G{=}1$)</th><td><strong>1.9029</strong></td><td>-0.0288</td></tr>
<tr><th colspan="3"><em>Intermediate sharing scope</em></th></tr>
<tr><th>$G{=}6$</th><td>1.9121</td><td>-0.0196</td></tr>
<tr><th>$G{=}4$</th><td>1.9099</td><td>-0.0218</td></tr>
<tr><th>$G{=}2$</th><td>1.9213</td><td>-0.0104</td></tr>
</tbody>
</table>

<br>

**Table 5:** Ablation study at 182M; $\Delta$ is relative to vanilla MoE. Endpoint rows also correspond to the $G{=}12$ and $G{=}1$ sharing-scope settings.

Beyond the main results, we provide three analytical lenses on UniPool’s behavior: a routing-randomization comparison with vanilla MoE (Section [6.1](https://arxiv.org/html/2605.06665v1#S6.SS1)), an expert-reuse and budget-allocation view of cross-layer sharing (Section [6.2](https://arxiv.org/html/2605.06665v1#S6.SS2)), and an empirical study of expert utilization and routing diversity under the shared pool (Section [6.3](https://arxiv.org/html/2605.06665v1#S6.SS3)).

### 6.1 Routing Sensitivity in Vanilla MoE vs. UniPool

Table [4](https://arxiv.org/html/2605.06665v1#S6.T4) tests whether routing decisions become more load-bearing after expert sharing. In vanilla MoE, randomizing one deep-half layer reduces average accuracy by only $1.3$/$1.5$ points at 469M/978M, matching the production-model redundancy pattern from Section [3](https://arxiv.org/html/2605.06665v1#S3). For UniPool, the cardinality-matched top-8 randomization drops average accuracy by $4.1$ points at both scales. This supports the central claim that the shared pool reduces expert substitutability: UniPool routers select reusable computations that are less interchangeable than layer-private deep experts. Full per-task values and full-pool randomization variants are reported in Appendix Table [11](https://arxiv.org/html/2605.06665v1#A6.T11).

The two routing-randomization results—the small drop on vanilla MoE in Section [3](https://arxiv.org/html/2605.06665v1#S3) and the much larger drop on UniPool below—are two sides of the same redundancy story rather than a contradiction. In a layer-private MoE, every layer trains its own expert bank from a thin per-block gradient signal, so deep-layer experts converge to similar transformations \[[20](https://arxiv.org/html/2605.06665v1#bib.bib40), [54](https://arxiv.org/html/2605.06665v1#bib.bib39), [1](https://arxiv.org/html/2605.06665v1#bib.bib41)\] and effectively lose specialization: any one of them is roughly substitutable for any other, so randomly picking among them costs little ($-1.3$/$-1.5$ on our own vanilla models). UniPool removes this slack by exposing every expert to gradient signal from $L$ layers and forcing all layers to compete over a single global pool; experts that survive this competition specialize, and the per-layer router’s choice becomes load-bearing.

Concretely, Table [4](https://arxiv.org/html/2605.06665v1#S6.T4) repeats the routing-randomization intervention on our own 469M and 978M models, which are trained under matched data and optimizer settings. Vanilla MoE again loses only $1.3$/$1.5$ average accuracy points when one deep-half layer is randomized, matching the production-model pattern from Section [3](https://arxiv.org/html/2605.06665v1#S3). For UniPool, we use a cardinality-matched intervention that samples from each layer’s top-8 most-used shared experts; the drop rises to $4.1$ points at both scales. Under this matched protocol, the per-layer router in UniPool carries substantially more information about which reusable computation to invoke at each depth, providing structural evidence that the shared pool has converted depth-induced redundancy into specialization. Appendix Table [11](https://arxiv.org/html/2605.06665v1#A6.T11) also reports the standard full-pool random protocol, which samples uniformly from all shared experts and complements the cardinality-matched comparison with an unrestricted pool-wide intervention.

### 6.2 Expert Reuse and Budget Allocation

The sharing-scope and reduced-pool results suggest that UniPool’s gains are tied to cross-layer reuse rather than simply adding a stronger router. Viewed as routed compositions, top-1 MoE selects a length-$L$ sequence of expert transformations for each token. UniPool relaxes the vanilla constraint that the $l$-th choice must come from layer $l$’s private expert set, allowing the same expert functions to be reused across depths. Under matched top-1 compute, vanilla MoE touches one private expert tensor per layer, whereas UniPool can route multiple layers to the same shared expert. For full-pool UniPool models, the fraction of unique expert weights touched by a token falls from 94.1% at 12 layers to 89.5% at 24 layers and 82.7% at 36 layers, indicating increasing reuse with depth; Appendix [E](https://arxiv.org/html/2605.06665v1#A5) gives the full accounting. This also explains why pool size becomes a scaling hyperparameter: a smaller pool increases reuse and exposes each expert to gradients from more layers, while an overly small pool can introduce interference among depth-specific demands. The reduced-pool experiments in Figure [2](https://arxiv.org/html/2605.06665v1#S5.F2)(a) show that, at the tested scales, this tradeoff can favor sublinear expert-parameter growth with depth.

### 6.3 Expert Utilization and Routing Diversity

#### Expert utilization balance.

Figure [3](https://arxiv.org/html/2605.06665v1#S6.F3) illustrates why pool-level auxiliary loss is critical for the shared-pool architecture. Both configurations share the same global expert pool; they differ only in the auxiliary loss and router design. In each panel, the top heatmap shows per-layer expert selection frequency, while the bottom bar plot aggregates usage across all layers against the uniform reference line. With per-layer auxiliary loss and softmax routing (Figure [3](https://arxiv.org/html/2605.06665v1#S6.F3)a), aggregate traffic collapses onto a small subset of shared experts, showing that the layer-local balancing objective is misaligned with global parameter ownership. UniPool with pool-level auxiliary loss and NormRouter (Figure [3](https://arxiv.org/html/2605.06665v1#S6.F3)b) restores balanced global usage while preserving layer-specific routing patterns in the heatmap. Together with the component ablation in Table [5](https://arxiv.org/html/2605.06665v1#S6.T5), this analysis connects the stabilization components to the shared-pool design: the pool loss supplies the right utilization objective, while NormRouter provides the sparse, scale-stable scores used by each layer to access the shared pool.

![Figure 3](https://arxiv.org/html/2605.06665v1/moe-182m-baseline_sftmx_per_layer_aux.png)

**(a)** Shared pool + softmax + per-layer aux loss

![Figure 3](https://arxiv.org/html/2605.06665v1/moe-182m-norm-pool-aux.png)

**(b)** UniPool (shared pool + NormRouter + pool aux loss)

**Figure 3:** Expert utilization at the 182M scale: per-layer auxiliary loss leads to global expert collapse, while UniPool restores balanced shared-pool usage.

## 7 Conclusion

We introduced UniPool, a Mixture-of-Experts architecture that replaces layer-private expert ownership with a global shared pool trained using pool-level balancing and NormRouter. Across five model scales, UniPool improves validation loss and perplexity over matched vanilla MoE baselines, while reduced-pool variants can outperform vanilla MoE with only $41.6\%$–$66.7\%$ of its expert-parameter budget. These results suggest that MoE expert capacity can be allocated as a reusable global budget whose pool size scales sublinearly with depth, rather than being tied rigidly to per-layer expert ownership.

## Appendix A Limitations and Future Work

#### Scale of experiments.

Our experiments are conducted at 182M–978M parameter scales with 30B training tokens. While the consistent improvement across five scales is encouraging, validating UniPool at billion-parameter scales with longer training horizons is an important direction.

#### Throughput and memory.

We do not report wall-clock throughput comparisons in this work. At the matched setting ($M=8L$), UniPool has the same total expert FFN count as vanilla MoE, so the architectural change is that all layers share a single pool by reference rather than that the parameter count itself decreases. Storage and memory savings emerge only in the reduced-pool regime (Section [5.2](https://arxiv.org/html/2605.06665v1#S5.SS2.SSS0.Px2)), where smaller pools achieve matched or better quality with strictly fewer expert parameters. The pool auxiliary loss also introduces a small overhead from cross-layer statistic accumulation, and routing into a larger candidate pool may affect token-dispatch efficiency under expert parallelism; a detailed throughput and expert-parallel scaling study is left for future work.

#### Downstream evaluation.

We evaluate on seven zero-shot benchmarks (Section [5.3](https://arxiv.org/html/2605.06665v1#S5.SS3)). A broader evaluation including few-shot settings would further strengthen the findings.

## Appendix B Model and MoE Configurations

**Table 6:** Backbone configurations for the five evaluation scales. All models use dense-width FFNs (or expert FFNs for MoE variants) with intermediate size ($4\times H$) and SwiGLU activation. “Active scale” denotes the dense-equivalent active parameter budget including embeddings; “Total Params” reports stored UniPool parameters. MoE variants store additional expert parameters, with vanilla MoE and UniPool matched in total expert budget.

| **Scale** | **Layers** | **Hidden** | **Heads** | **KV Heads** | **Seq Len** | **Active Scale** | **Total Params** |
| --------- | ---------- | ---------- | --------- | ------------ | ----------- | ---------------- | ---------------- |
| 182M      | 12         | 768        | 12        | 4            | 1024        | $\sim$182M       | 777.9M           |
| 469M      | 24         | 1024       | 16        | 4            | 1024        | $\sim$469M       | 2.588B           |
| 650M      | 36         | 1024       | 16        | 4            | 1024        | $\sim$650M       | 3.834B           |
| 830M      | 48         | 1024       | 16        | 4            | 1024        | $\sim$830M       | 5.081B           |
| 978M      | 24         | 1536       | 16        | 4            | 1024        | $\sim$978M       | 5.742B           |

**Table 7:** MoE configuration comparison between vanilla MoE and UniPool. The two variants are matched in total expert FFNs and per-token expert FLOPs.

<table>
<tbody>
<tr><th></th><td><strong>Vanilla MoE</strong></td><td><strong>UniPool</strong></td></tr>
<tr><th>Expert ownership</th><td>Per-layer</td><td>Global shared pool</td></tr>
<tr><th>Number of experts</th><td>8 per layer</td><td>$8\times L$ (global pool)</td></tr>
<tr><th>Total expert FFNs</th><td>$8L$</td><td>$8L$</td></tr>
<tr><th>Expert evals per token</th><td>$L$</td><td>$L$</td></tr>
<tr><th>Routing</th><td>Top-1, softmax</td><td>Top-1, NormRouter</td></tr>
<tr><th>Per-layer aux loss</th><td>$1\times 10^{-2}$</td><td>0</td></tr>
<tr><th>Pool aux loss</th><td>—</td><td>$1$–$2\times 10^{-2}$</td></tr>
<tr><th>Expert parallelism</th><td>1</td><td>1</td></tr>
<tr><th>Grouped GEMM</th><td>✓</td><td>✓</td></tr>
</tbody>
</table>

## Appendix C Additional Training Curves

Figure [4](https://arxiv.org/html/2605.06665v1#A3.F4) complements the endpoint validation losses in Section [5.2](https://arxiv.org/html/2605.06665v1#S5.SS2) by showing the full optimization trajectories. Across the 182M, 469M, and 650M scales, UniPool stays below the matched vanilla MoE baseline after the initial warmup phase, indicating that the gain is not only a final-checkpoint artifact. At 182M, the gap opens early and widens steadily; at 469M, the two curves diverge visibly after warmup and end with a validation-loss difference of roughly $0.035$; at 650M, UniPool continues to maintain a clear advantage throughout training.

Panel (d) reports the 182M sharing-scope ablation over training. The trajectory ordering mirrors the endpoint ablation results: global sharing ($G{=}1$) remains the lowest-loss configuration for most of training, vanilla MoE ($G{=}12$) is the highest-loss endpoint, and grouped sharing configurations ($G{=}2,4,6$) generally interpolate between them. This suggests that broader expert sharing improves the optimization trajectory itself, rather than merely selecting a better final checkpoint.

![Figure 4](acquisition/asset-evidence-2026-09-18/8b6212ca3f1c57224f.svg)

**(a)** 182M

![Figure 4](acquisition/asset-evidence-2026-09-18/a318d41792ebcf8a7d.svg)

**(b)** 469M

![Figure 4](acquisition/asset-evidence-2026-09-18/a01aae9b1f132f26a8.svg)

**(c)** 650M

![Figure 4](acquisition/asset-evidence-2026-09-18/94951702122c246847.svg)

**(d)** Sharing scope ablation (182M)

**Figure 4:** **Validation loss curves.** Panels (a)–(c) compare UniPool with vanilla MoE at 182M, 469M, and 650M over 30B Pile tokens. Panel (d) shows the 182M sharing-scope ablation, where $G{=}1$ is full UniPool and $G{=}12$ is vanilla MoE; grouped configurations interpolate between the endpoints.

## Appendix D Hyperparameter Details

Table [8](https://arxiv.org/html/2605.06665v1#A4.T8) provides complete hyperparameter details for all experimental configurations.

**Table 8:** Full hyperparameter details for all model scales.

<table>
<tbody>
<tr><th><strong>Hyperparameter</strong></th><td><strong>182M</strong></td><td><strong>469M</strong></td><td><strong>650M</strong></td><td><strong>830M</strong></td><td><strong>978M</strong></td></tr>
<tr><th colspan="6"><em>Architecture</em></th></tr>
<tr><th>Number of layers</th><td>12</td><td>24</td><td>36</td><td>48</td><td>24</td></tr>
<tr><th>Hidden size</th><td>768</td><td>1024</td><td>1024</td><td>1024</td><td>1536</td></tr>
<tr><th>FFN intermediate size</th><td>3072</td><td>4096</td><td>4096</td><td>4096</td><td>6144</td></tr>
<tr><th>Attention heads</th><td>12</td><td>16</td><td>16</td><td>16</td><td>16</td></tr>
<tr><th>KV heads (GQA)</th><td>4</td><td>4</td><td>4</td><td>4</td><td>4</td></tr>
<tr><th>Sequence length</th><td>1024</td><td>1024</td><td>1024</td><td>1024</td><td>1024</td></tr>
<tr><th>Normalization</th><td>RMSNorm</td><td>RMSNorm</td><td>RMSNorm</td><td>RMSNorm</td><td>RMSNorm</td></tr>
<tr><th>Activation</th><td>SwiGLU</td><td>SwiGLU</td><td>SwiGLU</td><td>SwiGLU</td><td>SwiGLU</td></tr>
<tr><th>Position embedding</th><td>RoPE (base 1M)</td><td>RoPE (base 1M)</td><td>RoPE (base 1M)</td><td>RoPE (base 1M)</td><td>RoPE (base 1M)</td></tr>
<tr><th>Total parameters (UniPool)</th><td>777.9M</td><td>2.588B</td><td>3.834B</td><td>5.081B</td><td>5.742B</td></tr>
<tr><th colspan="6"><em>MoE (UniPool)</em></th></tr>
<tr><th>Global expert pool size</th><td>96</td><td>192</td><td>288</td><td>384</td><td>192</td></tr>
<tr><th>Router top-$k$</th><td>1</td><td>1</td><td>1</td><td>1</td><td>1</td></tr>
<tr><th>Pool aux loss coeff</th><td>$1\times 10^{-2}$</td><td>$2\times 10^{-2}$</td><td>$2\times 10^{-2}$</td><td>$2\times 10^{-2}$</td><td>$2\times 10^{-2}$</td></tr>
<tr><th>Per-layer aux loss coeff</th><td>0</td><td>0</td><td>0</td><td>0</td><td>0</td></tr>
<tr><th>NormRouter</th><td>✓</td><td>✓</td><td>✓</td><td>✓</td><td>✓</td></tr>
<tr><th>Router init</th><td>Monte Carlo</td><td>Monte Carlo</td><td>Monte Carlo</td><td>Monte Carlo</td><td>Monte Carlo</td></tr>
<tr><th colspan="6"><em>Training</em></th></tr>
<tr><th>Global batch size</th><td>512</td><td>512</td><td>512</td><td>512</td><td>512</td></tr>
<tr><th>Micro batch size</th><td>16</td><td>16</td><td>16</td><td>16</td><td>16</td></tr>
<tr><th>Training iterations</th><td>60,000</td><td>60,000</td><td>60,000</td><td>60,000</td><td>60,000</td></tr>
<tr><th>Total tokens</th><td>$\sim$30B</td><td>$\sim$30B</td><td>$\sim$30B</td><td>$\sim$30B</td><td>$\sim$30B</td></tr>
<tr><th>Learning rate</th><td>$5\times 10^{-4}$</td><td>$5\times 10^{-4}$</td><td>$5\times 10^{-4}$</td><td>$5\times 10^{-4}$</td><td>$5\times 10^{-4}$</td></tr>
<tr><th>Min learning rate</th><td>$5\times 10^{-5}$</td><td>$5\times 10^{-5}$</td><td>$5\times 10^{-5}$</td><td>$5\times 10^{-5}$</td><td>$5\times 10^{-5}$</td></tr>
<tr><th>LR schedule</th><td>Cosine</td><td>Cosine</td><td>Cosine</td><td>Cosine</td><td>Cosine</td></tr>
<tr><th>Warmup fraction</th><td>0.01</td><td>0.01</td><td>0.01</td><td>0.01</td><td>0.01</td></tr>
<tr><th>Gradient clipping</th><td>1.0</td><td>1.0</td><td>1.0</td><td>1.0</td><td>1.0</td></tr>
<tr><th>Precision</th><td>bf16</td><td>bf16</td><td>bf16</td><td>bf16</td><td>bf16</td></tr>
<tr><th>Init std</th><td>0.01</td><td>0.01</td><td>0.01</td><td>0.01</td><td>0.01</td></tr>
</tbody>
</table>

All models use RMSNorm \[[58](https://arxiv.org/html/2605.06665v1#bib.bib25)\], SwiGLU activation \[[43](https://arxiv.org/html/2605.06665v1#bib.bib24)\], rotary positional embeddings (RoPE) \[[47](https://arxiv.org/html/2605.06665v1#bib.bib23)\], grouped query attention with 4 KV heads, and untied input/output embeddings. Training uses Megatron-LM with sequence parallelism and distributed optimizer. Activation checkpointing with MoE layer recompute is enabled for the 469M, 650M, 830M, and 978M scales.

## Appendix E Distinct-Expert Accounting

For a token $x$ in an $L$-layer top-1 MoE model, let $e_{l}(x)$ denote the expert selected at layer $l$. In vanilla MoE, each layer owns a disjoint expert set. Thus, even if two layers choose the same local expert index, they access different parameter tensors, and the number of unique expert tensors touched by a token is exactly $L$.

In UniPool, all layers route into a shared pool of $M$ experts. The number of unique expert tensors touched by token $x$ is

$$
\begin{aligned}
U(x)=\left|\{e_{l}(x):l=1,\ldots,L\}\right|,\qquad 1\leq U(x)\leq L.
\end{aligned}\tag{8}
$$

We report the validation-set average $\mathbb{E}_{x}[U(x)]$ and the normalized fraction $\mathbb{E}_{x}[U(x)]/L$ in Table [9](https://arxiv.org/html/2605.06665v1#A5.T9). This metric summarizes how much cross-layer expert reuse emerges in the shared pool.

**Table 9:** Unique experts touched per token under top-1 routing; $M$ is the shared-pool size.

| Setting      | $L$ | $M$ | Unique$/L$       |
| ------------ | --- | --- | ---------------- |
| Full pool    | 12  | 96  | 11.29/12 (94.1%) |
| Reduced pool | 12  | 64  | 11.46/12 (95.5%) |
| Reduced pool | 12  | 48  | 11.31/12 (94.3%) |
| Full pool    | 24  | 192 | 21.48/24 (89.5%) |
| Reduced pool | 24  | 96  | 20.79/24 (86.6%) |
| Full pool    | 36  | 288 | 30.03/36 (83.4%) |
| Reduced pool | 36  | 128 | 30.12/36 (83.7%) |

## Appendix F Additional Routing-Randomization Details

#### Production MoE models: per-task results.

Table [10](https://arxiv.org/html/2605.06665v1#A6.T10) reports per-task downstream accuracy under the single-layer deep-half random-routing intervention for the three production MoE models discussed in Section [3](https://arxiv.org/html/2605.06665v1#S3). Top-K denotes the model’s original learned top-$k$ router and Random denotes the mean accuracy after randomizing one deep-half MoE layer at a time and averaging across layers; Avg is the unweighted mean and drops are measured relative to Top-K.

**Table 10:** Routing redundancy under single-layer randomization in production MoE models. Accuracy (%) is reported on five downstream benchmarks.

<table>
<thead>
<tr><th><strong>Model</strong></th><th><strong>Routing</strong></th><th><strong>ARC-E</strong></th><th><strong>ARC-C</strong></th><th><strong>PIQA</strong></th><th><strong>HellaSwag</strong></th><th><strong>WinoGrande</strong></th><th><strong>Avg</strong></th></tr>
</thead>
<tbody>
<tr><th rowspan="2">Qwen1.5-MoE</th><th>Top-K</th><td>69.23</td><td>44.20</td><td>80.47</td><td>77.30</td><td>68.43</td><td>67.92</td></tr>
<tr><th>Random</th><td>66.76</td><td>42.19</td><td>79.07</td><td>76.08</td><td>67.34</td><td>66.29 ($-1.6$)</td></tr>
<tr><th rowspan="2">DeepSeek-V2-Lite</th><th>Top-K</th><td>58.59</td><td>33.02</td><td>67.57</td><td>56.82</td><td>54.93</td><td>54.19</td></tr>
<tr><th>Random</th><td>57.23</td><td>32.08</td><td>65.88</td><td>55.41</td><td>54.57</td><td>53.03 ($-1.2$)</td></tr>
<tr><th rowspan="2">Qwen3-30B-A3B</th><th>Top-K</th><td>79.50</td><td>55.97</td><td>80.79</td><td>77.70</td><td>71.11</td><td>73.02</td></tr>
<tr><th>Random</th><td>78.67</td><td>54.98</td><td>79.71</td><td>76.85</td><td>70.10</td><td>72.06 ($-1.0$)</td></tr>
</tbody>
</table>

#### Matched randomization for shared experts.

For vanilla MoE, the random-routing intervention samples uniformly from the 8 private experts owned by the selected layer. For UniPool, uniform sampling over the full shared pool would not be comparable, because each layer can choose from $M=L\times 8$ experts rather than from 8 private experts. We therefore first identify each layer’s top-8 most-used shared experts on a held-out Pile validation split, then sample uniformly from that per-layer top-8 set during the intervention. This keeps the randomized choice set the same size as vanilla MoE while respecting the fact that different UniPool layers can prefer different regions of the global pool. We also report the standard full-pool random protocol, where UniPool samples uniformly from all shared experts.

**Table 11:** Routing-randomization results on our trained models. Accuracy (%) is reported on five downstream benchmarks. Top-K: learned top-$k$ routing; Random: mean accuracy after randomizing one deep-half MoE layer at a time and averaging across layers. For UniPool, <sup>†</sup> denotes the matched top-8 random protocol and unmarked Random denotes the standard full-pool random protocol.

<table>
<tbody>
<tr><th><strong>Model</strong></th><th><strong>Routing</strong></th><td><strong>ARC-E</strong></td><td><strong>ARC-C</strong></td><td><strong>PIQA</strong></td><td><strong>HellaSwag</strong></td><td><strong>WinoGrande</strong></td><td><strong>Avg</strong></td></tr>
<tr><th rowspan="2">Vanilla MoE (469M)</th><th>Top-K</th><td>44.70</td><td>25.09</td><td>65.94</td><td>38.63</td><td>51.14</td><td>45.10</td></tr>
<tr><th>Random</th><td>43.05</td><td>24.82</td><td>63.43</td><td>37.73</td><td>50.12</td><td>43.83 ($-1.3$)</td></tr>
<tr><th rowspan="3">UniPool (469M)</th><th>Top-K</th><td>47.39</td><td>25.94</td><td>69.10</td><td>40.64</td><td>52.72</td><td>47.16</td></tr>
<tr><th>Random</th><td>42.06</td><td>24.76</td><td>60.30</td><td>37.26</td><td>52.32</td><td>43.34 ($-3.8$)</td></tr>
<tr><th>Random<sup>†</sup></th><td>41.61</td><td>25.21</td><td>60.62</td><td>37.46</td><td>50.61</td><td>43.10 ($-4.1$)</td></tr>
<tr><th rowspan="2">Vanilla MoE (978M)</th><th>Top-K</th><td>48.65</td><td>26.45</td><td>68.88</td><td>44.24</td><td>52.41</td><td>48.13</td></tr>
<tr><th>Random</th><td>46.06</td><td>26.36</td><td>66.11</td><td>42.69</td><td>52.00</td><td>46.64 ($-1.5$)</td></tr>
<tr><th rowspan="3">UniPool (978M)</th><th>Top-K</th><td>49.03</td><td>25.60</td><td>70.24</td><td>44.73</td><td>52.17</td><td>48.35</td></tr>
<tr><th>Random</th><td>43.21</td><td>25.59</td><td>62.40</td><td>40.30</td><td>50.39</td><td>44.38 ($-4.0$)</td></tr>
<tr><th>Random<sup>†</sup></th><td>42.33</td><td>25.29</td><td>62.13</td><td>40.40</td><td>51.10</td><td>44.25 ($-4.1$)</td></tr>
</tbody>
</table>

## Appendix G Pool Auxiliary Loss: Detailed Derivation

Here we provide the full derivation showing that the pool-level loss decomposes into per-layer terms.

Starting from the pool loss definition:

$$
\begin{aligned}
\displaystyle\mathcal{L}_{\text{pool}} & \displaystyle=\alpha_{\text{pool}}\cdot M\cdot\sum_{i=1}^{M}\overline{f}_{i}\cdot\overline{P}_{i}
\end{aligned}\tag{9}
$$

$$
\begin{aligned}
 & \displaystyle=\alpha_{\text{pool}}\cdot M\cdot\sum_{i=1}^{M}\overline{f}_{i}\cdot\frac{1}{L}\sum_{l=1}^{L}P_{i}^{(l)}
\end{aligned}\tag{10}
$$

$$
\begin{aligned}
 & \displaystyle=\frac{1}{L}\sum_{l=1}^{L}\alpha_{\text{pool}}\cdot M\cdot\sum_{i=1}^{M}\overline{f}_{i}\cdot P_{i}^{(l)}.
\end{aligned}\tag{11}
$$

The last step uses the fact that $\overline{f}_{i}$ does not depend on $l$. Each summand is the per-layer pool loss contribution, which can be computed independently.

#### One-step-behind computation.

Computing $\overline{f}_{i}$ requires statistics from all layers, which are unavailable until the full forward pass completes. To avoid cross-layer tensor dependencies (which would break activation checkpointing), we use a *one-step-behind* scheme: each layer computes its pool loss contribution using $\overline{f}_{i}$ from the *previous* micro-batch. The global token distribution $\overline{f}_{i}$ is accumulated without gradients and updated after all layers complete their forward pass. Only the routing probabilities $P_{i}^{(l)}$ carry gradients, so the pool loss only updates router parameters, not expert FFN parameters, through this path.

## Appendix H NormRouter: Monte Carlo Initialization Details

The main text uses $c$ as a fixed calibration factor for the NormRouter score scale. Given $E$ experts and top-$k$ routing, we choose $c$ so that the initial selected scores have approximately unit magnitude:

$$
\begin{aligned}
c=\mathbb{E}\!\left[\frac{1}{\sqrt{\sum_{j=1}^{k}y_{(j)}^{2}}}\right],\quad y=\text{ReLU}\!\left(\frac{x}{\|x\|_{2}}\right),\;x\sim\mathcal{N}(0,I_{E}),
\end{aligned}\tag{12}
$$

where $y_{(j)}$ denotes the $j$-th largest component of $y$. Algorithm [1](https://arxiv.org/html/2605.06665v1#algorithm1) estimates this expectation by Monte Carlo sampling at initialization time.

**Algorithm 1** Monte Carlo estimation of NormRouter scale constant $c$

**Input:** Number of experts $E$, top-$k$ hyperparameter $k$, number of samples $N=10^{5}$

**Output:** Scale constant $c$

$\text{A set of samples}~\mathcal{S}\leftarrow\varnothing$;

**for** <em>$n=1$ **to** $N$</em> **do**

Sample $\mathbf{x}\sim\mathcal{N}(0,\mathbf{I}_{E})$;

$\mathbf{y}\leftarrow\text{ReLU}(\mathbf{x}/\|\mathbf{x}\|_{2})$;

Sort the elements in $\mathbf{y}$ in descending order to obtain $\tilde{\mathbf{y}}$, and take top-$k$ components $\tilde{\mathbf{y}}_{:k}$;

$\text{Append the element}~~1/\|\tilde{\mathbf{y}}_{:k}\|_{2}~~\text{to}~~\mathcal{S}$;

end for

$c\leftarrow\text{mean}(\mathcal{S})$;

**return** *$c$*

\*

## References (66 total, showing 66)

- \[1\] S. Bai, H. Li, J. Zhang, Z. Hong, and S. Guo (2025)  DiEP: adaptive mixture-of-experts compression through differentiable expert pruning.  arXiv preprint arXiv:2509.16105.

- \[2\] Y. Bisk, R. Zellers, J. Gao, Y. Choi, et al. (2020)  PIQA: reasoning about physical intuition by question answering.  In Proceedings of the AAAI Conference on Artificial Intelligence,  Vol. 34, pp. 7432–7439.

- \[3\] A. Clark, D. d. l. Casas, A. Guy, A. Sherrington, M. Saber, J. Sherburn, J. Sherrington, M. Sherrington, et al. (2022)  Unified scaling laws for routed language models.  arXiv preprint arXiv:2202.01169.

- \[4\] C. Clark, K. Lee, M. Chang, T. Kwiatkowski, M. Collins, and K. Toutanova (2019)  BoolQ: exploring the surprising difficulty of natural yes/no questions.  In Proceedings of the 2019 Conference of the North American Chapter of the Association for Computational Linguistics,  pp. 2924–2936.

- \[5\] P. Clark, I. Cowhey, O. Etzioni, T. Khot, A. Sabharwal, C. Schoenick, and O. Tafjord (2018)  Think you have solved question answering? try ARC, the AI2 reasoning challenge.  arXiv preprint arXiv:1803.05457.

- \[6\] R. Csordás, K. Irie, J. Schmidhuber, C. Potts, and C. D. Manning (2024)  MoEUT: mixture-of-experts universal transformers.  In Advances in Neural Information Processing Systems,

- \[7\] D. Dai, C. Deng, C. Zhao, R.X. Xu, H. Gao, D. Chen, J. Li, W. Zeng, X. Yu, Y. Wu, et al. (2024)  DeepSeekMoE: towards ultimate expert specialization in mixture-of-experts language models.  arXiv preprint arXiv:2401.06066.

- \[8\] DeepSeek-AI (2024)  DeepSeek-V2: a strong, economical, and efficient mixture-of-experts language model.  arXiv preprint arXiv:2405.04434.

- \[9\] DeepSeek-AI (2024)  DeepSeek-V3 technical report.  arXiv preprint arXiv:2412.19437.

- \[10\] M. Dehghani, S. Gouws, O. Vinyals, J. Uszkoreit, and Ł. Kaiser (2019)  Universal transformers.  In International Conference on Learning Representations,

- \[11\] W. Fedus, B. Zoph, and N. Shazeer (2022)  Switch transformers: scaling to trillion parameter models with simple and efficient sparsity.  Journal of Machine Learning Research 23 (120), pp. 1–39.

- \[12\] K. Fukushima (1980)  Neocognitron: a self-organizing neural network model for a mechanism of pattern recognition unaffected by shift in position.  Biological cybernetics 36 (4), pp. 193–202.

- \[13\] K. Fukushima (2007)  Visual feature extraction by a multilayered network of analog threshold elements.  IEEE Transactions on Systems Science and Cybernetics 5 (4), pp. 322–333.

- \[14\] T. Gale, D. Narayanan, C. Young, and M. Zaharia (2023)  MegaBlocks: efficient sparse training with mixture-of-experts.  Proceedings of Machine Learning and Systems 5.

- \[15\] L. Gao, S. Biderman, S. Black, L. Golding, T. Hoppe, C. Foster, J. Phang, H. He, A. Thite, N. Nabeshima, et al. (2020)  The Pile: an 800GB dataset of diverse text for language modeling.  arXiv preprint arXiv:2101.00027.

- \[16\] M. Geva, R. Schuster, J. Berant, and O. Levy (2020)  Transformer feed-forward layers are key-value memories.  arXiv preprint arXiv:2012.14913.

- \[17\] X. O. He (2024)  Mixture of a million experts.  arXiv preprint arXiv:2407.04153.

- \[18\] D. Hendrycks and K. Gimpel (2016)  Gaussian error linear units (gelus).  arXiv preprint arXiv:1606.08415.

- \[19\] A. S. Householder (1941)  A theory of steady-state activity in nerve-fiber networks: i. definitions and preliminary lemmas.  The bulletin of mathematical biophysics 3 (2), pp. 63–69.

- \[20\] R. Huang, F. Dong, X. Zhang, H. Cao, Z. Huang, A. Chen, J. Zhou, M. Chen, Y. Yang, M. Dong, et al. (2026)  SD-moe: spectral decomposition for effective expert specialization.  arXiv preprint arXiv:2602.12556.

- \[21\] C. Hwang, W. Cui, Y. Xiong, Z. Yang, Z. Liu, H. Hu, Z. Wang, R. Salas, J. Jose, P. Ram, et al. (2023)  Tutel: adaptive mixture-of-experts at scale.  Proceedings of Machine Learning and Systems 5.

- \[22\] R. A. Jacobs, M. I. Jordan, S. J. Nowlan, and G. E. Hinton (1991)  Adaptive mixtures of local experts.  Neural Computation 3 (1), pp. 79–87.  [Document](https://dx.doi.org/10.1162/neco.1991.3.1.79)

- \[23\] A. Q. Jiang, A. Sablayrolles, A. Roux, A. Mensch, B. Savary, C. Bamford, D. S. Chaplot, D. d. l. Casas, E. B. Hanna, F. Bressand, et al. (2024)  Mixtral of experts.  arXiv preprint arXiv:2401.04088.

- \[24\] J. Kaplan, S. McCandlish, T. Henighan, T. B. Brown, B. Chess, R. Child, S. Gray, A. Radford, J. Wu, and D. Amodei (2020)  Scaling laws for neural language models.  arXiv preprint arXiv:2001.08361.

- \[25\] J. Krajewski, J. Ludziejewski, K. Adamczewski, M. Piontkowski, P. Piotrowski, S. Antoniak, et al. (2024)  Scaling laws for fine-grained mixture of experts.  arXiv preprint arXiv:2402.07871.

- \[26\] G. Lai, Q. Xie, H. Liu, Y. Yang, and E. Hovy (2017)  RACE: large-scale reading comprehension dataset from examinations.  In Proceedings of the 2017 Conference on Empirical Methods in Natural Language Processing,  pp. 785–794.

- \[27\] Z. Lan, M. Chen, S. Goodman, K. Gimpel, P. Sharma, and R. Soricut (2020)  ALBERT: a lite BERT for self-supervised learning of language representations.  In International Conference on Learning Representations,

- \[28\] D. Lepikhin, H. Lee, Y. Xu, D. Chen, O. Firat, Y. Huang, M. Krikun, N. Shazeer, and Z. Chen (2021)  GShard: scaling giant models with conditional computation and automatic sharding.  arXiv preprint arXiv:2006.16668.

- \[29\] M. Lewis, S. Bhosale, T. Dettmers, N. Goyal, and L. Zettlemoyer (2021)  BASE layers: simplifying training of large, sparse models.  In International Conference on Machine Learning,

- \[30\] Z. Liu, T. Dettmers, X. Lin, V. Stoyanov, and X. Li (2023)  Towards a unified view of sparse feed-forward network in pretraining large language model.  In Proceedings of the 2023 Conference on Empirical Methods in Natural Language Processing, H. Bouamor, J. Pino, and K. Bali (Eds.),  Singapore, pp. 15038–15061.  [Link](https://aclanthology.org/2023.emnlp-main.930/), [Document](https://dx.doi.org/10.18653/v1/2023.emnlp-main.930)

- \[31\] I. Loshchilov and F. Hutter (2019)  Decoupled weight decay regularization.  arXiv preprint arXiv:1711.05101.

- \[32\] N. Muennighoff, L. S. Yang, D. Groeneveld, K. Lo, J. Morrison, P. Izsak, et al. (2024)  OLMoE: open mixture-of-experts language models.  arXiv preprint arXiv:2409.02060.

- \[33\] E. A. Nadaraya (1964)  On estimating regression.  Theory of Probability & Its Applications 9 (1), pp. 141–142.

- \[34\] V. Nair and G. E. Hinton (2010)  Rectified linear units improve restricted boltzmann machines.  In Proceedings of the 27th International Conference on Machine Learning,  pp. 807–814.

- \[35\] H. Nguyen, N. Ho, and A. Rinaldo (2024)  On least square estimation in softmax gating mixture of experts.  arXiv preprint arXiv:2402.02952.

- \[36\] D. Paperno, G. Kruszewski, A. Dufter, Q. Pham, R. Bernardi, and M. Baroni (2016)  The LAMBADA dataset: word prediction requiring a broad discourse context.  In Proceedings of the 54th Annual Meeting of the Association for Computational Linguistics,  pp. 1525–1534.

- \[37\] A. Radford, J. Wu, R. Child, D. Luan, D. Amodei, I. Sutskever, et al. (2019)  Language models are unsupervised multitask learners.  OpenAI blog 1 (8), pp. 9.

- \[38\] J. W. Rae, S. Borgeaud, T. Cai, K. Millican, J. Hoffmann, F. Song, J. Aslanides, S. Henderson, R. Ring, S. Young, et al. (2021)  Scaling language models: methods, analysis & insights from training gopher.  arXiv preprint arXiv:2112.11446.

- \[39\] S. Rajbhandari, C. Li, Z. Yao, M. Zhang, R. Y. Aminabadi, A. A. Awan, J. Rasley, and Y. He (2022)  DeepSpeed-MoE: advancing mixture-of-experts inference and training to power next-generation AI scale.  arXiv preprint arXiv:2201.05596.

- \[40\] S. Roller, S. Sukhbaatar, A. Szlam, and J. Weston (2021)  Hash layers for large sparse models.  Advances in Neural Information Processing Systems 34.

- \[41\] K. Sakaguchi, R. L. Bras, C. Bhagavatula, and Y. Choi (2021)  Winogrande: an adversarial winograd schema challenge at scale.  Communications of the ACM 64 (9), pp. 99–106.

- \[42\] N. Shazeer, A. Mirhoseini, K. Maziarz, A. Davis, Q. Le, G. Hinton, and J. Dean (2017)  Outrageously large neural networks: the sparsely-gated mixture-of-experts layer.  arXiv preprint arXiv:1701.06538.

- \[43\] N. Shazeer (2020)  GLU variants improve transformer.  arXiv preprint arXiv:2002.05202.

- \[44\] M. Shoeybi, M. Patwary, R. Puri, P. LeGresley, J. Casper, and B. Catanzaro (2019)  Megatron-lm: training multi-billion parameter language models using model parallelism.  arXiv preprint arXiv:1909.08053.

- \[45\] M. Shoeybi, M. Patwary, R. Puri, P. LeGresley, J. Casper, and B. Catanzaro (2020)  Megatron-LM: training multi-billion parameter language models using model parallelism.  arXiv preprint arXiv:1909.08053.

- \[46\] L. Soldaini, R. Kinney, A. Bhagia, D. Schwenk, D. Atkinson, R. Authur, B. Bogin, K. Chandu, J. Dumas, Y. Elazar, V. Hofmann, A. Jha, S. Kumar, L. Lucy, X. Lyu, N. Lambert, I. Magnusson, J. Morrison, N. Muennighoff, A. Naik, C. Nam, M. Peters, A. Ravichander, K. Richardson, Z. Shen, E. Strubell, N. Subramani, O. Tafjord, E. Walsh, L. Zettlemoyer, N. Smith, H. Hajishirzi, I. Beltagy, D. Groeneveld, J. Dodge, and K. Lo (2024)  Dolma: an open corpus of three trillion tokens for language model pretraining research.  In Proceedings of the 62nd Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), L. Ku, A. Martins, and V. Srikumar (Eds.),  Bangkok, Thailand, pp. 15725–15788.  [Link](https://aclanthology.org/2024.acl-long.840/), [Document](https://dx.doi.org/10.18653/v1/2024.acl-long.840)

- \[47\] J. Su, M. Ahmed, Y. Lu, S. Pan, W. Bo, and Y. Liu (2024)  RoFormer: enhanced transformer with rotary position embedding.  Neurocomputing 568, pp. 127063.

- \[48\] K. Team, Y. Bai, Y. Bao, G. Chen, J. Chen, N. Chen, R. Chen, Y. Chen, Y. Chen, Y. Chen, et al. (2025)  Kimi k2: open agentic intelligence.  arXiv preprint arXiv:2507.20534.

- \[49\] H. Touvron, T. Lavril, G. Izacard, X. Martinet, M. Lachaux, T. Lacroix, B. Rozière, N. Goyal, E. Hambro, F. Azhar, et al. (2023)  LLaMA: open and efficient foundation language models.  arXiv preprint arXiv:2302.13971.

- \[50\] A. Vaswani, N. Shazeer, N. Parmar, J. Uszkoreit, L. Jones, A. N. Gomez, Ł. Kaiser, and I. Polosukhin (2017)  Attention is all you need.  Advances in Neural Information Processing Systems 30.

- \[51\] L. Wang, H. Gao, C. Zhao, X. Sun, and D. Dai (2024)  Auxiliary-loss-free load balancing strategy for mixture-of-experts.  arXiv preprint arXiv:2408.15664.

- \[52\] G. S. Watson (1964)  Smooth regression analysis.  Sankhyā: The Indian Journal of Statistics, Series A, pp. 359–372.

- \[53\] J. Welbl, N. F. Liu, and M. Gardner (2017)  Crowdsourcing multiple choice science questions.  In Proceedings of the 3rd Workshop on Noisy User-generated Text, L. Derczynski, W. Xu, A. Ritter, and T. Baldwin (Eds.),  Copenhagen, Denmark, pp. 94–106.  [Link](https://aclanthology.org/W17-4413/), [Document](https://dx.doi.org/10.18653/v1/W17-4413)

- \[54\] J. Wu, J. Cheng, F. Lv, O. Dan, and L. Yuan (2026)  SERE: similarity-based expert re-routing for efficient batch decoding in moe models.  arXiv preprint arXiv:2602.07616.

- \[55\] M. Xia, T. Gao, Z. Zeng, and D. Chen (2024)  Sheared LLaMA: accelerating language model pre-training via structured pruning.  In The Twelfth International Conference on Learning Representations,  [Link](https://openreview.net/forum?id=09iOdaeOzp)

- \[56\] F. Xue, Z. Zheng, Y. Fu, J. Ni, Z. Zheng, W. Zhou, and Y. You (2024)  OpenMoE: an early effort on open mixture-of-experts language models.  arXiv preprint arXiv:2402.01739.

- \[57\] R. Zellers, A. Holtzman, Y. Bisk, A. Farhadi, and Y. Choi (2019)  HellaSwag: can a machine really finish your sentence?.  In Proceedings of the 57th Annual Meeting of the Association for Computational Linguistics,  pp. 4791–4800.

- \[58\] B. Zhang and R. Sennrich (2019)  Root mean square layer normalization.  Advances in Neural Information Processing Systems 32.

- \[59\] P. Zhang, G. Zeng, T. Wang, and W. Lu (2024)  Tinyllama: an open-source small language model.  arXiv preprint arXiv:2401.02385.

- \[60\] S. Zhang, S. Roller, N. Goyal, M. Artetxe, M. Chen, S. Chen, C. Dewan, M. Diab, X. Li, X. V. Lin, et al. (2022)  Opt: open pre-trained transformer language models.  arXiv preprint arXiv:2205.01068.

- \[61\] Z. Zhao, E. Wallace, S. Feng, D. Klein, and S. Singh (2021)  Calibrate before use: improving few-shot performance of language models.  In International conference on machine learning,  pp. 12697–12706.

- \[62\] C. Zheng, J. Sun, Y. Gao, E. Xie, Y. Wang, P. Wang, T. Xu, M. Chang, L. Ren, J. Li, et al. (2025)  Understanding the mixture-of-experts with nadaraya-watson kernel.  arXiv preprint arXiv:2509.25913.

- \[63\] S. Zhong, M. Xu, T. Ao, and G. Shi (2025)  Understanding transformer from the perspective of associative memory.  arXiv preprint arXiv:2505.19488.

- \[64\] Y. Zhou, T. Lei, H. Liu, N. Du, Y. Huang, V. Zhao, A. Dai, Z. Chen, Q. Le, and J. Laudon (2022)  Mixture-of-experts with expert choice routing.  Advances in Neural Information Processing Systems 35.

- \[65\] T. Zhu, X. Qu, D. Dong, J. Ruan, J. Tong, C. He, and Y. Cheng (2024)  LLaMA-MoE: building mixture-of-experts from LLaMA with continual pre-training.  In Proceedings of the 2024 Conference on Empirical Methods in Natural Language Processing, Y. Al-Onaizan, M. Bansal, and Y. Chen (Eds.),  Miami, Florida, USA, pp. 15913–15923.  [Link](https://aclanthology.org/2024.emnlp-main.890/), [Document](https://dx.doi.org/10.18653/v1/2024.emnlp-main.890)

- \[66\] B. Zoph, I. Bello, S. Kumar, N. Du, Y. Huang, J. Dean, N. Shazeer, and W. Fedus (2022)  ST-MoE: designing stable and transferable sparse expert models.  arXiv preprint arXiv:2202.08906.
