---
title: "Earlier spring greening in Northern Hemisphere terrestrial biomes enhanced net ecosystem productivity in summer"
authors: "Yijia Ren, Jianxiu Qiu, Zhenzhong Zeng, Xiaoping Liu, Stephen Sitch, Kim Pilegaard, Tianyao Yang, Sheng Wang, Wenping Yuan, Atul K. Jain"
journal: "Communications Earth & Environment"
doi: "10.1038/s43247-024-01270-5"
publication_dates: [{"kind": "online", "value": "2024/03/11", "source": "citation_online_date"}, {"kind": "unspecified", "value": "2024-03-11", "source": "dc.date"}, {"kind": "unspecified", "value": "2024-03-11", "source": "prism.publicationdate"}]
source: "springer_html"
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 11691
---

# Earlier spring greening in Northern Hemisphere terrestrial biomes enhanced net ecosystem productivity in summer

**Yijia Ren** · [ORCID: orcid.org/0000-0003-4903-2022](https://orcid.org/0000-0003-4903-2022)

**Jianxiu Qiu** · [ORCID: orcid.org/0000-0002-1275-4171](https://orcid.org/0000-0002-1275-4171)

**Zhenzhong Zeng** · [ORCID: orcid.org/0000-0001-6851-2756](https://orcid.org/0000-0001-6851-2756)

**Xiaoping Liu** · [ORCID: orcid.org/0000-0003-4242-5392](https://orcid.org/0000-0003-4242-5392)

**Stephen Sitch** · [ORCID: orcid.org/0000-0003-1821-8561](https://orcid.org/0000-0003-1821-8561)

**Kim Pilegaard** · [ORCID: orcid.org/0000-0002-5169-5717](https://orcid.org/0000-0002-5169-5717)

**Sheng Wang** · [ORCID: orcid.org/0000-0003-3385-3109](https://orcid.org/0000-0003-3385-3109)

**Wenping Yuan** · [ORCID: orcid.org/0000-0002-1469-4395](https://orcid.org/0000-0002-1469-4395)

**Atul K. Jain** · [ORCID: orcid.org/0000-0002-4051-3228](https://orcid.org/0000-0002-4051-3228)

## Abstract

The northern terrestrial biomes are being remarkably altered by climate change. Higher springtime temperature induces the earlier greening of vegetation, which may further influence ecosystem functions during the subsequent season. However, the response of summer net ecosystem productivity to spring vegetation greenness and phenology changes has not yet been quantified. To understand the impact of such phenological changes on terrestrial carbon sink of the following season, here we integrate remotely-sensed vegetation data and model simulations of carbon flux with an explainable machine learning approach. We find that the lagged effects of widespread earlier spring greening are increasing the summer ecosystem carbon sink across the northern vegetated areas (30° to 90°N) from 1982 to 2015. In particular, response disparities exist in non-agricultural biomes, and the vegetation with moderate tree coverage is more sensitive to earlier spring greening. Furthermore, modest tree restoration can strengthen the beneficial effects of earlier spring greening. This study improves our understanding of interseasonal vegetation-climate-carbon coupling that drives the key ecological feedback within climate change projections.

## Introduction

Global environmental change is altering vegetation phenology, thereby disturbing the terrestrial carbon cycle balance<sup>[1](https://www.nature.com/articles/s43247-024-01270-5#ref-CR1)</sup>. Northern mid-high latitudes show a substantial warming trend in spring due to anthropogenic warming and Arctic amplification<sup>[2](https://www.nature.com/articles/s43247-024-01270-5#ref-CR2)</sup>. Simultaneously, the seasonal landscape in boreal vegetated regions where temperature is a prominent limiting factor, has experienced a noteworthy shift. As a result, the advancement in leaf unfolding date and increase in spring vegetation productivity (referred to as earlier spring greening, ESG) are widespread phenomena in the Northern Hemisphere (30° to 90°N)<sup>[3](https://www.nature.com/articles/s43247-024-01270-5#ref-CR3),[4](https://www.nature.com/articles/s43247-024-01270-5#ref-CR4)</sup>. These changes in phenological stages<sup>[5](https://www.nature.com/articles/s43247-024-01270-5#ref-CR5)</sup> and seasonal thermal conditions<sup>[6](https://www.nature.com/articles/s43247-024-01270-5#ref-CR6)</sup> influence the pattern of interseasonal vegetation-carbon coupling. This interaction has been corroborated by in-situ observation of carbon fluxes, and suggests potentially immense impacts on large-scale ecological functions and the global carbon cycle<sup>[7](https://www.nature.com/articles/s43247-024-01270-5#ref-CR7),[8](https://www.nature.com/articles/s43247-024-01270-5#ref-CR8),[9](https://www.nature.com/articles/s43247-024-01270-5#ref-CR9)</sup>. However, it remains uncertain how vegetation phenology change during the springtime has affected ecosystem productivity later in the annual cycle.

Previous studies<sup>[10](https://www.nature.com/articles/s43247-024-01270-5#ref-CR10),[11](https://www.nature.com/articles/s43247-024-01270-5#ref-CR11),[12](https://www.nature.com/articles/s43247-024-01270-5#ref-CR12),[13](https://www.nature.com/articles/s43247-024-01270-5#ref-CR13),[14](https://www.nature.com/articles/s43247-024-01270-5#ref-CR14),[15](https://www.nature.com/articles/s43247-024-01270-5#ref-CR15)</sup> have centered on seemingly contradictory hypotheses that the contrasting lagged effects of spring-warmth may either beneficially or adversely influence the terrestrial vegetation productivity in subsequent seasons. Under the theoretical framework of ecological memory<sup>[16](https://www.nature.com/articles/s43247-024-01270-5#ref-CR16)</sup>, those lagged effects can be encapsulated as exogenous (environmental) and endogenous (biological) components of memory. It essentially emphasizes the impact of antecedent conditions on current ecological dynamics, involving multiple aspects of hydrological processes and plant physiology. For instance, escalated extreme climate risk caused by enhanced summer water stress from the ESG (e.g., higher evapotranspiration<sup>[12](https://www.nature.com/articles/s43247-024-01270-5#ref-CR12)</sup> and soil moisture deficit<sup>[17](https://www.nature.com/articles/s43247-024-01270-5#ref-CR17)</sup>) may result in the excess losses of carbon, and increased ecosystem respiration in the autumn may offset carbon uptake<sup>[18](https://www.nature.com/articles/s43247-024-01270-5#ref-CR18),[19](https://www.nature.com/articles/s43247-024-01270-5#ref-CR19)</sup>. Conversely, the endogenous vegetation growth carryover (VGC) effect, which plays a crucial role in the seasonal vegetation dynamics, can continuously induce additional vegetation activity after a warmed spring, versus the aforementioned exogenous climatic legacy effect<sup>[15](https://www.nature.com/articles/s43247-024-01270-5#ref-CR15)</sup>. In particular, the strong VGC effect can neutralize the adverse abiotic effects induced by the ESG to preserve the lush gross primary productivity (GPP) of the resilient ecosystem<sup>[15](https://www.nature.com/articles/s43247-024-01270-5#ref-CR15),[20](https://www.nature.com/articles/s43247-024-01270-5#ref-CR20)</sup>. The core of these foundational hypotheses rests in which of the memory effects dominates the interseasonal vegetation-climate-carbon coupling. Although progress has been made in the evaluation for summer GPP, a comprehensive understanding that quantifies the response of summer net ecosystem productivity (NEP<sub>summer</sub>) to the ESG is still lacking.

Here, we hypothesized that the lagged effects of ESG exert a vital function in modulating summer ecosystem carbon sink. To do so, we integrated a long-term satellite-based vegetation index, three explicit estimates of carbon flux, and essential hydrometeorological variables to characterize interseasonal (spring-to-summer) ecosystem carbon feedback. These carbon flux datasets include (1) dynamic global vegetation models (DGVMs) obtained from TRENDY<sup>[21](https://www.nature.com/articles/s43247-024-01270-5#ref-CR21)</sup> version 9, (2) two atmospheric CO<sub>2</sub> inversions (ACIs), i.e., CAMS<sup>[22](https://www.nature.com/articles/s43247-024-01270-5#ref-CR22)</sup> and Jena CarboScope<sup>[23](https://www.nature.com/articles/s43247-024-01270-5#ref-CR23)</sup>, and (3) in-situ eddy covariance measurements from the global FLUXNET<sup>[24](https://www.nature.com/articles/s43247-024-01270-5#ref-CR24)</sup> network. We first investigated the spatial pattern of partial correlation between the spring leaf area index (LAI<sub>spring</sub>, which served as a proxy of vegetation greenness and phenological metric<sup>[25](https://www.nature.com/articles/s43247-024-01270-5#ref-CR25)</sup>) and two gridded independent NEP<sub>summer</sub> estimations from 1982 to 2015, and unveiled their non-local linkages in space and time by lagged maximum covariance analysis (MCA). In addition, we conducted an analysis based on flux-tower measurements to further test the overarching hypothesis and introduced a tree-based machine learning model in combination with an explainable AI approach (i.e., SHAP<sup>[26](https://www.nature.com/articles/s43247-024-01270-5#ref-CR26),[27](https://www.nature.com/articles/s43247-024-01270-5#ref-CR27)</sup>) to quantify this process (more details in *Methods*). Last, we explored the relationship between the sensitivity of summer carbon sink to the ESG and reforestation potential. Our study applied the boreal climatological definition for spring and summer, i.e., spring is the period of March-April-May (MAM) and summer is the period of June-July-August (JJA).

We demonstrated that the lagged effects of ESG are increasing simulated biomass production in summer across the northern vegetated areas from 1982 to 2015. In terrestrial biomes, we found response disparities that forest is stimulated more strongly by the ESG than grassland. Additionally, these findings are reconciled with the results from the atmospheric observation-based estimates and eddy covariance measurements of carbon flux. This study highlights the impacts of spring phenology and vegetation changes on summer carbon sink.

## Results

### Evidence of enhanced summer carbon sink induced by earlier spring greening (ESG)

By removing the covarying effects of summer temperature and precipitation, partial correlation analysis shows a prevailing positive correlation pattern between LAI<sub>spring</sub> and simulated NEP<sub>summer</sub> from TRENDY across the northern mid-high latitudes (70.2% of study area, Fig. [1b](https://www.nature.com/articles/s43247-024-01270-5#Fig1)), and the correlation is significant (*p* < 0.05) in western North America, Siberia, Central Asia, and southern Europe (Supplementary Fig. [1](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)). This is direct statistical evidence of the possible promoting effects of ESG on summer net carbon sink. In addition, a conspicuous negative correlation pattern is found over the cropland of Central North America, which may be purely attributed to the non-climate-driven agricultural management effects, i.e., intensified agriculture practice, including the expansion of cultivation and planting of new crop variants<sup>[28](https://www.nature.com/articles/s43247-024-01270-5#ref-CR28)</sup>. Considering the potentially ambiguous consequences of anthropogenic regulation on crop phenology and productivity, our subsequent focus will be solely on non-agricultural vegetation areas.

![Figure 1](https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs43247-024-01270-5/MediaObjects/43247_2024_1270_Fig1_HTML.png)

**Figure 1.** **Partial correlation between observed LAI<sub>spring</sub> and simulated NEP<sub>summer</sub> from 1982 to 2015.**

**a** widespread earlier leaf unfolding date and spring greening in the mid-high latitudes of the Northern Hemisphere (30° to 90°N) from 1982 to 2015. The horizontal and vertical axes of the color legend are the linear trends of LAI<sub>spring</sub> and the start of the growing season (SOS), respectively. Their spatial patterns are shown in Supplementary Fig. [2](https://www.nature.com/articles/s43247-024-01270-5#MOESM2). **b** the spatial distribution of partial correlation coefficients between GIMMS LAI<sub>spring</sub> and TRENDY NEP<sub>summer</sub>. **c** the changes of mean partial correlation coefficients with the increasing fraction of forest or grassland in pixels. **d** the changes of mean partial correlation coefficients with the increasing tree coverage in pixels. The error bars indicate a 95% confidence interval. The fraction of forest and grassland and the tree coverage is collected from MOD12C1 and MOD44B products, respectively.

With the increasing forest and grassland coverage, their partial correlation coefficients vary conversely (Fig. [1c](https://www.nature.com/articles/s43247-024-01270-5#Fig1)). Due to the higher resistance to enhanced water stress and stronger endogenous (biological) memory effects relative to exogenous (environmental) memory effects, forest tends to show an increase in correlation coefficients<sup>[15](https://www.nature.com/articles/s43247-024-01270-5#ref-CR15),[29](https://www.nature.com/articles/s43247-024-01270-5#ref-CR29)</sup>. By contrast, exogenous memory effects dominating the response of grassland to the ESG, particularly in drylands, and the notable vulnerability of herbaceous plants to climate extremes (e.g., drought) lead to decreased correlation coefficients for grassland<sup>[15](https://www.nature.com/articles/s43247-024-01270-5#ref-CR15),[17](https://www.nature.com/articles/s43247-024-01270-5#ref-CR17),[29](https://www.nature.com/articles/s43247-024-01270-5#ref-CR29),[30](https://www.nature.com/articles/s43247-024-01270-5#ref-CR30)</sup>. As a result, after excluding agricultural samples, the average partial correlation coefficients show a clear increase with increasing tree coverage (Fig. [1d](https://www.nature.com/articles/s43247-024-01270-5#Fig1)), which is in agreement with results shown in Fig. [1c](https://www.nature.com/articles/s43247-024-01270-5#Fig1). This trend is less apparent within relatively low tree coverage, since the related grid samples are a mixture of the other two biome types (namely shrubland and savanna), which present non-robust linear variation.

To further reveal the non-local connection between the ESG and summer ecosystem carbon sink, we employed a lagged MCA to explore the spatiotemporal coupling relationship between LAI<sub>spring</sub> and simulated NEP<sub>summer</sub>. Overall, the annual time expansion coefficients (refer to *Methods*) associated with the two data fields correlate significantly (*r* = 0.93, *p* < 0.001, Supplementary Fig. [3](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)), indicating that strong coupling exists in their leading modes. We found that the spatial patterns of the paired leading modes show relatively broad consistency in anomalies across northern areas (30° to 90°N, Fig. [2a, b](https://www.nature.com/articles/s43247-024-01270-5#Fig2)). Generally, in line with partial correlation analysis, the results based on the lagged MCA are robust evidence for the positive response of NEP<sub>summer</sub> to the ESG. It is noted that the corresponding anomaly patterns of LAI<sub>spring</sub> and NEP<sub>summer</sub> are contrary in parts of North America, where the negative partial correlation is observed in Fig. [1b](https://www.nature.com/articles/s43247-024-01270-5#Fig1). This is explained by the large-scale opposite phenomenon (i.e., spring phenology delay and browning occurrence; Fig. [1a](https://www.nature.com/articles/s43247-024-01270-5#Fig1)), and drier summer induced by covarying climate oscillations (e.g., ENSO)<sup>[11](https://www.nature.com/articles/s43247-024-01270-5#ref-CR11)</sup>.

![Figure 2](https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs43247-024-01270-5/MediaObjects/43247_2024_1270_Fig2_HTML.png)

**Figure 2.** **Maximum covariance analysis (MCA) between observed LAI<sub>spring</sub> and simulated NEP<sub>summer</sub> from 1982 to 2015.**

**a**, **b** the spatial patterns of MCA leading modes of GIMMS LAI<sub>spring</sub> and TRENDY NEP<sub>summer</sub>, respectively. The squared covariance fraction (SCF) between the two fields is 45%. A two-tailed Student’s *t*-test of heterogeneity regression confidence level is conducted to show the significance distribution (Supplementary Fig. [4](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)). **c** the overall distribution of the leading modes’ singular vectors of LAI<sub>spring</sub> and NEP<sub>summer</sub>. **d** the divergence of the leading modes’ singular vectors of four vegetation types. The extent of the box indicates the 25th and 75th percentiles.

The dominantly positive anomalies in the overall distribution of the standardized singular vectors (refer to *Methods*) for LAI<sub>spring</sub> and simulated NEP<sub>summer</sub> further support the comparatively unified conjunction of spring vegetation greening and summer carbon sink increase (Fig. [2c](https://www.nature.com/articles/s43247-024-01270-5#Fig2)). Subsequently, we examined the distinction in the responses of four vegetation types by comparing their singular vector distributions (Fig. [2d](https://www.nature.com/articles/s43247-024-01270-5#Fig2)). The synergetic LAI-NEP coupling pattern of the forest is found, i.e., the positive LAI<sub>spring</sub> anomalies in singular vectors are followed by more positive NEP<sub>summer</sub> anomalies, which differs from grassland. As seen by partial correlation analysis, this also embodies the converse responses between forest and grassland. The patterns of LAI<sub>spring</sub> anomalies are near zero for shrubland and savanna, whose NEP<sub>summer</sub> anomalies are predominantly positive, implying another kind of completely different response pattern.

To obtain more reliable insights into the interseasonal vegetation-carbon coupling, we further conducted similar analyses using atmospheric observation-based estimates of summer net ecosystem productivity (i.e., ACI NEP<sub>summer</sub>) to compare with the above results from DGVMs. It is noteworthy that the spatial resolution of NEP<sub>summer</sub> estimated by ACIs is much coarser than that of satellite-based LAI<sub>spring</sub>, which prevents calculating the precise partial correlation coefficients for each grid (Supplementary Fig. [5a](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)). Nonetheless, the trends of mean correlation coefficients with the increasing fraction of forest, grassland and tree coverage exhibit overall conformity with DGVMs (Supplementary Fig. [5b, c](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)). In addition, at a larger spatial scale, there is better agreement in the spatial patterns of standardized singular vectors as identified by MCA (Supplementary Fig. [6](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)). These results suggest that the lagged effects of ESG on NEP<sub>summer</sub> are also identifiable with atmospheric observations. Thus, multiple lines of evidence collectively support the notion that vegetation conditions related to greenness and phenology during springtime likely contribute to the enhancement of summer carbon sink.

### Site-based observations confirm our hypothesis

We further assessed the observation-based interseasonal connections between the ESG features (namely LAI<sub>spring</sub> and the start of the growing season, SOS) and NEP<sub>summer</sub> across 45 available FLUXNET sites. By using the Theil-Sen slope estimator and the Mann-Kendall test, we calculated the trends and statistical significance in each observational time series. It is found that the trends of LAI<sub>spring</sub> and SOS correlate with that of site-based NEP<sub>summer</sub> significantly (*r* = 0.41, *p* = 0.009 for LAI<sub>spring</sub>, *r* = −0.34, *p* = 0.041 for SOS, respectively; Fig. [3a, b](https://www.nature.com/articles/s43247-024-01270-5#Fig3)). These weak cross-site correlations may be dissembled by biome-dependent sensitivity to long-term climate effects<sup>[31](https://www.nature.com/articles/s43247-024-01270-5#ref-CR31)</sup>. On the other hand, those sites with significant increasing trends in spring greenness and significant advancing trends in SOS demonstrate higher level of NEP<sub>summer</sub> trends, compared to sites with non-significant trends in LAI and SOS (Fig. [3c](https://www.nature.com/articles/s43247-024-01270-5#Fig3)). We also discovered a strong negative correlation between pr(LAI<sub>spring</sub> - NEP<sub>summer</sub>) and pr(SOS - NEP<sub>summer</sub>) (*r* = −0.46, *p* = 0.008; Fig. [3d](https://www.nature.com/articles/s43247-024-01270-5#Fig3)), reflecting a certain consistency within the ESG features. Despite the sparse spatial distribution of in-situ observed sites and the limited length of instrumental records, the overall agreement between these observations and the results from process-based models and atmospheric inversions enhances our confidence in the parallel findings.

![Figure 3](https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs43247-024-01270-5/MediaObjects/43247_2024_1270_Fig3_HTML.png)

**Figure 3.** **Relationship of site-based summer carbon sink with two ESG features.**

**a** the partial correlation between the trends of satellite-based LAI<sub>spring</sub> and site-based NEP<sub>summer</sub>, denoted as pr(LAI<sub>spring</sub> - NEP<sub>summer</sub>). **b** the same as **a** but for pr(SOS - NEP<sub>summer</sub>). **c** trends of NEP<sub>summer</sub> in sites with different significant levels of LAI<sub>spring</sub> and SOS trends. Sig. + (−) and Non-sig. + (−) indicate significant and non-significant increasing (decreasing) trends. **d** scatterplot of pr(LAI<sub>spring</sub>-NEP<sub>summer</sub>) versus pr(SOS-NEP<sub>summer</sub>). The observations of NEP<sub>summer</sub> are collected from 45 flux-tower FLUXNET sites. The extent of the box indicates the 25th and 75th percentiles. The envelope indicates a 95% confidence interval.

### Explainable machine learning confirms our hypothesis

To test the hypothesis on the distinct responses of four vegetation types and quantify the effects of ESG, we implemented an explainable machine learning model that is a combination of a tree-based model (XGBoost) with SHAP algorithm<sup>[26](https://www.nature.com/articles/s43247-024-01270-5#ref-CR26),[27](https://www.nature.com/articles/s43247-024-01270-5#ref-CR27)</sup>. First, we used two ESG features (LAI<sub>spring</sub> and SOS) as analyzed in the previous sections, as well as summer LAI and seven hydrometeorological factors as potential drivers, and simulated NEP<sub>summer</sub> as the targeted predicted variable (more details in *Methods*). Second, we built an overall model based on all samples from the non-agricultural vegetated areas, and separate models for four vegetation types (forest, shrubland, savanna and grassland). We utilized SHAP values to distinguish between the positive and negative effects of ESG. In the testing phase, the coefficient of determination (*r*<sup>2</sup>) is 0.86 for the overall model and ranges from 0.59 to 0.71 for each separate models, indicating the high reliability of our established models in capturing the spring-to-summer vegetation-carbon coupling (Supplementary Fig. [7](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)).

The analyses identified that the influence of spring greenness on summer carbon sink shows mixed effects, whereas the influence of spring phenology is consistent across four vegetation types (Fig. [4](https://www.nature.com/articles/s43247-024-01270-5#Fig4)). In terms of forest, the samples having beneficial effects cluster in the quadrant with positive LAI<sub>spring</sub> anomalies (or negative SOS anomalies) and positive NEP<sub>summer</sub> anomalies, and vice versa (Fig. [4a, e](https://www.nature.com/articles/s43247-024-01270-5#Fig4)). The response patterns of the other vegetation types are somewhat similar to those of the forest. However, for shrubland and savanna, we discovered that vegetation over-browning in springtime can also play a relatively notable role in boosting summer vegetation productivity (Fig. [4b, c](https://www.nature.com/articles/s43247-024-01270-5#Fig4)). There is a possible explanation that this weak spring plant growth constrained by temperature can act as strong negative feedback to enhance interseasonal vegetation-soil moisture interaction towards elevating peak season activity<sup>[15](https://www.nature.com/articles/s43247-024-01270-5#ref-CR15),[32](https://www.nature.com/articles/s43247-024-01270-5#ref-CR32),[33](https://www.nature.com/articles/s43247-024-01270-5#ref-CR33)</sup>. In addition, the response patterns of grassland are less concentrative in contrast to the forest (Fig. [4d, h](https://www.nature.com/articles/s43247-024-01270-5#Fig4)). These findings provide valuable insights into the impact of ESG features on summer carbon sinks across different biomes, thus contributing to a comprehensive understanding and reconciling previous assessments.

![Figure 4](https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs43247-024-01270-5/MediaObjects/43247_2024_1270_Fig4_HTML.png)

**Figure 4.** **Response patterns of NEP<sub>summer</sub> on the ESG features for different vegetation types from 1982 to 2015.**

Four types of vegetation were analyzed and compared, including forest in **a**, **e**, shrubland in **b**, **f**, savanna in **c, g** and grassland in **d**, **h**. The results were from tree-based models combining the SHAP algorithm. The beneficial (adverse) effects on model output were classified by positive (negative) SHAP values.

We next used the overall model to calculate the marginal effects (refer to *Methods*) for the ESG features to quantify the magnitude of their isolate and conjoint effects, by adjusting the inputs of LAI<sub>spring</sub> and SOS with the additive perturbation of one standard deviation (std). Across the northern mid-high latitudes, the summer ecosystem carbon sink tends to be reinforced by the ESG widely (73.5% of the study area; Fig. [5a](https://www.nature.com/articles/s43247-024-01270-5#Fig5)). It is an important signal for the future changes of natural terrestrial carbon stocks under the scenario that anthropogenic warming alters spring vegetation dynamics continually. We also examined the NEP<sub>summer</sub> sensitivities to each ESG feature, which exhibit widespread positive patterns in space, particularly for spring phenology (Supplementary Fig. [8](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)). In general, the overall beneficial effects of ESG on NEP<sub>summer</sub> are found in all non-agricultural vegetation types (Fig. [5b](https://www.nature.com/articles/s43247-024-01270-5#Fig5)). Specifically, spring phenology advancement exerts a stronger influence on the summer carbon sink than vegetation greening. This is because vegetation greenness predominantly manifests mixed effects as seen in Fig. [4](https://www.nature.com/articles/s43247-024-01270-5#Fig4). Moreover, we found that shrubland and savanna biomes are more sensitive to the ESG in contrast to forest and grassland. This may be explained by the intrinsic water-use efficiency of shrubland and savanna can rapidly rise when exposed to enhanced water stress, with the prerequisite of summer soil moisture drying induced by the ESG<sup>[17](https://www.nature.com/articles/s43247-024-01270-5#ref-CR17),[30](https://www.nature.com/articles/s43247-024-01270-5#ref-CR30),[34](https://www.nature.com/articles/s43247-024-01270-5#ref-CR34)</sup>.

![Figure 5](https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs43247-024-01270-5/MediaObjects/43247_2024_1270_Fig5_HTML.png)

**Figure 5.** **Marginal effects of ESG features on NEP<sub>summer</sub> based on the machine learning model.**

**a** the spatial pattern of the marginal effects on NEP<sub>summer</sub> with concurrently perturbing 1 standard deviation (std) in LAI<sub>spring</sub> and SOS. **b** the heterogeneity of the marginal effects of four vegetation types. The error bars indicate ±1std.

### Implications of our study for reforestation efforts

The northern forest biome stands at the forefront of efforts to mitigate climate change<sup>[35](https://www.nature.com/articles/s43247-024-01270-5#ref-CR35)</sup>. As indicated above, the different sensitivities of biomes to the ESG motivate us to analyze whether reforestation could further amplify the beneficial effects of ESG. We found that the hotspots for reforestation<sup>[36](https://www.nature.com/articles/s43247-024-01270-5#ref-CR36)</sup> (Supplementary Fig. [9](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)) spatially collocate with the regions emerging with high marginal effects, such as east and central Siberia, and northwest America. The total area with coincidental tree restoration potential and positive marginal effects is roughly 1.5 × 10<sup>6</sup> km<sup>2</sup>, accounting for 35.8% of the non-agricultural vegetated areas. This suggests that tree restoration could reinforce the extra gain from the ESG. Another important implication is that the areas with greater tree restoration potential will gain more benefits from the stronger ESG, which are apparently higher than that of zero-planting areas (Fig. [6](https://www.nature.com/articles/s43247-024-01270-5#Fig6)). However, these benefits will diminish when the tree restoration potential exceeds 40%, which may be attributed to the objective fact that those regions are still in low tree coverage constrained by environmental factors, e.g., water supply and solar radiation. Generally, the presented results show that regions with moderate level of total tree restoration have the largest potential for summer carbon sink enhancement after a warmed spring (Supplementary Fig. [10](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)).

![Figure 6](https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs43247-024-01270-5/MediaObjects/43247_2024_1270_Fig6_HTML.png)

**Figure 6.** **Implications of the tree restoration potential and enhanced NEP<sub>summer</sub>.**

The tree restoration potential<sup>[36](https://www.nature.com/articles/s43247-024-01270-5#ref-CR36)</sup> indicates the maximum carrying capacity per pixel for tree restoration. The zero-planting means that the tree restoration potential is close to zero (Supplementary Fig. [7](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)). The error bars indicate a 95% confidence interval.

Previous work<sup>[37](https://www.nature.com/articles/s43247-024-01270-5#ref-CR37),[38](https://www.nature.com/articles/s43247-024-01270-5#ref-CR38)</sup> has reported that vegetation greening and phenological dynamics collectively impact both plant productivity and respiration, leading to the uncertain trade-off of ecosystem carbon sequestration. Our findings offset this concern by demonstrating that summer net carbon sink benefits from the spring-to-summer VGC effect. Furthermore, it should be noted that our study only focuses on the impact of ESG on summer above-ground biomass changes. Across the northern areas, climate change threatens an unknown quantity of carbon stocks which are massively stored in permafrost and peatlands<sup>[39](https://www.nature.com/articles/s43247-024-01270-5#ref-CR39),[40](https://www.nature.com/articles/s43247-024-01270-5#ref-CR40)</sup>. Accelerated underground carbon releases can also be triggered by anthropogenic warming and vegetation dynamics, versus the increased carbon uptake in vegetated areas. Future research is encouraged to make critical advances in the evaluation of the imbalance between carbon gain and loss concerning the seasonal vegetation-carbon coupling. This will provide a deeper understanding of the complex dynamics and interactions involved, ultimately contributing to more accurate assessments of carbon sequestration potential and the impacts of environmental changes on ecosystem carbon balance.

In summary, our work provided robust evidence that vegetation dynamics in springtime act to increase summer vegetation productivity, based on the parallel results from the process-based and atmospheric observation-based estimates of carbon flux. We further exploited site-derived eddy covariance measurements and a machine learning approach to elucidate the effects of ESG toward a better understanding of the biophysical process associated with greenness and phenology. These time-lagged effects vary with vegetation types due to the mutually independent ecosystem functions. Specifically, the forest biome maintains a consistent and positive relationship with the ESG, revealing its relatively stable functioning on carbon sequestration. By contrast, grassland in arid and semi-arid regions is weakly stimulated, as indicative of increasing risks of declining carbon sink in summer. Finally, we found that terrestrial biomes have a predominantly positive sensitivity to the ESG over the mid-high latitudes of the Northern Hemisphere, particularly for shrubland and savanna. These findings underscore the importance of investigating the spring-to-summer vegetation-climate-carbon interaction under global warming.

## Methods

### Experimental framework design

In this study, we first used satellite-based LAI<sub>spring</sub> (as a proxy of vegetation greenness and phenology) and three explicit NEP<sub>summer</sub> estimates to provide the evidence for enhanced summer ecosystem carbon sink from ESG, by partial correlation analysis and MCA. These methods enable us to reveal the complex spatiotemporal coupling relationships that underlie them. Subsequently, we built explainable machine learning models to gain the process understanding of interseasonal vegetation-carbon coupling. For this modeled analysis, we complemented the start of the growing season to better characterize spring phenological dynamics, which moderately correlated with LAI (*r* = −0.43, *p* < 0.001).

### Vegetation index and phenological metric

Vegetation indices are key parameters of vegetation structure and function to study global change. Here, LAI was used as an observational proxy of vegetation greenness and phenological metric. The LAI dataset was derived from the Global Inventory Monitoring and Modeling Studies (GIMMS) LAI3g product, which uses the GIMMS NDVI3g and Moderate Resolution Imaging Spectroradiometer (MODIS) LAI dataset as input and is assimilated based on an Artificial Neural Network model<sup>[41](https://www.nature.com/articles/s43247-024-01270-5#ref-CR41)</sup>. This global satellite product has a spatial resolution of 8 × 8 km<sup>2</sup> at biweekly intervals and has been widely applied in environmental science. We calculated the spring LAI average for the period 1982-2015.

The growing-season vegetation dynamics and regional carbon budget have a close relationship with the surface freeze/thaw state, in particular for mid-high latitudes, which can serve as a natural representation of both commence and cease of biological activities<sup>[11](https://www.nature.com/articles/s43247-024-01270-5#ref-CR11),[42](https://www.nature.com/articles/s43247-024-01270-5#ref-CR42)</sup>. Therefore, we extracted the date of spring phenological metric (i.e., SOS) by using a daily satellite microwave freeze/thaw record archive from the Making Earth System Data Records for Use in Research Environments (MEaSUREs) program at a 25 × 25 km<sup>2</sup> spatial resolution<sup>[43](https://www.nature.com/articles/s43247-024-01270-5#ref-CR43)</sup>. Despite this coarse resolution is subject to inherent limitations which lie in the potential loss of spatial details and the local-scale variations of phenological state, this dataset still well serves our research purpose as other datasets used for investigating SOS impact share similar spatial resolution. Specifically, we prescribed the SOS based on the criteria of at least 12 days in thaw status out of consecutive 15 days, and this condition should be satisfied in the next 60 days<sup>[11](https://www.nature.com/articles/s43247-024-01270-5#ref-CR11)</sup>. Note that the leaf-out time of forest species is driven by various factors including light (e.g., beech trees) and temperature, whereas it is not possible to distinguish between temperature-driven and light-intensity-driven forest types with the technique used in this paper.

### Ecosystem carbon fluxes

To estimate the summer ecosystem carbon sequestration, we used three independent carbon flux datasets for the period of 1982 to 2015. The first is eight dynamic global vegetation models ensemble from TRENDY<sup>[21](https://www.nature.com/articles/s43247-024-01270-5#ref-CR21)</sup> v9, including CABLE, IBIS, SDGVM, DLEM, ISAM, LPJ, ORCHIDEE, and VISIT. Note that we only included the models with a spatial resolution of 0.5°, while omitting the models with coarser resolution<sup>[44](https://www.nature.com/articles/s43247-024-01270-5#ref-CR44)</sup>. These models are forced under the simulation 2 (varying CO<sub>2</sub> and climate). The net ecosystem productivity is represented as the difference between GPP and terrestrial ecosystem respiration (the sum of autotrophic respiration and heterotrophic respiration). The second dataset of carbon flux is two long-term atmospheric inversions ensemble from CAMS version 17r1<sup>[22](https://www.nature.com/articles/s43247-024-01270-5#ref-CR22)</sup> and Jena CarboScope version s76oc\_v2022 (ref. <sup>[23](https://www.nature.com/articles/s43247-024-01270-5#ref-CR23)</sup>), which both assimilated surface-to-atmosphere CO<sub>2</sub> measurements and their spatial resolutions are 1.9° × 3.75° and 4° × 5°, respectively. We remapped them to regular gridded outputs with a spatial resolution of 1° × 1°. In addition to TRENDY and ACIs, we also collected the eddy covariance measurements derived from FLUXNET 2015 dataset<sup>[24](https://www.nature.com/articles/s43247-024-01270-5#ref-CR24)</sup>. We selected the EC carbon flux tower sites that provide at least 7 years of observational records, and are overall free from low-quality measurements (e.g., missing values). We also excluded those sites dominated by cropland. Finally, 45 sites (Supplementary Table [1](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)) were included for the investigation of the seasonal vegetation-carbon relationship.

### Hydrometeorological data

The root-zone soil moisture (SM) data were collected from GLEAM v3.2a<sup>[45](https://www.nature.com/articles/s43247-024-01270-5#ref-CR45)</sup>. The GLEAM algorithm assimilates microwave-based surface soil moisture into the soil profile to correct for random errors in forcing datasets. The generated surface hydrological elements from GLEAM have been proven effective in land-atmospheric interaction studies<sup>[46](https://www.nature.com/articles/s43247-024-01270-5#ref-CR46)</sup>. The monthly downwelling shortwave radiation (Srad) with 0.5° × 0.625° spatial resolution was obtained from Modern-Era Retrospective analysis for Research and Applications (MERRA) v2 global reanalysis product<sup>[47](https://www.nature.com/articles/s43247-024-01270-5#ref-CR47)</sup>. The monthly temperature (Temp), precipitation (Prec) and vapor pressure deficit (VPD) are collected from the Climatic Research Unit Time Series (CRU TS) v4.05 dataset<sup>[48](https://www.nature.com/articles/s43247-024-01270-5#ref-CR48)</sup> with a spatial resolution of 0.5°. The VPD is represented as the difference between saturated vapor pressure (SVP) and actual vapor pressure, and the SVP is calculated based on the empirical equation using air temperature.

### Land cover map, vegetation continuous fields and tree restoration potential

Divergent vegetation is highly heterogeneous in the aspect of ecosystem functioning, thereby resulting in different responses to ESG. Hence, we considered vegetation types and composition structures to discern these responses. For vegetation types, we primarily investigated forest, shrubland, savanna, and grassland from the MODIS land cover map (MCD12C1) in 2011 according to the International Geosphere-Biosphere Programme (IGBP) classification scheme. Note that cropland is a land-use type extensively impacted by human activities (e.g., tillage, irrigation), and is therefore excluded from this study. Moreover, we supplemented the analysis using vegetation continuous fields data, which is derived from MODIS global surface vegetation cover product (MOD44B) in 2011. This dataset includes the percentages of three components in each grid cell, i.e., tree cover, non-tree, and non-vegetated cover. We focused on the distinctive responses of tree cover percentage to carbon sink. In this study, both datasets mentioned above refer to a specific year (2011) because the coarse spatial resolution can offset the impacts induced by their potential temporal changes during our study period. In addition, the tree restoration potential dataset<sup>[36](https://www.nature.com/articles/s43247-024-01270-5#ref-CR36)</sup> was collected to represent the realizable scenario of large-scale tree recovery. All data sets were resampled to match the two gridded carbon flux data with 0.5° and 1° spatial resolutions, and unified to cover the time span from 1982 to 2015 (information summarized in Supplementary Table [2](https://www.nature.com/articles/s43247-024-01270-5#MOESM2)).

### Maximum covariance analysis (MCA)

MCA separates multiple independent coupling modes from two data fields (left field ${Q}_{\left(n\right)}$ and right field ${P}_{\left(n\right)}$), and reveals their spatial relationship in the temporal domain by applying Singular Vector Decomposition (SVD) on the maximum covariance matrix $C\left(Q,P\right)$<sup>[49](https://www.nature.com/articles/s43247-024-01270-5#ref-CR49)</sup>. The correlation of two data fields’ time expansion coefficients denotes the level of their coupling strength. In this study, MCA is used to explore the coupling pattern of LAI<sub>spring</sub> and NEP<sub>summer</sub>. Mathematically, we defined two data matrixes $Q\left[i\times n\right]$ and $P\left[j\times n\right]$, where $Q$ and $P$ indicate the normalized LAI and NEP weighted by the square root of the cosine of the corresponding latitude<sup>[17](https://www.nature.com/articles/s43247-024-01270-5#ref-CR17)</sup>, respectively, $i$ and $j$ indicate the number of pixels, and *n* indicates the number of samples (34 years). The covariance matrix $C\left(Q,P\right)$ is represented as a sum of orthogonal SVD modes:

$$
C=\mathop{\sum }\limits_{m=1}^{N}{\sigma }_{m}{q}_{m}{p}_{m}^{T}
$$

(1)

Where ${q}_{m}$ and ${p}_{m}$ indicate the *m*-th modes of the left and right fields corresponding to the eigenvalue ${\sigma }_{m}$, respectively, and $N$ indicates the number of decomposed dimensions. The time expansion coefficients (${a}_{m}$ and ${b}_{m}$) are calculated as:

$$
\begin{array}{c}{Q}_{\left(n\right)}=\mathop{\sum }\limits_{m=1}^{N}{a}_{m}\left(n\right){q}_{m},{P}_{\left(n\right)}=\mathop{\sum }\limits_{m=1}^{N}{b}_{m}\left(n\right){p}_{m}\\ {a}_{m}\left(n\right)={q}_{m}^{T}{Q}_{\left(n\right)},{b}_{m}\left(n\right)={p}_{m}^{T}{P}_{\left(n\right)}\end{array}
$$

(2)

### Machine learning method and interpretability

Extreme Gradient Boosting (XGBoost) is an advanced supervised tree-based model that has proved its excellent performance in carbon flux prediction<sup>[50](https://www.nature.com/articles/s43247-024-01270-5#ref-CR50),[51](https://www.nature.com/articles/s43247-024-01270-5#ref-CR51)</sup>. Owing to its flexible framework<sup>[50](https://www.nature.com/articles/s43247-024-01270-5#ref-CR50)</sup> and inherent interpretability<sup>[52](https://www.nature.com/articles/s43247-024-01270-5#ref-CR52)</sup>, XGBoost is a trustworthy method to fulfill the task of this study. We used two factors describing spring phenology and greenness (namely SOS and LAI), summer LAI and seven hydrometeorological controlling factors (namely Temp, Prec, SM, VPD and Srad in summer, as well as Temp and Prec in spring) as model inputs, and NEP<sub>summer</sub> as the targeted predicted variable. To get the optimal model configuration, we randomly split all samples into four parts: training set (75%), validation set (10%), optimization set (10%) and test set (5%). We first trained an initial model and exploited a validation set for early stopping. Then, we applied a specific incremental search algorithm to tune the hyperparameters with the optimization set, and evaluated the model performance in the testing phase. Here, we embedded an explainable approach (i.e., SHAP algorithm<sup>[27](https://www.nature.com/articles/s43247-024-01270-5#ref-CR27)</sup>) into the XGBoost Model to deepen our understanding of interseasonal ecosystem carbon feedback. In particular, we applied TreeSHAP<sup>[26](https://www.nature.com/articles/s43247-024-01270-5#ref-CR26)</sup> and integrated it into XGBoost modeling. TreeSHAP builds theoretical knowledge on previous model-agnostic work based on classic game theory (Shapley values), aiming to improve the interpretability of tree-based models<sup>[26](https://www.nature.com/articles/s43247-024-01270-5#ref-CR26),[53](https://www.nature.com/articles/s43247-024-01270-5#ref-CR53)</sup>. From the perspective of application in machine learning, interpretability means that the model can use input features as an information source to determine their positive or negative effects on model output. Generally, we exploited this SHAP value to decipher the impacts of each model feature on the target prediction. For instance, the negative SOS anomalies inputs (Fig. [4e](https://www.nature.com/articles/s43247-024-01270-5#Fig4)) produce positive SHAP values accompanied by positive NEP<sub>summer</sub> anomalies, which indicates beneficial signals captured by the model between the input and output.

In the sensitivity analysis, we calculated the mean values of each variable from 1982 to 2015, and perturbated each variable by adding one std for LAI<sub>spring</sub> and subtracting one std for SOS. Then, the overall tree-model was run to predict NEP (*NEP*<sub><em>pre</em></sub>) in different situations. The sensitivity of NEP to LAI<sub>spring</sub> is calculated using Eq. ([3](https://www.nature.com/articles/s43247-024-01270-5#Equ3)), and it is the same for SOS. We also calculated the marginal effects (*ME*) to assess the changes of summer carbon sink induced by ESG, according to Eq. ([4](https://www.nature.com/articles/s43247-024-01270-5#Equ4)).

$$
{{NEP}}_{{sensitivity}}=\frac{{{NEP}}_{{pre},+1{std}\, \left({LAI}\right)}-{{NEP}}_{{pre}}}{{{std}}_{({LAI})}}
$$

(3)

$$
{ME}=\frac{{{NEP}}_{{pre},+1\, {std}({LAI})\, {{\& }}\, -1{std}({SOS})}-{{NEP}}_{{pre}}}{{{std}}_{({NEP})}}
$$

(4)

## Data availability

The Advanced Very High-Resolution Radiometer GIMMS LAI3g is available from Dr. Zaichun Zhu (zhu.zaichun@gmail.com). The freeze/thaw record from MEaSUREs is available at [https://nsidc.org/data/NSIDC-0477/versions/4](https://nsidc.org/data/NSIDC-0477/versions/4). The temperature, precipitation, vapor pressure from CRU TS v4.05 are available at [https://crudata.uea.ac.uk/cru/data/hrg/](https://crudata.uea.ac.uk/cru/data/hrg/). The downwelling shortwave radiation from MERRA2 is available at [https://goldsmr4.gesdisc.eosdis.nasa.gov/data/MERRA2\_MONTHLY/](https://goldsmr4.gesdisc.eosdis.nasa.gov/data/MERRA2_MONTHLY/). The root-zone soil moisture from GLEAM v3.2a is available at [https://www.gleam.eu/](https://www.gleam.eu/). The outputs of dynamics vegetation global models generated by TRENDY v9 are available from Dr. Stephen Sitch (s.a.sitch@exeter.ac.uk) upon request. The eddy covariance measurements FLUXNET 2015 data are available at [https://fluxnet.org/](https://fluxnet.org/). The land cover from MOD12C1 is available at [https://lpdaac.usgs.gov/news/modisterra-land-cover-types-yearly-l3-global-005deg-cmg-mod12c1/](https://lpdaac.usgs.gov/news/modisterra-land-cover-types-yearly-l3-global-005deg-cmg-mod12c1/). The vegetation continuous field from MOD44B is available at [https://lpdaac.usgs.gov/products/mod44bv006/](https://lpdaac.usgs.gov/products/mod44bv006/). The tree restoration potential dataset is available from Dr. Jean Francois Bastin (bastin.jf@gmail.com). The data used to create the figures can be found at [https://doi.org/10.6084/m9.figshare.25195502.v1](https://doi.org/10.6084/m9.figshare.25195502.v1).

## Code availability

Codes used to generate main figures are available on request from the authors.

## Acknowledgements

The research was supported by the National Natural Science Foundation of China (Grant no. 41971031) and the National Science Fund for Distinguished Young Scholars (Grant no. 42225107).

### Authors and Affiliations

1. School of Geography and Planning, Sun Yat-sen University, Guangzhou, Guangdong, 510275, China

   Yijia Ren, Jianxiu Qiu & Xiaoping Liu
2. Key Laboratory of Water Cycle and Related Land Surface Processes, Institute of Geographic Sciences and Natural Resources Research, Chinese Academy of Sciences, Beijing, 100101, China

   Yijia Ren
3. University of Chinese Academy of Sciences, Beijing, 100049, China

   Yijia Ren
4. School of Environmental Science and Engineering, Southern University of Science and Technology, Shenzhen, Guangdong, 518055, China

   Zhenzhong Zeng
5. College of Life and Environmental Sciences, University of Exeter, Exeter, EX4 4RJ, UK

   Stephen Sitch
6. Department of Environmental Engineering, Technical University of Denmark, 2800 Kgs, Lyngby, Denmark

   Kim Pilegaard
7. Sino-French Institute for Earth System Science, College of Urban and Environmental Sciences, Peking University, Beijing, 100871, China

   Tianyao Yang & Wenping Yuan
8. Department of Agroecology, Aarhus University, Slagelse, 4200, Denmark

   Sheng Wang
9. Department of Atmospheric Sciences, University of Illinois Urbana-Champaign, Urbana, IL, 61801, USA

   Atul K. Jain

### Contributions

Conceptualization: Yijia Ren, Jianxiu Qiu, and Zhenzhong Zeng. Methodology: Yijia Ren, and Jianxiu Qiu. Investigation: Yijia Ren, Jianxiu Qiu, and Tianyao Yang. Writing—original draft: Yijia Ren, Jianxiu Qiu, and Zhenzhong Zeng. All authors contributed to reviewing & editing of this manuscript.

### Corresponding author

Correspondence to [Jianxiu Qiu](mailto:qiujianxiu@mail.sysu.edu.cn).

## Ethics declarations

### Competing interests

The authors declare no competing interests.

## Peer review

### Peer review information

*Communications Earth & Environment* thanks Cyrille Rathgeber and Camile Sothe for their contribution to the peer review of this work. Primary Handling Editor: Aliénor Lavergne. A peer review file is available.

## Additional information

**Publisher’s note** Springer Nature remains neutral with regard to jurisdictional claims in published maps and institutional affiliations.

## Supplementary information

### [Supplementary information](https://static-content.springer.com/esm/art%3A10.1038%2Fs43247-024-01270-5/MediaObjects/43247_2024_1270_MOESM2_ESM.pdf)

## References (53 total, showing 53)

1. Penuelas, J. & Filella, I. Responses to a warming world. *Science* **294**, 793–795 (2001). https://doi.org/10.1126/science.1066860

2. Gulev S. K. et al. Changing State of the Climate System. In *Climate Change 2021: The Physical Science Basis. Contribution of Working Group I to the Sixth Assessment Report of the Intergovernmental Panel on Climate Change* (eds Masson-Delmotte et al.). (Cambridge Univ. Press, 2021).

3. Schwartz, M. D., Ahas, R. & Aasa, A. Onset of spring starting earlier across the Northern Hemisphere. *Glob. Change Biol*. **12**, 343–351 (2006). https://doi.org/10.1111/j.1365-2486.2005.01097.x

4. Zhang, H., Chuine, I., Regnier, P., Ciais, P. & Yuan, W. Deciphering the multiple effects of climate warming on the temporal shift of leaf unfolding. *Nat. Clim. Change.* **12**, 193–199 (2022). https://doi.org/10.1038/s41558-021-01261-w

5. Piao, S. et al. Plant phenology and global climate change: Current progresses and challenges. *Glob. Change Biol.* **25**, 1922–1940 (2019). https://doi.org/10.1111/gcb.14619

6. Blackport, R., Fyfe, J. C. & Screen, J. A. Decreasing subseasonal temperature variability in the northern extratropics attributed to human influence. *Nat. Geosci.* **14**, 719–723 (2021). https://doi.org/10.1038/s41561-021-00826-w

7. Forkel, M. et al. Enhanced seasonal CO<sub>2</sub> exchange caused by amplified plant productivity in northern ecosystems. *Science* **351**, 696–699 (2016). https://doi.org/10.1126/science.aac4971

8. Graven, H. D. et al. Enhanced Seasonal Exchange of CO<sub>2</sub> by Northern Ecosystems Since 1960. *Science* **341**, 1085–1089 (2013). https://doi.org/10.1126/science.1239207

9. Myneni, R. B., Keeling, C. D., Tucker, C. J., Asrar, G. & Nemani, R. R. Increased plant growth in the northern high latitudes from 1981 to 1991. *Nature* **386**, 698–702 (1997). https://doi.org/10.1038/386698a0

10. Angert, A. et al. Drier summers cancel out the CO<sub>2</sub> uptake enhancement induced by warmer springs. *Proc. Natl Acad. Sci. USA* **102**, 10823–10827 (2005). https://doi.org/10.1073/pnas.0501647102

11. Buermann, W., Bikash, P. R., Jung, M., Burn, D. H. & Reichstein, M. Earlier springs decrease peak summer productivity in North American boreal forests. *Environ. Res. Lett.* **8**, 24027 (2013). https://doi.org/10.1088/1748-9326/8/2/024027

12. Buermann, W. et al. Widespread seasonal compensation effects of spring warming on northern plant productivity. *Nature* **562**, 110–114 (2018). https://doi.org/10.1038/s41586-018-0555-7

13. Gao, S. et al. An earlier start of the thermal growing season enhances tree growth in cold humid areas but not in dry areas. *Nat. Ecol. Evol.* **6**, 397–404 (2022). https://doi.org/10.1038/s41559-022-01668-4

14. Gonsamo, A., Chen, J. M. & Ooi, Y. W. Peak season plant activity shift towards spring is reflected by increasing carbon uptake by extratropical ecosystems. *Glob. Change Biol.* **24**, 2117–2128 (2018). https://doi.org/10.1111/gcb.14001

15. Lian, X. et al. Seasonal biological carryover dominates northern vegetation growth. *Nat. Commun.* **12**, 1–10 (2021). https://doi.org/10.1038/s41467-021-21223-2

16. Ogle, K. et al. Quantifying ecological memory in plant and ecosystem processes. *Ecol. Lett.* **18**, 221–235 (2015). https://doi.org/10.1111/ele.12399

17. Lian, X. et al. Summer soil drying exacerbated by earlier spring greening of northern vegetation. *Sci. Adv.* **6**, eaax0255 (2020). https://doi.org/10.1126/sciadv.aax0255

18. Piao, S. et al. Net carbon dioxide losses of northern ecosystems in response to autumn warming. *Nature* **451**, 49–52 (2008). https://doi.org/10.1038/nature06444

19. Tang, R. et al. Increasing terrestrial ecosystem carbon release in response to autumn cooling and warming. *Nat. Clim. Change* **12**, 380–385 (2022). https://doi.org/10.1038/s41558-022-01304-w

20. Ingrisch, J. & Bahn, M. Towards a comparable quantification of resilience. *Trends Ecol Evol* **33**, 251–259 (2018). https://doi.org/10.1016/j.tree.2018.01.013

21. Sitch, S. et al. Recent trends and drivers of regional sources and sinks of carbon dioxide. *Biogeosciences* **12**, 653–679 (2015). https://doi.org/10.5194/bg-12-653-2015

22. Chevallier, F. et al. Inferring CO<sub>2</sub> sources and sinks from satellite observations: Method and application to TOVS data. *J. Geophys* **110**, D24309 (2005). https://doi.org/10.1029/2005jd006390

23. Rodenbeck, C., Houweling, S., Gloor, M. & Heimann, M. CO<sub>2</sub> flux history 1982–2001 inferred from atmospheric data using a global inversion of atmospheric transport. *Atmos. Chem. Phys.* **3**, 1919–1964 (2003). https://doi.org/10.5194/acp-3-1919-2003

24. Pastorello, G. et al. The FLUXNET2015 dataset and the ONEFlux processing pipeline for eddy covariance data. *Sci. Data* **7**, 1–27 (2020). https://doi.org/10.1038/s41597-020-0534-3

25. Zhu, Z. et al. Greening of the Earth and its drivers. *Nat. Clim. Change* **6**, 791–795 (2016). https://doi.org/10.1038/nclimate3004

26. Lundberg, S. M. et al. From local explanations to global understanding with explainable AI for trees. *Nat. Mach. Intell.* **2**, 56–67 (2020). https://doi.org/10.1038/s42256-019-0138-9

27. Lundberg S. M. & Lee S. I. A Unified Approach to Interpreting Model Predictions. 31st Annual Conference on Neural Information Processing Systems (NIPS) Long Beach, CA (2017).

28. Raz-Yaseef, N. et al. Vulnerability of crops and native grasses to summer drying in the US Southern Great Plains. *Agric. Ecosyst. Environ.* **213**, 209–218 (2015). https://doi.org/10.1016/j.agee.2015.07.021

29. Liu, Y., Schwalm, C. R., Samuels-Crow, K. E. & Ogle, K. Ecological memory of daily carbon exchange across the globe and its importance in drylands. *Ecol. Lett.* **22**, 1806–1816 (2019). https://doi.org/10.1111/ele.13363

30. Yu, Z. et al. Global gross primary productivity and water use efficiency changes under drought stress. *Environ. Res. Lett.* **12**, 014016 (2017). https://doi.org/10.1088/1748-9326/aa5258

31. Seddon, A. W. R., Macias-Fauria, M., Long, P. R., Benz, D. & Willis, K. J. Sensitivity of global terrestrial ecosystems to climate variability. *Nature* **531**, 229–232 (2016). https://doi.org/10.1038/nature16986

32. Higgins, S. I., Conradi, T. & Muhoko, E. Shifts in vegetation activity of terrestrial ecosystems attributable to climate trends. *Nat. Geosci.* **16**, 147–153 (2023). https://doi.org/10.1038/s41561-022-01114-x

33. Keenan, T. F. & Riley, W. J. Greening of the land surface in the world’s cold regions consistent with recent warming. *Nat. Clim. Chang.* **8**, 825–828 (2018). https://doi.org/10.1038/s41558-018-0258-y

34. Kannenberg, S. A., Driscoll, A. W., Szejner, P., Anderegg, W. R. L. & Ehleringer, J. R. Rapid increases in shrubland and forest intrinsic water-use efficiency during an ongoing megadrought. *Proc. Natl Acad. Sci. USA* **118**, e2118052118 (2021). https://doi.org/10.1073/pnas.2118052118

35. Myneni, R. B. et al. A large carbon sink in the woody biomass of Northern forests. *Proc. Natl Acad. Sci. USA* **98**, 14784–14789 (2001). https://doi.org/10.1073/pnas.261555198

36. Bastin, J.-F. et al. The global tree restoration potential. *Science* **365**, 76–79 (2019). https://doi.org/10.1126/science.aax0848

37. Keenan, T. F. et al. Net carbon uptake has increased through warming-induced changes in temperate forest phenology. *Nat. Clim. Change* **4**, 598–604 (2014). https://doi.org/10.1038/nclimate2253

38. Liu, X. et al. European carbon uptake has not benefited from vegetation greening. *Geophys. Res. Lett.* **48**, 1641–1650 (2021). https://doi.org/10.1029/2021gl094870

39. Loisel, J. et al. Expert assessment of future vulnerability of the global peatland carbon sink. *Nat. Clim. Chang.* **11**, 70–7 (2021). https://doi.org/10.1038/s41558-020-00944-0

40. Miner, K. R. et al. Permafrost carbon emissions in a changing Arctic. *Nat. Rev. Earth Environ.* **3**, 55–67 (2022). https://doi.org/10.1038/s43017-021-00230-3

41. Zhu, Z. et al. Global Data Sets of Vegetation Leaf Area Index (LAI)3g and Fraction of Photosynthetically Active Radiation (FPAR)3g Derived from Global Inventory Modeling and Mapping Studies (GIMMS) Normalized Difference Vegetation Index (NDVI3g) for the Period 1981 to 2011. *Remote Sens.* **5**, 927–948 (2013). https://doi.org/10.3390/rs5020927

42. Kimball, J. S., McDonald, K. C., Running, S. W. & Frolking, S. E. Satellite radar remote sensing of seasonal growing seasons for boreal and subalpine evergreen forests. *Remote Sens. Environ.* **90**, 243–258 (2004). https://doi.org/10.1016/j.rse.2004.01.002

43. Kim, Y., Kimball, J. S., Zhang, K. & McDonald, K. C. Satellite detection of increasing Northern Hemisphere non-frozen seasons from 1979 to 2008: Implications for regional vegetation growth. *Remote Sens. Environ* **121**, 472–487 (2012). https://doi.org/10.1016/j.rse.2012.02.014

44. Jung, M. et al. Compensatory water effects link yearly global land CO<sub>2</sub> sink changes to temperature. *Nature* **541**, 516–520 (2017). https://doi.org/10.1038/nature20780

45. Martens, B. et al. GLEAM v3: satellite-based land evaporation and root-zone soil moisture. *Geosci. Model Dev.* **10**, 1903–1925 (2017). https://doi.org/10.5194/gmd-10-1903-2017

46. Li, Y. et al. Divergent hydrological response to large-scale afforestation and vegetation greening in China. *Sci. Adv.* **4**, eaar4182 (2018). https://doi.org/10.1126/sciadv.aar4182

47. Gelaro, R. et al. The modern-era retrospective analysis for research and applications, Version 2 (MERRA-2). *J. Clim.* **30**, 5419–5454 (2017). https://doi.org/10.1175/jcli-d-16-0758.1

48. Harris, I., Osborn, T. J., Jones, P. & Lister, D. Version 4 of the CRU TS monthly high-resolution gridded multivariate climate dataset. *Sci. Data* **7**, 1–18 (2020). https://doi.org/10.1038/s41597-020-0453-3

49. He, C. et al. Hydroclimate footprint of pan-Asian monsoon water isotope during the last deglaciation. *Sci. Adv.* **7**, eabe2611 (2021). https://doi.org/10.1126/sciadv.abe2611

50. Chen, T. & Guestrin, C. XGBoost: a scalable tree boosting system. In *Proceedings of the 22nd ACM SIGKDD International Conference on Knowledge Discovery and Data Mining, San Francisco, California, USA*. 785–794 (Association for Computing Machinery, 2016).

51. Liu, J. et al. Comparative analysis of two machine learning algorithms in predicting site-level net ecosystem exchange in major biomes. *Remote Sens*. **13**, 2242 (2021). https://doi.org/10.3390/rs13122242

52. Zhang, W., Wu, C., Zhong, H., Li, Y. & Wang, L. Prediction of undrained shear strength using extreme gradient boosting and random forest based on Bayesian optimization. *Geosci. Front.* **12**, 469–477 (2021). https://doi.org/10.1016/j.gsf.2020.03.007

53. Shapley, L. S. A value for n-person games. *Contributions to the Theory of Games*, (1953).
