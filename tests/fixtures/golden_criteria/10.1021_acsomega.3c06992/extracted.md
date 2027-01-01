---
title: "General Equation to Estimate the Physicochemical Properties of Aliphatic Amines"
authors: "Cao, Chao-Tun, Chen, Shurui, Cao, Chenzhong"
journal: "ACS Omega"
doi: "10.1021/acsomega.3c06992"
publication_dates: [{"kind": "unspecified", "value": "2023/12/26", "source": "citation_publication_date"}, {"kind": "unspecified", "value": "2023-12-14", "source": "publish_date"}]
source: "acs"
acquisition:
  provider: "acs"
  route: "browser_html"
  representation: "html"
  transport: "browser"
  fallback_used: false
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 19215
---

# General Equation to Estimate the Physicochemical Properties of Aliphatic Amines

Chao-Tun Cao

Key Laboratory of Theoretical Organic Chemistry and Function Molecule, Ministry of Education, School of Chemistry and Chemical Engineering, Hunan University of Science and Technology, Xiangtan 411201, China

[ https://orcid.org/0000-0002-3390-7587 ](https://orcid.org/0000-0002-3390-7587)

Shurui Chen

Key Laboratory of Theoretical Organic Chemistry and Function Molecule, Ministry of Education, School of Chemistry and Chemical Engineering, Hunan University of Science and Technology, Xiangtan 411201, China

Chenzhong Cao \*

Key Laboratory of Theoretical Organic Chemistry and Function Molecule, Ministry of Education, School of Chemistry and Chemical Engineering, Hunan University of Science and Technology, Xiangtan 411201, China

\*Email: [czcao@hnust.edu.cn](mailto:czcao@hnust.edu.cn).

[ https://orcid.org/0000-0001-5224-7716 ](https://orcid.org/0000-0001-5224-7716)

**COI Statement:** The authors declare no competing financial interest.

## Abstract

Changes in various physicochemical properties (*P*<sub>(*n*)</sub>) of aliphatic amines (including primary, secondary, and tertiary amines) can be roughly divided into nonlinear (*P*<sub>(*n*)</sub>) and linear (*P*<sub>LC(*n*)</sub>) changes. In our previous paper, nonlinear and linear change properties of noncyclic alkanes all were correlated with four parameters, *n*, *S*<sub>CNE</sub>, ΔAOEI, and ΔAIMPI, indicating number of carbon atoms, sum of carbon number effects, average odd–even index difference, and average inner molecular polarizability index difference, respectively. To date, there has been no general equation to express changes in the properties of substituted alkanes. This work, based on the molecular structure characteristics of aliphatic amine molecules, proposes a general equation to express nonlinear changes in their physicochemical properties, named as the “NPAA equation” (eq 12), ln­(*P*<sub>(*n*)</sub>) = *a* + *b*(*n*) + *c*(*S*<sub>CNE</sub>) + *d*(ΔAOEI) + *e*(PEI) + *f*(APEI) + *g*(*G*<sub>N</sub>), and proposes a general equation to express linear changes in the physicochemical properties of them, named as the “LPAA equation” (eq 13), *P*<sub>LC(*n*)</sub> = *a* + *b*(*n*) + *c*(*S*<sub>CNE</sub>) + *d*(ΔAOEI) + *e*(PEI) + *f*(APEI) + *g*(*G*<sub>N</sub>). In NPAA and LPAA equations, *a*, *b*, *c*, *d*, *e*, *f*, and *g* are coefficients, and PEI, APEI, and *G*<sub>N</sub> represent the polarizability effect index, average polarizability effect index, and N atomic influence factor, respectively. The results show that nonlinear and linear change properties of aliphatic amines all can be correlated with six parameters, *n*, *S*<sub>CNE</sub>, ΔAOEI, PEI, APEI, and *G*<sub>N</sub>. NPAA and LPAA equations have the advantages of uniform expression, high estimation accuracy, and usage of fewer parameters. Further, by employing the above six parameters, a quantitative correlation equation can be established between any two properties of aliphatic amines. Using the obtained equations as model equations, the property data of aliphatic amines were predicted, involving 107 normal boiling points, 10 refractive indexes, 11 liquid densities, 54 critical temperatures, 54 critical pressures, 62 liquid thermal conductivities, 59 surface tensions, 56 heat capacities, 55 critical volumes, 54 gas enthalpies of formation, and 57 gas Gibbs energies of formation, a total of 579 values, which have not been experimentally determined yet. This work not only provides a simple and convenient method for estimating or predicting the properties of aliphatic amines but can also provide new perspectives for quantitative structure–property relationships of substituted alkanes.

## Visual Abstract

![Visual Abstract](https://acs.silverchair-cdn.com/acs/content_public/journal/acsodf/8/51/10.1021_acsomega.3c06992/3/m_ao3c06992_0011.svg?Expires=1797362853)

**Subjects** [Molecular structure](https://pubs.acs.org/search-results?page=1&tax=119), [Polyethylenimine](https://pubs.acs.org/search-results?page=1&tax=2174), [Transition temperature](https://pubs.acs.org/search-results?page=1&tax=2885), [Molecules](https://pubs.acs.org/search-results?page=1&tax=3414), [Amines](https://pubs.acs.org/search-results?page=1&tax=3766)

## 1. Introduction

Physicochemical property data of organic compounds are indispensable in scientific research, chemical production, and practical application. Due to the huge number of organic compounds, it is an impossible task to determine the physicochemical properties of all organic compounds experimentally. So establishing a quantitative structure–property relationship (QSPR) method for organic compounds is very meaningful. ([1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit1),[2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit2)) In 2021, Kontogeorgis et al., ([3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit3)) after investigating the industrial requirements for thermodynamic and transport properties, reported that “In terms of models, companies ideally wish for a single universal model for all/many applications, but there is understanding that this is possibly utopian. The second major wish is the need for predictive models validated on extensive experimental databases and not only on just a few available experimental data points.” In fact, they proposed a challenging topic for molecular modeling: How to establish a single universal model for the property estimation of organic compounds, which can be expressed in [Figure 1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig1).

![Figure 1](acquisition/figure-1.svg)

**Figure 1.**

Ideal QSPR model

The ultimate aim in [Figure 1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig1) is a fantastic topic and also a very difficult goal to achieve owing to the complexity of molecular structures and diversity of properties of organic compounds. However, compared to the ultimate aim, the secondary aim in [Figure 1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig1) may be relatively easier to achieve. In order to investigate this challenge, Cao et al. ([4](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit4)) recently proposed a model (named the “NPOH equation”) to express various nonlinear (*P*<sub>(*n*)</sub>, [eq 1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq1)) and linear (*P*<sub>LC(*n*)</sub>, [eq 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq2)) changes in the properties, of homologues, in which only two variables, carbon atom number *n* and the “sum of carbon number effects”, *S*<sub>CNE</sub>, were used, and 14 properties, including boiling point, viscosity, ionization potential, vapor pressure, etc., were involved.

$$
\ln {(P_{(n)})} = a + b{(n - 1)} + cS_{\mathrm{CNE}}
$$

(1)

$$
P_{\mathrm{LC}{(n)}} = a + b{(n - 1)} + cS_{\mathrm{CNE}}
$$

(2)

On the basis of [eqs 1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq1) and [2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq2), a modified NPOH equation (as shown in [eq 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq3)) was proposed to express the boiling points (*T*<sub>b</sub>) of 15 homologues RX (X = F, Cl, Br, I, OH, CN, NH<sub>2</sub>, CO<sub>2</sub>H, CHO, SH, C<sub>6</sub>H<sub>5</sub>, CHCH<sub>2</sub>, CCH, c-C<sub>5</sub>H<sub>9</sub>, and c-C<sub>6</sub>H<sub>11</sub>). ([5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit5)) It is a meaningful attempt to establish a general equation for various molecular structures, the same kind of property.

$$
\ln {(T_{\mathrm{b}})} = a + b{(n - 1)} + cS_{\mathrm{CNE}} + d{(C_{\mathrm{g}} \times I_{\mathrm{tg}})} + e\mu_{\mathrm{ind}} + fC_{\mathrm{g}}
$$

(3)

In [eq 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq3), *C*<sub>g</sub> is characteristic of group X and is calculated with the boiling point *T*<sub>b</sub> difference between CH<sub>3</sub>CH<sub>2</sub>X and CH<sub>3</sub>CH<sub>3</sub>. *I*<sub>tg</sub> is the terminal effect, and its attenuation coefficient is 1/*n*. μ<sub>ind</sub> is an intramolecular charge-induced dipole, calculated with the product of parameters χ<sub>X</sub> and PEI­(R), as shown in [eq 4](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq4).

$$
\mu_{\mathrm{ind}} = \chi_{\mathrm{X}} \times {\mathrm{PEI}{(\mathrm{R})}}
$$

(4)

In [eq 4](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq4), χ<sub>X</sub> and PEI­(R) are the electronegativity of group X and the polarizability effect index of alkyl group R, respectively. χ<sub>X</sub> is calculated by using the valence electron equalized electronegativity method. ([6](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit6),[7](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit7)) PEI­(R) is calculated by using the method of Cao and Li. ([8](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit8))

In 2023, Cao et al. ([9](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit9)) further proposed a general equation to express nonlinear changes in the physicochemical properties of noncyclic alkanes, including a total of 12 properties, named the “NPNA equation”, as shown in [eq 5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq5).

$$
\ln {(P_{(n)})} = a + b{(n - 1)} + c{(S_{\mathrm{CNE}})} + d{(\mathrm{Δ}\mathrm{AOEI})} + f{(\mathrm{Δ}\mathrm{AIMPI})}
$$

(5)

In [eq 5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq5), *a*, *b*, *c*, and *f* are coefficients and *P*<sub>(*n*)</sub> represents the nonlinear change property of the alkane with *n* carbon atom number. ΔAOEI and ΔAIMPI are average odd–even index difference and average inner molecular polarizability index difference, respectively.

Linear changes in the physicochemical properties *P*<sub>LC(*n*)</sub> of noncyclic alkanes can be expressed by [eq 6](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq6).

$$
P_{\mathrm{LC}{(n)}} = a + b{(n - 1)} + c{(S_{\mathrm{CNE}})} + d{(\mathrm{Δ}\mathrm{AOEI})} + f{(\mathrm{Δ}\mathrm{AIMPI})}
$$

(6)

[Equations 5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq5) and [6](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq6) show that nonlinear and linear change properties of noncyclic alkanes can all be correlated with four parameters, *n*, *S*<sub>CNE</sub>, ΔAOEI, and ΔAIMPI, which indicates that it may be possible to establish a general model for the same kind of molecular structure-various properties.

It should be noted that [eq 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq3) expresses the boiling point changes of homologous RX containing different functional groups, while [eq 5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq5) expresses various property changes of alkanes (including isomers) without functional groups. We want to know if a universal equation can be established for the various property changes of some substituted alkanes RX (including isomers).

In this work, we choose aliphatic amines as model compounds to investigate the general estimation model for the structure and properties of aliphatic amines. It is known that aliphatic amines have high demand and are widely used in various fields, such as chemical, daily chemical products, and medicine. Recently, Tran et al. ([10](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit10)) even investigated the carbon dioxide absorption of amines. On the other hand, amines are also important atmospheric environmental monitoring compounds. ([11](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit11)) However, it should be noted that the property data measured experimentally are severely insufficient and cannot meet the needs of scientific research and practical applications. For example, in the famous book “*CRC Handbook of Chemistry and Physics*”, there are only less than 90 records of the boiling point of aliphatic amines and only less than 10 records of the enthalpy of formation. ([12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit12)) In the “*Chemical Properties Handbook*”, there are only less than 30 records of critical properties of aliphatic amines, ([13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit13)) which indicates that estimating the property estimation aliphatic amines is a very meaningful work.

## 2. Results and Discussion

### 2.1. Theoretical Analysis of Factors Affecting the Property of Aliphatic Amines

Compared to the noncyclic alkane molecules, aliphatic amine molecules have the following characteristics: (i) aliphatic amine molecules have polarity due to having a polar amino group. (ii) On the same alkyl chain, amine groups can adhere to different positions in the alkyl chain to form positional isomers. In addition, when the number of carbon atoms in molecules is greater than or equal to 3, aliphatic amines can form three kinds of isomers, i.e., primary, secondary, and tertiary amines. Take C<sub>3</sub>H<sub>8</sub> and C<sub>3</sub>H<sub>9</sub>N for examples, their molecular structures are shown in [Figure 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig2).

![Figure 2](acquisition/assets-2026-09-15/591806acc18dd07f-http-1.bin)

**Figure 2.**

Comparison of the molecular structure of C<sub>3</sub>H<sub>8</sub> versus C<sub>3</sub>H<sub>9</sub>N: (a) propane, (b) propylamine, (c) 2-propylamine, (d) *N*-methyl-ethylamine, and (e) trimethylamine.

Since the electronegativity of the nitrogen atom (N) is greater than that of the carbon atom (C), there is an intramolecular polarizability effect in the aliphatic amine molecule, and the intramolecular polarizability effect is not equal in primary amine, secondary amine, and tertiary amine with the same carbon atom number. Therefore, the factors affecting the property of aliphatic amines should involve the number of carbon atoms (descriptors *n* and *S*<sub>CNE</sub>), the terminal effect, molecular skeleton differences, polarizability of N atom to the alkyl groups attached to the N, etc. That is, the property expression of aliphatic amines should involve the main parameters in [eqs 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq3) and [5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq5).

#### 2.1.1. Calculation of Molecular Structure Descriptors of Aliphatic Amines

Here, the calculation of molecular structure descriptors mainly includes the parameters related to the number of carbon atoms (carbon atom number *n* and the “sum of carbon number effects,” *S*<sub>CNE</sub>), average odd–even index difference (ΔAOEI), polarizability effect index (PEI), average polarizability effect index (APEI), and N atomic influence factor (*G*<sub>N</sub>).

#### 2.1.2. Calculation of Descriptors Related to the Number of Carbon Atoms

The general formula of aliphatic amines is C<sub>*n*</sub>H<sub>2<em>n</em>+3</sub>N. According to Cao et al.’s ([4](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit4)) report, here, carbon atom number *n* and the sum of carbon number effects *S*<sub>CNE</sub>$\left({S_{\mathrm{CNE}} = \sum\limits_{i = 2}^{n}\left(\frac{1}{i - 1} \right)} \right)$ are employed to express the effect of carbon atoms on the property of aliphatic amines.

#### 2.1.3. Calculation of Average Odd–Even Index Difference (ΔAOEI)

Take butylamine, 2-methyl-1-propylamine, and trimethylamine as examples; they all have the same molecular formula C<sub>4</sub>H<sub>11</sub>N, but have different molecular structures, as shown in [Figure 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig3). The calculations of their OEI, AOEI, and ΔAOEI values are re-stated briefly as follows.

![Figure 3](acquisition/assets-2026-09-15/d3f16fe6ad91522c-http-1.bin)

**Figure 3.**

Molecular skeleton diagram of (a) butylamine, (b) 2-methyl-1-propylamine, and (c) trimethylamine (numbers indicate the numbering of atoms). Molecular graphs of (d) butylamine, (e) 2-methyl-1-propylamine, and (f) trimethylamine (numbers indicate the numbering of vertexes).

##### 2.1.3.1. Odd–Even Index (OEI)

According to the report of Yuan et al., ([14](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit14)) the OEI value of a molecular graph is calculated by [eq 7](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq7).

$$
\mathrm{OEI} = \sum\limits_{i = 1}^{m}{\sum\limits_{j \neq i}^{m}{\lbrack{(- 1)}^{D_{\mathit{ij}} - 1}S\rbrack}}
$$

(7)

In [eq 7](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq7), *m* is the number of vertices (a total of carbon and nitrogen atoms) in the molecular graph and *S* indicates the derivative matrix from the distance matrix *D*. For the elements of *S*, they are the squares of the reciprocal distances (*D*<sub>*ij*</sub>)<sup>−2</sup>, that is, *S*<sub>*ij*</sub> = 1/*D*<sub>*ij*</sub><sup>2</sup> (when *i* = *j*, let 1/*D*<sub>*ij*</sub><sup>2</sup> = 0).

Following are the distance matrices *D*(*d*), *D*(*e*), and *D*(*f*) of (*d*), (*e*), and (*f*) in [Figure 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig3), and their derivative matrices *S*(*d*), *S*(*e*), and *S*(*f*), respectively.

$$
{D{(d)} = \left\lbrack \begin{array}{lllll} 0 & 1 & 2 & 3 & 4 \\ 1 & 0 & 1 & 2 & 3 \\ 2 & 1 & 0 & 1 & 2 \\ 3 & 2 & 1 & 0 & 1 \\ 4 & 3 & 2 & 1 & 0 \end{array} \right\rbrack},\hspace{1em}{D{(e)} = \left\lbrack \begin{array}{lllll} 0 & 1 & 2 & 3 & 2 \\ 1 & 0 & 1 & 2 & 1 \\ 2 & 1 & 0 & 1 & 2 \\ 3 & 2 & 1 & 0 & 3 \\ 2 & 1 & 2 & 3 & 0 \end{array} \right\rbrack},\hspace{1em}{D{(f)} = \left\lbrack \begin{array}{lllll} 0 & 1 & 2 & 2 & 2 \\ 1 & 0 & 1 & 1 & 1 \\ 2 & 1 & 0 & 2 & 2 \\ 2 & 1 & 2 & 0 & 2 \\ 2 & 1 & 2 & 2 & 0 \end{array} \right\rbrack},\hspace{1em}{S{(d)} = \left\lbrack \begin{array}{lllll} 0 & {1/1} & {1/4} & {1/9} & {1/16} \\ {1/1} & 0 & {1/1} & {1/4} & {1/9} \\ {1/4} & {1/1} & 0 & {1/1} & {1/4} \\ {1/9} & {1/4} & {1/1} & 0 & {1/1} \\ {1/16} & {1/9} & {1/4} & {1/1} & 0 \end{array} \right\rbrack,\hspace{1em}S{(e)} = \left\lbrack \begin{array}{lllll} 0 & {1/1} & {1/4} & {1/9} & {1/4} \\ {1/1} & 0 & {1/1} & {1/4} & {1/1} \\ {1/4} & {1/1} & 0 & {1/1} & {1/4} \\ {1/9} & {1/4} & {1/1} & 0 & {1/9} \\ {1/4} & {1/1} & {1/4} & {1/9} & 0 \end{array} \right\rbrack},\hspace{1em}{S{(f)} = \left\lbrack \begin{array}{lllll} 0 & {1/1} & {1/4} & {1/4} & {1/4} \\ {1/1} & 0 & {1/1} & {1/1} & {1/1} \\ {1/4} & {1/1} & 0 & {1/4} & {1/4} \\ {1/4} & {1/1} & {1/4} & 0 & {1/4} \\ {1/4} & {1/1} & {1/4} & {1/4} & 0 \end{array} \right\rbrack}
$$

Employing [eq 7](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq7), the OEI values of (*d*), (*e*), and (*f*) in [Figure 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig3) are calculated. Their values are as follows. OEI­(*d*) is 6.8194 \[i.e., (−1/16) × 2 + (−1/4) × 6 + (1/9) × 4 + 1 × 8\], OEI­(*e*) is 6.4444 \[i.e., (1/9) × 4 + (−1/4) × 8 + 1 × 8\], and OEI­(*f*) is 5.0000 \[i.e., (−1/4) × 12 + 1 × 8\].

The calculated results show that the OEI values of butylamine, 2-methyl-1-propylamine, and trimethylamine are 6.8194, 6.4444, and 5.0000, respectively.

##### 2.1.3.2. Average Odd–Even Index AOEI and Average Odd–Even Index Differences ΔAOEI

The above calculation results show that the vertex numbers of butylamine, 2-methyl-1-propylamine, and trimethylamine are equal, while their OEI values are different from each other. Their OEI value order is butylamine (6.8194) > trimethylamine (6.4444) > 2,2-dimethylpropane (5.0000). Thus, we can employ the differences of OEI values between linear and branched aliphatic amines to express the molecular skeleton differences.

Since the OEI value is affected by vertex number of aliphatic amine, here, we use [eqs 8](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq8) and [9](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq9) to calculate the average value AOEI and its difference ΔAOEI between linear and branched molecular graphs, and use AOEI and ΔAOEI to express the molecular skeleton differences.

$$
\mathrm{AOEI} = \mathrm{OEI}/m
$$

(8)

$$
\mathrm{Δ}\mathrm{AOEI} = {\mathrm{AOE}\mathrm{I}_{\mathrm{br}} - \mathrm{AOE}\mathrm{I}_{\mathrm{lin}}}
$$

(9)

In [eqs 8](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq8) and [9](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq9), *m* is the number of vertices (a total of carbon and nitrogen atoms) in molecular graphs and the subscripts br and lin represent branched molecular graph and linear molecular graph, which have equal number of vertexes, respectively. [Equation 9](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq9) implies that the ΔAOEI values of aliphatic amines with linear molecular graph all are zero.

Take the calculations of the AOEI values of [Figure 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig3)d–f for example. The 3 molecular graphs all have 5 vertexes (4 carbon atoms and 1 nitrogen atom, *m* = 5); thus, their AOEI values are calculated. That is, AOEI­(*d*) is 1.3639 \[i.e., OEI­(*a*)/*m* = 6.8194/5\], AOEI­(*e*) is 1.2889 \[i.e., OEI­(*b*)/*m* = 6.4444/5\], and AOEI­(*f*) is 1.0000 \[i.e., OEI­(*c*)/*m* = 5.0000/5\].

Using the values of AOEI, we can calculate the ΔAOEI. It is known that AOEI value of butylamine is AOEI­(*d*) = 1.3639; therefore, ΔAOEI­(*d*) is 0.0000 \[i.e., AOEI­(*d*) – AOEI­(*d*) = 1.3639–1.3639\], ΔAOEI­(*e*) is −0.0750 \[i.e., AOEI­(*e*) – AOEI­(*d*) = 1.2889–1.3639\], and ΔAOEI­(*f*) is −0.3639 \[i.e., AOEI­(*f*) – AOEI­(*d*) = 1.0000–1.3639\].

The results show the ΔAOEI values of butylamine, 2-methyl-1-propylamine, and trimethylamine are 0.0000, – 0.0750, and −0.3639, respectively.

In this work, the parameter ΔAOEI is used to express the molecular skeleton difference between linear and branched molecular graphs of aliphatic amines.

#### 2.1.4. Calculation of Polarizability Effect Index (PEI)

##### 2.1.4.1. Polarizability Effect Index PEI of Alkyl Groups Attached to the N Atom

Aliphatic amines are polar molecules due to the electronegativity of the N atom being greater than that of the C atom. An intramolecular charge-induced dipole μ<sub>ind</sub> will be generated between N atom and alkyl R, which can be expressed by [eq 4](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq4). ([5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit5)) In aliphatic amines, the χ<sub>N</sub> of N atom is fixed, thus their μ<sub>ind</sub> values can be expressed by only using PEI­(R) values of alkyl groups R.

The PEI­(R) values are calculated by using the method of Cao et al. ([8](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit8)) That is, PEI­(R) = ΣΔPEI­(*i*), in which the ΔPEI­(*i*) value is the PEI increment of the <em>i</em>th carbon atom in the alkyl R. [Table 1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl1) lists the PEI values of some normal alkyl R.

**Table 1.**

PEI Values of Normal Alkyl H­(CH<sub>2</sub>)<sub>*n*</sub> and the ΔPEI Values of the <em>i</em>th Carbon Atom (*n*<sub>*i*</sub>) in Alkyl

<table>
<thead>
<tr><th id="pf-15e839eb1115fb66-1" scope="col"><em>n</em></th><th id="pf-15e839eb1115fb66-2" scope="col">PEI</th><th id="pf-15e839eb1115fb66-3" scope="col"><em>n</em><sub><em>i</em></sub></th><th id="pf-15e839eb1115fb66-4" scope="col">ΔPEI</th><th id="pf-15e839eb1115fb66-5" scope="col"><em>n</em></th><th id="pf-15e839eb1115fb66-6" scope="col">PEI</th><th id="pf-15e839eb1115fb66-7" scope="col"><em>n</em><sub><em>i</em></sub></th><th id="pf-15e839eb1115fb66-8" scope="col">ΔPEI</th><th id="pf-15e839eb1115fb66-9" scope="col"><em>n</em></th><th id="pf-15e839eb1115fb66-10" scope="col">PEI</th><th id="pf-15e839eb1115fb66-11" scope="col"><em>n</em><sub><em>i</em></sub></th><th id="pf-15e839eb1115fb66-12" scope="col">ΔPEI</th><th id="pf-15e839eb1115fb66-13" scope="col"><em>n</em></th><th id="pf-15e839eb1115fb66-14" scope="col">PEI</th><th id="pf-15e839eb1115fb66-15" scope="col"><em>n</em><sub><em>i</em></sub></th><th id="pf-15e839eb1115fb66-16" scope="col">ΔPEI</th></tr>
</thead>
<tbody>
<tr><td headers="pf-15e839eb1115fb66-1">1</td><td headers="pf-15e839eb1115fb66-2">1.0000</td><td headers="pf-15e839eb1115fb66-3">1</td><td headers="pf-15e839eb1115fb66-4">1.00000</td><td headers="pf-15e839eb1115fb66-5">6</td><td headers="pf-15e839eb1115fb66-6">1.2350</td><td headers="pf-15e839eb1115fb66-7">6</td><td headers="pf-15e839eb1115fb66-8">0.00905</td><td headers="pf-15e839eb1115fb66-9">11</td><td headers="pf-15e839eb1115fb66-10">1.2551</td><td headers="pf-15e839eb1115fb66-11">11</td><td headers="pf-15e839eb1115fb66-12">0.00238</td><td headers="pf-15e839eb1115fb66-13">16</td><td headers="pf-15e839eb1115fb66-14">1.2625</td><td headers="pf-15e839eb1115fb66-15">16</td><td headers="pf-15e839eb1115fb66-16">0.00107</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">2</td><td headers="pf-15e839eb1115fb66-2">1.1405</td><td headers="pf-15e839eb1115fb66-3">2</td><td headers="pf-15e839eb1115fb66-4">0.14053</td><td headers="pf-15e839eb1115fb66-5">7</td><td headers="pf-15e839eb1115fb66-6">1.2414</td><td headers="pf-15e839eb1115fb66-7">7</td><td headers="pf-15e839eb1115fb66-8">0.00639</td><td headers="pf-15e839eb1115fb66-9">12</td><td headers="pf-15e839eb1115fb66-10">1.2571</td><td headers="pf-15e839eb1115fb66-11">12</td><td headers="pf-15e839eb1115fb66-12">0.00197</td><td headers="pf-15e839eb1115fb66-13">17</td><td headers="pf-15e839eb1115fb66-14">1.2634</td><td headers="pf-15e839eb1115fb66-15">17</td><td headers="pf-15e839eb1115fb66-16">0.00094</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">3</td><td headers="pf-15e839eb1115fb66-2">1.1887</td><td headers="pf-15e839eb1115fb66-3">3</td><td headers="pf-15e839eb1115fb66-4">0.04813</td><td headers="pf-15e839eb1115fb66-5">8</td><td headers="pf-15e839eb1115fb66-6">1.2461</td><td headers="pf-15e839eb1115fb66-7">8</td><td headers="pf-15e839eb1115fb66-8">0.00475</td><td headers="pf-15e839eb1115fb66-9">13</td><td headers="pf-15e839eb1115fb66-10">1.2587</td><td headers="pf-15e839eb1115fb66-11">13</td><td headers="pf-15e839eb1115fb66-12">0.00166</td><td headers="pf-15e839eb1115fb66-13">18</td><td headers="pf-15e839eb1115fb66-14">1.2642</td><td headers="pf-15e839eb1115fb66-15">18</td><td headers="pf-15e839eb1115fb66-16">0.00084</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">4</td><td headers="pf-15e839eb1115fb66-2">1.2122</td><td headers="pf-15e839eb1115fb66-3">4</td><td headers="pf-15e839eb1115fb66-4">0.02350</td><td headers="pf-15e839eb1115fb66-5">9</td><td headers="pf-15e839eb1115fb66-6">1.2498</td><td headers="pf-15e839eb1115fb66-7">9</td><td headers="pf-15e839eb1115fb66-8">0.00367</td><td headers="pf-15e839eb1115fb66-9">14</td><td headers="pf-15e839eb1115fb66-10">1.2602</td><td headers="pf-15e839eb1115fb66-11">14</td><td headers="pf-15e839eb1115fb66-12">0.00142</td><td headers="pf-15e839eb1115fb66-13">19</td><td headers="pf-15e839eb1115fb66-14">1.2650</td><td headers="pf-15e839eb1115fb66-15">19</td><td headers="pf-15e839eb1115fb66-16">0.00075</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">5</td><td headers="pf-15e839eb1115fb66-2">1.2260</td><td headers="pf-15e839eb1115fb66-3">5</td><td headers="pf-15e839eb1115fb66-4">0.01380</td><td headers="pf-15e839eb1115fb66-5">10</td><td headers="pf-15e839eb1115fb66-6">1.2527</td><td headers="pf-15e839eb1115fb66-7">10</td><td headers="pf-15e839eb1115fb66-8">0.00292</td><td headers="pf-15e839eb1115fb66-9">15</td><td headers="pf-15e839eb1115fb66-10">1.2614</td><td headers="pf-15e839eb1115fb66-11">15</td><td headers="pf-15e839eb1115fb66-12">0.00123</td><td headers="pf-15e839eb1115fb66-13">20</td><td headers="pf-15e839eb1115fb66-14">1.2657</td><td headers="pf-15e839eb1115fb66-15">20</td><td headers="pf-15e839eb1115fb66-16">0.00067</td></tr>
</tbody>
</table>

Take [Figure 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig3)a-c for example; they are butylamine, 2-methyl-1-propylamine, and trimethylamine, respectively, and their molecules have one butyl, one 2-methyl-propyl, and three methyl attached to the N atom, respectively. Thus, their PEI­(R) values are calculated. The obtained values are as follows. PEI­(R)­(*a*) is 1.2122, PEI­(R)­(*b*) is 1.2368 (i.e., 1.1887 + 0.04813), and PEI­(R)­(*d*) is 3.0000 (i.e., 1.0000 × 3).

##### 2.1.4.2. Average Polarization Effect Index (APEI)

The average polarizability effect index (APEI) represents the proportion of intramolecular charge-induced dipole μ<sub>ind</sub> in the whole aliphatic amine molecules, which can be calculated by [eq 10](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq10).

$$
{\mathrm{APEI} = \mathrm{PEI}{(\mathrm{R})}}/n
$$

(10)

where *n* is the carbon atom number in aliphatic amine molecules.

Take [Figure 3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig3)a-c for example; their carbon atom numbers *n* all are 5, and PEI­(R)­(*a*) = 1.2122, PEI­(R)­(*b*) = 1.2368, and PEI­(R)­(*d*) = 3.0000. Thus, APEI­(*a*), APEI­(*b*), and APEI­(*d*) are 1.2122/5 = 0.2442, 1.2368/5 = 0.2474, and 3.0000/5 = 0.6000, respectively.

In this work, parameters PEI­(R) and APEI are used to express intramolecular charge-induced dipole differences in aliphatic amine molecules.

#### 2.1.5. Calculation of N Atomic Influence Factor (*G*<sub>N</sub>)

The N atomic influence factor (*G*<sub>N</sub>) is like the terminal effect (*I*<sub>tg</sub>). ([5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit5)) It means that the influence of the N atom on the property of aliphatic amine gradually decreases with the increase of the number of carbon atoms, resulting in the property of aliphatic amine being close to that of alkane. Therefore, the influence of N atom on the property of aliphatic amine also is considered to be related to the number of carbon atom (*n*), as shown in [eq 11](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq11).

$$
G_{N} = 1/n
$$

(11)

Take 3-methyl-1-hexylamine for example, its carbon atom number *n* = 7, thus its *G*<sub>N</sub> = 1/*n* = 1/7 = 0.1429.

#### 2.1.6. General Equation Expressing the Properties of Aliphatic Amines

Based on [eqs 1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq1) and [3](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq3) and employing the molecular descriptors calculated in [Section 2.1.1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#164934610), we propose [eq 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) to express nonlinear changes in the properties of aliphatic amines and use [eq 13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13) to express linear changes in the properties of aliphatic amines. For convenience, [eqs 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13) are named the “NPAA equation” and “LPAA equation”, respectively (i.e., the abbreviations of “Nonlinear Properties of Aliphatic Amines equation” and “Linear Properties of Aliphatic Amines equation” respectively).

$$
\ln {(P_{(n)})} = a + b{(n)} + c{(S_{\mathrm{CNE}})} + d{(\mathrm{Δ}\mathrm{AOEI})} + e{(\mathrm{PEI})} + f{(\mathrm{APEI})} + g{(G_{\mathrm{N}})}
$$

(12)

$$
P_{\mathrm{LC}{(n)}} = a + b{(n)} + c{(S_{\mathrm{CNE}})} + d{(\mathrm{Δ}\mathrm{AOEI})} + e{(\mathrm{PEI})} + f{(\mathrm{APEI})} + g{(G_{\mathrm{N}})}
$$

(13)

In [eqs 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13), *a*, *b*, *c*, *d*, *e*, *f*, and *g* are coefficients.

### 2.2. Applicability of NPAA and LPAA Equations

#### 2.2.1. Correlation with the Properties of Aliphatic Amines

In order to test the applicability of NPAA and LPAA [eqs 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13), quantitative correlation analysis was conducted using various physicochemical properties of aliphatic amines. First, the ΔAOEI, PEI, APEI, and *G*<sub>N</sub> values were calculated with the methods described in [Section 2.1.1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#164934610), and the *S*<sub>CNE</sub> values were taken from Cao et al. report. ([4](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit4)) Then, using [eqs 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13) as model equations, we performed regression analysis of the nonlinear change properties *P*<sub>(*n*)</sub> and linear change properties *P*<sub>LC(*n*)</sub> of aliphatic amines. The results are given in [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2). These properties, *P*<sub>(*n*)</sub> and *P*<sub>LC(*n*)</sub>, used in [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2) are experimental data collected from the literature, ([12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit12),[13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit13),[15](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit15),[16](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit16)) and the detailed data can be seen in the [Supporting Information](https://pubs.acs.org/acsodf/article-supplement/341563/pdf/ao3c06992_si_001/).

**Table 2.**

Correlation Equations of Nonlinear Change and Linear Change Properties for Aliphatic Amines (C<sub>*n*</sub>H<sub>2<em>n</em>+3</sub>N) (Model Equations: ln­(*P*<sub>(*n*)</sub>) = *a* + *b*(*n*) + *c*(*S*<sub>CNE</sub>) + *d*(ΔAOEI) + *e*(PEI) + *f*(APEI) + *g*(*G*<sub>N</sub>); *P*<sub>LC(*n*)</sub> = *a* + *b*(*n*) + *c*(*S*<sub>CNE</sub>) + *d*(ΔAOEI) + *e*(PEI) + *f*(APEI) + *g*(*G*<sub>N</sub>))

<table>
<thead>
<tr><th id="pf-12acb02f54dc2e37-1" scope="col"></th><th id="pf-12acb02f54dc2e37-2" scope="col"></th><th id="pf-12acb02f54dc2e37-3" scope="col"></th><th colspan="7" id="pf-12acb02f54dc2e37-4" scope="colgroup">ln(<em>P</em><sub>(<em>n</em>)</sub>) = <em>a</em> + <em>b</em>(<em>n</em>) + <em>c</em>(<em>S</em><sub>CNE</sub>) + <em>d</em>(ΔAOEI) + <em>e</em>(PEI) + <em>f</em>(APEI) + <em>g</em>(<em>G</em><sub>N</sub>)</th><th id="pf-12acb02f54dc2e37-5" scope="col"></th><th id="pf-12acb02f54dc2e37-6" scope="col"></th><th id="pf-12acb02f54dc2e37-7" scope="col"></th><th id="pf-12acb02f54dc2e37-8" scope="col"></th><th id="pf-12acb02f54dc2e37-9" scope="col"></th><th id="pf-12acb02f54dc2e37-10" scope="col"></th></tr>
<tr><th id="pf-12acb02f54dc2e37-11" scope="col">no.</th><th id="pf-12acb02f54dc2e37-12" scope="col">property<a href="https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#t2fn1">a</a></th><th id="pf-12acb02f54dc2e37-13" scope="col">range of <em>n</em><a href="https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#t2fn2">b</a></th><th id="pf-12acb02f54dc2e37-14" scope="col"><em>a</em></th><th id="pf-12acb02f54dc2e37-15" scope="col"><em>b</em></th><th id="pf-12acb02f54dc2e37-16" scope="col"><em>c</em></th><th id="pf-12acb02f54dc2e37-17" scope="col"><em>d</em></th><th id="pf-12acb02f54dc2e37-18" scope="col"><em>e</em></th><th id="pf-12acb02f54dc2e37-19" scope="col"><em>f</em></th><th id="pf-12acb02f54dc2e37-20" scope="col"><em>g</em></th><th id="pf-12acb02f54dc2e37-21" scope="col"><em>N</em><a href="https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#t2fn3">c</a></th><th id="pf-12acb02f54dc2e37-22" scope="col"><em>R</em><a href="https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#t2fn3">c</a></th><th id="pf-12acb02f54dc2e37-23" scope="col"><em>S</em><a href="https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#t2fn3">c</a></th><th id="pf-12acb02f54dc2e37-24" scope="col"><em>F</em><a href="https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#t2fn3">c</a></th><th id="pf-12acb02f54dc2e37-25" scope="col">AAE<a href="https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#t2fn4">d</a></th><th id="pf-12acb02f54dc2e37-26" scope="col">AAPE %<a href="https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#t2fn4">d</a></th></tr>
</thead>
<tbody>
<tr><td headers="pf-12acb02f54dc2e37-1 pf-12acb02f54dc2e37-11">1</td><td headers="pf-12acb02f54dc2e37-2 pf-12acb02f54dc2e37-12"><em>T</em><sub>b</sub></td><td headers="pf-12acb02f54dc2e37-3 pf-12acb02f54dc2e37-13">1–30</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-14">4.76335</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-15">–0.00356</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-16">0.50313</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-17">0.29125</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-18">–0.02906</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-19">–0.05750</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-20">0.42771</td><td headers="pf-12acb02f54dc2e37-5 pf-12acb02f54dc2e37-21">80</td><td headers="pf-12acb02f54dc2e37-6 pf-12acb02f54dc2e37-22">0.9979</td><td headers="pf-12acb02f54dc2e37-7 pf-12acb02f54dc2e37-23">0.01614</td><td headers="pf-12acb02f54dc2e37-8 pf-12acb02f54dc2e37-24">2924.25</td><td headers="pf-12acb02f54dc2e37-9 pf-12acb02f54dc2e37-25">5.35</td><td headers="pf-12acb02f54dc2e37-10 pf-12acb02f54dc2e37-26">1.17</td></tr>
<tr><td headers="pf-12acb02f54dc2e37-1 pf-12acb02f54dc2e37-11">2</td><td headers="pf-12acb02f54dc2e37-2 pf-12acb02f54dc2e37-12"><em>n</em><sub>D</sub></td><td headers="pf-12acb02f54dc2e37-3 pf-12acb02f54dc2e37-13">1–36</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-14">0.25395</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-15">–0.00146</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-16">0.04137</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-17">0.03189</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-18">0.00050</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-19">–0.04297</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-20">0.06009</td><td headers="pf-12acb02f54dc2e37-5 pf-12acb02f54dc2e37-21">72</td><td headers="pf-12acb02f54dc2e37-6 pf-12acb02f54dc2e37-22">0.9906</td><td headers="pf-12acb02f54dc2e37-7 pf-12acb02f54dc2e37-23">0.00263</td><td headers="pf-12acb02f54dc2e37-8 pf-12acb02f54dc2e37-24">567.23</td><td headers="pf-12acb02f54dc2e37-9 pf-12acb02f54dc2e37-25">0.0027</td><td headers="pf-12acb02f54dc2e37-10 pf-12acb02f54dc2e37-26">0.19</td></tr>
<tr><td headers="pf-12acb02f54dc2e37-1 pf-12acb02f54dc2e37-11">3</td><td headers="pf-12acb02f54dc2e37-2 pf-12acb02f54dc2e37-12"><em>D</em></td><td headers="pf-12acb02f54dc2e37-3 pf-12acb02f54dc2e37-13">1–18</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-14">–0.44532</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-15">–0.0032</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-16">0.08709</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-17">0.11489</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-18">0.00235</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-19">–0.17358</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-20">0.10237</td><td headers="pf-12acb02f54dc2e37-5 pf-12acb02f54dc2e37-21">71</td><td headers="pf-12acb02f54dc2e37-6 pf-12acb02f54dc2e37-22">0.9902</td><td headers="pf-12acb02f54dc2e37-7 pf-12acb02f54dc2e37-23">0.00847</td><td headers="pf-12acb02f54dc2e37-8 pf-12acb02f54dc2e37-24">533.81</td><td headers="pf-12acb02f54dc2e37-9 pf-12acb02f54dc2e37-25">0.0041</td><td headers="pf-12acb02f54dc2e37-10 pf-12acb02f54dc2e37-26">0.56</td></tr>
<tr><td headers="pf-12acb02f54dc2e37-1 pf-12acb02f54dc2e37-11">4</td><td headers="pf-12acb02f54dc2e37-2 pf-12acb02f54dc2e37-12"><em>T</em><sub>C</sub></td><td headers="pf-12acb02f54dc2e37-3 pf-12acb02f54dc2e37-13">1–16</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-14">5.63571</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-15">–0.0018</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-16">0.31149</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-17">0.24972</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-18">–0.03081</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-19">–0.06859</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-20">0.21747</td><td headers="pf-12acb02f54dc2e37-5 pf-12acb02f54dc2e37-21">28</td><td headers="pf-12acb02f54dc2e37-6 pf-12acb02f54dc2e37-22">0.9979</td><td headers="pf-12acb02f54dc2e37-7 pf-12acb02f54dc2e37-23">0.01125</td><td headers="pf-12acb02f54dc2e37-8 pf-12acb02f54dc2e37-24">829.61</td><td headers="pf-12acb02f54dc2e37-9 pf-12acb02f54dc2e37-25">4.77</td><td headers="pf-12acb02f54dc2e37-10 pf-12acb02f54dc2e37-26">0.83</td></tr>
<tr><td headers="pf-12acb02f54dc2e37-1 pf-12acb02f54dc2e37-11">5</td><td headers="pf-12acb02f54dc2e37-2 pf-12acb02f54dc2e37-12"><em>P</em><sub>C</sub></td><td headers="pf-12acb02f54dc2e37-3 pf-12acb02f54dc2e37-13">1–16</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-14">1.83078</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-15">–0.08403</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-16">–0.0681</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-17">0.26213</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-18">–0.00361</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-19">–0.14656</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-20">0.50374</td><td headers="pf-12acb02f54dc2e37-5 pf-12acb02f54dc2e37-21">28</td><td headers="pf-12acb02f54dc2e37-6 pf-12acb02f54dc2e37-22">0.9932</td><td headers="pf-12acb02f54dc2e37-7 pf-12acb02f54dc2e37-23">0.05285</td><td headers="pf-12acb02f54dc2e37-8 pf-12acb02f54dc2e37-24">255.11</td><td headers="pf-12acb02f54dc2e37-9 pf-12acb02f54dc2e37-25">0.095</td><td headers="pf-12acb02f54dc2e37-10 pf-12acb02f54dc2e37-26">3.09</td></tr>
<tr><td headers="pf-12acb02f54dc2e37-1 pf-12acb02f54dc2e37-11">6</td><td headers="pf-12acb02f54dc2e37-2 pf-12acb02f54dc2e37-12">λ</td><td headers="pf-12acb02f54dc2e37-3 pf-12acb02f54dc2e37-13">1–12</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-14">–0.93989</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-15">0.05581</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-16">–0.46478</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-17">0.54339</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-18">–0.08985</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-19">–0.12948</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-20">–0.04426</td><td headers="pf-12acb02f54dc2e37-5 pf-12acb02f54dc2e37-21">20</td><td headers="pf-12acb02f54dc2e37-6 pf-12acb02f54dc2e37-22">0.9818</td><td headers="pf-12acb02f54dc2e37-7 pf-12acb02f54dc2e37-23">0.03234</td><td headers="pf-12acb02f54dc2e37-8 pf-12acb02f54dc2e37-24">57.93</td><td headers="pf-12acb02f54dc2e37-9 pf-12acb02f54dc2e37-25">0.0031</td><td headers="pf-12acb02f54dc2e37-10 pf-12acb02f54dc2e37-26">2.19</td></tr>
<tr><td headers="pf-12acb02f54dc2e37-1 pf-12acb02f54dc2e37-11">7</td><td headers="pf-12acb02f54dc2e37-2 pf-12acb02f54dc2e37-12"><em>S</em><sub>T</sub></td><td headers="pf-12acb02f54dc2e37-3 pf-12acb02f54dc2e37-13">1–12</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-14">2.16252</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-15">–0.03528</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-16">0.52359</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-17">0.85165</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-18">–0.02943</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-19">–0.41817</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-20">0.74650</td><td headers="pf-12acb02f54dc2e37-5 pf-12acb02f54dc2e37-21">23</td><td headers="pf-12acb02f54dc2e37-6 pf-12acb02f54dc2e37-22">0.9961</td><td headers="pf-12acb02f54dc2e37-7 pf-12acb02f54dc2e37-23">0.01853</td><td headers="pf-12acb02f54dc2e37-8 pf-12acb02f54dc2e37-24">344.13</td><td headers="pf-12acb02f54dc2e37-9 pf-12acb02f54dc2e37-25">0.26</td><td headers="pf-12acb02f54dc2e37-10 pf-12acb02f54dc2e37-26">1.27</td></tr>
<tr><td headers="pf-12acb02f54dc2e37-1 pf-12acb02f54dc2e37-11">8</td><td headers="pf-12acb02f54dc2e37-2 pf-12acb02f54dc2e37-12"><em>C</em><sub>P</sub></td><td headers="pf-12acb02f54dc2e37-3 pf-12acb02f54dc2e37-13">1–24</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-14">3.88041</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-15">0.02343</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-16">0.58990</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-17">0.02996</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-18">–0.00529</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-19">–0.12763</td><td headers="pf-12acb02f54dc2e37-4 pf-12acb02f54dc2e37-20">0.29125</td><td headers="pf-12acb02f54dc2e37-5 pf-12acb02f54dc2e37-21">26</td><td headers="pf-12acb02f54dc2e37-6 pf-12acb02f54dc2e37-22">0.9951</td><td headers="pf-12acb02f54dc2e37-7 pf-12acb02f54dc2e37-23">0.05039</td><td headers="pf-12acb02f54dc2e37-8 pf-12acb02f54dc2e37-24">324.15</td><td headers="pf-12acb02f54dc2e37-9 pf-12acb02f54dc2e37-25">7.89</td><td headers="pf-12acb02f54dc2e37-10 pf-12acb02f54dc2e37-26">3.45</td></tr>
</tbody>
</table>

<table>
<thead>
<tr><th id="pf-6f76303122161a6c-1" scope="col"></th><th id="pf-6f76303122161a6c-2" scope="col"></th><th id="pf-6f76303122161a6c-3" scope="col"></th><th colspan="7" id="pf-6f76303122161a6c-4" scope="colgroup"><em>P</em><sub>LC(<em>n</em>)</sub> = <em>a</em> + <em>b</em>(<em>n</em>) + <em>c</em>(<em>S</em><sub>CNE</sub>) + <em>d</em>(ΔAOEI) + <em>e</em>(PEI) + <em>f</em>(APEI) + <em>g</em>(<em>G</em><sub>N</sub>))</th><th id="pf-6f76303122161a6c-5" scope="col"></th><th id="pf-6f76303122161a6c-6" scope="col"></th><th id="pf-6f76303122161a6c-7" scope="col"></th><th id="pf-6f76303122161a6c-8" scope="col"></th><th id="pf-6f76303122161a6c-9" scope="col"></th><th id="pf-6f76303122161a6c-10" scope="col"></th></tr>
<tr><th id="pf-6f76303122161a6c-11" scope="col"></th><th id="pf-6f76303122161a6c-12" scope="col"></th><th id="pf-6f76303122161a6c-13" scope="col"></th><th id="pf-6f76303122161a6c-14" scope="col"><em>a</em></th><th id="pf-6f76303122161a6c-15" scope="col"><em>b</em></th><th id="pf-6f76303122161a6c-16" scope="col"><em>c</em></th><th id="pf-6f76303122161a6c-17" scope="col"><em>d</em></th><th id="pf-6f76303122161a6c-18" scope="col"><em>e</em></th><th id="pf-6f76303122161a6c-19" scope="col"><em>f</em></th><th id="pf-6f76303122161a6c-20" scope="col"><em>g</em></th><th id="pf-6f76303122161a6c-21" scope="col"><em>N</em></th><th id="pf-6f76303122161a6c-22" scope="col"><em>R</em></th><th id="pf-6f76303122161a6c-23" scope="col"><em>S</em></th><th id="pf-6f76303122161a6c-24" scope="col"><em>F</em></th><th id="pf-6f76303122161a6c-25" scope="col">AAE</th><th id="pf-6f76303122161a6c-26" scope="col">AAPE%</th></tr>
</thead>
<tbody>
<tr><td headers="pf-6f76303122161a6c-1 pf-6f76303122161a6c-11">9</td><td headers="pf-6f76303122161a6c-2 pf-6f76303122161a6c-12"><em>V</em><sub>c</sub></td><td headers="pf-6f76303122161a6c-3 pf-6f76303122161a6c-13">1–14</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-14">84.62657</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-15">59.24207</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-16">–12.7078</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-17">–0.20054</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-18">–5.96167</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-19">36.59312</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-20">–25.8733</td><td headers="pf-6f76303122161a6c-5 pf-6f76303122161a6c-21">27</td><td headers="pf-6f76303122161a6c-6 pf-6f76303122161a6c-22">0.9983</td><td headers="pf-6f76303122161a6c-7 pf-6f76303122161a6c-23">12.28</td><td headers="pf-6f76303122161a6c-8 pf-6f76303122161a6c-24">1002.70</td><td headers="pf-6f76303122161a6c-9 pf-6f76303122161a6c-25">8.32</td><td headers="pf-6f76303122161a6c-10 pf-6f76303122161a6c-26">2.16</td></tr>
<tr><td headers="pf-6f76303122161a6c-1 pf-6f76303122161a6c-11">10</td><td headers="pf-6f76303122161a6c-2 pf-6f76303122161a6c-12"><em>H</em><sub>f</sub></td><td headers="pf-6f76303122161a6c-3 pf-6f76303122161a6c-13">1–24</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-14">–44.731</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-15">–20.3317</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-16">6.65019</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-17">98.86474</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-18">6.62091</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-19">68.09713</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-20">–39.3626</td><td headers="pf-6f76303122161a6c-5 pf-6f76303122161a6c-21">28</td><td headers="pf-6f76303122161a6c-6 pf-6f76303122161a6c-22">0.9994</td><td headers="pf-6f76303122161a6c-7 pf-6f76303122161a6c-23">3.99</td><td headers="pf-6f76303122161a6c-8 pf-6f76303122161a6c-24">2834.76</td><td headers="pf-6f76303122161a6c-9 pf-6f76303122161a6c-25">2.71</td><td headers="pf-6f76303122161a6c-10 pf-6f76303122161a6c-26">3.60</td></tr>
<tr><td headers="pf-6f76303122161a6c-1 pf-6f76303122161a6c-11">11</td><td headers="pf-6f76303122161a6c-2 pf-6f76303122161a6c-12"><em>G</em><sub>f</sub></td><td headers="pf-6f76303122161a6c-3 pf-6f76303122161a6c-13">1–14</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-14">–52.9695</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-15">6.8301</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-16">23.1459</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-17">64.3322</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-18">7.5584</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-19">81.0863</td><td headers="pf-6f76303122161a6c-4 pf-6f76303122161a6c-20">–33.6568</td><td headers="pf-6f76303122161a6c-5 pf-6f76303122161a6c-21">25</td><td headers="pf-6f76303122161a6c-6 pf-6f76303122161a6c-22">0.9940</td><td headers="pf-6f76303122161a6c-7 pf-6f76303122161a6c-23">4.37</td><td headers="pf-6f76303122161a6c-8 pf-6f76303122161a6c-24">249.00</td><td headers="pf-6f76303122161a6c-9 pf-6f76303122161a6c-25">2.64</td><td headers="pf-6f76303122161a6c-10 pf-6f76303122161a6c-26">3.91</td></tr>
</tbody>
</table>

a

*T*<sub>b</sub>, normal boiling point (K); *n*<sub>D</sub>, refractive index (293.15 K); *D*, liquid density (g·cm<sup>–3</sup>, 293.15 K); *T*<sub>c</sub>, critical temperature (K); *P*<sub>c</sub>, critical pressure (MPa); λ, liquid thermal conductivity (W·m<sup>–1</sup>·K<sup>–1</sup>, 298.15 K); *S*<sub>T</sub>, surface tension (mN·m<sup>–1</sup>, 298.15 K); *C*<sub>p</sub>, liquid heat capacity (J·mol<sup>–1</sup>·K<sup>–1</sup>, 298.15 K); *V*<sub>c</sub>, critical volume (cm<sup>3</sup>·mol<sup>–1</sup>); *H*<sub>f</sub>, gas enthalpy of formation (kJ·mol<sup>–1</sup>, 298.15 K); *G*<sub>f</sub>, gas Gibbs energy of formation (kJ·mol<sup>–1</sup>, 298.15 K). These properties data are listed in [Table S1](https://pubs.acs.org/acsodf/article-supplement/341563/pdf/ao3c06992_si_001/) in the Supporting Information.

b

Carbon atom number range.

c

*R*, *S*, *N*, and *F* are correlation coefficient, standard error, number of data points and Fisher test, respectively.

d

AAE and AAPE % are average absolute error and average absolute percentage error between the experimental value (*P*<sub>exp.</sub>) and calculated value (*P*<sub>cal.</sub>), respectively.

In [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2), the 10 correlation coefficients (*R*) (except for λ property) are above 0.99 for the 11 properties of aliphatic amines, indicating that [eqs 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13) can be used to express the regularity of nonlinear change and linear change properties of aliphatic amines respectively. The correlation coefficient *R* is 0.9818 for λ (eq 6 of [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2)), being still good. Since the data distribution ranges of λ (liquid thermal conductivity, W·m<sup>–1</sup>·K<sup>–1</sup>, 298.15 K) are narrow, in 0.1140 to 0.1997, in addition, only 20 experimental data are collected for regression, and the data are less so that the correlation coefficient of the equation is less than 0.99. However, its calculation accuracy is good, in which the average absolute percentage error (AAPE) of λ is only 2.19% for 20 compounds used in eq 6 of [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2). The results of [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2) show that all AAPEs are less than 4.0%, and nonlinear change and linear change properties of aliphatic amines (including primary, secondary, and tertiary amines) all can be correlated with the six parameters *n*, *S*<sub>CNE</sub>, ΔAOEI, PEI, APEI, and *G*<sub>N</sub>. [Figures 4](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig4) and [5](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig5) are plots of experimental versus calculated values of *T*<sub>b</sub> and *H*<sub>f</sub> of aliphatic amines, respectively.

![Figure 4](acquisition/assets-2026-09-15/9d5acf039b677f24-http-1.bin)

**Figure 4.**

Plot of experimental *T*<sub>b,exp</sub> versus calculated *T*<sub>b,cal</sub> values of aliphatic amines.

![Figure 5](acquisition/assets-2026-09-15/3bff247467b80e71-http-1.bin)

**Figure 5.**

Plot of experimental *H*<sub>f,exp</sub> versus calculated *H*<sub>f,cal</sub> values of aliphatic amines.

In the model [eqs 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13), the parameters *n* and *S*<sub>CNE</sub> express the influence of carbon atoms in molecules on the property of aliphatic amines, ΔAOEI expresses the influence of molecular skeleton differences on the property, PEI and APEI express the influence of intramolecular charge-induced dipole differences on the property, and *G*<sub>N</sub> expresses the influence of nitrogen atom in molecules on the property.

#### 2.2.2. Relationship between Properties of Aliphatic Amines

[Equations 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13) indicate that both nonlinear and linear change properties of aliphatic amines can be correlated with the six parameters *n*, *S*<sub>CNE</sub>, ΔAOEI, PEI, APEI, and *G*<sub>N</sub>, which means that, using the parameters *n*, *S*<sub>CNE</sub>, ΔAOEI, PEI, APEI, and *G*<sub>N</sub>, we can link the change regularities of different properties of aliphatic amines.

##### 2.2.2.1. Relationship between Nonlinear Change Properties of Aliphatic Amines

Let one property of aliphatic amines be *P*<sub>(*n*)</sub> (e.g., boiling point *T*<sub>b</sub>) and the other be *P*′<sub>(*n*)</sub> (e.g., critical temperature *T*<sub>c</sub>), basing on [eq 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12), we can theoretically deduce [eqs 14](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq14) and [15](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq15).

$$
{\lbrack\ln {(P_{(n)})} - \ln {(P_{(n)}')}\rbrack} = {(a - a')} + {(b - b')}n + {(c - c')}S_{\mathrm{CNE}} + {(d - d')}\mathrm{Δ}\mathrm{AOEI} + {(e - e')}\mathrm{PEI} + {(f - f')}\mathrm{APEI} + {(g - g')}G_{\mathrm{N}} = a_{\mathrm{r}} + b_{\mathrm{r}}n + c_{\mathrm{r}}S_{\mathrm{CNE}} + d_{\mathrm{r}}\mathrm{Δ}\mathrm{AOEI} + e_{\mathrm{r}}\mathrm{PEI} + f_{\mathrm{r}}\mathrm{APEI} + g_{\mathrm{r}}G_{\mathrm{N}}
$$

(14)

$$
{\lbrack\ln {(P_{(n)})} + \ln {(P_{(n)}')}\rbrack} = {(a + a')} + {(b + b')}n + {(c + c')}S_{\mathrm{CNE}} + {(d + d')}{\mathrm{Δ}\mathrm{AOEI}} + {(e + e')}\mathrm{PEI} + {(f + f')}\mathrm{APEI} + {(g + g')}G_{\mathrm{N}} = a_{\mathrm{s}} + b_{\mathrm{s}}n + c_{\mathrm{s}}S_{\mathrm{CNE}} + d_{\mathrm{s}}\mathrm{Δ}\mathrm{AOEI} + e_{\mathrm{s}}\mathrm{PEI} + f_{\mathrm{s}}\mathrm{APEI} + g_{\mathrm{s}}G_{\mathrm{N}}
$$

(15)

In [eq 14](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq14), *a*<sub>r</sub> = *a* – *a*′, *b*<sub>r</sub> = *b* – *b*′, *c*<sub>r</sub> = *c* – *c*′, *d*<sub>r</sub> = *d* – *d*′, *e*<sub>r</sub> = *e* – *e*′, *f*<sub>r</sub> = *f* – *f*′, and *g*<sub>r</sub> = *g* – *g*′, while in [eq 15](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq15), *a*<sub>s</sub> = *a* + *a*′, *b*<sub>s</sub> = *b* + *b*′, *c*<sub>s</sub> = *c* + *c*′, *d*<sub>s</sub> = *d* + *d*′, *d*<sub>s</sub> = *e* + *e*′, *f*<sub>s</sub> = *f* + *f*′, and *g*<sub>s</sub> = *g* + *g*′. For the two given physicochemical properties, *P*<sub>(*n*)</sub> and *P*′<sub>(*n*)</sub>, of aliphatic amines, coefficients *a*<sub>r</sub>, *b*<sub>r</sub>, *c*<sub>r</sub>, *d*<sub>r</sub>, *e*<sub>r</sub>, *f*<sub>r</sub>, *g*<sub>r</sub>, *a*<sub>s</sub>, *b*<sub>s</sub>, *c*<sub>s</sub>, *d*<sub>s</sub>, *e*<sub>s</sub>, *f*<sub>s</sub>, and *g*<sub>s</sub> can be obtained employing the regression method.

Take critical temperature *T*<sub>c</sub> for example, the relationship between *T*<sub>c</sub> and boiling point *T*<sub>b</sub> of aliphatic amines can be expressed by [eq 16](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq16).

$$
\ln {(T_{\mathrm{c}})} = 4.1099 - 0.0025n + 0.1755S_{\mathrm{CNE}} + 0.1636\mathrm{Δ}{\mathrm{A}\mathrm{O}\mathrm{E}\mathrm{I}} - 0.0200{\mathrm{P}\mathrm{E}\mathrm{I}} - 0.0530{\mathrm{A}\mathrm{P}\mathrm{E}\mathrm{I}} + 0.1171G_{\mathrm{N}} + 0.3106\hspace{0.25em}\ln {(T_{\mathrm{b}})}\hspace{1em}R = 0.9980,S = 0.0111,N = 28,F = 728.23
$$

(16)

Taking [eq 16](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq16) as a model equation and using the experimental *T*<sub>b</sub> values to calculate the critical temperature *T*<sub>c</sub> of aliphatic amines, we obtained the AAE and AAPE % at 4.49 K and 0.78% for the 28 compounds used in [eq 16](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq16), respectively.

##### 2.2.2.2. Relationship between Nonlinear and Linear Change Properties of Aliphatic Amines

By combining [eqs 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13) and using the method described in [Section 2.2.2.1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#164934652), we can obtain [eqs 17](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq17) and [18](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq18).

$$
{\lbrack P_{\mathrm{LC}{(n)}} - \ln {(P_{(n)}')}\rbrack} = {(a - a')} + {(b - b')}n + {(c - c')}S_{\mathrm{CNE}} + {(d - d')}{\mathrm{Δ}\mathrm{AOEI}} + {(e - e')}\mathrm{PEI} + {(f - f')}\mathrm{APEI} + {(g - g')}G_{\mathrm{N}} = a_{\mathrm{r}} + b_{\mathrm{r}}n + c_{\mathrm{r}}S_{\mathrm{CNE}} + d_{\mathrm{r}}{\mathrm{Δ}\mathrm{AOEI}} + e_{\mathrm{r}}\mathrm{PEI} + f_{\mathrm{r}}\mathrm{APEI} + g_{\mathrm{r}}G_{\mathrm{N}}
$$

(17)

$$
{\lbrack P_{\mathrm{LC}{(n)}} + \ln {(P_{(n)}')}\rbrack} = {(a + a')} + {(b + b')}n + {(c + c')}S_{\mathrm{CNE}} + {(d + d')}\mathrm{Δ}\mathrm{AOEI} + {(e + e')}\mathrm{PEI} + {(f + f')}\mathrm{APEI} + {(g + g')}G_{\mathrm{N}} = a_{\mathrm{s}} + b_{\mathrm{s}}n + c_{\mathrm{s}}S_{\mathrm{CNE}} + d_{\mathrm{s}}\mathrm{Δ}\mathrm{AOEI} + e_{\mathrm{s}}\mathrm{PEI} + f_{\mathrm{s}}\mathrm{APEI} + g_{\mathrm{s}}G_{\mathrm{N}}
$$

(18)

In [eqs 17](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq17) and [18](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq18), for the two given physicochemical properties, *P*<sub>LC(*n*)</sub> and *P*′<sub>(*n*)</sub>, of aliphatic amines, coefficients *a*<sub>r</sub>, *b*<sub>r</sub>, *c*<sub>r</sub>, *d*<sub>r</sub>, *e*<sub>r</sub>, *f*<sub>r</sub>, *g*<sub>r</sub>, *a*<sub>s</sub>, *b*<sub>s</sub>, *c*<sub>s</sub>, *d*<sub>s</sub>, *e*<sub>s</sub>, and *g*<sub>s</sub> can be obtained employing the regression method.

Take critical volume *V*<sub>c</sub> for example, the relationship between *V*<sub>c</sub> and boiling point *T*<sub>b</sub> of aliphatic amines can be expressed by [eq 19](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq19).

$$
V_{\mathrm{c}} = 1365.62 + 60.6650n + 93.1202S_{\mathrm{CNE}} + 71.5426\mathrm{Δ}\mathrm{AOEI} - 14.534\mathrm{PEI} + 21.8576\mathrm{APEI} + 52.0910G_{\mathrm{N}} - 258.094\hspace{0.25em}\ln {(T_{\mathrm{b}})}\hspace{1em}R = 0.9984,S = 12.35,N = 27,F = 839.94
$$

(19)

Taking [eq 19](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq19) as a model equation and using the experimental *T*<sub>b</sub> values to calculate the critical volume *V*<sub>c</sub> of aliphatic amines, we obtained the AAE and AAPE % at 8.11 cm<sup>3</sup> mol<sup>–1</sup> and 2.16% for the 27 compounds used in [eq 19](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq19), respectively.

#### 2.2.3. Prediction of Properties of Aliphatic Amines

It should be pointed out that due to the lack of experimental data on the properties of aliphatic amines, there is less research on quantitative structure–property relationship (QSPR) via only employing aliphatic amines. Therefore, it is difficult to compare the results of this work with those reported in other works because the data sets and number of variables employed in the various works were different. For example, Cordes and Rarey ([17](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit17)) compared some group contribution methods for predicting the boiling points of acyclic alkanes and observed the average absolute errors ranging from 6.5 to 26.7 K in the mentioned methods. In this work, the average absolute error is 5.53 K for the boiling points of aliphatic amines. We also noticed that, in some reports, the QSPR involves the property of amines. Here, we make a rough comparison. He et al. ([18](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit18)) predicted the critical properties of organic compounds based on group contribution theory. The experimental critical temperatures *T*<sub>c</sub> of 169 compounds as well as experimental critical pressures *P*<sub>c</sub> of 152 compounds were predicted, and AAPE values of 0.54% for *T*<sub>c</sub> and 2.19% for *P*<sub>c</sub> were obtained, in which 44 first-level group contribution parameters and 11 s-level group contribution parameters were employed. In this work, the AAPE values are 0.83% for *T*<sub>c</sub> and 3.09% for *P*<sub>c</sub>, respectively. Zhou et al. ([19](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit19)) applied a support vector machine (SVM) combined with genetic algorithm method to build the models for predicting gas–liquid critical temperatures *T*<sub>c</sub> of organic compounds (including hydrocarbons, aldehydes, alcohols, acids, amines, benzenes, sulfur compounds) and obtained S = 0.027 (log unit, 10<sup>0.027</sup> = 1.064). In this work, S = 0.01125 (ln unit, *e*<sup>0.01125</sup> = 1.011). Therefore, the model equations in [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2) are reliable.

Employing the correlation equations in [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2), we can predict the properties of aliphatic amines. The predicted results are listed in the [Supporting Information](https://pubs.acs.org/acsodf/article-supplement/341563/pdf/ao3c06992_si_001/). These properties involve 107 normal boiling points (105 primary amines,1 secondary amine, and 1 tertiary amine), 10 refractive indexes, 11 liquid densities, 54 critical temperatures, 54 critical pressures, 62 liquid thermal conductivities, 59 surface tensions, 56 heat capacities, 55 critical volumes, 54 gas enthalpies of formation, and 57 gas Gibbs energies of formation for primary, secondary, and tertiary amines (a total of 579 values), which have not been experimentally determined yet.

Take primary amines as an example, their normal boiling points are predicted as follows.

First, the molecular structures of the primary amines are constructed. Lu et al. ([20](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit20)) investigated QSPR of 138 alcohols. Here, we take the alcohols reported by Lu ([20](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit20)) as model molecules and obtain primary amine molecules by replacing group OH with group NH<sub>2</sub> (total of 141 samples).

Second, the molecular descriptors, *n*, *S*<sub>CNE</sub>, ΔAOEI, PEI, APEI, and *G*<sub>N</sub>, are calculated with the methods described in [Section 2.1.1](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#164934610).

And then the boiling points of primary amines are predicted by using eq 1 in [Table 2](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#tbl2), as shown in [eq 20](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq20). The predicted results are listed in [Table S2](https://pubs.acs.org/acsodf/article-supplement/341563/pdf/ao3c06992_si_001/) in the Supporting Information.

$$
\ln {(T_{\mathrm{b}})} = 4.76335 - 0.00356n + 0.50313S_{\mathrm{CNE}} + 0.29125\mathrm{Δ}\mathrm{AOEI} - 0.02906\mathrm{PEI} - 0.05750\mathrm{APEI} + 0.42771G_{\mathrm{N}}
$$

(20)

For the 141 primary amines, only 36 samples have experimental *T*<sub>b</sub> values, the *T*<sub>b</sub> values of the other 105 samples have not been experimentally determined yet. As for the 36 primary amines with experimental values, the average absolute error between the predicted and experimental values is 3.47 K, indicating that the predicted values are reasonable. To further test the reliability of the predicted *T*<sub>b</sub> values, we compare the *T*<sub>b</sub> values of primary amines to that of alcohols. The molecular structure of primary amines is similar to that of aliphatic alcohols, so their boiling points have a linear relationship theoretically. [Figure 6](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig6) is the plot of experimental boiling points of 32 primary amines versus that of 32 aliphatic alcohols (carbon atom number range, C<sub>4</sub>–C<sub>20</sub>), indicating an excellent linear relationship.

![Figure 6](acquisition/assets-2026-09-15/6f1050682c331da7-http-1.bin)

**Figure 6.**

Plot of experimental boiling points *T*<sub>b</sub> of 32 primary amines (RNH<sub>2</sub>) versus that of 32 aliphatic alcohols (ROH) (carbon atom number range C<sub>4</sub>–C<sub>20</sub>).

When we plotted the predicted boiling point (*T*<sub>b, pred</sub>) values of primary amines against the experimental boiling point values (*T*<sub>b, exp</sub>) of aliphatic alcohols, ([20](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit20)) we still obtained a good linear relationship (as shown in [Figure 7](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig7)). From the slopes and intercepts of [Figures 6](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig6) and [7](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig7), it can be seen that the predicted boiling point values of primary amines in this article are reliable.

![Figure 7](acquisition/assets-2026-09-15/a5075da4a524b675-http-1.bin)

**Figure 7.**

Plot of predicted boiling points *T*<sub>b, pred</sub> of primary amines (RNH<sub>2</sub>) versus experimental boiling points *T*<sub>b,exp</sub> of aliphatic alcohols (ROH) (carbon atom number range C<sub>4</sub>–C<sub>20</sub>).

We noticed that the experimental boiling points of dioctadecanamine (C<sub>36</sub>H<sub>75</sub>N) and tridodecylamine (C<sub>36</sub>H<sub>75</sub>N) are 541.15 K (2 mmHg) and 493.15 K (0.03 mmHg) in the literature, ([12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit12)) respectively, which are the boiling point values under reduced pressure. Their normal boiling points, calculated by this work, are 788.42 and 757.44 K, respectively.

Additionally, we also noticed that the liquid densities (g cm<sup>–3</sup>, 293.15 K) of heptadecanamine (C<sub>17</sub>H<sub>37</sub>N) and octadecanamine (C<sub>18</sub>H<sub>39</sub>N), reported in the literature, ([12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit12)) are 0.8510 and 0.8618, respectively. However, the calculated values in this work are 0.8154 and 0.8171, respectively. To verify the rationality of the calculated values, we plotted the experimental and calculated densities of *n*-alkyl primary amines against the carbon atom numbers respectively, and obtained [Figure 8](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig8). It is observed, from [Figure 8](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#fig8), that the experimental densities of *n*-alkyl primary amines (C<sub>1</sub>–C<sub>16</sub>) steadily increase with the increase of carbon atom number, while the densities of heptadecanamine (C<sub>17</sub>) and octadecanamine (C<sub>18</sub>) suddenly increase, which is not reasonable. However, the calculated densities of *n*-alkyl primary amines steadily increase going from carbon atom C<sub>1</sub> to C<sub>18</sub>, showing a regular change, which is reasonable, that is, the liquid densities of heptadecanamine and octadecanamine should be 0.8154 and 0.8171, respectively. Maybe the values of 0.8510 and 0.8618 were entered incorrectly by the editor of the literature. ([12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#cit12))

![Figure 8](acquisition/assets-2026-09-15/f1713b6bde14be52-http-1.bin)

**Figure 8.**

Plot of densities versus carbon atom number of *n*-alkyl primary amines (O represents the experimental value, and Δ represents the calculated value).

## 3. Conclusions

The above research results show that the various nonlinear change properties of aliphatic amines (involving primary, secondary, and tertiary amines) can be expressed by using the general NPAA eq ([eq 12](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq12)), while the various linear change properties of aliphatic amines (involving primary, secondary, and tertiary amines) can be expressed by using the general LPAA eq ([eq 13](https://pubs.acs.org/acsodf/article/8/51/49088/341563/General-Equation-to-Estimate-the-Physicochemical#jumplink-eq13)). Both NPAA and LPAA equations all have the same parameters, *n*, *S*<sub>CNE</sub>, ΔAOEI, PEI, APEI, and *G*<sub>N</sub>, which can be directly calculated with molecular structures. The parameters *n* and *S*<sub>CNE</sub> express the influence of carbon atoms in molecules on the property of aliphatic amines, ΔAOEI expresses the influence of molecular skeleton differences on their property, PEI and APEI express the influence of intramolecular charge-induced dipole differences on their property, and *G*<sub>N</sub> expresses the influence of nitrogen atom in molecules on their property. Furthermore, employing the six parameters *n*, *S*<sub>CNE</sub>, ΔAOEI, PEI, APEI, and *G*<sub>N</sub>, a quantitative correlation equation can be established between any two properties of aliphatic amines.

This work established a general equation to express changes in the physicochemical properties of aliphatic amines and provided a simple and convenient prediction method for the properties of aliphatic amines. Maybe this method can provide a reference for the establishment of property estimation for other substituted alkanes.

## Supporting Information

The Supporting Information is available free of charge at [https://pubs.acs.org/doi/10.1021/acsomega.3c06992](https://pubs.acs.org/doi/10.1021/acsomega.3c06992?goto=supporting-info).

- Physicochemical properties of aliphatic amines and the predicted values of aliphatic amines (Tables S1 and S2) ([PDF](https://pubs.acs.org/acsodf/article-supplement/341563/pdf/ao3c06992_si_001/))

## Acknowledgements

The project was supported by Hunan Natural Science Foundation (2020JJ5155), Research Foundation of Education Bureau of Hunan Province, China (grant no. 20B224), and National Natural Science Foundation of China (21672058).

## Supporting Information

[sifile1](https://pubs.acs.org/acsodf/article-supplement/341563/pdf/ao3c06992_si_001/)- pdf file

## References (20 total, showing 20)

1. Nieto-Draghi, C.; Fayet, G.; Creton, B.; Rozanska, X.; Rotureau, P.; Hemptinne, J.-C.; Ungerer, P.; Rousseau, B.; Adamo, C. A General Guidebook for the Theoretical Prediction of Physicochemical Properties of Chemicals for Regulatory Purposes. Chem. Rev. 2015, 115, 13093-13164, [ https://doi.org/10.1021/acs.chemrev.5b00215](https://doi.org/10.1021/acs.chemrev.5b00215).

2. Katritzky, A. R.; Kuanar, M.; Slavov, S.; Hall, C. D.; Karelson, M.; Kahn, I.; Dobchev, D. A. Quantitative Correlation of Physical and Chemical Properties with Chemical Structure: Utility for Prediction. Chem. Rev. 2010, 110, 5714-5789, [ https://doi.org/10.1021/cr900238d](https://doi.org/10.1021/cr900238d).

3. Kontogeorgis, G. M.; Dohrn, R.; Economou, I. G.; Hemptinne, J.-C.; Kate, A.; Kuitunen, S.; Mooijer, M.; Žilnik, L. F.; Vesovic, V. Industrial Requirements for Thermodynamic and Transport Properties: 2020. Ind. Eng. Chem. Res. 2021, 60, 4987-5013, [ https://doi.org/10.1021/acs.iecr.0c05356](https://doi.org/10.1021/acs.iecr.0c05356).

4. Cao, C.-T.; Cao, C. General Equation to Express Changes in the Physicochemical Properties of Organic Homologues. ACS Omega 2022, 7 (30), 26670-26679, [ https://doi.org/10.1021/acsomega.2c02828](https://doi.org/10.1021/acsomega.2c02828).

5. Cao, C.-T.; Zhang, L.; Cao, C. Modified NPOH Equation Showing Terminal Effect: Boiling point of homologs monosubstituted alkanes (RX). J. Phys. Org. Chem. 2023, 36 (5), e4482, [ https://doi.org/10.1002/poc.4482](https://doi.org/10.1002/poc.4482).

6. Wu, Y.-x.; Cao, C.; Yuan, H. Equalized Electronegativity Based on the Valence Electrons and Its Application. Chin. J. Chem. Phys. 2011, 24 (1), 31-39, [ https://doi.org/10.1088/1674-0068/24/01/31-39](https://doi.org/10.1088/1674-0068/24/01/31-39).

7. Cao, C.-T.; Chen, M.; Fang, Z.; Au, C.; Cao, C. Relationship Investigation between C­(sp2)-X and C­(sp3)-X Bond Energies Based on Substituted Benzene and Methane. ACS Omega 2020, 5 (30), 19304-19311, [ https://doi.org/10.1021/acsomega.0c02964](https://doi.org/10.1021/acsomega.0c02964).

8. Cao, C.; Li, Z. Molecular Polarizability I: Relationship to Water Solubility of Alkanes and Alcohols. J. Chem. Inf. Comput. Sci. 1998, 38, 1-7, [ https://doi.org/10.1021/ci9601729](https://doi.org/10.1021/ci9601729).

9. Cao, C.-T.; Cao, C. New Method of NPOH Equation-Based to Estimate the Physicochemical Properties of Noncyclic Alkanes. ACS Omega 2023, 8 (7), 6492-6506, [ https://doi.org/10.1021/acsomega.2c06856](https://doi.org/10.1021/acsomega.2c06856).

10. Tran, K. V. B.; Sato, M.; Yanase, K.; Yamaguchi, T.; Machida, H.; Norinaga, K. Density and Viscosity Calculation of a Quaternary System of Amine Absorbents before and after Carbon Dioxide Absorption. J. Chem. Eng. Data 2021, 66 (8), 3057-3071, [ https://doi.org/10.1021/acs.jced.1c00195](https://doi.org/10.1021/acs.jced.1c00195).

11. Kamruzzaman, M.; Takahama, S.; Dillner, A. M. Quantification of Amine Functional Groups and Their Influence on OM/OC in the IMPROVE Network. Atmos. Environ. 2018, 172, 124-132, [ https://doi.org/10.1016/j.atmosenv.2017.10.053](https://doi.org/10.1016/j.atmosenv.2017.10.053).

12. CRC Handbook of Chemistry and Physics, (91) st ed.; Haynes, W. M. , Ed.; CRC Press, 2011; pp 6–58, 6–73, 10–199, 10–216, 5–68.

13. Yaws, C. L. Chemical Properties Handbook, McGraw-Hill Book Co., Beijing 1999; pp 185–531.

14. Yuan, H.; Cao, C. Topological Indices Based on Vertex, Edge, Ring, and Distance: Application to Various Physicochemical Properties of Diverse Hydrocarbons. J. Chem. Inf. Comput. Sci. 2003, 43, 501-512, [ https://doi.org/10.1021/ci0202988](https://doi.org/10.1021/ci0202988).

15. Dean, J. A. Lange’s Handbook of Chemistry, (15) st ed.; McGraw-Hill Book Co., Beijing 1999; pp 5.90–5.154, 6.1–6.143.

16. Lu, H. Handbook of Basic Data for Petrochemical Industry; Chemical Industry Press: Beijing, 1982; pp 135–189.

17. Cordes, W.; Rarey, J. A New Method for the Estimation of the Normal Boiling Point of Nonelectrolyte Organic Compounds. Fluid Phase Equilib. 2002, 201, 409-433, [ https://doi.org/10.1016/S0378-3812(02)00050-X](https://doi.org/10.1016/S0378-3812(02)00050-X).

18. He, M.; Wang, C.; Chen, J.; Liu, X. Prediction of the Critical Properties of Mixtures Based on Group Contribution Theory. J. Mol. Liq. 2018, 271, 313-318, [ https://doi.org/10.1016/j.molliq.2018.08.048](https://doi.org/10.1016/j.molliq.2018.08.048).

19. Zhou, L.; Wang, B.; Jiang, J.; Pan, Y.; Wang, Q. Quantitative Structure-Property Relationship (QSPR) Study for Predicting Gas-Liquid Critical Temperatures of Organic Compounds. Thermochim. Acta 2017, 655, 112-116, [ https://doi.org/10.1016/j.tca.2017.06.021](https://doi.org/10.1016/j.tca.2017.06.021).

20. Lu, C.; Guo, W.; Wang, Y.; Yin, C. Novel Distance-Based Atom-Type Topological Indices *DAI* for QSPR/QSAR Studies of Alcohols. J. Mol. Model. 2006, 12, 749-756, [ https://doi.org/10.1007/s00894-005-0089-4](https://doi.org/10.1007/s00894-005-0089-4).
