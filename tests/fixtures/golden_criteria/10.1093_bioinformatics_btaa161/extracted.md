---
title: "Unified methods for feature selection in large-scale genomic studies with censored survival outcomes"
authors: "Spirko-Burns, Lauren, Devarajan, Karthik"
journal: "Bioinformatics"
doi: "10.1093/bioinformatics/btaa161"
publication_dates: [{"kind": "unspecified", "value": "2020/06/11", "source": "citation_publication_date"}]
source: "oxfordacademic_html"
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 20034
---

# Unified methods for feature selection in large-scale genomic studies with censored survival outcomes

Lauren Spirko-Burns

Department of Statistical Science, Temple University

Karthik Devarajan

Department of Biostatistics & Bioinformatics, Fox Chase Cancer Center, Temple University Health System, Philadelphia, PA, USA

To whom correspondence should be addressed. Email: [karthik.devarajan@fccc.edu](https://academic.oup.com/cdn-cgi/l/email-protection#cea5afbcbaa6a7a5e0aaabb8afbcafa4afa08ea8adadade0abaabb)

[ https://orcid.org/0000-0002-8475-383X ](https://orcid.org/0000-0002-8475-383X)

## Abstract

### Motivation

One of the major goals in large-scale genomic studies is to identify genes with a prognostic impact on time-to-event outcomes which provide insight into the disease process. With rapid developments in high-throughput genomic technologies in the past two decades, the scientific community is able to monitor the expression levels of tens of thousands of genes and proteins resulting in enormous datasets where the number of genomic features is far greater than the number of subjects. Methods based on univariate Cox regression are often used to select genomic features related to survival outcome; however, the Cox model assumes proportional hazards (PH), which is unlikely to hold for each feature. When applied to genomic features exhibiting some form of non-proportional hazards (NPH), these methods could lead to an under- or over-estimation of the effects. We propose a broad array of marginal screening techniques that aid in feature ranking and selection by accommodating various forms of NPH. First, we develop an approach based on Kullback–Leibler information divergence and the Yang–Prentice model that includes methods for the PH and proportional odds (PO) models as special cases. Next, we propose *R*<sup>2</sup> measures for the PH and PO models that can be interpreted in terms of explained randomness. Lastly, we propose a generalized pseudo-*R*<sup>2</sup> index that includes PH, PO, crossing hazards and crossing odds models as special cases and can be interpreted as the percentage of separability between subjects experiencing the event and not experiencing the event according to feature measurements.

### Results

We evaluate the performance of our measures using extensive simulation studies and publicly available datasets in cancer genomics. We demonstrate that the proposed methods successfully address the issue of NPH in genomic feature selection and outperform existing methods.

### Availability and implementation

R code for the proposed methods is available at [github.com/lburns27/Feature-Selection](http://github.com/lburns27/Feature-Selection).

### Contact

[karthik.devarajan@fccc.edu](https://academic.oup.com/cdn-cgi/l/email-protection#c3a8a2b1b7abaaa8eda7a6b5a2b1a2a9a2ad83a5a0a0a0eda6a7b6)

### Supplementary information

[Supplementary data](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108) are available at *Bioinformatics* online.

## 1 Introduction

There have been significant developments in high-throughput genomic and related technologies in the past two decades. Examples include microarray technology to measure mRNA and microRNA expression, methylation arrays to quantify DNA methylation, SNP arrays to measure allele-specific expression and DNA copy number variation, next-generation sequencing technologies such as RNA-Seq, ChIP-Seq, etc. for the measurement of digital gene expression as well as mass spectroscopy and nuclear magnetic resonance spectroscopy for the measurement of protein and metabolite expression. With the wealth of data available from large-scale genomic studies, researchers can now attempt to understand and estimate the effects of specific genomic features on various diseases and characteristics associated with those diseases. A genomic feature may represent a gene that codes for a protein or a non-gene-centric element such as a microRNA, CpG site or a particular genomic region of interest. Our use of the terms feature measurement, feature value and feature is broad in scope and includes gene or protein expression, DNA methylation and copy number variation. One specific area of interest is in studying the relationship between genomic features and time to death or recurrence of some disease, often referred to as ‘survival time’. Let *Y* and *C* denote, respectively, the survival and censoring times, and let $\delta = I(Y \leq C)$ be the indicator of whether the event has been observed. Because of censoring, it is not possible to observe all true survival times, so we let $T = \min (Y,C)$ be the observed survival time. In this study, we will deal with *p* features measured for each of *n* subjects, where $p \gg n$. We let <strong>*Z*</strong> denote the *n* × *p* matrix of features and <strong>*z*</strong> represent the *p*-vector of features for a subject.

These high-dimensional datasets offer some explicit challenges when applying standard statistical methods. One of the most commonly used models in survival analysis is the Cox proportional hazards (PH) regression model ([Cox, 1972](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B10)) which postulates that the risk (or hazard) of death of an individual, given their feature measurement, is simply proportional to their baseline risk in the absence of the feature. It is a multiplicative hazards model that implies constant hazard ratio (HR). In a high-throughput genomic study, for instance, the PH assumption would imply a constant effect of features on survival over the entire period of follow-up in a study. However, this assumption cannot be verified for each feature and it is also unlikely that PH will actually hold for each feature. Moreover, there is empirical evidence indicating that some features may not have a multiplicative effect on the hazard and that non-proportional hazards (NPH) can occur when feature effect increases or decreases over time leading to converging or diverging hazards (CoH or DH); in some studies, features with DH are found more often than features with CoH ([Bhattacharjee *et al.*, 2001](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B7); [Dunkler *et al.*, 2010](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15); [Rouam *et al.*, 2011](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B35); [Xu *et al.*, 2005](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B50)). It is, therefore, unreasonable to expect the many thousands of features to exhibit PH. In a review of survival analyses published in cancer journals, it was revealed that only 5% of all studies using the Cox PH model actually checked the PH assumption ([Altman *et al.*, 1995](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B2)). Applying the PH model to data that do not support the underlying assumptions may result in inaccurate and sometimes erroneous conclusions. For instance, it could lead to under- or over-estimation of effects for a considerable number of features. Consequently, some features are falsely declared as important in predicting survival and other relevant features are completely missed. Furthermore, if some features exhibit NPH then their HRs, estimated by ignoring their time-dependence, are not comparable to those of features with PH or of features exhibiting different patterns of NPH. Although NPH typically arises from time-dependent effects of features on survival, it could also result from model mis-specification such as from omitting relevant clinical covariates like age at diagnosis and stage of disease. Feature selection methods involving univariate analyses are particularly prone to this problem. Testing the time-varying effect of features, in addition to significance testing, is important in the presence of such covariates and for small sample sizes given that in many genomic studies, typically $n \ll p$ ([Anderson and Fleming, 1995](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B3); [Li *et al.*, 1996](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B25); [Struthers and Kalbfleisch, 1986](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B45)). It is also important to be aware of the potential effects of dichotomization of features which may have a bearing on the results and interpretation. The goal of this study is to discuss alternative models and methods that can be used to link large-scale genomic data to a survival outcome, with the ultimate goal of feature selection under different types of hazards that may be present.

This article is organized as follows. In Section 2, we survey a variety of well-known survival models, many of which are designed to handle NPH, and provide an overview of marginal screening methods that currently exist in the literature. In Section 3, we use real-life genomic data to motivate the need for these models. Through this analysis, we identify specific models that fit a large proportion of genomic features and allow for NPH. Then in Section 4, we propose several feature selection methods that do not rely on the PH assumption and, instead, are developed from models capable of handling NPH. These methods are evaluated using extensive simulations and publicly available large-scale datasets in cancer genomics in Sections 5 and 6. Finally, Section 7 provides a summary and some concluding remarks.

## 2 A brief survey of survival models and existing methods

### 2.1 The PH model and its generalization

The Cox PH model is a semi-parametric regression model proposed by [Cox (1972)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B10). The hazard rate, $\left. \lambda(t \middle| \mathbf{z}) \right.$, is defined as the instantaneous risk of an event at time *t* for covariate vector **z**, with $\left. \Lambda(t \middle| \mathbf{z}) \right.$ representing the cumulative hazard function. The model is given by

$$
\left. \lambda(t \middle| \mathbf{z}) = \lambda_{o}(t)\ {}\text{exp}(\boldsymbol{β}'\mathbf{z})\ {}\ {}\text{and}\ {}\ {}\ {}\Lambda(t \middle| \mathbf{z}) = \Lambda_{o}(t)\ {}\text{exp}(\boldsymbol{β}'\mathbf{z}), \right.
$$

(1)

where *t* &gt; 0, $\lambda_{o}(t)$ and $\Lambda_{o}(t)$ are the baseline hazard and cumulative hazards functions, and $\boldsymbol{β}$ is a vector of regression coefficients. Estimation for the coefficient $\boldsymbol{β}$ can be done by maximizing the log partial likelihood $l(\boldsymbol{β}) = \sum_{i = 1}^{n}\delta_{i}{\{{\mathbf{z}'_{i}\boldsymbol{β} - \text{log}\ {}\left\lbrack {\sum\limits_{j \in R(t_{i})}{\ {}\text{exp}\ {}}(\mathbf{z}'_{j}\boldsymbol{β})} \right\rbrack}\}}$, where *t<sub>i</sub>* is the survival time for subject *i*, *δ<sub>i</sub>* is the censoring indicator, and $R(t_{i})$ is the risk set, the individuals who have yet to experience the event at time *t<sub>i</sub>*. The HR corresponding to two different feature vectors **z** and $\mathbf{z}^{*}$, given by $\frac{\left. \lambda(t \middle| \mathbf{z}) \right.}{\left. \lambda(t \middle| \mathbf{z}^{*}) \right.} = \text{exp}\lbrack\boldsymbol{β}'(\mathbf{z} - \mathbf{z}^{*})\rbrack$, depends only on the features and not on time. This fundamental assumption is unlikely to hold for all *p* features in the genomic setting. A semi-parametric generalization of the PH model which allows crossing hazards (CH) is described in [Devarajan and Ebrahimi (2011)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B13). Its cumulative hazard and survival functions are,

$$
\left. \Lambda(t \middle| \mathbf{z}) = \mathrm{e}^{\boldsymbol{β}'\mathbf{z}}{\{\Lambda_{0}(t)\}}^{\mathrm{e}^{\boldsymbol{γ}'\mathbf{z}}}\ {}\text{and}\ {}\ {}S(t \middle| \mathbf{z}) = \text{exp}\ {}\{ - \mathrm{e}^{\boldsymbol{β}'\mathbf{z}}{\lbrack - \text{log}\ {}S_{0}(t)\rbrack}^{\mathrm{e}^{\boldsymbol{γ}'\mathbf{z}}}\}, \right.
$$

(2)

respectively. This model has a more flexible, general form, but retains the Cox PH model as a special case when $\boldsymbol{γ} = 0$. Since the partial likelihood approach cannot be applied, [Devarajan and Ebrahimi (2011)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B13) utilize a flexible parametric approach via a cubic *B*-spline approximation for the baseline hazard to estimate the model parameters. [Rouam *et al.* (2011)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B35) considered the special case obtained by setting $\boldsymbol{β} = 0$ and proposed a pseudo-*R*<sup>2</sup> measure for genomic feature selection. In this article, we refer to this special case as the CH model.

### 2.2 The proportional odds model and its generalization

The proportional odds (PO) model is an alternative to the PH model, and does not require the assumption of PH. It allows some forms of NPH and, instead, assumes that the effect of covariates will proportionately increase or decrease the odds of dying or recurrence at time *t* ([Bennett, 1983](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B6)). The PO model is given by

$$
\frac{\left. 1 - S(t \middle| \mathbf{z}) \right.}{\left. S(t \middle| \mathbf{z}) \right.} = \frac{1 - S_{o}(t)}{S_{o}(t)}\text{exp}(\boldsymbol{β}'\mathbf{z}),
$$

(3)

where $S_{o}(t)$ and $\psi_{0}(t) = \frac{1 - S_{o}(t)}{S_{o}(t)}$ are the baseline survival and odds functions, respectively, at time *t*. The multiplier $\text{exp}(\boldsymbol{β}'\mathbf{z})$ quantifies the amount of proportionate increase or decrease in the odds associated with covariate **z**. A semi-parametric generalization of the PO model can be specified as

$$
\frac{\left. 1 - S(t \middle| \mathbf{z}) \right.}{\left. S(t \middle| \mathbf{z}) \right.} = \left\lbrack \frac{1 - S_{0}(t)}{S_{0}(t)} \right\rbrack^{\ {}\text{exp}(\boldsymbol{γ}'\mathbf{z})}\ {}\text{exp}(\boldsymbol{β}'\mathbf{z}),
$$

(4)

where $\boldsymbol{γ} = 0$ results in the PO model. This model allows for both CH and crossing odds (CO). Later, we consider the special case where $\boldsymbol{γ} = \boldsymbol{β}$ and refer to it as the CO model.

### 2.3 Yang–Prentice model

[Yang and Prentice (2005](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B51)) proposed the Yang–Prentice (YP) model as a generalization of both the PH and PO models. Its survival function is given by

$$
\left. S(t \middle| \mathbf{z}) = \left(\frac{S_{0}(t)\ {}\text{exp}(\gamma'\mathbf{z})}{\ {}\text{exp}(\beta'\mathbf{z}) - S_{0}(t)\ {}\text{exp}(\beta'\mathbf{z}) + S_{0}(t)\ {}\text{exp}(\gamma'\mathbf{z})} \right)^{\ {}\text{exp}(\gamma'\mathbf{z})}. \right.
$$

(5)

Note that when $\boldsymbol{γ} = \boldsymbol{β}$, it becomes the PH model, and when $\boldsymbol{γ} = 0$, it becomes the PO model. Thus, it is a versatile and useful model that encompasses both the PH and PO models, as well as a host of other models, and allows for time-varying hazards.

### 2.4 Existing methods for feature selection

Few specific methods are currently available in the literature for the purpose of feature selection when the PH assumption is violated. [Dunkler *et al.* (2010)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15) proposed concordance regression (CON), using a generalized concordance probability as a measure of the effect size, to select genes in microarray studies that are related to survival irrespective of the type of hazard. The basic concordance probability is $c = P(T_{1} < T_{0})$, where *T*<sub>1</sub> is a randomly chosen survival time from group 1 and *T*<sub>0</sub> is a randomly chosen survival time from group 0, and is independent of the PH assumption. This is generalized to continuous data which has the form $c' = \frac{\ {}\text{exp}(\gamma)}{1 + \text{exp}(\gamma)}$, where *γ* are the log odds that the survival time decreases if the gene expression is doubled. Genes are ranked based on the absolute effect size estimate $\left. \hat{c}'_{+} = 0.5 + \middle| \hat{c}' - 0.5 \right|$. Using simulated and microarray data, [Dunkler *et al.* (2010)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15) showed that when some genes showed a time-dependent effect on survival, CON produced the least biased and most stable estimates compared to methods based on Cox regression. [Rouam *et al.* (2010](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B34), [2011](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B35)) developed pseudo-*R*<sup>2</sup> measures for genomic feature selection based on the PH and CH models which rely on the partial likelihood of the respective model.

## 3 Motivating examples

We motivate our problem using five datasets from large-scale studies in cancer utilizing a variety of high-throughput genomic technologies. Datasets 1 and 2 consist of DNA methylation and microRNA expression profiles, respectively, measured on glioblastoma samples while dataset 3 consists of digital gene expression profiles obtained using RNA sequencing from subjects with head and neck squamous cell carcinoma (HNSCC) \[The Cancer Genome Atlas (TCGA), [http://cancergenome.nih.gov](http://cancergenome.nih.gov)\]. Datasets 4 and 5 consist of gene expression data obtained using Affymetrix and HG 1.ST microarrays, respectively, from patients with ovarian and oral cancer (Tothill et al., 2008; [Saintigny *et al.*, 2011](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B38)). Raw data were pre-processed using standard methods for each dataset as described in the [Supplementary Section 8.1](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108), and relevant characteristics of these datasets are displayed in [Tables 1](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T1) and [2](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T2). We describe a comprehensive analysis of these datasets using the PH, PO and YP models to test for the goodness-of-fit (GOF) of each model using the methods outlined in [Grambsch and Therneau (1994)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B19), [Martinussen and Scheike (2006)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B27) and [Yang and Zhao (2012)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B52), respectively (see [Supplementary Section 8.3](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108), for details on this analysis and GOF tests). All analyses were performed at the genomic feature level, the purpose of which is to identify features that exhibit some form of NPH and to demonstrate the need for alternatives to the PH model. Wherever possible, clinical covariates such as age at diagnosis and stage of cancer were adjusted for in the analysis (datasets 3–5, [Table 1](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T1)). The currently available method for the YP model is only capable of handling a single dichotomized covariate ([Yang and Prentice, 2005](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B51)), and, hence, we utilized dichotomized genomic features and did not adjust for age and stage in analyses reported in [Table 2](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T2). Thus, the PH, PO and YP model fits in [Table 2](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T2) utilize only dichotomized features. The *q*-value approach was employed to estimate the false discovery rate (FDR) and to evaluate the effect of testing multiple hypotheses ([Storey and Tibshirani, 2003](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B44)). In summary, GOF results based on quantitative features for the PH and PO models ([Table 1](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T1)) and dichotomized features for the PH, PO and YP models ([Table 2](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T2)) are presented. All resulted reported are based on *p*-value $\leq 0.05$ and cases that satisfy *q*-value $\leq 0.25$ at this threshold are indicated in the footnotes. It should be noted that different GOF tests cannot be directly compared with each other but their intended purpose is as stated above.

**Table 1**

Summary of model fits: quantitative features.

| Dataset           | 1                  | 2                  | 3                  | 4                  | 5                  |
| ----------------- | ------------------ | ------------------ | ------------------ | ------------------ | ------------------ |
| *p*               | 9452               | 454                | 19 341             | 24 739             | 12 776             |
| *n*               | 280                | 416                | 221                | 276                | 86                 |
| % Censored        | 26                 | 19                 | 62                 | 32                 | 59                 |
| A: lack of PH fit | 217                | 130                | 752                | 3881               | 1810               |
| (%)               | (2)                | (29)<sup>*a*</sup> | (4)                | (16)<sup>*a*</sup> | (14)<sup>*a*</sup> |
| B: good PO fit    | 8708               | 385                | 17 349             | 22 424             | 11 544             |
| (%)               | (92)<sup>*a*</sup> | (85)<sup>*a*</sup> | (90)<sup>*a*</sup> | (91)<sup>*a*</sup> | (90)<sup>*a*</sup> |
| A $\cap$ B        | 170                | 85                 | 288                | 2513               | 947                |
| A $\cap$ B′       | 47                 | 45                 | 464                | 1368               | 863                |

**Table 2**

Summary of model fits: dichotomized features

| Dataset                | 1                | 2                | 3         | 4                | 5                |
| ---------------------- | ---------------- | ---------------- | --------- | ---------------- | ---------------- |
| A: lack of PH fit      | 941              | 82               | 934       | 3366             | 1294             |
| (%)                    | (10)<sup>a</sup> | (18)<sup>a</sup> | (5)       | (14)<sup>a</sup> | (10)             |
| B: good PO fit         | 8880             | 426              | 17 743    | 22 628           | 11 755           |
| (%)                    | (94)             | (94)<sup>a</sup> | (92)      | (91)             | (92)<sup>a</sup> |
| C: good YP fit         | 9038             | 441              | 18 614    | 22 796           | 11 609           |
| (%)                    | (96)             | (97)             | (96)      | (92)             | (91)             |
| A $\cap$ B             | 854              | 72               | 471       | 2325             | 598              |
| A $\cap$ C             | 896              | 80               | 879       | 3051             | 1045             |
| A $\cap$ B′ ($\cap$ C) | 87 (82)          | 10 (9)           | 463 (428) | 1041 (926)       | 696 (537)        |

The following notations apply to Tables 1 and 2: *p* = Number of features; *n* = Number of observations; all results based on $p \leq 0.05$; *a*: $q \leq 0.25$ (at *p* = 0.05); A and B′ denote, respectively, subsets of features for which PH and PO does not fit; B and C denote, respectively, subsets of features for which PO and YP fits.

The results shown in [Tables 1](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T1) and [2](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T2) motivate the development of methods based on the PO and YP models because of their ability to fit not only a large number of genomic features in general, but specifically features for which the PH assumption is violated. These models provide flexible alternatives for handling various forms of NPH for quantitative as well as dichotomized features. Further details are provided in [Supplementary Section 8.3](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108).

## 4 Proposed methods for feature selection and ranking

In Section 3, we demonstrated the need for alternative methods to the PH model that can handle various types of NPH. We also showed in [Tables 1](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T1) and [2](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T2) that there are many features for which the PH model does not fit but the PO or YP model does; and for some features, we observed that both the PH and PO models do not fit thereby suggesting the need for more complex models such as the YP or CO. In this section, we construct several marginal screening approaches based on the PO, CO and YP models. First, we adopt an information-theoretic approach and develop a test for genomic feature effect under the YP model using Kullback–Leibler (KL) information divergence. This approach includes tests as well as *R*<sup>2</sup> measures for its two important special cases—the PO and PH models. Following this, we propose a unified framework to compute pseudo-*R*<sup>2</sup> measures for a wide range of survival models that allow different types of NPH. It includes the PH, CH, PO and CO models and generalizes prior work ([Rouam *et al.*, 2010](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B34), [2011](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B35)). The utility of these methods is demonstrated using simulated and real-life genomic datasets and by comparison to existing methods.

### 4.1 Methods based on information divergence

#### 4.1.1 Test for genomic feature effect under the YP model

Within the framework of the YP model, we would like to test the null hypothesis $\left. H_{0}:\Lambda(t \middle| z) = \Lambda_{0}(t) \right.$ against the alternative $\left. H_{1}:\Lambda(t \middle| z) = {\int\limits_{0}^{t}\lambda}(t \middle| z)\mathrm{d}t \right.$, where $\left. \lambda(t \middle| z) = - \frac{\left. \mathrm{d}\ {}\text{log}(S(t \middle| z)) \right.}{\mathrm{d}t} \right.$ from [equation (5)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e5). These hypotheses can be rewritten as $H_{0}:\beta = 0\ {}\ {}\text{and}\ {}\ {}\gamma = 0\ {}\ {}\ {}\text{vs}.\ {}\ {}\mathrm{H}_{1}:\beta \neq 0\ {}\ {}\ {}\text{or}\ {}\ {}\gamma \neq 0$, i.e., we are interested in testing whether a particular genomic feature has an effect on survival time according to the YP model. To this end, we utilize KL information divergence and construct a test statistic. Let $f_{0}(t)$ and $\left. f(t \middle| z) \right.$ denote the densities of *T* under *H*<sub>0</sub> and *H*<sub>1</sub>, respectively, and let *F*<sub>0</sub> and *F* be the corresponding distribution functions. Then KL information divergence is defined as

$$
\left. I(F_{0}:F \middle| z) = {\int\limits_{0}^{\infty}f_{0}}(t)\ {}\text{log}\ {}{\{\frac{f_{0}(t)}{\left. f(t \middle| z) \right.}\}}\mathrm{d}t, \right.
$$

(6)

and is the directed divergence that measures the discrepancy between *F*<sub>0</sub> and *F*. [Equation (6)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e6) quantifies the divergence between the null and alternative hypotheses and can be viewed as a weighted log-likelihood ratio, i.e., $I(F_{0}:F) = E_{f_{0}}\left({\text{log}\ {}{\{\frac{f_{0}(t)}{\left. f(t \middle| z) \right.}\}}} \right)$. Feature-specific KL information divergence for the YP model has the form

$$
\begin{matrix} \left. I_{\text{YP}}(F_{0}:F \middle| z) = \frac{\ {}\text{exp}(\beta z)\left\lbrack {\beta z\ {}\text{exp}(\gamma z) - \gamma z - 2} \right\rbrack}{\ {}\text{exp}(\beta z) - \text{exp}(\gamma z)} - \right. \\ {\frac{\ {}\text{exp}(\gamma z)\left\lbrack {\gamma z\ {}\text{exp}(\beta z) - \beta z - 2} \right\rbrack}{\ {}\text{exp}(\beta z) - \text{exp}(\gamma z)}.} \end{matrix}
$$

(7)

which we denote by $I_{\text{YP}}(\beta,\gamma;z)$. Let *z<sub>ij</sub>* represent the measurement for individual *i* and feature *j*, where $i = 1,\ldots,n$ and $j = 1,\ldots,p$. We estimate this measure by replacing *β* and *γ* with $\hat{\beta}$ and $\hat{\gamma}$, the pseudo maximum likelihood estimates obtained using the approach in [Yang and Prentice (2005](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B51)), and by summing over the *n* individuals in a study. Thus, we obtain the following estimator of $I_{\text{YP}}^{j}$ for feature *j*,

$$
{\hat{I}}_{\text{YP}}^{j} = \sum\limits_{i = 1}^{n}I_{\text{YP}}(\hat{\beta},\hat{\gamma};z_{ij})
$$

(8)

From Theorem 1 (see [Supplementary Section 9.1](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108) for details on *I*<sub>YP</sub>), it can be seen that ${\hat{I}}_{\text{YP}}$ is a maximum likelihood estimator and is asymptotically normal with mean $I_{\text{YP}}$. Despite the complexity of the YP model, ${\hat{I}}_{\text{YP}}$ has the computational advantage of not requiring an estimate of the baseline. In addition, it combines feature effects quantified by the two model parameters *β* and *γ* into a single measure and provides a simpler interpretation of feature effect. However, a practical limitation of the currently available estimation method for this model is that it requires dichotomized features ([Yang and Prentice, 2005](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B51)). Therefore, we propose ${\hat{I}}_{\text{YP}}$ as a measure for ranking feature effect. In our applications, we compute ${\hat{I}}_{\text{YP}}$ using $\hat{\beta}$ and $\hat{\gamma}$ obtained by fitting the YP model to features dichotomized by the median.

#### 4.1.2 Tests for genomic feature effect under the PO and PH models

As outlined earlier, the YP model contains the PO and PH models as special cases. In [equation (5)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e5), setting $\gamma = \beta$ results in the PH model and setting *γ* = 0 results in the PO model. In each model there is a single parameter *β* and we are interested in evaluating feature effect under the respective model by testing the null hypothesis $H_{0}:\beta = 0$ against the alternative $H_{1}:\beta \neq 0$. The test statistic for feature *j* under the PO model is obtained by setting *γ* = 0 in [equation (7)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e7) and using [equation (8)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e8) which simplifies to

$$
{\hat{I}}_{\text{PO}}^{j} = \sum\limits_{i = 1}^{n}\frac{\hat{\beta}z_{ij}\ {}\text{exp}(\hat{\beta}z_{ij}) - 2\ {}\text{exp}(\hat{\beta}z_{ij}) + \hat{\beta}z_{ij} + 2}{\ {}\text{exp}(\hat{\beta}z_{ij}) - 1},
$$

(9)

where $\hat{\beta}$ is the modified partial likelihood estimator ([Martinussen and Scheike, 2006](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B27)). From Theorem 2 (see [Supplementary Section 9.2](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108) for details on *I*<sub>PO</sub>), it can be seen that ${\hat{I}}_{\text{PO}}$ is a maximum likelihood estimator and is asymptotically normal with mean *I*<sub>PO</sub>. The variance of ${\hat{I}}_{\text{PO}}$ can be estimated using the delta method and Taylor series expansion as

$$
\text{Var}({\hat{I}}_{\text{PO}}) \approx \sum\limits_{i = 1}^{n}{\sum\limits_{i' = 1}^{n}\frac{1}{18}}z_{i}^{2}z_{i'}^{2}\sigma^{4},
$$

(10)

where *σ* is the variance under *H*<sub>0</sub>. Using equation (10), we can reject *H*<sub>0</sub> if

$$
{\hat{\chi}}_{\text{PO}}^{2} = \frac{{\hat{I}}_{\text{PO}}^{2}}{\hat{\text{Var}}({\hat{I}}_{\text{PO}})} > \chi_{1}^{2}.
$$

(11)

The test statistic for feature *j* under the PH model, ${\hat{I}}_{\text{PH}}$, is obtained in the limit as $\left. \gamma\rightarrow\beta \right.$ in [equation (7)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e7) resulting in a test similar to that outlined above for the PO model. However, it would potentially over- or under-estimate feature effects when the PH assumption is violated. In that regard, the proposed methods based on YP and PO models benefit from the simplicity of this approach while addressing the issue of NPH. Furthermore, our prior studies of information divergence measures for the PH and generalized CH ([equation (2)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e2)) models indicate that the proposed methods will have good small sample performance in terms of power and consistency ([Devarajan and Ebrahimi, 2002](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B11), [2009](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B12)).

#### 4.1.3 Feature ranking and selection

Since $\hat{I}$ quantifies the effect of a genomic feature according to the particular model of interest, it can be directly used to serve as a measure for feature ranking. Both ${\hat{I}}_{\text{PO}}$ and ${\hat{I}}_{\text{YP}}$ can be calculated for each feature in a dataset where a higher $\hat{I}$ indicates a larger effect on survival based on the particular model chosen. Similarly, the test statistic in [equation (11)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e11) based on the PO model can be used to compute a *p*-value for each feature and features can be selected by controlling the FDR, at a pre-determined level such as 5% ([Benjamini and Hochberg, 1995](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B5)). A similar approach can be used for feature selection and ranking using ${\hat{I}}_{\text{PH}}$ under the PH model. It is straightforward to account for potential confounders (such as age and stage of disease) by utilizing the model parameter estimate from the adjusted model in the computation of ${\hat{I}}_{\text{PO}}$ and ${\hat{I}}_{\text{PH}}$ and their respective test statistics. Multiple GOF tests at the feature level to determine which measure to use would have implications on the Type I Error and would miss features with small to moderate effects; however, since the PO accommodates forms of NPH while also allowing PH under certain conditions, a practical strategy would be to use ${\hat{I}}_{\text{PO}}$ and ${\hat{\chi}}_{\text{PO}}^{2}$. An added benefit is that these methods can handle quantitative or dichotomized features as well as account for confounders.

### 4.2 Measures of explained randomness

We provide a brief overview of existing measures of explained randomness (ER), explained variation (EV) and predictive accuracy (PA) for censored survival data. While most of the measures require the PH assumption to hold, there are a few measures that are relevant to other survival models or do not assume a specific working model. A comprehensive review on this topic is provided in Choodari-Oskooei *et al.* ([2012a](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B8),[b](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B9)). Several *R*<sup>2</sup> measures of ER for the PH model have been developed based on the likelihood ratio (LR), $\text{log}\ {}\frac{L(\hat{\beta})}{L(0)}$, where *L*(0) and $L(\hat{\beta})$ denote the partial likelihood for the PH model under the null and alternative hypotheses, respectively, and $\hat{\beta}$ is the maximum partial likelihood estimator of *β*. For example, Allison’s index ([Allison, 1995](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B1)) has the form $R_{\text{LR},A}^{2} = 1 - \text{exp}\ {}\left({- \frac{2}{N}\left\lbrack {\text{log}\ {}\frac{L(\hat{\beta})}{L(0)}} \right\rbrack} \right)$ where *N* is the number of subjects. [O’Quigley *et al.* (2005)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B30) proposed a modified version of $R_{\text{LR},A}^{2}$ where *N* is replaced by *k*, the number of failures, which is an approximation of the measure in [Xu and O’Quigley (1999)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B49). It is less sensitive to censoring which is beneficial in our application due to the observed high fraction of censored observations and is given by $R_{\text{LR}}^{2} = 1 - \text{exp}\ {}\left({- \frac{2}{k}\left\lbrack {\text{log}\ {}\frac{L(\hat{\beta})}{L(0)}} \right\rbrack} \right)$. Another modified version of $R_{\text{LR},A}^{2}$ was proposed by [Nagelkerke (1991)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B28) and has the form $R_{\text{LR},N}^{2} = \frac{R_{\text{LR},A}^{2}}{R_{\text{max}}^{2}}$ where $R_{\text{max}}^{2} = 1 - \text{exp}\ {}\left({\frac{2}{N}\text{log}\ {}L(0)} \right)$. [Kent and O’Quigley (1988)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B22), [O’Quigley and Flandre (1994)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B29) and [Royston (2006)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B36) defined measures of EV for the PH model while [Royston and Sauerbrei (2004)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B37) proposed similar measures for PH, PO and lognormal models. [Schemper and Henderson (2000)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B39) developed a measure of PA, $R_{\text{SH}}^{2}$, based on absolute deviation of prediction under the PH assumption. [Graf *et al.* (1999)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B18) proposed a model independent measure of PA, $R_{G}^{2}$, based on the mean squared error of prediction by weighted averages of time-dependent residuals, and [Gerds and Schumacher (2006)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B17) extended it using regression models for the censoring distribution. $R_{G}^{2}$ can be used for both PH and PO models.

#### 4.2.1 *R*<sup>2</sup> measures based on information divergence

We utilize tests for genomic feature effect proposed in Section 4.1.2 to develop *R*<sup>2</sup> measures, that quantify ER, for the PO and PH models. These indices take values on the $\lbrack 0,1\rbrack$ scale and are easy to interpret. From [equation (7)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e7), feature-specific KL information divergence for the PO model can be obtained by setting *γ* = 0 and expressed as

$$
\left. I_{\text{PO}}(F_{0}:F \middle| z) = \beta z - 2 + \frac{2\beta z}{\ {}\text{exp}(\beta z) - 1}, \right.
$$

(12)

where *z* represents the feature. Similarly, feature-specific KL information divergence for the PH model can be written as

$$
\left. I_{\text{PH}}(F_{0}:F \middle| z) = \text{exp}(\beta z) - \beta z - 1, \right.
$$

(13)

which is obtained in the limit as $\left. \gamma\rightarrow\beta \right.$ in [equation (7)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e7). In Sections 4.1.1 and 4.1.2, we derived tests for feature effect in the YP, PO and PH models using the respective $\hat{I}$ by summing over *n* individuals in a dataset. This approach accounts for the feature measurement of each individual in the study. Here, we propose an alternative, but more robust, approach by integrating over the covariate distribution; in this case, the distribution of feature measurements. A normalizing transformation stabilizes the variance and can be applied to a variety of large-scale genomic data for this purpose. Examples include the logarithmic transformation for mRNA and miRNA gene expression, the $\text{log}(x + 1)$ transformation for digital gene expression and the logit transformation for DNA methylation (measured using beta values) while copy number variation is expressed as log-ratios. These transformations are described in [Smyth (2004)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B41), [Irizarry *et al.* (2003)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B20), [Du *et al.* (2010)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B14), [Ritchie *et al.* (2015)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B33) and [Wineinger *et al.* (2008)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B48). In addition, if we standardize (the measurements for) each feature to have zero mean and unit standard deviation, then $Z \equiv z_{ij}\overset{\text{iid}}{\sim}$ Normal(0, 1), where $i = 1,\ldots,n$ and $j = 1,\ldots,p$. We define $\tilde{I}$ as the expectation of $I(F_{0}:F)$ with respect to the marginal distribution of *Z*,

$$
\left. \tilde{I} = \mathbf{E}_{Z}\lbrack I(F_{0}:F)\rbrack = {\int_{- \infty}^{\infty}I}(F_{0}:F \middle| z)\phi_{Z}(z)\mathrm{d}z, \right.
$$

(14)

where $\phi_{Z}(z)$ is the standard normal density. $\tilde{I}$ is computed for the PO and PH models using $\left. I(F_{0}:F \middle| z) \right.$ in [equations (12)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e12) and [(13)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e13), respectively. An *R*<sup>2</sup>-type measure is then defined as $R_{\tilde{I}}^{2} = 1 - \exp (- 2\hat{\tilde{I}})$ ([Soofi *et al.*, 1995](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B42)). For the PO model, ${\tilde{I}}_{\text{PO}}$ is calculated using Taylor series expansion as

$$
{\tilde{I}}_{\text{PO}} = {\int_{- \infty}^{\infty}I_{PO}}(\beta;z)\phi_{Z}(z)\mathrm{d}z \approx \frac{1}{6}\beta^{2},
$$

(15)

and, hence, $R_{{\tilde{I}}_{\text{PO}}}^{2} = 1 - \text{exp}(- 2{\hat{\tilde{I}}}_{\text{PO}}) = 1 - \text{exp}(- \frac{1}{3}{\hat{\beta}}^{2})$, where $\hat{\beta}$ is the modified partial likelihood estimator of *β* in the PO model obtained using the standardized feature ([Martinussen and Scheike, 2006](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B27)). For the PH model, we calculate $\tilde{I}$ directly using *I*<sub>PH</sub> as

$$
{\tilde{I}}_{\text{PH}} = {\int_{- \infty}^{\infty}I_{\text{PH}}}(\beta;z)\phi_{Z}(z)\text{dz} = \text{exp}\ {}\left({\frac{1}{2}\beta^{2}} \right) - 1.
$$

(16)

Hence, $R_{{\tilde{I}}_{\text{PH}}}^{2} = 1 - \text{exp}(- 2{\hat{\tilde{I}}}_{\text{PH}})$, where $\hat{\beta}$ is the partial likelihood estimator of *β* in the PH model obtained using the standardized feature ([Cox, 1972](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B10)). Details regarding the derivation of ${\tilde{I}}_{\text{PO}}$ and ${\tilde{I}}_{\text{PH}}$ are provided in [Supplementary Section 9.3](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108). Both $R_{{\tilde{I}}_{\text{PO}}}^{2}$ and $R_{{\tilde{I}}_{\text{PH}}}^{2}$ can be easily seen to fall in the $\lbrack 0,1\rbrack$ range and can be used for feature ranking and selection where genomic features with larger *R*<sup>2</sup> values can be interpreted as exhibiting larger effects on survival under the respective models. These measures have an information-theoretic foundation and are easy to compute; from [equations (15)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e15) and [(16)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e16), we observe that both measures are simple functions of the respective model parameter *β* which contains the required information if features can be normalized to follow the standard normal model.

#### 4.2.2 *R*<sup>2</sup> measures based on the LR

We propose three different *R*<sup>2</sup> measures of ER for the PO model based on LR, $\text{log}\ {}\frac{L(\hat{\beta})}{L(0)}$, where *L*(0) and $L(\hat{\beta})$ denote the modified partial likelihood for the PO model under the null and alternative hypotheses, respectively, and the parameter *β* is estimated using the approach outlined in [Martinussen and Scheike (2006)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B27) (see [Supplementary Section 9.4](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108) for the modified partial likelihood). These measures parallel corresponding *R*<sup>2</sup> measures for the PH model—$R_{\text{LR},A}^{2},\ {}R_{\text{LR}}^{2}$ and $R_{\text{LR},N}^{2}$ described in [ Section 4.2](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108)—and can be interpreted as the proportion of ER by the PO model.

### 4.3 A generalized pseudo-*R*<sup>2</sup> index

We develop pseudo-*R*<sup>2</sup> measures for the PO and CO models, denoted by $R_{\text{PO}}^{2}$ and $R_{\text{CO}}^{2}$, as well as a generalized pseudo-*R*<sup>2</sup> index that embeds such measures for the PH, CH, PO and CO models. The proposed approach utilizes the partial likelihood of the respective models and does not require an estimate of the parameter *β* in these models. It generalizes the work of [Rouam *et al.* (2010](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B34), [2011](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B35)) where measures for the PH and CH models, which we denote by $R_{\text{PH}}^{2}$ and $R_{\text{CH}}^{2}$, respectively, were proposed. These pseudo-*R*<sup>2</sup> measures can be interpreted in terms of the difference in the values of a genomic feature between subjects experiencing and not experiencing the event of interest, and can be used as tools for feature ranking and selection under a variety of scenarios involving NPH. An obvious disadvantage of $R_{\text{PH}}^{2}$ is that it is based on the PH model. In the CH model, the HR between two individuals with feature values *z* and $z^{*}$ cross over time ([Rouam *et al.*, 2011](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B35)). Thus, while $R_{\text{CH}}^{2}$ does address the inherent problem with $R_{\text{PH}}^{2}$, it forces CH. On the other hand, the PO model is more generally applicable to the variety of hazard structures observed in genomic data as seen in [Tables 1](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T1) and [2](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T2). The CO model generalizes the PO model in the same manner as the CH model generalizes the PH model and, thus, has a more versatile form. For our purposes, we will use the special case $\gamma = \beta$ in [equation (4)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e4). Hence, the measures $R_{\text{PO}}^{2}$ and $R_{\text{CO}}^{2}$ based on these models offer significant advantages and flexibility that is not afforded by currently available measures.

The generalized pseudo-*R*<sup>2</sup> index can then be expressed as $R^{2} = \frac{1}{k}\frac{\left({\sum\limits_{i = 1}^{n}{\hat{W}}_{i}} \right)^{2}}{\sum\limits_{i = 1}^{n}{\hat{W}}_{i}^{2}}$, where $\hat{W_{i}} = \delta_{i}\hat{w}(t_{i})\left({z_{i} - \frac{\sum\limits_{j = 1}^{n}Y_{j}(t_{i})z_{j}}{\sum\limits_{j = 1}^{n}Y_{j}(t_{i})}} \right) -$ $\sum\limits_{j = 1}^{n}\frac{\delta_{j}\hat{w}(t_{j})Y_{i}(t_{j})}{\sum\limits_{r = 1}^{n}Y_{r}(t_{j})}\left({z_{i} - \frac{\sum\limits_{r = 1}^{n}Y_{r}(t_{j})z_{r}}{\sum\limits_{r = 1}^{n}Y_{r}(t_{j})}} \right)$, *z<sub>i</sub>* is the value of a given feature for subject *i*, *k* is the number of uncensored failure times and $\overline{Y} = \sum\limits_{j = 1}^{n}Y_{j}$ is the number of subjects at risk at time *t<sub>i</sub>*. This index can be seen as the robust score statistic divided by the number of distinct uncensored failure times, a quantity that falls between 0 and 1 and can be interpreted in terms of the percentage of separability between subjects experiencing and not experiencing the event in relation to the value of a genomic feature. Thus, *R*<sup>2</sup> indices corresponding to the PH, CH, PO and CO models based on model-specific choice of the weight, *w*(*t*), determined by the respective partial likelihood can be obtained. The estimated weight, $\hat{w}(t)$, for each special case is shown in [Supplementary Table 6](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108) and [Supplementary Section 9.4](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108), and can be interpreted as the derivative of the log HR for the corresponding model with respect to the predictor η=βz evaluated at η = 0. In [Supplementary Table 6](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108), $\Lambda_{0}(t)$ is estimated by the left-continuous version of Nelson’s estimator and $S_{0}(t)$ is estimated using the Kaplan–Meier estimator. We note that $R_{\text{PH}}^{2}$ and $R_{\text{CH}}^{2}$ are the measures described in [Rouam *et al.* (2010](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B34), [2011](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B35)) while $R_{\text{PO}}^{2}$ and $R_{\text{CO}}^{2}$ are our newly proposed measures that allow for various types of NPH as well as PH. In order to avoid numerical issues, we applied empirical corrections in the computation of $R_{\text{CH}}^{2}$ (which we refer to as $R_{\widetilde{\text{CH}}}^{2}$ henceforth) and $R_{\text{CO}}^{2}$ (see [Supplementary Section 9.4](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108) for details).

## 5 Application to simulated data

In this section, we evaluate our newly proposed ranking methods, ${\hat{I}}_{\text{PO}},\ {}{\hat{I}}_{\text{YP}},\ {}R_{{\tilde{I}}_{\text{PO}}}^{2},\ {}R_{{\tilde{I}}_{\text{PH}}}^{2},\ {}R_{\text{PO}}^{2},\ {}R_{\text{CO}}^{2},\ {}R_{\widetilde{\text{CH}}}^{2}$ and $R_{\text{LR}}^{2}$ using simulated datasets under a variety of scenarios and compare their performance to existing methods, $R_{\text{PH}}^{2},\ {}R_{\text{CH}}^{2}$ and ${\hat{c'}}_{+}$ ([Dunkler *et al.*, 2010](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15); [Rouam *et al.*, 2010](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B34), [2011](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B35)) and measures of PA, $R_{G}^{2}$ and $R_{\text{SH}}^{2}$, described in Section 4.2. The goal of this study is to assess the performance of these methods in selecting features that are truly associated with survival in the high-dimensional setting.

### 5.1 Simulation schemes

We considered two different simulation schemes to generate artificial survival and genomic datasets based on the approach outlined in [Dunkler *et al.* (2010)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15). In order to account for various types of hazards, survival times $Y_{i},i = 1,\ldots,n$, were generated from each of five different models specified as follows: standard log-normal LN (*μ* = 0, *σ* = 1); log-logistic LL1 ($\alpha_{1} = 2,\lambda_{1} = 2,\lambda_{2} = 4$) and LL2 ($\alpha_{1} = 3,\alpha_{2} = 4,\lambda_{1} = 1,\lambda_{2} = 2$); and Weibull W1 ($\alpha_{1} = 1,\lambda_{1} = \frac{1}{2}$) and W2 ($\alpha_{1} = 3,\alpha_{2} = 2,\lambda_{1} = 1,\lambda_{2} = \frac{1}{2}$), where LL1 and W1 refer to the respective models where the shape parameters are the same but the scale parameters differ, and LL2 and W2 refer to the respective models where both the shape and scale parameters differ. In the LN model, *μ* and *σ* are the location and scale parameters, respectively. We use a more informed approach that is broader in scope compared to that of [Dunkler *et al.* (2010)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15), who only considered W1 in their simulations. Here, LN, LL2 and W2 cases are of particular interest because of their ability to simulate CH. To simulate censoring, we drew random samples with uniform follow-up times *C* from $U(0,\tau)$ and defined the observed survival time as $T = \min (Y,C)$ with censoring indicator $\delta = I(T = Y)$. We chose *τ* to get censoring proportions of 0, 33 and 67%. For each model, we simulated censored survival times and genomic data for *N* = 200 subjects and *p* = 5000 mock features that are linked to survival time based on the logarithm of the HR $(\text{HR}(t))$, $\beta_{g}(t) = \beta_{0}\ {}\text{log}(\text{HR}(t))$. Genomic data were generated from the standard normal model which covers a variety of features seen in large-scale genomic studies. Following [Klein and Moeschberger (2003)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B23), $\text{log}(\text{HR}(t))$ was calculated based on the respective model of interest. For LN, we used $\beta_{g}(t) = \beta_{0}(t^{2} - 1)$ to simulate CH similar to what was done in [Dunkler *et al.* (2010)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15). Then, *β*<sub>0</sub> was chosen so that only the first 400 features were assumed to have an effect on survival time, with 200 having a large effect and 200 having a small effect. In Scheme 1, we adopt a univariate approach where each feature is separately linked to survival, and in Scheme 2, we adopt a multivariate approach that incorporates correlations between features. Under each scenario, 200 datasets were generated and the ranking methods were assessed using mean AUC (area under the receiver operating characteristic curve) and Youden index (Youden, 1950). More details can be found in [Dunkler *et al.* (2010)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15) and [Supplementary Section 10](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108).

### 5.2 Simulation results

Overall, under different data generating models and censoring proportions, the proposed methods outperformed and, in some cases, performed as well as existing methods. In most cases, we noticed some form of improvement. Selected results under different NPH model assumptions are highlighted in [Table 3](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T3) while detailed simulation results under various scenarios outlined above are provided in [Supplementary Sections 10.3, 10.4 and Tables 7–11](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108). Since $R_{\text{LR},A}^{2},\ {}R_{\text{LR}}^{2}$, and $R_{\text{LR},N}^{2}$ resulted in the same feature rankings, we only report results for $R_{\text{LR}}^{2}$. Our PO model-based methods (all *R*<sup>2</sup> measures and ${\hat{I}}_{\text{PO}}$) performed strongly overall and ${\hat{I}}_{\text{YP}}$ performed particularly well for lower censoring (0% and 33%). $R_{\text{CO}}^{2}$ outperformed $R_{\text{CH}}^{2}$ in many cases where NPH was present, across censoring levels and simulations schemes; but it is important to note that our modified version, $R_{\widetilde{\text{CH}}}^{2}$, performed better than $R_{\text{CH}}^{2}$ in most cases and similarly to it in other cases. Overall, depending on the simulation scheme and type of NPH present, we can identify the benefits of utilizing each of our measures. Most importantly, the proposed feature selection methods are more flexible and generalize existing methods.

**Table 3**

Comparison of methods (AUC): simulation schemes 1 and 2.

<table>
<thead>
<tr><th>Censoring</th><th colspan="3">Scheme 1, 33%</th><th colspan="3">Scheme 1, 67%</th><th colspan="3">Scheme 2, 33%</th><th colspan="3">Scheme 2, 67%</th></tr>
<tr><th>Measure</th><th>LN</th><th>LL2</th><th>W2</th><th>LN</th><th>LL2</th><th>W2</th><th>LN</th><th>LL2</th><th>W2</th><th>LN</th><th>LL2</th><th>W2</th></tr>
</thead>
<tbody>
<tr><td><em>I</em> <sub>PO</sub></td><td>0.89</td><td>0.77</td><td>1.00</td><td>0.93</td><td>0.81</td><td>0.95</td><td>0.87</td><td>0.62</td><td>0.90</td><td>0.89</td><td>0.80</td><td>0.86</td></tr>
<tr><td><em>I</em> <sub>YP</sub></td><td>0.96</td><td>0.75</td><td>1.00</td><td>0.83</td><td>0.58</td><td>0.93</td><td>0.84</td><td>0.82</td><td>0.86</td><td>0.69</td><td>0.68</td><td>0.68</td></tr>
<tr><td>$\hat{c}'_{+}$</td><td>0.82</td><td>0.71</td><td>1.00</td><td>0.88</td><td>0.71</td><td>0.98</td><td>0.80</td><td>0.50</td><td>0.90</td><td>0.84</td><td>0.53</td><td>0.87</td></tr>
<tr><td>$R_{{\tilde{I}}_{\text{PO}}}^{2}$</td><td>0.88</td><td>0.78</td><td>1.00</td><td>0.93</td><td>0.81</td><td>0.95</td><td>0.86</td><td>0.64</td><td>0.90</td><td>0.88</td><td>0.80</td><td>0.89</td></tr>
<tr><td>$R_{\text{PO}}^{2}$</td><td>0.89</td><td>0.77</td><td>0.99</td><td>0.93</td><td>0.81</td><td>0.95</td><td>0.87</td><td>0.63</td><td>0.89</td><td>0.89</td><td>0.81</td><td>0.84</td></tr>
<tr><td>$R_{\text{CO}}^{2}$</td><td>0.82</td><td>0.80</td><td>0.87</td><td>0.68</td><td>0.74</td><td>0.89</td><td>0.59</td><td>0.87</td><td>0.88</td><td>0.56</td><td>0.71</td><td>0.87</td></tr>
<tr><td>$R_{\widetilde{\text{CH}}}^{2}$</td><td>0.97</td><td>0.87</td><td>0.82</td><td>0.87</td><td>0.84</td><td>0.71</td><td>0.88</td><td>0.89</td><td>0.74</td><td>0.81</td><td>0.87</td><td>0.55</td></tr>
<tr><td>$R_{\text{PH}}^{2}$</td><td>0.77</td><td>0.61</td><td>1.00</td><td>0.92</td><td>0.78</td><td>0.97</td><td>0.75</td><td>0.54</td><td>0.89</td><td>0.89</td><td>0.71</td><td>0.87</td></tr>
</tbody>
</table>

## 6 Application to genomic data

In this section, we compare the performance of the proposed methods using several datasets representing a broad spectrum of high-throughput genomic technologies. In addition to datasets 1–5 described in Section 3, we utilized the following datasets. Dataset 6 consists of microarray gene expression profiles measured on the same set of glioblastoma samples used in datasets 1 and 2, while datasets 7 and 8 consist of DNA methylation and copy number variation profiles, respectively, from subjects with HNSCC (see Supplementary Section 8.1). Since we do not have prior knowledge on the number of genomic features significantly associated with survival in real data, this approach will differ from that of the simulations. Here, we will rank features based on each method and compare them using a pre-selected number of top features across methods. Whenever possible, parameter estimates required for computing certain *I* and *R*<sup>2</sup> measures were obtained from respective models adjusted for potential confounders such as age and stage of disease. These measures include ${\hat{I}}_{\text{PO}},\ {}R_{\text{LR}}^{2},\ {}R_{{\tilde{I}}_{\text{PO}}}^{2},\ {}R_{{\tilde{I}}_{\text{PH}}}^{2}$ and the absolute effect size estimate, ${\hat{c'}}_{+}$, from CON. In addition to quantitative features, dichotomized features were utilized for ${\hat{I}}_{\text{PO}}$ and ${\hat{c'}}_{+}$ and no adjustment for confounders was done for analyses involving dichotomized data in order to enable direct comparison of results to ${\hat{I}}_{\text{YP}}$ which accommodates only a single dichotomized covariate as explained earlier.

We begin by focusing attention on the application of our proposed *I* measures—${\hat{I}}_{\text{PO}}$ and ${\hat{I}}_{\text{YP}}$—and ${\hat{c'}}_{+}$, selecting the top 500 features based on each measure. We observe that there are few features commonly selected by all three measures, as evidenced in the Venn diagrams presented in [Supplementary Figures 1–3](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108). These results are captured in [Table 5](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T5) which summarizes the fraction of features that are identified in common by different measures (for quantitative features). This is not surprising given that these measures are based on different model assumptions. More details can be found in [Supplementary Material](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108). Using the test statistic for ${\hat{I}}_{\text{PO}}$ in [equation (11)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#jumplink-e11), we computed a *p*-value for each feature and selected features by controlling the FDR at 5% ([Benjamini and Hochberg, 1995](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B5)); for comparison, we applied the test from CON (Section 2.4) using the same threshold. It should be noted that this approach can also be used to rank features and to compare different measures. [Table 4](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T4) summarizes the results of this analysis for quantitative and dichotomized features for various datasets. In almost all cases, ${\hat{\chi}}_{\text{PO}}^{2}$ selects a much larger number of features compared to CON which does not select many features at all in the first place. This limitation is recognized in [Dunkler *et al.* (2010)](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#ref-auto-btaa161-B15), and it renders CON as a tool for feature ranking only (based on ${\hat{c'}}_{+}$) rather than feature selection, unlike ${\hat{\chi}}_{\text{PO}}^{2}$ which can be used for ranking as well as selecting features based on a pre-specified *p*-value or FDR threshold. Even though some overlap is observed in features selected by ${\hat{I}}_{\text{PO}}$ and ${\hat{c'}}_{+}$ when used purely as ranking measures (as seen in [Table 5](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T5)), significant improvement is observed in the performance of the proposed statistical test based on ${\hat{I}}_{\text{PO}},\ {}{\hat{\chi}}_{\text{PO}}^{2}$, as evident from [Table 4](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T4). In addition, ${\hat{\chi}}_{\text{PO}}^{2}$ enables better enrichment of selected feature sets as demonstrated in [Supplementary Section 11](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108), where we also outline an exploratory approach to evaluate and visualize the combined effect of selected features on survival. Overall, we recommend the use of ${\hat{I}}_{\text{PO}},\ {}{\hat{\chi}}_{\text{PO}}^{2}$ or ${\hat{I}}_{\text{YP}}$ because of their inherent versatility.

**Table 4**

Number of features selected by ${\hat{\chi}}_{\text{PO}}^{2}$ and CON

<table>
<thead>
<tr><th>Data type</th><th colspan="2">Quantitative</th><th colspan="2">Dichotomous</th></tr>
<tr><th>Dataset</th><th>${\hat{\chi}}_{\text{PO}}^{2}$</th><th>CON</th><th>${\hat{\chi}}_{\text{PO}}^{2}$</th><th>CON</th></tr>
</thead>
<tbody>
<tr><td>1</td><td>1097</td><td>99</td><td>318</td><td>0</td></tr>
<tr><td>2</td><td>33</td><td>0</td><td>17</td><td>0</td></tr>
<tr><td>3</td><td>1580</td><td>7</td><td>1963</td><td>2</td></tr>
<tr><td>4</td><td>4784</td><td>17</td><td>6057</td><td>0</td></tr>
<tr><td>5</td><td>758</td><td>1473</td><td>4099</td><td>323</td></tr>
<tr><td>6</td><td>310</td><td>0</td><td>0</td><td>0</td></tr>
<tr><td>7</td><td>5799</td><td>0</td><td>3885</td><td>21</td></tr>
<tr><td>8</td><td>464</td><td>0</td><td>64</td><td>0</td></tr>
</tbody>
</table>

**Table 5**

Fraction (%) of common features selected by different measures.

| Datasets | ${\hat{I}}_{\text{YP}}$ and ${\hat{I}}_{\text{PO}}$ | ${\hat{I}}_{\text{YP}}$ and $\hat{c}'_{+}$ | ${\hat{I}}_{PO}$ and $\hat{c}'_{+}$ | ${\hat{I}}_{\text{YP}}$, ${\hat{I}}_{\text{PO}}$ and $\hat{c}'_{+}$ | $R_{\text{PO}}^{2}$ and $R_{\widetilde{\text{CH}}}^{2}$ | $R_{\text{CO}}^{2}$ and $R_{\widetilde{\text{CH}}}^{2}$ | $R_{\text{PO}}^{2}$ and $R_{\text{CO}}^{2}$ | $R_{\text{PO}}^{2}$, $R_{\text{CO}}^{2}$, and $R_{\widetilde{\text{CH}}}^{2}$ |
| -------- | --------------------------------------------------- | ------------------------------------------ | ----------------------------------- | ------------------------------------------------------------------- | ------------------------------------------------------- | ------------------------------------------------------- | ------------------------------------------- | ----------------------------------------------------------------------------- |
| 1        | 11                                                  | 14                                         | 62                                  | 7                                                                   | 7                                                       | 45                                                      | 38                                          | 6                                                                             |
| 2        | 34                                                  | 36                                         | 88                                  | 32                                                                  | 40                                                      | 42                                                      | 12                                          | 8                                                                             |
| 3        | 7                                                   | 11                                         | 48                                  | 5                                                                   | 14                                                      | 18                                                      | 6                                           | 0                                                                             |
| 4        | 5                                                   | 6                                          | 42                                  | 3                                                                   | 18                                                      | 9                                                       | 11                                          | 0                                                                             |
| 5        | 10                                                  | 23                                         | 39                                  | 7                                                                   | 27                                                      | 3                                                       | 8                                           | &lt;1                                                                         |
| 6        | 16                                                  | 15                                         | 75                                  | 14                                                                  | 11                                                      | 37                                                      | 5                                           | 0                                                                             |
| 7        | 1                                                   | &lt;1                                      | 62                                  | &lt;1                                                               | 19                                                      | 9                                                       | 1                                           | 0                                                                             |
| 8        | 6                                                   | 16                                         | 53                                  | 4                                                                   | 21                                                      | 57                                                      | 7                                           | 0                                                                             |

Next, we examine the differences between genomic features selected by various *R*<sup>2</sup> measures, once again selecting the top 500 features in each case. [Supplementary Figure 4](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108) shows the overlaps between PO-based *R*<sup>2</sup> measures—$R_{\text{PO}}^{2},\ {}R_{\text{LR}}^{2}$ and $R_{{\tilde{I}}_{\text{PO}}}^{2}$—for the glioblastoma datasets (1, 2 and 6). Since dataset 2 contained a small number of features (454), the top 50 selected features were compared. The results are, however, consistent across these datasets where we observe a large fraction of common features selected by different measures. In all three datasets, a large fraction of features ($> 80\%$) are common to all three measures as well as between any pair of measures. Similar observations can be made for the HNSCC (3, 7 and 8), ovarian (4) and oral (5) datasets shown in [Supplementary Figure 5](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108).

Venn diagrams corresponding to $R_{\text{PO}}^{2},\ {}R_{\text{CO}}^{2}$ and $R_{\widetilde{\text{CH}}}^{2}$ are shown in [Supplementary Figures 6 and 7](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108), and the size of each intersecting feature set is shown in [Table 5](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T5). We observe that there are only minor overlaps between different measures across all datasets, with the largest overlaps occurring between $R_{\text{PO}}^{2}$ and $R_{\widetilde{\text{CH}}}^{2}$ for datasets 5 and 8 and between $R_{\text{CO}}^{2}$ and $R_{\widetilde{\text{CH}}}^{2}$ for datasets 1, 6 and 8. There are also no features common to all three measures in datasets 3, 4, 6, 7 and 8, and only a very small number of common features in the remaining datasets. Overall, these results are not surprising since each of these methods is based on a different model, so we would expect them to select different features; however, the results also indicate that *PO* and *CO* model-based measures can identify various forms of NPH. The differences observed in selected features across the three measures indicate the presence of various types of NPH in a given dataset. Thus, the appropriate measure can be chosen based on the goal of feature selection and type of hazards present or expected. We emphasize that our proposed measures provide a more versatile and general framework that allows for inclusion of various types of hazards.

## 7 Discussion and conclusion

In this article, we proposed unified methods for feature selection in large-scale genomic data in the presence of censored survival outcomes. We illustrated the utility of these methods using real-life studies in cancer genomics; in particular, we demonstrated their ability to handle the challenges due to various forms of NPH. The proposed methods are based on models that relax the PH assumption and are able to identify genomic features with a time-varying effect with increased specificity and sensitivity.

Our methods are flexible and generalize existing methods for feature selection by casting them within unifying frameworks. First, we proposed a general framework to test for the effect of a genomic feature under the YP model using KL information divergence by developing the measure ${\hat{I}}_{\text{YP}}$ which quantifies this effect. ${\hat{I}}_{\text{YP}}$ includes measures for the PO and PH models—${\hat{I}}_{\text{PO}}$ and ${\hat{I}}_{\text{PH}}$, respectively—as special cases. An advantage of these measures is that they do not require an estimate of the baseline hazard and, instead, are simple functions of respective model parameter estimates. Using these measures, we developed a statistical test (${\hat{\chi}}_{\text{PO}}^{2}$) for genomic feature effect in the PO model where the test statistic or *p*-value could be used for feature selection; in addition, we developed *R*<sup>2</sup> measures of ER for the PO and PH models that only rely on the respective model parameter estimate or the LR. Finally, we proposed a generalized pseudo-*R*<sup>2</sup> index that embeds measures for the PO, CO, PH and CH models as special cases. These measures do not require an estimate of the model parameter and can be easily interpreted as the percentage of separability between subjects in the event and non-event groups according to feature values. Since $R_{\text{PO}}^{2},\ {}R_{\text{CO}}^{2}$ and $R_{\widetilde{\text{CH}}}^{2}$ select fairly independent subsets of features, each set can be used for further exploration and study. PO model-based measures demonstrated their ability to handle PH and various forms of NPH while $R_{\widetilde{\text{CH}}}^{2}$ only performed well in detecting certain types of CH; moreover, $R_{\text{CO}}^{2}$ offers a useful alternative and is better suited for handling particular forms of NPH. Thus, each measure provides useful information specific to a particular model of interest while PO model-based *R*<sup>2</sup> measures provide overall flexibility relative to other measures.

All proposed *R*<sup>2</sup> measures can be applied to quantitative (continuous, count or ordered categorical) features and *I* measures are applicable to quantitative or dichotomized features; however, ${\hat{I}}_{\text{YP}}$ is currently usable only on dichotomized features. Use of (appropriately variance stabilized and normalized) quantitative features aids in robust estimation of time-varying effects and interpretability while dichotomized features facilitate visualization of results. However, it is important to be aware of the potential effect of dichotomization—using the median split or any other arbitrary cut-off—on the PH assumption. This is evidenced by the results in [Tables 1](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T1) and [2](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T2) for datasets 1 and 2 where dichotomization has a negative and positive effect, respectively, on GOF. The proposed *I* measures are useful for feature ranking in general and, in particular, when the distribution of feature measurements or a normalizing transformation for it is unknown. Furthermore, ${\hat{I}}_{\text{PO}},\ {}R_{{\tilde{I}}_{\text{PO}}}^{2},\ {}R_{{\tilde{I}}_{\text{PH}}}^{2}$ and $R_{\text{LR}}^{2}$ can accommodate potential confounders such as age and stage of disease directly or indirectly in their computation (as illustrated in our examples) as well as a group of pre-selected features depending on the application of interest. While ${\hat{I}}_{\text{YP}}$ offers an approach for feature ranking using a flexible survival model for dichotomized features, ${\hat{\chi}}_{\text{PO}}^{2}$ provides a method for feature ranking as well as selection for both quantitative and dichotomized features. Typically, ${\hat{\chi}}_{\text{PO}}^{2}$ selects more features at the same significance threshold and, thus, provides a more lenient approach for feature discovery relative to standard methods and CON as evidenced in [Table 4](https://academic.oup.com/bioinformatics/article/36/11/3409/5802463#btaa161-T4). Moreover, our results demonstrate that it includes a significant fraction of features identified by CON. This is a desirable property of any feature selection method and it enables appropriate correction for multiple testing through use of FDR based not only on the Benjamini–Hochberg approach which assumes independent hypotheses but also on more stringent methods that account for dependence amongst hypotheses. Such flexibility is not possible with currently available methods for feature selection and ranking especially within a broad framework that includes the YP, PO and PH models.

Our extensive simulation studies demonstrated that there were a variety of scenarios where our proposed measures outperformed currently available methods. An important consideration is that when marginal screening methods are utilized for the purpose of feature ranking and selection, the issue of multiple testing becomes less important in comparison to adjusting for potential confounders when considering different models and measures. The proposed methods demonstrated their ability to correctly select genomic features associated with survival in the presence of different types of time-varying effects in real genomic data, after adjusting for potential confounders and for multiple testing, as well as in simulated data. As genomic technologies continue to advance and as more clinical, demographic and genomic data are generated and stored in repositories such as TCGA, Gene Expression Omnibus ([https://www.ncbi.nlm.nih.gov/geo/](https://www.ncbi.nlm.nih.gov/geo/)) etc., feature selection methods will become increasingly important as we attempt to identify genomic features with a prognostic impact on patient survival. Although we focused on genomic feature selection in this article, it should be noted that the proposed methods are directly applicable to a broad array of high-throughput ‘omics’ studies such as those involving genome-wide association, proteomics, metabolomics, transcriptomics and radiomics. In particular, radiomics is a rapidly developing area where there has been considerable interest in correlating intra-tumor heterogeneity based on textural features to survival endpoints.

## Acknowledgements

The authors would like to thank the reviewers for thoughtful comments that helped improve the presentation in this article.

### Funding

This work was partially supported by the National Institutes of Health/National Cancer Institute \[P30 CA006927 to K.D.\]; the National Science Foundation \[625061\]; and US Army grant \[W911NF-16-2-0189\] (Temple University’s HPC resources).

*Conflict of Interest*: none declared.

Associate Editor: Alfonso Valencia

## Supplementary data

[btaa161\_Supplementary\_Materials](https://oup.silverchair-cdn.com/oup/backfile/Content_public/Journal/bioinformatics/36/11/10.1093_bioinformatics_btaa161/6/bioinformatics_36_11_3409_s1.pdf?Expires=1798959108) - pdf file

## References (43 total, showing 43)

1. Allison P.D. (1995). Survival Analysis Using SAS: A Practical Guide. SAS Publishing, Cary, North Carolina.

2. Altman D.G. et al. (1995) Review of survival analysis published in cancer journals. Br. J. Cancer, 72, 511–518. [DOI](https://doi.org/10.1038/bjc.1995.364)

3. Anderson G.A. , Fleming T.R. (1995) Model misspecification in proportional hazards regression. Biometrika, 82, 527–541. [DOI](https://doi.org/10.1093/biomet/82.3.527)

4. Benjamini Y. , Hochberg Y. (1995) Controlling the false discovery rate: a practical and powerful approach to multiple testing. J. R. Stat. Soc., 57, 289–300.

5. Bennett S. (1983) Analysis of survival data by the proportional odds model. Stat. Med., 2, 273–277.

6. Bhattacharjee A. et al. (2001) Classification of human lung carcinomas by mRNA expression profiling reveals distinct adenocarcinoma subclasses. Proc. Natl. Acad. Sci. USA, 98, 13790–13795. [DOI](https://doi.org/10.1073/pnas.191502998)

7. Choodari-Oskooei B. et al. (2012a) A simulation study of predictive ability measures in a survival model I: explained variation measures. Stat. Med., 31, 2627–2643. [DOI](https://doi.org/10.1002/sim.4242)

8. Choodari-Oskooei B. et al. (2012b) A simulation study of predictive ability measures in a survival model II: explained randomness and predictive accuracy. Stat. Med., 31, 2644–2659. [DOI](https://doi.org/10.1002/sim.5460)

9. Cox D.R. (1972) Regression models and life-tables. J. R. Stat. Soc., 34, 187–220.

10. Devarajan K. , Ebrahimi N. (2002). Goodness-of-fit testing for the Cox proportional hazards model. In: Huber-Carol, C., et al. (eds) Goodness-of-Fit Tests and Model Validity. Statistics for Industry and Technology. Birkhauser, Boston, Massachusetts, pp. 237–254. [DOI](https://doi.org/10.1007/978-1-4612-0103-8)

11. Devarajan K. , Ebrahimi N. (2009) Testing for covariate effect in the cox proportional hazards regression model. Commun. Stat., 38, 2333–2347. [DOI](https://doi.org/10.1080/03610920802536958)

12. Devarajan K. , Ebrahimi N. (2011) A semi-parametric generalization of the Cox proportional hazards regression model: inference and applications. Comput. Stat. Data Anal., 55, 667–676. [DOI](https://doi.org/10.1016/j.csda.2010.06.010)

13. Du P. et al. (2010) Comparison of beta-value and M-value methods for quantifying methylation levels by microarray analysis. BMC Bioinformatics, 11, 587. [DOI](https://doi.org/10.1186/1471-2105-11-587)

14. Dunkler D. et al. (2010) Gene selection in microarray survival studies under possibly non-proportional hazards. Bioinformatics, 26, 784–790. [DOI](https://doi.org/10.1093/bioinformatics/btq035)

15. Gerds T.A. , Schumacher M. (2006) Consistent estimation of the expected Brier score in general survival models with right-censored event times. Biometric. J., 48, 1029–1040.

16. Graf E. et al. (1999) Assessment and comparison of prognostic classification schemes for survival data. Stat. Med., 18, 2529–2545.

17. Grambsch P. , Therneau T. (1994) Proportional hazards tests and diagnostics based on weighted residuals. Biometrika, 81, 515–526. [DOI](https://doi.org/10.1093/biomet/81.3.515)

18. Irizarry R.A. et al. (2003) Exploration, normalization, and summaries of high density oligonucleotide array probe level data. Biostatistics, 4, 249–264. [DOI](https://doi.org/10.1093/biostatistics/4.2.249)

19. Kent J.T. , O'Quigley J. (1988) Measures of dependence for censored survival data. Biometrika, 75, 525–534. [DOI](https://doi.org/10.1093/biomet/75.3.525)

20. Klein J.P. , Moeschberger M.L. (2003). Survival Analysis: Techniques for Censored and Truncated Data. Springer, New York. [DOI](https://doi.org/10.1007/b97377)

21. Li Y.-H. et al. (1996) Effects of model misspecification in estimating covariate effects in survival analysis for small sample sizes. Comput. Stat. Data Anal., 22, 177–192. [DOI](https://doi.org/10.1016/0167-9473(96)88029-7)

22. Martinussen T. , Scheike T.H. (2006). *Dynamic Regression Models for Survival Data*. Statistics for Biology and Health, Springer, New York.

23. Nagelkerke N. (1991) A note on a general definition of the coefficient of determination. Biometrika, 78, 691–692. [DOI](https://doi.org/10.1093/biomet/78.3.691)

24. O’Quigley J. , Flandre P. (1994) Predictive capability of proportional hazards regression. Proc. Natl. Acad. Sci. USA, 91, 2310–2314. [DOI](https://doi.org/10.1073/pnas.91.6.2310)

25. O’Quigley J. et al. (2005) Explained randomness in proportional hazards models. Stat. Med., 24, 479–489.

26. Ritchie M.E. et al. (2015) *limma* powers differential expression analyses for RNA-sequencing and microarray studies. Nucleic Acids Res., 43, e47. [DOI](https://doi.org/10.1093/nar/gkv007)

27. Rouam S. et al. (2010) Identifying common prognostic factors in genomic cancer studies: a novel index for censored outcomes. BMC Bioinformatics, 11.

28. Rouam S. et al. (2011) A pseudo-R<sup>2</sup> measure for selecting genomic markers with crossing hazards functions. BMC Med. Res. Methodol., 11, 28. [DOI](https://doi.org/10.1186/1471-2288-11-28)

29. Royston P. (2006) Explained variation for survival models. Stata J., 6, 83–14. [DOI](https://doi.org/10.1177/1536867x0600600105)

30. Royston P. , Sauerbrei W. (2004) A new measure of prognostic separation in survival data. Stat. Med., 23, 723–748.

31. Saintigny P. et al. (2011) Gene expression profiling predicts the development of oral cancer. Cancer Prev. Res. (Phila), 4, 218–229. [DOI](https://doi.org/10.1158/1940-6207.capr-10-0155)

32. Schemper M. , Henderson R. (2000) Predictive accuracy and explained variation in Cox regression. Biometrics, 56, 249–255. [DOI](https://doi.org/10.1111/j.0006-341x.2000.00249.x)

33. Smyth G.K. (2004) Linear models and empirical Bayes methods for assessing differential expression in microarray experiments. Stat. Appl. Genet. Mol. Biol., 3, 1–25. [DOI](https://doi.org/10.2202/1544-6115.1027)

34. Soofi E.S. et al. (1995) Information distinguishability with application to analysis of failure data. J. Am. Stat. Assoc., 90, 657–668. [DOI](https://doi.org/10.1080/01621459.1995.10476560)

35. Storey J.D. , Tibshirani R.J. (2003) Statistical significance for genomewide studies. Proc. Natl. Acad. Sci. USA, 100, 9440–9445. [DOI](https://doi.org/10.1073/pnas.1530509100)

36. Struthers C.A. , Kalbfleisch J.D. (1986) Misspecified proportional hazard models. Biometrika, 73, 363–369. [DOI](https://doi.org/10.1093/biomet/73.2.363)

37. Tothill R.W. et al. (2008) Novel molecular subtypes of serous and endometroid ovarian cancer linked to clinical outcome. Clin. Cancer Res., 14, 5198–5208. [DOI](https://doi.org/10.1158/1078-0432.ccr-08-0196)

38. Wineinger N.E. et al. (2008) Statistical issues in the analysis of DNA copy number variations. Int. J. Comput. Biol. Drug Des., 1, 368–395. [DOI](https://doi.org/10.1504/ijcbdd.2008.022208)

39. Xu R. , O’Quigley J. (1999) A measure of dependence for proportional hazards models. J. Nonparametric Stat., 12, 83–107.

40. Xu J. et al. (2005) Survival analysis of microarray expression data by transformation models. Comput. Biol. Chem., 29, 91–94. [DOI](https://doi.org/10.1016/j.compbiolchem.2005.02.001)

41. Yang S. , Prentice R. (2005) Semiparametric analysis of short-term and long-term hazard ratios with two-sample survival data. Biometrika, 92, 1–17. [DOI](https://doi.org/10.1093/biomet/92.1.1)

42. Yang S. , Zhao Y. (2012) Checking the short-term and long-term hazard ratio model for survival data. Scand. J. Stat., 39, 554–567. [DOI](https://doi.org/10.1111/sjos.2012.39.issue-3)

43. Youden W.J. (1950) Index for rating diagnostic tests. Cancer, 3, 32–35.
