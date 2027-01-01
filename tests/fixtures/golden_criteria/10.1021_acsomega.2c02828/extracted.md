---
title: "General Equation to Express Changes in the Physicochemical Properties of Organic Homologues"
authors: "Cao, Chao-Tun, Cao, Chenzhong"
journal: "ACS Omega"
doi: "10.1021/acsomega.2c02828"
publication_dates: [{"kind": "unspecified", "value": "2022/08/02", "source": "citation_publication_date"}, {"kind": "unspecified", "value": "2022-07-25", "source": "publish_date"}]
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
token_estimate: 24334
---

# General Equation to Express Changes in the Physicochemical Properties of Organic Homologues

Chao-Tun Cao

Key Laboratory of Theoretical Organic Chemistry and Function Molecule, Ministry of Education, School of Chemistry and Chemical Engineering, Hunan University of Science and Technology, Xiangtan 411201, China

Chenzhong Cao \*

Key Laboratory of Theoretical Organic Chemistry and Function Molecule, Ministry of Education, School of Chemistry and Chemical Engineering, Hunan University of Science and Technology, Xiangtan 411201, China

\*Email: [czcao@hnust.edu.cn](mailto:czcao@hnust.edu.cn).

[ https://orcid.org/0000-0001-5224-7716 ](https://orcid.org/0000-0001-5224-7716)

**COI Statement:** The authors declare no competing financial interest.

## Abstract

Changes in various physicochemical properties (*P*<sub>(*n*)</sub>) of organic compounds with the number of carbon atoms (*n*) can be roughly divided into linear and nonlinear changes. To date, there has been no general equation to express nonlinear changes in the properties of organic homologues. This study proposes a general equation expressing nonlinear changes in the physicochemical properties of organic homologues, including boiling point, viscosity, ionization potential, and vapor pressure, named the “NPOH equation”, as follows: *P*<sub>(n)</sub> = *P*<sub>(1)</sub>*α*<sup>*n – 1*</sup>*e*<sup>∑<sup>n</sup><sub>i=2</sub>(*β*/(*i* – 1))</sup> where α and β are adjustable parameters, and *P*<sub>(1)</sub> represents the property of the starting compound (pseudo-value at *n* = 1) of each homologue. The results show that various nonlinear changes in the properties of homologues can be expressed by the NPOH equation. Linear and nonlinear changes in the properties of homologues can all be correlated with *n* and the “sum of carbon number effects”, ∑<sup>n</sup><sub>i=2</sub>(1/i – 1). Using these two parameters, a quantitative correlation equation can be established between any two properties of each homologue, providing convenient mutual estimation of the properties of a homologue series. The NPOH equation can also be used in property correlation for structures with functionality located elsewhere along a linear alkyl chain as well as for branched organic compounds. This work can provide new perspectives for studying quantitative structure–property relationships.

## Visual Abstract

![Visual Abstract](https://acs.silverchair-cdn.com/acs/content_public/journal/acsodf/7/30/10.1021_acsomega.2c02828/3/m_ao2c02828_0001.png?Expires=1798959228)

**Subjects** [Physicochemical properties](https://pubs.acs.org/search-results?page=1&tax=1309), [Critical constants](https://pubs.acs.org/search-results?page=1&tax=170), [Transition temperature](https://pubs.acs.org/search-results?page=1&tax=2885), [Hydrocarbons](https://pubs.acs.org/search-results?page=1&tax=347), [Quantitative structure property relationship](https://pubs.acs.org/search-results?page=1&tax=6369)

## 1. Introduction

In 2021, Kontogeorgis et al. ([1](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit1)) investigated the industrial requirements for thermodynamic and transport properties, reporting that: “In terms of models, companies ideally wish for a single universal model for all/many applications, but there is understanding that this is possibly utopian. The second major wish is the need for predictive models validated on extensive experimental databases and not only on just a few available experimental data points.” This shows the importance of molecular modeling. The quantitative structure–property relationship (QSPR) method is important for understanding and predicting compound properties and it has seen rapid development. ([2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit2),[3](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit3)) Recently, molecular dynamics and machine learning have also been used in drug design. ([4](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit4))

The two key steps for developing successful QSPR models are molecular descriptor calculations and equation selection. Generally, the development of validated QSPR models first involves calculating the molecular descriptors and then, based on experimental data, selecting an appropriate number of descriptors from a large number of calculated molecular descriptors to establish the QSPR equation. ([2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit2),5−9) In this method, descriptor screening and equation optimization are time-consuming, and the physical meaning of the resulting equations is unclear and difficult to interpret. Other methods are also available for predicting the physicochemical properties of compounds. In these methods, theoretical equations are first proposed and molecular characteristic parameters are extracted for specific compounds. Data fitting is then used to form specific application equations, such as in state equation [1](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq1) ([2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit2))

$$
P = \frac{\mathit{RT}}{V - b} - \frac{a{(T)}}{V^{2} + \mathit{uVb} + wb^{2}}
$$

(1)

where *u* and *w* are characteristics of the equation (*u* = 1 and *w* = 0 or *u* = 2 and *w* = −1 for Redlich-Kwong ([10](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit10)) or Peng–Robinson (PR), ([11](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit11)) respectively), and *a* and *b* are parameters computed using critical pressure (*P*<sub>c</sub>) and temperature (*T*<sub>c</sub>), as shown in [eqs 2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq2) and [3](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq3)

$$
a = \mathrm{Ω}_{\mathrm{a}}\frac{R^{2}T_{\mathrm{c}}^{2}}{P_{\mathrm{c}}}\alpha{(T)}
$$

(2)

$$
b = \mathrm{Ω}_{\mathrm{b}}\frac{RT_{\mathrm{c}}}{P_{\mathrm{c}}}
$$

(3)

where Ω<sub>a</sub> and Ω<sub>b</sub> have specific values depending on the selected equation, and the temperature function, α­(*T*), is equal to 1 for *T* = *T*<sub>c</sub>. Similar to [eq 1](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq1), these theoretical equations have clear physical meanings, allowing molecular descriptors to be calculated in a targeted manner. However, this type of equation is not easy to propose.

The aforementioned methods show that a QSPR equation can be established more easily if the general regularity of changes in compound properties is known in advance and then molecular descriptors are selected. Therefore, we have considered classifying chain organic compounds and discussing the regularity of changes in their properties, which is more conducive to establishing QSPR equations. Accordingly, organic compounds with different functional groups were first divided into homologues and then into isomers. Following the concept of homologue–isomer property correlation, we can establish a structure–property correlation equation for chain organic compounds with different functional groups. Changes in the properties (*P*) of organic homologues are known to be related to the number of carbon atoms (*n*), allowing a theoretical equation between *P* and *n*, *P* = *f*(*n*), to be established. On this basis, the characteristic parameter of the molecular structure of an isomer (*s*) can be extracted using the molecular descriptor calculation in the QSPR method, and then the property-change equation of the chain organic compound (*P* = *f*(*n*, *s*)) can be established. This accounts for the advantages of the two aforementioned methods and reduces the difficulty of establishing structure–property correlation equations. This study aimed to explore a general equation for expressing changes in the physicochemical properties of organic homologues.

Much research has focused on expressing the regularity of property changes in organic homologues, with four types of empirical expression having been proposed. As early as 1961, Kreglewsky ([12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit12)) proposed [eq 4](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq4) to evaluate the boiling points of *n*-paraffin compounds in the range of C<sub>1</sub>–C<sub>100</sub>. This work pioneered the quantitative correlation of homologue properties

$$
Y = Y_{\infty} - {(Y_{\infty} - Y_{0})}\exp {(- \beta n^{2/3})}
$$

(4)

where *Y* is the boiling point value at carbon number *n* and *Y*<sub>0</sub> is the boiling point pseudo-value at *n* = 0, *Y*<sub>∞</sub> = 1078, and *β* = 4.999 × 10<sup>–3</sup>.

In 1985, Gasem and Robinson et al. ([13](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit13),[14](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit14)) proposed [eq 5](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq5) for evaluating the critical properties of *n*-paraffins, known as the ABC equation

$$
Y^{\alpha} = Y_{\infty}^{\alpha} - {(Y_{\infty}^{\alpha} - Y_{0}^{\alpha})}\exp {(- \alpha\beta{(n - 1)})}
$$

(5)

where variables *Y*, *Y*<sub>∞</sub>, and *Y*<sub>0</sub> are property values at carbon number *n*, the limiting property value as *n* becomes very large, and the property pseudo-value at *n* = 1, respectively, and *β* and *α* are adjustable parameters.

In 1997, Marano and Holder ([15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit15)) proposed [eq 6](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq6) to correlate the thermodynamic and transport properties of *n*-paraffins and other homologous series, which can be used for a wide range of different thermophysical properties

$$
Y = Y_{\infty} - \mathrm{Δ}Y_{0}\exp {(- \beta{(n \pm n_{0})})}^{\gamma}
$$

(6)

where five adjustable parameters, *n*<sub>0</sub>, *Y*<sub>0</sub>, *Y*<sub>∞</sub>, β, and γ, are employed.

In 2009, Zenkevich ([16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit16)) employed a recurrent function to correlate the properties of homologous series, as shown in [eq 7](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq7)

$$
A{(n + 1)} = \mathit{aA}{(n)} + b
$$

(7)

where *A*(*n* + 1) is the physicochemical property value for homologues with (*n* + 1) carbon atoms, *A*(*n*) is the property value for homologues with *n* carbon atoms, and coefficients *a* and *b* are calculated by the least squares method. [Equation 7](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq7) is different from [eqs 4–6](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq4) because the parameter *Y*<sub>∞</sub> is not required.

Notably, [eq 4](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq4) was proposed more than 60 years ago, and the inherent change regularity of homologue properties with carbon number *n* remains unknown. The equations proposed previously provide great insight, but two problems remain: (i) Their physical meaning is unclear, making them difficult to explain; and (ii) they cannot correlate one property to another property for a series of homologues. Therefore, this study investigated the change regularity of homologue properties with carbon atom number *n* to explore the relationship between the properties of homologues.

## 2. Results and Discussion

### 2.1. Theoretical Analysis

Changes in the physicochemical properties (*P*) of organic homologues with carbon atom number *n* can be roughly divided into linear and nonlinear changes. The linear change of a property is relatively simple and will not be discussed in detail here. This study focuses on the complex nonlinear change of a property. Using *n*-paraffins (H–(CH<sub>2</sub>)<sub>*n*</sub>–H) as an example, some *P* values increase with an increasing *n* value, while some *P* values decrease with an increasing *n* value, The *P* changes show significant differences, as shown in [Figure 1](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#fig1). We investigated how these different changes are dominantly affected by *n*, and whether all of these changes follow a common rule, through theoretical analysis. Usually, organic homologues can be represented as **X**–(**A**)<sub>*n*</sub>–**Y**, where **A** is a repeating structural unit, *n* is the number of repeating structural units, and **X** and **Y** are end groups. For *n*-paraffins, **A** is CH<sub>2</sub>, and both **X** and **Y** are H atoms, represented by H–(CH<sub>2</sub>)<sub>*n*</sub>–H. In a series of organic homologues, the property of compound **X**–(**A**)<sub>*n*</sub>–**Y** containing *n* repeating structural units is represented by *P*<sub>(*n*)</sub>, and the property of another compound containing *n* – 1 repeating structural units **X**–(**A**)<sub>*n*−1</sub>–**Y** is represented by *P*<sub>(*n*–1)</sub>. The molecular structure of **X**–(**A**)<sub>*n*</sub>–**Y** is known to be formed by adding repeating structural unit **A** to molecule **X**–(**A**)<sub>*n*−1</sub>–**Y**, namely, **X**–(**A**)<sub>*n*−1</sub>–**Y** becomes **X**–(**A**)<sub>*n*−1</sub>–**A**–**Y**. The addition of unit **A** causes a change of property *P*<sub>(*n*–1)</sub> of **X**–(**A**)<sub>*n*−1</sub>–**Y** to property *P*<sub>(*n*)</sub> of **X**–(**A**)<sub>*n*</sub>–**Y**. Therefore, property *P*<sub>(*n*)</sub> of **X**–(**A**)<sub>*n*</sub>–**Y** can be considered a perturbation based on property *P*<sub>(*n*–1)</sub> of **X**–(**A**)<sub>*n*−1</sub>–**Y**. This perturbation effect must be related to the original molecular chain length (**A**)<sub>*n*−1</sub>. Assuming that the perturbation effect acts in the form of an exponential, exp­(β/(*n* – 1)), then, the relationship between *P*<sub>(*n*)</sub> and *P*<sub>(*n*–1)</sub> can be expressed by [eq 8](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq8)

$$
P_{(n)} = P_{{(n -}1)}\alpha\exp {(\beta/{(n -}1)})
$$

(8)

where α is the proportional coefficient of the property change and β is an adjustable parameter of the perturbation effect. Based on [eq 8](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq8), expressions for *P*<sub>(2)</sub>, *P*<sub>(3)</sub>, *P*<sub>(4)</sub>, ..., can be deduced as follows

$$
P_{(2)} = P_{{(n -}1)}\alpha\exp {(\beta/{(2 -}1)})
$$

(9)

$$
P_{(3)} = {}P_{(2)}\alpha\exp {(\beta/{(3 -}1)}) = {}{\lbrack P_{(1)}\alpha}\exp {(\beta/{(2 -}1)})\rbrack\alpha\exp {(\beta/{(3 -}1)}) = {}P_{(1)}\alpha^{2}\exp {\lbrack(\beta}/{(2 -}1)) + {(\beta/{(3 -}1)})\rbrack
$$

(10)

$$
P_{(4)} = {}P_{(3)}\alpha\exp {(\beta/{(4 -}1)}) = {}{\{P_{(1)}\alpha^{2}}\exp {\lbrack(\beta}/{(2 -}1)) + {(\beta/{(3 -}1)})\rbrack\}\alpha\exp {(\beta/{(4 -}1)}) = {}P_{(1)}\alpha^{3}\exp {\lbrack(\beta}/{(2 -}1)) + {(\beta/{(3 -}1)}) + {(\beta/{(4 -}1)})\rbrack
$$

(11)

From [eqs 9–11](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq9), [eq 8](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq8) can also be expressed as [eq 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12)

$$
P_{(n)} = P_{(1)}\alpha^{n - 1}e^{\sum_{i = 2}^{n}{(\beta/{(i - 1))}}}
$$

(12)

[Equation 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12) expresses the relationship between the property of organic homologues **X**–(**A**)<sub>*n*</sub>–**Y** and the number of repeating structural units, *n*. If the logarithm is taken, [eq 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12) can be expressed as [eq 13](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq13)

$$
\ln {(P_{(n)})} = \ln {(P_{(1)})} + {(n -}1)\ln {(\alpha)} + \beta\sum\limits_{(i = 2)}^{n}{\left(\frac{1}{i - 1} \right) = a + b{(n -}1) + c\sum\limits_{i = 2}^{n}\left(\frac{1}{i - 1} \right)}
$$

(13)

where *a* = ln­(*P*<sub>(1)</sub>), *b* = ln­(α), and *c* = β. These are characteristic coefficients related to the properties of each homologue and can be obtained by regression analysis. For convenience, term $\sum\limits_{i = 2}^{n}\left(\frac{1}{i - 1} \right)$ in [eqs 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq13) is subsequently denoted as *S*<sub>CNE</sub> (abbreviation of “sum of carbon number effects”). Accordingly, [eqs 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq13) can be written in compact forms of [eqs 14](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq14) and [15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15), respectively, named the “NPOH equation” (that is, the abbreviation of “Nonlinear Properties of Organic Homologues equation”)

$$
P_{(n)} = P_{(1)}\alpha^{n - 1}\mathrm{e}^{\beta S_{\mathrm{CNE}}}
$$

(14)

$$
\ln {(P_{(n)})} = a + b{(n -}1) + cS_{\mathrm{CNE}}
$$

(15)

In contrast to [eqs 4–7](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq4), [eqs 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12) and [14](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq14) show that property *P*<sub>(*n*)</sub> of homologue **X**–(**A**)<sub>*n*</sub>–**Y** is related to the starting compound property *P*<sub>(1)</sub> (property pseudo-value at *n* = 1) of each homologue, as well as the number of repeating structural units, *n*, and the cumulative perturbation effect, *S*<sub>CNE</sub>, of repeating structural units.

![Figure 1](https://acs.silverchair-cdn.com/acs/content_public/journal/acsodf/7/30/10.1021_acsomega.2c02828/3/ao2c02828_0002.svg?Expires=1798959228)

**Figure 1.**

(a) Relationship of boiling point (*T*<sub>b</sub>), (b) viscosity (*μ*), and (c) ionization potential (*I*<sub>p</sub>) with the carbon atom number (*n*) of *n*-paraffins.

### 2.2. Applicability of NPOH Equation

#### 2.2.1. Correlation with the Properties of *n*-Paraffins

To test the applicability of NPOH equations [14](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq14) or [15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15), quantitative correlation analysis was conducted using various physicochemical properties (nonlinear changes) of *n*-paraffins. First, the *S*<sub>CNE</sub> value was calculated, as listed in [Table 1](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl1), and then [eq 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15) was employed as a model to perform regression analysis of properties *P*<sub>(*n*)</sub> of *n*-paraffins. The results are listed in [Table 2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl2).

**Table 1.**

Number of Repeating Structural Units, *n*, and *S*<sub>CNE</sub> Values

<table>
<thead>
<tr><th id="pf-105f97cddc976a40-1" scope="col"><em>n</em></th><th id="pf-105f97cddc976a40-2" scope="col"><em>n</em> – 1</th><th id="pf-105f97cddc976a40-3" scope="col"><em>S</em><sub>CNE</sub></th><th id="pf-105f97cddc976a40-4" scope="col"><em>n</em></th><th id="pf-105f97cddc976a40-5" scope="col"><em>n</em> – 1</th><th id="pf-105f97cddc976a40-6" scope="col"><em>S</em><sub>CNE</sub></th><th id="pf-105f97cddc976a40-7" scope="col"><em>n</em></th><th id="pf-105f97cddc976a40-8" scope="col"><em>n</em> – 1</th><th id="pf-105f97cddc976a40-9" scope="col"><em>S</em><sub>CNE</sub></th><th id="pf-105f97cddc976a40-10" scope="col"><em>n</em></th><th id="pf-105f97cddc976a40-11" scope="col"><em>n</em> – 1</th><th id="pf-105f97cddc976a40-12" scope="col"><em>S</em><sub>CNE</sub></th></tr>
</thead>
<tbody>
<tr><td headers="pf-105f97cddc976a40-1">1</td><td headers="pf-105f97cddc976a40-2">0</td><td headers="pf-105f97cddc976a40-3"></td><td headers="pf-105f97cddc976a40-4">26</td><td headers="pf-105f97cddc976a40-5">25</td><td headers="pf-105f97cddc976a40-6">3.8160</td><td headers="pf-105f97cddc976a40-7">51</td><td headers="pf-105f97cddc976a40-8">50</td><td headers="pf-105f97cddc976a40-9">4.4992</td><td headers="pf-105f97cddc976a40-10">76</td><td headers="pf-105f97cddc976a40-11">75</td><td headers="pf-105f97cddc976a40-12">4.9014</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">2</td><td headers="pf-105f97cddc976a40-2">1</td><td headers="pf-105f97cddc976a40-3">1.0000</td><td headers="pf-105f97cddc976a40-4">27</td><td headers="pf-105f97cddc976a40-5">26</td><td headers="pf-105f97cddc976a40-6">3.8544</td><td headers="pf-105f97cddc976a40-7">52</td><td headers="pf-105f97cddc976a40-8">51</td><td headers="pf-105f97cddc976a40-9">4.5188</td><td headers="pf-105f97cddc976a40-10">77</td><td headers="pf-105f97cddc976a40-11">76</td><td headers="pf-105f97cddc976a40-12">4.9145</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">3</td><td headers="pf-105f97cddc976a40-2">2</td><td headers="pf-105f97cddc976a40-3">1.5000</td><td headers="pf-105f97cddc976a40-4">28</td><td headers="pf-105f97cddc976a40-5">27</td><td headers="pf-105f97cddc976a40-6">3.8915</td><td headers="pf-105f97cddc976a40-7">53</td><td headers="pf-105f97cddc976a40-8">52</td><td headers="pf-105f97cddc976a40-9">4.5380</td><td headers="pf-105f97cddc976a40-10">78</td><td headers="pf-105f97cddc976a40-11">77</td><td headers="pf-105f97cddc976a40-12">4.9275</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">4</td><td headers="pf-105f97cddc976a40-2">3</td><td headers="pf-105f97cddc976a40-3">1.8333</td><td headers="pf-105f97cddc976a40-4">29</td><td headers="pf-105f97cddc976a40-5">28</td><td headers="pf-105f97cddc976a40-6">3.9272</td><td headers="pf-105f97cddc976a40-7">54</td><td headers="pf-105f97cddc976a40-8">53</td><td headers="pf-105f97cddc976a40-9">4.5569</td><td headers="pf-105f97cddc976a40-10">79</td><td headers="pf-105f97cddc976a40-11">78</td><td headers="pf-105f97cddc976a40-12">4.9403</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">5</td><td headers="pf-105f97cddc976a40-2">4</td><td headers="pf-105f97cddc976a40-3">2.0833</td><td headers="pf-105f97cddc976a40-4">30</td><td headers="pf-105f97cddc976a40-5">29</td><td headers="pf-105f97cddc976a40-6">3.9617</td><td headers="pf-105f97cddc976a40-7">55</td><td headers="pf-105f97cddc976a40-8">54</td><td headers="pf-105f97cddc976a40-9">4.5754</td><td headers="pf-105f97cddc976a40-10">80</td><td headers="pf-105f97cddc976a40-11">79</td><td headers="pf-105f97cddc976a40-12">4.9530</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">6</td><td headers="pf-105f97cddc976a40-2">5</td><td headers="pf-105f97cddc976a40-3">2.2833</td><td headers="pf-105f97cddc976a40-4">31</td><td headers="pf-105f97cddc976a40-5">30</td><td headers="pf-105f97cddc976a40-6">3.9950</td><td headers="pf-105f97cddc976a40-7">56</td><td headers="pf-105f97cddc976a40-8">55</td><td headers="pf-105f97cddc976a40-9">4.5936</td><td headers="pf-105f97cddc976a40-10">81</td><td headers="pf-105f97cddc976a40-11">80</td><td headers="pf-105f97cddc976a40-12">4.9655</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">7</td><td headers="pf-105f97cddc976a40-2">6</td><td headers="pf-105f97cddc976a40-3">2.4500</td><td headers="pf-105f97cddc976a40-4">32</td><td headers="pf-105f97cddc976a40-5">31</td><td headers="pf-105f97cddc976a40-6">4.0272</td><td headers="pf-105f97cddc976a40-7">57</td><td headers="pf-105f97cddc976a40-8">56</td><td headers="pf-105f97cddc976a40-9">4.6115</td><td headers="pf-105f97cddc976a40-10">82</td><td headers="pf-105f97cddc976a40-11">81</td><td headers="pf-105f97cddc976a40-12">4.9778</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">8</td><td headers="pf-105f97cddc976a40-2">7</td><td headers="pf-105f97cddc976a40-3">2.5929</td><td headers="pf-105f97cddc976a40-4">33</td><td headers="pf-105f97cddc976a40-5">32</td><td headers="pf-105f97cddc976a40-6">4.0585</td><td headers="pf-105f97cddc976a40-7">58</td><td headers="pf-105f97cddc976a40-8">57</td><td headers="pf-105f97cddc976a40-9">4.6290</td><td headers="pf-105f97cddc976a40-10">83</td><td headers="pf-105f97cddc976a40-11">82</td><td headers="pf-105f97cddc976a40-12">4.9900</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">9</td><td headers="pf-105f97cddc976a40-2">8</td><td headers="pf-105f97cddc976a40-3">2.7179</td><td headers="pf-105f97cddc976a40-4">34</td><td headers="pf-105f97cddc976a40-5">33</td><td headers="pf-105f97cddc976a40-6">4.0888</td><td headers="pf-105f97cddc976a40-7">59</td><td headers="pf-105f97cddc976a40-8">58</td><td headers="pf-105f97cddc976a40-9">4.6463</td><td headers="pf-105f97cddc976a40-10">84</td><td headers="pf-105f97cddc976a40-11">83</td><td headers="pf-105f97cddc976a40-12">5.0021</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">10</td><td headers="pf-105f97cddc976a40-2">9</td><td headers="pf-105f97cddc976a40-3">2.8290</td><td headers="pf-105f97cddc976a40-4">35</td><td headers="pf-105f97cddc976a40-5">34</td><td headers="pf-105f97cddc976a40-6">4.1182</td><td headers="pf-105f97cddc976a40-7">60</td><td headers="pf-105f97cddc976a40-8">59</td><td headers="pf-105f97cddc976a40-9">4.6632</td><td headers="pf-105f97cddc976a40-10">85</td><td headers="pf-105f97cddc976a40-11">84</td><td headers="pf-105f97cddc976a40-12">5.0140</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">11</td><td headers="pf-105f97cddc976a40-2">10</td><td headers="pf-105f97cddc976a40-3">2.9290</td><td headers="pf-105f97cddc976a40-4">36</td><td headers="pf-105f97cddc976a40-5">35</td><td headers="pf-105f97cddc976a40-6">4.1468</td><td headers="pf-105f97cddc976a40-7">61</td><td headers="pf-105f97cddc976a40-8">60</td><td headers="pf-105f97cddc976a40-9">4.6799</td><td headers="pf-105f97cddc976a40-10">86</td><td headers="pf-105f97cddc976a40-11">85</td><td headers="pf-105f97cddc976a40-12">5.0257</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">12</td><td headers="pf-105f97cddc976a40-2">11</td><td headers="pf-105f97cddc976a40-3">3.0199</td><td headers="pf-105f97cddc976a40-4">37</td><td headers="pf-105f97cddc976a40-5">36</td><td headers="pf-105f97cddc976a40-6">4.1746</td><td headers="pf-105f97cddc976a40-7">62</td><td headers="pf-105f97cddc976a40-8">61</td><td headers="pf-105f97cddc976a40-9">4.6963</td><td headers="pf-105f97cddc976a40-10">87</td><td headers="pf-105f97cddc976a40-11">86</td><td headers="pf-105f97cddc976a40-12">5.0374</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">13</td><td headers="pf-105f97cddc976a40-2">12</td><td headers="pf-105f97cddc976a40-3">3.1032</td><td headers="pf-105f97cddc976a40-4">38</td><td headers="pf-105f97cddc976a40-5">37</td><td headers="pf-105f97cddc976a40-6">4.2016</td><td headers="pf-105f97cddc976a40-7">63</td><td headers="pf-105f97cddc976a40-8">62</td><td headers="pf-105f97cddc976a40-9">4.7124</td><td headers="pf-105f97cddc976a40-10">88</td><td headers="pf-105f97cddc976a40-11">87</td><td headers="pf-105f97cddc976a40-12">5.0489</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">14</td><td headers="pf-105f97cddc976a40-2">13</td><td headers="pf-105f97cddc976a40-3">3.1801</td><td headers="pf-105f97cddc976a40-4">39</td><td headers="pf-105f97cddc976a40-5">38</td><td headers="pf-105f97cddc976a40-6">4.2279</td><td headers="pf-105f97cddc976a40-7">64</td><td headers="pf-105f97cddc976a40-8">63</td><td headers="pf-105f97cddc976a40-9">4.7283</td><td headers="pf-105f97cddc976a40-10">89</td><td headers="pf-105f97cddc976a40-11">88</td><td headers="pf-105f97cddc976a40-12">5.0602</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">15</td><td headers="pf-105f97cddc976a40-2">14</td><td headers="pf-105f97cddc976a40-3">3.2516</td><td headers="pf-105f97cddc976a40-4">40</td><td headers="pf-105f97cddc976a40-5">39</td><td headers="pf-105f97cddc976a40-6">4.2535</td><td headers="pf-105f97cddc976a40-7">65</td><td headers="pf-105f97cddc976a40-8">64</td><td headers="pf-105f97cddc976a40-9">4.7439</td><td headers="pf-105f97cddc976a40-10">90</td><td headers="pf-105f97cddc976a40-11">89</td><td headers="pf-105f97cddc976a40-12">5.0715</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">16</td><td headers="pf-105f97cddc976a40-2">15</td><td headers="pf-105f97cddc976a40-3">3.3182</td><td headers="pf-105f97cddc976a40-4">41</td><td headers="pf-105f97cddc976a40-5">40</td><td headers="pf-105f97cddc976a40-6">4.2785</td><td headers="pf-105f97cddc976a40-7">66</td><td headers="pf-105f97cddc976a40-8">65</td><td headers="pf-105f97cddc976a40-9">4.7593</td><td headers="pf-105f97cddc976a40-10">91</td><td headers="pf-105f97cddc976a40-11">90</td><td headers="pf-105f97cddc976a40-12">5.0826</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">17</td><td headers="pf-105f97cddc976a40-2">16</td><td headers="pf-105f97cddc976a40-3">3.3807</td><td headers="pf-105f97cddc976a40-4">42</td><td headers="pf-105f97cddc976a40-5">41</td><td headers="pf-105f97cddc976a40-6">4.3029</td><td headers="pf-105f97cddc976a40-7">67</td><td headers="pf-105f97cddc976a40-8">66</td><td headers="pf-105f97cddc976a40-9">4.7744</td><td headers="pf-105f97cddc976a40-10">92</td><td headers="pf-105f97cddc976a40-11">91</td><td headers="pf-105f97cddc976a40-12">5.0936</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">18</td><td headers="pf-105f97cddc976a40-2">17</td><td headers="pf-105f97cddc976a40-3">3.4396</td><td headers="pf-105f97cddc976a40-4">43</td><td headers="pf-105f97cddc976a40-5">42</td><td headers="pf-105f97cddc976a40-6">4.3267</td><td headers="pf-105f97cddc976a40-7">68</td><td headers="pf-105f97cddc976a40-8">67</td><td headers="pf-105f97cddc976a40-9">4.7894</td><td headers="pf-105f97cddc976a40-10">93</td><td headers="pf-105f97cddc976a40-11">92</td><td headers="pf-105f97cddc976a40-12">5.1044</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">19</td><td headers="pf-105f97cddc976a40-2">18</td><td headers="pf-105f97cddc976a40-3">3.4951</td><td headers="pf-105f97cddc976a40-4">44</td><td headers="pf-105f97cddc976a40-5">43</td><td headers="pf-105f97cddc976a40-6">4.3500</td><td headers="pf-105f97cddc976a40-7">69</td><td headers="pf-105f97cddc976a40-8">68</td><td headers="pf-105f97cddc976a40-9">4.8041</td><td headers="pf-105f97cddc976a40-10">94</td><td headers="pf-105f97cddc976a40-11">93</td><td headers="pf-105f97cddc976a40-12">5.1152</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">20</td><td headers="pf-105f97cddc976a40-2">19</td><td headers="pf-105f97cddc976a40-3">3.5477</td><td headers="pf-105f97cddc976a40-4">45</td><td headers="pf-105f97cddc976a40-5">44</td><td headers="pf-105f97cddc976a40-6">4.3727</td><td headers="pf-105f97cddc976a40-7">70</td><td headers="pf-105f97cddc976a40-8">69</td><td headers="pf-105f97cddc976a40-9">4.8186</td><td headers="pf-105f97cddc976a40-10">95</td><td headers="pf-105f97cddc976a40-11">94</td><td headers="pf-105f97cddc976a40-12">5.1258</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">21</td><td headers="pf-105f97cddc976a40-2">20</td><td headers="pf-105f97cddc976a40-3">3.5977</td><td headers="pf-105f97cddc976a40-4">46</td><td headers="pf-105f97cddc976a40-5">45</td><td headers="pf-105f97cddc976a40-6">4.3949</td><td headers="pf-105f97cddc976a40-7">71</td><td headers="pf-105f97cddc976a40-8">70</td><td headers="pf-105f97cddc976a40-9">4.8328</td><td headers="pf-105f97cddc976a40-10">96</td><td headers="pf-105f97cddc976a40-11">95</td><td headers="pf-105f97cddc976a40-12">5.1363</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">22</td><td headers="pf-105f97cddc976a40-2">21</td><td headers="pf-105f97cddc976a40-3">3.6454</td><td headers="pf-105f97cddc976a40-4">47</td><td headers="pf-105f97cddc976a40-5">46</td><td headers="pf-105f97cddc976a40-6">4.4167</td><td headers="pf-105f97cddc976a40-7">72</td><td headers="pf-105f97cddc976a40-8">71</td><td headers="pf-105f97cddc976a40-9">4.8469</td><td headers="pf-105f97cddc976a40-10">97</td><td headers="pf-105f97cddc976a40-11">96</td><td headers="pf-105f97cddc976a40-12">5.1468</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">23</td><td headers="pf-105f97cddc976a40-2">22</td><td headers="pf-105f97cddc976a40-3">3.6908</td><td headers="pf-105f97cddc976a40-4">48</td><td headers="pf-105f97cddc976a40-5">47</td><td headers="pf-105f97cddc976a40-6">4.4380</td><td headers="pf-105f97cddc976a40-7">73</td><td headers="pf-105f97cddc976a40-8">72</td><td headers="pf-105f97cddc976a40-9">4.8608</td><td headers="pf-105f97cddc976a40-10">98</td><td headers="pf-105f97cddc976a40-11">97</td><td headers="pf-105f97cddc976a40-12">5.1571</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">24</td><td headers="pf-105f97cddc976a40-2">23</td><td headers="pf-105f97cddc976a40-3">3.7343</td><td headers="pf-105f97cddc976a40-4">49</td><td headers="pf-105f97cddc976a40-5">48</td><td headers="pf-105f97cddc976a40-6">4.4588</td><td headers="pf-105f97cddc976a40-7">74</td><td headers="pf-105f97cddc976a40-8">73</td><td headers="pf-105f97cddc976a40-9">4.8745</td><td headers="pf-105f97cddc976a40-10">99</td><td headers="pf-105f97cddc976a40-11">98</td><td headers="pf-105f97cddc976a40-12">5.1673</td></tr>
<tr><td headers="pf-105f97cddc976a40-1">25</td><td headers="pf-105f97cddc976a40-2">24</td><td headers="pf-105f97cddc976a40-3">3.7760</td><td headers="pf-105f97cddc976a40-4">50</td><td headers="pf-105f97cddc976a40-5">49</td><td headers="pf-105f97cddc976a40-6">4.4792</td><td headers="pf-105f97cddc976a40-7">75</td><td headers="pf-105f97cddc976a40-8">74</td><td headers="pf-105f97cddc976a40-9">4.8880</td><td headers="pf-105f97cddc976a40-10">100</td><td headers="pf-105f97cddc976a40-11">99</td><td headers="pf-105f97cddc976a40-12">5.1774</td></tr>
</tbody>
</table>

**Table 2.**

Correlation Equations of Properties for *n*-Paraffins H–(CH<sub>2</sub>)<sub>*n*</sub>–H (Model Equation: ln­(*P*<sub>(*n*)</sub>) = *a* + *b*(*n* – 1) + *cS*<sub>CNE</sub>)

<table>
<thead>
<tr><th id="pf-d2e5057024a8b070-1" scope="col">no.</th><th id="pf-d2e5057024a8b070-2" scope="col">property<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t2fn1">a</a></th><th id="pf-d2e5057024a8b070-3" scope="col">range of <em>n</em><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t2fn2">b</a></th><th id="pf-d2e5057024a8b070-4" scope="col">ref</th><th id="pf-d2e5057024a8b070-5" scope="col"><em>a</em></th><th id="pf-d2e5057024a8b070-6" scope="col"><em>b</em></th><th id="pf-d2e5057024a8b070-7" scope="col"><em>c</em></th><th id="pf-d2e5057024a8b070-8" scope="col"><em>R</em></th><th id="pf-d2e5057024a8b070-9" scope="col"><em>S</em></th><th id="pf-d2e5057024a8b070-10" scope="col"><em>N</em><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t2fn3">c</a></th><th id="pf-d2e5057024a8b070-11" scope="col"><em>F</em></th></tr>
</thead>
<tbody>
<tr><td headers="pf-d2e5057024a8b070-1">1</td><td headers="pf-d2e5057024a8b070-2"><em>T</em><sub>b</sub></td><td headers="pf-d2e5057024a8b070-3">2–100</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit17">17</a>)</td><td headers="pf-d2e5057024a8b070-5">4.6973</td><td headers="pf-d2e5057024a8b070-6">–0.004569</td><td headers="pf-d2e5057024a8b070-7">0.51040</td><td headers="pf-d2e5057024a8b070-8">0.9999</td><td headers="pf-d2e5057024a8b070-9">0.0057</td><td headers="pf-d2e5057024a8b070-10">34</td><td headers="pf-d2e5057024a8b070-11">73 691.18</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">2</td><td headers="pf-d2e5057024a8b070-2"><em>T</em><sub>c</sub></td><td headers="pf-d2e5057024a8b070-3">2–20</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit20">20</a>)</td><td headers="pf-d2e5057024a8b070-5">5.2972</td><td headers="pf-d2e5057024a8b070-6">–0.008981</td><td headers="pf-d2e5057024a8b070-7">0.42758</td><td headers="pf-d2e5057024a8b070-8">0.9999</td><td headers="pf-d2e5057024a8b070-9">0.0030</td><td headers="pf-d2e5057024a8b070-10">19</td><td headers="pf-d2e5057024a8b070-11">65 747.43</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">3</td><td headers="pf-d2e5057024a8b070-2"><em>P</em><sub>c</sub></td><td headers="pf-d2e5057024a8b070-3">2–20</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit20">20</a>)</td><td headers="pf-d2e5057024a8b070-5">1.9097</td><td headers="pf-d2e5057024a8b070-6">–0.050147</td><td headers="pf-d2e5057024a8b070-7">–0.24698</td><td headers="pf-d2e5057024a8b070-8">0.9992</td><td headers="pf-d2e5057024a8b070-9">0.0191</td><td headers="pf-d2e5057024a8b070-10">19</td><td headers="pf-d2e5057024a8b070-11">5084.85</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">4</td><td headers="pf-d2e5057024a8b070-2"><em>C</em><sub>p</sub></td><td headers="pf-d2e5057024a8b070-3">4–16</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit21">21</a>)</td><td headers="pf-d2e5057024a8b070-5">3.6382</td><td headers="pf-d2e5057024a8b070-6">0.025666</td><td headers="pf-d2e5057024a8b070-7">0.66368</td><td headers="pf-d2e5057024a8b070-8">0.9997</td><td headers="pf-d2e5057024a8b070-9">0.0099</td><td headers="pf-d2e5057024a8b070-10">11</td><td headers="pf-d2e5057024a8b070-11">7888.46</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">5</td><td headers="pf-d2e5057024a8b070-2">λ</td><td headers="pf-d2e5057024a8b070-3">5–16</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit22">22</a>)</td><td headers="pf-d2e5057024a8b070-5">–2.7579</td><td headers="pf-d2e5057024a8b070-6">–0.014647</td><td headers="pf-d2e5057024a8b070-7">0.30762</td><td headers="pf-d2e5057024a8b070-8">0.9944</td><td headers="pf-d2e5057024a8b070-9">0.0101</td><td headers="pf-d2e5057024a8b070-10">7</td><td headers="pf-d2e5057024a8b070-11">177.44</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">6</td><td headers="pf-d2e5057024a8b070-2"><em>S</em><sub>T</sub></td><td headers="pf-d2e5057024a8b070-3">5–16</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit22">22</a>)</td><td headers="pf-d2e5057024a8b070-5">1.1369</td><td headers="pf-d2e5057024a8b070-6">–0.048077</td><td headers="pf-d2e5057024a8b070-7">0.86717</td><td headers="pf-d2e5057024a8b070-8">0.9990</td><td headers="pf-d2e5057024a8b070-9">0.0108</td><td headers="pf-d2e5057024a8b070-10">7</td><td headers="pf-d2e5057024a8b070-11">978.56</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">7</td><td headers="pf-d2e5057024a8b070-2">μ</td><td headers="pf-d2e5057024a8b070-3">5–35</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit18">18</a>)</td><td headers="pf-d2e5057024a8b070-5">–5.6286</td><td headers="pf-d2e5057024a8b070-6">0.043485</td><td headers="pf-d2e5057024a8b070-7">1.79992</td><td headers="pf-d2e5057024a8b070-8">0.9996</td><td headers="pf-d2e5057024a8b070-9">0.0448</td><td headers="pf-d2e5057024a8b070-10">28</td><td headers="pf-d2e5057024a8b070-11">14 301.74</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">8</td><td headers="pf-d2e5057024a8b070-2"><em>n</em><sub>D</sub></td><td headers="pf-d2e5057024a8b070-3">4–20</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit21">21</a>)</td><td headers="pf-d2e5057024a8b070-5">0.15997</td><td headers="pf-d2e5057024a8b070-6">–0.003447</td><td headers="pf-d2e5057024a8b070-7">0.076226</td><td headers="pf-d2e5057024a8b070-8">0.9987</td><td headers="pf-d2e5057024a8b070-9">0.0012</td><td headers="pf-d2e5057024a8b070-10">16</td><td headers="pf-d2e5057024a8b070-11">2534.24</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">9</td><td headers="pf-d2e5057024a8b070-2"><em>P</em><sub>v</sub></td><td headers="pf-d2e5057024a8b070-3">2–16</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit21">21</a>)</td><td headers="pf-d2e5057024a8b070-5">7.4528</td><td headers="pf-d2e5057024a8b070-6">–0.461790</td><td headers="pf-d2e5057024a8b070-7">–0.36834</td><td headers="pf-d2e5057024a8b070-8">1.0000</td><td headers="pf-d2e5057024a8b070-9">0.0103</td><td headers="pf-d2e5057024a8b070-10">15</td><td headers="pf-d2e5057024a8b070-11">347 794.19</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">10</td><td headers="pf-d2e5057024a8b070-2">ω</td><td headers="pf-d2e5057024a8b070-3">2–20</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit23">23</a>)</td><td headers="pf-d2e5057024a8b070-5">–3.2314</td><td headers="pf-d2e5057024a8b070-6">–0.005694</td><td headers="pf-d2e5057024a8b070-7">0.90514</td><td headers="pf-d2e5057024a8b070-8">0.9997</td><td headers="pf-d2e5057024a8b070-9">0.0158</td><td headers="pf-d2e5057024a8b070-10">19</td><td headers="pf-d2e5057024a8b070-11">13 904.65</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">11</td><td headers="pf-d2e5057024a8b070-2"><em>I</em><sub>p</sub></td><td headers="pf-d2e5057024a8b070-3">2–11</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit19">19</a>)</td><td headers="pf-d2e5057024a8b070-5">2.5643</td><td headers="pf-d2e5057024a8b070-6">0.004981</td><td headers="pf-d2e5057024a8b070-7">–0.12156</td><td headers="pf-d2e5057024a8b070-8">0.9996</td><td headers="pf-d2e5057024a8b070-9">0.0020</td><td headers="pf-d2e5057024a8b070-10">10</td><td headers="pf-d2e5057024a8b070-11">4094.40</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">12</td><td headers="pf-d2e5057024a8b070-2"><em>D</em></td><td headers="pf-d2e5057024a8b070-3">5–16</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit19">19</a>)</td><td headers="pf-d2e5057024a8b070-5">–1.0445</td><td headers="pf-d2e5057024a8b070-6">–0.016174</td><td headers="pf-d2e5057024a8b070-7">0.30966</td><td headers="pf-d2e5057024a8b070-8">0.9994</td><td headers="pf-d2e5057024a8b070-9">0.0025</td><td headers="pf-d2e5057024a8b070-10">12</td><td headers="pf-d2e5057024a8b070-11">3850.05</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">13</td><td headers="pf-d2e5057024a8b070-2"><em>T</em><sub>F</sub></td><td headers="pf-d2e5057024a8b070-3">3–16</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit24">24</a>) and (<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit25">25</a>)</td><td headers="pf-d2e5057024a8b070-5">4.4783</td><td headers="pf-d2e5057024a8b070-6">0.000031</td><td headers="pf-d2e5057024a8b070-7">0.45456</td><td headers="pf-d2e5057024a8b070-8">0.9970</td><td headers="pf-d2e5057024a8b070-9">0.0213</td><td headers="pf-d2e5057024a8b070-10">14</td><td headers="pf-d2e5057024a8b070-11">915.62</td></tr>
<tr><td headers="pf-d2e5057024a8b070-1">14</td><td headers="pf-d2e5057024a8b070-2"><em>P</em><sub>w</sub></td><td headers="pf-d2e5057024a8b070-3">2–8</td><td headers="pf-d2e5057024a8b070-4">(<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit26">26</a>)</td><td headers="pf-d2e5057024a8b070-5">1.1261</td><td headers="pf-d2e5057024a8b070-6">0.536478</td><td headers="pf-d2e5057024a8b070-7">0.12495</td><td headers="pf-d2e5057024a8b070-8">0.9990</td><td headers="pf-d2e5057024a8b070-9">0.0716</td><td headers="pf-d2e5057024a8b070-10">6</td><td headers="pf-d2e5057024a8b070-11">736.35</td></tr>
</tbody>
</table>

a

*T*<sub>b</sub>, boiling point (K); *T*<sub>c</sub>, critical temperature (K); *P*<sub>c</sub>, critical pressure (MPa); *C*<sub>p</sub>, heat capacity (J·mol<sup>–1</sup>·K<sup>–1</sup>); *λ*, thermal conductivity (W·m<sup>–1</sup> K<sup>–1</sup>); *S*<sub>T</sub>, surface tension (mN·m<sup>–1</sup>); *μ*, liquid viscosity \[μm Pa·s­(300 K)\]; *n*<sub>D</sub>, refractive Index; *P*<sub>v</sub>, vapor pressure (regression in the form of log *P*<sub>v</sub>); ω, acentric factor; *I*<sub>p</sub>, ionization potential (eV); *D*, liquid density (g·cm<sup>3</sup>); *T*<sub>F</sub>, flash point (K); and *P*<sub>w</sub>, partition coefficient (regression in the form of log *P*<sub>w</sub>). These properties data are listed in the [Supporting Information](https://pubs.acs.org/acsodf/article-supplement/378916/pdf/ao2c02828_si_001/).

b

Carbon atom number range.

c

Number of data points.

The results listed in [Table 2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl2) show that the correlation coefficients (*R*) were all above 0.99 for the correlation equations of 14 properties of *n*-paraffins, indicating that [eq 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15) can be used to express the regularity of property changes among homologues using the carbon atom number *n*. That properties with different change regularities can have the same expression is surprising and has not been reported previously.

We noted that *a* value of boiling point *T*<sub>b</sub> equation in [Table 2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl2) (no. 1) is 4.6973, indicating that ln­(*P*<sub>(1)</sub>) is 4.6973, and the starting compound boiling point (pseudo-value at *n* = 1), *P*<sub>(1)</sub>, is 109.65 K for *n*-paraffins. The experimental boiling point of methane is known to be 109.15 K, which is very close to 109.65 K.

Interestingly, for the linear change property, *P*<sub>LC(*n*)</sub>, of homologues, it was only necessary to directly replace term ln­(*P*<sub>(*n*)</sub>) in [eq 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15) with term *P*<sub>LC(*n*)</sub>, as shown in [eq 16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq16)

$$
P_{\mathrm{LC}{(n)}} = a + b{(n - 1)} + cS_{\mathrm{CNE}}
$$

(16)

For example, for the critical volume ([21](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit21)) (*V*<sub>c</sub>) of *n*-paraffins (*n* = 2–18), *n* was used directly to perform regression against *V*<sub>c</sub>, giving [eq 17](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq17), while [eq 16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq16) was used as the model equation to perform regression against *V*<sub>c</sub> to obtain [eq 18](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq18). [Equation 18](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq18) showed better correlation compared with [eq 17](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq17), and the standard error (*S*) was greatly reduced

$$
\begin{array}{l} {V_{\mathrm{c}} = - 14.011 + 66.100n} \\ {R = 0.9989,\hspace{0.25em}S = 15.90,\hspace{0.25em}N = 17,\hspace{0.25em}F = 6838.68} \end{array}
$$

(17)

$$
\begin{array}{l} {V_{\mathrm{c}} = 146.95 + 73.8684{(n - 1)} - 66.1187S_{\mathrm{CNE}}} \\ {R = 0.9999,\hspace{0.25em}S = 5.95,\hspace{0.25em}N = 17,\hspace{0.25em}F = 24449.43} \end{array}
$$

(18)

As another example, the vaporization enthalpy ([21](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit21)) (*H*<sub>v</sub>) of *n*-paraffins (*n* = 2–20) was regressed with the methods used in [eqs 17](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq17) and [18](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq18), giving [eqs 19](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq19) and [20](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq20). The correlation of [eq 20](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq20) was better than that of [eq 19](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq19), and the standard error (*S*) of [eq 20](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq20) was greatly reduced

$$
\begin{array}{l} {H_{\mathrm{v}} = - 0.4826 + 5.1475n} \\ {R = 0.9989,\hspace{0.25em}S = 1.357,\hspace{0.25em}N = 18,\hspace{0.25em}F = 7229.01} \end{array}
$$

(19)

$$
\begin{array}{l} {H_{\mathrm{v}} = - 2.7756 + 4.5303{(n - 1)} + 4.9545S_{\mathrm{CNE}}} \\ {R = 0.9997,\hspace{0.25em}S = 0.714,\hspace{0.25em}N = 18,\hspace{0.25em}F = 13086.83} \end{array}
$$

(20)

The above regression analysis results show that [eq 16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq16) is more suitable for expressing the linear change properties of homologues compared with directly using *n*. However, for some linear change properties of homologues, such as molar mass (*M*<sub>mol</sub>), coefficient *c* in [eq 16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq16) was equal to zero, meaning that the term *S*<sub>CNE</sub> did not need to be used in such cases.

#### 2.2.2. Correlation with the Properties of Other Homologues

Regarding whether [eq 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15) was applicable to other homologues, cycloalkanes, terminal alkenes, terminal alkynes, linear alcohols, 2-methylparaffins, 2,2-dimethylparaffins, 2,3-dimethylparaffins, and 1-cyclopentylparaffins were selected as model compounds for testing. Using the boiling points *T*<sub>b</sub> of cycloalkanes, terminal alkenes, terminal alkynes, linear alcohols, 2-methylparaffins, 2,2-dimethylparaffins, 2,3-dimethylparaffins, and 1-cyclopentylparaffins and the partition coefficient *P*<sub>w</sub> of alcohols as verification examples, quantitative correlation analysis was conducted using model equation[15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15). The results are listed in [Table 3](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl3), showing that the property correlation was very good for each homologue, and that the correlation coefficients (*R*) of the nine equations were all greater than 0.999. These results showed that [eq 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15) is a general equation that can be used to express the change regularity of properties *P* of various homologues using carbon atom number *n*.

**Table 3.**

Correlation Equations of Properties for Cycloalkanes, Alkenes, Alkynes, Alcohols, 2-Methylparaffins, 2,2-dimethylparaffins, 2,3-Dimethylparaffins, and 1-Cyclopentylparaffins (Model Equation: ln­(*P*<sub>(*n*)</sub>) = *a* + *b*(*n* – 1) + *cS*<sub>CNE</sub>)

![Table 3](https://acs.silverchair-cdn.com/acs/content_public/journal/acsodf/7/30/10.1021_acsomega.2c02828/3/m_ao2c02828_0006.svg?Expires=1798959228)

a)

*P*<sub>w</sub>, partition coefficient (regression in the form of log<em>P</em><sub>w</sub>); other symbols are defined in [Table 1](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl1). These properties data are listed in the [Supporting Information](https://pubs.acs.org/acsodf/article-supplement/378916/pdf/ao2c02828_si_001/).

b)

Carbon atom number range.

c)

Number of data points.

The results obtained in [Sections 2.2.1](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#198799429) and [2.2.2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#198799436) show that, regardless of whether the properties of homologues vary linearly or nonlinearly with carbon atom number *n*, they can be related using variables (*n* – 1) and *S*<sub>CNE</sub>.

#### 2.2.3. Relationship between Nonlinear Properties of Homologues

[Equation 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15) not only expresses the change regularity of the properties of homologues with the carbon atom number *n* but can also link the change regularities of different properties of homologues. If one property of homologue is *P*<sub>(*n*)</sub> and the other property is *P*′<sub>(*n*)</sub>, basing on [eq 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15), we can theoretically deduce [eqs 21](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq21) and [22](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq22)

$$
{\lbrack\ln {(P_{(n)})}} - \ln {(P{\hspace{0.25em}'}_{(n)})}{\rbrack = \lbrack}\ln {(P_{(1)})} - \ln {(P{\hspace{0.25em}'}_{(1)})}\rbrack + {(n -}1){\lbrack\ln {(\alpha)}} - \ln {(\alpha')}\rbrack + {(\beta -}\beta')S_{\mathrm{CNE}} = a_{\mathrm{r}} + b_{\mathrm{r}}{(n -}1) + c_{\mathrm{r}}S_{\mathrm{CNE}}
$$

(21)

$$
{\lbrack\ln {(P_{(n)})} + \ln {(P{\hspace{0.25em}'}_{(n)})}\rbrack} = {\lbrack\ln {(P_{(1)})} + \ln {(P{\hspace{0.25em}'}_{(1)})}\rbrack} + {(n -}1){\lbrack\ln {(\alpha)}} + \ln {(\alpha')}\rbrack + {(\beta + \beta')}S_{\mathrm{CNE}} = a_{\mathrm{s}} + b_{\mathrm{s}}{(n -}1) + c_{\mathrm{s}}S_{\mathrm{CNE}}
$$

(22)

In [eq 21](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq21), *a*<sub>r</sub> = ln­(*P*<sub>(1)</sub>) – ln­(*P*′<sub>(1)</sub>), *b*<sub>r</sub> = ln­(α) – ln­(α′), and *c*<sub>r</sub> = β – β′, while in [eq 22](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq22), *a*<sub>s</sub> = ln­(*P*<sub>(1)</sub>) + ln­(*P*′<sub>(1)</sub>), *b*<sub>s</sub> = ln­(α) + ln­(α′), and *c*<sub>s</sub> = β + β′. For the two specific physicochemical properties, *P*<sub>(*n*)</sub> and *P*′<sub>(*n*)</sub>, of the same series of compounds, parameters *a*<sub>r</sub>, *b*<sub>r</sub>, *c*<sub>r</sub>, *a*<sub>s</sub>, *b*<sub>s</sub>, and *c*<sub>s</sub> can be obtained using the regression method.

When the logarithms of [eqs 21](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq21) and [22](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq22) are removed, they return to [eqs 23](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq23) and [24](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq24)

$$
P_{(n)} = {P'}_{(n)}\mathrm{e}^{a_{\mathrm{r}}}{(e^{b_{\mathrm{r}}})}^{{(n -}1)}e^{c_{\mathrm{r}}S_{\mathrm{CNE}}} = {P'}_{(n)}kl^{{(n -}1)}\mathrm{e}^{c_{\mathrm{r}}S_{\mathrm{CNE}}}
$$

(23)

$$
P_{(n)} = {\lbrack{P'}_{(n)}\rbrack}^{- 1}\mathrm{e}^{a_{\mathrm{s}}}{(\mathrm{e}^{b_{\mathrm{s}}})}^{{(n -}1)}\mathrm{e}^{c_{\mathrm{s}}S_{\mathrm{CNE}}} = {\lbrack{P'}_{(n)}\rbrack}^{- 1}mq^{{(n -}1)}e^{c_{\mathrm{s}}S_{\mathrm{CNE}}}
$$

(24)

[Equations 23](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq23) and [24](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq24) express the relationship between two properties of a homologues series, where *k*, *l*, *c*<sub>r</sub>, *m*, *q*, and *c*<sub>s</sub> are all coefficients. Therefore, one property of homologues can be correlated with another using [eqs 23](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq23) and [24](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq24), providing convenient correlation of the homologue properties.

For example, the relationship between the critical temperature (*T*<sub>c</sub>) and boiling point (*T*<sub>b</sub>) of *n*-paraffins is shown in [eq 25](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq25)

$$
T_{\mathrm{c}{(n)}} = T_{\mathrm{b}{(n)}} \times 1.810869 \times 0.994369^{{(n -}1)} \times e^{- 0.0765054S_{\mathrm{CNE}}}
$$

(25)

[Equation 25](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq25) expresses the quantitative relationship between *T*<sub>b</sub> and *T*<sub>c</sub> for *n*-paraffins. Using [eq 25](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq25), the critical temperatures of *n*-paraffins can be calculated from their boiling points. [Table 4](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl4) shows the results of critical temperature calculations for *n*-paraffins with *n* = 2–32, where the average absolute error between the experimental value (*T*<sub>c,exp.</sub>) and the calculated value (*T*<sub>c,cal.</sub>) was 1.84 K for the 19 compounds (*n* = 2–20). [Figure 2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#fig2) shows a plot of the calculated and experimental values of critical temperature versus the boiling point of *n*-paraffins.

![Figure 2](https://acs.silverchair-cdn.com/acs/content_public/journal/acsodf/7/30/10.1021_acsomega.2c02828/3/ao2c02828_0003.svg?Expires=1798959228)

**Figure 2.**

Plot of calculated (solid line) and experimental (open circle) critical temperature (*T*<sub>c</sub>) values versus experimental boiling point (*T*<sub>b</sub>) of *n*-paraffins (*n* = 2–32).

**Table 4.**

Experimental and Calculated Critical Temperature, *T*<sub>c</sub> (K), for *n*-Paraffins H–(CH<sub>2</sub>)<sub>*n*</sub>–H

<table>
<thead>
<tr><th id="pf-15e839eb1115fb66-1" scope="col"><em>n</em><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn1">a</a></th><th id="pf-15e839eb1115fb66-2" scope="col"><em>T</em><sub>b,exp.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn2">b</a></th><th id="pf-15e839eb1115fb66-3" scope="col"><em>T</em><sub>c,exp.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn3">c</a></th><th id="pf-15e839eb1115fb66-4" scope="col"><em>T</em><sub>c,cal.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn4">d</a></th><th id="pf-15e839eb1115fb66-5" scope="col"><em>n</em><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn1">a</a></th><th id="pf-15e839eb1115fb66-6" scope="col"><em>T</em><sub>b,exp.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn2">b</a></th><th id="pf-15e839eb1115fb66-7" scope="col"><em>T</em><sub>c,exp.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn3">c</a></th><th id="pf-15e839eb1115fb66-8" scope="col"><em>T</em><sub>c,cal.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn4">d</a></th><th id="pf-15e839eb1115fb66-9" scope="col"><em>n</em><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn1">a</a></th><th id="pf-15e839eb1115fb66-10" scope="col"><em>T</em><sub>b,exp.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn2">b</a></th><th id="pf-15e839eb1115fb66-11" scope="col"><em>T</em><sub>c,exp.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn3">c</a></th><th id="pf-15e839eb1115fb66-12" scope="col"><em>T</em><sub>c,cal.</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t4fn4">d</a></th></tr>
</thead>
<tbody>
<tr><td headers="pf-15e839eb1115fb66-1">2</td><td headers="pf-15e839eb1115fb66-2">184.55</td><td headers="pf-15e839eb1115fb66-3">305.6</td><td headers="pf-15e839eb1115fb66-4">307.84</td><td headers="pf-15e839eb1115fb66-5">13</td><td headers="pf-15e839eb1115fb66-6">508.29</td><td headers="pf-15e839eb1115fb66-7">676.1</td><td headers="pf-15e839eb1115fb66-8">678.36</td><td headers="pf-15e839eb1115fb66-9">24</td><td headers="pf-15e839eb1115fb66-10">664.29</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">793.90</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">3</td><td headers="pf-15e839eb1115fb66-2">231.05</td><td headers="pf-15e839eb1115fb66-3">369.2</td><td headers="pf-15e839eb1115fb66-4">368.85</td><td headers="pf-15e839eb1115fb66-5">14</td><td headers="pf-15e839eb1115fb66-6">526.69</td><td headers="pf-15e839eb1115fb66-7">693.1</td><td headers="pf-15e839eb1115fb66-8">694.86</td><td headers="pf-15e839eb1115fb66-9">25</td><td headers="pf-15e839eb1115fb66-10">674.29</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">798.76</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">4</td><td headers="pf-15e839eb1115fb66-2">272.65</td><td headers="pf-15e839eb1115fb66-3">425.2</td><td headers="pf-15e839eb1115fb66-4">421.91</td><td headers="pf-15e839eb1115fb66-5">15</td><td headers="pf-15e839eb1115fb66-6">543.59</td><td headers="pf-15e839eb1115fb66-7">708.1</td><td headers="pf-15e839eb1115fb66-8">709.23</td><td headers="pf-15e839eb1115fb66-9">26</td><td headers="pf-15e839eb1115fb66-10">685.19</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">804.63</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">5</td><td headers="pf-15e839eb1115fb66-2">309.25</td><td headers="pf-15e839eb1115fb66-3">469.9</td><td headers="pf-15e839eb1115fb66-4">466.84</td><td headers="pf-15e839eb1115fb66-5">16</td><td headers="pf-15e839eb1115fb66-6">559.99</td><td headers="pf-15e839eb1115fb66-7">722.1</td><td headers="pf-15e839eb1115fb66-8">722.82</td><td headers="pf-15e839eb1115fb66-9">27</td><td headers="pf-15e839eb1115fb66-10">695.09</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">809.28</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">6</td><td headers="pf-15e839eb1115fb66-2">342.15</td><td headers="pf-15e839eb1115fb66-3">507.7</td><td headers="pf-15e839eb1115fb66-4">505.80</td><td headers="pf-15e839eb1115fb66-5">17</td><td headers="pf-15e839eb1115fb66-6">574.79</td><td headers="pf-15e839eb1115fb66-7">734.1</td><td headers="pf-15e839eb1115fb66-8">734.23</td><td headers="pf-15e839eb1115fb66-9">28</td><td headers="pf-15e839eb1115fb66-10">704.59</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">813.41</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">7</td><td headers="pf-15e839eb1115fb66-2">371.55</td><td headers="pf-15e839eb1115fb66-3">540.7</td><td headers="pf-15e839eb1115fb66-4">539.25</td><td headers="pf-15e839eb1115fb66-5">18</td><td headers="pf-15e839eb1115fb66-6">589.09</td><td headers="pf-15e839eb1115fb66-7">747.1</td><td headers="pf-15e839eb1115fb66-8">744.90</td><td headers="pf-15e839eb1115fb66-9">29</td><td headers="pf-15e839eb1115fb66-10">713.79</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">817.16</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">8</td><td headers="pf-15e839eb1115fb66-2">398.85</td><td headers="pf-15e839eb1115fb66-3">568.9</td><td headers="pf-15e839eb1115fb66-4">569.35</td><td headers="pf-15e839eb1115fb66-5">19</td><td headers="pf-15e839eb1115fb66-6">601.99</td><td headers="pf-15e839eb1115fb66-7">755.4</td><td headers="pf-15e839eb1115fb66-8">753.71</td><td headers="pf-15e839eb1115fb66-9">30</td><td headers="pf-15e839eb1115fb66-10">722.69</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">820.52</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">9</td><td headers="pf-15e839eb1115fb66-2">423.92</td><td headers="pf-15e839eb1115fb66-3">594.6</td><td headers="pf-15e839eb1115fb66-4">596.00</td><td headers="pf-15e839eb1115fb66-5">20</td><td headers="pf-15e839eb1115fb66-6">615.99</td><td headers="pf-15e839eb1115fb66-7">767.6</td><td headers="pf-15e839eb1115fb66-8">763.81</td><td headers="pf-15e839eb1115fb66-9">31</td><td headers="pf-15e839eb1115fb66-10">731.69</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">823.96</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">10</td><td headers="pf-15e839eb1115fb66-2">447.27</td><td headers="pf-15e839eb1115fb66-3">617.8</td><td headers="pf-15e839eb1115fb66-4">620.00</td><td headers="pf-15e839eb1115fb66-5">21</td><td headers="pf-15e839eb1115fb66-6">629.49</td><td headers="pf-15e839eb1115fb66-7"></td><td headers="pf-15e839eb1115fb66-8">773.20</td><td headers="pf-15e839eb1115fb66-9">32</td><td headers="pf-15e839eb1115fb66-10">740.09</td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12">826.68</td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">11</td><td headers="pf-15e839eb1115fb66-2">468.79</td><td headers="pf-15e839eb1115fb66-3">639.1</td><td headers="pf-15e839eb1115fb66-4">641.24</td><td headers="pf-15e839eb1115fb66-5">22</td><td headers="pf-15e839eb1115fb66-6">641.59</td><td headers="pf-15e839eb1115fb66-7"></td><td headers="pf-15e839eb1115fb66-8">780.77</td><td headers="pf-15e839eb1115fb66-9"></td><td headers="pf-15e839eb1115fb66-10"></td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12"></td></tr>
<tr><td headers="pf-15e839eb1115fb66-1">12</td><td headers="pf-15e839eb1115fb66-2">489.29</td><td headers="pf-15e839eb1115fb66-3">658.2</td><td headers="pf-15e839eb1115fb66-4">660.90</td><td headers="pf-15e839eb1115fb66-5">23</td><td headers="pf-15e839eb1115fb66-6">653.19</td><td headers="pf-15e839eb1115fb66-7"></td><td headers="pf-15e839eb1115fb66-8">787.67</td><td headers="pf-15e839eb1115fb66-9"></td><td headers="pf-15e839eb1115fb66-10"></td><td headers="pf-15e839eb1115fb66-11"></td><td headers="pf-15e839eb1115fb66-12"></td></tr>
</tbody>
</table>

a

Number of carbon atoms.

b

Experimental boiling point (K), from ref ([17](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit17)).

c

Experimental critical temperature (K), from ref ([20](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit20)).

d

Critical temperature calculated using [25](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq25).

As further examples, [eqs 23](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq23) and [24](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq24) were used as model equations to quantitatively correlate the boiling point of *n*-paraffins with other properties in [Table 2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl2). The results are listed in [Table 5](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl5), showing that any nonlinear change property of *n*-paraffins could be correlated with the boiling point. As another example, the liquid viscosity (μ) equation in [Table 5](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl5) (no. 6) was used to calculate the μ values (at 300 K) of *n*-paraffins using boiling points (*T*<sub>b</sub>), with the results shown in [Figure 3](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#fig3). The calculated values were in good agreement with the experimental values.

![Figure 3](https://acs.silverchair-cdn.com/acs/content_public/journal/acsodf/7/30/10.1021_acsomega.2c02828/3/ao2c02828_0004.svg?Expires=1798959228)

**Figure 3.**

Plot of calculated (−) and experimental (△) liquid viscosity, μ, values versus experimental boiling point, *T*<sub>b</sub>, of *n*-paraffins (*n* = 5–32).

**Table 5.**

Correlation Equations between the Boiling Point, *T*<sub>b</sub>, and Other Properties of *n*-Paraffins (Model Equations [23](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq23) and [24](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq24))

<table>
<thead>
<tr><th id="pf-03aa770f7788c744-1" scope="col">no.</th><th id="pf-03aa770f7788c744-2" scope="col">property<a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t5fn1">a</a></th><th id="pf-03aa770f7788c744-3" scope="col">range of <em>n</em></th><th id="pf-03aa770f7788c744-4" scope="col"><em>a</em><sub>r</sub>(<em>a</em><sub>s</sub>)</th><th id="pf-03aa770f7788c744-5" scope="col"><em>b</em><sub>r</sub>(<em>b</em><sub>s</sub>)</th><th id="pf-03aa770f7788c744-6" scope="col"><em>c</em><sub>r</sub>(<em>c</em><sub>s</sub>)</th><th id="pf-03aa770f7788c744-7" scope="col"><em>R</em></th><th id="pf-03aa770f7788c744-8" scope="col"><em>S</em></th><th id="pf-03aa770f7788c744-9" scope="col"><em>N</em></th><th id="pf-03aa770f7788c744-10" scope="col"><em>F</em></th></tr>
</thead>
<tbody>
<tr><td headers="pf-03aa770f7788c744-1">1</td><td headers="pf-03aa770f7788c744-2"><em>T</em><sub>c</sub></td><td headers="pf-03aa770f7788c744-3">2–20</td><td headers="pf-03aa770f7788c744-4">0.593807</td><td headers="pf-03aa770f7788c744-5">–0.0056465</td><td headers="pf-03aa770f7788c744-6">–0.07651</td><td headers="pf-03aa770f7788c744-7">0.9989</td><td headers="pf-03aa770f7788c744-8">0.0042</td><td headers="pf-03aa770f7788c744-9">19</td><td headers="pf-03aa770f7788c744-10">3715.10</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">2</td><td headers="pf-03aa770f7788c744-2"><em>P</em><sub>c</sub></td><td headers="pf-03aa770f7788c744-3">2–20</td><td headers="pf-03aa770f7788c744-4">–2.79364</td><td headers="pf-03aa770f7788c744-5">–0.0468120</td><td headers="pf-03aa770f7788c744-6">–0.75107</td><td headers="pf-03aa770f7788c744-7">0.9996</td><td headers="pf-03aa770f7788c744-8">0.0235</td><td headers="pf-03aa770f7788c744-9">19</td><td headers="pf-03aa770f7788c744-10">10 289.86</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">3</td><td headers="pf-03aa770f7788c744-2"><em>C</em><sub>p</sub></td><td headers="pf-03aa770f7788c744-3">4–16</td><td headers="pf-03aa770f7788c744-4">–1.01102</td><td headers="pf-03aa770f7788c744-5">0.0314657</td><td headers="pf-03aa770f7788c744-6">0.13146</td><td headers="pf-03aa770f7788c744-7">0.9988</td><td headers="pf-03aa770f7788c744-8">0.0095</td><td headers="pf-03aa770f7788c744-9">11</td><td headers="pf-03aa770f7788c744-10">1670.97</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">4</td><td headers="pf-03aa770f7788c744-2">λ</td><td headers="pf-03aa770f7788c744-3">5–16</td><td headers="pf-03aa770f7788c744-4">–7.39959</td><td headers="pf-03aa770f7788c744-5">–0.0084513</td><td headers="pf-03aa770f7788c744-6">–0.22859</td><td headers="pf-03aa770f7788c744-7">0.9979</td><td headers="pf-03aa770f7788c744-8">0.0104</td><td headers="pf-03aa770f7788c744-9">7</td><td headers="pf-03aa770f7788c744-10">476.21</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">5</td><td headers="pf-03aa770f7788c744-2"><em>S</em><sub>T</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t5fn2">b</a></td><td headers="pf-03aa770f7788c744-3">5–16</td><td headers="pf-03aa770f7788c744-4">(5.77866)</td><td headers="pf-03aa770f7788c744-5">(−0.0542733)</td><td headers="pf-03aa770f7788c744-6">(1.40338)</td><td headers="pf-03aa770f7788c744-7">0.9998</td><td headers="pf-03aa770f7788c744-8">0.0106</td><td headers="pf-03aa770f7788c744-9">7</td><td headers="pf-03aa770f7788c744-10">4300.28</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">6</td><td headers="pf-03aa770f7788c744-2">μ</td><td headers="pf-03aa770f7788c744-3">5–32</td><td headers="pf-03aa770f7788c744-4">–10.2984</td><td headers="pf-03aa770f7788c744-5">0.0487215</td><td headers="pf-03aa770f7788c744-6">1.27732</td><td headers="pf-03aa770f7788c744-7">0.9992</td><td headers="pf-03aa770f7788c744-8">0.0475</td><td headers="pf-03aa770f7788c744-9">25</td><td headers="pf-03aa770f7788c744-10">6681.44</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">7</td><td headers="pf-03aa770f7788c744-2"><em>n</em><sub>D</sub></td><td headers="pf-03aa770f7788c744-3">4–20</td><td headers="pf-03aa770f7788c744-4">–4.48113</td><td headers="pf-03aa770f7788c744-5">0.0030487</td><td headers="pf-03aa770f7788c744-6">–0.46118</td><td headers="pf-03aa770f7788c744-7">1.0000</td><td headers="pf-03aa770f7788c744-8">0.0019</td><td headers="pf-03aa770f7788c744-9">16</td><td headers="pf-03aa770f7788c744-10">98 646.53</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">8</td><td headers="pf-03aa770f7788c744-2"><em>P</em><sub>v</sub></td><td headers="pf-03aa770f7788c744-3">2–16</td><td headers="pf-03aa770f7788c744-4">2.737019</td><td headers="pf-03aa770f7788c744-5">–0.4605237</td><td headers="pf-03aa770f7788c744-6">–0.86135</td><td headers="pf-03aa770f7788c744-7">1.0000</td><td headers="pf-03aa770f7788c744-8">0.0119</td><td headers="pf-03aa770f7788c744-9">15</td><td headers="pf-03aa770f7788c744-10">339 306.10</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">9</td><td headers="pf-03aa770f7788c744-2">ω</td><td headers="pf-03aa770f7788c744-3">2–10</td><td headers="pf-03aa770f7788c744-4">–7.934717</td><td headers="pf-03aa770f7788c744-5">–0.0023596</td><td headers="pf-03aa770f7788c744-6">0.401052</td><td headers="pf-03aa770f7788c744-7">0.9991</td><td headers="pf-03aa770f7788c744-8">0.0126</td><td headers="pf-03aa770f7788c744-9">19</td><td headers="pf-03aa770f7788c744-10">4279.41</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">10</td><td headers="pf-03aa770f7788c744-2"><em>I</em><sub>p</sub></td><td headers="pf-03aa770f7788c744-3">2–11</td><td headers="pf-03aa770f7788c744-4">–2.172143</td><td headers="pf-03aa770f7788c744-5">0.0013372</td><td headers="pf-03aa770f7788c744-6">–0.593327</td><td headers="pf-03aa770f7788c744-7">0.9999</td><td headers="pf-03aa770f7788c744-8">0.0056</td><td headers="pf-03aa770f7788c744-9">10</td><td headers="pf-03aa770f7788c744-10">19 231.41</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">11</td><td headers="pf-03aa770f7788c744-2"><em>D</em></td><td headers="pf-03aa770f7788c744-3">5–16</td><td headers="pf-03aa770f7788c744-4">–5.686163</td><td headers="pf-03aa770f7788c744-5">–0.0099647</td><td headers="pf-03aa770f7788c744-6">–0.226592</td><td headers="pf-03aa770f7788c744-7">0.9998</td><td headers="pf-03aa770f7788c744-8">0.0026</td><td headers="pf-03aa770f7788c744-9">12</td><td headers="pf-03aa770f7788c744-10">12752.15</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">12</td><td headers="pf-03aa770f7788c744-2"><em>T</em><sub>F</sub><a href="https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#t5fn2">b</a></td><td headers="pf-03aa770f7788c744-3">3–16</td><td headers="pf-03aa770f7788c744-4">(9.143340)</td><td headers="pf-03aa770f7788c744-5">(−0.0048236)</td><td headers="pf-03aa770f7788c744-6">(0.977959)</td><td headers="pf-03aa770f7788c744-7">0.9993</td><td headers="pf-03aa770f7788c744-8">0.0206</td><td headers="pf-03aa770f7788c744-9">14</td><td headers="pf-03aa770f7788c744-10">4213.98</td></tr>
<tr><td headers="pf-03aa770f7788c744-1">13</td><td headers="pf-03aa770f7788c744-2"><em>P</em><sub>w</sub></td><td headers="pf-03aa770f7788c744-3">2–8</td><td headers="pf-03aa770f7788c744-4">–3.631401</td><td headers="pf-03aa770f7788c744-5">0.5256402</td><td headers="pf-03aa770f7788c744-6">–0.321655</td><td headers="pf-03aa770f7788c744-7">0.9985</td><td headers="pf-03aa770f7788c744-8">0.0686</td><td headers="pf-03aa770f7788c744-9">6</td><td headers="pf-03aa770f7788c744-10">487.63</td></tr>
</tbody>
</table>

a

Symbols are defined in [Table 1](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl1), obtained using model equation [23](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq23) except when noted otherwise.

b

Obtained using model equation [24](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq24).

#### 2.2.4. Relationship between Nonlinear and Linear Properties of Homologues

[Equation 16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq16) expresses the change regularity of the linear properties of homologues, while [eq 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15) expresses the change regularity of the nonlinear properties of homologues. Comparing [eq 16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq16) with [eq 15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15) showed that they had the same variables (*n* – 1) and *S*<sub>CNE</sub>. Therefore, a correlation between the nonlinear and linear properties of the homologues can be established by combining [eqs 16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq16) and [15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15), as shown in [eq 26](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq26)

$$
\ln {(P_{(n)})} - P_{\mathrm{LC}{(n)}} = a' + b'{(n -}1) + c'S_{\mathrm{CNE}}
$$

(26)

where, for the two specific physicochemical properties, *P*<sub>(*n*)</sub> and *P*<sub>LC(*n*)</sub>, of the same series of homologues, parameters *a*′, *b*′, and *c*′ can be obtained by the regression method

Using the boiling point (*T*<sub>b</sub>) and critical volume (*V*<sub>c</sub>) of *n*-paraffins as an example

$$
\ln {(T_{\mathrm{b}})} - V_{\mathrm{c}} = a' + b'{(n - 1)} + c'S_{\mathrm{CNE}}
$$

(27)

Therefore

$$
\ln {(T_{\mathrm{b}})} = a' + V_{\mathrm{c}} + b'{(n - 1)} + c'S_{\mathrm{CNE}}
$$

(28)

Here, taking *V*<sub>c</sub>, (*n* – 1), and *S*<sub>CNE</sub> as variables, regression [equation 29](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq29) can be obtained for ln­(*T*<sub>b</sub>)­

$$
\begin{array}{l} {\ln {(T_{\mathrm{b}})} = 4.825708 - 0.00079288V_{\mathrm{c}} + 0.05614184{(n - 1)} + 0.4465892476S_{\mathrm{CNE}}} \\ {R = 1.0000,\hspace{0.25em}S = 0.003466,\hspace{0.25em}N = 17,\hspace{0.25em}F = 51117.71} \end{array}
$$

(29)

[Equation 29](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq29) can be rewritten as [eq 30](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq30)

$$
T_{\mathrm{b}} = 124.67 \times {(0.999207)}^{V_{\mathrm{c}}} \times {(1.057748)}^{(n - 1)} \times {(1.562792)}^{S_{\mathrm{CNE}}}
$$

(30)

Using [eq 30](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq30) and employing parameters *V*<sub>c</sub>, (*n* – 1), and *S*<sub>CNE</sub> of *n*-paraffins, the *T*<sub>b</sub> values of *n*-paraffins can be calculated. The average absolute error between the experimental and calculated *T*<sub>b</sub> values was 0.94 K for the 17 *n*-paraffins with *n* = 2–18.

#### 2.2.5. Simplification of Equation

[Equations 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq13) contain the term $\sum\limits_{i = 2}^{n}\left(\frac{1}{i - 1} \right)$, which is inconvenient to use. This section discusses the simplification of this term. According to mathematical principles, for the infinite series *SS*\{1, 1/2, 1/3, ..., 1/*n*\}, the sum of the first *n* terms is shown in [eq 31](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq31)

$$
SS_{n} = 1 + 1/2 + 1/3 + \operatorname{\cdot\cdot\cdot} + 1/n
$$

(31)

[Equation 31](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq31) can also be approximately expressed as [eq 32](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq32)

$$
SS_{n} \approx \int_{1}^{n}{\frac{1}{X}{\mathrm{d}x} = \ln {(n)}}
$$

(32)

Therefore, the term $\sum\limits_{i = 2}^{n}\left(\frac{1}{i - 1} \right)$ can be expressed as follows

$$
\sum\limits_{i = 2}^{n}\left(\frac{1}{i - 1} \right) = \int_{1}^{n - 1}{\frac{1}{X}{\mathrm{d}x} = \ln {(n - 1)}}
$$

(33)

Therefore, [eqs 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq13) can be simplified to [eqs 34](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq34) and [35](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq35)

$$
P_{(n)} = P_{(1)}\alpha^{n - 1}\mathrm{e}^{\beta\ln {(n - 1)}}
$$

(34)

$$
\ln {(P_{(n)})} = a + b{(n -}1) + c\ln {(n -}1)
$$

(35)

For example, using [eq 35](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq35) as a model equation to perform regression analysis of *T*<sub>b</sub> and *T*<sub>c</sub> values of *n*-paraffins, respectively, afforded [eqs 36](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq36) and [37](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq37)

For the boiling point (*T*<sub>b</sub>)­

$$
\begin{array}{l} {\ln {(T_{\mathrm{b}{(n)}})} = 5.149022 - 0.00321026{(n -}1) + 0.451589\ln {(n -}1)} \\ {R = 0.9990,\hspace{0.25em}S = 0.0175,\hspace{0.25em}N = 34,\hspace{0.25em}F = 7869.27} \end{array}
$$

(36)

For the critical temperature (*T*<sub>c</sub>)­

$$
\begin{array}{l} {\ln {(T_{\mathrm{c}{(n)}})} = 5.70368 - 0.00197920{(n -}1) + 0.334542\ln {(n -}1)} \\ {R = 0.9994,\hspace{0.25em}S = 0.0092,\hspace{0.25em}N = 19,\hspace{0.25em}F = 7102.50} \end{array}
$$

(37)

[Equations 36](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq36) and [37](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq37) still show good correlation, which is only slightly worse than that of the corresponding equations (nos. 1 and 2 of [Table 2](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#tbl2)). However, [eqs 36](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq36) and [37](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq37) are more convenient to use than [eqs 12](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq12) and [13](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq13).

#### 2.2.6. Relationship between *S*<sub>CNE</sub> and the Parameter *c*(*G*)

Recently, Mukwembi et al. ([27](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit27)) proposed a new graph parameter *c*(*G*), called the conduction of a graph, and exploited the conduction of a graph to develop a single parameter model for predicting the boiling point of any given alkane. This work is very meaningful, which simplifies the parameters for estimating the boiling point of alkanes. It is interesting to compare and contrast the *S*<sub>CNE</sub> parameter with the parameter *c*(*G*). Here, we made a plot of exp­(*S*<sub>CNE</sub>) of this work versus the parameter *c*(*G*) ([27](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit27)) of *n*-paraffins (*n* = 4–14), and obtained [Figure 4](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#fig4). From [Figure 4](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#fig4), we can see that there is a good linear correlation of exp­(*S*<sub>CNE</sub>) with the parameter *c*(*G*). It means that the parameter exp­(*S*<sub>CNE</sub>) is intrinsically related to the parameter *c*(*G*) for *n*-paraffins. Whether there is a relationship of exp­(*S*<sub>CNE</sub>) to other graph theoretical parameters or not is worth studying, and the interested readers can pursue this area.

![Figure 4](https://acs.silverchair-cdn.com/acs/content_public/journal/acsodf/7/30/10.1021_acsomega.2c02828/3/ao2c02828_0005.svg?Expires=1798959228)

**Figure 4.**

Plot of exp­(*S*<sub>CNE</sub>) versus the parameter *c*(G) of ref ([27](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit27)) for *n*-paraffins (*n* = 4–14).

#### 2.2.7. Application of NPOH Equation in Branched Alkanes and Alcohols

For the branched alkanes and organic compounds with functionality located elsewhere along a linear alkyl chain, their physical properties are first affected by the number of carbon atoms in the structure, and second by their molecular structure differences. Therefore, we can establish an estimation model of their properties by adding structural parameters that characterize the molecular carbon atomic skeleton to the NPOH equation. We take the boiling points of alkanes and alcohols for example.

##### 2.2.7.1. Example 1, Boiling Point of Alkanes

Alkane molecules are almost nonpolar, and their boiling points are affected by both the number of carbon atoms and the molecular carbon atomic skeleton in the molecule. The effect of the number of carbon atoms on the boiling point can be expressed with the parameters (*n* – 1) and *S*<sub>CNE</sub>, while that of the molecular carbon atomic skeleton can be expressed using the Odd–Even Index (OEI) difference, ΔOEI. ([21](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit21)) That is, for the alkane molecule with *n* carbon atoms, ΔOEI = OEI (branched alkane) – OEI (normal alkane). Based on Yuan’s method, ([21](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit21)) the OEI values of 2-methylpropane and butane are 4.5000 and 5.2222, respectively. Thus, ΔOEI­(2-methylpropane) = 4.5000 – 5.2222 = −0.7222; ΔOEI (butane) = 4.5000 – 4.5000 = 0. It means that ΔOEI = 0 for any normal alkane. Then, we employed (*n* – 1), *S*<sub>CNE</sub>, and (ΔOEI/*n*) as variables to perform the regression analysis of boiling points, *T*<sub>b(*n*)</sub>, of alkanes and obtained [eq 38](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq38) in which the boiling points for all alkanes were taken from a listing by Cao et al. ([28](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit28)) These data are listed in the [Supporting Information](https://pubs.acs.org/acsodf/article-supplement/378916/pdf/ao2c02828_si_001/)

$$
\begin{array}{l} {\ln {(T_{\mathrm{b}{(n)}})} = 4.6730 - 0.004633{(n -}1) + 0.516835S_{\mathrm{CNE}} + 0.196248{(\mathrm{Δ}\mathrm{OEI}/n)}} \\ {R = 0.9990,\hspace{0.25em}S = 0.0096,\hspace{0.25em}N = 210,\hspace{0.25em}F = 35459.68} \end{array}
$$

(38)

In [eq 38](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq38), the 210 alkanes involve all isomers of C<sub>2</sub>–C<sub>10</sub>, and the carbon atoms are in the range of C<sub>1</sub>–C<sub>100</sub>. The average absolute error between the experimental value (*T*<sub>b,exp.</sub>) and the calculated value (*T*<sub>b,cal.</sub>) was 3.07 K, and the average percentage error was 0.69%.

##### 2.2.7.2. Example 2, Boiling Point of Alcohols

The molecular structure of alcohol is different from that of alkane in which there is a polar functional group OH. Thus, the boiling points of alcohols are affected by the number of carbon atoms, molecular carbon atomic skeleton, and position of group OH located at the alkyl chain in a molecule. The effect of the latter two factors on the boiling point can be expressed by the polarization effect index PEI<sub>OH</sub> difference, ΔPEI<sub>OH</sub>, because the PEI<sub>OH</sub> of the alcohol is related to the alkyl skeleton and the position of the OH group in the molecule. That is, for the alcohol molecule with *n* carbon atoms, ΔPEI<sub>OH</sub> = PEI<sub>OH</sub> (branched alcohol) – PEI<sub>OH</sub> (normal alcohol). Taking 2-propanol (CH<sub>3</sub>)<sub>2</sub>CHOH (*i*-PrOH) and 1-propanol CH<sub>3</sub>CH<sub>2</sub>CH<sub>2</sub>OH (PrOH), for example, the PEI<sub>OH</sub> values of *i*-Pr and Pr are 1.2811 and 1.1887, respectively. Hence, the difference in PEI<sub>OH</sub> of *i*-PrOH is ΔPEI<sub>OH</sub>(*i*-PrOH) = 1.2811 – 1.1887 = 0.0924, and the difference in PEI<sub>OH</sub> of PrOH is ΔPEI<sub>OH</sub>(PrOH) = 1.1887 – 1.1887 = 0. It means that ΔPEI<sub>OH</sub> = 0 for any normal alcohol. For the detailed calculation method of PEI<sub>OH</sub>, one can refer to Cao’s report. ([28](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit28)) Thus, we employed (*n* – 1), *S*<sub>CNE</sub>, and (ΔPEI<sub>OH</sub>/*n*) as variables to perform regression analysis of boiling points *T*<sub>b(*n*)</sub> of alcohols and obtained [eq 39](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq39) in which the boiling points for all alcohols were taken from a listing by Cao et al. ([28](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit28)) These data are listed in the [Supporting Information](https://pubs.acs.org/acsodf/article-supplement/378916/pdf/ao2c02828_si_001/)

$$
\begin{array}{l} {\ln {(T_{\mathrm{b}{(n)}})} = 5.7785 + 0.031339{(n -}1) + 0.051561S_{\mathrm{CNE}} - 1.74757\hspace{0.25em}{(\mathrm{Δ}{\mathrm{PE}\mathrm{I}_{\mathrm{OH}}}/n)}} \\ {R = 0.9864,\hspace{0.25em}S = 0.0124,\hspace{0.25em}N = 105,\hspace{0.25em}F = 1212.06} \end{array}
$$

(39)

In [eq 39](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq39), the 105 alcohols involving the carbon atoms are in the range of C<sub>2</sub>–C<sub>11</sub>. The average absolute error between the experimental value (*T*<sub>b,exp.</sub>) and the calculated value (*T*<sub>b,cal.</sub>) was 4.40 K, and the average percentage error was 1.01%.

The results indicate that [eqs 38](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq38) and [39](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq39) provide very satisfactory results. We noted that it is difficult to compare the results of this work with those of other works because different data sets and different number of variables were employed in various works. In particular, many of the other works only include alkanes with below 11 carbon atoms. Nevertheless, it is instructive that Allison et al., ([29](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit29)) in 2022, used a graph convolutional neural network to predict the normal boiling point and obtained an average absolute error of 6 K (corresponding to an average percentage error of 1.32%). Cordes and Rarey ([30](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit30)) compared some group contribution methods for predicting the boiling points of acyclic alkanes and found that these methods produced average absolute errors ranging from 6.5 to 26.7 K. Palatinus et al. ([31](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit31)) proposed [eq 40](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq40) to calculate the *Y*<sub>R</sub> parameter and then used the calculated *Y*<sub>R</sub> values and [eq 41](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq41) to predict the boiling point for linear and branched alkanes in which the average absolute deviation between experimental and predicted boiling points was 1.45 K, and the average percentage error was 0.32%. Liu et al. ([32](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#cit32)) used the QSPR method to predict the boiling points of alcohols and obtained the standard error of 5.69 K

$$
Y_{\mathrm{R}} = 1.726 + 2.779C + 1.716M_{3} + 1.564M + 4.204E_{3} + 3.905E + 5.007P - 0.329D + 0.241G + 0.479V + 0.967T + 0.574S
$$

(40)

$$
\mathrm{BP}{(K)} = a{Y_{\mathrm{BP}}}^{2/3} + b{Y_{\mathrm{BP}}}^{1/3} + c
$$

(41)

The above two examples show that the NPOH equation can also be used in property correlation for structures with functionality located elsewhere along a linear alkyl chain as well as for branched organic compounds.

## 3. Conclusions

This research shows that various nonlinear change properties of homologues can be expressed using a general equation, named the NPOH equation ([eqs 14](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq14) or [15](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq15)), while various linear change properties of homologues can be expressed by general equation[16](https://pubs.acs.org/acsodf/article/7/30/26670/378916/General-Equation-to-Express-Changes-in-the#jumplink-eq16). Therefore, both linear and nonlinear change properties of homologues can be correlated with the number of carbon atoms (*n*) and the “sum of carbon number effects” (*S*<sub>CNE</sub>). Furthermore, using the two parameters *n* and *S*<sub>CNE</sub>, a quantitative correlation equation can be established between any two properties of each homologue, providing convenient mutual estimation of properties of a series of homologues. Finally, for nonstraight-chain isomers, using the NPOH equation, we can add structural parameters that characterize the molecular carbon atomic skeleton to establish an estimation model for their properties. The study on the properties of branched chain organic compounds will be reported in a subsequent paper.

This work can provide a new perspective for studying quantitative structure–property relationships (QSPRs).

## Supporting Information

The Supporting Information is available free of charge at [https://pubs.acs.org/doi/10.1021/acsomega.2c02828](https://pubs.acs.org/doi/10.1021/acsomega.2c02828?goto=supporting-info).

- Physicochemical properties of *n*-alkanes (Table S1); physicochemical properties of cycloalkanes, alkenes, alkynes, alcohols, 2-methylparaffins, 2,2-dimethylparaffins, 2,3-dimethylparaffins, and 1-cyclopentylparaffins (Table S2); boiling points of 210 alkanes (Table S3); and boiling points of 105 alcohols (Table S4) ([PDF](https://pubs.acs.org/acsodf/article-supplement/378916/pdf/ao2c02828_si_001/))

## Acknowledgements

The project was supported by the Hunan Natural Science Foundation (2020JJ5155), the Research Foundation of Education Bureau of Hunan Province, China (Grant Nos. 20B224 and 18C0327), and the National Natural Science Foundation of China (21672058). The authors thank Simon Partridge, PhD, from Liwen Bianji (Edanz) ([www.liwenbianji.cn/](http://www.liwenbianji.cn/)) for editing the English text of a draft of this manuscript.

## Supporting Information

[sifile1](https://pubs.acs.org/acsodf/article-supplement/378916/pdf/ao2c02828_si_001/)- pdf file

## References (32 total, showing 32)

1. Kontogeorgis, G. M.; Dohrn, R.; Economou, I. G.; Hemptinne, J.-C.; Kate, A.; Kuitunen, S.; Mooijer, M.; Žilnik, L. F.; Vesovic, V. Industrial Requirements for Thermodynamic and Transport Properties: 2020. Ind. Eng. Chem. Res. 2021, 60, 4987-5013, [ https://doi.org/10.1021/acs.iecr.0c05356](https://doi.org/10.1021/acs.iecr.0c05356).

2. Nieto-Draghi, C.; Fayet, G.; Creton, B.; Rozanska, X.; Rotureau, P.; Hemptinne, J.-C.; Ungerer, P.; Rousseau, B.; Adamo, C. A General Guidebook for the Theoretical Prediction of Physicochemical Properties of Chemicals for Regulatory Purposes. Chem. Rev. 2015, 115, 13093-13164, [ https://doi.org/10.1021/acs.chemrev.5b00215](https://doi.org/10.1021/acs.chemrev.5b00215).

3. Katritzky, A. R.; Kuanar, M.; Slavov, S.; Hall, C. D.; Karelson, M.; Kahn, I.; Dobchev, D. A. Quantitative Correlation of Physical and Chemical Properties with Chemical Structure: Utility for Prediction. Chem. Rev. 2010, 110, 5714-5789, [ https://doi.org/10.1021/cr900238d](https://doi.org/10.1021/cr900238d).

4. Leidner, F.; Yilmaz, N. K.; Schiffer, C. A. Deciphering Antifungal Drug Resistance in Pneumocystis Jirovecii DHFR with Molecular Dynamics and Machine Learning. J. Chem. Inf. Model. 2021, 61, 2537-2541, [ https://doi.org/10.1021/acs.jcim.1c00403](https://doi.org/10.1021/acs.jcim.1c00403).

5. Zhang, Y.; Wei, S. C.; Dong, C. F.; Wang, B.; Liang, Y.; Wang, Y. J.; Chen, Q. Progress in QSPR Modelling Methods. Chin. Sci. Bull. 2021, 66, 2832-2844, [ https://doi.org/10.1360/TB-2020-1362](https://doi.org/10.1360/TB-2020-1362).

6. Needbam, D. E.; Wei, I.-C.; Seybold, P. G. Molecular Modeling of the Physical Properties of the Alkanes. J. Am. Chem. Soc. 1988, 110, 4186-4194, [ https://doi.org/10.1021/ja00221a015](https://doi.org/10.1021/ja00221a015).

7. Cao, C.-T.; Chen, M.; Fang, Z.; Au, C.; Cao, C. Relationship investigation between C­(sp<sup>2</sup>)-X and C­(sp<sup>3</sup>)-X bond energies based on substituted benzene and methane. ACS Omega 2020, 5, 19304-19311, [ https://doi.org/10.1021/acsomega.0c02964](https://doi.org/10.1021/acsomega.0c02964).

8. Cao, C.-T.; Yan, L.; Cao, C.; Qu, J. Influence of substituent and push-pull effect on the chemical shifts of the carbon in bridging bond of 1-furyl/thienyl-2-arylethylene. J. Phys. Org. Chem. 2021, 34, e4160, [ https://doi.org/10.1002/poc.4160](https://doi.org/10.1002/poc.4160).

9. Cao, C. T.; Cao, C.; Qu, J. Quantifying and Fine Adjusting the Solid-state Fluorescence Wavelength of 1-Thienyl-2-arylethylene. J. Lumin. 2021, 233, 117895, [ https://doi.org/10.1016/j.jlumin.2021.117895](https://doi.org/10.1016/j.jlumin.2021.117895).

10. Redlich, O.; Kwong, J. On the Thermodynamics of Solutions. V. An Equation of State. Fugacities of Gaseous Solutions. Chem. Rev. 1949, 44, 233-244, [ https://doi.org/10.1021/cr60137a013](https://doi.org/10.1021/cr60137a013).

11. Peng, D.-Y.; Robinson, D. A New Two-Constant Equation of State. Ind. Eng. Chem. Fundam. 1976, 15, 59-64, [ https://doi.org/10.1021/i160057a011](https://doi.org/10.1021/i160057a011).

12. Kreglewsky, A.; Zwolinsky, B. J. A New Relation for Physical Properties of *n*-Alkanes and *n*-Alkyl Compounds. J. Phys. Chem. A 1961, 65, 1050-1052, [ https://doi.org/10.1021/j100824a505](https://doi.org/10.1021/j100824a505).

13. Gasem, K. A. M. ; Robinson, R. L., Jr. In Prediction of Phase Behavior for CO<sub>2</sub> + Heavy Normal Paraffins Using Generalized-Parameter Soave and Peng–Robinson Equations of State, AIChE Annual Meeting, Houston, TX, March 26, 1985.

14. Gasem, K. A. M.; Ross, C. H.; Robinson, R. L., Jr. Prediction of Ethane and CO2 Solubilities in Heavy Normal Paraffins Using Generalized-Parameter Soave and Peng-Robinson Equations of State. Can. J. Chem. Eng. 1993, 77, 805-816, [ https://doi.org/10.1002/cjce.5450710520](https://doi.org/10.1002/cjce.5450710520).

15. Marano, J. J.; Holder, G. D. General Equation for Correlating the Thermophysical Properties of *n*-Paraffins, *n*-Olefins, and Other Homologous Series. 1. Formalism for Developing Asymptotic Behavior Correlations. Ind. Eng. Chem. Res. 1997, 36, 1887-1894, [ https://doi.org/10.1021/ie960511n](https://doi.org/10.1021/ie960511n).

16. Zenkevich, I. G. Approximation of any Physicochemical Constants of Homologues with the use of Recurrent Functions. J. Math. Chem. 2009, 46, 913-933, [ https://doi.org/10.1007/s10910-009-9559-8](https://doi.org/10.1007/s10910-009-9559-8).

17. Cao, C.; Liu, S.; Li, Z. On Molecular Polarizability: 2. Relationship to the Boiling Point of Alkanes and Alcohols. J. Chem. Inf. Comput. Sci. 1999, 39, 1105-1111, [ https://doi.org/10.1021/ci990055o](https://doi.org/10.1021/ci990055o).

18. Cai, G.; Liu, Z.; Zhang, L.; Zhao, S.; Xu, C. Quantitative Structure–Property Relationship Model for Hydrocarbon Liquid Viscosity Prediction. Energy Fuels 2018, 32, 3290-3298, [ https://doi.org/10.1021/acs.energyfuels.7b04075](https://doi.org/10.1021/acs.energyfuels.7b04075).

19. CRC Handbook of Chemistry and Physics, (91) st ed.; Haynes, W. M. , Ed.; CRC Press, 2011; pp 199–216.

20. Wu, K.; Chen, Z.; Li, J.; Lei, Z.; Xu, J.; Wang, K.; Li, R.; Dong, X.; Peng, Y.; Yang, S.; Zhang, F.; Chen, Z.; Gao, Y. Nanoconfinement Effect on *n*-Alkane Flow. J. Phys. Chem. C 2019, 123, 16456-16461, [ https://doi.org/10.1021/acs.jpcc.9b03903](https://doi.org/10.1021/acs.jpcc.9b03903).

21. Yuan, H.; Cao, C. Topological Indices Based on Vertex, Edge, Ring, and Distance: Application to Various Physicochemical Properties of Diverse Hydrocarbons. J. Chem. Inf. Comput. Sci. 2003, 43, 501-512, [ https://doi.org/10.1021/ci0202988](https://doi.org/10.1021/ci0202988).

22. Kauffman, G. W.; Jurs, P. C. Prediction of Surface Tension, Viscosity, and Thermal Conductivity for Common Organic Solvents Using Quantitative Structure-Property Relationships. J. Chem. Inf. Comput. Sci. 2001, 41, 408-418, [ https://doi.org/10.1021/ci000139t](https://doi.org/10.1021/ci000139t).

23. Yaws, C. L. Chemical Properties Handbook; Beijing World Publishing Corporation/McGraw-Hill: Beijing, 1999; pp 1–29.

24. Atabati, M.; Emamalizadeh, R. A Quantitative Structure Property Relationship for Prediction of Flash Point of Alkanes Using Molecular Connectivity Indices. Chin. J. Chem. Eng. 2013, 21, 420-426, [ https://doi.org/10.1016/S1004-9541(13)60483-8](https://doi.org/10.1016/S1004-9541(13)60483-8).

25. Mathieu, D. Inductive Modeling of Physico-chemical Properties: Flash Point of Alkanes. J. Hazard. Mater. 2010, 179, 1161-1164, [ https://doi.org/10.1016/j.jhazmat.2010.03.081](https://doi.org/10.1016/j.jhazmat.2010.03.081).

26. Klopman, G.; Li, J.-Y.; Wang, S.; Dimayuga, M. Computer Automated logP Calculations Based on an Extended Group Contribution Approach. J. Chem. Inf. Comput. Sci. 1994, 34, 752-781, [ https://doi.org/10.1021/ci00020a009](https://doi.org/10.1021/ci00020a009).

27. Mukwembi, S.; Nyabadza, F. A New Model for Predicting Boiling Points of Alkanes. Sci. Rep. 2021, 11, 24261, [ https://doi.org/10.1038/s41598-021-03541-z](https://doi.org/10.1038/s41598-021-03541-z).

28. Cao, C.; Liu, S.; Li, Z. On Molecular Polarizability: 2. Relationship to the Boiling Point of Alkanes and Alcohols. J. Chem. Inf. Comput. Sci. 1999, 39, 1105-1111, [ https://doi.org/10.1021/ci990055o](https://doi.org/10.1021/ci990055o).

29. Qu, C.; Kearsley, A. J.; Schneider, B. I.; Keyrouz, W.; Allison, T. C. Graph Convolutional Neural Network Applied to the Prediction of Normal Boiling Point. J. Mol. Graphics Model. 2022, 112, 108149, [ https://doi.org/10.1016/j.jmgm.2022.108149](https://doi.org/10.1016/j.jmgm.2022.108149).

30. Cordes, W.; Rarey, J. A New Method for the Estimation of the Normal Boiling Point of Nonelectrolyte Organic Compounds. Fluid Phase Equilib. 2002, 201, 409-433, [ https://doi.org/10.1016/S0378-3812(02)00050-X](https://doi.org/10.1016/S0378-3812(02)00050-X).

31. Palatinus, J. A.; Sams, C. M.; Beeston, C. M.; Carroll, F. A.; Argenton, A. B.; Quina, F. H. Kinney Revisited: An Improved Group Contribution Method for the Prediction of Boiling Points of Acyclic Alkanes. Ind. Eng. Chem. Res. 2006, 45, 6860-6863, [ https://doi.org/10.1021/ie0604425](https://doi.org/10.1021/ie0604425).

32. Liu, W.; Cao, C. Quantitative Structure-property Relationship of Normal Boiling Point of Aliphatic Oxygen-containing Organic Compounds. CIESC J. 2012, 63, 3739-3746.
