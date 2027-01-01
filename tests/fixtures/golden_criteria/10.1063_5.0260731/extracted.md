---
title: "A basis-free phase space electronic Hamiltonian that recovers beyond Born–Oppenheimer electronic momentum and current density"
authors: "Tao, Zhen, Qiu, Tian, Bian, Xuezhi, Duston, Titouan, Bradbury, Nadine, Subotnik, Joseph E."
journal: "The Journal of Chemical Physics"
doi: "10.1063/5.0260731"
publication_dates: [{"kind": "unspecified", "value": "2025/04/14", "source": "citation_publication_date"}, {"kind": "unspecified", "value": "2025-04-14", "source": "publish_date"}]
source: "aip_html"
acquisition:
  provider: "aip"
  route: "browser_html"
  representation: "html"
  transport: "browser"
  fallback_used: false
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 28166
---

# A basis-free phase space electronic Hamiltonian that recovers beyond Born–Oppenheimer electronic momentum and current density

Zhen Tao <sup>a)</sup>

(Conceptualization, Data curation, Investigation, Methodology, Writing – original draft, Writing – review & editing)

Department of Chemistry, Princeton University, Princeton, New Jersey 08544, USA

a)Author to whom correspondence should be addressed: [zhen.tao@princeton.edu](mailto:mailto:zhen.tao@princeton.edu)

[0000-0003-0511-7665](https://orcid.org/0000-0003-0511-7665)

Tian Qiu [<sup>b)</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#n1)

(Conceptualization, Data curation, Investigation, Methodology, Writing – original draft, Writing – review & editing)

Department of Chemistry, Princeton University, Princeton, New Jersey 08544, USA

[0000-0001-8510-894X](https://orcid.org/0000-0001-8510-894X)

Xuezhi Bian

(Conceptualization, Data curation, Investigation, Methodology, Writing – original draft, Writing – review & editing)

Department of Chemistry, Princeton University, Princeton, New Jersey 08544, USA

[0000-0001-6445-7462](https://orcid.org/0000-0001-6445-7462)

Titouan Duston

(Investigation, Methodology, Writing – review & editing)

Department of Chemistry, Princeton University, Princeton, New Jersey 08544, USA

[0000-0002-1165-5817](https://orcid.org/0000-0002-1165-5817)

Nadine Bradbury

(Investigation, Methodology, Writing – review & editing)

Department of Chemistry, Princeton University, Princeton, New Jersey 08544, USA

[0000-0002-1214-113X](https://orcid.org/0000-0002-1214-113X)

Joseph E. Subotnik [<sup>c)</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#n2)

(Conceptualization, Data curation, Funding acquisition, Investigation, Methodology, Writing – original draft, Writing – review & editing)

Department of Chemistry, Princeton University, Princeton, New Jersey 08544, USA

[0000-0003-2170-2020](https://orcid.org/0000-0003-2170-2020)

Note: This paper is part of the JCP Special Topic, Festschrift for Abraham Nitzan.

<sup>b)</sup>

[tq4143@princeton.edu](mailto:mailto:tq4143@princeton.edu)

<sup>c)</sup>

[js8441@princeton.edu](mailto:mailto:js8441@princeton.edu)

## Abstract

We present a phase-space electronic Hamiltonian ${\hat{H}}_{PS}$ (parameterized by both nuclear position <strong>*X*</strong> and momentum <strong>*P*</strong>) that boosts each electron into the moving frame of the nuclei that are closest in real space. The final form for the phase space Hamiltonian does not assume the existence of an atomic orbital basis, and relative to standard Born–Oppenheimer theory, the newly proposed one-electron operators can be expressed directly as functions of electronic and nuclear positions and momentum. We show that (*i*) quantum–classical dynamics along such a Hamiltonian maintains momentum conservation and that (*ii*) diagonalizing such a Hamiltonian can recover the electronic momentum and electronic current density reasonably well. In conjunction with other reports in the literature that such a phase-space approach can also recover vibrational circular dichroism spectra, we submit that the present phase-space approach offers a testable and powerful approach to post-BO electronic structure theory. Moreover, the approach is inexpensive and can be immediately applied to simulations of chiral induced spin selectivity experiments (where the transfer of angular momentum between nuclei and electrons is considered critical).

## I. INTRODUCTION

Linear and angular momentum transfer between nuclear and electronic degrees of freedom underlies a wide range of nonadiabatic or non-Born–Oppenheimer (BO) phenomena, including paramagnetic spin lattice relaxation, vibrational circular dichroism (VCD), and perhaps chiral-induced spin-selectivity (CISS).<sup>1–3</sup> Indeed, in the context of recent CISS experiments by the Wasielewski group[<sup>4</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c4) in solution (i.e., not near a metal), it has become clear that there must be a non-trivial exchange of angular momentum between electronic spins and nuclear motion in some photoexcited processes. As such, there is at present an enormous push to develop nonadiabatic methods that can accurately incorporate such non-Born–Oppenheimer momentum transfer between electrons and nuclei.[<sup>5</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c5)

Now, when studying momentum transfer between electrons and nuclei, especially with a focus on spin processes where angular momentum comes in small chunks of *ℏ*, one cannot emphasize enough that proper simulation methods must conserve the total momentum. Ironically, however, most modern dynamical techniques in chemistry fail to enforce such conservation. In particular, for standard mean-field (Ehrenfest) dynamics over a few electronic states, one breaks momentum conservation by using a truncated set of Born–Oppenheimer energy surfaces.<sup>6,7</sup> More generally, even for dynamics on a single surface, the true total momentum is usually not conserved.[<sup>8</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c8) The problem at bottom is that, within the BO approximation, electrons are treated at a very different level of theory from nuclei; electronic states are solved for fixed nuclei and then nuclei are allowed to move, an asymmetry that leads to problems. Most poignantly, for a system composed of nuclei and an even number of electrons, no matter what flavor of Born–Oppenheimer dynamics one applies, the *electronic* momentum will always have an expectation value of zero.<sup>9–12</sup>

### A. Quantum dynamics

Let us now be more precise. To begin our analysis, suppose that one treats the nuclei in a purely quantum-mechanical fashion. For such simulations, one should recognize[<sup>13</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c13) that, within the Born–Oppenheimer representation, the total (nuclear plus electronic) momentum is actually represented by the nuclear momentum. This interpretation follows by noticing that if one constructs adiabatic electronic wavefunction Φ(<strong>*x*</strong>;<strong>*X*</strong>) relative to nuclear positions (<strong>*X*</strong>), so that

$$
\left({\frac{\partial}{\partial\boldsymbol{x}} + \frac{\partial}{\partial\boldsymbol{X}}} \right)\mathrm{Φ}{({\boldsymbol{x};\boldsymbol{X}})} = 0,
$$

(1)

then the matrix elements of the total momentum operator for the total wavefunction Φ(<strong>*x*</strong>; <strong>*X*</strong>)*χ*(<strong>*X*</strong>, *t*) are trivial,

$$
\langle\mathrm{Φ}\chi|\left({\widehat{\boldsymbol{p}} + \widehat{\boldsymbol{P}}} \right)|\mathrm{Φ}\chi\rangle = \langle\chi|\widehat{\boldsymbol{P}}|\chi\rangle \equiv \boldsymbol{P}.
$$

(2)

Equation [(2)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d2) [<sup>13</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c13) follows from the definitions of the electronic and nuclear momentum operators, $\widehat{\boldsymbol{p}} = - i\hslash\frac{\partial}{\partial\boldsymbol{x}}$ and $\widehat{\boldsymbol{P}} = - i\hslash\frac{\partial}{\partial\boldsymbol{X}}$. The total angular momentum can be represented in a similar fashion. Moreover, because the BO potential energy surface is translationally and rotationally invariant to the position of the nuclei, it follows that the quantum mechanical nuclear momentum is conserved. In this vein, one can argue that, according to the mapping above, BO dynamics conserve the total momentum.

At this point, there are two important nuances that must be mentioned. First, in principle, one can run two different flavors of quantum mechanical BO simulations. Namely, (i) one can ignore the gauge potential that arises from the electronic state,

$$
i\hslash\frac{\partial\chi{({\boldsymbol{X},t})}}{\partial t} = \left({\frac{\widehat{\boldsymbol{P}}}{2M} + V_{el}{(\boldsymbol{X})}} \right)\chi{({\boldsymbol{X},t})},
$$

(3)

or (ii) one can include the gauge potential (i.e., the derivative coupling),

$$
i\hslash\frac{\partial\chi{({\boldsymbol{X},t})}}{\partial t} = \left({\frac{{({\widehat{\boldsymbol{P}} - i\hslash\boldsymbol{d}})}^{2}}{2M} + V_{el}{(\boldsymbol{X})}} \right)\chi{({\boldsymbol{X},t})},
$$

(4)

$$
\boldsymbol{d} \equiv \langle\mathrm{Φ}{(\boldsymbol{X})}|\frac{\partial}{\partial\boldsymbol{X}}|\mathrm{Φ}{(\boldsymbol{X})}\rangle.
$$

(5)

Here, *V*<sub>*el*</sub>(<strong>*X*</strong>) is the electronic energy. Both Eqs. [(3)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d3) and [(4)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d4) conserve the total nuclear momentum, but only with Eq. [(4)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d4)—where the gauge potential represents the momentum of the electrons—can one interpret the conservation of the nuclear momentum to really represent the conservation of the total momentum.

Second, and even more importantly, one must note that, even with Eq. [(4)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d4), the notion that BO dynamics conserve the *total* momentum of a system of nuclei and electrons is somewhat limiting. For example, note that for the case of a system composed of nuclei and an even number of electrons, the gauge potential is exactly zero (and there is no electronic momentum as stated above). Thus, although the “total” momentum is conserved, the BO approximation sometimes conserves momentum by setting the electronic momentum to zero—which is not very satisfying.

### B. Mixed quantum-classical dynamics

Consider next the case where the nuclei are treated classically. For classical BO dynamics, it is standard to run simple Newtonian dynamics where one ignores any trace of the gauge potential,

$$
M\ddot{\boldsymbol{X}} = - \frac{\partial V_{el}}{\partial\boldsymbol{X}}.
$$

(6)

As a result, just as for quantum dynamics, such BO simulations conserve the nuclear momentum rather than the total nuclear plus electronic momentum.[<sup>8</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c8) Moreover, just as for quantum dynamics, one can partially rectify this lack of total momentum conservation by including the effect of the gauge potential. Within semiclassical theory, the relevant term that must be included[<sup>14</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c14) is the Berry pseudomagnetic force,[<sup>8</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c8) which depends on both nuclear velocity and Berry curvature (curl of the derivative coupling),

$$
M\ddot{\boldsymbol{X}} = - \frac{\partial V_{el}}{\partial\boldsymbol{X}} + i\hslash{({\nabla_{\boldsymbol{X}} \times \boldsymbol{d}})}\dot{\boldsymbol{X}}.
$$

(7)

Indeed, over the past several years, several research groups in the chemical<sup>15,16</sup> and physical communities[<sup>17</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c17) have explored *ab initio* BO dynamics that include Berry forces, in or out of magnetic fields, both in gas and solid phases. Unfortunately, however, running such *ab initio* dynamics has several limitations. (*i*) First, in agreement with the quantum case, the Berry force is always exactly zero for a (nondegenerate) system with an even number of electrons; for a nonzero Berry force, one requires either the presence of an external magnetic field or a system with an odd number of electrons and spin–orbit coupling—although in the latter case, because of Kramers degeneracy, fixing an adiabatic state to walk along is difficult and not quite well-defined.[<sup>7</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c7) (*ii*) Second, the cost of evaluating a Berry force can be quite large. (*iii*) Third, there is no feedback from the nuclear dynamics on the single-state electronic dynamics, so that all electronic observables remain uncorrected. (*iv*) Fourth, there is no way to apply a Berry force in a nonadiabatic context,[<sup>18</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c18) and thus, these simulations cannot be used to study momentum transfer during passage through curve crossings (which would represent a meaningful extension of Landau–Zener theory[<sup>19</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c19)).

Regarding the final criticism above, one can go beyond BO dynamics and, in principle, run Ehrenfest dynamics with a non-abelian force (as suggested by Takatsuka<sup>20,21</sup> and Krishna[<sup>22</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c22)) so as to recover momentum conservation.[<sup>7</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c7) However, the cost of evaluating the non-abelian Berry curvature is enormous, and the introduction of mean-field dynamics introduces other approximations one would like to avoid (e.g., a lack of branching and the incorrect equilibrium distribution<sup>23,24</sup>). Furthermore, the third criticism noted above for running BO dynamics with a Berry force (i.e., the lack of electronic feedback) remains a problem.

### C. Outlook

For all the reasons above, developing inexpensive fully momentum-conserving nonadiabatic equations of motion for nuclei and electrons is a priority for chemical and condensed matter physics; for the most efficient approach, of course, mixed quantum–classical dynamics are ideal. Before concluding this introduction, we note that, so far, we have limited our discussion on mixed quantum–classical above to those techniques that represent the quantum nuclear wavepacket with an ensemble of independent trajectories. It is worth noting that exact factorization techniques<sup>25–28</sup> offer a very different flavor of mixed quantum–classical dynamics, one where angular momentum is conserved.[<sup>5</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c5) That being said, despite advances in developing coupled trajectory approaches,<sup>29–31</sup> it will always be true that techniques utilizing independent trajectories will always allow one to study much larger systems than is possible with techniques utilizing ensembles of interacting trajectories. Thus, in this article, we focus on momentum-conservation within independent trajectories with an eye on large-scale future simulations.

## II. PHASE SPACE ELECTRONIC STRUCTURE METHODS

In this vein, a very enticing alternative, inexpensive strategy to BO theory, is to run dynamics along what we will call phase-space adiabats. The notion of developing self-consistent approaches to electronic transitions through eikonal transformations goes back many decades,<sup>32,33</sup> and similar approaches with time-dependent Hamiltonians were derived by Berry in the 1980s (labeled superadiabats<sup>34,35</sup>), but for our purposes, the cleanest notion of a phase space electronic Hamiltonian for quantum–classical dynamics was written down 15 years ago by Shenvi.[<sup>36</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c36) The basis idea of a phase-space electronic Hamiltonian is to diagonalize the electronic Hamiltonian that depends parametrically on both nuclear position (<strong>*X*</strong>) and momentum (<strong>*P*</strong>). Guided by the form of the Schrodinger equation in the usual BO basis (and the previous work or others<sup>32–35</sup>), Shenvi diagonalized a phase-space Hamiltonian of the form

$$
\begin{aligned} {{\hat{H}}_{\text{Shenvi}}{({\boldsymbol{X},\boldsymbol{P}})}} & {= \sum\limits_{\mathit{IJK,A}}\frac{1}{2M_{A}}\left({\boldsymbol{P}_{A}\delta_{IJ} - i\hslash\boldsymbol{d}_{IJ}^{A}} \right) \cdot \left({\boldsymbol{P}_{A}\delta_{JK} - i\hslash\boldsymbol{d}_{JK}^{A}} \right)|\mathrm{Φ}_{I}\rangle\langle\mathrm{Φ}_{K}|} \\ & {\hspace{1em} + \sum\limits_{K}E_{KK}{(\boldsymbol{X})}|\mathrm{Φ}_{K}\rangle\langle\mathrm{Φ}_{K}|.} \end{aligned}
$$

(8)

A brief interlude about the notations is given as follows: Here, *A*, *B*, … denote the index of atoms, <strong>*P*</strong><sub>*A*</sub> denotes the nuclear momentum of atom *A*, and, more generally, all quantities that are **bold** represent vectors (or matrix when stated explicitly) in $\mathbb{R}^{3}$ Euclidean space. <strong>*X*</strong> is shorthand for \{<strong>*X*</strong>\} = (<strong>*X*</strong><sub>*A*</sub>, <strong>*X*</strong><sub>*B*</sub>, …), representing the collection of all nuclear positions, and <strong>*P*</strong> is shorthand for \{<strong>*P*</strong>\} = (<strong>*P*</strong><sub>*A*</sub>, <strong>*P*</strong><sub>*B*</sub>, …), representing the collection of all nuclear momenta. *I*, *J*, *K* index electronic states. $\boldsymbol{d}_{JK}^{A} = \langle\mathrm{Φ}_{J}|\frac{\partial}{\partial\boldsymbol{X}_{A}}|\mathrm{Φ}_{K}\rangle$ is the derivative coupling vector between the eigenstates |Φ<sub>*J*</sub>⟩ and |Φ<sub>*K*</sub>⟩ of the conventional electronic Hamiltonian, where ${\hat{H}}_{el}|\mathrm{Φ}_{K}\rangle = E_{K}|\mathrm{Φ}_{K}\rangle$. Although they do not appear in Eq. [(8)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d8), $\widehat{\boldsymbol{x}}$, $\widehat{\boldsymbol{p}}$, $\widehat{\boldsymbol{l}}$, and $\widehat{\boldsymbol{s}}$ will denote the electronic position, linear momentum, orbital angular momentum, and spin operators, respectively. All quantities with a hat are electronic operators.

Trajectories propagated along the eigensurfaces from diagonalizing the Shenvi Hamiltonian in Eq. [(8)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d8) do conserve total momentum.[<sup>37</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c37) Unfortunately, however, these dynamics also suffer from several problems. First, the derivative coupling vector is known to diverge near avoided crossings, leading to numerical instability during dynamics using the phase-space Hamiltonian in Eq. [(8)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d8). Second, such derivative couplings are not even well-defined in the case of degenerate states. Third, building the phase-space Hamiltonian in Eq. [(8)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d8) involves computing *N*(*N* + 1)/2 derivative coupling vectors, each of which can be computationally expensive, and for dynamics, one would require the *derivatives* of these vectors—which would be even more expensive. Motivated by these problems, in Ref. [38](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c38), we demonstrated that in an atomic orbital (AO) basis, one can construct many other phase-space Hamiltonians \[where we approximate the derivative couplings $\boldsymbol{d}_{IJ}^{A}$ in Eq. [(8)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d8) by a to-be determined operator ${\widehat{\mathbf{Γ}}}^{A}$\] that can satisfy momentum conservation, provided the Hamiltonian is solved in an AO basis. In this article, we will now show that momentum conservation requires no such AO basis, and we will demonstrate that a meaningful Hamiltonian can indeed be constructed by boosting each electron into a frame of the local nucleus.

If ${\hat{H}}_{el}$ is the usual electronic Hamiltonian, consider a phase-space electronic Hamiltonian of the form

$$
{\hat{H}}_{\text{PS}}{({\boldsymbol{X},\boldsymbol{P}})} = \sum\limits_{A}\frac{1}{2M_{A}}\left({\boldsymbol{P}_{A} - i\hslash{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}} \right) \cdot \left({\boldsymbol{P}_{A} - i\hslash{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}} \right) + {\hat{H}}_{el}{(\boldsymbol{X})},
$$

(9)

with eigenvalues and eigenvectors

$$
{\hat{H}}_{\text{PS}}{({\boldsymbol{X},\boldsymbol{P}})}|\mathrm{Ψ}_{\text{PS}}{({\boldsymbol{X},\boldsymbol{P}})}\rangle = E_{\text{PS}}{({\boldsymbol{X},\boldsymbol{P}})}|\mathrm{Ψ}_{\text{PS}}{({\boldsymbol{X},\boldsymbol{P}})}\rangle.
$$

(10)

To simplify our notation, we drop the dependence of the phase space wavefunction on nuclear position and momentum from now on. The equations of motion for the corresponding Hamiltonian mechanics are

$$
\dot{\boldsymbol{X}} = \frac{\partial E_{\text{PS}}}{\partial\boldsymbol{P}},\hspace{2.77695pt}\hspace{2.77695pt}\hspace{2.77695pt}\hspace{2.77695pt}\hspace{2.77695pt}\dot{\boldsymbol{P}} = - \frac{\partial E_{\text{PS}}}{\partial\boldsymbol{X}}.
$$

(11)

Obviously, such Hamilton’s equations conserve energy. In what follows, we will prove that the dynamics in Eq. [(11)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d11) conserve linear and angular momentum, provided that the ${\widehat{\mathbf{Γ}}}_{A}$ operator satisfies four constraints,

$$
- i\hslash\sum\limits_{A}{\widehat{\mathbf{Γ}}}_{A} + \widehat{\boldsymbol{p}} = 0,
$$

(12)

$$
\left\lbrack {- i\hslash\sum\limits_{B}\frac{\partial}{\partial\boldsymbol{X}_{B}} + \widehat{\boldsymbol{p}},{\widehat{\mathbf{Γ}}}_{A}} \right\rbrack = 0,
$$

(13)

$$
- i\hslash\sum\limits_{A}\boldsymbol{X}_{A} \times {\widehat{\mathbf{Γ}}}_{A} + \widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}} = 0,
$$

(14)

$$
\left\lbrack {- i\hslash\sum\limits_{B}\left({\boldsymbol{X}_{B} \times \frac{\partial}{\partial\boldsymbol{X}_{B}}} \right)_{\gamma} + {\hat{l}}_{\gamma} + {\hat{s}}_{\gamma},{\widehat{\mathrm{Γ}}}_{A\delta}} \right\rbrack = i\hslash\sum\limits_{\alpha}\epsilon_{\alpha\gamma\delta}{\widehat{\mathrm{Γ}}}_{A\alpha},
$$

(15)

where “×” represents the cross product between two vectors in $\mathbb{R}^{3}$. Note that Eqs. [(12)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d12)–[(15)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d15) are satisfied exactly by the derivative couplings \[if we substitute <strong>*d*</strong> for **Γ** as in Eq. [(8)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d8)\].[<sup>13</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c13) In other words, here, we are approximating the derivative couplings by a $\widehat{\mathbf{Γ}}$ operator (which is to be determined). Intuitively, Eqs. [(12)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d12) and [(14)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d14) insist that the electronic eigenfunctions of ${\hat{H}}_{\text{PS}}$ will be expressed in coordinates relative to the nuclei: when the nuclei translate, the electrons gain momentum \[Eq. [(12)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d12)\]; when the nuclei rotate, the electrons gain angular momentum \[Eq. [(14)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d14)\]. Equations [(13)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d13) and [(15)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d15) dictate that the form of the ${\widehat{\mathbf{Γ}}}_{A}$ operators is unchanged if we displace or reorient the molecule.

### A. Translational and rotational invariance of the phase space energy

Let us now demonstrate that, with Eqs. [(13)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d13) and [(15)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d15) satisfied, the phase space eigenenergy is translationally and rotationally invariant.

To prove translational and rotational invariance, we need to show

$$
\sum\limits_{A}\frac{\partial E_{PS}}{\partial\boldsymbol{X}_{A}} = 0,
$$

(16)

$$
\sum\limits_{A}\boldsymbol{X}_{A} \times \frac{\partial E_{PS}}{\partial\boldsymbol{X}_{A}} = 0.
$$

(17)

By the Hellmann–Feynman theorem,

$$
\sum\limits_{A}\frac{\partial E_{PS}}{\partial\boldsymbol{X}_{A}} = \sum\limits_{A}\langle\mathrm{Ψ}_{\text{PS}}|\frac{\partial{\hat{H}}_{PS}}{\partial\boldsymbol{X}_{A}}|\mathrm{Ψ}_{\text{PS}}\rangle,
$$

(18)

$$
\sum\limits_{A}\boldsymbol{X}_{A} \times \frac{\partial E_{PS}}{\partial\boldsymbol{X}_{A}} = \sum\limits_{A}\boldsymbol{X}_{A} \times \langle\mathrm{Ψ}_{\text{PS}}|\frac{\partial{\hat{H}}_{PS}}{\partial\boldsymbol{X}_{A}}|\mathrm{Ψ}_{\text{PS}}\rangle.
$$

(19)

Using Eqs. [(13)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d13) and [(15)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d15), we have the commutation relations

$$
\left\lbrack {- i\hslash\sum\limits_{B}\frac{\partial}{\partial\boldsymbol{X}_{B}} + \widehat{\boldsymbol{p}},{\hat{H}}_{PS}} \right\rbrack = 0,
$$

(20)

$$
\left\lbrack {- i\hslash\sum\limits_{B}\left({\boldsymbol{X}_{B} \times \frac{\partial}{\partial\boldsymbol{X}_{B}}} \right) + \widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}},{\hat{H}}_{PS}} \right\rbrack = 0.
$$

(21)

Equations [(18)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d18) and [(19)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d19) then become

$$
\begin{aligned} {\sum\limits_{A}\frac{\partial E_{PS}}{\partial\boldsymbol{X}_{A}}} & {= - \langle\mathrm{Ψ}_{\text{PS}}|{\lbrack{\widehat{\boldsymbol{p}},{\hat{H}}_{PS}}\rbrack}|\mathrm{Ψ}_{\text{PS}}\rangle} \\ & {= E_{PS}\left({\langle\mathrm{Ψ}_{\text{PS}}|\widehat{\boldsymbol{p}}\mathrm{Ψ}_{\text{PS}}\rangle - \langle\widehat{\boldsymbol{p}}\mathrm{Ψ}_{\text{PS}}|\mathrm{Ψ}_{\text{PS}}\rangle} \right) = 0,} \end{aligned}
$$

(22)

$$
\begin{aligned} & {\sum\limits_{A}\boldsymbol{X}_{A} \times \frac{\partial E_{PS}}{\partial\boldsymbol{X}_{A}}} \\ & {\hspace{2em} = - \langle\mathrm{Ψ}_{\text{PS}}|{\lbrack{\widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}},{\hat{H}}_{PS}}\rbrack}|\mathrm{Ψ}_{\text{PS}}\rangle} \\ & {\hspace{2em} = E_{PS}\left({\langle\mathrm{Ψ}_{\text{PS}}|{({\widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}})}\mathrm{Ψ}_{\text{PS}}\rangle - \langle{({\widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}})}\mathrm{Ψ}_{\text{PS}}|\mathrm{Ψ}_{\text{PS}}\rangle} \right)} \\ & {\hspace{2em} = 0.} \end{aligned}
$$

(23)

### B. Momentum conservation

To prove momentum conservation, we evaluate the total linear and angular momentum (which is the sum of the nuclear and electronic components),

$$
\boldsymbol{P}^{\text{tot}} = \sum\limits_{A}M_{A}{\dot{\boldsymbol{X}}}_{A} + \langle\mathrm{Ψ}_{\text{PS}}|\widehat{\boldsymbol{p}}|\mathrm{Ψ}_{\text{PS}}\rangle,
$$

(24)

$$
\boldsymbol{L}^{\text{tot}} = \sum\limits_{A}M_{A}\boldsymbol{X}_{A} \times {\dot{\boldsymbol{X}}}_{A} + \langle\mathrm{Ψ}_{\text{PS}}|\widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}|\mathrm{Ψ}_{\text{PS}}\rangle.
$$

(25)

Now, using Eqs. [(9)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d9) and [(11)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d11), it follows that the nuclear kinetic momentum is

$$
M_{A}{\dot{\boldsymbol{X}}}_{A} = \boldsymbol{P}_{A} - i\hslash\langle\mathrm{Ψ}_{\text{PS}}|{\widehat{\mathbf{Γ}}}_{A}|\mathrm{Ψ}_{\text{PS}}\rangle.
$$

(26)

If one plugs Eqs. [(12)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d12), [(14)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d14), and [(26)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d26) into Eqs. [(24)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d24) and [(25)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d25), the result is <strong>*P*</strong><sup>tot</sup> = ∑<sub>*A*</sub><strong>*P*</strong><sub>*A*</sub> and <strong>*L*</strong><sup>tot</sup> = ∑<sub>*A*</sub><strong>*L*</strong><sub>*A*</sub>. Finally, momentum conservation follows from Eq. [(11)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d11) by noting that the phase-space energy *E*<sub>PS</sub>(<strong>*X*</strong>, <strong>*P*</strong>) is invariant to translation and rotation, as proven in Sec. [II A](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#91171685).

## III. FORM OF **Γ** IN EQ. [(9)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d9)

At this stage, the only remaining questions are (*i*) how to properly choose the ${\widehat{\mathbf{Γ}}}_{A}$ operators in Eq. [(9)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d9) and (*ii*) how to judge the merit of that choice. We will address question (*i*) shortly, but as for question (*ii*), we are aware of two means for evaluating the accuracy of a phase-space Hamiltonian and its advantages over a BO electronic Hamiltonian. First, as is well known,<sup>11,39</sup> one can show that if one properly includes non-Born–Oppenheimer effects to first order, an electronic eigenstate (|Φ⟩) with zero momentum $({\left\langle {\mathrm{Φ}|\widehat{\boldsymbol{p}}|\mathrm{Φ}} \right\rangle = \mathbf{0}})$ is perturbed into an electronic eigenstate $({|\widetilde{\mathrm{Ψ}}\rangle})$ with non-zero momentum, equal to $\langle\widetilde{\mathrm{Ψ}}|\widehat{\boldsymbol{p}}|\widetilde{\mathrm{Ψ}}\rangle = md/dt{\langle{\mathrm{Φ}|\widehat{\boldsymbol{x}}|\mathrm{Φ}}\rangle}$. See more discussion below in Sec. [IV B](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#91171733). Second, a strong phase-space electronic approach should yield a good estimate for the electronic current density, which is essential for recovering the missing velocity-form of the electronic dipole moment and the magnetic dipole moment within BO theory.<sup>11,40</sup> These quantities contribute directly to the electronic component of the rotational strength that is observed in vibrational circular dichroism.<sup>12,41</sup> These two constraints will allow us to verify the validity of any phase space Hamiltonian. In the present article, we will investigate how well one recovers electronic momentum and electronic current density according to the continuity equation; in a separate paper, we have already demonstrated that accurate VCD signals can indeed be recovered with this phase space approach.<sup>42,43</sup>

The simplest physical model for the **Γ**-couplings in Eq. [(9)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d9) arises from the realization that in an AO basis, whenever a nucleus moves, that nuclear motion drags along an electronic orbital that leads to a trivial derivative coupling. As an example, consider a hydrogen atom moving in free space in the *x*-direction with an electron occupying a hydrogenic 3<em>p</em><sub>*x*</sub> orbital that translates with the nucleus. If one evaluates the derivative coupling between the hydrogenic 3<em>p</em><sub>*x*</sub> and 1<em>s</em> orbitals, one finds a nonzero value—even though such a value is clearly eliminated by moving to a center of mass frame. This trivial component of the derivative coupling was recognized long ago and is often labeled a “Bates factor”[<sup>44</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c44) or “electron translation factor” (ETF).<sup>45–50</sup> Moreover, although translations are much easier to evaluate than rotations, the same physical mechanism also occurs whenever the nuclei of a given molecule rotate, and one can also identify “electron rotation factors” (ERFs)<sup>51,52</sup>.

Thus, a natural choice for the **Γ**-couplings is to set

$$
{\widehat{\mathbf{Γ}}}_{A} = \sum\limits_{i}\mathbf{Γ}_{A}'{({{\widehat{\boldsymbol{x}}}_{i},{\widehat{\boldsymbol{p}}}_{i}})} + \sum\limits_{i}\mathbf{Γ}_{A}^{''}{({{\widehat{\boldsymbol{x}}}_{i},{\widehat{\boldsymbol{p}}}_{i}})},
$$

(27)

where the sum over *i* represents a sum over electrons, ${\widehat{\mathbf{Γ}}}_{A}'$ is an ETF operator, and ${\widehat{\mathbf{Γ}}}_{A}^{''}$ is an ERF operator. Encouragingly, within the context of quantum chemistry calculations in an AO basis (where explicit forms for ETFs and ERFs are known), we have recently demonstrated that phase-space dynamics using Eq. [(27)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d27) recovers the correct electronic momentum[<sup>38</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c38) as well as quite accurate VCD signals for three small chiral molecules.[<sup>42</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c42) Unfortunately, however, all previous phase-space calculations relied on an AO basis (in order to construct $\widehat{\mathbf{Γ}}$) and, thus, could not probe solid state systems in a plane wave basis (which is very limiting). Furthermore, empirically one finds that using the $\widehat{\mathbf{Γ}}$ from Ref. [52](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c52), it is difficult to converge VCD results[<sup>43</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c43) and satisfy the electronic continuity equation (shown in Sec. [IV](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#91171717)) as a function of basis set size (which is both a theoretical and a practical limitation).

### A. Basis-free form of ${\widehat{\mathbf{Γ}}}'$ from ETF operators

To move beyond an AO basis, let us make the ansatz that we divide up all free space according to regions labeled by the closest nucleus (in the spirit of a Voronoi diagram[<sup>53</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c53)), and electrons are boosted relative to the motion of the nucleus that labels their location. Mathematically, we imagine constructing a space-partitioning operator $\mathrm{Θ}_{A}{(\widehat{\boldsymbol{x}})}$ (${\widehat{\mathrm{Θ}}}_{A}$ as a shorthand) that satisfies the following:

1. ${\widehat{\mathrm{Θ}}}_{A} \equiv \mathrm{Θ}_{A}{(\widehat{\boldsymbol{x}})}$ is positive definite.
2. $\sum_{A}\mathrm{Θ}_{A}{(\widehat{\boldsymbol{x}})} = 1$.
3. Θ<sub>*A*</sub>(<strong>*x*</strong>) ≫ Θ<sub>*B*</sub>(<strong>*x*</strong>) for ‖<strong>*x*</strong> − <strong>*X*</strong><sub>*A*</sub>‖ ≪ ‖<strong>*x*</strong> − <strong>*X*</strong><sub>*B*</sub>‖.

One example of this kind is to define $\mathrm{Θ}_{A}{(\widehat{\boldsymbol{x}})}$ as

$$
\mathrm{Θ}_{A}{(\widehat{\boldsymbol{x}})} = \frac{Q_{A}e^{- |\widehat{\boldsymbol{x}} - \boldsymbol{X}_{A}|^{2}/\sigma^{2}}}{\sum_{B}Q_{B}e^{- |\widehat{\boldsymbol{x}} - \boldsymbol{X}_{B}|^{2}/\sigma^{2}}},
$$

(28)

where *Q*<sub>*A*</sub> is the bare nuclear charge of atom *A* and *σ* is a parameter that determines the length scale over which we partition unity (and can be determined empirically). Alternatively, one can also imagine using the nuclear mass *M*<sub>*A*</sub> as a prefactor,

$$
\mathrm{Θ}_{A}{(\widehat{\boldsymbol{x}})} = \frac{M_{A}e^{- |\widehat{\boldsymbol{x}} - \boldsymbol{X}_{A}|^{2}/\sigma^{2}}}{\sum_{B}M_{B}e^{- |\widehat{\boldsymbol{x}} - \boldsymbol{X}_{B}|^{2}/\sigma^{2}}}.
$$

(29)

Note that for most systems, the nuclear mass *M*<sub>*A*</sub> is usually proportional to the nuclear charge *Q*<sub>*A*</sub>, so that the differences between Eqs. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28) and [(29)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d29) need not be enormous. Note also that any positive prefactor will preserve conditions 1–3 above, so one can also employ combinations of mass and charge, etc., in the choice of $\mathrm{Θ}_{A}{(\widehat{\boldsymbol{x}})}$.

For linear momentum conservation, one must satisfy Eq. [(12)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d12). We distribute this condition as follows (between ETFs and ERFs):

$$
\sum\limits_{A}{\widehat{\mathbf{Γ}}}_{A}' = \frac{1}{i\hslash}\widehat{\boldsymbol{p}},
$$

(30)

$$
\sum\limits_{A}{\widehat{\mathbf{Γ}}}_{A}^{''} = 0.
$$

(31)

Let us multiply the R.H.S. of Eq. [(30)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d30) on the left (and then on the right) by $\sum_{A}{\widehat{\mathrm{Θ}}}_{A}$ and then take the average. The result is

$$
\sum\limits_{A}{\widehat{\mathbf{Γ}}}_{A}' = \frac{1}{2i\hslash}\sum\limits_{A}\left({{\widehat{\mathrm{Θ}}}_{A}\widehat{\boldsymbol{p}} + \widehat{\boldsymbol{p}}{\widehat{\mathrm{Θ}}}_{A}} \right),
$$

(32)

which suggests the following expression for ${\widehat{\mathbf{Γ}}}_{A}'$:

$$
{\widehat{\mathbf{Γ}}}_{A}' = \frac{1}{2i\hslash}\left({{\widehat{\mathrm{Θ}}}_{A}\widehat{\boldsymbol{p}} + \widehat{\boldsymbol{p}}{\widehat{\mathrm{Θ}}}_{A}} \right).
$$

(33)

It can be shown easily that ${\widehat{\mathbf{Γ}}}_{A}'$ defined by Eq. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) is anti-Hermitian (note that both ${\widehat{\mathrm{Θ}}}_{A}$ and $\widehat{\boldsymbol{p}}$ are Hermitian), which is crucial for constructing a phase-space electronic Hamiltonian.

### B. Basis-free form of ${\widehat{\mathbf{Γ}}}^{''}$ from ERF operators

Given the definition of ${\widehat{\mathbf{Γ}}}_{A}'$ in Eq. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33), Eq. [(14)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d14) becomes

$$
\begin{aligned} {\sum\limits_{A}\boldsymbol{X}_{A} \times {\widehat{\mathbf{Γ}}}_{A}^{''}} & {= \frac{1}{i\hslash}{({\widehat{\boldsymbol{x}} \times \widehat{\boldsymbol{p}} + \widehat{\boldsymbol{s}}})} - \sum\limits_{A}\boldsymbol{X}_{A} \times {\widehat{\mathbf{Γ}}}_{A}'} \\ & {= \frac{1}{2i\hslash}\sum\limits_{A}\left({{({\widehat{\boldsymbol{x}} - \boldsymbol{X}_{A}})} \times {({{\widehat{\mathrm{Θ}}}_{A}\widehat{\boldsymbol{p}}})}} \right.} \\ & {\hspace{1em} + \left. {{({\widehat{\boldsymbol{x}} - \boldsymbol{X}_{A}})} \times {({\widehat{\boldsymbol{p}}{\widehat{\mathrm{Θ}}}_{A}})} + 2\widehat{\boldsymbol{s}}{\widehat{\mathrm{Θ}}}_{A}} \right),} \end{aligned}
$$

(34)

If one defines

$$
\begin{aligned} {\widehat{\boldsymbol{J}}}_{A} & {= \frac{1}{2i\hslash}\left({{({\widehat{\boldsymbol{x}} - \boldsymbol{X}_{A}})} \times {({{\widehat{\mathrm{Θ}}}_{A}\widehat{\boldsymbol{p}}})}} \right.} \\ & {\hspace{1em} + \left. {{({\widehat{\boldsymbol{x}} - \boldsymbol{X}_{A}})} \times {({\widehat{\boldsymbol{p}}{\widehat{\mathrm{Θ}}}_{A}})} + 2\widehat{\boldsymbol{s}}{\widehat{\mathrm{Θ}}}_{A}} \right),} \end{aligned}
$$

(35)

Equation [(34)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d34) can be written succinctly as

$$
\sum\limits_{A}\boldsymbol{X}_{A} \times {\widehat{\mathbf{Γ}}}_{A}^{''} = \sum\limits_{A}{\widehat{\boldsymbol{J}}}_{A}.
$$

(36)

Let us now show that if one defines ${\widehat{\mathbf{Γ}}}_{A}^{''}$ as

$$
{\widehat{\mathbf{Γ}}}_{A}^{''} = - \sum\limits_{B}\zeta_{AB}\left({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}} \right) \times \left({\boldsymbol{K}_{B}^{- 1}{\widehat{\boldsymbol{J}}}_{B}} \right),
$$

(37)

both Eqs. [(31)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d31) and [(36)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d36) can be satisfied, given a proper choice of the unknown vector $\boldsymbol{X}_{B}^{0}$ and a to-be-determined 3 × 3 matrix <strong>*K*</strong><sub>*B*</sub>. In Eq. [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37), in order to ensure that ${\mathbf{Γ}^{''}}_{A}$ is localized around atom *A*, we introduce a weighting factor *ζ*<sub>*AB*</sub>. Here, the function *ζ*<sub>*AB*</sub> = *ζ*(<strong>*X*</strong><sub>*A*</sub>, <strong>*X*</strong><sub>*B*</sub>) is a function of |<strong>*X*</strong><sub>*A*</sub> − <strong>*X*</strong><sub>*B*</sub>| (although not necessarily a symmetric function of *A* and *B*), and $\boldsymbol{X}_{B}^{0}$ is intuitively a local center of mass around atom *B*. In practice, for ${\widehat{\mathbf{Γ}}}_{A}^{''}$ to operate locally on electrons near atom *A*, we require *ζ*<sub>*AB*</sub> to vanish for large separations of <strong>*X*</strong><sub>*A*</sub> and <strong>*X*</strong><sub>*B*</sub>, and we set

$$
\zeta_{AB} = M_{A}e^{- |\boldsymbol{X}_{A} - \boldsymbol{X}_{B}|^{2}/\beta_{AB}^{2}}.
$$

(38)

Equation [(38)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d38) enforces locality through a parameter *β*<sub>*AB*</sub>. The importance of the mass prefactor *M*<sub>*A*</sub> can be understood as follows: if we ignore the exponential in Eq. [(38)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d38) and set *ζ*<sub>*AB*</sub> = *M*<sub>*A*</sub>, then $\boldsymbol{X}_{B}^{0}$ becomes the nuclear center of mass, and <strong>*K*</strong><sub>*B*</sub> is the total nuclear moment of inertia matrix relative to the center of mass; see the discussion below.

Inserting Eq. [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37) into Eq. [(31)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d31), one can rewrite the necessary constraint as

$$
\sum\limits_{AB}\zeta_{AB}\left({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}} \right) \times \left({\boldsymbol{K}_{B}^{- 1}{\widehat{\boldsymbol{J}}}_{B}} \right) = 0.
$$

(39)

The simplest way to satisfy Eq. [(39)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d39) \[and therefore Eq. [(31)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d31)\] is to set

$$
\sum\limits_{A}\zeta_{AB}\left({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}} \right) = 0,
$$

(40)

which suggests that we define a local average position,

$$
\boldsymbol{X}_{B}^{0} = \frac{\sum_{A}\zeta_{AB}\boldsymbol{X}_{A}}{\sum_{A}\zeta_{AB}}.
$$

(41)

Next, inserting Eq. [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37) into Eq. [(36)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d36), one finds that the constraint has the form

$$
- \sum\limits_{A}\boldsymbol{X}_{A} \times \left({\sum\limits_{B}\zeta_{AB}\left({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}} \right) \times \left({\boldsymbol{K}_{B}^{- 1}{\widehat{\boldsymbol{J}}}_{B}} \right)} \right) = \sum\limits_{B}{\widehat{\boldsymbol{J}}}_{B}.
$$

(42)

The most natural way to satisfy the above equation is to set

$$
- \sum\limits_{A}\boldsymbol{X}_{A} \times \left({\zeta_{AB}\left({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}} \right) \times \left({\boldsymbol{K}_{B}^{- 1}{\widehat{\boldsymbol{J}}}_{B}} \right)} \right) = {\widehat{\boldsymbol{J}}}_{B}.
$$

(43)

This ansatz suggests that we define the matrix <strong>*K*</strong><sub>*B*</sub> such that for any arbitrary vector <strong>*v*</strong> and in particular, $\boldsymbol{v} \equiv \boldsymbol{K}_{B}^{- 1}{\widehat{\boldsymbol{J}}}_{B}$, one has

$$
\boldsymbol{K}_{B}\boldsymbol{v} = - \sum\limits_{A}\boldsymbol{X}_{A} \times \left({\zeta_{AB}\left({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}} \right) \times \boldsymbol{v}} \right)
$$

(44)

$$
\left. \Rightarrow\boldsymbol{K}_{B} = - \sum\limits_{A}\zeta_{AB}\left({{({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}})}\boldsymbol{X}_{A}^{\top} - \boldsymbol{X}_{A}^{\top}{({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}})}\mathcal{I}_{3}} \right) \right.
$$

(45)

$$
= \sum\limits_{A}\zeta_{AB}\left({{({\boldsymbol{X}_{A}^{\top}\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0\top}\boldsymbol{X}_{B}^{0}})}\mathcal{I}_{3} - {({\boldsymbol{X}_{A}\boldsymbol{X}_{A}^{\top} - \boldsymbol{X}_{B}^{0}\boldsymbol{X}_{B}^{0\top}})}} \right),
$$

(46)

where $\mathcal{I}_{3}$ is a 3 by 3 identity matrix. Note that we have invoked Eq. [(40)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d40) in deriving Eq. [(46)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d46).

### C. A demonstration that the **Γ**′ and **Γ**″ operators transform correctly under translations and rotations

Let us now demonstrate that the ${\widehat{\mathbf{Γ}}}_{A}$ operators defined in Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37) satisfy Eqs. [(13)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d13) and [(15)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d15).

#### 1. Proof of Eq. [(13)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d13)

Equation [(13)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d13) can be proven in many ways. For purposes below, the most natural approach is to notice that because the $\widehat{\mathbf{Γ}}$ operators in Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37) are defined in terms of the electronic positions relative to the nuclei,

$$
\widehat{\mathbf{Γ}}{({\boldsymbol{x} + d\boldsymbol{s},\boldsymbol{X} + d\boldsymbol{s}})} = \widehat{\mathbf{Γ}}{({\boldsymbol{x},\boldsymbol{X}})},
$$

(47)

it follows that the matrix representing **Γ** must be the same in any electronic basis of states that moves with the nuclear coordinates (e.g., the adiabatic basis<sup>13,54</sup>). Thus, if <em>d</em><strong>*s*</strong> denotes an infinitesimal translation of all atoms, the following identity holds

$$
\begin{aligned} & {\langle{\mathrm{Φ}_{I}{({\boldsymbol{X} + d\boldsymbol{s}})}|{\widehat{\mathbf{Γ}}}_{A}{({\boldsymbol{X} + d\boldsymbol{s}})}|\mathrm{Φ}_{J}{({\boldsymbol{X} + d\boldsymbol{s}})}}\rangle} \\ & {\hspace{2em} = {\langle{\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle}} \end{aligned}
$$

(48)

in any basis that satisfies

$$
\begin{aligned} & {\left({- i\hslash\sum\limits_{B}\nabla_{\boldsymbol{X}_{\boldsymbol{B}}} + \widehat{\boldsymbol{p}}} \right)|\mathrm{Φ}_{I}{(\boldsymbol{X})}\rangle} \\ & {\hspace{2em} = - i\hslash\left({\sum\limits_{B}\nabla_{\boldsymbol{X}_{\boldsymbol{B}}} + \frac{\partial}{\partial\boldsymbol{x}}} \right)|\mathrm{Φ}_{I}{(\boldsymbol{X})}\rangle = 0.} \end{aligned}
$$

(49)

Equation [(49)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d49) is the standard phase relationship chosen for adiabats in Born–Oppenheimer theory.<sup>13,54</sup>

Now, Eq. [(48)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d48) is trivial to zeroth order in <em>d</em><strong>*s*</strong>, so let us evaluate the left hand side (LHS) of Eq. [(48)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d48) to first order in <em>d</em><strong>*s*</strong> (which must vanish),

$$
\begin{aligned} {LHS} & {= \left\langle {\mathrm{Φ}_{I}{(\boldsymbol{X})}|\sum\limits_{B}\left({d\boldsymbol{s} \cdot \nabla_{\boldsymbol{X}_{\boldsymbol{B}}}{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}} \right)|\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle} \\ & {\hspace{1em} + \left\langle {\sum\limits_{B}d\boldsymbol{s} \cdot \nabla_{\boldsymbol{X}_{\boldsymbol{B}}}\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle} \\ & {\hspace{1em} + \left\langle {\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\sum\limits_{B}d\boldsymbol{s} \cdot \nabla_{\boldsymbol{X}_{\boldsymbol{B}}}\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle} \end{aligned}
$$

(50)

$$
\begin{aligned} & {= \left\langle {\mathrm{Φ}_{I}{(\boldsymbol{X})}|\left\lbrack {\sum\limits_{B}d\boldsymbol{s} \cdot \nabla_{\boldsymbol{X}_{\boldsymbol{B}}},{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}} \right\rbrack|\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle} \\ & {\hspace{1em} + \frac{i}{\hslash}\left(\left\langle {d\boldsymbol{s} \cdot \widehat{\boldsymbol{p}}\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle \right.} \\ & {\hspace{1em} - \left. \left\langle {\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|d\boldsymbol{s} \cdot \widehat{\boldsymbol{p}}\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle \right)} \end{aligned}
$$

(51)

$$
= \frac{i}{\hslash}\left\langle {\mathrm{Φ}_{I}{(\boldsymbol{X})}|\left\lbrack {d\boldsymbol{s} \cdot \left({- i\hslash\sum\limits_{B}\nabla_{\boldsymbol{X}_{\boldsymbol{B}}} + \widehat{\boldsymbol{p}}} \right),{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}} \right\rbrack|\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle
$$

(52)

$$
= 0.
$$

(53)

Given that <em>d</em><strong>*s*</strong> is arbitrary, this final equality implies Eq. [(13)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d13).

#### 2. Proof of Eq. [(15)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d15)

Equation [(15)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d15) can be proved in an analogous fashion. Let $\mathcal{R}{({d\boldsymbol{θ}})}$ be an infinitesimal rotation of <em>d</em><strong>*θ*</strong>, and let us begin by showing that the $\widehat{\mathbf{Γ}}$ operators in Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37) satisfy

$$
\mathbf{Γ}_{A}{({\mathcal{R}\widehat{\boldsymbol{x}},\mathcal{R}\widehat{\boldsymbol{p}},\mathcal{R}\widehat{\boldsymbol{s}},\mathcal{R}\boldsymbol{X}})} = \mathcal{R}\mathbf{Γ}_{A}{({\widehat{\boldsymbol{x}},\widehat{\boldsymbol{p}},\widehat{\boldsymbol{s}},\boldsymbol{X}})}.
$$

(54)

To prove Eq. [(54)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d54), the first two things to note are that the dot product between two vectors is invariant under $\mathcal{R}$ and that the cross product between two vectors rotates with the vectors, i.e.,

$$
\mathcal{R}\boldsymbol{v}_{i} \cdot \mathcal{R}\boldsymbol{v}_{j} = \boldsymbol{v}_{i} \cdot \boldsymbol{v}_{j},
$$

(55)

$$
\mathcal{R}\boldsymbol{v}_{i} \times \mathcal{R}\boldsymbol{v}_{j} = \mathcal{R}{({\boldsymbol{v}_{i} \times \boldsymbol{v}_{j}})},
$$

(56)

where <strong>*v*</strong><sub>*i*</sub>, <strong>*v*</strong><sub>*j*</sub> are any vectors. It follows that

$$
\mathbf{Γ}_{A}'{({\mathcal{R}\widehat{\boldsymbol{x}},\mathcal{R}\widehat{\boldsymbol{p}},\mathcal{R}\boldsymbol{X}})} = \mathcal{R}\mathbf{Γ}_{A}'{({\widehat{\boldsymbol{x}},\widehat{\boldsymbol{p}},\boldsymbol{X}})},
$$

(57)

$$
\boldsymbol{J}_{B}{({\mathcal{R}\widehat{\boldsymbol{x}},\mathcal{R}\widehat{\boldsymbol{p}},\mathcal{R}\widehat{\boldsymbol{s}},\mathcal{R}\boldsymbol{X}})} = \mathcal{R}\boldsymbol{J}_{B}{({\widehat{\boldsymbol{x}},\widehat{\boldsymbol{p}},\widehat{\boldsymbol{s}},\boldsymbol{X}})}.
$$

(58)

Next, let ${\widehat{\boldsymbol{V}}}_{B} = \boldsymbol{K}_{B}^{- 1}{(\boldsymbol{X})}{\widehat{\boldsymbol{J}}}_{B}$. A simple derivation shows that \[or alternatively see Eq. [(43)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d43)\]

$$
{\widehat{\boldsymbol{J}}}_{B} = \boldsymbol{K}_{B}{(\boldsymbol{X})}{\widehat{\boldsymbol{V}}}_{B} = \sum\limits_{A}\boldsymbol{X}_{A} \times \left({\zeta_{AB}\left({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}} \right) \times {\widehat{\boldsymbol{V}}}_{B}} \right),
$$

(59)

$$
\left. \Rightarrow\mathcal{R}{\widehat{\boldsymbol{J}}}_{B} = \mathcal{R}\left({\sum\limits_{A}\boldsymbol{X}_{A} \times \left({\zeta_{AB}\left({\boldsymbol{X}_{A} - \boldsymbol{X}_{B}^{0}} \right) \times {\widehat{\boldsymbol{V}}}_{B}} \right)} \right) \right.
$$

(60)

$$
= \sum\limits_{A}\mathcal{R}\boldsymbol{X}_{A} \times \left({\zeta_{AB}\left({\mathcal{R}\boldsymbol{X}_{A} - \mathcal{R}\boldsymbol{X}_{B}^{0}} \right) \times \mathcal{R}{\widehat{\boldsymbol{V}}}_{B}} \right)
$$

(61)

$$
= \boldsymbol{K}_{B}{({\mathcal{R}\boldsymbol{X}})}\mathcal{R}{\widehat{\boldsymbol{V}}}_{B}
$$

(62)

$$
\left. \Rightarrow\mathcal{R}{\widehat{\boldsymbol{V}}}_{B} = \boldsymbol{K}_{B}^{- 1}{({\mathcal{R}\boldsymbol{X}})}\mathcal{R}{\widehat{\boldsymbol{J}}}_{B}, \right.
$$

(63)

from which one finds

$$
\mathbf{Γ}_{A}^{''}{({\mathcal{R}\widehat{\boldsymbol{x}},\mathcal{R}\widehat{\boldsymbol{p}},\mathcal{R}\widehat{\boldsymbol{s}},\mathcal{R}\boldsymbol{X}})} = \mathcal{R}\mathbf{Γ}_{A}^{''}{({\widehat{\boldsymbol{x}},\widehat{\boldsymbol{p}},\widehat{\boldsymbol{s}},\boldsymbol{X}})}.
$$

(64)

Clearly, Eqs. [(57)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d57) and [(64)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d64) imply [(54)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d54).

Equation [(54)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d54) dictates that the matrix elements of the $\widehat{\mathbf{Γ}}$ operators in Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37) are invariant to rotations in a basis that rotates with the system. Mathematically, Eq. [(54)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d54) implies that

$$
\begin{aligned} & {\langle{\mathrm{Φ}_{I}{({\mathcal{R}{({d\boldsymbol{θ}})}\boldsymbol{X}})}|{\widehat{\mathbf{Γ}}}_{A}{({\mathcal{R}{({d\boldsymbol{θ}})}\boldsymbol{X}})}|\mathrm{Φ}_{J}{({\mathcal{R}{({d\boldsymbol{θ}})}\boldsymbol{X}})}}\rangle} \\ & {\hspace{2em} = {\langle{\mathrm{Φ}_{I}{(\boldsymbol{X})}|\mathcal{R}{({d\boldsymbol{θ}})}{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle}} \end{aligned}
$$

(65)

in a basis that rotates with the molecule and has the standard phase convention,

$$
\left({- i\hslash\sum\limits_{B}\boldsymbol{X}_{B} \times \nabla_{\boldsymbol{X}_{\boldsymbol{B}}} + \widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}} \right)|\mathrm{Φ}_{I}{(\boldsymbol{X})}\rangle = 0.
$$

(66)

Again, this phase convention is the standard choice of phase for the adiabatic states within the Born–Oppenheimer approximation.<sup>13,54</sup>

At this point, let us expand Eq. [(65)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d65) in powers of *θ*. Note that

$$
\mathcal{R}_{\alpha\beta}{({d\boldsymbol{θ}})} = \delta_{\alpha\beta} + \sum\limits_{\gamma}\epsilon_{\alpha\beta\gamma}d\theta_{\gamma} + \mathcal{O}{({d\boldsymbol{θ}^{2}})},
$$

(67)

so that the Taylor series of the ket is

$$
\begin{aligned} & {|\mathrm{Φ}_{J}{({\mathcal{R}{({d\boldsymbol{θ}})}\boldsymbol{X}})}\rangle - |\mathrm{Φ}_{J}{(\boldsymbol{X})}\rangle} \\ & {\hspace{2em} = - \left({\sum\limits_{B}\boldsymbol{X}_{B} \times \nabla_{\boldsymbol{X}_{\boldsymbol{B}}}} \right) \cdot d\boldsymbol{θ}|\mathrm{Φ}_{J}{(\boldsymbol{X})}\rangle + \mathcal{O}{({d\boldsymbol{θ}^{2}})}} \end{aligned}
$$

(68)

$$
\hspace{2em} = - \frac{1}{i\hslash}\left({\left({\widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}} \right) \cdot d\boldsymbol{θ}|\mathrm{Φ}_{I}{(\boldsymbol{X})}\rangle} \right) + \mathcal{O}{({d\boldsymbol{θ}^{2}})}.
$$

(69)

Subtracting $\langle{\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle$ from both sides of Eq. [(65)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d65), the L.H.S. gives (to the first order in <em>d</em><strong>*θ*</strong>)

$$
{\langle{\mathrm{Φ}_{I}{({\mathcal{R}{({d\boldsymbol{θ}})}\boldsymbol{X}})}|{\widehat{\mathbf{Γ}}}_{A}{({\mathcal{R}{({d\boldsymbol{θ}})}\boldsymbol{X}})}|\mathrm{Φ}_{J}{({\mathcal{R}{({d\boldsymbol{θ}})}\boldsymbol{X}})}}\rangle} - {\langle{\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle}
$$

(70)

$$
\begin{aligned} & {\hspace{2em} = - \left\langle {\mathrm{Φ}_{I}{(\boldsymbol{X})}|\left\lbrack {\left({\sum\limits_{B}\boldsymbol{X}_{B} \times \nabla_{\boldsymbol{X}_{\boldsymbol{B}}}} \right) \cdot d\boldsymbol{θ},{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}} \right\rbrack|\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle} \\ & {\hspace{1em}\hspace{2em} - \frac{i}{\hslash}\left({\langle{{({\widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}})} \cdot d\boldsymbol{θ}\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle} \right.} \\ & {\hspace{1em}\hspace{2em}\left. {- {\langle{\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|{({\widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}})} \cdot d\boldsymbol{θ}\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle}} \right)} \end{aligned}
$$

(71)

$$
\hspace{2em} = - \frac{i}{\hslash}\left\langle {\mathrm{Φ}_{I}{(\boldsymbol{X})}|\left\lbrack {\left({- i\hslash\sum\limits_{B}\boldsymbol{X}_{B} \times \nabla_{\boldsymbol{X}_{\boldsymbol{B}}} + \widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}} \right) \cdot d\boldsymbol{θ},{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}} \right\rbrack|\mathrm{Φ}_{J}{(\boldsymbol{X})}} \right\rangle.
$$

(72)

Rearranging the R.H.S of Eq. [(65)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d65), one can express the result in explicit Cartesian indices,

$$
\left({{\langle{\mathrm{Φ}_{I}{(\boldsymbol{X})}|\mathcal{R}{({d\boldsymbol{θ}})}{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle} - {\langle{\mathrm{Φ}_{I}{(\boldsymbol{X})}|{\widehat{\mathbf{Γ}}}_{A}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle}} \right)_{\delta}
$$

(73)

$$
\hspace{2em} = {\langle{\mathrm{Φ}_{I}{(\boldsymbol{X})}|\sum\limits_{\beta\gamma}\epsilon_{\delta\beta\gamma}d\theta_{\gamma}\mathbf{Γ}_{A\beta}{(\boldsymbol{X})}|\mathrm{Φ}_{J}{(\boldsymbol{X})}}\rangle}.
$$

(74)

Therefore, Eq. [(65)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d65) is equivalent to

$$
\left\lbrack {\sum\limits_{\gamma}\left({- i\hslash\sum\limits_{B}\boldsymbol{X}_{B} \times \nabla_{\boldsymbol{X}_{\boldsymbol{B}}} + \widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}} \right)_{\gamma}d\theta_{\gamma},{\widehat{\mathrm{Γ}}}_{A\delta}{(\boldsymbol{X})}} \right\rbrack = i\hslash\sum\limits_{\alpha\gamma}\epsilon_{\delta\alpha\gamma}{\widehat{\mathrm{Γ}}}_{A\alpha}{(\boldsymbol{X})}d\theta_{\gamma},
$$

(75)

$$
\left. \hspace{2em}\Rightarrow\left\lbrack {\left({- i\hslash\sum\limits_{B}\boldsymbol{X}_{B} \times \nabla_{\boldsymbol{X}_{\boldsymbol{B}}} + \widehat{\boldsymbol{l}} + \widehat{\boldsymbol{s}}} \right)_{\gamma},{\widehat{\mathrm{Γ}}}_{A\delta}{(\boldsymbol{X})}} \right\rbrack = i\hslash\sum\limits_{\alpha}\epsilon_{\alpha\gamma\delta}{\widehat{\mathrm{Γ}}}_{A\alpha}{(\boldsymbol{X})}. \right.
$$

(76)

Thus, Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37) satisfy Eq. [(15)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d15).

### D. Parameterization

At this point, working with the ansatz in Eqs. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28), [(29)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d29), and [(38)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d38), there are only two parameters of interest: *σ* and *β*<sub>*AB*</sub>. These two locality parameters determine the length scale over which the electrons are coupled to the nuclear translation and rotation. Given the huge parameter space possible, we test below the effect of different *σ* parameters by calculating the electronic momentum $\langle\mathrm{Ψ}_{\text{PS}}|\widehat{\boldsymbol{p}}|\mathrm{Ψ}_{\text{PS}}\rangle$ for different nuclear vibrations. In principle, one would like to find that the electronic momentum matches $md/dt\langle\mathrm{Φ}|\widehat{\boldsymbol{x}}|\mathrm{Φ}\rangle$, an equality that otherwise would require a non-BO treatment and a sum-over-states expansion \[as shown through Eqs. [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97)–[(101)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d101)\].[<sup>11</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c11) As for the choice of the other parameter, *β*<sub>*AB*</sub>, for now, we choose $\beta_{AB} = 2\sqrt{2}\sigma$ in order to explore the effect of locality together with *σ*. Exploring *β*<sub>*AB*</sub> for larger systems will be essential in the future.

## IV. RESULTS

### A. Electronic momentum

The power of a phase-space approach \[and the $\widehat{\mathbf{Γ}}$ operator defined in Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37)\] is highlighted in [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1), where we show that a sizable amount of the electronic momentum that is missing in the BO approximation can be recovered with the phase-space approach. Here, we calculate the electronic momentum $\langle\mathrm{Ψ}_{\text{PS}}|\widehat{\boldsymbol{p}}|\mathrm{Ψ}_{\text{PS}}\rangle$ with the phase-space Hamiltonian in Eq. [(9)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d9), with nuclear momentum <strong>*P*</strong> corresponding to the three vibrational modes of water and the six vibrational modes of formaldehyde. We also calculate $md/dt\langle\mathrm{Φ}|\widehat{\boldsymbol{x}}|\mathrm{Φ}\rangle$ by finite difference and plot the ratio of the electronic momentum over the finite-difference calculations. For these calculations, we probe the effect of making each atomic radius smaller (1/*σ*<sup>2</sup> → 18 bohr<sup>−2</sup>) or larger (1/*σ*<sup>2</sup> → 0 bohr<sup>−2</sup>). As noted above, if one uses a complete set of states and diagonalizes Shenvi’s phase space Hamiltonian in Eq. [(8)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d8), one recovers the exact relationship ${\langle\widehat{\boldsymbol{p}}\rangle} = md{\langle\widehat{\boldsymbol{x}}\rangle}/dt$, which also corresponds to the horizontal dotted line (*y* = 1) in [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1). The electronic momentum calculated with the phase space approach in [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1) includes both the ETF $({\widehat{\mathbf{Γ}}}')$ and ERF $({\widehat{\mathbf{Γ}}}^{''})$ contributions. In practice, we find that the effect of the ERFs $({\widehat{\mathbf{Γ}}}^{''})$ is more important for bending modes than for the stretching modes.

![Figure 1](acquisition/official-reacquisition-2026-09-19/assets/11ca5870d7a5-m_144111_1_5.0260731.figures.online.f1.jpg)

**FIG. 1.** A plot of the ratio of the dominant Cartesian component of the electronic momentum $\langle\widehat{\boldsymbol{p}}\rangle$ with respect to the finite difference benchmark. The results with nuclear charges and masses as the weights in Eqs. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28) and [(29)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d29) are shown in (a) and (b), respectively. The upper panels show plots for a full range of *σ* values, while the bottom two panels zoom in on the large *σ* range, i.e., the orange shaded zone in the upper panels. The results for water (H<sub>2</sub>O) and formaldehyde (CH<sub>2</sub>O) are shown in blue and red, respectively. In principle, if one were to use **Γ** = <strong>*d*</strong> as in Eq. [(8)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d8) together with a complete electronic basis, one would find the standard Ehrenfest result $({{\langle\widehat{\boldsymbol{p}}\rangle} = md{\langle\widehat{\boldsymbol{x}}\rangle}/dt})$, which corresponds to the black dotted horizontal line at *y* = 1. This graph highlights that a simple phase space approach can recover a strong estimate of the electronic momentum (with the correct sign) using only an approximate **Γ**.

To generate the data in [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1) in the main body of the paper, the geometries of the water and the formaldehyde molecules are optimized at a standard restricted Hartree–Fock (RHF) level with a cc-pVTZ basis set. The vibrational modes in [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1) are computed from the corresponding Hessian calculations. The benchmarks $md{\langle\widehat{\boldsymbol{x}}\rangle}/dt$ are computed from finite-difference standard RHF calculations, and the linear momentum $\langle\widehat{\boldsymbol{p}}\rangle$ is computed from phase space RHF calculations, implemented in a developmental version of the Q-Chem electronic structure package.[<sup>55</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c55) The **Γ**-couplings are evaluated on Lebedev grids. To ensure numerical accuracy, an unpruned (250, 974) grid is used to generate data in [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1), so that constraints in Eqs. [(12)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d12) and [(14)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d14) are satisfied to at least less than 10<sup>−4</sup> a.u. for the matrix elements in the atomic orbital basis. In all cases, we assume that the nuclei are moving with momentum in directions corresponding to different vibrational modes and with magnitudes corresponding to the average momentum at temperature 100 K. The finite-difference benchmark calculations use a time step of 0.0242 fs.

#### 1. Limit *σ* → *∞*

In [Figs. 1(a)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1) and [1(b)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1), we show results using the nuclear charges \[Eq. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28)\] and nuclear masses \[Eq. [(29)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d29)\] as weights, respectively. Note that, as 1/*σ*<sup>2</sup> → 0, the electronic momentum vanishes when we use nuclear masses as the weights \[as in Eq. [(29)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d29)\]. This feature follows by construction from Eqs. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28) and [(38)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d38) because, in this limit, $\left. 1/\beta_{AB}^{2}\rightarrow 0 \right.$, and all the Θ<sub>*A*</sub> terms become *M*<sub>*A*</sub>/*M*<sub>tot</sub>, where *M*<sub>tot</sub> = ∑<sub>*A*</sub>*M*<sub>*A*</sub>. In such a case

$$
\begin{aligned} {i\hslash{\widehat{\mathbf{Γ}}}_{A}} & {= \frac{M_{A}}{M_{\text{tot}}}\widehat{\boldsymbol{p}} - M_{A}{({\boldsymbol{X}_{A} - \boldsymbol{X}_{\text{NCM}}})} \times \left({\boldsymbol{I}_{\text{NCM}}^{- 1}{({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}})}} \right).} \end{aligned}
$$

(77)

It then follows that (with ${\widehat{\mathbf{Γ}}}_{A}$ and ${\widehat{\mathbf{Γ}}}_{A}^{2}$ as second quantized operators)

$$
\begin{aligned} & {\sum\limits_{A}\frac{\left({\boldsymbol{P}_{A} - i\hslash{\widehat{\mathbf{Γ}}}_{A}} \right)^{2}}{2M_{A}}} \\ & {\hspace{2em} = \sum\limits_{A}\frac{\boldsymbol{P}_{A}^{2}}{2M_{A}} - \frac{\sum_{A}\boldsymbol{P}_{A}}{M_{\text{tot}}} \cdot \widehat{\boldsymbol{p}} + \frac{{\widehat{\boldsymbol{p}}}^{2}}{2M_{\text{tot}}}} \\ & {\hspace{2em}\hspace{1em} - \left({\sum\limits_{A}{({\boldsymbol{X}_{A} - \boldsymbol{X}_{\text{NCM}}})} \times \boldsymbol{P}_{A}} \right) \cdot \boldsymbol{I}_{\text{NCM}}^{- 1} \cdot \left({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}} \right)} \\ & {\hspace{2em}\hspace{1em} + \frac{1}{2}\left({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}} \right) \cdot \boldsymbol{I}_{\text{NCM}}^{- 1} \cdot \left({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}} \right)} \end{aligned}
$$

(78)

$$
\begin{aligned} & {\hspace{2em} = \sum\limits_{A}\frac{\left({\boldsymbol{P}_{A} - \frac{M_{A}}{M_{\text{tot}}}\left({\sum_{B}\boldsymbol{P}_{B}} \right)} \right)^{2}}{2M_{A}} + \frac{\left({\sum_{A}\boldsymbol{P}_{A} - \widehat{\boldsymbol{p}}} \right)^{2}}{2M_{\text{tot}}}} \\ & {\hspace{2em}\hspace{1em} - \left({\sum\limits_{A}{({\boldsymbol{X}_{A} - \boldsymbol{X}_{\text{NCM}}})} \times \boldsymbol{P}_{A}} \right) \cdot \boldsymbol{I}_{\text{NCM}}^{- 1} \cdot \left({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}} \right)} \\ & {\hspace{2em}\hspace{1em} + \frac{1}{2}\left({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}} \right) \cdot \boldsymbol{I}_{\text{NCM}}^{- 1} \cdot \left({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}} \right).} \end{aligned}
$$

(79)

Here, <strong>*X*</strong><sub>NCM</sub> is the nuclear center of mass, <strong>*I*</strong><sub>NCM</sub> is the total nuclear moment of inertia matrix relative to the nuclear center of mass, and ${\widehat{\boldsymbol{l}}}_{\text{NCM}}$ is the electronic angular momentum relative to the nuclear center of mass. Thus, in this limit, four terms appear: (i) the kinetic energy of the atoms relative to the center of nuclear mass, (ii) the total kinetic energy of the nuclear center of mass (recognizing that ∑<sub>*A*</sub><strong>*P*</strong><sub>*A*</sub> now represents the total nuclear plus electronic momentum, from which one must subtract the electronic momentum),[<sup>13</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c13) (iii) a Coriolis potential from aligning the electronic frame of the electrons to the nuclei,[<sup>56</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c56) and (iv) a centrifugal potential that captures the inertia of electrons in a rotating frame.[<sup>57</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c57)

Next, let us address the electronic momentum of normal modes in this same limit. Let |Ψ<sub>PS</sub>(<strong>*X*</strong>, <strong>*P*</strong>)⟩ be the electronic wavefunction associated with an internal normal mode, such that ∑<sub>*A*</sub><strong>*P*</strong><sub>*A*</sub> = ∑<sub>*A*</sub><strong>*X*</strong><sub>*A*</sub> × <strong>*P*</strong><sub>*A*</sub> = 0. In this limit, the Hamiltonian becomes

$$
\begin{aligned} {\hat{H}}_{PS} & {= \sum\limits_{A}\frac{\boldsymbol{P}_{A}^{2}}{2M_{A}} + \frac{{\widehat{\boldsymbol{p}}}^{2}}{2M_{\mathit{tot}}} + \frac{1}{2}\left({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}} \right) \cdot \boldsymbol{I}_{\text{NCM}}^{- 1} \cdot \left({{\widehat{\boldsymbol{l}}}_{\text{NCM}} + \widehat{\boldsymbol{s}}} \right) + {\hat{H}}_{el}.} \end{aligned}
$$

(80)

Note that, as an electronic operator, ${\hat{H}}_{PS}$ commutes with the time-reversal operator. Therefore, provided that the ground state is electronically nondegenerate, it follows that

$$
\left\langle {\mathrm{Ψ}_{\text{PS}}|\widehat{\boldsymbol{p}}|\mathrm{Ψ}_{\text{PS}}} \right\rangle = \left\langle {\mathrm{Ψ}_{\text{PS}}|\widehat{\boldsymbol{l}}|\mathrm{Ψ}_{\text{PS}}} \right\rangle = 0.
$$

(81)

Note that despite the physical appeal of Eq. [(79)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d79), the vanishing of the electronic momentum in this limit *σ*, *β*<sub>*AB*</sub> → *∞* makes clear that this limit is unphysical. As the simplest problematic example, consider the vibration of a hydrogen–deuterium molecule. If the center of mass is unchanged, then because of the mass difference between hydrogen and deuterium, each atom must move at a different speed. That being said, each atom has the same charge and is equally attracted to electrons, which means one electron must be moving faster than the other electron, and there must be a total nonzero electron momentum that can be captured only by viewing the internal motion of the system from each atom’s individual body frame; in other words, *σ* must be finite. Note also that if we use charge instead of mass as a weight \[Eq. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28) instead of Eq. [(29)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d29)\], we do recover a non-zero electronic momentum even at the limit of *σ* → *∞*, as shown in [Fig. 1(a)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1); that being said, the robust and correct solution for large simulations is to set *σ* to be finite.

Before concluding, let us write down the form of the phase space electronic Hamiltonian in first quantization. If we index the electrons by *j*, the phase space electronic Hamiltonian in this limit becomes

$$
\begin{aligned} & {\sum\limits_{A}\frac{\left({\boldsymbol{P}_{A} - i\hslash{\widehat{\mathbf{Γ}}}_{A}} \right)^{2}}{2M_{A}}} \\ & {\hspace{2em} = \sum\limits_{A}\frac{\boldsymbol{P}_{A}^{2}}{2M_{A}} - \frac{\sum_{A}\boldsymbol{P}_{A}}{M_{\text{tot}}} \cdot \sum\limits_{j}{\widehat{\boldsymbol{p}}}_{j} + \sum\limits_{j}\frac{{\widehat{\boldsymbol{p}}}_{j}^{2}}{2M_{\text{tot}}}} \\ & {\hspace{1em}\hspace{2em} - \sum\limits_{j}\left({\sum\limits_{A}{({\boldsymbol{X}_{A} - \boldsymbol{X}_{\text{NCM}}})} \times \boldsymbol{P}_{A}} \right) \cdot \boldsymbol{I}_{\text{NCM}}^{- 1} \cdot \left({{\widehat{\boldsymbol{l}}}_{\text{NCM}}{(\boldsymbol{x}_{j})} + {\widehat{\boldsymbol{s}}}_{j}} \right)} \\ & {\hspace{2em}\hspace{1em} + \sum\limits_{j}\frac{1}{2}\left({{\widehat{\boldsymbol{l}}}_{\text{NCM}}{(\boldsymbol{x}_{j})} + {\widehat{\boldsymbol{s}}}_{j}} \right) \cdot \boldsymbol{I}_{\text{NCM}}^{- 1} \cdot \left({{\widehat{\boldsymbol{l}}}_{\text{NCM}}{(\boldsymbol{x}_{j})} + {\widehat{\boldsymbol{s}}}_{j}} \right).} \end{aligned}
$$

(82)

This form makes clear that the product ${\widehat{\mathbf{Γ}}}_{A}^{2}$ operators in Eq. [(9)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d9) are indeed one-electron operators (just like ${\widehat{\mathbf{Γ}}}_{A}$).

#### 2. Limit *σ* → 0

Second, in the opposite limit (small *σ*), the values of the electronic momentum become relatively constant (and always have the correct sign), which is extremely encouraging. Note that if *σ* gets too small, numerical convergence can become difficult unless one uses a tight grid. At present, we evaluate Θ on a Lebedev grid designed to sample density near that atomic nucleus for density functional theory (DFT) calculations, but there is no reason we could not build a new grid to best sample Θ<sub>*A*</sub>. Thus, as long as the partitioning is not too flat and provided we have enough grid points to model the switching region, there is a large range of parameters whereby the electronic momentum is robust.

Importantly, one should not be very disheartened insofar as the fact that we do not recover exactly ${\langle\widehat{\boldsymbol{p}}\rangle} = md/dt\hspace{0.28em}{\langle\mathrm{Φ}|\widehat{\boldsymbol{x}}|\mathrm{Φ}\rangle}$ in [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1) because, as shown in Ref. [38](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c38), this result follows exactly (analytically) if we set **Γ** = <strong>*d*</strong> and sum over all excited states. Our goal in this article is to generate **Γ** by approximating the derivative coupling, which, by construction, will violate the above condition. In particular, one can divide the electronic momentum into two contributions,

$$
\left\langle \widehat{\boldsymbol{p}} \right\rangle = m\frac{d}{dt}\left\langle \widehat{\boldsymbol{x}} \right\rangle
$$

(83)

$$
= m\frac{d}{dt}\sum\limits_{\mu\nu}D_{\mu\nu}\boldsymbol{x}_{\nu\mu}
$$

(84)

$$
= m\sum\limits_{\mu\nu}\left({D_{\mu\nu} \cdot \frac{d}{dt}\boldsymbol{x}_{\nu\mu} + \frac{d}{dt}D_{\mu\nu} \cdot \boldsymbol{x}_{\nu\mu}} \right).
$$

(85)

Here, *D*<sub>*μν*</sub> is the electronic density matrix elements in atomic orbital basis indexed by *μ*, *ν*,

$$
D_{\mu\nu} = \sum\limits_{i}C_{\mu i}C_{\nu i}^{*},
$$

(86)

where *C*<sub>*μi*</sub> is the matrix of molecular orbital coefficients, and we sum over all occupied orbitals *i* in Eq. [(86)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d86).

According to Eq. [(85)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d85), the electronic momentum arises from two terms: one term captures how the basis moves and the other term captures how the molecular orbitals change in a moving basis. For the approximate $\widehat{\mathbf{Γ}}$ ansatz in Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37) above, the aim is to capture only the first term in Eq. [(85)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d85), the movement of the basis functions; this goal is to be achieved by partitioning real space (with $\widehat{\mathbf{Θ}}$) into regions centered around each nucleus. By contrast, one cannot expect our approximate $\widehat{\mathbf{Γ}}$ to capture the second term in Eq. [(85)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d85), which represents the full, nonlocal electronic orbital response to nuclear motion. In particular, an electron transfer event that occurs when one moves through a curve crossing (which is the entire rationale for Marcus theory[<sup>58</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c58)) represents an obvious case where nuclear motion leads to a quick change in orbitals and a massive redistribution of electronic density in a given adiabatic electronic state. Obviously, we cannot account for such nonlocal changes here, although we do find that some moderate fraction of the local orbital response can be captured partially by the approximate $\widehat{\mathbf{Γ}}$ operator. For the case of electron transfer, however, one must go beyond the singlet surface approximation made here and explicitly account for nonadiabatic transitions; the most straightforward approach is to run surface hopping within the current phase-space framework.<sup>37,59</sup>

Nevertheless, despite the above nonadiabatic limitation, the most striking conclusion from [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1) is that in the adiabatic limit (when adiabatic states are well separate energetically), our simple phase-space approach can capture so much of the electronic momentum. Moreover, in Sec. [IV B](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#91171733), we show that our phase space electronic Hamiltonian can even recover the electronic current density (which is a resolution of the electronic momentum over three dimensional space).

### B. Electronic continuity equation

Besides agreeing with VCD experiments[<sup>43</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c43) and capturing a nonvanishing electronic momentum, one of the essential validations of a phase space electronic Hamiltonian is the capacity to recover the missing continuity equation for the electronic motion. Before showing results, let us review how the continuity equations for the current density can be recovered using wavefunctions corrected for non-BO effects.<sup>11,40</sup> Thereafter, we will perform a simple numerical test for an H<sub>2</sub> molecule translating and stretching, from which we will observe that the continuity equation can be reasonably satisfied using the **Γ** expression presented in Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37)—although far worse results are recovered using a previously defined phase-space electronic Hamiltonian (from Refs. [38](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c38) and [52](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c52)) based on an atomic orbital basis.

#### 1. Theory

For a system of electrons and nuclei, let us begin by defining the electronic charge and the current density operators,

$$
{\widehat{\boldsymbol{ρ}}}_{e}{(\boldsymbol{r})} = {\hat{\psi}}^{\dagger}{(\boldsymbol{r})}\hat{\psi}{(\boldsymbol{r})},
$$

(87)

$$
{\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})} = - \frac{i\hslash}{2m}\left\lbrack {{\hat{\psi}}^{\dagger}{(\boldsymbol{r})}\nabla_{\boldsymbol{r}}\hat{\psi}{(\boldsymbol{r})} - \left({\nabla_{\boldsymbol{r}}{\hat{\psi}}^{\dagger}{(\boldsymbol{r})}} \right)\hat{\psi}{(\boldsymbol{r})}} \right\rbrack,
$$

(88)

where ${\hat{\psi}}^{\dagger}{(\boldsymbol{r})}/\hat{\psi}{(\boldsymbol{r})}$ is the creation and annihilation operator for an electron at position <strong>*r*</strong>. As is well known, there is a continuity equation for the electron based on the electronic Schrodinger’s equation,

$$
\frac{d}{dt}{\widehat{\boldsymbol{ρ}}}_{e}{(\boldsymbol{r})} = \frac{i}{\hslash}\left\lbrack {{\hat{H}}_{el},{\widehat{\boldsymbol{ρ}}}_{e}{(\boldsymbol{r})}} \right\rbrack = - \nabla \cdot {\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})}.
$$

(89)

Here, we have written the electronic Hamiltonian operator in terms of the creation and annihilation operators,

$$
\begin{aligned} {\hat{H}}_{el} & {= \int d^{3}\boldsymbol{r}{\hat{\psi}}^{\dagger}{(\boldsymbol{r})}\left\lbrack {- \frac{\hslash^{2}}{2m}\nabla_{\boldsymbol{r}}^{2} + V{(\boldsymbol{r})}} \right\rbrack\hat{\psi}{(\boldsymbol{r})}} \\ & {\hspace{1em} + \frac{1}{2}\int d^{3}\boldsymbol{r}\int d^{3}\boldsymbol{r}'{\hat{\psi}}^{\dagger}{(\boldsymbol{r})}{\hat{\psi}}^{\dagger}{(\boldsymbol{r}')}\frac{q_{e}^{2}}{|\boldsymbol{r} - \boldsymbol{r}'|}\hat{\psi}{(\boldsymbol{r}')}\hat{\psi}{(\boldsymbol{r})}.} \end{aligned}
$$

(90)

Equation [(89)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d89) is an operator equation that holds for exact quantum dynamics. One means of checking the accuracy of approximate dynamics, (e.g., for a trajectory moving along the eigensurface of a phase space electronic Hamiltonian) is to test whether or not this continuity equation still holds during such approximate dynamics. Equation [(89)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d89) clearly does not hold for BO motion because, in such a case, the electronic current operator will always have an expectation value of zero.

To that end, let Φ be a BO eigenstate. Treating the first-order non-BO operator as a perturbation and assuming non-degenerate states, one can construct a wavefunction corrected to the first order,

$$
|{\widetilde{\mathrm{Ψ}}}_{I}\rangle = |\mathrm{Φ}_{I}\rangle - i\hslash\sum\limits_{J \neq I}\frac{\boldsymbol{P}}{\boldsymbol{M}} \cdot \frac{\left\langle {\mathrm{Φ}_{J}\left| \frac{\partial}{\partial\boldsymbol{X}} \right|\mathrm{Φ}_{I}} \right\rangle}{E_{I} - E_{J}}|\mathrm{Φ}_{J}\rangle.
$$

(91)

Next, we can evaluate the electronic current density missing in the BO approximation,

$$
\langle{\widetilde{\mathrm{Ψ}}}_{I}|{\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})}|{\widetilde{\mathrm{Ψ}}}_{I}\rangle = 2\hslash\text{Im}\sum\limits_{J \neq I}\frac{\boldsymbol{P}}{\boldsymbol{M}} \cdot \frac{\left\langle {\mathrm{Φ}_{J}\left| \frac{\partial}{\partial\boldsymbol{X}} \right|\mathrm{Φ}_{I}} \right\rangle}{E_{I} - E_{J}}\langle\mathrm{Φ}_{I}|{\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})}|\mathrm{Φ}_{J}\rangle.
$$

(92)

One notices immediately that if we include the first-order non-BO correction, a non-zero current density arises.

The next step is to evaluate the electronic flux for this current density. From the commutation relationship in Eq. [(89)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d89), it follows that

$$
{({E_{I} - E_{J}})}\langle\mathrm{Φ}_{I}|{\widehat{\boldsymbol{ρ}}}_{e}{(\boldsymbol{r})}|\mathrm{Φ}_{J}\rangle = i\hslash\langle\mathrm{Φ}_{I}|\nabla \cdot {\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})}|\mathrm{Φ}_{J}\rangle.
$$

(93)

Using Eq. [(93)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d93), we now evaluate

$$
\begin{aligned} & {\langle{\widetilde{\mathrm{Ψ}}}_{I}|\nabla \cdot {\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})}|{\widetilde{\mathrm{Ψ}}}_{I}\rangle} \\ & {\hspace{2em} = 2\hslash\text{Im}\sum\limits_{J \neq I}\frac{\boldsymbol{P}}{\boldsymbol{M}} \cdot \frac{\left\langle {\mathrm{Φ}_{J}\left| \frac{\partial}{\partial\boldsymbol{X}} \right|\mathrm{Φ}_{I}} \right\rangle}{E_{I} - E_{J}}\langle\mathrm{Φ}_{I}|\nabla \cdot {\widehat{\boldsymbol{j}}}_{e}|\mathrm{Φ}_{J}\rangle} \end{aligned}
$$

(94)

$$
\hspace{2em} = - 2\text{Re}\sum\limits_{J}\frac{\boldsymbol{P}}{\boldsymbol{M}} \cdot \left\langle {\mathrm{Φ}_{J}\left| \frac{\partial}{\partial\boldsymbol{X}} \right|\mathrm{Φ}_{I}} \right\rangle\left\langle {\mathrm{Φ}_{I}\left| {{\widehat{\boldsymbol{ρ}}}_{e}{(\boldsymbol{r})}} \right|\mathrm{Φ}_{J}} \right\rangle
$$

(95)

$$
\hspace{2em} = - 2\text{Re}\left\langle {\mathrm{Φ}_{I}\left| {{\widehat{\boldsymbol{ρ}}}_{e}{(\boldsymbol{r})}\frac{\boldsymbol{P}}{\boldsymbol{M}} \cdot \frac{\partial}{\partial\boldsymbol{X}}} \right|\mathrm{Φ}_{I}} \right\rangle,
$$

(96)

$$
\langle{\widetilde{\mathrm{Ψ}}}_{I}|\nabla \cdot {\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})}|{\widetilde{\mathrm{Ψ}}}_{I}\rangle = - \frac{d}{dt}\left\langle {\mathrm{Φ}_{I}\left| {{\widehat{\boldsymbol{ρ}}}_{e}{(\boldsymbol{r})}} \right|\mathrm{Φ}_{I}} \right\rangle.
$$

(97)

Equation [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97) was a key result proven previously by Nafie[<sup>11</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c11) and Hanasaki and Takatsuka.[<sup>40</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c40) According to Eq. [(89)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d89), in order to recover the electronic continuity equation, we do not need to run exact quantum dynamics; we need only the first-order corrections to BO theory. We will now show that a phase space electronic Hamiltonian also recovers a meaningful electronic current density by plotting the left and right hand sides of Eq. [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97).

As a side note, we mention that, from Eq. [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97), one can derive the standard, beyond-Born–Oppenheimer electronic momentum. In particular, we can multiply both LHS and RHS of Eq. [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97) by position and electronic mass and integrate over all space. In particular, the LHS becomes

$$
m\int\boldsymbol{r}\nabla \cdot \left\langle {{\widetilde{\mathrm{Ψ}}}_{I}\left| {{\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})}} \right|{\widetilde{\mathrm{Ψ}}}_{I}} \right\rangle d\boldsymbol{r} = - m\int\left\langle {{\widetilde{\mathrm{Ψ}}}_{I}\left| {{\widehat{\boldsymbol{j}}}_{e}{(\boldsymbol{r})}} \right|{\widetilde{\mathrm{Ψ}}}_{I}} \right\rangle d\boldsymbol{r}
$$

(98)

$$
= - \left\langle {{\widetilde{\mathrm{Ψ}}}_{I}\left| \widehat{\boldsymbol{p}} \right|{\widetilde{\mathrm{Ψ}}}_{I}} \right\rangle.
$$

(99)

Here, in Eq. [(98)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d98), we used integration by parts. The RHS of Eq. [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97) becomes

$$
\begin{aligned} & {- m\int\boldsymbol{r}\frac{d}{dt}\left\langle {\mathrm{Φ}_{I}\left| {{\widehat{\boldsymbol{ρ}}}_{e}{(\boldsymbol{r})}} \right|\mathrm{Φ}_{I}} \right\rangle d\boldsymbol{r}} \\ & {\hspace{2em} = - m\frac{d}{dt}\left\langle {\mathrm{Φ}_{I}\left| {\int\boldsymbol{r}{\hat{\psi}}^{\dagger}{(\boldsymbol{r})}\hat{\psi}{(\boldsymbol{r})}d\boldsymbol{r}} \right|\mathrm{Φ}_{I}} \right\rangle} \end{aligned}
$$

(100)

$$
\hspace{2em} = - m\frac{d}{dt}\left\langle {\mathrm{Φ}_{I}\left| \widehat{\boldsymbol{r}} \right|\mathrm{Φ}_{I}} \right\rangle.
$$

(101)

Combining Eqs. [(99)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d99) and [(101)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d101), we recover the expression for the electronic momentum. In [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1), we benchmarked our phase space results against the result above \[Eq. [(101)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d101)\] for electronic momentum. In [Figs. 2](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f2) and [3](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f3), an even more strenuous test is used to benchmark against the current density.

![Figure 2](acquisition/official-reacquisition-2026-09-19/assets/58ab8c6f54ef-m_144111_1_5.0260731.figures.online.f2.jpg)

**FIG. 2.** A test of the continuity equation for a translating H<sub>2</sub> molecule. We plot the charge density differences (left panel) and the negative of the divergence of the current density \[with basis free (BF) $\widehat{\mathbf{Γ}}$ from Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37), right panel\] projected on the *xy* plane for different basis sets (small at the top, large at the bottom). The positions of the two H atoms are at ±0.693 83 bohr along the *x* axis (indicated by the cross symbol in white). The strong agreement of these figures is a good validation of a phase-space electronic Hamiltonian.

![Figure 3](acquisition/official-reacquisition-2026-09-19/assets/416edf1227e1-m_144111_1_5.0260731.figures.online.f3.jpg)

**FIG. 3.** A test of the continuity equation for a stretching H<sub>2</sub> molecule, where we move the H atom located at the negative *x* axis closer to the other H atom with a velocity corresponding to the room temperature. We plot the charge density differences (left panel) and the negative of the divergence of the current density (middle and right panels) projected on the *xy* plane as computed with different basis sets (small at the top, large at the bottom). The positions of the two H atoms are at ±0.693 83 bohr along the *x* axis (indicated by the cross symbol in white). The agreement between the left and middle panels \[with basis free (BF) $\widehat{\mathbf{Γ}}$ from Eqs. [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33) and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37)\] offers a resounding validation of the approach taken in this paper. Here, we set *σ* = 0.5 bohr; note that even better results can be found by tuning *σ* in Eq. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28). By contrast, one finds much worse results using the phase-space electronic Hamiltonian approach using a $\widehat{\mathbf{Γ}}$ operator built from an atomic orbital (AO) basis (from Refs. [38](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c38) and [52](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c52), right panel); the latter can clearly predict quite unphysical results for large basis sets.

#### 2. Numerical examples

To test if and how a phase-space electronic Hamiltonian approach obeys the continuity equation for the current density \[Eq. [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97)\], we first look at the translational motion of a H<sub>2</sub> molecule along the positive x axis. In [Fig. 2](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f2), we plot the difference in charge densities as computed by finite difference \[left panel, the right hand side of Eq. [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97)\] vs the divergence of the current densities \[right panel, the left hand side of Eq. [(97)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d97)\]. We make this comparison for several different basis sets from small to large. Details of the basis sets used are listed in [Table I](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#t1). The phase-space approach reproduces the correct nodal structures as we increase the size of the basis sets \[in principle, a complete set of basis is assumed in Eq. [(89)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d89)\], which is a good first validation of the method. However, a stronger test of the method is to investigate an internal motion (rather a total translation).

**TABLE I.**

Different basis sets for H<sub>2</sub>.

<table>
<thead>
<tr><th id="pf-9d0760da3cfc1e52-1" scope="col">Basis set</th><th id="pf-9d0760da3cfc1e52-2" scope="col">Num. and type of shell</th><th id="pf-9d0760da3cfc1e52-3" scope="col">Num. of basis functions per H</th></tr>
</thead>
<tbody>
<tr><td headers="pf-9d0760da3cfc1e52-1">STO-3G</td><td headers="pf-9d0760da3cfc1e52-2">1s</td><td headers="pf-9d0760da3cfc1e52-3">1</td></tr>
<tr><td headers="pf-9d0760da3cfc1e52-1">cc-pVDZ (DZ)</td><td headers="pf-9d0760da3cfc1e52-2">2s1p</td><td headers="pf-9d0760da3cfc1e52-3">5</td></tr>
<tr><td headers="pf-9d0760da3cfc1e52-1">cc-pVTZ(TZ)</td><td headers="pf-9d0760da3cfc1e52-2">3s2p1d</td><td headers="pf-9d0760da3cfc1e52-3">14</td></tr>
<tr><td headers="pf-9d0760da3cfc1e52-1">aug-cc-pVTZ (aTZ)</td><td headers="pf-9d0760da3cfc1e52-2">4s3p2d</td><td headers="pf-9d0760da3cfc1e52-3">23</td></tr>
<tr><td headers="pf-9d0760da3cfc1e52-1">cc-pVQZ (QZ)</td><td headers="pf-9d0760da3cfc1e52-2">4s3p2d1f</td><td headers="pf-9d0760da3cfc1e52-3">30</td></tr>
<tr><td headers="pf-9d0760da3cfc1e52-1">aug-cc-pVQZ (aQZ)</td><td headers="pf-9d0760da3cfc1e52-2">5s4p3d2f</td><td headers="pf-9d0760da3cfc1e52-3">46</td></tr>
</tbody>
</table>

To that end, next, we look at results when we move one H atom closer to the other one, and we show how a poor electronic structure method can produce very low quality, non-physical current densities. In the spirit of the previous figure, on the left panel of [Fig. 3](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f3), we plot the differences in electronic charge densities computed by finite difference, and in the middle panel, we plot the divergence of the current densities as computed from the $\widehat{\mathbf{Γ}}$ operator presented in the main body of our paper (BF = basis free). Finally, on the right panel, we plot the divergence of the current density as found using the previous $\widehat{\mathbf{Γ}}$ defined explicitly in atomic orbital basis (from Refs. [38](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c38) and [52](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c52)). Clearly, the left and middle panels do not depend strongly on basis; however, the right panel depends critically (and incorrectly) on basis, and very bizarre nodal structures are found for the aug-cc-pVQZ results in [Fig. 3](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f3). Altogether, these data highlight the power of the method proposed in the main body of this article and also demonstrate why a basis free approach for $\widehat{\mathbf{Γ}}$ is essential when modeling coupled nuclear-electronic dynamics. For the basis-free $\widehat{\mathbf{Γ}}$ results shown in [Fig. 3](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f3), we use 1/*σ*<sup>2</sup> = 4 bohr<sup>−2</sup>. As a side note, we note that further tuning of the parameters (e.g., 1/*σ*<sup>2</sup> = 1 bohr<sup>−2</sup>) can even remove the small extra nodal structures in the divergences of the current densities when computed with basis-free $\widehat{\mathbf{Γ}}$, as shown in Fig. S1. A quantitative analysis is also provided in Table S1. A more careful parameterization of the Θ function in Eq. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28) for a diverse group of molecules will be very fruitful for future work.

## V. DISCUSSION AND CONCLUSIONS

Our phase approach above is summed up by Eqs. [(9)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d9), [(33)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d33), and [(37)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d37). From a bird’s eye view, this approach can be viewed as a local strategy to remove the local center of mass from a messy quantum mechanical problem with many nuclei and electrons. For calculations of a small isolated molecule, such a procedure is well-known and can be found in just about any quantum textbook: one transforms from a system of lab coordinates to a new set of coordinates where the electrons are expressed relative to the nuclear center of mass.<sup>13,60</sup> While this approach is quite logical for an isolated system, upon reflection, this approach is suboptimal in the context of electronic structure theory in the condensed phase. Indeed, within electronic structure theory, one paradigm has always been that calculations of isolated systems should remain separate (which necessarily leads to size-consistency of the total energy).[<sup>61</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c61) The approach above would seem to break such a paradigm because, for one molecule on earth and another on the moon, the standard separation would express all electronic coordinates relative to some point beyond the exosphere. By contrast, in some senses, the intuition of a phase space approach is that in solving the electronic Schrodinger equation, one can effectively choose different electronic coordinates as relative to the closest nucleus. Put differently, every electron experiences the motion of the nuclei close by such that each composite (nuclear plus electronic) subsystem attempts to conserve the local momentum. When the nuclei are not moving, the phase space electronic Hamiltonian becomes effectively a BO Hamiltonian (with the ${\widehat{\mathbf{Γ}}}^{2}$ terms as an approximation to the diagonal BO correction).

Looking forward, the data in [Fig. 1](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#f1) are extremely encouraging as an initial step toward a new and more powerful (but still very inexpensive) approach to electronic structure theory beyond BO theory. As far as developing a practical method, clearly the next step is to generate a large set of data, with many molecules at many different geometries, from which we can generate an optimal Θ partitioning of space \[Eq. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28)\] and *ζ* localizing functions \[Eq. [(38)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d38)\]. The target is clear: we wish to optimize (i) the predicted electronic momenta as well as (ii) VCD spectra<sup>12,62,63</sup> and potentially (iii) vibrational and rotational energies. For point (ii), note that the present method has already been validated against experimental VCD signals for (2S,3S)-oxirane-d2.[<sup>43</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c43) For point (iii), note that we have recently demonstrated that the present phase-space approaches can yield improved vibrational energies[<sup>64</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c64) for a model problem where exact eigenstates can be calculated numerically. Comparisons to experimental rotational energies[<sup>65</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c65) should also be possible in the future. Altogether, so far, we have found a great deal of success with the Θ function in Eq. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28), but future work will benefit greatly by performing a more thorough optimization. After all, we have guessed the Gaussian kernel density form of Θ in Eq. [(28)](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#jumplink-d28), but there are many other localization function and length scales available; the form of *ζ* is equally fungible. Altogether, further benchmarking against highly accurate, perhaps rotationally refined, vibrational and rotational spectra may allow for further development of a meaningful set of parameters.

Armed with a meaningful phase space approach to electronic structure theory, one can imagine a wide swath of potentially exciting applications. As mentioned in the Introduction, phase space dynamics conserve angular momentum, and one immediate application will be to investigate what can be learned by including spin–orbit coupling in our simulations and then running dynamics along phase space adiabats. Indeed, in the context of a curve crossing, it is possible that one will recover new spin physics during an electron transfer event, when changes in the electronic orbital angular momentum must be balanced by changes in the nuclear and/or electronic spin. In particular, there is some hope that the present simulations will offer a new approach toward understanding the CISS effect.[<sup>66</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c66)

Beyond coupled nuclear–electronic-spin simulations, another very promising avenue is to investigate superconductivity. The underlying physics for many superconductive systems is electron–phonon coupling.[<sup>67</sup>](https://pubs.aip.org/aip/jcp/article/162/14/144111/3343998/A-basis-free-phase-space-electronic-Hamiltonian#c67) Thus, it might be very interesting to investigate the behavior of a phase-space Hamiltonian that directly couples phonons to electrons for low-gap systems, especially solid-state or otherwise extended systems, where the role of electron–electron correlation is critical and becomes entangled with electron–nuclear correlation.<sup>68–70</sup>

## SUPPLEMENTARY MATERIAL

In the [supplementary material](https://doi.org/10.60893/figshare.jcp.c.7732025), we include a test of the electronic continuity equation using *σ* = 1 bohr for the basis-free results and a table showing the sum of squares error for the electronic continuity equation.

## ACKNOWLEDGMENTS

This work was supported by the National Science Foundation under Grant No. CHE-2422858. We thank Mansi Bhati for helpful discussions. J.E.S. thanks Daniel Ezra Subotnik for a lifetime of probing questions.

## AUTHOR DECLARATIONS

### Conflict of Interest

The authors have no conflicts to disclose.

### Author Contributions

Zhen Tao and Tian Qiu contributed equally to this work.

**Zhen Tao**: Conceptualization (equal); Data curation (equal); Investigation (equal); Methodology (equal); Writing – original draft (equal); Writing – review & editing (equal). **Tian Qiu**: Conceptualization (equal); Data curation (equal); Investigation (equal); Methodology (equal); Writing – original draft (equal); Writing – review & editing (equal). **Xuezhi Bian**: Conceptualization (supporting); Data curation (supporting); Investigation (supporting); Methodology (supporting); Writing – original draft (supporting); Writing – review & editing (supporting). **Titouan Duston**: Investigation (supporting); Methodology (supporting); Writing – review & editing (supporting). **Nadine Bradbury**: Investigation (supporting); Methodology (supporting); Writing – review & editing (supporting). **Joseph E. Subotnik**: Conceptualization (equal); Data curation (equal); Funding acquisition (lead); Investigation (equal); Methodology (equal); Writing – original draft (equal); Writing – review & editing (equal).

## DATA AVAILABILITY

The data that support the findings of this study are available within the article and its [supplementary material](https://doi.org/10.60893/figshare.jcp.c.7732025).

[A Basis-Free Phase Space Electronic Hamiltonian That Recovers Beyond Born-Oppenheimer Electronic Momentum and Current Density (Supplemental Material)](https://figshare.com/articles/figure/A_Basis-Free_Phase_Space_Electronic_Hamiltonian_That_Recovers_Beyond_Born-Oppenheimer_Electronic_Momentum_and_Current_Density_Supplemental_Material_/28642283)

[Download](https://ndownloader.figstatic.com/files/53153225)

## References (70 total, showing 70)

1. R. Naaman and D. H. Waldeck, “Chiral-induced spin selectivity effect,” J. Phys. Chem. Lett. 3, 2178 (2012). [ https://doi.org/10.1021/jz300793y](https://doi.org/10.1021/jz300793y)

2. J. Fransson, “Vibrational origin of exchange splitting and chiral-induced spin selectivity,” Phys. Rev. B 102, 235416 (2020). [ https://doi.org/10.1103/physrevb.102.235416](https://doi.org/10.1103/physrevb.102.235416)

3. J. Gersten, K. Kaasbjerg, and A. Nitzan, “Induced spin filtering in electron transmission through chiral molecular layers adsorbed on metals with strong spin–orbit coupling,” J. Chem. Phys. 139, 114111 (2013). [ https://doi.org/10.1063/1.4820907](https://doi.org/10.1063/1.4820907)

4. H. J. Eckvahl, N. A. Tcyrulnikov, A. Chiesa, J. M. Bradley, R. M. Young, S. Carretta, M. D. Krzyaniak, and M. R. Wasielewski, “Direct observation of chirality-induced spin selectivity in electron donor–acceptor molecules,” Science 382, 197 (2023). [ https://doi.org/10.1126/science.adj5328](https://doi.org/10.1126/science.adj5328)

5. C. Li, R. Requist, and E. K. U. Gross, “Energy, momentum, and angular momentum transfer between electrons and nuclei,” Phys. Rev. Lett. 128, 113001 (2022). [ https://doi.org/10.1103/physrevlett.128.113001](https://doi.org/10.1103/physrevlett.128.113001)

6. Y. Shu, L. Zhang, Z. Varga, K. A. Parker, S. Kanchanakungwankul, S. Sun, and D. G. Truhlar, “Conservation of angular momentum in direct nonadiabatic dynamics,” J. Phys. Chem. Lett. 11, 1135 (2020). [ https://doi.org/10.1021/acs.jpclett.9b03749](https://doi.org/10.1021/acs.jpclett.9b03749)

7. Z. Tao, X. Bian, Y. Wu, J. Rawlinson, R. G. Littlejohn, and J. E. Subotnik, “Total angular momentum conservation in Ehrenfest dynamics with a truncated basis of adiabatic states,” J. Chem. Phys. 160, 054104 (2024). [ https://doi.org/10.1063/5.0177778](https://doi.org/10.1063/5.0177778)

8. X. Bian, Z. Tao, Y. Wu, J. Rawlinson, R. G. Littlejohn, and J. E. Subotnik, “Total angular momentum conservation in *ab initio* Born–Oppenheimer molecular dynamics,” Phys. Rev. B 108, L220304 (2023). [ https://doi.org/10.1103/physrevb.108.l220304](https://doi.org/10.1103/physrevb.108.l220304)

9. N. V. Cohan and H. F. Hameka, “Isotope effects in optical rotation,” J. Am. Chem. Soc. 88, 2136 (1966). [ https://doi.org/10.1021/ja00962a010](https://doi.org/10.1021/ja00962a010)

10. A. D. Buckingham, P. W. Fowler, and P. A. Galwas, “Velocity-dependent property surfaces and the theory of vibrational circular dichroism,” Chem. Phys. 112, 1 (1987). [ https://doi.org/10.1016/0301-0104(87)85017-6](https://doi.org/10.1016/0301-0104(87)85017-6)

11. L. A. Nafie, “Adiabatic molecular properties beyond the Born–Oppenheimer approximation. Complete adiabatic wave functions and vibrationally induced electronic current density,” J. Chem. Phys. 79, 4950 (1983). [ https://doi.org/10.1063/1.445588](https://doi.org/10.1063/1.445588)

12. P. J. Stephens, “Theory of vibrational circular dichroism,” J. Phys. Chem. 89, 748 (1985). [ https://doi.org/10.1021/j100251a006](https://doi.org/10.1021/j100251a006)

13. R. Littlejohn, J. Rawlinson, and J. Subotnik, “Representation and conservation of angular momentum in the Born–Oppenheimer theory of polyatomic molecules,” J. Chem. Phys. 158, 104302 (2023). [ https://doi.org/10.1063/5.0143809](https://doi.org/10.1063/5.0143809)

14. M. V. Berry and J. M. Robbins, “Chaotic classical and half-classical adiabatic reactions: Geometric magnetism and deterministic friction,” Proc. R. Soc. A 442, 659 (1993). [ https://doi.org/10.1098/rspa.1993.0127](https://doi.org/10.1098/rspa.1993.0127)

15. T. Culpitt, L. D. M. Peters, E. I. Tellgren, and T. Helgaker, “Ab initio molecular dynamics with screened Lorentz forces. I. Calculation and atomic charge interpretation of berry curvature,” J. Chem. Phys. 155, 024104 (2021). [ https://doi.org/10.1063/5.0055388](https://doi.org/10.1063/5.0055388)

16. L. D. M. Peters, T. Culpitt, E. I. Tellgren, and T. Helgaker, “Magnetic-translational sum rule and approximate models of the molecular berry curvature,” J. Chem. Phys. 157, 134108 (2022). [ https://doi.org/10.1063/5.0112943](https://doi.org/10.1063/5.0112943)

17. S. Ren, J. Bonini, M. Stengel, C. E. Dreyer, and D. Vanderbilt, “Adiabatic dynamics of coupled spins and phonons in magnetic insulators,” Phys. Rev. X 14, 011041 (2024). [ https://doi.org/10.1103/physrevx.14.011041](https://doi.org/10.1103/physrevx.14.011041)

18. Y. Wu and J. E. Subotnik, “Semiclassical description of nuclear dynamics moving through complex-valued single avoided crossings of two electronic states,” J. Chem. Phys. 154, 234101 (2021). [ https://doi.org/10.1063/5.0054014](https://doi.org/10.1063/5.0054014)

19. C. Wittig, “The Landau–Zener formula,” J. Phys. Chem. B 109, 8428 (2005). [ https://doi.org/10.1021/jp040627u](https://doi.org/10.1021/jp040627u)

20. M. Amano and K. Takatsuka, “Quantum fluctuation of electronic wave-packet dynamics coupled with classical nuclear motions,” J. Chem. Phys. 122, 084113 (2005). [ https://doi.org/10.1063/1.1854115](https://doi.org/10.1063/1.1854115)

21. K. Takatsuka and T. Yonehara, “Exploring dynamical electron theory beyond the Born–Oppenheimer framework: From chemical reactivity to non-adiabatically coupled electronic and nuclear wavepackets on-the-fly under laser field,” Phys. Chem. Chem. Phys. 13, 4987 (2011). [ https://doi.org/10.1039/c0cp00937g](https://doi.org/10.1039/c0cp00937g)

22. V. Krishna, “Path integral formulation for quantum nonadiabatic dynamics and the mixed quantum classical limit,” J. Chem. Phys. 126, 134107 (2007). [ https://doi.org/10.1063/1.2716387](https://doi.org/10.1063/1.2716387)

23. P. V. Parandekar and J. C. Tully, “Mixed quantum-classical equilibrium,” J. Chem. Phys. 122, 094102 (2005). [ https://doi.org/10.1063/1.1856460](https://doi.org/10.1063/1.1856460)

24. J. R. Schmidt, P. V. Parandekar, and J. C. Tully, “Mixed quantum-classical equilibrium: Surface hopping,” J. Chem. Phys. 129, 044104 (2008). [ https://doi.org/10.1063/1.2955564](https://doi.org/10.1063/1.2955564)

25. A. Abedi, N. T. Maitra, and E. K. U. Gross, “Exact factorization of the time-dependent electron-nuclear wave function,” Phys. Rev. Lett. 105, 123002 (2010). [ https://doi.org/10.1103/physrevlett.105.123002](https://doi.org/10.1103/physrevlett.105.123002)

26. A. Abedi, N. T. Maitra, and E. K. U. Gross, “Correlated electron-nuclear dynamics: Exact factorization of the molecular wavefunction,” J. Chem. Phys. 137, 22A530 (2012). [ https://doi.org/10.1063/1.4745836](https://doi.org/10.1063/1.4745836)

27. A. Scherrer, F. Agostini, D. Sebastiani, E. K. U. Gross, and R. Vuilleumier, “On the mass of atoms in molecules: Beyond the Born–Oppenheimer approximation,” Phys. Rev. X 7, 031035 (2017). [ https://doi.org/10.1103/physrevx.7.031035](https://doi.org/10.1103/physrevx.7.031035)

28. F. Talotta, D. Lauvergnat, and F. Agostini, “Describing the photo-isomerization of a retinal chromophore model with coupled and quantum trajectories,” J. Chem. Phys. 156, 184104 (2022). [ https://doi.org/10.1063/5.0089415](https://doi.org/10.1063/5.0089415)

29. C. C. Martens, “Surface hopping by consensus,” J. Phys. Chem. Lett. 7, 2610 (2016). [ https://doi.org/10.1021/acs.jpclett.6b01186](https://doi.org/10.1021/acs.jpclett.6b01186)

30. C. C. Martens, “Surface hopping without momentum jumps: A quantum-trajectory-based approach to nonadiabatic dynamics,” J. Phys. Chem. A 123, 1110 (2019). [ https://doi.org/10.1021/acs.jpca.8b10487](https://doi.org/10.1021/acs.jpca.8b10487)

31. G. H. Gossel, F. Agostini, and N. T. Maitra, “Coupled-trajectory mixed quantum-classical algorithm: A deconstruction,” J. Chem. Theory Comput. 14, 4513 (2018). [ https://doi.org/10.1021/acs.jctc.8b00449](https://doi.org/10.1021/acs.jctc.8b00449)

32. D. A. Micha, “A self-consistent eikonal treatment of electronic transitions in molecular collisions,” J. Chem. Phys. 78, 7138 (1983). [ https://doi.org/10.1063/1.444753](https://doi.org/10.1063/1.444753)

33. S. Weinberg, “Eikonal method in magnetohydrodynamics,” Phys. Rev. 126, 1899 (1962). [ https://doi.org/10.1103/physrev.126.1899](https://doi.org/10.1103/physrev.126.1899)

34. M. V. Berry, “Quantum phase corrections from adiabatic iteration,” Proc. R. Soc. A 414, 31 (1987). [ https://doi.org/10.1098/rspa.1987.0131](https://doi.org/10.1098/rspa.1987.0131)

35. M. V. Berry, “Histories of adiabatic quantum transitions,” Proc. R. Soc. A 429, 61 (1990). [ https://doi.org/10.1098/rspa.1990.0051](https://doi.org/10.1098/rspa.1990.0051)

36. N. Shenvi, “Phase-space surface hopping: Nonadiabatic dynamics in a superadiabatic basis,” J. Chem. Phys. 130, 124117 (2009). [ https://doi.org/10.1063/1.3098321](https://doi.org/10.1063/1.3098321)

37. Y. Wu, J. Rawlinson, R. G. Littlejohn, and J. E. Subotnik, “Linear and angular momentum conservation in surface hopping methods,” J. Chem. Phys. 160, 024119 (2024). [ https://doi.org/10.1063/5.0179599](https://doi.org/10.1063/5.0179599)

38. Z. Tao, T. Qiu, M. Bhati, X. Bian, T. Duston, J. Rawlinson, R. G. Littlejohn, and J. E. Subotnik, “Practical phase-space electronic Hamiltonians for *ab initio* dynamics,” J. Chem. Phys. 160, 124101 (2024). [ https://doi.org/10.1063/5.0192084](https://doi.org/10.1063/5.0192084)

39. S. Patchkovskii, “Electronic currents and Born–Oppenheimer molecular dynamics,” J. Chem. Phys. 137, 084109 (2012). [ https://doi.org/10.1063/1.4747540](https://doi.org/10.1063/1.4747540)

40. K. Hanasaki and K. Takatsuka, “On the molecular electronic flux: Role of nonadiabaticity and violation of conservation,” J. Chem. Phys. 154, 164112 (2021). [ https://doi.org/10.1063/5.0049821](https://doi.org/10.1063/5.0049821)

41. L. A. Nafie, “Velocity-gauge formalism in the theory of vibrational circular dichroism and infrared absorption,” J. Chem. Phys. 96, 5687 (1992). [ https://doi.org/10.1063/1.462668](https://doi.org/10.1063/1.462668)

42. T. Duston, Z. Tao, X. Bian, M. Bhati, J. Rawlinson, R. G. Littlejohn, Z. Pei, Y. Shao, and J. E. Subotnik, “A phase-space electronic Hamiltonian for vibrational circular dichroism,” J. Chem. Theory Comput. 20, 7904 (2024). [ https://doi.org/10.1021/acs.jctc.4c00662](https://doi.org/10.1021/acs.jctc.4c00662)

43. Z. Tao, T. Duston, Z. Pei, Y. Shao, J. Rawlinson, R. Littlejohn, and J. E. Subotnik, “An electronic phase-space Hamiltonian approach for electronic current density and vibrational circular dichroism,” J. Chem. Phys. 161, 204107 (2024). [ https://doi.org/10.1063/5.0233618](https://doi.org/10.1063/5.0233618)

44. D. R. Bates and R. McCarroll, “Electron capture in slow collisions,” Proc. R. Soc. A 245, 175 (1958). [ https://doi.org/10.1098/rspa.1958.0075](https://doi.org/10.1098/rspa.1958.0075)

45. W. R. Thorson and J. B. Delos, “Theory of near-adiabatic collisions. I. Electron translation factor method,” Phys. Rev. A 18, 117 (1978). [ https://doi.org/10.1103/physreva.18.117](https://doi.org/10.1103/physreva.18.117)

46. L. F. Errea, C. Harel, H. Jouini, L. Mendez, B. Pons, and A. Riera, “Common translation factor method,” J. Phys. B: At., Mol. Opt. Phys. 27, 3603 (1994). [ https://doi.org/10.1088/0953-4075/27/16/010](https://doi.org/10.1088/0953-4075/27/16/010)

47. E. Deumens, A. Diz, R. Longo, and Y. Öhrn, “Time-dependent theoretical treatments of the dynamics of electrons and nuclei in molecular systems,” Rev. Mod. Phys. 66, 917 (1994). [ https://doi.org/10.1103/revmodphys.66.917](https://doi.org/10.1103/revmodphys.66.917)

48. T. G. Winter, “Electron transfer in *p*–He<sup>+</sup> and He<sup>2+</sup>-H collisions using a Sturmian basis,” Phys. Rev. A 25, 697 (1982). [ https://doi.org/10.1103/physreva.25.697](https://doi.org/10.1103/physreva.25.697)

49. S. B. Schneiderman and A. Russek, “Velocity-dependent orbitals in proton-on-hydrogen-atom collisions,” Phys. Rev. 181, 311 (1969). [ https://doi.org/10.1103/physrev.181.311](https://doi.org/10.1103/physrev.181.311)

50. S. Fatehi, E. Alguire, Y. Shao, and J. E. Subotnik, “Analytic derivative couplings between configuration-interaction-singles states with built-in electron-translation factors for translational invariance,” J. Chem. Phys. 135, 234105 (2011). [ https://doi.org/10.1063/1.3665031](https://doi.org/10.1063/1.3665031)

51. V. Athavale, X. Bian, Z. Tao, Y. Wu, T. Qiu, J. Rawlinson, R. G. Littlejohn, and J. E. Subotnik, “Surface hopping, electron translation factors, electron rotation factors, momentum conservation, and size consistency,” J. Chem. Phys. 159, 114120 (2023). [ https://doi.org/10.1063/5.0160965](https://doi.org/10.1063/5.0160965)

52. T. Qiu, M. Bhati, Z. Tao, X. Bian, J. Rawlinson, R. G. Littlejohn, and J. E. Subotnik, “A simple one-electron expression for electron rotational factors,” J. Chem. Phys. 160, 124102 (2024). [ https://doi.org/10.1063/5.0192083](https://doi.org/10.1063/5.0192083)

53. M. Senechal, “Mathematical structures: *Spatial Tessellations*. Concepts and applications of voronoi diagrams. Atsuyuki Okabe, Barry Boots, and Kokichi Sugihara. Wiley, New York, 1992. xii, 532 pp., illus. \$89.95. Wiley series in probability and mathematical statistics,” Science 260, 1170–1173 (1993). [ https://doi.org/10.1126/science.260.5111.1170](https://doi.org/10.1126/science.260.5111.1170)

54. R. Littlejohn, J. Rawlinson, and J. Subotnik, “Diagonalizing the Born–Oppenheimer Hamiltonian via Moyal perturbation theory, nonadiabatic corrections, and translational degrees of freedom,” J. Chem. Phys. 160, 114103 (2024). [ https://doi.org/10.1063/5.0192465](https://doi.org/10.1063/5.0192465)

55. E. Epifanovsky, A. T. B. Gilbert, X. Feng, J. Lee, Y. Mao, N. Mardirossian, P. Pokhilko, A. F. White, M. P. Coons, A. L. Dempwolff et al, “Software for the frontiers of quantum chemistry: An overview of developments in the Q-Chem 5 package,” J. Chem. Phys. 155, 084801 (2021). [ https://doi.org/10.1063/5.0055522](https://doi.org/10.1063/5.0055522)

56. R. G. Littlejohn and W. G. Flynn, “Geometric phases in the asymptotic theory of coupled wave equations,” Phys. Rev. A 44, 5239 (1991). [ https://doi.org/10.1103/physreva.44.5239](https://doi.org/10.1103/physreva.44.5239)

57. I. A. Aucar, S. S. Gómez, M. C. R. de Azúa, and C. G. Giribet, “Theoretical study of the nuclear spin-molecular rotation coupling for relativistic electrons and non-relativistic nuclei,” J. Chem. Phys. 136, 204119 (2012). [ https://doi.org/10.1063/1.4721627](https://doi.org/10.1063/1.4721627)

58. A. Nitzan, *Chemical Dynamics in Condensed Phases* (Oxford University Press, 2006). [DOI](https://doi.org/10.1093/oso/9780198529798.001.0001)

59. X. Bian, Y. Wu, T. Qiu, Z. Tao, and J. E. Subotnik, “A semiclassical non-adiabatic phase-space approach to molecular translations and rotations: Surface hopping with electronic inertial effects,” J. Chem. Phys. 161, 234114 (2024). [ https://doi.org/10.1063/5.0242673](https://doi.org/10.1063/5.0242673)

60. F. Jensen, *Introduction to Computational Chemistry* (Wiley, 1999).

61. David Sherrill CIS notes, [http://vergil.chemistry.gatech.edu/notes/ci.pdf](http://vergil.chemistry.gatech.edu/notes/ci.pdf).

62. A. Scherrer, F. Agostini, D. Sebastiani, E. K. U. Gross, and R. Vuilleumier, “Nuclear velocity perturbation theory for vibrational circular dichroism: An approach based on the exact factorization of the electron-nuclear wave function,” J. Chem. Phys. 143, 074106 (2015). [ https://doi.org/10.1063/1.4928578](https://doi.org/10.1063/1.4928578)

63. E. Ditler, T. Zimmermann, C. Kumar, and S. Luber, “Implementation of nuclear velocity perturbation and magnetic field perturbation theory in CP2K and their application to vibrational circular dichroism,” J. Chem. Theory Comput. 18, 2448 (2022). [ https://doi.org/10.1021/acs.jctc.2c00006](https://doi.org/10.1021/acs.jctc.2c00006)

64. X. Bian, C. Khan, T. Duston, J. Rawlinson, R. G. Littlejohn, and J. E. Subotnik, “A phase-space view of vibrational energies without the Born–Oppenheimer framework,” J. Chem. Theory Comput. 21(6), 2880–2893 (2025). [ https://doi.org/10.1021/acs.jctc.4c01294](https://doi.org/10.1021/acs.jctc.4c01294)

65. S. Davis, D. T. Anderson, G. Duxbury, and D. J. Nesbitt, “Jet-cooled molecular radicals in slit supersonic discharges: Sub-Doppler infrared studies of methyl radical,” J. Chem. Phys. 107, 5661 (1997). [ https://doi.org/10.1063/1.474259](https://doi.org/10.1063/1.474259)

66. B. P. Bloom, Y. Paltiel, R. Naaman, and D. H. Waldeck, “Chiral induced spin selectivity,” Chem. Rev. 124, 1950 (2024). [ https://doi.org/10.1021/acs.chemrev.3c00661](https://doi.org/10.1021/acs.chemrev.3c00661)

67. J. R. Schrieffer, *Theory of Superconductivity* (CRC Press, 2018). [DOI](https://doi.org/10.1201/9780429495700)

68. T. Helgaker and P. Jorgensen, *Molecular Electronic Structure Theory* (Wiley, New York, 2013).

69. G. P. Chen, V. K. Voora, M. M. Agee, S. G. Balasubramani, and F. Furche, “Random-phase approximation methods,” Annu. Rev. Phys. Chem. 68, 421 (2017). [ https://doi.org/10.1146/annurev-physchem-040215-112308](https://doi.org/10.1146/annurev-physchem-040215-112308)

70. J. A. Parkhill and M. Head-Gordon, “A tractable and accurate electronic structure method for static correlations: The perfect hextuples model,” J. Chem. Phys. 133, 024103 (2010). [ https://doi.org/10.1063/1.3456001](https://doi.org/10.1063/1.3456001)
