---
title: "Network Observability: Identification of Observable Islands and Measurement Placement"
doi: "10.1109/mper.1985.5526567"
source: "ieee_pdf"
has_fulltext: true
content_kind: "fulltext"
has_abstract: false
token_estimate: 1705
---

# Network Observability: Identification of Observable Islands and Measurement Placement

sparsity <sup>of</sup> <sup>the</sup> power system <sup>increase.</sup> Furthermore, <sup>the</sup>
effects of telecommunication speed among computers are
examined.

Discussers: Dr. M. S. Kurzny and Th. Van Cutsem


References




[1] H. Mukai and <sup>I.</sup> <sup>N.</sup> Katz, <sup>"Parallel</sup> multi-area <sup>static</sup> <sup>state</sup>

estimation of electric power systems using sparsity,"
Electric Power Problems: The Mathematical Challenge,
ed. by A. M. Erisman, K. W. Neves and M. H. Dwarakanath, SIAM, Philadelphia, <sup>1980.</sup>

[21 <sup>K.</sup> Seidu, <sup>Parallel</sup> <sup>State</sup> <sup>Estimation</sup> <sup>and</sup> <sup>Meter</sup> <sup>Placement</sup>

in Electric Power Systems, D.Sc. Thesis, Washington
University, <sup>St.</sup> Louis, <sup>1983.</sup>


84 SM 580-7
May 1985, pp. <sup>1035-1041</sup>



gain <sup>matrix</sup> <sup>was</sup> already <sup>done</sup> <sup>in</sup> <sup>the</sup> observability <sup>test.</sup> <sup>The</sup>
measurement placement algorithm also makes use of the
triangular <sup>factorization</sup> <sup>of the</sup> gain <sup>matrix</sup> <sup>and</sup> <sup>the</sup> <sup>solution</sup> <sup>of</sup> <sup>a</sup>
linearized state estimation problem. Thus the observability
analysis imposes very <sup>little</sup> <sup>extra</sup> <sup>cost</sup> <sup>in</sup> computation. <sup>Indeed</sup>
it is a fraction of the computation required for the state
estimation algorithm itself. The method is also stable and
robust. The proposed algorithms use essentially the same
subroutines already available in the existing state estimation
program. <sup>The</sup> new approach of this paper <sup>reduces</sup> <sup>the</sup>
observability problem <sup>to</sup> <sup>a</sup> subproblem <sup>of</sup> <sup>a</sup> <sup>more</sup> general <sup>state</sup>
estimation problem, which means simplification in coding,
reduction of interfacing problems, in addition to computa¬
tional savings.
The two algorithms are based on the results derived in [1].
After the presentation of each algorithm in the paper, an

illustrative example is worked out in detail. The algorithms
have been tested extensively on all systems that have been
studied for observability in the published literature. Some test
results on a 14-bus network and a 121-bus network are
included in the paper.

Discusser: Walter L. Snyder, Jr.


References



Network Observability: Identification
of Observable Islands and

Measurement Placement

A. Monticelli* and Felix F. Wu
University <sup>of</sup> California, Berkeley <sup>CA</sup>

The static state estimation for on-line applications in power
system <sup>control</sup> <sup>centers</sup> processes <sup>a</sup> <sup>set</sup> <sup>of</sup> <sup>often</sup> <sup>redundant</sup>
measurements to obtain the best estimate of the state of the
system. <sup>A</sup> power <sup>network</sup> <sup>is</sup> <sup>observable</sup> <sup>if the</sup> <sup>set</sup> <sup>of</sup> <sup>measure¬</sup>
ments makes the state estimation possible. The observability
depends <sup>on</sup> <sup>the</sup> <sup>number</sup> <sup>of</sup> <sup>measurements</sup> <sup>and</sup> <sup>their</sup> geo¬
graphic <sup>distribution.</sup> <sup>Even</sup> if the system is designed to be
observable, temporary unobservability may occur due to
network topology changes or failures in the telecommunica¬
tion systems.



In this paper, first an algorithm is presented which:



(i) tests the observability of the network and
(ii) identifies the observable islands of the network when it




[1] <sup>A.</sup> Monticelli and F. F. Wu, "Network Observability:
Theory," <sup>submitted</sup> <sup>for</sup> presentation <sup>at</sup> <sup>IEEE</sup> <sup>PES</sup> <sup>Summer</sup>

Meeting, Seattle, <sup>WA.</sup>


84 SM 581-5
May 1985, pp. <sup>1042-1048</sup>

Network Observability: Theory
A. Monticelli* and Felix F. Wu
University <sup>of</sup> California, Berkeley <sup>CA</sup>

A complete theory of network observability is presented.
The major points are summarized below:



is not observable.



When the network is not observable, one would like to
know where additional measurements should be placed so
that the network will become observable. In system operation
when temporary unobservability occurs, sometimes it is
possible <sup>to</sup> <sup>add</sup> <sup>some</sup> pseudo-measurements <sup>to</sup> <sup>make</sup> <sup>the</sup>
system <sup>observable.</sup> <sup>In</sup> <sup>such</sup> cases, it is desirable that the
lower quality pseudo-measurements should not contaminate
the state estimation of the observable islands. In this paper an
algorithm is also presented for measurement placement
which

(i) selects a minimal set of additional measurements to
make the network observable
(ii) guarantees the additional measurements would not
contaminate the state estimation results.

The observability analysis is performed during the triangu¬
lar factorization of the gain matrix G. For indentification of
observable islands, usually one solution of a linearized state
estimation is required where the triangular factorization of the


*On leave from Departamento de Engenharia Eletrical,
UNICAMP, Campinas, <sup>S.</sup> P., <sup>Brazil.</sup>

32 _



. A network is said to be observable if, whenever there is

any <sup>nonzero</sup> <sup>flow</sup> <sup>in</sup> <sup>the</sup> network, <sup>at</sup> <sup>least</sup> <sup>one</sup> <sup>of</sup> <sup>the</sup>
measurements should read nonzero. In other words, a
network is observable when all measurements are zero
implies <sup>that</sup> <sup>all</sup> <sup>flows</sup> <sup>are</sup> <sup>zero.</sup>
. A network is observable if and only if the state estimation

can be solved with a unique solution.
. An observability test can be performed based on the

triangluar <sup>factorization</sup> <sup>of</sup> <sup>the</sup> gain <sup>matrix.</sup> It goes as
follows. In carrying out triangular factorization of the
gain <sup>matrix</sup> <sup>G</sup> <sup>whenever</sup> <sup>a</sup> <sup>zero</sup> pivot <sup>is</sup> encountered, <sup>we</sup>
add a 0-pseudo-measurement for the corresponding
node, the effect of that <sup>is</sup> that the 0 is replaced by a <sup>1</sup> in
the triangular factor. The network is observable if only
one zero pivot is encountered in the process and not
observable if more than one zero pivots are encounted.
. By setting the 0-pseudo-measurements of the nodes of



zero pivots to different values and all the other measure


*On leave from Departamento de Engenharia El tétrica,
UNICAMP, Campinas, <sup>S.</sup> <sup>P..</sup> <sup>Brazil.</sup>

_IEEE <sup>Power</sup> Engineering <sup>Review,</sup> May <sup>1985</sup>



Authorized licensed use limited to: Peking University. Downloaded on November 29,2026 at 07:18:35 UTC from IEEE Xplore. Restrictions apply.




