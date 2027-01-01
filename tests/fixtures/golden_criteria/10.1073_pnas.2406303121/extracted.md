---
title: "The kinetics of SARS-CoV-2 infection based on a human challenge study"
authors: "Sarafa A. Iyaniwura, Ruy M. Ribeiro, Carolin Zitzmann, Tin Phan, Ruian Ke, Alan S. Perelson"
journal: "Proceedings of the National Academy of Sciences"
doi: "10.1073/pnas.2406303121"
publication_dates: [{"kind": "unspecified", "value": "2024/11/12", "source": "citation_publication_date"}, {"kind": "online", "value": "2024/11/07", "source": "citation_online_date"}, {"kind": "unspecified", "value": "2024-11-7", "source": "dc.date"}]
source: "pnas"
acquisition:
  provider: "pnas"
  route: "browser_html"
  representation: "html"
  transport: "browser"
  fallback_used: false
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 16234
---

# The kinetics of SARS-CoV-2 infection based on a human challenge study

Edited by Marcus Feldman, Stanford University, Stanford, CA; received March 28, 2024; accepted October 9, 2024

## Significance

Studying the early dynamics of severe acute respiratory syndrome coronavirus 2 (SARS-CoV-2) infection in humans is difficult. Here, we take advantage of a detailed dataset from a human challenge study to fit dynamic models that include innate and adaptive immune responses to longitudinal changes in both infectious and total virus. We uncovered a nonlinear relationship between total virus and infectious virus. We found that viral replication, after a short delay, is rapid, with a doubling time of ~2 h for viral RNA and ~3 h for infectious virus. We also found that innate immunity wanes as virus is brought under control, which together with adaptive immunity, initiated ~7 to 10 d postinfection, contributes to a multiphasic viral decline experienced by some participants.

## Abstract

Studying the early events that occur after viral infection in humans is difficult unless one intentionally infects volunteers in a human challenge study. Here, we use data about severe acute respiratory syndrome coronavirus 2 (SARS-CoV-2) in such a study in combination with mathematical modeling to gain insights into the relationship between the amount of virus in the upper respiratory tract and the immune response it generates. We propose a set of dynamic models of increasing complexity to dissect the roles of target cell limitation, innate immunity, and adaptive immunity in determining the observed viral kinetics. We introduce an approach for modeling the effect of humoral immunity that describes a decline in infectious virus after immune activation. We fit our models to viral load and infectious titer data from all the untreated infected participants in the study simultaneously. We found that a power-law with a power *h* < 1 describes the relationship between infectious virus and viral load. Viral replication at the early stage of infection is rapid, with a doubling time of ~2 h for viral RNA and ~3 h for infectious virus. We estimate that adaptive immunity is initiated ~7 to 10 d postinfection and appears to contribute to a multiphasic viral decline experienced by some participants; the viral rebound experienced by other participants is consistent with a decline in the interferon response. Altogether, we quantified the kinetics of SARS-CoV-2 infection, shedding light on the early dynamics of the virus and the potential role of innate and adaptive immunity in promoting viral decline during infection.

## Main Text

Severe acute respiratory syndrome coronavirus 2 (SARS-CoV-2) continues to spread worldwide, with over 776 million reported cases and 7 million deaths as of August 14, 2024 ([1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r1)). SARS-CoV-2 is a highly contagious virus that primarily infects cells in the respiratory tract and lungs and is the causal agent of COVID-19 ([2](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r2)–[5](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r5)) that was first detected in Wuhan, China, in December 2019 ([6](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r6)).

During acute infection, SARS-CoV-2 viral load, measured by the qPCR in samples from nose (or throat) swabs, increases rapidly, reaches a peak, and then declines ([7](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r7)–[9](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r9)). However, qPCR does not measure virus infectivity, which is critical to define an individual’s infectiousness. We and others have previously studied viral infectivity as a function of viral RNA measured by qPCR ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10)–[13](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r13)). Understanding the initial acute dynamics of the virus and how total viral RNA relates to infectious virus during infection can help provide insight into the pathogenesis of the disease and the window of infectiousness of an individual. To this end, many studies used viral dynamic models to analyze the within-host kinetics of SARS-CoV-2 ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [14](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r14)–[23](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r23)). These models typically describe the RNA dynamics during infection; however, they provide limited information about the infectiousness of the virus. Some studies have incorporated both viral RNA and infectious virus in their models ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10)–[13](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r13), [24](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r24)–[29](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r29)), and except for refs. [10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10) and [12](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r12), these models assume a linear relationship between the two viral quantities. Moreover, many of the datasets used to study the in vivo dynamics of SARS-CoV-2 were obtained after the onset of symptoms, without knowledge of the infection date and information on the viral dynamics during the early stages of infection ([5](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r5), [20](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r20), [30](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r30)). This lack of information makes studying the virus’s initial growth phase and early dynamics challenging.

Here, we aim to understand better the in vivo kinetics of the virus during infection using mathematical modeling. We used longitudinal nasal viral RNA and infectious virus measurements taken every 12 h from 12 individuals in a unique SARS-CoV-2 human challenge study ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)). An advantage of using this dataset is the availability of the infection date and twice daily viral RNA and quantitative infectious virus measurements for each participant. This high-resolution dataset allows us to quantify precisely how the infectious virus relates to the viral RNA during infection and the in vivo kinetics of the two quantities throughout the course of infection.

## Methods

### Data.

We digitized, using WebPlotDigitizer software v4.6 ([31](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r31)), the longitudinal viral RNA and infectious virus measurements for the participants of a SARS-CoV-2 human challenge study (extended figure 5 from ref. [8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)), an open, nonrandomized clinical trial NCT04865237 ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)). The data were recently published ([32](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r32)), after our study was completed, but we confirmed that the digitized data are nearly identical to the published data. In the study, thirty-six healthy unvaccinated individuals, aged 18 to 29 y with no evidence of previous SARS-CoV-2 infection, were challenged intranasally with 10 Tissue Culture Infectious Doses (TCID<sub>50</sub>) of a wild-type SARS-CoV-2 (SARS-CoV-2/human/GBR/484861/2020). Viral RNA was quantified in nose swabs using qPCR and at the same time, infectious virus was quantified in terms of focus forming units (FFU) using a focus-forming assay. Here, we analyze the data from the 12 participants in the study, who developed an infection and were not treated with remdesivir or other antivirals ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)).

[Fig. 1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig01) shows the 12 participants’ longitudinal nasal viral RNA (in log<sub>10</sub> copies/mL, black) and infectious virus (in log<sub>10</sub> FFU/mL, red) measurements throughout the infection. Notice that there is a delay postinoculation in detecting both viral quantities, although the viral RNA was detected earlier than the infectious virus. An average delay of approximately 2 d was reported for viral RNA ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)). Furthermore, the infectious virus level is lower than the viral RNA’s, becoming undetectable much earlier than the viral RNA, which itself becomes undetectable by day 20 postinoculation for most participants. The lower limit of quantification (LLOQ) for viral RNA was 3 log<sub>10</sub> copies/mL and the lower limit of detection (LLOD) was indicated as 0 log<sub>10</sub> copies/mL ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)). Similarly, the LLOQ for infectious virus was 1.27 log<sub>10</sub> FFU/mL and the LLOD was 0 log<sub>10</sub> FFU/mL ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)).

![Figure 1](acquisition/figure-1-2026-09-15.jpg)

**Fig. 1.** Digitized nasal viral RNA and infectious virus from a SARS-CoV-2 human challenge study (from extended figure 5 of ref. [8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)). Longitudinal viral RNA (black dots) and infectious virus (red dots) measurements for the 12 infected, untreated participants in the human challenge study (we use the original ID numbers). Solid lines are used to connect data. The horizontal dashed lines are the LLOQ, 3 log<sub>10</sub> copies/mL for viral RNA (black) and 1.27 log<sub>10</sub> FFU/mL for infectious virus (red). Open circles represent measurements below the LLOQ.

## Mathematical Models

### The Relationship between Total and Infectious Virus.

We studied the relationship between total viral RNA (*V*) and infectious virus (*V<sub>i</sub>*) during SARS-CoV-2 infection using a power-law model (PLM), given by

**\[1\]**

$$
V_{i} = f(V) = BV^{h},
$$

where *B* and *h* are constants to be estimated from the data. This equation is more general than the linear relationship, i.e., *h* = 1, that has frequently been used ([13](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r13), [24](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r24)–[29](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r29)) and thus allows us to test whether this nonlinear model is more compatible with the data. We incorporate this model into our viral dynamic models to link the viral RNA and infectious virus kinetics during infection. As done previously ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10)), we also studied a saturation model, where *f*(*V*) is a Hill function ([*SI Appendix*, S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)), but that model and the linear model were not as good at describing the data.

### Model of Viral Dynamics.

Next, we studied the in vivo kinetics of the virus using viral dynamics models. We started with a simple target-cell limited (TCL) model ([3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r3), [10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [12](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r12), [18](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r18), [21](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r21), [33](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r33)–[37](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r37)), which was later extended to include innate and adaptive immune responses. Our best performing model incorporates both forms of immune responses to viral infection.

Our TCL model keeps track of the total number of target cells (*T*), cells in the eclipse phase (*E*), and productively infected cells (*I*). We also keep track of the viral RNA representing total virus (*V*) and infectious virus (*V<sub>i</sub>*) and assume that only the infectious virus can infect target cells ([Fig. 2](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig02) and [*SI Appendix*, S2](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). Note that *V* includes both infectious virus and noninfectious virus, the latter of which we do not track separately. This model was extended to include an innate immune response. Specifically, we consider the action of type-I and type-III interferons (IFN) that put target cells into an antiviral state, refractory to viral infection ([38](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r38)–[40](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r40)). IFNs are produced both by infected cells and by innate cells such as plasmacytoid dendritic cells, which are recruited in response to cell infection. However, we do not explicitly model the IFN concentration but rather assume that the concentration is proportional to the number of infected cells as has been done previously ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [41](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r41)) ([*SI Appendix*, S3](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). In addition to the dynamics captured by the TCL model, this model keeps track of cells in the refractory state (R). We refer to this model as the refractory cell model (RCM) ([Fig. 2](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig02)). The model equations are

**\[2\]**

$$
\begin{matrix} {\frac{\mathit{dT}}{\mathit{dt}} = - \beta V_{i}T - \phi IT + \rho R,} \\ {\frac{\mathit{dR}}{\mathit{dt}} = \phi IT - \rho R,} \\ {\frac{\mathit{dE}}{\mathit{dt}} = \beta V_{i}T - kE,} \\ {\frac{\mathit{dI}}{\mathit{dt}} = kE - \delta I,} \\ {\frac{\mathit{dV}}{\mathit{dt}} = \pi I - cV,} \\ {V_{i} = f(V),} \end{matrix}
$$

![Figure 2](acquisition/assets-2026-09-15/b9dbb4826bce9ec7-http-1.bin)

**Fig. 2.** Schematic illustration of the dynamic models. The TCL model (light green rectangle), RCM (rectangle with dashed border), and the RCM with humoral immune response (entire diagram). Target cells (*T*) are infected by infectious virus (*V<sub>i</sub>*) at rate *β* and transition through an eclipse phase (*E*) before becoming productively infected at per capita rate *k*. Productively infected cells (*I*) die at the per capita rate *δ* and produce virus (*V*), at constant rate *π*, which is then cleared at per capita rate *c*. The virus population includes both infectious virus (*V<sub>i</sub>,* colored red) and noninfectious virus (colored blue). For the RCM, target cells also become refractory to infection due to the actions of type-I and type-III IFNs at rate ϕ, and refractory cells transition to back to the target state at rate *ρ*. Neutralizing antibodies bind infectious viruses, thereby preventing them from infecting target cells. Diagram created with [BioRender.com](https://BioRender.com).

where *f*(*V*) is the power-law function given by Eq. [**1**](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#eqn1). The model parameters are defined in the caption to [Fig. 2](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig02).

Due to the action of IFN, target cells transition to a refractory state at per capita rate *ϕ* and refractory cells transition back to the target cell state at rate *ρ*. We considered a scenario where the transition of refractory cells to target cells occurs at a constant rate (*ρ* is constant throughout infection) and another where the return depends on the density of productively infected cells (since we assume that the concentration of IFN is proportional to infected cells), i.e., *ρ*≡*ρ*(*I*). The return from the refractory state is not expected to occur when *I* is large and IFN levels are high ([42](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r42)). To allow this transition to occur mainly once *I* falls below a threshold value, we chose to use the following Hill function,

**\[3\]**

$$
\rho(I) = \rho_{0}\left({1 - \frac{I^{n}}{\begin{matrix} {I^{n} + K_{\rho}^{n}} \end{matrix}}} \right),
$$

where $\rho_{0}$ is the baseline rate at which cells in refractory state transition to target cells once the infection is cleared, *I* is the number of infected cells, *K<sub>ρ</sub>* is the number of infected cells required to achieve half of the baseline rate $\rho_{0}$, and *n* is the Hill coefficient ([43](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r43)).

Although 10 TCID<sub>50</sub> of the virus was inoculated into each participant, only 53% of the participants became infected ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)). Thus, the exact number of virions that initiated infection is unknown. Therefore, as has been done previously ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [11](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r11)), we assume that infection was initiated by one infected cell in the eclipse phase. Note that essentially this means we are modeling infection from the time the observed exponential growth of virus starts, and there could be a delay (e.g., local stochastic infection and extinction) before this growth starts. Thus, we incorporate a delay of length *t<sub>d</sub>* days between inoculation and the start of an exponential growth of the virus. That is, we set *E* = 1 cell at a time *t<sub>d</sub>*, to be estimated. In addition, we assume that there are no cells in the refractory state at the onset of infection. Note that when I ≫ *K<sub>ρ</sub>*, *ρ*(*I*) ∼ 0 and cells remain in the refractory state. However, as the infection is resolved and *I* decreases, cells lose their refractory state.

Furthermore, we incorporate the effects of an adaptive immune response into our dynamic models. We consider cell-mediated and humoral immune responses. Cell-mediated immune response involves the killing of productively infected cells by effector cells such as antigen-specific CD8+ T cells. We incorporate the effect of this immune response into our model by increasing the death rate of productively infected cells ([*SI Appendix*, S4](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). Humoral immune response is driven by B cells producing antigen-specific antibodies that bind to infectious virus, reducing their ability to infect target cells. Due to the lack of data on the neutralizing antibody concentration during infection, we model the effect of this response as a change in the relationship between viral RNA (*V*) and infectious virus (*V<sub>i</sub>*). We assume that the humoral response starts at a time *t<sub>a</sub>*(to be estimated), and leads to a decline in available infectious virus by decreasing the value of *h* in Eq. [**1**](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#eqn1) according to the following

**\[4\]**

$$
h(t) = \begin{cases} {\hspace{0.333333em}\hspace{0.333333em}\hspace{0.333333em}\hspace{0.333333em}h_{0}} & {t < t_{a}} \\ {h_{0}e^{- \sigma_{h}(t - t_{a})}} & {t \geq t_{a}} \end{cases},
$$

where *h*<sub>0</sub> is the baseline value of *h*(*t*) before humoral immunity activation, and *σ<sub>h</sub>* is the exponential decay rate of *h*<sub>0</sub> after immune response activation. The formulation in Eq. [**4**](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#eqn4) is an empirical approach to model the effect of neutralizing antibodies, and its implementation requires the availability of infectious virus measurements.

### Data Fitting and Parameter Estimation.

We fit our models to the longitudinal data (in logarithm scale) using a nonlinear mixed-effects modeling framework with Monolix version 2021R1 ([44](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r44)) ([*SI Appendix*, S5](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). First, we estimated the initial growth rate of viral RNA and infectious virus including only the participants with at least two quantified measurements of *V* or *V<sub>i</sub>*, before the peak viral level, since this is the minimum data providing information on the growth rate. Next, we fitted the power-law and saturation models to the data to find the relationship between viral RNA and infectious virus. To this end, we excluded infectious virus measurements below the LLOQ of 1.27 (log<sub>10</sub> FFU/mL) and the concomitant viral RNA measurements, because they do not provide any information regarding the relationship between *V* and *V<sub>i</sub>*, and in fact would distort it.

Finally, we fit our dynamic models to the time course of viral RNA and infectious virus simultaneously. Here, detectable viral RNA and infectious virus measurements below the respective LLOQ of 3 log<sub>10</sub> copies/mL and 1.27 log<sub>10</sub> FFU/mL, were interval-censored at the LLOQ and LLOD values. In contrast, those measurements with undetectable virus were left-censored at the respective LLOD. In addition, we excluded a few measurements below the LLOQ that occurred between the first and last quantifiable viral measurements. i.e., in the middle of the viral load curve (shown in [Fig. 1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig01)). We believe the failure to quantify viruses at these time points is likely due to sampling or measurement errors since high levels of virus were detectable before and after. Furthermore, we kept only the first viral measurement below the LLOQ after the last quantifiable viral measurement for both the viral RNA and infectious virus, excluding the multiple later measurements below the LLOQ as these measurements below the LLOQ may reflect the cessation of viral shedding.

We compared model fits based on the goodness of fit by negative log-likelihood and the corrected Bayesian information criteria (BICc) ([45](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r45)). We quantify the uncertainty in our parameter estimates using the relative SE (RSE), which is calculated by dividing the SE by the estimated parameter value. In some cases, it was not possible to evaluate the uncertainty in the estimation of a parameter, and its RSE is specified as NaN. Note that NaN does not affect the maximum likelihood estimation ([*SI Appendix*, S5](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)).

Based on prior studies, we fixed the rate at which cells in the eclipse phase become productively infected, *k* = 4/d ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [46](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r46), [47](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r47)), and the clearance rate of viral RNA at *c* = 10/d ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [20](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r20), [37](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r37)). We also assume that there are *T*<sub>0</sub> = 8 × 10<sup>7</sup> target cells at the beginning of infection ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [11](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r11), [17](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r17)).

## Results

### Relationship between Total Viral RNA and Infectious Virus.

As shown in [Fig. 1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig01), the viral RNA quickly rises to a peak level (median time of 6.5 d postinoculation) and then decays until it becomes undetectable (median time of 16.5 d postinoculation). In three individuals (IDs 13, 14, and 15), there is a secondary viral peak before the virus ultimately decays to an undetectable level. Using a mixed-effects approach, we estimated the initial growth rate of the viral RNA across all individuals to be 7.86/d (SD = 0.28) and that of infectious virus as 5.36/d (SD = 0.17). This corresponds to a doubling time of ∼2 h for viral RNA and ∼3 h for infectious virus ([*SI Appendix*, S6 and Fig. S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)), suggesting that viral RNA grows ∼1.5 times faster than infectious virus during the early stage of infection. The data in [Fig. 1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig01) show a delay in detecting both the viral RNA and infectious virus.

To better understand the relationship between the viral RNA (*V*) and infectious virus (*V<sub>i</sub>*), we quantitatively analyzed the relationship between the two variables using different models (*Methods* and [*SI Appendix*, S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). We found that a PLM, *V<sub>i</sub>* = *BV<sup>h</sup>*, with B = 2.63 × 10<sup>−3</sup> (SD = 0.22) and *h* = 0.68 (SD = 0.084) ranked best based on BICc ([*SI Appendix*, S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). Using the PLM and the exponential growth functions used to determine the growth rate of the viral RNA and infectious virus, we derived that the exponent (*h*) in the PLM is the ratio of the growth rate of infectious virus to that of viral RNA. Furthermore, using the estimated growth rates for the two viral quantities gives *h* ~ 0.68, which is the same as obtained by fitting the PLM to the entire dataset ([*SI Appendix*, S7](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)).

The fits in [Fig. 3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig03) show that the PLM (Eq. [**1**](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#eqn1)) provides an excellent description of the relationship between the viral RNA and infectious virus throughout SARS-CoV-2 infection. Nevertheless, we tried other possibilities, such as having different parameters for the PLM during the growth and decline phases of the virus or describing the relationship with a linear or saturation model. We did not find statistical support for these alternatives ([*SI Appendix*, S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). These results suggest a nonlinear relationship between the total viral RNA and infectious virus during SARS-CoV-2 infection, where the infectious virus increases sublinearly (since *h* < 1) as the viral RNA increases.

![Figure 3](acquisition/assets-2026-09-15/df8e0f1ae9b5db71-http-1.bin)

**Fig. 3.** Fits using mixed-effects of the PLM to viral RNA and infectious virus. Blue triangles and green dots are for data obtained before the viral RNA peak and postpeak, respectively. Peak viral measurements are plotted together with the prepeak data except for participant 12, who does not have prepeak measurements. The solid black line is the model prediction. The horizontal red dashed line is the LLOQ of infectious virus (1.27 log<sub>10</sub> FFU/mL). Data below the limit of quantification were not used in this analysis as there is no proper way to include them.

### Early Infection Dynamics.

We used a TCL model ([3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r3), [10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [11](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r11), [14](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r14), [37](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r37)) of SARS-CoV-2 infection ([Fig. 2](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig02)) and its extension with an innate immune response, which we refer to as the RCM ([Fig. 2](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig02) and [Eq. **2**](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#eqn2)), to analyze the virus dynamics. We used the PLM to describe the relationship between viral RNA and infectious virus in the dynamic models. Initially, we fixed this relationship with the parameters found above (*B* = 2.63 × 10<sup>−3</sup> and *h* = 0.68) but the fits obtained were poor ([*SI Appendix*, Figs. S2 and S3](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). A comparison of model fits is given in [*SI Appendix*, Table S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials). The best-fit model parameters are given in [*SI Appendix*, Tables S2 and S3](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials). It is possible that this is because in the dynamical model, we used the full dataset, including censored data below the limit of quantification that were not used to determine the power law parameters (*Methods*). Thus, we imposed the power-law relationship, but reestimated the parameters when fitting the viral dynamic models. Below we discuss and justify this further.

In fitting the models, we allowed for a delay *t<sub>d</sub>* after challenge, before infection takes hold ([*SI Appendix*, S2](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). This delay, estimated at *t<sub>d</sub>*~ 1 d improved the model description of the viral load data substantially (ΔBICc ~ 40 units) ([*SI Appendix*, Figs. S4–S7 and Tables S4–S7](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). Overall, we found that a model with a delay of ~1 d between inoculum and the start of the exponential growth of the virus and incorporating an innate response that put cells in a refractory state for infection (RCM) described the data well. Based on this and the biological relevance of the innate immune response mechanisms involved, we adopt the RCM for further analyses.

### Postpeak Viral Dynamics Predicted by Infectious Virus.

In some participants, the viral decline appears to be multiphasic, with some participants having viral rebounds toward the end of their infection (IDs 13, 14, and 15). Another common feature is a sudden and sharp decline in the viral RNA, which often coincides with the infectious virus becoming undetectable.

To understand possible mechanisms involved in the viral decline postpeak, we extended our RCM to include an adaptive immune response. We considered both *humoral* and *cell-mediated* immune mechanisms. We assume that the former involves the production of neutralizing antibodies, which bind to the virus, reducing its ability to infect target cells. We incorporated this effect by assuming that the exponent *h* in the PLM decreases with the advent of humoral immunity (*Methods*). This models the decrease in infectivity due to antibodies in a phenomenological way. We assume that the cell-mediated immune response involves killing of productively infected cells by immune cells. We incorporate this effect by increasing the death rate of infected cells after the onset of cellular immunity ([*SI Appendix*, S4](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)).

We analyzed separately both forms of adaptive immunity in the RCM, fitting each model separately to our dataset. Both models describe the viral RNA and infectious virus dynamics well for most participants ([*SI Appendix*, Figs. S8 and S9 and Tables S8 and S9](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). These extended models describe the rapid decline of virus near the end of infection better than the simpler models. The effects of adaptive immunity are estimated to start ∼7 d postchallenge. It is interesting to note that the adaptive immune response is predicted to start around the second peak for those participants with a viral rebound. Although incorporating adaptive immune response into the RCM increases the number of parameters in the model, these mechanisms improved the goodness of fit to the viral dynamics, with the humoral response improving the BICc score by 11 points (BICc = 1,457), and the cell-mediated response improving it by seven points (BICc = 1,461).

Using the humoral immune response model, we reestimated the parameters of the power-law relationship between viral RNA and infectious virus and found that the baseline *h*<sub>0</sub> = 0.84, which then declines starting at *t<sub>a</sub>* = 7.3 d postinoculation with rate *σ<sub>h</sub>* = 0.09/d. If we use these estimates to calculate the average *h* over the 20 d of infection (typical duration in our fits), we find average *h* = 0.62, which is very close to *h* = 0.68 obtained in the PLM fit to the viral data directly in [Fig. 3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig03). This suggests that the initial estimate in [Fig. 3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig03) is an average and not constant, which explains why fixing the power-law parameters from [Fig. 3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig03) in our viral dynamics model results in poor fits ([*SI Appendix*, Figs. S2 and S3](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)).

### Modeling Viral Rebound.

Incorporating adaptive immune response into our RCM improved the quality of the model fits. However, the viral rebound after the peak viral load experienced by some participants is still difficult to capture. It is likely that these rebounds require more target cells for the virus to infect, which the adaptive immunity models do not provide ([48](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r48)). One possibility is that refractory cells transition back to target cells faster after the peak, which the constant rate of transition does not capture. Therefore, we further extend the models by assuming that the rate at which refractory cells transition back into target cells depends on the density of infected cells (*Methods*) and, thus, becomes faster as infected cells decline after the peak. In our model, we assume that the level of IFN is proportional to the level of infected cells, so the transition rate out of the refractory state reflects not only the decline in infected cells but also the decline of IFN ([24](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r24), [49](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r49), [50](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r50)). We refer to this model as the density-dependent RCM (DDRCM) ([*SI Appendix*, S3](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). While this model fit the data slightly better than the RCM without density dependence, it was not favored because the extra parameters lead to an increase in the BICc of 15.3 points ([*SI Appendix*, Table S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)) The fit and best-fit parameters are given in [*SI Appendix*, Fig. S10 and Table S10](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials).

However, the DDRCM with either form of adaptive immune response improved the fit compared with the model without an adaptive immune response ([*SI Appendix*, Table S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)), with special effect in those individuals with a viral rebound ([Fig. 4](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig04) and [*SI Appendix*, Fig. S11](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). In these models, the estimated adaptive immune response activation time is ∼9 d postinoculation for the humoral response, and ∼10 d for the cell-mediated response ([Table 1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#t01) and [*SI Appendix*, Table S11](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). The DDRCM with a humoral immune response has a lower BICc score (1,461) than the model with a cell-mediated response (BICc = 1,469) and captures the viral rebound for the participants better. Note, however, that these BICc scores are not improved over the simpler RCMs with adaptive immunity. This may be because the extra parameters needed to capture the rebound are not justified when only a few participants show this rebound. In addition, the DDRCM with no adaptive immunity does not capture the different phases of viral decline and the viral rebounds well ([*SI Appendix*, Fig. S10](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)).

![Figure 4](acquisition/assets-2026-09-15/7afc350c6e5c732c-http-1.bin)

**Fig. 4.** Fits of the DDRCM with humoral immunity. Measured viral RNA in log<sub>10</sub> copies/mL (black dots) and infectious virus in log<sub>10</sub> FFU/mL (red dots). Solid lines are model fits; horizontal dashed lines are the LLOQ, 3 log<sub>10</sub> copies/mL for viral RNA (black) and 1.27 log<sub>10</sub> FFU/mL for the infectious virus (red). Vertical dashed blue lines are the estimated time of humoral immunity activation. Open circles represent measurements below the LLOQ. Estimated population parameters are shown in [Table 1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#t01).

**Table 1.**

Estimated population parameters for the DDRCM with humoral immune response

| Parameter                 | Description                                                                                                                                         | Fixed Effects (R.S.E., %)    |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------- |
| *β*(mL/FFU/d)             | Virus infection rate                                                                                                                                | 8.3 × 10<sup>–4</sup> (22.2) |
| *δ*(/d)                   | Death rate of productively infected cells                                                                                                           | 2.17 (24.0)                  |
| *π*(RNA copies/mL/cell/d) | Product of virus production rate and fraction of virus sampled on a swab (see ref. [10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10)) | 467.7 (16.7)                 |
| *ϕ*(/cell/d)              | Rate constant for conversion of target cells to refractory cells                                                                                    | 1.1 × 10<sup>–7</sup> (19.1) |
| *ρ*<sub>0</sub>(/d)       | Baseline rate at which refractory cells transition back into target cells                                                                           | 9.8 (NaN)                    |
| *n*                       | Hill coefficient for the density-dependent rate at which refractory cells transition back into target cells                                         | 4.88 (159)                   |
| *K<sub>ρ</sub>*(cells)    | Number of infected cells required to achieve half the baseline rate *ρ*<sub>0</sub>                                                                 | 1.3 × 10<sup>–3</sup> (19.0) |
| *t<sub>d</sub>*(d)        | Initial delay in target cell infection                                                                                                              | 0.87 (30.9)                  |
| *t<sub>a</sub>*(d)        | Humoral immunity activation time                                                                                                                    | 9.04 (17.4)                  |
| *B*                       | Proportionality constant in the PLM                                                                                                                 | 8.1 × 10<sup>–5</sup> (13.7) |
| *h*<sub>0</sub>           | Baseline exponent of viral RNA in the PLM before humoral immunity activation                                                                        | 0.86 (5.93)                  |
| *σ<sub>h</sub>*(/d)       | Decay rate of *h* due to humoral immunity                                                                                                           | 0.4 (71.4)                   |

Note: NaN is specified for RSE when there is too much uncertainty in the parameter estimation. The uncertainty and NaN do not affect the maximum likelihood estimation.

In the DDRCM with humoral immunity, we estimated *B* = 8.1 × 10<sup>−5</sup>, *h*<sub>0</sub> = 0.86, *t*<sub>a</sub>= 9.04 d, and *σ<sub>h</sub>* = 0.4/d for the power-law relationship between viral RNA and infectious virus ([Table 1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#t01)). This indicates that most of the virus quickly becomes noninfectious after day 9 and may help explain why infectious virus is very difficult to recover after day 10 or so ([Fig. 4](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig04)). We estimated the death rate of productively infected cells to be *δ* = 2.17/d, implying that infected cells produce and secrete viruses for an average of ~11 h during their lifespan. Since cells transition from the eclipse phase to productive infection at rate *k* = 4/d, they spend an average of 0.25 d (6 h) in the eclipse phase, and hence we estimate an average lifespan of infected cells of ~17 h. See [Table 1](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#t01) for the remaining estimated population parameters for this model. Using these parameters, we obtained a within-host basic reproduction number of *R*<sub>0</sub> = 22, where *R*<sub>0</sub> is the number of cells a single infected cell will infect at the beginning of infection when there is no target cell limitation ([*SI Appendix*, S8](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)).

## Discussion

Here, we used multiple mathematical models to study in detail and quantitatively the dynamics of SARS-CoV-2 and the biological process involved in this acute infection. Two aspects of the data make our analyses unique. First, although other studies have viral load data obtained during both the upslope and downslope of infection ([9](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r9), [51](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r51)), the actual time of infection is generally not known, and very few, if any, other studies provide the 12 h sampling frequency possible in this human challenge study ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)). We have recently shown that knowing the time of infection increases the fidelity of modeling acute infections ([52](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r52)). Second, the dataset includes both viral RNA and infectious virus levels at the same 12 h sampling frequency throughout the course of infection.

Although the simplest, TCL model describes the data reasonably well, this rich dataset supported the inclusion of additional biological mechanisms in the model. Including an innate immune response that protects cells from infection (i.e., puts them into an antiviral state that makes them refractory to infection), improved the model fits, as has been seen before in SARS-CoV-2 ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10), [11](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r11), [19](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r19)–[21](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r21), [29](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r29)) and other acute infection models ([3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r3), [33](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r33), [53](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r53)). A recent analysis of the human challenge study data using single cell RNAseq showed that IFN induced genes were the dominant induced gene subset in individuals with sustained infection and that IFN signaling was strongly activated in every cell type in both blood and the nasopharynx ([54](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r54)), consistent with our inclusion of an IFN type response in our model. An advantage of knowing the time of challenge is that we found that we needed to include a delay (average ~1 d) between the inoculation and the time the virus starts to grow exponentially. This delay could involve stochastic processes such as the infectious virions in the inoculum finding the appropriate target cell and starting a chain of infections that does not go extinct ([23](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r23), [55](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r55)). In many of the participants, this chain of infections must have gone extinct since only 53% of the participants became infected after challenge ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)). Note that we do not claim that there are no cell infections before the delay time, only that the events that initiate the exponential increase in virus (and ultimately lead to full-blown infection) have this delay. Furthermore, we found that the emergence of adaptive immune mechanisms, between days 7 and 11 postinfection, was important to improve the description of viral decline after the peak. Although inclusion of these mechanisms has been proposed before ([3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r3), [41](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r41), [56](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r56)), here, we implemented humoral immune response as reducing viral infectious titers, which is a plausible mechanistic effect as neutralizing antibodies have been shown to arise starting about a week post symptom onset ([57](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r57)). This model with refractory cells and humoral immunity was the statistically best supported model for the dataset. Our estimate for the onset of humoral immunity in the model, 7 to 11 d after challenge, is consistent with previous reports that have suggested that the effect of adaptive immune response starts ~6 to 10 d after infection ([32](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r32), [58](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r58)) and it is known that natural existing polyreactive IgM antibodies can function to neutralize viruses early in infection ([32](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r32), [59](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r59)). Further, measurements of nasal and plasma virus-specific antibody concentrations against the SARS-CoV-2 spike protein in the infected volunteers showed elevated levels started to appear around day 10 after inoculation ([32](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r32)), consistent with our modeling predictions.

In our model, infected cells produce virus at the same rate during the phases of rising and falling viral loads, which is measured as total viral RNA, but antibodies neutralize some of this virus, effectively reducing infectious viral particles. This could explain why it has been so difficult to recover infectious virus past day 10 or so, as found here and in other studies ([5](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r5), [7](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r7), [11](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r11)). A model that used a cell-mediated immune response, starting ~9 to 11 d postinoculation, instead of a humoral response, fit the data almost as well ([*SI Appendix*, Table S1](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). Analysis of the immune response data obtained during the human challenge suggests that CD8<sup>+</sup> T cell expansion started ~7 d postinoculation and peaking around day 14 ([32](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r32), [54](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r54)). Our models thus support a role for both humoral and cell-mediated responses. We also fitted a model that had both a humoral and cell-mediated response to the data (not shown). This added two additional parameters to the models with only one of these responses and not surprisingly found that the parameters were not identifiable most likely because the two responses acted similarly with the humoral response decreasing the amount of infectious virus and hence the number of infected cells and the cell-mediated response killing infected cells and thus also reducing their number.

We found that infectious virus is not a constant fraction of the total virus, but rather scales sublinearly with the total virus, and a PLM with an exponent less than one fits this relation well. The estimated PLM parameters are slightly different when we fitted the PLM directly to the viral RNA and infectious virus data compared to when we estimated the parameters together with other parameters in our dynamical models. However, we showed that the estimated power-law exponents in both instances are very similar when we averaged *h* over the course of infection in the dynamic model (RCM with humoral response). The sublinear relationship between the total viral RNA and infectious virus has been documented before in cross-sectional measurements ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10)), but here, we were able to fine-tune this relation from serial measurements throughout acute infection. This relationship means that as the virus grows to the peak, a smaller fraction is infectious. In fact, fitting the exponential increase in virus toward its peak, we found that the amount of total virus doubled every 2 h, while the amount of infectious virus doubled every 3 h, consistent with our estimate of *h* being approximately 2/3. For other viral infections, it has been noticed that an “infectious unit’’ can correspond to multiple viral particles ([60](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r60), [61](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r61)). If the number of viruses that comprise an infectious unit depends on viral density in a nonlinear manner a power law might result, with different growth rates for total virus and infectious units. Furthermore, Hatton et al. ([62](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r62)) provide empirical evidence from time-series analysis that many populations of mammals, birds, fish, and insects exhibit sublinear growth according to a power law with an exponent &lt;1, often ranging between 2/3 and 3/4, but give no mechanistic explanation. As viruses grow and compete for resources, e.g., target cells, ecosystem laws should also apply to them.

As the total virus decays postpeak, if the same power-law (i.e., with the same constant exponent, *h*<sub>0</sub>) is operational, then the fraction of infectious virus would increase at late times. Although this may seem counterintuitive, at late times, the total virus is lower, and a power-law with *V<sub>i</sub>* = *BV<sup>h</sup>* implies a higher fraction of infectious virus at a lower total virus. An increase in the fraction of infectious virus late in infection does not seem to make biological sense, and thus it is not surprising (at least a posteriori) that we found that the power-law had to change late in the infection, invoking an adaptive humoral response to generate this effect. We also note that this change in the exponent was suggested by the model fits, since initially we tried to enforce a constant exponent, which provided fits of inferior quality. It is interesting that when we average the exponent h throughout the course of infection, we recover approximately the value that we found using “static” data ([Fig. 3](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#fig03)).

Twice daily viral measurements in the early part of infection allowed a detailed view into the viral growth before peak. Our estimates of a doubling time of ~2 h for the total virus and ~3 h for infectious virus suggest the virus can expand exceedingly rapidly. Although longer doubling times have been estimated previously, ~6 h for total virus in primary human epithelial cell organoids ([63](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r63)) and ~7.3 h for infectious virus in ferrets ([29](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r29)), our estimate of the growth rate of total virus in vivo agrees well with the estimates of ~3.1 h by Gunawardana et al. ([64](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r64)) and ~2 and ~4 h by Ke et al. ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10)) from saliva and nasal samples, respectively. The twice daily measurements also revealed that the decay dynamics were complex. Therefore, we explored what mechanisms could improve the fits and found that adaptive immunity effects, either reducing viral infectiousness or increasing the death rate of infected cells, helped explain the fast decay of virus, particularly, the sudden decline in virus observed for some of the participants. This idea of an adaptive immune response being necessary to clear the virus in late stages of an acute infection has been proposed before ([58](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r58), [65](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r65), [66](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r66)), and here, we confirm it. Another interesting observation was that in some participants a viral rebound seems evident during the postpeak viral decay phase. Such rebounds have been clearly seen in people on treatment ([67](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r67)–[71](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r71)), but also in untreated cases although in smaller numbers ([51](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r51), [68](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r68), [72](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r72), [73](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r73)). It is possible that more frequent follow-up, as in the human challenge study, would show that these rebounds are more common. In any case, we explored the mechanisms that could generate these rebounds during the decay of virus. In the model, this rebound required the existence of target cells for the virus to infect and replicate in, which could be generated by the loss of the refractory state. However, a constant transition rate of refractory to target cells (*ρ*) throughout infection was unable to generate enough target cells late in infection to describe the rebound. Accordingly, we proposed a transition rate that is dependent on the concentration of infected cells, which we take as a proxy for type-I and type-III IFN maintaining the antiviral state ([*SI Appendix*, S5](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)). In the model, as the number of infected cells decreases more and more refractory cells lose this state and become targets. This mechanism was able to quantitatively describe the rebound in the participants that show such dynamics. Since only a small number of participants had clear rebounds, overall, at the population level, this model did not lead to a statistically improved fit. However, given its biological plausibility and ability to explain rebounds, which is absent in the simpler model, we think that this is a preferred model for this complex and extended dataset.

There have been many previous studies analyzing the dynamics of SARS-CoV-2 infection ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10)–[14](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r14), [17](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r17)–[19](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r19), [21](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r21), [22](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r22), [27](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r27), [29](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r29), [74](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r74), [75](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r75)), but to our knowledge, only a few of these studies analyzed this human challenge dataset ([14](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r14), [74](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r74), [75](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r75)). Carruthers et al. ([14](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r14)) used a model similar to our TCL model, which included target cells, cells in the eclipse phase, infected cells, infectious virus, and total virus, but added an effector cell population that expands as a saturating function of total virus and that kills infected cells via a mass-action law. In addition, they modeled the dynamics of total viral RNA and infectious virus separately, with different production and clearance rate parameters, so that there was no link between these two viral populations. They did not consider the innate or humoral immune responses. They fit data from 16 participants and found that for only six individuals was there strong evidence to include the effector cell response in their model, a result quite different from ours. Xu et al. ([73](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r73)) use very simplified models involving either one or two equations that allow them to fit the upward and downward trends in the viral kinetics but none of the nuances in the data. Grebennikov et al. ([74](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r74)) go to the opposite extreme and introduce a model with 15 equations and over 50 parameters. Here, we introduced models that allowed us to explore different biological mechanisms to describe the infection, the immune response to it, and the relationship between infectious virus and total virus. Our model has a different structure than these other models and led to conclusions about the importance of both the innate and adaptive immune responses in all participants and time-dependent changes in viral infectivity during the course of infection.

One of the limitations of our study is that the participants were a highly selected set of young, healthy individuals between the ages of 18 to 29 y, who were given a specific dose of the virus and kept in a designated controlled environment. Clearly, these are not representative of the whole population, nor of the population with a higher chance of severe disease. Another limitation is that the variant of SARS-CoV-2 used is now of mostly historical interest, and most people are now vaccinated and may have access to antiviral therapies such as Paxlovid. However, the goal of the human challenge study was to elucidate information on the natural history of untreated infection in unvaccinated individuals. Nowadays a large fraction of the population has been vaccinated or infected (at least once) before, and most infections occur in the context of leaky immunity (i.e., immunity that is not sufficient to prevent infection), and dynamics may be somewhat different. Still, it is very likely that the different mechanisms that we explored, initial delay, refractory cells, neutralizing antibodies, a time-dependent infected cell death rate are also valid for other variants, although the rate parameters could be different. Also, our modeling approach can be applied to compare the dynamics of infection in the presence or absence of vaccination or to predict the effects of therapy ([37](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r37), [41](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r41), [48](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r48)).

There are also some limitations from the modeling perspective. For example, the exact initial conditions (e.g., how many virions start the exponential growth of infection, or how many target cells each person harbors) are unknown. To deal with the limited information on the initial number of virions, we instead assumed that the exponential phase of viral growth was initiated by one infected cell in the eclipse phase. Previously, we showed that our results were not sensitive to the exact number of initially infected cells if the number was small ([10](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r10)). We have also previously shown that in acute infection models the initial number of target cells, *T*<sub>0</sub>, and the rate of viral production from infected cells, π, trade-off against one another so that only their product is identifiable ([76](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r76)–[78](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r78)). Moreover, we have no spatial information on viral spread and did not include this, assuming that the airway that is lined with fluid is a sufficiently well-mixed system for our modeling purposes. That the model provides such a good description of the data, partially supports this assumption. We also had to make specific choices, such as the power-law relation between total virus and infectious viruses, or the saturating Hill function for the term of describing the rate cells return from the refractory state. When developing a mathematical model to interpret experiments assumptions must be made. We tested several of our modeling assumptions with alternatives ([*SI Appendix*](https://www.pnas.org/lookup/doi/10.1073/pnas.2406303121#supplementary-materials)), and in addition, we started from a well-tested framework for viral infections (including the dynamics of infected cells, virus, and refractory cells), which has been shown multiple times in the literature to describe acute viral respiratory infections well, and which is grounded in biological knowledge of the system. Nonetheless, we have no direct experimental evidence that IFN acted to make some target cells refractory to infection, although both type I and III IFNs were detected in nasal lining fluid and plasma ([32](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r32)), and strong IFN responses were detected in individuals in our study ([54](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r54)). Further, our choice of preferring a humoral response over a cell-mediated response was based solely on model selection theory in which the model with the lowest BICc value is preferred. However, both types of responses play a role and may help prevent the virus from escaping the overall immune response.

In summary, we quantified the in vivo dynamics of SARS-CoV-2 infection from onset to virus clearance, shedding light on the early dynamics of the virus and the potential role of innate and adaptive immune responses in promoting viral decline during infection. Understanding these dynamics has implications both for our knowledge about acute infections and for developing more sophisticated models of infection transmission, including the impact of pharmaceuticals ([48](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r48)) and nonpharmaceutical interventions.

## Data, Materials, and Software Availability

Previously published data were used for this work ([8](https://www.pnas.org/doi/full/10.1073/pnas.2406303121#r8)).

## Acknowledgments

We thank Benny Chain for helpful discussions about the human challenge study and his comments on an earlier version of this paper. This work was performed under the auspices of the US Dept. of Energy under contract 9233218CNA000001 and supported by NIH grant U54-HL143541 and Los Alamos National Laboratory - Laboratory Directed Research and Development grants 20200743ER, 20200695ER, and 20210730ER. It was also performed in part at the Aspen Center for Physics, which is supported by NSF grant PHY-2210452.

### Author contributions

S.A.I., R.M.R., R.K., and A.S.P. designed research; S.A.I., R.M.R., C.Z., T.P., R.K., and A.S.P. performed research; S.A.I., R.M.R., and A.S.P. analyzed data; A.S.P. obtained funding for research; and S.A.I., R.M.R., C.Z., T.P., R.K., and A.S.P. wrote the paper.

### Competing interests

The authors declare no competing interest.

## Supporting Information

Appendix 01 (PDF)

[pnas.2406303121.sapp.pdf, PDF (5.24 MB)](https://www.pnas.org/doi/suppl/10.1073/pnas.2406303121/suppl_file/pnas.2406303121.sapp.pdf)

#### Classifications

1. [Biological Sciences](https://www.pnas.org/topic/bio-sci)
2. [Medical Sciences](https://www.pnas.org/topic/med-sci)
3. [Physical Sciences](https://www.pnas.org/topic/phys-sci)
4. [Physics](https://www.pnas.org/topic/phys)

#### Notes

This article is a PNAS Direct Submission.

**Sarafa A. Iyaniwura** [https://orcid.org/0000-0002-8854-2335](https://orcid.org/0000-0002-8854-2335)

Theoretical Division, Theoretical Biology and Biophysics, Los Alamos National Laboratory, Los Alamos, NM 87545

**Sarafa A. Iyaniwura**

Present address: Biostatistics, Bioinformatics, and Epidemiology Program, Vaccine and Infectious Disease Division, Fred Hutchinson Cancer Center, Seattle, WA 98109.

**Ruy M. Ribeiro** [https://orcid.org/0000-0002-3988-8241](https://orcid.org/0000-0002-3988-8241)

Theoretical Division, Theoretical Biology and Biophysics, Los Alamos National Laboratory, Los Alamos, NM 87545

**Carolin Zitzmann** [https://orcid.org/0000-0001-5188-0042](https://orcid.org/0000-0001-5188-0042)

Theoretical Division, Theoretical Biology and Biophysics, Los Alamos National Laboratory, Los Alamos, NM 87545

**Tin Phan** [https://orcid.org/0000-0001-9998-8263](https://orcid.org/0000-0001-9998-8263)

Theoretical Division, Theoretical Biology and Biophysics, Los Alamos National Laboratory, Los Alamos, NM 87545

**Ruian Ke** [https://orcid.org/0000-0001-5307-8934](https://orcid.org/0000-0001-5307-8934)

Theoretical Division, Theoretical Biology and Biophysics, Los Alamos National Laboratory, Los Alamos, NM 87545

**Alan S. Perelson** [https://orcid.org/0000-0002-2455-0002](https://orcid.org/0000-0002-2455-0002)

Theoretical Division, Theoretical Biology and Biophysics, Los Alamos National Laboratory, Los Alamos, NM 87545

#### Notes

2

**Alan S. Perelson** To whom correspondence may be addressed. Email: [asp@lanl.gov](mailto:asp@lanl.gov).

## References (78 total, showing 78)

1. World Health Organization (WHO), Number of COVID-19 deaths reported to WHO. *WHO* (2024). [https://data.who.int/dashboards/covid19/cases?n=c](https://data.who.int/dashboards/covid19/cases?n=c). Accessed 14 March 2024.

2. Y.-C. Li, W.-Z. Bai, T. Hashikawa, The neuroinvasive potential of SARS-CoV2 may play a role in the respiratory failure of COVID-19 patients. *J. Med. Virol.* **92**, 552–555 (2020). [DOI](https://doi.org/10.1002/jmv.25728)

3. P. Baccam, C. Beauchemin, C. A. Macken, F. G. Hayden, A. S. Perelson, Kinetics of influenza A virus infection in humans. *J. Virol.* **80**, 7590–7599 (2006). [DOI](https://doi.org/10.1128/jvi.01623-05)

4. N. J. Matheson, P. J. Lehner, How does SARS-CoV-2 cause COVID-19? *Science* **369**, 510–511 (2020). [DOI](https://doi.org/10.1126/science.abc6156)

5. R. Wölfel et al., Virological assessment of hospitalized patients with COVID-2019. *Nature* **581**, 465–469 (2020). [DOI](https://doi.org/10.1038/s41586-020-2196-x)

6. World Health Organization (WHO), Timeline: WHO’s COVID-19 response. *WHO* (2023). [https://www.who.int/emergencies/diseases/novel-coronavirus-2019/interactive-timeline](https://www.who.int/emergencies/diseases/novel-coronavirus-2019/interactive-timeline). Accessed 14 March 2024.

7. S. Hakki et al., Onset and window of SARS-CoV-2 infectiousness and temporal correlation with symptom onset: A prospective, longitudinal, community cohort study. *Lancet Respir. Med.* **10**, 1061–1073 (2022). [DOI](https://doi.org/10.1016/s2213-2600(22)00226-0)

8. B. Killingley et al., Safety, tolerability and viral kinetics during SARS-CoV-2 human challenge in young adults. *Nat. Med.* **28**, 1031–1041 (2022). [DOI](https://doi.org/10.1038/s41591-022-01780-9)

9. S. M. Kissler et al., Viral dynamics of acute SARS-CoV-2 infection and applications to diagnostic and public health strategies. *PLoS Biol.* **19**, e3001333 (2021). [DOI](https://doi.org/10.1371/journal.pbio.3001333)

10. R. Ke, C. Zitzmann, D. D. Ho, R. M. Ribeiro, A. S. Perelson, In vivo kinetics of SARS-CoV-2 infection and its relationship with a person’s infectiousness. *Proc. Nat. Acad. Sci. U.S.A.* **118**, e2111477118 (2021). [DOI](https://doi.org/10.1073/pnas.2111477118)

11. R. Ke et al., Daily longitudinal sampling of SARS-CoV-2 infection reveals substantial heterogeneity in infectiousness. *Nat. Microbiol.* **7**, 640–652 (2022). [DOI](https://doi.org/10.1038/s41564-022-01105-z)

12. N. Heitzman-Breen, S. M. Ciupe, Modeling within-host and aerosol dynamics of SARS-CoV-2: The relationship with infectiousness. *PLoS Comput. Biol.* **18**, e1009997 (2022). [DOI](https://doi.org/10.1371/journal.pcbi.1009997)

13. A. Marc et al., Quantifying the relationship between SARS-CoV-2 viral load and infectiousness. *Elife* **10**, e69302 (2021). [DOI](https://doi.org/10.7554/elife.69302)

14. J. Carruthers, J. Xu, T. Finnie, I. Hall, A within-host model of SARS-CoV-2 infection. medRxiv \[Preprint\] (2022). [https://doi.org/10.1101/2022.04.22.22274137v1](https://doi.org/10.1101/2022.04.22.22274137v1) (Accessed 18 January 2024).

15. J. D. Challenger et al., Modelling upper respiratory viral load dynamics of SARS-CoV-2. *BMC Med.* **20**, 25 (2022). [DOI](https://doi.org/10.1186/s12916-021-02220-0)

16. B. Chatterjee, H. S. Sandhu, N. M. Dixit, Modeling recapitulates the heterogeneous outcomes of SARS-CoV-2 infection and quantifies the differences in the innate immune and CD8 T-cell responses between patients experiencing mild and severe symptoms. *PLoS Pathog.* **18**, e1010630 (2022). [DOI](https://doi.org/10.1371/journal.ppat.1010630)

17. A. Goyal, E. F. Cardozo-Ojeda, J. T. Schiffer, Potency and timing of antiviral therapy as determinants of duration of SARS-CoV-2 shedding and intensity of inflammatory response. *Sci. Adv.* **6**, eabc7112 (2020). [DOI](https://doi.org/10.1126/sciadv.abc7112)

18. A. Goyal, D. B. Reeves, E. F. Cardozo-Ojeda, J. T. Schiffer, B. T. Mayer, Viral load and contact heterogeneity predict SARS-CoV-2 transmission and super-spreading events. *Elife* **10**, e63537 (2021). [DOI](https://doi.org/10.7554/elife.63537)

19. A. Goyal, E. R. Duke, E. F. Cardozo-Ojeda, J. T. Schiffer, Modeling explains prolonged SARS-CoV-2 nasal shedding relative to lung shedding in remdesivir-treated rhesus macaques. *iScience* **25**, 104448 (2022). [DOI](https://doi.org/10.1016/j.isci.2022.104448)

20. N. Néant et al., Modeling SARS-CoV-2 viral kinetics and association with mortality in hospitalized patients from the French COVID cohort. *Proc. Natl. Acad. Sci. U.S.A.* **118**, e2017962118 (2021). [DOI](https://doi.org/10.1073/pnas.2017962118)

21. A. S. Perelson, R. Ke, Mechanistic modeling of SARS-CoV-2 and other infectious diseases and the effects of therapeutics. *Clin. Pharmacol. Ther.* **109**, 829–840 (2021). [DOI](https://doi.org/10.1002/cpt.2160)

22. S. Wang et al., Modeling the viral dynamics of SARS-CoV-2 infection. *Math. Biosci.* **328**, 108438 (2020). [DOI](https://doi.org/10.1016/j.mbs.2020.108438)

23. P. Czuppon et al., Success of prophylactic antiviral therapy for SARS-CoV-2: Predicted critical efficacies and impact of different drug-specific mechanisms of action. *PLoS Comput. Biol.* **17**, e1008752 (2021). [DOI](https://doi.org/10.1371/journal.pcbi.1008752)

24. M. Alexandre et al., Modelling the response to vaccine in non-human primates to define SARS-CoV-2 mechanistic correlates of protection. *Elife* **11**, e75427 (2022). [DOI](https://doi.org/10.7554/elife.75427)

25. A. Gonçalves et al., SARS-CoV-2 viral dynamics in non-human primates. *PLoS Comput. Biol.* **17**, e1008785 (2021). [DOI](https://doi.org/10.1371/journal.pcbi.1008785)

26. G. Lingas et al., Effect of remdesivir on viral dynamics in COVID-19 hospitalized patients: A modelling analysis of the randomized, controlled, open-label DisCoVeRy trial. *J. Antimicrob Chemother.* **77**, 1404–1412 (2022). [DOI](https://doi.org/10.1093/jac/dkac048)

27. G. Lingas et al., Modelling the association between neutralizing antibody levels and SARS-CoV-2 viral dynamics: Implications to define correlates of protection against infection. medRxiv \[Preprint\] (2023). [https://doi.org/10.1101/2023.03.05.23286816](https://doi.org/10.1101/2023.03.05.23286816).

28. A. Marc et al., Impact of variants of concern on SARS-CoV-2 viral dynamics in non-human primates. *PLoS Comput. Biol.* **19**, e1010721 (2023). [DOI](https://doi.org/10.1371/journal.pcbi.1010721)

29. N. K. Vaidya, A. Bloomquist, A. S. Perelson, Modeling within-host dynamics of SARS-CoV-2 infection: A case study in ferrets. *Viruses* **13**, 1635 (2021). [DOI](https://doi.org/10.3390/v13081635)

30. S. Iwanami et al., Detection of significant antiviral drug effects on COVID-19 with reasonable sample sizes in randomized controlled trials: A modeling study. *PLoS Med.* **18**, e1003660 (2021). [DOI](https://doi.org/10.1371/journal.pmed.1003660)

31. A. Rohatgi, WebPlotDigitizer–Copyright 2010–2022 Ankit Rohatgi. Automeris.io (2022). [https://apps.automeris.io/wpd/](https://apps.automeris.io/wpd/). Accessed 24 February 2023.

32. H. R. Wagstaffe et al., Mucosal and systemic immune correlates of viral control after SARS-CoV-2 infection challenge in seronegative adults. *Sci. Immunol.* **9**, eadj9285 (2024). [DOI](https://doi.org/10.1126/sciimmunol.adj9285)

33. K. Best, A. S. Perelson, Mathematical modeling of within-host Zika virus dynamics. *Immunol. Rev.* **285**, 81–96 (2018). [DOI](https://doi.org/10.1111/imr.12687)

34. A. U. Neumann et al., Hepatitis C viral dynamics in vivo and the antiviral efficacy of interferon-alpha therapy. *Science* **282**, 103–107 (1998). [DOI](https://doi.org/10.1126/science.282.5386.103)

35. A. S. Perelson, Modelling viral and immune system dynamics. *Nat. Rev. Immunol.* **2**, 28–36 (2002). [DOI](https://doi.org/10.1038/nri700)

36. R. J. De Boer, A. S. Perelson, Target cell limited and immune control models of HIV infection: A comparison. *J. Theor. Biol.* **190**, 201–214 (1998). [DOI](https://doi.org/10.1006/jtbi.1997.0548)

37. A. Gonçalves et al., Timing of antiviral treatment initiation is critical to reduce SARS-CoV-2 viral load. *CPT Pharmacometrics Syst. Pharmacol.* **9**, 509–514 (2020). [DOI](https://doi.org/10.1002/psp4.12543)

38. A. García-Sastre, C. A. Biron, Type 1 interferons and the virus-host relationship: A lesson in détente. *Science* **312**, 879–882 (2006). [DOI](https://doi.org/10.1126/science.1125676)

39. M. Sa Ribero, N. Jouvenet, M. Dreux, S. Nisole, Interplay between SARS-CoV-2 and the type I interferon response. *PLoS Pathog.* **16**, e1008737 (2020). [DOI](https://doi.org/10.1371/journal.ppat.1008737)

40. C. E. Samuel, Antiviral actions of interferons. *Clin. Microbiol. Rev.* **14**, 778–809 (2001).

41. T. Phan et al., Modeling the emergence of viral resistance for SARS-CoV-2 during treatment with an anti-spike monoclonal antibody. *PLoS Pathog.* **20**, e1011680 (2024). [DOI](https://doi.org/10.1371/journal.ppat.1011680)

42. C. E. Samuel, G. S. Knutson, Mechanism of interferon action. Kinetics of decay of the antiviral state and protein phosphorylation in mouse fibroblasts treated with natural and cloned interferons. *J. Biol. Chem.* **257**, 11796–11801 (1982). [DOI](https://doi.org/10.1016/s0021-9258(18)33834-1)

43. P. R. Somvanshi, K. V. Venkatesh, “Hill equation” in *Encyclopedia of Systems Biology*, W. Dubitzky, O. Wolkenhauer, K.-H. Cho, H. Yokota, Eds. (Springer, 2013), pp. 892–895. [DOI](https://doi.org/10.1007/978-1-4419-9863-7_946)

44. S. A. S. Lixoft, Monolix|Lixoft. Lixoft (2015). [https://lixoft.com/products/monolix/](https://lixoft.com/products/monolix/). Accessed 20 January 2023.

45. K. P. Burnham, D. R. Anderson, “Practical use of the Information-theoretic approach” in *Model Selection and Inference: A Practical Information-Theoretic Approach*, K. P. Burnham, D. R. Anderson, Eds. (Springer, 1998), pp. 75–117. [DOI](https://doi.org/10.1007/978-1-4757-2917-7_3)

46. Y. J. Hou et al., SARS-CoV-2 reverse genetics reveals a variable infection gradient in the respiratory tract. *Cell* **182**, 429–446.e14 (2020). [DOI](https://doi.org/10.1016/j.cell.2020.05.042)

47. N. S. Ogando et al., SARS-coronavirus-2 replication in Vero E6 cells: Replication kinetics, rapid adaptation and cytopathology. *J. Gen. Virol.* **101**, 925–940 (2020). [DOI](https://doi.org/10.1099/jgv.0.001453)

48. A. S. Perelson, R. M. Ribeiro, T. Phan, An explanation for SARS-CoV-2 rebound after Paxlovid treatment. medRxiv \[Preprint\] (2023). [https://www.medrxiv.org/content/](https://www.medrxiv.org/content/) (Accessed 15 February 2024).

49. E. A. Voigt, A. Swick, J. Yin, Rapid induction and persistence of paracrine-induced cellular antiviral states arrest viral infection spread in A549 cells. *Virology* **496**, 59–66 (2016). [DOI](https://doi.org/10.1016/j.virol.2016.05.019)

50. N. Ulker, X. Zhang, C. E. Samuel, Mechanism of interferon action. I. Characterization of a 54-kDa protein induced by gamma interferon with properties similar to a cytoskeletal component. *J. Biol. Chem.* **262**, 16798–16803 (1987). [DOI](https://doi.org/10.1016/s0021-9258(18)45454-3)

51. J. A. Hay et al., Quantifying the impact of immune history and variant on SARS-CoV-2 viral kinetics and infection rebound: A retrospective cohort study. *Elife* **11**, e81849 (2022). [DOI](https://doi.org/10.7554/elife.81849)

52. C. Zitzmann, R. Ke, R. M. Ribeiro, A. S. Perelson, How robust are estimates of key parameters in standard viral dynamic models? *PLoS Comput. Biol.* **20**, e1011437 (2024). [DOI](https://doi.org/10.1371/journal.pcbi.1011437)

53. R. A. Saenz et al., Dynamics of influenza virus infection and pathology. *J. Virol.* **84**, 3974–3983 (2010). [DOI](https://doi.org/10.1128/jvi.02078-09)

54. R. G. H. Lindeboom et al., Human SARS-CoV-2 challenge uncovers local and systemic response dynamics. *Nature* **631**, 189–198 (2024). [DOI](https://doi.org/10.1038/s41586-024-07575-x)

55. J. E. Pearson, P. Krapivsky, A. S. Perelson, Stochastic theory of early viral infection: Continuous versus burst production of virions. *PLoS Comput. Biol.* **7**, e1001058 (2011). [DOI](https://doi.org/10.1371/journal.pcbi.1001058)

56. S. Q. Du, W. Yuan, Mathematical modeling of interaction between innate and adaptive immune responses in COVID-19 and implications for viral pathogenesis. *J. Med. Virol.* **92**, 1615–1628 (2020). [DOI](https://doi.org/10.1002/jmv.25866)

57. B. Borremans et al., Quantifying antibody kinetics and RNA detection during early-phase SARS-CoV-2 infection by time since symptom onset. *Elife* **9**, 1–27 (2020). [DOI](https://doi.org/10.7554/elife.60122)

58. A. Sette, S. Crotty, Adaptive immunity to SARS-CoV-2 and COVID-19. *Cell* **184**, 861–880 (2021). [DOI](https://doi.org/10.1016/j.cell.2021.01.007)

59. S. Panda, J. L. Ding, Natural antibodies bridge innate and adaptive immunity. *J. Immunol.* **194**, 13–20 (2015). [DOI](https://doi.org/10.4049/jimmunol.1400844)

60. R. Sanjuán, Collective infectious units in viruses. *Trends Microbiol.* **25**, 402–412 (2017). [DOI](https://doi.org/10.1016/j.tim.2017.02.003)

61. J. M. Cuevas, M. Durán-Moreno, R. Sanjuán, Multi-virion infectious units arise from free viral particles in an enveloped virus. *Nat. Microbiol.* **2**, 1–7 (2017). [DOI](https://doi.org/10.1038/nmicrobiol.2017.78)

62. I. A. Hatton, O. Mazzarisi, A. Altieri, M. Smerlak, Diversity begets stability: Sublinear growth and competitive coexistence across ecosystems. *Science* **383**, eadg8488 (2024). [DOI](https://doi.org/10.1126/science.adg8488)

63. N. R. Cheemarla et al., Dynamic innate immune response determines susceptibility to SARS-CoV-2 infection and early replication kinetics. *J. Exp. Med.* **218**, e20210583 (2021).

64. M. Gunawardana et al., Early SARS-CoV-2 dynamics and immune responses in unvaccinated participants of an intensely sampled longitudinal surveillance study. *Commun. Med. (Lond.)* **2**, 129 (2022). [DOI](https://doi.org/10.1038/s43856-022-00195-4)

65. B. Israelow et al., Adaptive immune determinants of viral clearance and protection in mouse models of SARS-CoV-2. *Sci. Immunol.* **6**, eabl4509 (2021). [DOI](https://doi.org/10.1126/sciimmunol.abl4509)

66. P. Moss, The T cell immune response against SARS-CoV-2. *Nat. Immunol.* **23**, 186–193 (2022). [DOI](https://doi.org/10.1038/s41590-021-01122-w)

67. M. C. Choudhary et al., Emergence of SARS-CoV-2 escape mutations during Bamlanivimab therapy in a phase II randomized clinical trial. *Nat. Microbiol.* **7**, 1906–1917 (2022). [DOI](https://doi.org/10.1038/s41564-022-01254-1)

68. R. Deo et al., Symptom and viral rebound in untreated SARS-CoV-2 infection. *Ann. Intern. Med.* **176**, 348–354 (2023). [DOI](https://doi.org/10.7326/m22-2381)

69. B. Jensen et al., Emergence of the E484K mutation in SARS-COV-2-infected immunocompromised patients treated with bamlanivimab in Germany. *The Lancet Regional Health. Europe* **8**, 100164 (2021). [DOI](https://doi.org/10.1016/j.lanepe.2021.100164)

70. N. Peiffer-Smadja et al., Emergence of E484K mutation following bamlanivimab monotherapy among high-risk patients infected with the alpha variant of SARS-CoV-2. *Viruses* **13**, 1642 (2021). [DOI](https://doi.org/10.3390/v13081642)

71. G. E. Edelstein et al., SARS-CoV-2 virologic rebound with nirmatrelvir-ritonavir therapy. *Ann. Intern. Med.* **176**, 1577–1585 (2023). [DOI](https://doi.org/10.7326/m23-1756)

72. A. S. Anderson, P. Caubel, J. M. Rusnak; EPIC-HR Trial Investigators, Nirmatrelvir-ritonavir and viral load rebound in Covid-19. *N. Engl. J. Med.* **387**, 1047–1049 (2022). [DOI](https://doi.org/10.1056/nejmc2205944)

73. N. Petrosillo, SARS-CoV-2 rebound with and without antivirals. *Lancet Infect. Dis.* **23**, 637–639 (2023). [DOI](https://doi.org/10.1016/s1473-3099(23)00063-4)

74. J. Xu, J. Carruthers, T. Finnie, I. Hall, Simplified within-host and dose-response models of SARS-CoV-2. *J. Theor. Biol.* **565**, 111447 (2023). [DOI](https://doi.org/10.1016/j.jtbi.2023.111447)

75. D. Grebennikov et al., Predicting the kinetic coordination of immune response dynamics in SARS-CoV-2 infection: Implications for disease pathogenesis. *Mathematics* **10**, 3154 (2022). [DOI](https://doi.org/10.3390/math10173154)

76. M. A. Stafford et al., Modeling plasma virus concentration during primary HIV infection. *J. Theor. Biol.* **203**, 285–301 (2000). [DOI](https://doi.org/10.1006/jtbi.2000.1076)

77. S. M. Ciupe, N. Tuncer, Identifiability of parameters in mathematical models of SARS-CoV-2 infections in humans. *Sci. Rep.* **12**, 1–14 (2022). [DOI](https://doi.org/10.1038/s41598-022-18683-x)

78. H. Miao, X. Xia, A. S. Perelson, H. Wu, On identifiability of nonlinear ODE models and applications in viral dynamics. *SIAM Rev. Soc. Ind. Appl. Math.* **53**, 3–39 (2011), [https://doi.org/10.1137/090757009](https://doi.org/10.1137/090757009).
