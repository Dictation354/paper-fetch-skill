---
title: "Creation and application of virtual patient cohorts of heart models"
authors: "Niederer, S. A., Aboelkassem, Y., Cantwell, C. D., Corrado, C., Coveney, S., Cherry, E. M., Delhaas, T., Fenton, F. H., Panfilov, A. V., Pathmanathan, P., Plank, G., Riabiz, M., Roney, C. H., dos Santos, R. W., Wang, L."
journal: "Philosophical Transactions of the Royal Society A: Mathematical, Physical and Engineering Sciences"
doi: "10.1098/rsta.2019.0558"
publication_dates: [{"kind": "unspecified", "value": "2020/06/12", "source": "citation_publication_date"}, {"kind": "unspecified", "value": "2020-05-25", "source": "publish_date"}]
source: "royalsocietypublishing_html"
acquisition:
  provider: "royalsocietypublishing"
  route: "browser_html"
  representation: "html"
  transport: "browser"
  fallback_used: false
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 18724
---

# Creation and application of virtual patient cohorts of heart models

S. A. Niederer

<sup>1</sup> King’s College London, London, UK

[steven.niederer@kcl.ac.uk](mailto:steven.niederer@kcl.ac.uk)

[0000-0002-4612-6982](https://orcid.org/0000-0002-4612-6982)

Y. Aboelkassem

<sup>2</sup> University of California San Diego, La Jolla, CA, USA

C. D. Cantwell

<sup>3</sup> Imperial College London, London, UK

C. Corrado

<sup>1</sup> King’s College London, London, UK

[0000-0002-8914-8735](https://orcid.org/0000-0002-8914-8735)

S. Coveney

<sup>4</sup> University of Sheffield, Sheffield, UK

E. M. Cherry

<sup>5</sup> Georgia Institute of Technology, Atlanta, GA, USA

[0000-0001-5194-9572](https://orcid.org/0000-0001-5194-9572)

T. Delhaas

<sup>6</sup> Maastricht University, Maastricht, the Netherlands

F. H. Fenton

<sup>5</sup> Georgia Institute of Technology, Atlanta, GA, USA

A. V. Panfilov

<sup>7</sup> Ghent University, Gent, Belgium

<sup>12</sup> Laboratory of Computational Biology and Medicine, Ural Federal University, Ekaterinburg, Russia

P. Pathmanathan

<sup>8</sup> Center for Devices and Radiological Health, U.S. Food and Administration, Rockville, MD, USA

G. Plank

<sup>9</sup> Medical University of Graz, Graz, Austria

[0000-0002-7380-6908](https://orcid.org/0000-0002-7380-6908)

M. Riabiz

<sup>1</sup> King’s College London, London, UK

C. H. Roney

<sup>1</sup> King’s College London, London, UK

R. W. dos Santos

<sup>10</sup> Universidade Federal de Juiz de Fora, Juiz de Fora, Brazil

L. Wang

<sup>11</sup> Rochester Institute of Technology, La JollaRochester, NY, USA

One contribution of 16 to a theme issue ‘[Uncertainty quantification in cardiac and cardiovascular modelling and simulation](http://dx.doi.org/10.1098/rsta/378/2173)’.

## Abstract

Patient-specific cardiac models are now being used to guide therapies. The increased use of patient-specific cardiac simulations in clinical care will give rise to the development of virtual cohorts of cardiac models. These cohorts will allow cardiac simulations to capture and quantify inter-patient variability. However, the development of virtual cohorts of cardiac models will require the transformation of cardiac modelling from small numbers of bespoke models to robust and rapid workflows that can create large numbers of models. In this review, we describe the state of the art in virtual cohorts of cardiac models, the process of creating virtual cohorts of cardiac models, and how to generate the individual cohort member models, followed by a discussion of the potential and future applications of virtual cohorts of cardiac models.

This article is part of the theme issue ‘Uncertainty quantification in cardiac and cardiovascular modelling and simulation’.

**Subjects:** [biomedical engineering](https://royalsocietypublishing.org/rsta/search-results?f_Subjects=biomedical+engineering), [computational biology](https://royalsocietypublishing.org/rsta/search-results?f_Subjects=computational+biology), [computer modelling and simulation](https://royalsocietypublishing.org/rsta/search-results?f_Subjects=computer+modelling+and+simulation), [computer science](https://royalsocietypublishing.org/rsta/search-results?f_Subjects=computer+science), [engineering and technology](https://royalsocietypublishing.org/rsta/search-results?f_Subjects=engineering+and+technology)

## 1 Introduction

Hindsight is a wonderful thing. If we know what will happen, it is easy to make the right decision. Biophysical patient-specific models strive to encode known physics and physiology within mathematical equations and to tune these models to represent individual patients. The aim is to use these *digital twins* to predict disease progression, better estimate risk and predict treatment response so that the outcome might be known before a decision is made. With sufficiently accurate predictions, the choice of the best treatment for a patient shifts from being based on the current or past condition of the patient to the future one. While conceptually simple, the practical reality of determining the equations, tuning the parameters to patient data and generating reliable predictions remains a significant engineering and mathematical challenge.

Overcoming such engineering and mathematical challenges has huge potential. Once a patient-specific model is created, it can then be re-used to design new treatments, evaluate inclusion criteria, simulate imaging or diagnostic signals, or test mechanistic hypotheses. In contrast to recent advances in statistical regression models—which are limited to cases where large datasets are already available—biophysical models are based on physical laws and known physiological systems and so have greater versatility in their predictions, mechanistic explanatory power and susceptibility to analysis.

There has been significant investment in the development of biophysical models. Cardiac modelling, in particular, has made major recent advances in moving patient-specific modelling into the clinic \[[1](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c1)\]. The move to human-scale simulations has driven the development of efficient and scalable code that is required for the simulation of large human hearts \[2–4\]. The ability to simulate human hearts increased the ability to tune models to clinical datasets, motivating the use of image- and signal-processing techniques to convert medical images into data that could be used to constrain the models. This work has culminated in the recent use of models to guide therapies in prospective studies of ventricular tachycardia ablation \[[5](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c5)\], atrial fibrillation ablation \[[6](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c6)\] and cardiac resynchronization therapy lead positioning \[[7](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c7)\].

This shift from developing research or proof-of-concept models to using models in clinical workflows requires a step change in speed and robustness in model creation \[[8](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c8)\]. A patient-specific model needs to be created from standard clinical data robustly and reliably, assessed and interrogated, all within a short time frame, often less than 24 h. As the cost, in time, of model creation decreases significantly, this enables the development of large virtual cohorts of models. These virtual cohorts will allow inter-patient variability to be captured in cardiac model simulations. These virtual cohorts will allow virtual trials (VTs), which will impact clinical care through therapy design and development, including patient selection and therapy guidance.

The development of virtual patient cohorts poses new opportunities for cardiac modelling. How best to move from a cottage industry, where each model is handcrafted, to an industrialized process where models are produced en masse with limited to no human intervention, is a challenge. This white paper discusses the current state of patient-specific cardiac models; the process of developing virtual patient cohorts; how we validate these models; how we quantify uncertainty at the level of the individual model and at the level of the virtual cohort; and finally potential and future applications of virtual cohorts.

## 2 Examples of virtual cohorts of cardiac models

[Table 1](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#RSTA20190558TB1) provides an overview of representative studies which used virtual cohorts of cardiac models. To date, these studies have included a relatively small number of individuals, between 5 and 100 virtual patients. In contrast, algorithmic studies may be applied to much larger clinical datasets; for example, Pennells *et al.* computed cardiovascular disease risk algorithms using data from 360 737 participants by pooling data across 86 prospective studies \[[25](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c25)\]. Constructing virtual patient computational modelling cohorts on such a scale is not currently possible because of the challenges associated with data availability, as well as the time and specialist methodology required to construct these detailed biophysical models.

**Table 1**

Patient-specific modelling studies: number of models and study goals.

<table>
<thead>
<tr><th id="pf-38881aacf92298d2-1" scope="col">reference</th><th id="pf-38881aacf92298d2-2" scope="col">number of patients</th><th id="pf-38881aacf92298d2-3" scope="col">goal of the study</th><th id="pf-38881aacf92298d2-4" scope="col">type of model</th><th id="pf-38881aacf92298d2-5" scope="col">strategy</th></tr>
</thead>
<tbody>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c9">9</a>]</td><td headers="pf-38881aacf92298d2-2">35 samples from ex vivo RAA</td><td headers="pf-38881aacf92298d2-3">atrial model calibration</td><td headers="pf-38881aacf92298d2-4">0D</td><td headers="pf-38881aacf92298d2-5">RVAC</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c10">10</a>]</td><td headers="pf-38881aacf92298d2-2">4 CRT upgrade; 14 de novo implantation</td><td headers="pf-38881aacf92298d2-3">predicting activation with CRT devices</td><td headers="pf-38881aacf92298d2-4">BV</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c11">11</a>]</td><td headers="pf-38881aacf92298d2-2">24 ICM</td><td headers="pf-38881aacf92298d2-3">mechanisms for arrhythmia risk with CRT</td><td headers="pf-38881aacf92298d2-4">LV</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c12">12</a>]</td><td headers="pf-38881aacf92298d2-2">46 HF</td><td headers="pf-38881aacf92298d2-3">building personalized models</td><td headers="pf-38881aacf92298d2-4">BV + T</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c13">13</a>]</td><td headers="pf-38881aacf92298d2-2">7 clinical cases with ICD</td><td headers="pf-38881aacf92298d2-3">building personalized models</td><td headers="pf-38881aacf92298d2-4">LV</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c14">14</a>]</td><td headers="pf-38881aacf92298d2-2">7 PAF cases</td><td headers="pf-38881aacf92298d2-3">building personalized models</td><td headers="pf-38881aacf92298d2-4">LA</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c15">15</a>]</td><td headers="pf-38881aacf92298d2-2">5 CT cases with torso</td><td headers="pf-38881aacf92298d2-3">calculating a shock efficiency metric</td><td headers="pf-38881aacf92298d2-4">BV + T</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c5">5</a>]</td><td headers="pf-38881aacf92298d2-2">RS: 5 swine; 21 humans (5 with ICD)<br>PS: 5 humans</td><td headers="pf-38881aacf92298d2-3">guiding the ablation of infarct-related ventricular tachycardia</td><td headers="pf-38881aacf92298d2-4">BV</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c16">16</a>]</td><td headers="pf-38881aacf92298d2-2">4 PAF; 16 PsAF</td><td headers="pf-38881aacf92298d2-3">simulating different ablation strategies</td><td headers="pf-38881aacf92298d2-4">LA</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c17">17</a>]</td><td headers="pf-38881aacf92298d2-2">12 PsAF</td><td headers="pf-38881aacf92298d2-3">simulating ablation of inter-atrial connections</td><td headers="pf-38881aacf92298d2-4">LA</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c18">18</a>]</td><td headers="pf-38881aacf92298d2-2">7 PAF, 5 PsAF</td><td headers="pf-38881aacf92298d2-3">simulating AF pre- and post ablation</td><td headers="pf-38881aacf92298d2-4">LA</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c19">19</a>]</td><td headers="pf-38881aacf92298d2-2">108 PsAF</td><td headers="pf-38881aacf92298d2-3">simulating empirical versus computer-guided ablation</td><td headers="pf-38881aacf92298d2-4">LA</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c6">6</a>]</td><td headers="pf-38881aacf92298d2-2">4 PAF; 6 PsAF</td><td headers="pf-38881aacf92298d2-3">computationally guided personalized ablation</td><td headers="pf-38881aacf92298d2-4">BA</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c20">20</a>]</td><td headers="pf-38881aacf92298d2-2">118 PsAF</td><td headers="pf-38881aacf92298d2-3">computationally guided personalized ablation</td><td headers="pf-38881aacf92298d2-4">LA</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c21">21</a>]</td><td headers="pf-38881aacf92298d2-2">5 AF patients</td><td headers="pf-38881aacf92298d2-3">stroke risk assessment in AF (CFD)</td><td headers="pf-38881aacf92298d2-4">LA</td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c22">22</a>]</td><td headers="pf-38881aacf92298d2-2">$70\ {}\text{(training)} + 60\ {}\text{(test)} + 3\ {}(12\ {}k\ {}\text{samples})$</td><td headers="pf-38881aacf92298d2-3">shape uncertainty</td><td headers="pf-38881aacf92298d2-4">LA</td><td headers="pf-38881aacf92298d2-5">SID</td></tr>
<tr><td headers="pf-38881aacf92298d2-1">[<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c23">23</a>,<a href="https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c24">24</a>]</td><td headers="pf-38881aacf92298d2-2">5 PsAF</td><td headers="pf-38881aacf92298d2-3">patient-specific modelling of atrial action potentials</td><td headers="pf-38881aacf92298d2-4"></td><td headers="pf-38881aacf92298d2-5">1:1</td></tr>
</tbody>
</table>

CT, computed tomography; CRT, cardiac re-synchronization therapy; HF, heart failure; HCM, hypertrophic cardiomyopathy; ICM, ischaemic cardiomyopathy; ICD, implantable cardioverter defibrillator; RAA, right atrial appendage; PAF, paroxysmal atrial fibrillation; PsAF, persistent atrial fibrillation; PS, prospective study; RS, retrospective study; 0D, cell model; BV, bi-ventricular; LV, left ventricle; BV + T, bi-ventricular + thorax; LA, left atrium; BA, bi-atrial; 1:1 = 1:1 mapping virtual cohort; SID, sampling from inferred distributions; RVAC, random variation with acceptance criteria.

The studies in [table 1](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#RSTA20190558TB1) focused on aspects of model construction and calibration, on obtaining mechanistic understanding of a disease or on predicting response to a therapy. For example, Cedilnik *et al.* presented a modelling pipeline for constructing fast personalized ventricular models using an eikonal formulation \[[13](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c13)\], demonstrating their methodology on seven CT and electrophysiology datasets. Corrado *et al.* \[[14](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c14)\] presented a workflow to build personalized computational models from local multi-electrode catheter measurements and applied the technique to data from seven paroxysmal atrial fibrillation clinical cases. Kayvanpour *et al.* generated a larger cohort of models consisting of 46 heart failure patients, incorporating personalized anatomy, electrophysiology, biomechanics and haemodynamics \[[12](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c12)\]. As well as personalizing the cardiac anatomy, models may include a torso mesh from imaging data \[[15](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c15)\]. The effect of variability is also important; Muszkiewicz *et al.* investigated this by integrating cellular-level and ion channel recordings in human atrial models using right atrial appendage measurements from 35 patients \[[9](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c9)\].

Multiple studies have used computational models to test response to therapies, including ablation of atrial arrhythmias \[16–19\], ablation of ventricular arrhythmias \[[5](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c5)\], CRT optimization \[[10](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c10)\] and ventricular tachycardia risk assessment following CRT \[[11](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c11)\]. These studies vary in the degree of model complexity and personalization included and the size of the virtual cohort. For example, atrial ablation studies range from smaller studies, incorporating left and right atrial fibrosis distributions in bilayer models (*n*=12 \[[17](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c17)\]), or left atrial volumetric models including transmural fibrosis (*n*=12 \[[18](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c18)\]), to large studies using left atrial shell models for which only the anatomy was personalized (*n*=108 patients \[[19](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c19)\]).

## 3 Approaches to generating a virtual cohort of cardiac models

The aim of virtual cohorts of cardiac models is to account for inter-patient variability in simulation studies. A virtual cohort consists of multiple members, where each member of the cohort has a distinct parameter set. The variation in parameter sets and anatomy between members aims to represent the variability in the true patient population.

### (a) Strategies for generating virtual cohorts

The parameter set for each member of the virtual cohort can be obtained in three ways: first, by having each member of the virtual cohort represent a specific patient from a real-world cohort (*1:1 mapping*); second, by generating a parameter set from inferred parameter distributions (*sampling from inferred distributions*); and, third, by completely randomly generating parameters and testing if these result in physiologically plausible models (*random variation with acceptance criteria*). [Figure 1](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#RSTA20190558F1) gives a schematic summary, while the methods are detailed below.

![Figure 1](acquisition/asset-evidence-2026-09-18/60b21d54c0d84c311c.png)

**Figure 1** Schematic of the strategies for obtaining a virtual cohort, based on biophysical models. (Online version in colour.)

#### (i) 1:1 mapping virtual cohorts

The development of 1:1 mapping virtual cohorts incrementally builds on current techniques for creating models of a specific patient’s heart: it repeats this process multiple times in order to generate a number of specific models that, in turn, form the virtual patient cohort. While superficially simple, the process of repeating the patient creation workflow on new patients is often subject to subtle variations or the effect of artefacts in clinical data. Manual steps quickly become bottlenecks, data structures need to be standardized and cost functions that were tailored to the first case need to be generalized for all cases. In addition, the first case is always built on the best and most complete data. Moving to multiple cases exposes the challenges of obtaining multiple high-quality datasets from specific patients. This makes data collection for the generation of large virtual cohorts time-consuming and expensive. Nonetheless, the availability of data is essential also for other strategies aiming at the construction of virtual cohorts, and a number of research groups are working on this area, addressing each of challenges mentioned above \[[1](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c1),[24](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c24),26–29\].

#### (ii) Sampling from inferred distributions

In cases where a 1:1 mapping virtual cohort can be created for a representative subset of a population, it is possible to also infer the parameter variability and co-variability. This allows one to model the parameters as following a statistical distribution. By sampling from these distributions, new parameter sets can be generated representing new virtual members of the patient population. The statistical distribution of the parameters can be assumed to be of known form—for example, Gaussian. The task, in this case, reduces to using the data to estimate the hyper-parameters of the distribution—corresponding to the mean vector and the variance–covariance matrix in the Gaussian example. Alternatively, if there are no principled reasons to assume a known form for the parameter distribution, this can be inferred applying either Bayesian statistical methods \[[30](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c30)\] such as Markov chain Monte Carlo (MCMC) \[[31](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c31)\], or frequentist techniques such as bootstrapping \[[32](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c32)\], to individual or cohort data. The resulting parameter distribution is a discrete (or sample) approximation of the underlying distribution. In both Bayesian and frequentist approaches, parameter sets for members of the virtual cohort can then be generated by drawing from the inferred distributions that have the property of representing the variance and covariance structure of the parameters emerging from the data. While this approach allows estimation of the effects of population variance, there are no guarantees that the generated cohort members will be physiologically plausible and, ideally, each member model should be evaluated to ensure a physiological plausibility.

#### (iii) Random variation with acceptance criteria

In situations where the variance and co-variance of the model parameters is unknown, and sufficient measurements to infer a distribution of parameters are not available, then it is possible to generate large numbers of parameter sets by randomly varying parameters to generate new members of a virtual cohort. Variations of this approach were first taken by \[[33](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c33),[34](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c34)\]. It is possible for each proposed member of the virtual cohort to be evaluated against population measurements and only models that fall within these physiological bounds to be included in the virtual cohort, as performed in \[[35](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c35)\] and subsequent papers. This is a robust method, which is simple to implement, and allows virtual cohorts to be built when limited data or summary statistics or processing time are available, and provides measures of how parameter variability might affect results, by producing high-dimensional plausible regions in the parameter space. Differences between virtual cohorts can then be evaluated by the degree of overlap in model predictions generated by the population. However, despite the formal similarity to the MCMC accept–reject procedure, the method fails to account for co-variation in model parameters and measured phenotypes; the parameter sets that are generated are possible but there is no guarantee that they occur physiologically; as more variables are added to define acceptance criteria, it becomes less likely that any individual is near the mean of the multivariate population distribution; finally, while parameter sets are generated these are not samples from probability distributions, so standard statistical tests for differences between populations should not be applied.

### (b) Synthetic versus patient-derived members of the virtual patient cohort

The strategies for model development can be separated into development of *synthetic virtual patients*, where virtual patients are generated by sampling from distributions (whether inferred or guessed and not-rejected) and *patient-derived virtual patients*, generated using the 1:1 mapping approach, in which case the virtual patients correspond to actual real people. While the data cost for each patient is high in the 1:1 mapping approach, this does provide some guarantee that each virtual patient’s heart will operate within some physiologically plausible space. In the case where only a limited number of models can be made, due to time or data restrictions, using a 1:1 mapping approach has the potential for patient-specific bias. The bias, if any, can potentially be estimated by comparing emergent model phenomena with population statistics from larger clinical trials or from population databases. On the other hand, the generation of synthetic virtual patients allows speculative studies to evaluate what could potentially happen in extreme edge cases. This could be useful when trying to identify rare events or edge patient cases, who may not be represented in available patient cohorts. However, this approach runs the risk of creating non-physiological or implausible models that can skew the results for the virtual cohort, especially in the case where parameters are randomly guessed. However, once 1:1 mapping cohorts of sufficient size have been generated, these provide better bounds and parameter distribution estimates for constraining synthetic virtual patient approaches.

## 4 Constructing, constraining and validating virtual cohort models

Creating a virtual cohort requires the development of a template model for representing each member of the cohort. The template needs to be carefully designed to be able to capture patient variability, physiology, diseases and treatments of interest. In cases where the model is tied to clinical data for specific patients, the model complexity needs to reflect the available clinical data and the time and resources available to create the model. In virtual cohort strategies, where models need to be tuned to represent all or a subset of specific patients, the model parameters must be inferred using nonlinear optimization, statistical or machine learning approaches. The constrained model is subsequently exposed to a validation step, in order to assess its generalization properties for predictions tasks. These three steps are depicted graphically in [figure 2](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#RSTA20190558F2).

![Figure 2](acquisition/asset-evidence-2026-09-18/5d2a2038efb77ae42b.png)

**Figure 2** Process of creating a virtual cohort. (*a*) Defining a template model structure for the members of the cohort, (*b*) constraining the parameters for the members of the virtual cohort and, (*c*) validating the models representing specific individual patients and the virtual cohort. (Online version in colour.)

### (a) Designing virtual cohort template model templates

A virtual patient cohort is made of virtual members who all share a common model structure. This means that variability is encoded in the anatomy, physiological parameters and boundary condition parameters, as opposed to differences in model structure. As with previous cardiac biophysical models, while the initial aim of a virtual patient cohort may be specific, if virtual cohorts are to be reused outside of their original application, the model template will need to be designed to be generic, reusable and easy to manipulate, allowing simulations to be run and analysed at scale. Ideally, the model template will be combined with a definition of the physiological envelope within which the member and virtual cohort models have been validated to ensure appropriate use and reliable predictions.

#### (i) Physiologically relevant virtual cohort member model templates

The model template must encode physiologically relevant mechanisms for the virtual cohort application. The level of physiological detail in a model template needs to balance complexity versus the ability to constrain model parameters.

Increased complexity is motivated by the lack of a clear set of known important physiologically relevant mechanisms and the desire to make a general virtual cohort that can be applied to multiple applications. However, complex biophysical models often rely on representative or population parameters and this may miss important patient-specific physiology aspects. By contrast, the use of simple models is motivated by the intent of constraining most (if not all) the model parameters to be patient specific, as well as the inability to precisely constrain all the parameters of a complicated model by the available data, and the need to contain simulation costs \[[23](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c23),[36](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c36)\].

As a minimum, when tested, simulations of individual patients within the virtual cohort should be able to reproduce the corresponding clinical measurements from that patient to within a specified tolerance. The model parameters and predicted phenotypes should be prescribed into the mathematical model structure to ensure that the model captures fundamental physiology and that parameters are globally identifiable from the available data \[[37](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c37)\].

#### (ii) Clinically tractable virtual cohort member model templates

As described, cohorts of virtual patients can be created in two ways. First, synthetically by sampling parameter distributions, as part of an offline focused project to create a virtual patient cohort. Second, from a cohort of patient-derived virtual patients created as part of a clinical trial or routine clinical care. When models need to be made at scale, or as part of the clinical workflow, the time taken to create each model becomes critical. As models in the near future are likely to be created as an adjunct to standard clinical practice, the data used to constrain model parameters and validate model predictions need to reflect available clinical data. Adhering to these two steps will allow virtual patient cohorts to fit directly into clinical applications, in which parameters are inferred by matching patient physiological dynamics \[[38](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c38)\].

#### (iii) Parameter and predicted phenotype sensitivity of virtual cohort member model templates

Model sensitivity is another important challenge in designing the virtual cohort member template model. Sensitivity is defined as the rate of change in simulated model predictions or outputs in response to changes in model parameters. For an example, see \[[39](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c39)\]. In biophysical cardiac models, the mapping from patient data to simulation predictions can be separated into two steps. First, the dependence of model parameters on input data can be determined. This sensitivity can be used for informing how values are measured \[[40](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c40),[41](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c41)\], for example choosing between echocardiography, MRI or CT to measure cardiac mechanics to achieve a desired precision in inferred model parameters. Second, the dependence of the model outputs on model parameters can be determined. Parameters to which the model output of interest is relatively insensitive may not need to be personalized, whereas parameters to which the output is highly sensitive may need to be precisely personalized for each patient. Examples of sensitivity analysis applied to cardiovascular diseases, where model output measures are used to reflect clinical goals, can be found in \[[42](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c42),[43](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c43)\].

#### (iv) Identifiability and uncertainty quantification of virtual cohort member model templates

In cases where models are based on patient-specific clinical data, the template model parameters, or a defined subset, should be derived from the available data. In the case where a single deterministic parameter set is used to reflect the physiology of each member of the virtual cohort, the model parameters should be uniquely identified for each specific patient. However, there is growing application of uncertainty quantification (UQ) to patient-specific models. Within this framework parameters are defined by distributions as opposed to a single value. The distribution of a parameter for a given patient represents the uncertainty of the true parameter value for that patient. An advantage of the UQ approach is that it provides a natural framework for predictions: these are simply generated from multiple instances of the same patient, with parameters randomly sampled from the distributions in each simulation. In both cases, the creation of a virtual cohort based on the inferred parameters identifies a population level distribution.

#### (v) Using experimental or population data in virtual cohort member model templates

The need to capture physiologically relevant mechanisms, create identifiable models and develop models rapidly and robustly has led to pragmatic modelling choices. For example, in tissue electrophysiology simulations, detailed representative biophysical cell models are used that are not tuned to the individual patient \[[5](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c5),[6](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c6)\]. However, these models capture the complex interplay of cellular electrophysiology and calcium dynamics that are important in arrhythmia simulations and allow qualitatively relevant predictions to be made that have been successfully used to inform patient treatment. Setting a non-personalized parameter to a single fixed value is often the only practical option due to computational resource constraints. However, it would be more correct to view non-personalized parameters as uncertain and specify them using probability distributions, ideally representing population variability in that parameter conditional on known information about the patient (e.g. on sex or age). This approach is currently infeasible for whole-heart patient-specific models due to both computational cost and lack of information on population (and sub-population) variability for the wide assortment of functional parameters in cardiac models. However, the increased availability of population databases, for example the UK biobank \[[44](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c44)\] and, in the future, the availability of virtual cohorts of cardiac models, will provide population-based priors for informing some non-personalized model parameters in individuals. This will allow more sophisticated models to be made that are informed by a combination of population and patient-specific data, and that fits more and more the UQ paradigm.

### (b) Constraining parameters in virtual cohorts of cardiac models

With the rapid growth of clinical and consumer sensor technology, which make the gathering of large individual and population patient data readily available, there is an increasing need for accurate big data analytics to construct and constrain virtual cohorts of cardiac models. The tools are supplied by emerging fields such as big data informatics and machine learning \[[45](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c45),[46](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c46)\], used to inform model parameters from large datasets. For example, modern deep data techniques can be used to analyse and constrain larger numbers of model parameters, which increases understanding of how patient-data could be used and shared. On the other hand, machine learning—especially its probabilistic version \[[47](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c47)\]—provides efficient approaches for clustering, dimensionality reduction and constraining models. These methods are thus becoming ubiquitous in the way virtual cohort models and data are used in medicine.

#### (i) Nonlinear optimization and Bayesian approaches

The most intuitive approach for constraining the parameters of a cardiac physiological model is to minimize a cost function that represents the distance between the model evaluated in a given set of parameters and the data. A number of cost functions can be considered, that, for example, weight differently each data point, or that add a penalty of some sort on the magnitude of the parameter vector. The task is thus to find the values of the parameters by means of iterative nonlinear optimization algorithms \[48–50\], where the nonlinearity is intrinsic in the way the parameters enter the cardiac model. The main drawback of this approach lies in the multimodality of the cost function: this is both a computational challenge for numerical algorithms, which need to have the ability to learn multiple minima, and it poses interpretability issues in a case where there is not a unique global minimum.

A natural solution is offered by Bayesian inference, that forms a large part of the UQ methods mentioned above. In fully Bayesian approaches, a prior belief on the parameters (a distribution with typically population-based parameters) is modified to a posterior belief by means of observed patient data, whose information is modelled through the chosen likelihood function. Inference corresponds, thus, to the ability of sampling from the posterior distribution of the parameters: this is, for example, the key step for obtaining predictions from the model, as explained above, but another typical task is using the samples to approximate integrals of interest (for example, the posterior mean). MCMC methods are the main class of algorithms for full posterior sampling with batch data, based on a principled accept–reject scheme. When the data are seen as arriving sequentially in time or space, and one wants to capture the intrinsic stochasticity of the sequential data, the corresponding class of Bayesian learning algorithms is provided by sequential Monte Carlo methods \[[51](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c51)\]. These generalize the Kalman filter to non-Gaussian data and nonlinear models; we refer to \[[52](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c52)\] for an electrophysiology example, aimed at constraining the Mitchell and Schaeffer model. A number of challenges arise in these seemingly easy procedures, primarily related to the difficulty of designing efficient proposal distributions, especially when the parameter of interest is high-dimensional and the posterior is multimodal. Computational solutions have been provided by means of (i) approximation of the posterior, as in variational Bayes approaches \[[53](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c53)\], approximate Bayesian computation, \[[54](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c54),[55](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c55)\], posterior tempering \[[56](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c56)\] and dimension reduction \[[57](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c57)\]; (ii) direct exploitation of the geometry of the posterior \[[58](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c58)\]; (iii) state-space augmentation to ease the inference \[[59](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c59)\]. Finally, restarting MCMC methods multiple times from different initial points allows one to identify at least some of the different posterior modes, and to design a sampler with improved capacity of exploring high probability regions.

#### (ii) History matching approaches

When the variance–covariance structure of the parameters is not of strict interest, or it too costly to obtain, history matching (HM) provides an approach to constrain the parameters to *plausible* regions. The model is evaluated for a large space-filling design of parameter values (e.g. latin hypercube), which are accepted or rejected based on an implausibility criterion. As an example, in \[[60](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c60)\], HM is used to constrain a subset of the parameters of the Courtemanche and the Maleckar cell models. The main difference between the MCMC and the HM acceptance criteria is that the former, if successfully converged, guarantees that all the accepted parameter values are (correlated) samples from the posterior distribution, although to assess the convergence of MCMC chains remains a challenging task in itself \[[61](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c61)\]. The latter simply identifies regions of the parameter space that are consistent with the measured data, trying to account for uncertainty in both observations and predictions, but without guarantees. To tackle the computational burden of evaluating a very large number of samples, MCMC and HM often rely on a model surrogate or emulator, as described in a later section.

#### (iii) Machine learning approaches for mapping data to parameters

Data-driven machine learning has the advantage of extracting complex relationships from large amounts of data, giving a model which later can be executed efficiently for time-sensitive workflows. This approach will complement virtual cohorts of cardiac models that are biologically and physiologically sophisticated but face challenges in assimilating data from different sources in a timely fashion. There are thus many opportunities for integrating machine learning methods with virtual cohorts of cardiac models.

Machine learning models can be trained to learn a direct mapping between model parameters and outputs generated by virtual cohorts of cardiac models, which can later be used to allow a fast calibration or UQ of virtual cohorts of cardiac models when given clinical data. In \[[62](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c62)\], a polynomial regression model was trained to predict myocardial electrical diffusion from simulated ECG data, which was then used for fast calibration of a cardiac electrophysiology model from clinical ECG data. Similar ideas were explored in \[[63](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c63),[64](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c64)\] for personalizing cardiac electrophysiology models from higher density surface ECG data. In \[[65](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c65)\], linear regression models and decision trees were learned to map input geometrical features to simulated haemodynamic features, which were then used for quantifying the uncertainty in haemodynamic outputs as a result of geometric uncertainty. These approaches provide an attractive time-effective alternative to calibrating or quantifying the uncertainty in virtual cohorts of cardiac models in clinical workflows, in contrast to traditional optimization and statistical inference which are typically computationally expensive. The challenge regarding the multi-modality or non-identifiability of the parameter given available data, however, still remains, highlighting the importance of UQ to characterize the probabilistic distribution in the model parameters even in machine learning approaches \[[66](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c66)\]. An additional challenge arises from how well the machine learning relationship trained on simulation data may generalize to clinical data, and this approach was suggested as a preliminary step prior to more refined model personalization in \[[62](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c62),[67](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c67)\].

#### (iv) Machine learning approaches for model emulation

With the rapid growth in their modelling capacity, data-driven deep learning models may also have a role in directly approximating the simulation model for the purpose of accelerating data assimilation in virtual cohort models that are otherwise computationally prohibitive to realize. Similar to earlier surrogate/emulator models such as polynomial chaos and Gaussian process, the fundamental idea is to learn to approximate the simulation-based solutions and then use these computationally efficient surrogates in later tasks such as data assimilation \[[68](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c68),[69](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c69)\], which traditionally consists of the optimal integration of typically sparse real-world olbservations to improve model estimates such as forecasts or state reconstructions \[[70](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c70)\]. This is rather appealing for enabling data assimilation of virtual cohort models at scale, although several challenges remain to be addressed. To build the training database from simulation remains time-consuming, and it is not clear how exhaustive the simulation needs to be in order for the machine learning surrogate to be able to mimic the simulation model over a wide range of parameter values \[[71](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c71),[72](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c72)\].

### (c) Validation of virtual cohorts

Validation is the process of assessing whether a model is suitably representative of the physical process it seeks to represent and therefore whether predictions from the model are sufficiently close to those of the real system. It should be noted that there is no such thing as a *validated* model, but rather a body of evidence that the model produces results which are consistent with the physical system being modelled in a specified regime or parameter space. While a model may generate accurate predictions within one region of parameter space, it may not necessarily extend to producing reliable, or even physiologically plausible, results outside of that region \[[73](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c73)\]. Our confidence in a specific model output should, therefore, reflect its position relative to the regime in which validation has been undertaken. Furthermore, models will often predict variables that can not be or were not measured directly, for example stress in cardiac mechanics models. These variables can be of interest for understanding mechanisms underpinning emergent observations. There will be less confidence in these model predictions that can not be compared against experimental data. However, confidence in the model prediction can be gained if the model is physics based and is validated across a wide range of conditions that alter the unmeasured model output.

#### (i) Challenges in validating individual models

Cardiac models are often highly complex, frequently spanning multiple scales, from tissue properties to individual ion channels. Each of these sub-components includes assumptions and parameters for which evidence supporting their representation of reality should be sought. Few parameters correspond to directly observable quantities, requiring inference procedures in order to incorporate these observations into the model. These may use simple approaches (such as linear regression), or necessitate the use of more sophisticated statistical models to tease out the relevant associations. For example, tissue conductivity in homogenized models cannot be measured experimentally/clinically. Statistically, models can be used to associate this quantity with an observable, such as conduction velocity. In calibrating a cardiac model to an individual, observations are often only acquired in a small region of the parameter space (e.g. during pacing or sinus rhythm) or at low spatio-temporal resolution, depending on time, practical and ethical constraints. The process of validation often requires evaluating the model multiple times; the complex nature of whole-heart cardiac models can make this computationally expensive and time-consuming, adding further challenge to the validation process.

#### (ii) Validating cohort models

These issues are further compounded when looking to validate cohort models. Independent of the approach used to generate the cohort model, we would like to validate it against real patient observations, or real cohorts of patients. The method used to generate the virtual cohort strongly impacts the ability to perform validation. For example, virtual patients generated using the 1:1 mapping method correspond to actual patients, from which other data can be obtained for validation. Synthetic virtual patients, on the other hand, cannot be validated in the same way, as there is not a corresponding real patient to compare against. Cohorts of either type can be validated in a statistical manner by comparing cohort-level statistics against population-level statistics. Owing to the significant challenges in performing this validation, evidence supporting the validity of biophysical models in the existing literature tends to be sporadic and ad hoc. At the cellular scale, efforts to validate action potential models are generally quite prevalent. While verification of computational implementations of tissue-scale modelling has been proposed \[[74](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c74),[75](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c75)\], limited validation against actual patient data is found in many whole-heart modelling studies \[[14](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c14)\]. Many cohort studies cite evidence supporting their validity from previous studies, which in turn cite earlier studies which ultimately provide limited actual evidence in themselves.

#### (iii) Improving validation in cohort models

To improve validation, each study should be able to reference a body of primary evidence (rather than earlier studies using the model) supporting the components of the model being used from earlier work, and include evidence that the model as a whole is representative of the population it aims to represent. This may include some cohort-level validation steps taken within the study, but also explicitly citing validation data for sub-components used, such as assessments of tissue-scale and action potential models, and their calibration methods, for the individual simulations within the cohort and for the regimes under consideration in the study. This procedure should be used in helping to establish the validity of results, and consequently the strength of conclusions drawn during the peer-review process. This process would be made more effective through the pursuit of specific (multiple, independent) validation studies, either published through traditional journals or as white papers on pre-print servers, which includes the raw data used. As part of this validation process, quantification and propagation of uncertainties in sub-components must inevitably play a role. Substantial work has already been done in the area of UQ for action potential models \[[76](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c76),[77](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c77)\], but this needs to be propagated through to whole-organ models and cohort models \[[22](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c22)\]. Stating that a given outcome is the *most likely* outcome, given the available data, is a much stronger statement than a given outcome is *plausible*. Achieving all this, and being transparent about the extent to which the constituent components are themselves validated, will provide greater strength to cohort studies and document a clear and unambiguous provenance of validation evidence to support their use.

## 5 Potential and future applications of virtual cohorts of patient models

The creation of virtual cohorts of cardiac models are a relatively new innovation in cardiac modelling. These ideas have been proposed and adopted in other fields of computational modelling \[78–80\], including cardiovascular \[[81](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c81),[82](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c82)\] and thymus modelling \[[83](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c83)\] as well as modelling of insulin and glucose \[[84](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c84),[85](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c85)\], pacing lead design \[[85](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c85)\] and immunomodulation \[[86](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c86)\]. Currently, as described above, cohorts of cardiac models are being developed for specific applications to answer clinical or scientific questions. However, as the number of virtual cohorts developed and made publicly available increases, so too will the applications of these models.

### (a) Trial outcome prediction/proof of concept

One potential use of virtual cohorts is to simulate a clinical trial in advance of investing in the actual clinical trial. Assuming the simulations are expected to reliably predict the clinical endpoint of interest (difficult to ensure in practice), the advantages are clear: millions of dollars could be saved if the VT prevents a failing trial going ahead. For example, in \[[87](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c87)\], the authors used a VT to retrospectively re-create the results of the Rhythm ID Goes Head-To-Head (RIGHT) trial, which compared performance of two ICD devices. The conclusion of the RIGHT trial was the opposite of what had been hypothesized at the time; the virtual result reproduced this result.

### (b) Responder identification

Related to prediction of trial outcomes is the use of virtual cohorts to identify individuals who are likely, or not likely, to respond to the therapy, for example by identifying sub-populations within the intended patient population for which the proposed therapy is not likely to be effective. Studies using virtual cohorts could be used to derive better inclusion–exclusion criteria for the real trial, to reduce the size of the trial while maintaining adequate power. This could, depending on the effect size, ultimately be the difference between trial success or failure.

### (c) Trial augmentation and reduction

It has been proposed that some clinical trials could be augmented with a corresponding VT. Results from the VT, if they agree with the real-world trial, could be used to end the real-world trial earlier than initially planned. The medical devices community, via a collaboration facilitated by the medical devices innovation consortium (MDIC), has recently developed a Bayesian statistical framework for the formal integration of VT data and a real-world trial. The basic idea is a VT is performed in parallel with the real trial, and VT results are weighted according to the extent that they match the real-world trial. Specifically, the number of virtual patients used is controlled by a discount function which uses the similarity between modelled and observed data. This is a powerful approach because it reduces the (pre-use) validation burden for the computational models; results from the VT will essentially be discarded if they fail to match the real-world trial. The approach is described in \[[88](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c88)\].

### (d) Simulate situations for which clinical trials would be unethical

Virtual cohorts are already used in some applications to provide data for regulatory submissions, where performing a clinical trial would be impossible. Most notably, computational modelling has been used to evaluate safety of metallic implantable medical devices when the patient is exposed to the radiofrequency electromagnetic radiation during MRI. Implanted devices may heat and cause thermal tissue damage during MRI. Performing clinical trials to study whether heating remains within safe limits presents too great a risk to patients. Therefore, electromagnetic computational simulations are routinely used to predict potential MR heating for new implantable devices. A range of virtual patients—in this case, detailed whole-body anatomical models with electromagnetic material properties for each tissue—have been developed for these purposes. The virtual population \[[89](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c89)\] is a set of virtual patients, covering a range of ages, BMIs and both sexes. Some members were generated from segmentation of data from real subjects, others through morphing (synthetic virtual patients). Simulation studies using the virtual population have been used to establish RF safety in regulatory submissions for scores of devices \[[90](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c90)\].

### (e) Training machine learning algorithms using virtual cohorts

Virtual cohorts can be combined with machine learning approaches to generalize knowledge gained in virtual cohorts to future patient groups. In this setting, virtual cohorts have the ability to generate the high volumes of data required by machine learning and deep learning models that are otherwise difficult, expensive or impossible to obtain in experimental/clinical environments. This provides a way of generating low-cost high-volume synthetic data to initialize machine and deep learning models, which can then be retrained on potentially smaller but more relevant datasets. At the same time, machine learning models can mine from data generated by virtual cohort models and convert it to actionable knowledge for decision-making in the future. Several challenges exist in this process. How to address the discrepancy between the virtual cohort models and the reality? How to introduce sufficient variations in the virtual cohorts such that the derived machine learning models can generalize well when applied? Rapid advances in related machine learning concepts such as transfer learning and domain adaptation are likely to help us resolve these challenges, as demonstrated in recent work \[[64](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c64),[91](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c91)\].

### (f) Virtual trials replacing clinical trials

The above applications use virtual cohorts to improve trial design (including whether to perform a clinical trial at all), reduce the size of a trial, provide evidence when a clinical trial is not possible or develop new algorithms. Ultimately, the holy grail for virtual cohorts is to replace clinical trials that are currently used to establish safety and efficacy/effectiveness of medical products. The current exponentially increasing cost of bringing medical products to market demonstrates the urgent need for cheaper, more efficient (but equally reliable) methods; computational modelling provides one potential solution \[[92](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c92)\]. Should virtual cohorts become successful in the above applications, it may become feasible for some clinical trials to be replaced by VTs. However, the current limited use of virtual cohorts in the above applications demonstrates that we remain far from this ambitious goal. The numerous challenges described throughout this paper, both related to cohort development and validation, will need to be robustly addressed, as will other challenges, for example, the social challenges of ensuring public confidence in such approaches.

## 6 What is needed to extend the application of virtual cohorts of cardiac models

### (a) Creating member template models with a hierarchy of complexity

Virtual cohorts of cardiac models should include member template models that contain models of different complexity and possibly should have modular structure. The top-end models should be based on the best available imaging of the object and should include detailed multiscale representation of all involved physiological properties with proper description from (sub)cellular to the whole organ level. However, we should also have a hierarchy of models for the same patients with lower spatial accuracy and a more generic description of physiological properties. The type of model used should be dictated by its specific application. The creation of top-end models still remains challenging due to problems with proper data collection and also due to insufficient understanding of some underlying physiological processes.

### (b) Omics driven models

In view of the huge amount of data obtained using genomics and proteomics data, it would be useful to connect the cardiac model parameters to the characteristics measured from omics. One of the most straightforward ways to do this would be to use widely available mRNA expression data and tune conductivities for the corresponding ion channels \[[93](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c93)\]. Another interesting approach was recently proposed in \[[94](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c94)\], which uses a novel methodology of Cap-Analysis of Gene Expression to tune model parameters to patient-specific data. In addition, as we obtain more and more data on cell regulatory systems, it would be good to add such data to electrophysiological models as was done, e.g., by Tan *et al.* \[[95](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c95)\] for cardiomyocyte mechano-signalling. It would be good to extend similar approaches to other regulatory systems.

### (c) Modelling tissue substrate

The fine structure of cardiac tissue is very complex and heterogeneous, and its features have a significant impact on heart function. Usually, the micro-anatomical organization of cardiac myocytes is modelled by spatial fields of cardiac fibre-sheet. The conduction system, in particular the Purkinje network (PN), is another structure that critically influences cardiac function \[[96](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c96)\]. Ex vivo imaging provides valuable information that has motivated the development of different rule-based models for both fibre-sheet fields and the PN. Unfortunately, these rule-based models are not patient-specific, and recent studies revealed that uncertainties on fibre-sheet fields \[[97](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c97),[98](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c98)\] and on the PN models \[[99](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c99)\] considerably impact the results of cardiac simulations. Fibrosis is present in many cardiovascular diseases, and it is known to participate as both trigger and substrate of arrhythmias. Many proof-of-concept studies have shown the importance of the cell-scale and intricate pattern of fibrosis \[[100](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c100),[101](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c101)\]. However, today’s non-invasive techniques only provide coarse-grained information about its location and shape. In the absence of fine-grained characterization of fibrosis, the amount of uncertainty significantly increases and challenges patient-specific modelling. In \[[29](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c29)\], to evaluate the pro-arrhythmic nature of a fibrotic region, the construction of a patient-specific model involved a collection of 500 biventricular models, each one representing a different but yet possible cell-scale pattern of the patient’s fibrotic region. Fortunately, emerging imaging techniques are expected to contribute with patient-specific information about the fine structure of cardiac tissue \[[102](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c102)\].

### (d) Publicly accessible virtual cohorts

The creation of patient-specific cardiac models requires access to patient data, access to tools to process the data and access to the compute resource required to run simulations to fit the model to the data. These all represent barriers to research groups developing patient-specific models, using virtual-patient cohorts or creating software to process and analyse simulation outputs. Recent interactive tools exploiting the computational power of relatively low-cost graphics cards \[[24](https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/Creation-and-application-of-virtual-patient#rsta20190558c24)\] are designed to increase accessibility and can form the basis of a virtual-patient workflow. While repositories have been created for sharing patient data on public databases, for many groups this is not possible due to the use of historic data, data policies or question on data ownership. However, fully anonymized computational models of patients hearts that contain no clinical data are a lower barrier to sharing publicly. The publishing and sharing of virtual cohorts of cardiac models—analogous to the successful approach adopted in cardiac cell modelling—will accelerate the development and adoption of virtual cohorts of cardiac models.

## 7 Discussion and conclusion

The development of detailed biophysical virtual patient cohorts of cardiac models is an area of great potential but with many technical challenges. Interacting with industry and regulators will be important for the translation of virtual cohorts of patients into industrial and clinical tools. Modelling applications, including physiologically based pharmacokinetic models, provide an exemplar process for how to develop and validate models for use in clinical applications. Similarly, the use of models by industry in low regulatory early phases of device, drug or product development will provide a real-world context for developing and applying virtual patient cohorts. The increased complexity and computational cost in moving from a single patient to multiple patient modelling studies will require the creation of shared community resources. Improved access to simulation software, virtual cohorts of patients and model personalization workflows will facilitate the development and adoption of this modelling approach, and also reduce the number of projects that are forced to re-invent the wheel.

Virtual cohorts of cardiac models provide a low-cost tool for quantifying the impact of patient variability on physiology, pathophysiology and treatments. The ability to perform low-cost simulations over a meaningful representation of a patient population is an important step in the translation of computational models of the heart into industrial and clinical applications.

## Disclaimer

The mention of commercial products, their sources, or their use in connection with material reported herein is not to be construed as either an actual or implied endorsement of such products by the Department of Health and Human Services.

## Data accessibility

This article has no additional data.

## Authors' contributions

All authors contributed to the conception, writing and editing of this paper.

## Competing interests

We declare we have no competing interest.

## Funding

A.V.P. is supported by RF Government Act No. 211 of 16 March 2013, and RFBR(grant no. 18-29-13008). S.A.N., C.C., C.R. and M.R. are supported by the EPSRCgrant nos (EP/P01268X/1, EP/M012492/1, NS/A000049/1, EP/R045046/1), the BHF(SP/18/6/33805, PG/19/44/34368) and the National Institute for Health Research (NIHR) KCL Biomedical Research Centre. C.R. is supported by the MRCgrant no (MR/S015086/1). C.D.C. is supported by the Rosetrees Trust(M577) and BHF (PG/16/17/32069). R.W.d.S. is supported by CAPES, CNPq and FAPEMIG. This paper came out of the Fickle Heart program at the Isaac Newton Institute meeting, supported by the EPSRC grant no. (EP/R014604/1). E.M.C. and F.H.F. are supported by NIH 1R01HL143450-01 and F.H.F. is supported by NSF CMMI-1762803 for EMC and NSF CMMI-1762553.

## References (102 total, showing 102)

1. Niederer SA, Lumens J, Trayanova NA. 2019 Computational models in cardiology. Nat. Rev. Cardiol., 16, 100–111. ([doi:10.1038/s41569-018-0104-y](http://dx.doi.org/10.1038/s41569-018-0104-y))

2. Niederer S, Mitchell L, Smith N, Plank G. 2011 Simulating human cardiac electrophysiology on clinical time-scales. Front. Physiol., 2, 14. ([doi:10.3389/fphys.2011.00014](http://dx.doi.org/10.3389/fphys.2011.00014))

3. Augustin CM, Neic A, Liebmann M, Prassl AJ, Niederer SA, Haase G, Plank G. 2016 Anatomically accurate high resolution modeling of human whole heart electromechanics: a strongly scalable algebraic multigrid solver method for nonlinear deformation. J. Comput. Phys., 305, 622–646. ([doi:10.1016/j.jcp.2015.10.045](http://dx.doi.org/10.1016/j.jcp.2015.10.045))

4. Richards DF *et al.* 2013 Towards real-time simulation of cardiac electrophysiology in a human heart at high resolution. Comput. Methods Biomech. Biomed. Eng., 16, 802–805. ([doi:10.1080/10255842.2013.795556](http://dx.doi.org/10.1080/10255842.2013.795556))

5. Prakosa A *et al.* 2018 Personalized virtual-heart technology for guiding the ablation of infarct-related ventricular tachycardia. Nat. Biomed. Eng., 2, 732–740. ([doi:10.1038/s41551-018-0282-2](http://dx.doi.org/10.1038/s41551-018-0282-2))

6. Boyle PM *et al.* 2019 Computationally guided personalized targeted ablation of persistent atrial fibrillation. Nat. Biomed. Eng., 3, 870–879. ([doi:10.1038/s41551-019-0437-9](http://dx.doi.org/10.1038/s41551-019-0437-9))

7. Sidhu BS, Lee AW, Haberland U, Rajani R, Niederer S, Rinaldi CA. 2020 Combined computed tomographic perfusion and mechanics with predicted activation pattern can successfully guide implantation of a wireless endocardial pacing system. EP Europace, 22, 298–298. ([doi:10.1093/europace/euz227](http://dx.doi.org/10.1093/europace/euz227))

8. Hose DR, Lawford PV, Huberts W, Hellevik LR, Omholt SW, van de Vosse FN. 2019 Cardiovascular models for personalised medicine: where now and where next?. Med. Eng. Phys., 72, 38–48. ([doi:10.1016/j.medengphy.2019.08.007](http://dx.doi.org/10.1016/j.medengphy.2019.08.007))

9. Muszkiewicz A, Liu X, Bueno-Orovio A, Lawson BAJ, Burrage K, Casadei B, Rodriguez B. 2018 From ionic to cellular variability in human atrial myocytes: an integrative computational and experimental study. Am. J. Physiol.-Heart Circ. Physiol., 314, H895–H916. ([doi:10.1152/ajpheart.00477.2017](http://dx.doi.org/10.1152/ajpheart.00477.2017))

10. Lee A *et al.* 2019 A rule-based method for predicting the electrical activation of the heart with cardiac resynchronization therapy from non-invasive clinical data. Med. Image Anal., 57, 197–213. ([doi:10.1016/j.media.2019.06.017](http://dx.doi.org/10.1016/j.media.2019.06.017))

11. Costa CM *et al.* 2019 Pacing in proximity to scar during cardiac resynchronization therapy increases local dispersion of repolarization and susceptibility to ventricular arrhythmogenesis. Heart Rhythm, 16, 1475–1483. ([doi:10.1016/j.hrthm.2019.03.027](http://dx.doi.org/10.1016/j.hrthm.2019.03.027))

12. Kayvanpour E *et al.* 2015 Towards personalized cardiology: multi-scale modeling of the failing heart. PLoS ONE, 10, e0134869. ([doi:10.1371/journal.pone.0134869](http://dx.doi.org/10.1371/journal.pone.0134869))

13. Cedilnik N, Duchateau J, Dubois R, Sacher F, Jaïs P, Cochet H, Sermesant M. 2018 Fast personalized electrophysiological models from computed tomography images for ventricular tachycardia ablation planning. EP Europace, 20, iii94–iii101. ([doi:10.1093/europace/euy228](http://dx.doi.org/10.1093/europace/euy228))

14. Corrado C, Williams S, Karim R, Plank G, O’Neill M, Niederer S. 2018 A work flow to build and validate patient specific left atrium electrophysiology models from catheter measurements. Med. Image Anal., 47, 153–163. ([doi:10.1016/j.media.2018.04.005](http://dx.doi.org/10.1016/j.media.2018.04.005))

15. Plancke AM *et al.* 2019 Generation of a cohort of whole-torso cardiac models for assessing the utility of a novel computed shock vector efficiency metric for ICD optimisation. Comput. Biol. Med., 112, 103368. ([doi:10.1016/j.compbiomed.2019.103368](http://dx.doi.org/10.1016/j.compbiomed.2019.103368))

16. Hwang M, Kwon SS, Wi J, Park M, Lee HS, Park JS, Lee YS, Shim EB, Pak HN. 2014 Virtual ablation for atrial fibrillation in personalized in silico three-dimensional left atrial modeling: comparison with clinical catheter ablation. Prog. Biophys. Mol. Biol., 116, 40–47. ([doi:10.1016/j.pbiomolbio.2014.09.006](http://dx.doi.org/10.1016/j.pbiomolbio.2014.09.006))

17. Roney CH *et al.* 2018 Patient-specific simulations predict efficacy of ablation of interatrial connections for treatment of persistent atrial fibrillation. EP Europace, 20, iii55–iii68. ([doi:10.1093/europace/euy232](http://dx.doi.org/10.1093/europace/euy232))

18. Ali RL, Hakim JB, Boyle PM, Zahid S, Sivasambu B, Marine JE, Calkins H, Trayanova NA, Spragg DD. 2019 Arrhythmogenic propensity of the fibrotic substrate after atrial fibrillation ablation: a longitudinal study using magnetic resonance imaging-based atrial models. Cardiovasc. Res., 115, 1757–1765. ([doi:10.1093/cvr/cvz083](http://dx.doi.org/10.1093/cvr/cvz083))

19. Shim J *et al.* 2017 Virtual in-silico modeling guided catheter ablation predicts effective linear ablation lesion set for longstanding persistent atrial fibrillation: multicenter prospective randomized study. Front. Physiol., 8, 792. ([doi:10.3389/fphys.2017.00792](http://dx.doi.org/10.3389/fphys.2017.00792))

20. Kim IS *et al.* 2019 Clinical usefulness of computational modeling-guided persistent atrial fibrillation ablation: updated outcome of multicenter randomized study. Front. Physiol., 10, 1512. ([doi:10.3389/fphys.2019.01512](http://dx.doi.org/10.3389/fphys.2019.01512))

21. Masci A, Barone L, Dedé L, Fedele M, Tomasi C, Quarteroni A, Corsi C. 2019 The impact of left atrium appendage morphology on stroke risk assessment in atrial fibrillation: a computational fluid dynamics study. Front. Physiol., 9, 1938. ([doi:10.3389/fphys.2018.01938](http://dx.doi.org/10.3389/fphys.2018.01938))

22. Corrado C *et al.* 2020 Quantifying atrial anatomy uncertainty from clinical data and its impact on electro-physiology simulation predictions. Med. Image Anal., 61, 101626. ([doi:10.1016/j.media.2019.101626](http://dx.doi.org/10.1016/j.media.2019.101626))

23. Lombardo DM, Fenton FH, Narayan SM, Rappel WJ. 2016 Comparison of detailed and simplified models of human atrial myocytes to recapitulate patient specific properties. PLoS Comput. Biol., 12, e1005060. ([doi:10.1371/journal.pcbi.1005060](http://dx.doi.org/10.1371/journal.pcbi.1005060))

24. Kaboudian A, Cherry EM, Fenton FH. 2019 Real-time interactive simulations of large-scale systems on personal computers and cell phones: toward patient-specific heart modeling and other applications. Sci. Adv., 5, eaav6019. ([doi:10.1126/sciadv.aav6019](http://dx.doi.org/10.1126/sciadv.aav6019))

25. Pennells L *et al.* 2018 Equalization of four cardiovascular risk algorithms after systematic recalibration: individual-participant meta-analysis of 86 prospective studies. Eur. Heart J., 40, 621–631. ([doi:10.1093/eurheartj/ehy653](http://dx.doi.org/10.1093/eurheartj/ehy653))

26. Mineroff J, McCulloch AD, Krummen D, Ganapathysubramanian B, Krishnamurthy A. 2019 Optimization framework for patient-specific cardiac modeling. Cardiovas. Eng. Technol., 10, 553–567. ([doi:10.1007/s13239-019-00428-z](http://dx.doi.org/10.1007/s13239-019-00428-z))

27. Quarteroni A, Manzoni A, Vergara C. 2017 The cardiovascular system: mathematical modelling, numerical algorithms and clinical applications. Acta Numerica, 26, 365–590. ([doi:10.1017/S0962492917000046](http://dx.doi.org/10.1017/S0962492917000046))

28. Sermesant M, Moireau P, Camara O, Sainte-Marie J, Andriantsimiavona R, Cimrman R, Hill DL, Chapelle D, Razavi R. 2006 Cardiac function estimation from MRI using a heart model and data assimilation: advances and difficulties. Med. Image Anal., 10, 642–656. ([doi:10.1016/j.media.2006.04.002](http://dx.doi.org/10.1016/j.media.2006.04.002))

29. Oliveira RS, Alonso S, Campos FO, Rocha BM, Fernandes JF, Kuehne T. 2018 Ectopic beats arise from micro-reentries near infarct regions in simulations of a patient-specific heart model. Sci. Rep., 8, 16392. ([doi:10.1038/s41598-018-34304-y](http://dx.doi.org/10.1038/s41598-018-34304-y))

30. Bernardo JM, Smith AF. 2009 Bayesian theory, vol. 405. Hoboken, NJ: John Wiley & Sons.

31. Gilks WR, Richardson S, Spiegelhalter D. 1995 Markov Chain Monte Carlo in practice. London, UK: Chapman and Hall/CRC.

32. Efron B. 1992 Bootstrap methods: another look at the jackknife. In *Breakthroughs in statistics: Methodology and Distribution* (eds S Kotz, NL Johnson), pp. 569–593. New York, NY: Springer.

33. Vik JO, Gjuvsland A, Li L, T⊘ndel K, Niederer S, Smith N, Hunter P, Omholt S. 2011 Genotype-phenotype map characteristics of an in silico heart cell. Front. Physiol., 2, 106.

34. Sarkar AX, Christini DJ, Sobie EA. 2012 Exploiting mathematical models to illuminate electrophysiological variability between individuals. J. Physiol., 590, 2555–2567. ([doi:10.1113/jphysiol.2011.223313](http://dx.doi.org/10.1113/jphysiol.2011.223313))

35. Britton OJ, Bueno-Orovio A, Van Ammel K, Lu HR, Towart R, Gallacher DJ, Rodriguez B. 2013 Experimentally calibrated population of models predicts and explains intersubject variability in cardiac cellular electrophysiology. Proc. Natl Acad. Sci. USA, 110, E2098–E2105. ([doi:10.1073/pnas.1304382110](http://dx.doi.org/10.1073/pnas.1304382110))

36. Corrado C, Whitaker J, Chubb H, Williams S, Wright M, Gill J, O’Neill MD, Niederer SA. 2017 Personalized models of human atrial electrophysiology derived from endocardial electrograms. IEEE Trans. Biomed. Eng., 64, 735–742. ([doi:10.1109/TBME.2016.2574619](http://dx.doi.org/10.1109/TBME.2016.2574619))

37. Ljung L, Glad T. 1994 On global identifiability for arbitrary model parametrizations. Automatica, 30, 265–276. ([doi:10.1016/0005-1098(94)90029-9](http://dx.doi.org/10.1016/0005-1098(94)90029-9))

38. Pironet A, Desaive T, Geoffrey Chase J, Morimont P, Dauby P. 2015 Model-based computation of total stressed blood volume from a preload reduction manoeuver. Math. Biosci., 265, 28–39. ([doi:10.1016/j.mbs.2015.03.015](http://dx.doi.org/10.1016/j.mbs.2015.03.015))

39. Fink M, Noble D. 2009 Markov models for ion channels: versatility versus identifiability and speed. Phil. Trans. R. Soc. A, 367, 2161–2179. ([doi:10.1098/rsta.2008.0301](http://dx.doi.org/10.1098/rsta.2008.0301))

40. Eck VG, Donders WP, Sturdy J, Feinberg J, Delhaas T, Hellevik LR, Huberts W. 2016 A guide to uncertainty quantification and sensitivity analysis for cardiovascular applications. Int. J. Numer. Methods Biomed. Eng., 32, e02755. ([doi:10.1002/cnm.2755](http://dx.doi.org/10.1002/cnm.2755))

41. Banks HT, Dediu S, Ernstberger SL, Kappel F. 2010 Generalized sensitivities and optimal experimental design. J. Inverse Ill-posed Probl., 18, 25–83. ([doi:10.1515/jiip.2010.002](http://dx.doi.org/10.1515/jiip.2010.002))

42. Cecconi M *et al.* 2014 Consensus on circulatory shock and hemodynamic monitoring. Task force of the European Society of Intensive Care Medicine. Intensive Care Med., 40, 1795–1815. ([doi:10.1007/s00134-014-3525-z](http://dx.doi.org/10.1007/s00134-014-3525-z))

43. Širanović M, Kovač J, Gopčević A, Kelečić M, Vučić M, Kovač N, Rode B. 2011 Constant cardiac output monitoring using the PiCCO and LiDCO methods versus PAK in septic patients: when to do calibration?. Acta Clinica Croatica, 50, 267–272.

44. Bycroft C *et al.* 2018 The UK Biobank resource with deep phenotyping and genomic data. Nature, 562, 203. ([doi:10.1038/s41586-018-0579-z](http://dx.doi.org/10.1038/s41586-018-0579-z))

45. Auffray C *et al.* 2016 Making sense of big data in health research: towards an EU action plan. Genome Med., 8, 71. ([doi:10.1186/s13073-016-0323-y](http://dx.doi.org/10.1186/s13073-016-0323-y))

46. Duarte A *et al.* 2015 Future opportunities and trends for e-infrastructures and life sciences: going beyond the grid to enable life science data analysis. Front. Genet., 6, 197. ([doi:10.3389/fgene.2015.00197](http://dx.doi.org/10.3389/fgene.2015.00197))

47. Ghahramani Z. 2015 Probabilistic machine learning and artificial intelligence. Nature, 521, 452–459. ([doi:10.1038/nature14541](http://dx.doi.org/10.1038/nature14541))

48. Nocedal J, Wright S. 2006 Numerical optimization. New York, NY: Springer Science & Business Media.

49. McCall J. 2005 Genetic algorithms for modelling and optimisation. J. Comput. Appl. Math., 184, 205–222. ([doi:10.1016/j.cam.2004.07.034](http://dx.doi.org/10.1016/j.cam.2004.07.034))

50. Eberhart R, Kennedy J. 1995 A new optimizer using particle swarm theory. In *MHS’95. Proc. of the Sixth Int. Symp. on Micro Machine and Human Science*, pp. 39–43. IEEE.

51. Doucet A, De Freitas N, Gordon N. 2013 Sequential Monte Carlo methods in practice. New York, NY: Springer Science & Business Media.

52. Corrado C, Gerbeau JF, Moireau P. 2015 Identification of weakly coupled multiphysics problems. Application to the inverse problem of electrocardiography. J. Comput. Phys., 283, 271–298. ([doi:10.1016/j.jcp.2014.11.041](http://dx.doi.org/10.1016/j.jcp.2014.11.041))

53. Blei DM, Kucukelbir A, McAuliffe JD. 2017 Variational inference: a review for statisticians. J. Am. Stat. Assoc., 112, 859–877. ([doi:10.1080/01621459.2017.1285773](http://dx.doi.org/10.1080/01621459.2017.1285773))

54. Beaumont MA, Zhang W, Balding DJ. 2002 Approximate Bayesian computation in population genetics. Genetics, 162, 2025–2035. [DOI](https://doi.org/10.1093/genetics/162.4.2025)

55. Toni T, Welch D, Strelkowa N, Ipsen A, Stumpf MP. 2008 Approximate Bayesian computation scheme for parameter inference and model selection in dynamical systems. J. R. Soc. Interface, 6, 187–202. ([doi:10.1098/rsif.2008.0172](http://dx.doi.org/10.1098/rsif.2008.0172))

56. Sambridge M. 2014 A parallel tempering algorithm for probabilistic sampling and multimodal optimization. Geophys. J. Int., 196, 357–374. ([doi:10.1093/gji/ggt342](http://dx.doi.org/10.1093/gji/ggt342))

57. Cui T, Martin J, Marzouk YM, Solonen A, Spantini A. 2014 Likelihood-informed dimension reduction for nonlinear inverse problems. Inverse Prob., 30, 114015. ([doi:10.1088/0266-5611/30/11/114015](http://dx.doi.org/10.1088/0266-5611/30/11/114015))

58. Girolami M, Calderhead B. 2011 Riemann manifold Langevin and Hamiltonian Monte Carlo methods. J. R. Stat. Soc.: Ser. B (Statistical Methodology), 73, 123–214. ([doi:10.1111/j.1467-9868.2010.00765.x](http://dx.doi.org/10.1111/j.1467-9868.2010.00765.x))

59. Neal RM *et al.* 2011 MCMC using Hamiltonian dynamics. In *Handbook of Markov Chain Monte Carlo* (eds S Brooks, A Gelman, GL Jones, X-L Meng). Boca Raton, FL: Chapman and Hall/CRC.

60. Coveney S, Clayton RH. 2018 Fitting two human atrial cell models to experimental data using Bayesian history matching. Prog. Biophys. Mol. Biol., 139, 43–58. ([doi:10.1016/j.pbiomolbio.2018.08.001](http://dx.doi.org/10.1016/j.pbiomolbio.2018.08.001))

61. Cowles MK, Carlin BP. 1996 Markov Chain Monte Carlo convergence diagnostics: a comparative review. J. Am. Stat. Assoc., 91, 883–904. ([doi:10.1080/01621459.1996.10476956](http://dx.doi.org/10.1080/01621459.1996.10476956))

62. Zettinig O *et al.* 2014 Data-driven estimation of cardiac electrical diffusivity from 12-lead ECG signals. Med. Image Anal., 18, 1361–76. ([doi:10.1016/j.media.2014.04.011](http://dx.doi.org/10.1016/j.media.2014.04.011))

63. Giffard-Roisin S, Jackson T, Fovargue L, Lee J, Delingette H, Razavi R, Ayache N, Sermesant M. 2017 Noninvasive personalization of a cardiac electrophysiology model from body surface potential mapping. IEEE Trans. Biomed. Eng., 64, 2206–2218. ([doi:10.1109/TBME.2016.2629849](http://dx.doi.org/10.1109/TBME.2016.2629849))

64. Giffard-Roisin S *et al.* 2018 Transfer learning from simulations on a reference anatomy for ECGI in personalised cardiac resynchronization therapy. IEEE Trans. Biomed. Eng., 66, 343–353. ([doi:10.1109/TBME.2018.2839713](http://dx.doi.org/10.1109/TBME.2018.2839713))

65. Sankaran S, Grady L, Taylor CA. 2015 Impact of geometric uncertainty on hemodynamic simulations using machine learning. Comput. Methods Appl. Mech. Eng., 297, 167–190. ([doi:10.1016/j.cma.2015.08.014](http://dx.doi.org/10.1016/j.cma.2015.08.014))

66. Dhamala J, Arevalo HJ, Sapp J, Horácek BM, Wu KC, Trayanova NA, Wang L. 2018 Quantifying the uncertainty in model parameters using gaussian process-based Markov Chain Monte Carlo in cardiac electrophysiology. Med. Image Anal., 48, 43–57. ([doi:10.1016/j.media.2018.05.007](http://dx.doi.org/10.1016/j.media.2018.05.007))

67. Zettinig O *et al.* 2013 Fast data-driven calibration of a cardiac electrophysiology model from images and ECG. In *Int. Conf. on Medical Image Computing and Computer-Assisted Intervention* (eds K Mori, I Sakuma, Y Sato, C Barillot, N Navab), pp. 1–8. Berlin, Germany: Springer.

68. Ghimire S, Dhamala J, Gyawali PK, Sapp JL, Horacek M, Wang L. 2018 Generative modeling and inverse imaging of cardiac transmembrane potential. In *Int. Conf. on Medical Image Computing and Computer-Assisted Intervention* (AF Frangi, JA Schnabel, C Davatzikos, C Alberola-López, G Fichtinger), pp. 508–516. New York, NY: Springer International Publishing.

69. Cantwell CD, Mohamied Y, Tzortzis KN, Garasto S, Houston C, Chowdhury RA, Ng FS, Bharath AA, Peters NS. 2019 Rethinking multiscale cardiac electrophysiology with machine learning and predictive modelling. Comput. Biol. Med., 104, 339–351. ([doi:10.1016/j.compbiomed.2018.10.015](http://dx.doi.org/10.1016/j.compbiomed.2018.10.015))

70. Hoffman MJ, LaVigne NS, Scorse ST, Fenton FH, Cherry EM. 2016 Reconstructing three-dimensional reentrant cardiac electrical wave dynamics using data assimilation. Chaos, 26, 013107. ([doi:10.1063/1.4940238](http://dx.doi.org/10.1063/1.4940238))

71. Costabal FS, Perdikaris P, Kuhl E. 2019 Multi-fidelity classification using Gaussian processes: accelerating the prediction of large-scale computational models. Comput. Methods Appl. Mech. Eng., 357, 112602. ([doi:10.1016/j.cma.2019.112602](http://dx.doi.org/10.1016/j.cma.2019.112602))

72. Zhao L, Li Z, Caswell B, Ouyang J, Karniadakis GE. 2018 Active learning of constitutive relation from mesoscopic dynamics for macroscopic modeling of non-Newtonian flows. J. Comput. Phys., 363, 116–127. ([doi:10.1016/j.jcp.2018.02.039](http://dx.doi.org/10.1016/j.jcp.2018.02.039))

73. Li Z *et al.* 2020 General principles for the validation of proarrhythmia risk prediction models: an extension of the CiPA in silico strategy. Clin. Pharmacol. Ther., 107, 102–111. ([doi:10.1002/cpt.1647](http://dx.doi.org/10.1002/cpt.1647))

74. Niederer SA *et al.* 2011 Verification of cardiac tissue electrophysiology simulators using an N-version benchmark. Phil. Trans. R. Soc. A, 369, 4331–4351. ([doi:10.1098/rsta.2011.0139](http://dx.doi.org/10.1098/rsta.2011.0139))

75. Land S *et al.* 2015 Verification of cardiac mechanics software: benchmark problems and solutions for testing active and passive material behaviour. Proc. R. Soc. A, 471, 20150641. ([doi:10.1098/rspa.2015.0641](http://dx.doi.org/10.1098/rspa.2015.0641))

76. Pathmanathan P, Cordeiro JM, Gray RA. 2019 Comprehensive uncertainty quantification and sensitivity analysis for cardiac action potential models. Front. Physiol., 10, 721. ([doi:10.3389/fphys.2019.00721](http://dx.doi.org/10.3389/fphys.2019.00721))

77. Chang KC *et al.* 2017 Uncertainty quantification reveals the importance of data variability and experimental design considerations for in silico proarrhythmia risk assessment. Front. Physiol., 8, 917. ([doi:10.3389/fphys.2017.00917](http://dx.doi.org/10.3389/fphys.2017.00917))

78. Chase JG *et al.* 2018 Next-generation, personalised, model-based critical care medicine: a state-of-the art review of in silico virtual patient models, methods, and cohorts, and how to validation them. Biomed. Eng. Online, 17, 24. ([doi:10.1186/s12938-018-0455-y](http://dx.doi.org/10.1186/s12938-018-0455-y))

79. Chase JG, Desaive T, Preiser JC. 2016 Virtual patients and virtual cohorts: a new way to think about the design and implementation of personalized ICU treatments. In *Annual Update in Intensive Care and Emergency Medicine 2016* (ed. JL Vincent), pp. 435–448. New York, NY: Springer International Publishing.

80. Gallego B, Walter SR, Day RO, Dunn AG, Sivaraman V, Shah N, Longhurst CA, Coiera E. 2015 Bringing cohort studies to the bedside: framework for a ‘green button’ to support clinical decision-making. J. Comp. Effectiveness Res., 4, 191–197. ([doi:10.2217/cer.15.12](http://dx.doi.org/10.2217/cer.15.12))

81. Willemet M, Chowienczyk P, Alastruey J. 2015 A database of virtual healthy subjects to assess the accuracy of foot-to-foot pulse wave velocities for estimation of aortic stiffness. Am. J. Physiol.-Heart Circ. Physiol., 309, H663–H675. ([doi:10.1152/ajpheart.00175.2015](http://dx.doi.org/10.1152/ajpheart.00175.2015))

82. Moss R, Grosse T, Marchant I, Lassau N, Gueyffier F, Thomas SR. 2012 Virtual patients and sensitivity analysis of the guyton model of blood pressure regulation: towards individualized models of whole-body physiology. PLoS Comput. Biol., 8, 1–16. ([doi:10.1371/journal.pcbi.1002571](http://dx.doi.org/10.1371/journal.pcbi.1002571))

83. Eymard N *et al.* 2016 Mathematical model of T-cell lymphoblastic lymphoma: disease, treatment, cure or relapse of a virtual cohort of patients. Math. Med. Biol.: A J. IMA, 35, 25–47.

84. Dickson JL *et al.* 2018 Generalisability of a virtual trials method for glycaemic control in intensive care. IEEE Trans. Biomed. Eng., 65, 1543–1553. ([doi:10.1109/TBME.2017.2686432](http://dx.doi.org/10.1109/TBME.2017.2686432))

85. Viceconti M, Cobelli C, Haddad T, Himes A, Kovatchev B, Palmer M. 2017 In silico assessment of biomedical products: the conundrum of rare but not so rare events in two case studies. Proc. Inst. Mech. Eng. H, 231, 455–466. ([doi:10.1177/0954411917702931](http://dx.doi.org/10.1177/0954411917702931))

86. Clermont G, Bartels J, Kumar R, Constantine G, Vodovotz Y, Chow C. 2004 In silico design of clinical trials: a method coming of age. Crit. Care Med., 32, 2061–2070. ([doi:10.1097/01.CCM.0000142394.28791.C3](http://dx.doi.org/10.1097/01.CCM.0000142394.28791.C3))

87. Jang KJ, Pant YV, Zhang B, Weimer J, Mangharam R. 2019 Robustness evaluation of computer-aided clinical trials for medical devices. In *Proc. of the Int. Conf. on Cyber-Physical Systems* ICCPS ’19, pp. 163–173. New York, NY: ACM.

88. Haddad T, Himes A, Thompson L, Irony T, Nair R, on Behalf of MDIC Computer Modeling, Participants SWG. 2017 Incorporation of stochastic engineering models as prior information in Bayesian medical device trials. J. Biopharm. Stat., 27, 1089–1103. ([doi:10.1080/10543406.2017.1300907](http://dx.doi.org/10.1080/10543406.2017.1300907))

89. Gosselin MC *et al.* 2014 Development of a new generation of high-resolution anatomical models for medical device evaluation: the virtual population 3.0. Phys. Med. Biol., 59, 5287–5303. ([doi:10.1088/0031-9155/59/18/5287](http://dx.doi.org/10.1088/0031-9155/59/18/5287))

90. Morrison TM, Pathmanathan P, Adwan M, Margerrison E. 2018 Advancing regulatory science with computational modeling for medical devices at the FDA’s office of science and engineering laboratories. Front. Med., 5, 241. ([doi:10.3389/fmed.2018.00241](http://dx.doi.org/10.3389/fmed.2018.00241))

91. Alawad M, Wang L. 2018 Learning domain shift in simulated and clinical data: localizing the origin of ventricular activation from 12-lead electrocardiograms. IEEE Trans. Med. Imaging, 38, 1172–1184. ([doi:10.1109/TMI.2018.2880092](http://dx.doi.org/10.1109/TMI.2018.2880092))

92. Viceconti M, Henney A, Morley-Fletcher E. 2016 In silico clinical trials: how computer simulation will transform the biomedical industry. Int. J. Clin. Trials, 3, 37–46. ([doi:10.18203/2349-3259.ijct20161408](http://dx.doi.org/10.18203/2349-3259.ijct20161408))

93. Walmsley J, Rodriguez JF, Mirams GR, Burrage K, Efimov IR, Rodriguez B. 2013 mRNA expression levels in failing human hearts predict cellular electrophysiological remodeling: a population-based simulation study. PLoS ONE, 8, e56359. ([doi:10.1371/journal.pone.0056359](http://dx.doi.org/10.1371/journal.pone.0056359))

94. Smirnov D, Syunyaev R, Deviatiiarov R, Gusev O, Aras K, Koppel A, Efimov I. 2019 Genetic algorithm-based personalized models of human cardiac action potential. bioRxiv 712406. ([doi:10.1101/712406](http://dx.doi.org/10.1101/712406))

95. Tan PM, Buchholz KS, Omens JH, McCulloch AD, Saucerman JJ. 2017 Predictive model identifies key network regulators of cardiomyocyte mechano-signaling. PLoS Comput. Biol., 13, 1–17. ([doi:10.1371/journal.pcbi.1005854](http://dx.doi.org/10.1371/journal.pcbi.1005854))

96. Behradfar E, Nygren A, Vigmond EJ. 2014 The role of purkinje-myocardial coupling during ventricular arrhythmia: a modeling study. PLoS ONE, 9, 1–9. ([doi:10.1371/journal.pone.0088000](http://dx.doi.org/10.1371/journal.pone.0088000))

97. Quaglino A, Pezzuto S, Koutsourelakis PS, Auricchio A, Krause R. 2018 Fast uncertainty quantification of activation sequences in patient-specific cardiac electrophysiology meeting clinical time constraints. Int. J. Numer. Methods Biomed. Eng., 34, e2985. ([doi:10.1002/cnm.2985](http://dx.doi.org/10.1002/cnm.2985))

98. Campos JO, Sundnes J, Rocha BM. 2019 Effects of left ventricle wall thickness uncertainties on cardiac mechanics. Biomech. Model. Mechanobiol., 18, 1415–1427. ([doi:10.1007/s10237-019-01153-1](http://dx.doi.org/10.1007/s10237-019-01153-1))

99. Ulysses JN, Berg LA, Cherry EM, Liu BR, de Barros BG, Rocha BM, de Queiroz RA. 2018 An optimization-based algorithm for the construction of cardiac purkinje network models. IEEE Trans. Biomed. Eng., 65, 2760–2768. ([doi:10.1109/TBME.2018.2815504](http://dx.doi.org/10.1109/TBME.2018.2815504))

100. Rutherford SL, Trew ML, Sands GB, LeGrice IJ, Smaill BH. 2012 High-resolution 3-dimensional reconstruction of the infarct border zone. Circ. Res., 111, 301–311. ([doi:10.1161/CIRCRESAHA.111.260943](http://dx.doi.org/10.1161/CIRCRESAHA.111.260943))

101. Kazbanov IV, Ten Tusscher KH, Panfilov AV. 2016 Effects of heterogeneous diffuse fibrosis on arrhythmia dynamics and mechanism. Sci. Rep., 6, 20835. ([doi:10.1038/srep20835](http://dx.doi.org/10.1038/srep20835))

102. Sengupta PP, Chandrashekhar Y. 2019 The new wave of cardiovascular biomechanics. JACC: Cardiovasc. Imaging, 12, 1297–1299. ([doi:10.1016/j.jcmg.2019.05.013](http://dx.doi.org/10.1016/j.jcmg.2019.05.013))
