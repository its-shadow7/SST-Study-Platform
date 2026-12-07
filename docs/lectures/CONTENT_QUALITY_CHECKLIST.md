# Educational Content Quality Checklist

Schema validation (`python scripts/seed_db.py`) verifies JSON structure and quiz schema integrity, **not** technical or mathematical correctness. Every new or updated lecture must be reviewed against this checklist:

## 1. Technical & Conceptual Accuracy
- [ ] Protocol classifications are accurate (e.g., BGP is an EGP Path Vector protocol using `AS_PATH`, not an IGP Distance Vector protocol; IEEE 802.1D STP computes a distributed Shortest-Path Tree rooted at the Root Bridge, not a Minimum Spanning Tree).
- [ ] Algorithm termination and complexity bounds match the shown implementation (e.g., Bellman-Ford runs *at most* `V - 1` iterations when early-termination is present).
- [ ] Failure modes and edge cases are stated accurately (e.g., Link State routing eliminates count-to-infinity once LSDBs converge, while transient micro-loops can still occur during asynchronous LSA flooding).

## 2. Mathematical Derivations & Worked Numerical Examples
- [ ] Every formula matches standard notation and scaling factors.
- [ ] Every worked numerical example and quiz numerical option matches its derivation (e.g., Cook's Distance $D_k$, leverage $h_{kk}$, linear ratios).

## 3. Diagrams & Code Snippets
- [ ] Every edge, weight, and arrow direction in ASCII/SVG diagrams matches the adjacency specification, Python trace, and quiz questions in the same lesson.
- [ ] All embedded Python/Java/SQL code snippets parse cleanly and match the surrounding explanation.

## 4. Quiz Quality
- [ ] No duplicate question prompts or ambiguous stems.
- [ ] Question stems agree with `correctOptionIds` (e.g., positive vs. negative framing).
- [ ] Difficulty tags (`easy`, `medium`, `hard`) align with cognitive load.
- [ ] Citations reference verified RFCs, textbooks, or primary documentation without fabricated claims.

## Items Flagged for Human Academic Review
The following minor wording items in existing fixtures were intentionally preserved for instructor review rather than silently rewritten:
1. `content/fixtures/term-5/computer-networks/cn-t5-l06.json` (`q-l06-25`, `opt-2`): States Dijkstra requires a connected or weakly-connected component for reachable vertices (Dijkstra also runs on disconnected graphs, yielding $\infty$ for unreachable vertices).
2. `content/fixtures/term-5/computer-networks/cn-t5-l05.json` (`sec-l05-07` & `q-l05-09`): Attributes RIP directly to BFS; RIP uses distributed Bellman-Ford with unit hop weights (which coincides with BFS hop counts on unweighted graphs).
3. `content/fixtures/term-5/cml/cml-t5-l04.json` (`q-cml-l04-21` explanation): Writes $\sqrt{m}(\hat{\theta} - \theta^*) \xrightarrow{d} \mathcal{N}(0, \sigma^2 (X^T X)^{-1})$, omitting the $1/m$ scaling factor inside $(\frac{1}{m} X^T X)^{-1}$.
4. `content/fixtures/term-5/cml/cml-t5-l15.json` (`q25` explanation): Refers to $X^T X$ as "the covariance matrix" without the $\frac{1}{N-1}$ scalar factor (though $\lambda_i = s_i^2 / (N-1)$ in the same explanation is accurate).
