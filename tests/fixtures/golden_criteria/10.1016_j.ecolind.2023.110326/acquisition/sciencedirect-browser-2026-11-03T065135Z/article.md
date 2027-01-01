---
title: "Climate warming-induced phenology changes dominate vegetation productivity in Northern Hemisphere ecosystems"
authors: "Chaoya Dang, Zhenfeng Shao, Xiao Huang, Qingwei Zhuang, Gui Cheng, Jiaxin Qian"
journal: "Ecological Indicators"
doi: "10.1016/j.ecolind.2023.110326"
publication_dates: [{"kind": "unspecified", "value": "2023/07/01", "source": "citation_publication_date"}, {"kind": "online", "value": "2023/05/07", "source": "citation_online_date"}]
source: "elsevier_html"
acquisition:
  provider: "elsevier"
  route: "browser_html"
  representation: "html"
  transport: "browser"
  fallback_used: false
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 11272
---

# Climate warming-induced phenology changes dominate vegetation productivity in Northern Hemisphere ecosystems

## Affiliations

<a id="elsevier-af005"></a>Chaoya Dang, Zhenfeng Shao, Qingwei Zhuang, Gui Cheng, Jiaxin Qian a The State Key Laboratory of Information Engineering in Surveying, Mapping and Remote Sensing, Wuhan University, Wuhan 430079, China

<a id="elsevier-af010"></a>Xiao Huang b Department of Geosciences, University of Arkansas, Fayetteville, AR 72701, USA

## Correspondence

<a id="elsevier-cor1"></a>Zhenfeng Shao ⁎ Corresponding author.

## Highlights

<a id="elsevier-ab005"></a>

- Vegetation productivity generally increases at middle and high latitudes in the Northern Hemisphere.
- Phenology changes play an important role in vegetation productivity.
- Investigated the spatial patterns of the dominant drivers of vegetation productivity changes.

## Abstract

<a id="elsevier-ab010"></a>

The climate change is expected to trigger changes in vegetation phenology, temperature, and soil moisture (SM), altering the productivity of ecosystems. Despite numerous existing efforts, however, their contradicting conclusions suggest that how vegetation productivity is impacted by these factors still remains unclear in the Northern Hemisphere ecosystems (≥25°N). This study used the optimal fingerprint (OFP) method and redundancy analysis (RDA) to attribute the importance of key drivers of vegetation productivity from 2001 to 2019 based on long-term remote sensing and FLUXNET observation data. The results showed that solar-induced chlorophyll fluorescence (SIF), gross primary productivity (GPP), and net primary productivity (NPP) were increased in 72.01% to 88.04% of the vegetation areas. We observed that the correlation between vegetation productivity and spring phenology, autumn phenology, growing season length (GSL), SM, temperature reached 99% significance level, where early spring phenology, delayed autumn phenology, extended GSL, increased SM, and elevated temperature all enhanced ecosystem productivity, with GSL being the most important factor driving vegetation productivity. In addition, the pixel-wise attribution analysis indicated that GSL, as the dominant driver, accounted for 30.24% of the vegetation productivity, followed by temperature (23.79%), spring phenology (19.56%), autumn phenology (14.09%), and SM (12.31%), all of which were dominated by positive effects (54.19% to 73.14%). The results from this study serve as important references that benefit our understanding of driving mechanisms of temperature-phenology-SM interactions on ecosystem productivity.

## 1. Introduction

<a id="elsevier-st025"></a><a id="elsevier-s0005"></a>

Vegetation photosynthesis regulates 90% of the global gas exchange between the terrestrial biosphere and the atmosphere, where gross primary productivity (GPP) is the largest global carbon flux and a key parameter for quantifying ecosystem carbon sequestration capacity ([Goetz and Prince, 1999](#elsevier-h0085)). The terrestrial ecosystems at middle and high latitudes play an important role in regulating the global carbon cycle and atmospheric CO<sub>2</sub> concentration ([Braswell et al., 1997](#elsevier-h0025), [Piao et al., 2008](#elsevier-h0230), [Jia and Zhou, 2023](#elsevier-h0140)). Therefore, it is important to accurately understand the dominant drivers of vegetation productivity at middle and high latitude ecosystems in the Northern Hemisphere.

Under the context of global climate change, scholars have observed notable changes in meteorological and hydrological (e.g., temperature and soil moisture (SM)) conditions ([IPCC Climate Change, 2013](#elsevier-h0135), [Albergel et al., 2013](#elsevier-h0010), [Deng et al., 2020](#elsevier-h0065)). One of the main controls of phenology is the temperature ([Walther et al., 2002](#elsevier-h0315), [Keenan et al., 2014](#elsevier-h0155), [Fu et al., 2015](#elsevier-h0075)), with warming temperatures advancing spring phenology (hereinafter referred to as SOS), delaying autumn phenology (hereinafter referred to as EOS) ([Menzel et al., 2006](#elsevier-h0205), [Körner and Basler, 2010](#elsevier-h0165)), and extending growing season length (GSL). Studies have shown that the extension of the vegetation GSL leads to an increase in vegetation productivity ([Richardson et al., 2010](#elsevier-h0255), [Dragoni et al., 2011](#elsevier-h0070), [Keenan et al., 2014](#elsevier-h0155), [Gonsamo et al., 2017](#elsevier-h0090)). However, other studies found contradicting evidence ([Piao et al., 2008](#elsevier-h0230), [Barichivich et al., 2013](#elsevier-h0020)). Therefore, it remains unclear what role vegetation phenology changes play in driving vegetation productivity in terrestrial ecosystems.

In addition, there are many factors directly and indirectly affecting vegetation productivity. Increasing CO<sub>2</sub> concentrations drive enhanced vegetation productivity ([Wang et al., 2020](#elsevier-h0320)) and also lead to rising temperatures ([Came et al., 2007](#elsevier-h0030)). With continued warming, radiation limitation will increase and impose a strong upper limit on boreal ecosystem productivity ([Zhang et al., 2020](#elsevier-h0360)). Nutrient availability determines potential vegetation productivity, and actual productivity depends on nutrient recycling ([Vergutz et al., 2012](#elsevier-h0310), [Scalon et al., 2022](#elsevier-h0265)). Moreover, many pieces of evidence suggest that variations in temperatures and SM affect the vegetation productivity ([Green et al., 2019](#elsevier-h0100), [Nemani et al., 2003](#elsevier-h0210), [Huang et al., 2019](#elsevier-h0125), [Liu et al., 2020a](#elsevier-h0190), [Dang et al., 2022](#elsevier-h0050), [dela Torre et al., 2021](#elsevier-h0060)). For future projections, studies have shown an increasing trend in temperatures ([IPCC, 2013](#elsevier-h0135)) while a decreasing trend in SM ([Albergel et al., 2013](#elsevier-h0010), [Deng et al., 2020](#elsevier-h0065)). In terms of temperature, ecosystems in the Northern Hemisphere ecosystems have not yet reached optimal photosynthetic temperatures ([Huang et al., 2019](#elsevier-h0125)), and rising temperatures is expected to continue boosting vegetation productivity. However, increased temperatures can lead to higher vapor pressure deficit (VPD), resulting in vegetation stomatal closure ([Williams et al., 2012](#elsevier-h0330)) and increased vegetation transpiration ([Liu et al., 2020b](#elsevier-h0195)), which in turn limits vegetation productivity ([He et al., 2022](#elsevier-h0120)). The changes in SM can also greatly alter vegetation productivity ([Green et al., 2019](#elsevier-h0100), [Liu et al., 2020a](#elsevier-h0190), [Wu et al., 2021](#elsevier-h0335)). Studies have shown that reduced SM in summer due to early SOS ([Lian et al., 2020](#elsevier-h0185)) is responsible for the restricted vegetation productivity. Given the strong interaction between phenology, temperature, and SM through atmosphere-vegetation-soil interactions ([Seneviratne et al., 2010](#elsevier-h0270), [Dang et al., 2023](#elsevier-h0055)), their impact on ecosystem vegetation productivity cannot be analyzed in an isolated manner. Instead, a joint investigation that considers these factors simultaneously is much needed.

In this study, we investigated trends in vegetation productivity (solar-induced chlorophyll fluorescence (SIF), GPP, and net primary productivity (NPP)) in terrestrial ecosystems and their drivers from 2001 to 2019 in the Northern Hemisphere using remotely sensed data, modeled data, and the FLUXNET dataset. We first analyzed the spatial patterns of temperature, SM, vegetation phenology and vegetation productivity and their effects on each other. Then, we analyzed the relationship and importance of phenology, temperature, and SM with vegetation productivity using remote sensing data and verified the results using FLUXNET observation data. Finally, we quantified the spatial patterns of the dominant drivers of vegetation productivity by SOS, EOS, GSL, land surface temperature (LST), and SM using attribution analysis.

## 2. Materials and method

<a id="elsevier-st030"></a><a id="elsevier-s0010"></a>

### 2.1. Datasets

<a id="elsevier-st035"></a><a id="elsevier-s0015"></a>

#### 2.1.1. Solar-induced chlorophyll fluorescence

<a id="elsevier-st040"></a><a id="elsevier-s0020"></a>

SIF is considered a great proxy for vegetation productivity in ecosystems ([Guanter et al., 2014](#elsevier-h0110), [Sun et al., 2017](#elsevier-h0295), [Chen et al., 2021](#elsevier-h0035)). The global product of SIF (GOSIF) dataset from 2001 to 2019 used in this study was developed using MODIS products and reanalysis data and orbiting carbon ervatory-2(OCO-2) ([https://data.globalecology.unh.edu/data/GOSIF\_v2/](https://data.globalecology.unh.edu/data/GOSIF_v2/)). The GOSIF (hereinafter referred to as SIF) dataset contains three sub-datasets with temporal resolution of 8-day, monthly and yearly, and a spatial resolution of 0.05° ([Li and Xiao, 2019](#elsevier-h0180)). This study used SIF annual temporal resolution data as a proxy for vegetation productivity.

#### 2.1.2. Gross primary productivity and net primary productivity

<a id="elsevier-st045"></a><a id="elsevier-s0025"></a>

GPP and NPP represent vegetation productivity, with larger numbers indicating greater productivity. In this study, GPP (2001 to 2019) were obtained from MODIS products (MOD17A2H Version 6, 8-day, 500 m, [https://search.earthdata.nasa.gov/](https://search.earthdata.nasa.gov/)). The 8-day cumulative composite values were averaged as annual means with spatial resolution resampled to 0.05° for analysis. In addition, the NPP from 2001 to 2019 were obtained from MODIS products (MOD17A3HGF Version 6, annual, 500 m, [https://search.earthdata.nasa.gov/](https://search.earthdata.nasa.gov/)) with a spatial resolution resampling of 0.05° for analysis.

#### 2.1.3. P<em>henology indicators</em>

<a id="elsevier-st050"></a><a id="elsevier-s0030"></a>

The phenology indicators with a spatial resolution of 500 m (2001 to 2019), including SOS, EOS, and GSL, were derived from the MODIS Land Cover Dynamics (MCD12Q2) product ([https://search.earthdata.nasa.gov/](https://search.earthdata.nasa.gov/)) ([Ganguly et al., 2010](#elsevier-h0080)). They were resampled at a spatial resolution of 0.05° for analysis.

#### 2.1.4. Land surface temperature

<a id="elsevier-st055"></a><a id="elsevier-s0035"></a>

LST were derived from the MODIS Land Surface Temperature (MOD11C3) product ([https://search.earthdata.nasa.gov/](https://search.earthdata.nasa.gov/)) from 2001 to 2019, which has a spatial resolution of 0.05°. The correlation coefficient between LST and air temperature (Ts) from FLUXNET dataset is 0.946 (P < 0.01, [Fig. S1](#elsevier-s0120)). It should be noted that LST denotes vegetation canopy temperature and Ts denotes air temperature. Moreover, the LST from the MODIS was reported to correlate closely with the Ts ([Sims et al., 2008](#elsevier-h0280), [Ueyama et al., 2010](#elsevier-h0305)). Therefore, LST is a good substitute for Ts for the analysis.

#### 2.1.5. Soil moisture

<a id="elsevier-st060"></a><a id="elsevier-s0040"></a>

SM from 2001 to 2019 were obtained from the TerraClimate with a spatial resolution of 0.05° ([Abatzoglou et al., 2018](#elsevier-h0005)). The TerraClimate dataset shows a significant improvement in the overall mean absolute error and increased spatial realism relative to the coarser resolution gridded dataset ([Abatzoglou et al., 2018](#elsevier-h0005)).

#### 2.1.6. Vegetation type

<a id="elsevier-st065"></a><a id="elsevier-s0045"></a>

The vegetation cover types were derived from the MODIS Land Cover Type (MCD12C1) product with the International Geosphere-Biosphere Programme (IGBP) classification scheme ([https://search.earthdata.nasa.gov/](https://search.earthdata.nasa.gov/)). MODIS IGBP land cover data is an annual synthetic product with a spatial resolution of 0.05°. The vegetation types include evergreen needleleaf forests (ENF), evergreen broadleaf forests (EBF), deciduous needleleaf forests (DNF), deciduous broadleaf forests (DBF), mixed forests (MF), closed shrublands (CSH), open shrublands (OSH), woody savannas (WSA), savannas (SAV), grasslands (GRA), wetlands (WET), croplands (CRO), urban and built lands (UBL), and cropland/natural vegetation mosaics (CNV).

#### 2.1.7. Land model

<a id="elsevier-st070"></a><a id="elsevier-s0050"></a>

To further identify the controlling factors for the temporal dynamics of vegetation productivity, we used GPP simulated by the land model (CABLE, 2001–2016) under different forcing scenarios ([https://zenodo.org/record/3629955#.YykVl8hlL15](https://zenodo.org/record/3629955%23.YykVl8hlL15)) ([Sitch et al., 2015](#elsevier-h0285)). The CABLE model was run in four scenarios (S0: constant CO<sub>2</sub>, climate change, and land cover change; S1: changing CO<sub>2</sub> concentration only; S2: changing CO<sub>2</sub> concentration and climate factors; S3: changing CO<sub>2</sub> concentration, climate factors, and land cover). These four scenario simulations enable us to quantify the impact of CO<sub>2</sub> fertilization (S1-S0), climate change (S2-S1) and land use cover change (S3-S2).

#### 2.1.8. FLUXNET2015 dataset

<a id="elsevier-st075"></a><a id="elsevier-s0055"></a>

Flux tower observations were obtained from the FLUXNET2015 Dataset provided by the Global Energy Observations ([https://fluxnet.org/data/fluxnet2015-dataset/](https://fluxnet.org/data/fluxnet2015-dataset/)). The FLUXNET dataset provides GPP estimates based on the respiration extrapolation method ([Reichstein et al., 2005](#elsevier-h0250)) and the light use efficiency method ([Lasslop et al., 2010](#elsevier-h0170)), and thus the mean values of GPP from these two methods were used as the phenological parameters. In addition, FLUXNET dataset also provides Ts and soil water content data (SWC). It should be noted that both SWC of FLUXNET and the SM of TerraClimate are indicators of soil moisture content, only differing in the names of the different products. To reflect long-term GPP and phenology dynamics, FLUXNET sites ([Fig. S2](#elsevier-s0120); [Table S1](#elsevier-s0120)) with no less than ten years of data were selected. We used Savitzky-Golay (SG) filtering to smooth the daily GPP curves for all 32 FLUXNET sites and then extracted the waiting parameters using the dynamic threshold method ([Cong et al., 2012](#elsevier-h0045)).

### 2.2. Data analysis

<a id="elsevier-st080"></a><a id="elsevier-s0060"></a>

#### 2.2.1. Optimal fingerprint method

<a id="elsevier-st085"></a><a id="elsevier-s0065"></a>

We performed an attribution analysis ([IPCC, 2021](#elsevier-h0130)) to explore the drivers of vegetation productivity (SOS, EOS, GSL, LST, and SM) in the Northern Hemisphere using the OFP method ([Allen and Tett, 1999](#elsevier-h0015), [Zhu et al., 2016](#elsevier-h0375)). The OFP expresses the observation (*Y*) as a linear combination of scaled (*β<sub>i</sub>*) responses to external driving factors (*x<sub>i</sub>*), and internal variability (*ɛ*):$Y = \sum_{i = 1}^{N}\mathrm{β}_{i}x_{i} + \mathrm{ε}$. The scaling factors (*β<sub>i</sub>*) are estimated on the basis of the total least square method to adjust the amplitude of the responses of vegetation productivity to each driving factor. Where *Y* and *×* are the normalized observed vegetation productivity and drivers, respectively; *β* represents the response coefficient of the external driver; *i* indicates the *i*-th factor (*i* = 1,2, ⋯,N). The coefficient *β* with a value significantly greater than 0 denotes the strong effect of external drivers on the productivity of the observed vegetation.

#### 2.2.2. Redundancy analysis

<a id="elsevier-st090"></a><a id="elsevier-s0070"></a>

We quantitatively assessed the effect of drivers on vegetation productivity via Redundancy analysis (RDA) ([Rao, 1964](#elsevier-h0240)) with the forward selection and determined the contribution of each variable with the corresponding significance using the Monte Carlo substitution test. RDA is principal component analysis of the fitted value matrix of the multivariate multiple linear regression between the response variable matrix and the explanatory variables matrix, and is an extension of multi-response variable (multi-response) regression analysis. The simple and conditioned effects of drivers on vegetation productivity obtained in the RDA allow us to determine the dominant factors with a strong impact on vegetation productivity. The correlation between the explanatory variable (i.e., the drivers) and the response variable (i.e., vegetation productivity) could be approximated by projecting the response variable vertically onto the line covering the arrows of the explanatory variable. [Smilauer and Leps (2014)](#elsevier-h0290) realized the combination of sorting graph technology and multivariate statistical methods. The farther the projection point falls in the direction indicated by the arrow of the explanatory variable, the stronger the correlation; the direction of the arrow represents a positive/negative correlation, with the same direction representing a positive correlation, anisotropic a negative correlation, and at the origin of the coordinates representing no correlation ([Ter Braak and Smilauer, 2002](#elsevier-h0300)).

## 3. Results and discussion

<a id="elsevier-st095"></a><a id="elsevier-s0075"></a>

### 3.1. Trends of LST, SM, phenology, and productivity based on remote sensing data

<a id="elsevier-st100"></a><a id="elsevier-s0080"></a>

The analysis of different remotely sensed and hydrological data points to the spatial patterns of increased LST, decreased SM, lengthened phenology, and increased vegetation productivity at mid to high latitudes (latitude ≥ 25°N) in the Northern Hemisphere ([Fig. 1](#elsevier-f0005) and [Fig. S3](#elsevier-s0120)). The LST increased by 0.041 K/a (P < 0.01) ([Fig. S3](#elsevier-f0015)a) from 2001 to 2019, where MODIS MOD11C3 showed 77.52% ([Fig. 1](#elsevier-f0005)a, i) of the pixels showing LST increase. However, SM decreased on average by −0.097 mm/a ([Fig. S3](#elsevier-f0015)b), where TerraClimate suggested a decrease in partial SM (55.61% of pixels with reduced SM ([Fig. 1](#elsevier-f0005)b, i).

<a id="elsevier-f0005"></a>

![Figure 1](https://ars.els-cdn.com/content/image/1-s2.0-S1470160X23004685-gr1_lrg.jpg)

**Fig. 1**. LST, SM, phenology, and productivity trend patterns in the Northern Hemisphere (latitude ≥ 25°) from 2001 to 2019 based on remote sensing observations. (a) LST of MODIS MOD11C3; (b) SM of Terra Climate; (c) SOS of MODIS MCD12Q2; (d) EOS of MODIS MCD12Q2; (e) GSL (i.e. GSL = EOS- SOS) of MODIS MCD12Q2; (f) SIF; (g) GPP of MODIS MOD17A2H; (h) NPP of MODIS MOD17A3HGF; (i) the ratio of area with positive and negative trends for each indicator. The color of the indicator corresponds to the color of the ribbon bar value.

The SOS was advanced by 0.318 days/a on average (P < 0.01; [Fig. S3](#elsevier-f0015)c) from 2001 to 2019, with 72.11% of the pixels showing a trend of advanced SOS ([Fig. 1](#elsevier-f0005)c, i). However, EOS was delayed by 0.133 days/a on average (P = 0.07; [Fig. S3](#elsevier-f0015)d), with 62.78% of the pixels showing a delayed trend ([Fig. 1](#elsevier-f0005)d, i). Thus, vegetation GSL was extended on average by 0.499 days/a ([Fig. S3](#elsevier-f0015)e), with 72.41% of the pixels showing extended GSL (Fig, 1e, i). Moreover, SOS (R = -0.64, P < 0.05), EOS (R = 0.29), and GSL (R = 0.59, P < 0.05) presented correlation with LST ([Fig. 2](#elsevier-f0010)b), indicating that vegetation phenology changes were influenced by increased temperature ([Walther et al., 2002](#elsevier-h0315), [Keenan et al., 2014](#elsevier-h0155), [Fu et al., 2015](#elsevier-h0075)). The linear properties of the temperature-phenology relationship suggest that phenology has great potential in the future warming response, although the existence of photoperiodic, cold-heat accumulation, and dormancy constraints may limit this response ([Cleland et al., 2007](#elsevier-h0040)).

<a id="elsevier-f0010"></a>

![Figure 2](https://ars.els-cdn.com/content/image/1-s2.0-S1470160X23004685-gr2_lrg.jpg)

**Fig. 2**. Interrelationships among LST, vegetation phenology (SOS, EOS, and GSL), SM and effects on vegetation productivity. (a) Positive and negative impact relationships among LST, SM, SOS, EOS, GSL and vegetation productivity. The prefix “ +” indicates a positive effect, while “-” indicates otherwise. (b) Correlation coefficients of factors with each other. The absolute value of R greater than 0.456 indicates P < 0.05.

The investigated vegetation productivity indicators (SIF, GPP, and NPP) all pointed to an increasing trend of productivity for most of the pixels from 2001 to 2019 ([Fig. S3](#elsevier-f0015)f, g, h). SIF, GPP, and NPP showed increasing trends in 74.15% ([Fig. 1](#elsevier-f0005)f, i), 88.08% ([Fig. 1](#elsevier-f0005)g, i), and 77.09% ([Fig. 1](#elsevier-f0005)h, i) of the pixels, respectively, with a consistent spatial distribution pattern. The observed changes in LST, SM, phenology, and vegetation productivity presented high consistency with those recorded in ground-based flux tower observations (see below), thus enhancing the credibility of the above results from remotely sensed datasets.

From [Fig. 2](#elsevier-f0010), it was clear that the interaction relationship among LST, SM, SOS, EOS, and GSL with each other and the positive and negative effects on vegetation productivity. The study area showed a trend of LST raising over a large area ([Fig. 1](#elsevier-f0005)a), consistent with the [IPCC (2013)](#elsevier-h0135) report. LST elevation advanced SOS ([Fig. 1](#elsevier-f0005)c) and delayed EOS ([Fig. 1](#elsevier-f0005)d), which in turn lengthened GSL ([Fig. 1](#elsevier-f0005)e). This result was consistent with previous findings that temperature changes altered SOS and EOS ([Menzel et al., 2006](#elsevier-h0205), [Körner and Basler, 2010](#elsevier-h0165)). The extension of the vegetation growth season would increase vegetation transpiration (vegetation transpiration accounts for approximately 65% of evapotranspiration ([Good et al., 2015](#elsevier-h0095))) ([Fig. S4](#elsevier-s0120)), leading to a decrease in SM, consistent with previous findings that earlier SOS led to a decrease in SM in summer ([Lian et al., 2020](#elsevier-h0185)). In addition, temperature-evapotranspiration-SM were coupled, with temperature rising to cause an increase in evapotranspiration, which in turn led to a decrease in SM. In turn, a decrease in SM led to a decrease in evapotranspiration, resulting in an elevated temperature ([Seneviratne et al., 2010](#elsevier-h0270)). Changes of vegetation phenology, LST, and SM would affect ecosystem vegetation productivity ([Zhang et al., 2022b](#elsevier-h0370), [Huang et al., 2019](#elsevier-h0125), [Dang et al., 2022](#elsevier-h0050), [Gu et al., 2022](#elsevier-h0105), [Gonsamo et al., 2017](#elsevier-h0090)). [Fig. 2](#elsevier-f0010)a clearly showed the interaction among them and the impact on productivity. Moreover, [Fig. 2](#elsevier-f0010)b quantified the correlation coefficients between factors with each other further demonstrating the positive and negative effects among them. Thus, temperature-vegetation-SM are coupled to each other, and their spatial patterns and importance for the dominant drivers of vegetation productivity changes remain unclear.

### 3.2. Trends of Ts, SWC, phenology, and productivity based on FLUXNET data

<a id="elsevier-st105"></a><a id="elsevier-s0085"></a>

Trends of daily Ts, SWC, and GPP were analyzed at sites ([Fig. S2](#elsevier-s0120) and [Table S1](#elsevier-s0120)) with at least ten years of data from the FLUNEXT dataset from 2001 to 2014 ([Fig. 3](#elsevier-f0015)). Ts (P = 0.8, [Fig. 3](#elsevier-f0015)a) and SM (P = 0.2, [Fig. 3](#elsevier-f0015)b) showed an insignificant increasing trend, while GPP showed a significant increasing trend (P < 0.01, [Fig. 3](#elsevier-f0015)f). Most flux tower sites ([Fig. S2](#elsevier-s0120)) presented increased Ts and while others presented decreased Ts ([Fig. 1](#elsevier-f0005)a). Moreover, SWC failed to show a significant increase ([Fig. S2](#elsevier-s0120)). In addition, trends of SOS, EOS, and GSL were analyzed using the dynamic threshold method ([Cong et al., 2012](#elsevier-h0045), [White et al., 1997](#elsevier-h0325)). Results suggested that SOS was advanced by 0.543 days/a (P = 0.13; [Fig. 3](#elsevier-f0015)c), EOS was delayed by 0.761 days/a (P < 0.01; [Fig. 3](#elsevier-f0015)d), and GSL was extended by 1.304 days/a (P = 0.01; [Fig. 3](#elsevier-f0015)e). The long-term ground flux tower observations verified the results of satellite remote sensing observations.

<a id="elsevier-f0015"></a>

![Figure 3](https://ars.els-cdn.com/content/image/1-s2.0-S1470160X23004685-gr3_lrg.jpg)

**Fig. 3**. Long-term trends of meteorology-hydrology, phenology and productivity observed by flux towers. (a) Ts trends; (b) SWC trends; (c) SOS trends; (d) EOS trends; (e) GSL trends; (f) GPP trends. Gray shaded bands indicate doubled standard deviation. The colors of the dots correspond to the colors of the vegetation types (DBF, ENF, GRA, and MF) in the legend.

### 3.3. Importance of factors that influence vegetation productivity

<a id="elsevier-st110"></a><a id="elsevier-s0090"></a>

We quantified the effects of phenology, LST, and SM on vegetation productivity using remotely sensed observations. From [Fig. 4](#elsevier-f0020), the correlations between SIF and phenology, LST, and SM were significant (P < 0.01), with the strongest positive correlation coefficient between SIF and GSL (R = 0.539, P < 0.01; [Fig. 4](#elsevier-f0020)c). Moreover, we assessed the responding ability of SIF to SOS, EOS, GSL, LST, and SM using the optimal fingerprint (OFP) method. The response coefficients of SOS (*β* = 0.123, P < 0.01), GSL (*β* = 0.444, P < 0.01), LST (*β* = 0.190, P < 0.01) and SM (*β* = 0.295, P < 0.01) were significantly greater than 0 ([Fig. 4](#elsevier-f0020)f and [Table S2](#elsevier-s0120)), meaning they were suitable for attribution analysis. The GSL scale coefficient was the maximum, indicating the largest contribution to SIF, followed by SM and LST ([Fig. 4](#elsevier-f0020)f). The EOS scale coefficient (a = -0.103) was&lt;0 ([Fig. 3](#elsevier-f0015)f and [Table S2](#elsevier-s0120)), indicating that the effect on SIF changes remained confounded with internal variability and could not be clearly detected. We also quantified the effects of SOS, EOS, GSL, LST, and SM on NPP and attribution analysis, and the results showed consistency with SIF ([Fig. S5](#elsevier-s0120) and [Table S2](#elsevier-s0120)), with the highest correlation coefficient between NPP and GSL (R = 0.612, P < 0.01; [Fig. S5](#elsevier-f0025)c) and the maximum scale coefficient of OFP attribution analysis (*β* = 0.489, P < 0.01; ([Table S2](#elsevier-s0120)). In summary, the analysis showed that earlier SOS, delayed EOS, and longer GSL could increase vegetation productivity, which was consistent with the study by [Keenan et al. (2014)](#elsevier-h0155). GSL was identified as the most important driver of vegetation productivity changes, followed by SM and LST.

<a id="elsevier-f0020"></a>

![Figure 4](https://ars.els-cdn.com/content/image/1-s2.0-S1470160X23004685-gr4_lrg.jpg)

**Fig. 4**. The relationships among phenology, LST, SM and vegetation productivity from remote sensing data. (a) correlation coefficient between SOS and SIF; (b) correlation coefficient between EOS and SIF; (c) correlation coefficient between GSL and SIF; (d) correlation coefficient between LST and SIF; (e) correlation coefficient between SM and SIF; (f) importance of SOS, EOS, GSL, LST, and SM on SIF assessed using the OFP method. LST, SM, and SIF are the annual means. The vegetation types include ENF, EBF, DNF, DBF, MF, CSH, OSH, WSA, SAV, GRA, WET, CRO, UBL, and CNV.

<a id="elsevier-f0025"></a>

![Figure 5](https://ars.els-cdn.com/content/image/1-s2.0-S1470160X23004685-gr5_lrg.jpg)

**Fig. 5**. The relationships among phenology, Ts, SM, and vegetation productivity from flux towers data. (a) correlation coefficient between SOS and GPP; (b) correlation coefficient between EOS and GPP; (c) correlation coefficient between GSL and GPP; (d) correlation coefficient between Ts and GPP; (e) correlation coefficient between SWC and GPP; (f) importance of SOS, EOS, GSL, Ts, and SWC on GPP assessed using OFP method. Ts, SWC, and GPP are the annual means. The vegetation types include ENF, DBF, MF, and GRA.

In addition, we used RDA to rank the significance of the effects of SOS, EOS, GSL, LST, and SM on vegetation productivity (SIF and NPP) ([Table S4](#elsevier-s0120) and [Fig. S6](#elsevier-s0120)). The results showed that SIF and NPP responded consistently to each factor with a total explanation of 39.17% and 43.17%, respectively. GSL, SOS, LST and SM were significant at the 0.01 level, indicating their strongest effect on vegetation productivity (SIF and NPP) variation, with GSL having an explainable degree of up to 29.1% and 37.67%, respectively, followed by SM (6.73% and 4.73%) and LST (2.73% and 0.97%). SOS and EOS explained no more than 0.5%. Thus, we could conclude that GSL was the most important factor contributing to vegetation productivity changes, followed by SM and LST. The results from the OFP method and RDA were highly consistent.

We also quantified the effects of phenology, Ts, and SWC on vegetation productivity from long-term FLUXNET data. As shown in [Fig. 5](#elsevier-f0025), the correlation between GPP and SOS was negative (R = -0.509, P < 0.01). However, the correlation between GPP and EOS (R = 0.335, P < 0.01), GSL (R = 0.502, P < 0.01), Ts (R = 0.543, P < 0.01), SWC (R = 0.486, P < 0.01) were positive. Thus, advanced SOS and extended EOS and GSL corresponded to increased vegetation productivity. In addition, increased Ts and SWC are also responsible for enhanced vegetation productivity. The attribution analysis using OFP showed that GSL (*β* = 0.564, P < 0.01) extension was the most important factor for the increase in vegetation GPP ([Fig. 5](#elsevier-f0025)f and [Table S3](#elsevier-s0120)), followed by Ts (*β* = 0.453, P < 0.01) and SWC (*β* = 0.288, P < 0.01). However, the EOS scale coefficient (*β* = -0.247) was&lt;0 ([Fig. 5](#elsevier-f0025)f and [Table S3](#elsevier-s0120)), indicating that the effect on GPP changes remained confounded with internal variability and could not be clearly detected. The analytical results based on flux tower data indicated that GSL was the most important driver of vegetation productivity changes, followed by SWC and Ts.

We further used RDA to rank the importance of the effects of SOS, EOS, GSL, Ts, and SWC on vegetation productivity (GPP) ([Table S4](#elsevier-s0120) and [Fig. S7](#elsevier-s0120)). SWC explained the most of GPP (26%, P < 0.01), followed by Ts (18.5%, P < 0.01) and SOS (9.9%, P < 0.01). The RDA based on flux tower data revealed that SWC and Ts were the drivers of main vegetation productivity. The above findings from flux tower sites differ from the ones from remotely sensed observations. It might be mainly caused by the location of ground stations. For example, Piao et al. (2018) revealed that delayed EOS is responsible for the increase in vegetation carbon emissions, while [Zhang et al. (2020)](#elsevier-h0360) observed that it was mainly caused by the location of ground stations.

### 3.4. Spatial patterns of the dominant drivers of vegetation productivity

<a id="elsevier-st115"></a><a id="elsevier-s0095"></a>

It is crucial to identify the dominant factors that cause changes in vegetation productivity. We used the OFP method to further study the dominant drivers of vegetation productivity changes at the pixel scale for SOS, EOS, GSL, LST, and SM. Our results showed that the percentage of positively influenced pixels (56.97% (SIF) and 58.70% (NPP)) of these factors on the dominant drivers of vegetation productivity at mid to high latitudes in the Northern Hemisphere were greater than the negative effects (43.03% (SIF) and 41.30% (NPP)) ([Fig. 6](#elsevier-f0030)). Meanwhile, the percentage of positive effects pixels of SOS, EOS, GSL, and LST on vegetation productivity were all greater than the negative effects ([Fig. S8](#elsevier-s0120) and [Fig. S9](#elsevier-s0120)), except for SM, whose percentage of positive effects pixels on vegetation productivity (45.3% (SIF) and 42.2% (NPP)) were slightly weaker than the negative effects (54.7% (SIF) and 57.8% (NPP)) ([Fig. S8](#elsevier-s0120) and [Fig. S9](#elsevier-s0120)). 55% of pixels exhibited reduced SM, and reduced SM can limit vegetation productivity ([Liu et al., 2020a](#elsevier-h0190), [Reich et al., 2018](#elsevier-h0245)). The above findings were consistent with the area and spatial distribution where SM played a negative role ([Fig. 1](#elsevier-f0005)b, [Fig. S8](#elsevier-s0120)f, and [Fig. S9](#elsevier-s0120)f). Thus, the interaction of several factors pointed to an overall increasing trend of vegetation productivity ([Fig. 1](#elsevier-f0005)).

<a id="elsevier-f0030"></a>

![Figure 6](https://ars.els-cdn.com/content/image/1-s2.0-S1470160X23004685-gr6_lrg.jpg)

**Fig. 6**. Spatial pattern of the dominant drivers of vegetation productivity changes. (a) The main driver of SIF, defined as the driver that contributes most to the change of SIF in each vegetation pixel; (b) the main driver of NPP, defined as the driver that contributes most to the change of NPP in each vegetation pixel; (c) the ratio of the area of vegetation photosynthesis change that is mainly driven by each factor. The drivers include phenology (SOS, EOS, and GSL), LST, SM. Vegetation photosynthesis is represented by SIF and NPP. The prefix “+” indicates a positive effect on vegetation photosynthesis, while “-” indicates otherwise.

The analysis at middle and high latitudes showed that phenological change is a dominant driver of increased vegetation productivity, showing a spatially homogeneous effect ([Fig. 6](#elsevier-f0030), [Fig. S8](#elsevier-s0120), and [Fig. S9](#elsevier-s0120)). From 2001 to 2019, phenology changes dominated 65.78% (SIF) and 62.02% (NPP) of pixels of the changes in vegetation productivity at mid to high latitudes in the Northern Hemisphere, respectively, where the percentage of positive effects pixels on vegetation productivity as the dominant driver reached 41.20% (SIF) and 40.42% (NPP), respectively. Moreover, the proportions of positive effects pixels (51.4%-62.4%) of SOS, EOS, and GSL on vegetation productivity were greater than proportions of negative effects pixels (37.6%-48.6%) ([Fig. S8](#elsevier-s0120) and [Fig. S9](#elsevier-s0120)), consistent with the results of existing studies ([Keenan et al., 2014](#elsevier-h0155), [Gonsamo et al., 2017](#elsevier-h0090)). GSL was found to be the most important factor for changes in vegetation productivity ([Fig. 6](#elsevier-f0030)), consistent with the results above ([Fig. 4](#elsevier-f0020)f and [Fig. 5](#elsevier-f0025)f).

LST was the dominant driver of vegetation productivity accounting for 22.56% (SIF) and 25.02% (NPP) of the vegetated areas, with a mainly proportions of positive effect pixels (75.06% (SIF) and 79.79% (NPP)) ([Fig. 6](#elsevier-f0030)). The positive effects of LST were mainly distributed in the high-latitude regions, while the negative effects were mainly distributed in the low-latitude regions ([Fig. S8](#elsevier-s0120)d and [Fig. S9](#elsevier-s0120)d). The proportions of positive effect pixels of LST (68.4% (SIF) and 69.7% (NPP)) on vegetation productivity at middle and high latitudes in the Northern Hemisphere was the largest area of each indicator ([Fig. S8](#elsevier-s0120) and [Fig. S9](#elsevier-s0120)). However, GSL was the dominant driver of vegetation productivity for the largest area ([Fig. 6](#elsevier-f0030)). As rising temperatures at high latitudes could extend the length of the vegetation growing season and enhance productivity ([Xu et al., 2013](#elsevier-h0345)) and higher latitude ecosystem temperatures below the optimum temperature ([Huang et al., 2019](#elsevier-h0125)), positive temperature effects were mainly distributed in high latitude regions.

[Dang et al. (2022)](#elsevier-h0050) revealed that temperatures played a greater role in vegetation productivity than SM at mid to high latitudes in the northern hemisphere. Our results showed that SM was the dominant driver of vegetation productivity for only 11.66% (SIF) and 12.96% (NPP) of the vegetated area, smaller than the area where the temperature was the dominant driver ([Fig. 6](#elsevier-f0030)). Moreover, the percentage of area positively affected by SM on SIF and NPP was 45.3% and 42.2%, respectively, smaller than the negative effect (54.7% and 57.8%) ([Fig. S8](#elsevier-s0120) and [Fig. S9](#elsevier-s0120)), which was consistent with the area of SM reduction trend (55.61%) ([Fig. 1](#elsevier-f0005)b and i). Studies have shown that reduced SM decreases productivity in vegetation ([Liu et al., 2020a](#elsevier-h0190), [Reich et al., 2018](#elsevier-h0245), [Ngolo and Watanabe, 2022](#elsevier-h0220)), explaining our observations that negative effects are dominant for SM on SIF and NPP.

[Keenan and Riley (2018)](#elsevier-h0150) revealed a positive effect of growing season temperature on productivity in high-latitude ecosystems. The results from this study demonstrated that temperature did have a positive effect on vegetation productivity in high-latitude vegetation in the Northern Hemisphere ([Fig. 6](#elsevier-f0030), [Fig. S8](#elsevier-s0120), and [Fig. S9](#elsevier-s0120)). However, the attribution analysis showed that vegetation phenology changes were the dominant factor associated with changes in ecosystem productivity, possibly related to the reduced temperature dependence of productivity in Northern Hemisphere ecosystems ([Piao et al., 2017](#elsevier-h0235)).

In addition, CO<sub>2</sub> concentration ([Keenan et al., 2021](#elsevier-h0145), [Zhang et al., 2022a](#elsevier-h0365)), climate change ([Xu et al., 2019](#elsevier-h0340)) land use cover change ([Yue et al., 2020](#elsevier-h0350)) all affected vegetation productivity. We then used the CABLE model to capture the spatial pattern of increased GPP ([Fig. 7](#elsevier-f0035)). We employed different scenarios of CABLE model and means (i.e., multi-scenarios ensemble GPP of means, MSEM) to determine factors for the trend of increasing GPP. The trend of GPP derived from MSEM (Slope = 0.00036, R = 0.951, P < 0.01) was consistent with the trend obtained from satellite products and flux towers ([Fig. 1](#elsevier-f0005), [Fig. 3](#elsevier-f0015), and [Fig. 7](#elsevier-f0035)). Moreover, 84.26% of pixels of the MSEM-derived GPP showed an increasing trend ([Fig. 7](#elsevier-f0035)c), which was generally consistent with those of the remote sensing products vegetation productivity (SIF, GPP, and NPP), with a consistent spatial pattern of increase ([Fig. 1](#elsevier-f0005)f, g, h). The CABLE model successfully revealed that different scenarios captured the mechanisms of increased vegetation productivity over the last 20 years.

<a id="elsevier-f0035"></a>

![Figure 7](https://ars.els-cdn.com/content/image/1-s2.0-S1470160X23004685-gr7_lrg.jpg)

**Fig. 7**. Spatial patterns of GPP and contributing factors estimated with land model. The black and red line in (a) indicates the dynamic of the multi-scenarios ensemble mean (MSEM) and linear fit line, respectively. (b) Simulated contributions to GPP driven by rising CO<sub>2</sub>, climate change (CLI), and land use cover change (LUCC) individually and in combination. (c) Spatial pattern of GPP trend estimated with MSEM. (d) Spatial pattern of GPP changes as impacted by CO<sub>2</sub>. (e) Spatial pattern of GPP changes as impacted by CLI. (f) Spatial pattern of GPP changes as impacted by LUCC. (For interpretation of the references to color in this figure legend, the reader is referred to the web version of this article.)

The model experiments by changing forcing scenarios demonstrated that CO<sub>2</sub> fertilization was the main contributor to the increase in GPP, while climate change and land use cover change had little contribution ([Fig. 7](#elsevier-f0035)b). In conclusion, compared to the S0 scenario GPP values, CO<sub>2</sub> fertilization increased GPP by 32.33%, followed by climate change (5.29%) and land use cover change (2.41%). Also, spatially relative to the S0 scenario GPP values, CO<sub>2</sub> fertilization played a positive role in vegetation productivity for 99.82% of pixels ([Fig. 7](#elsevier-f0035)d), followed by climate change (87.13%) and land use cover change (56.01%) ([Fig. 7](#elsevier-f0035)e, f).

In addition, atmospheric nitrogen deposition can increase the sensitivity of vegetation productivity to climate change by reducing the stability of dominant species ([Liu et al., 2019](#elsevier-h0200)), which in turn affects vegetation productivity. Moreover, with continued warming, radiative limitation will increase, leading to a widespread radiative limitation in ecosystem productivity that can affect vegetation productivity ([Zhang et al., 2020](#elsevier-h0360)). And other factors not considered at the regional scale affect vegetation productivity, such as disturbances in tillage practices, irrigation, pests and diseases, forest management, fire, urbanization ([Zhuang et al., 2022a](#elsevier-h0380), [Shao et al., 2021](#elsevier-h0275)), and salinization ([Zhuang et al., 2022b](#elsevier-h0385)), might be the reason for the mismatch between observed and attributed analyses of vegetation productivity changes.

Finally, we should also consider the sensitivity, uncertainty and causality of drivers on vegetation productivity, while considering the nonlinear and spatial–temporal variation relationships between vegetation productivity and drivers. First of all, we should carry out sensitivity and uncertainty analysis of multiple drivers to identify the key determinants affecting vegetation productivity changes to address the model/analysis uncertainty-sensitivity-correlation coupling problem ([Pianosi et al., 2016](#elsevier-h0225)). The variance method is available to investigate the variability generated by the variability of drivers on vegetation productivity to identify the major vegetation productivity drivers. Then, non-linearity between determinants and vegetation productivity is considered ([Koch et al., 2009](#elsevier-h0160), [Newbold et al., 2020](#elsevier-h0215)). At present, convergent cross mapping, optimal information flow (OIF) ([Li and Convertino, 2021](#elsevier-h0175)), PCMCI ([Runge et al., 2019](#elsevier-h0260)), empirical dynamical modeling, and other machine learning models are able to account for the nonlinearities between vegetation productivity and driver interactions. Moreover, they may also have time lag problems ([Guo et al., 2020](#elsevier-h0115)). Therefore, it is important to predict ecosystem vegetation productivity with nonlinear models that consider time lags, based on the integration of determinants identified by sensitivity analysis. Finally, both vegetation productivity and drivers vary in spatial and temporal terms ([Zeng et al., 2022](#elsevier-h0355)). Therefore, vegetation productivity can be analyzed as a function of the variables of the drivers, considering the joint probability distribution function or mean and variance, and the study refers to the variability of the drivers as a function of the vegetation productivity gradient. It is important to quantify the stability of ecological patterns of vegetation productivity gradients. This is because this enables the definition of potential steady states, where vegetation productivity does not change, critical points, and other potential unobserved states that need to be utilized to determine vegetation productivity. Therefore, we will further study these deficiencies in our future work.

## 4. Conclusions

<a id="elsevier-st120"></a><a id="elsevier-s0100"></a>

Under the context of global climate change, it is essential to understand the mechanisms of vegetation productivity changes so that a better understanding of the impact of climate change on productivity in terrestrial ecosystems can be achieved. In this study, we quantitatively assessed the importance of phenology and environmental factors on vegetation productivity. Cross-validated results obtained from remotely sensed observations and flux towers data indicated that phenology was the dominant driver, despite the differences in the importance of temperature and SM between remotely sensed and flux tower observations. Vegetation productivity models considering vegetation phenology might further improve the assessment accuracy.

## CRediT authorship contribution statement

<a id="elsevier-st130"></a><a id="elsevier-s0110"></a>

**Chaoya Dang:** Conceptualization, Methodology, Writing – review & editing, Writing – original draft. **Zhenfeng Shao:** Conceptualization, Funding acquisition, Supervision, Project administration, Resources. **Xiao Huang:** Validation. **Qingwei Zhuang:** Validation, Data curation. **Gui Cheng:** Validation, Data curation. **Jiaxin Qian:** Validation, Data curation.

## Declaration of Competing Interest

<a id="elsevier-st135"></a><a id="elsevier-coi005"></a>

The authors declare that they have no known competing financial interests or personal relationships that could have appeared to influence the work reported in this paper.

## Acknowledgements

<a id="elsevier-st140"></a><a id="elsevier-ak005"></a>

This work was supported in part by the National Natural Science Foundation of China under Grants 42090012; in part by the Guangxi science and technology program under Grants 2021AB30019; 03 special research and 5G project of Jiangxi Province in China under Grants 20212ABC03A09; Zhuhai industry university research cooperation project of China under Grants ZH22017001210098PWC; Sichuan Science and Technology Program under Grants 2022YFN0031, 2023YFS0381, and 2023YFN0022; Hubei key R & D plan under Grants 2022BAA048; Shanxi Province Science and Technology Major Special Project under Grants 202201150401020, and Guangxi Key Laboratory of Spatial Information and Mapping Fund Project under Grants 21-238-21-01.

## Appendix A. Supplementary data

<a id="elsevier-st150"></a><a id="elsevier-s0120"></a>

The following are the Supplementary data to this article:

[Acrobat PDF file (2MB)](https://ars.els-cdn.com/content/image/1-s2.0-S1470160X23004685-mmc1.pdf)

Supplementary data 1.

## Data availability

<a id="elsevier-st020"></a><a id="elsevier-da005"></a>

GOSIF data are available at [http://data.globalecology.unh.edu/data/GOSIF\_v2/](http://data.globalecology.unh.edu/data/GOSIF_v2/); MODIS data are available at [https://search.earthdata.nasa.gov/](https://search.earthdata.nasa.gov/); FLUXNET2015 Dataset are available at [https://fluxnet.org/data/fluxnet2015-dataset/](https://fluxnet.org/data/fluxnet2015-dataset/); TerraClimate data are available at [https://climatedataguide.ucar.edu/](https://climatedataguide.ucar.edu/).

## References (77 total, showing 77)

- <a id="elsevier-h0005"></a>J.T. Abatzoglou, S.Z. Dobrowski, S.A. Parks, K.C. Hegewisch TerraClimate, a high-resolution global dataset of monthly climate and climatic water balance from 1958–2015 Sci. Data, 5 (2018), Article 170191 \[Abatzoglou et al., 2018\]

- <a id="elsevier-h0010"></a>C. Albergel, W. Dorigo, R.H. Reichle, G. Balsamo, P. de Rosnay, J. Muñoz-Sabater, L. Isaksen, R. de Jeu, W. Wagner Skill and global trend analysis of soil moisture from reanalyses and microwave remote sensing J. Hydrometeorol., 14 (4) (2013), pp. 1259-1277 \[Albergel et al., 2013\]

- <a id="elsevier-h0015"></a>M.R. Allen, S.F.B. Tett Checking for model consistency in optimal fingerprinting Clim. Dyn., 15 (6) (1999), pp. 419-434 \[Allen and Tett, 1999\]

- <a id="elsevier-h0020"></a>J. Barichivich, K.R. Briffa, R.B. Myneni, T.J. Osborn, T.M. Melvin, P. Ciais, S. Piao, C. Tucker Large-scale variations in the vegetation growing season and annual cycle of atmospheric CO<sub>2</sub> at high northern latitudes from 1950 to 2011 Glob. Chang Biol., 19 (10) (2013), pp. 3167-3183 \[Barichivich et al., 2013\] [DOI](https://doi.org/10.1111/gcb.12283)

- <a id="elsevier-h0025"></a>B.H. Braswell, D.S. Schimel, E. Linder, B. Moore Iii The response of global terrestrial ecosystems to interannual temperature variability Science, 278 (5339) (1997), pp. 870-873 \[Braswell et al., 1997\]

- <a id="elsevier-h0030"></a>R.E. Came, J.M. Eiler, J. Veizer, K. Azmy, U. Brand, C.R. Weidman Coupling of surface temperatures and atmospheric CO<sub>2</sub> concentrations during the Palaeozoic era Nature, 449 (7159) (2007), pp. 198-201 \[Came et al., 2007\] [DOI](https://doi.org/10.1038/nature06085)

- <a id="elsevier-h0035"></a>A. Chen, J. Mao, D. Ricciuto, J. Xiao, C. Frankenberg, X. Li, P.E. Thornton, L. Gu, A.K. Knapp Moisture availability mediates the relationship between terrestrial gross primary production and solar-induced chlorophyll fluorescence: Insights from global-scale variations Glob. Chang Biol., 27 (6) (2021), pp. 1144-1156 \[Chen et al., 2021\] [DOI](https://doi.org/10.1111/gcb.15373)

- <a id="elsevier-h0040"></a>E.E. Cleland, I. Chuine, A. Menzel, H.A. Mooney, M.D. Schwartz Shifting plant phenology in response to global change Trends Ecol. Evol., 22 (7) (2007), pp. 357-365 \[Cleland et al., 2007\]

- <a id="elsevier-h0045"></a>N. Cong, S. Piao, A. Chen, X. Wang, X. Lin, S. Chen, S. Han, G. Zhou, X. Zhang Spring vegetation green-up date in China inferred from SPOT NDVI data: A multiple model analysis Agric. For. Meteorol., 165 (2012), pp. 104-113 \[Cong et al., 2012\]

- <a id="elsevier-h0050"></a>C. Dang, Z. Shao, X. Huang, J. Qian, G. Cheng, Q. Ding, Y. Fan Assessment of the importance of increasing temperature and decreasing soil moisture on global ecosystem productivity using solar-induced chlorophyll fluorescence Glob. Chang Biol., 28 (2022), pp. 2066-2080 \[Dang et al., 2022\] [DOI](https://doi.org/10.1111/gcb.16043)

- <a id="elsevier-h0055"></a>C. Dang, Z. Shao, X. Huang, Q. Zhuang, G. Cheng, J. Qian Vegetation greenness and photosynthetic phenology in response to climatic determinants Front. For. Glob. Change, 6 (2023), p. 75 \[Dang et al., 2023\] [DOI](https://doi.org/10.1117/12.2669053)

- <a id="elsevier-h0060"></a>D.M.G. dela Torre, J. Gao, C. Macinnis-Ng Remote sensing-based estimation of rice yields using various models: A critical review Geo. Spat. Inf. Sci., 24 (4) (2021), pp. 580-603 \[dela Torre et al., 2021\] [DOI](https://doi.org/10.1080/10095020.2021.1936656)

- <a id="elsevier-h0065"></a>Y. Deng, S. Wang, X. Bai, G. Luo, L. Wu, Y. Cao, H. Li, C. Li, Y. Yang, Z. Hu, S. Tian Variation trend of global soil moisture and its cause analysis Ecol. Indic., 110 (2020), Article 105939 \[Deng et al., 2020\]

- <a id="elsevier-h0070"></a>D. Dragoni, H.P. Schmid, C.A. Wayson, H. Potter, C. Grimmond, J.C. Randolph Evidence of increased net ecosystem productivity associated with a longer vegetated season in a deciduous forest in south-central indiana, usa Glob. Chang Biol., 17 (2) (2011), pp. 886-897 \[Dragoni et al., 2011\] [DOI](https://doi.org/10.1111/j.1365-2486.2010.02281.x)

- <a id="elsevier-h0075"></a>Y.H. Fu, H. Zhao, S. Piao, M. Peaucelle, S. Peng, G. Zhou, P. Ciais, M. Huang, A. Menzel, J. Peñuelas, Y. Song, Y. Vitasse, Z. Zeng, I.A. Janssens Declining global warming effects on the phenology of spring leaf unfolding Nature, 526 (7571) (2015), pp. 104-107 \[Fu et al., 2015\] [DOI](https://doi.org/10.1038/nature15402)

- <a id="elsevier-h0080"></a>S. Ganguly, M.A. Friedl, B. Tan, X. Zhang, M. Verma Land surface phenology from MODIS: Characterization of the Collection 5 global land cover dynamics product Remote Sens. Environ., 114 (8) (2010), pp. 1805-1816 \[Ganguly et al., 2010\]

- <a id="elsevier-h0085"></a>S.J. Goetz, S.D. Prince Modelling terrestrial carbon exchange and storage: evidence and implications of functional convergence in light-use efficiency Adv. Ecol. Res., 28 (1999), pp. 57-92 \[Goetz and Prince, 1999\]

- <a id="elsevier-h0090"></a>A. Gonsamo, J.M. Chen, Y.W. Ooi Peak season plant activity shift towards spring is reflected by increasing carbon uptake by extratropical ecosystems Glob. Chang Biol., 24 (5) (2017), pp. 2117-2128 \[Gonsamo et al., 2017\]

- <a id="elsevier-h0095"></a>S.P. Good, D. Noone, G. Bowen Hydrologic connectivity constrains partitioning of global terrestrial water fluxes Science, 349 (6244) (2015), pp. 175-177 \[Good et al., 2015\] [DOI](https://doi.org/10.1126/science.aaa5931)

- <a id="elsevier-h0100"></a>J.K. Green, S.I. Seneviratne, A.M. Berg, K.L. Findell, S. Hagemann, D.M. Lawrence, P. Gentine Large influence of soil moisture on long-term terrestrial carbon uptake Nature, 565 (7740) (2019), pp. 476-479 \[Green et al., 2019\] [DOI](https://doi.org/10.1038/s41586-018-0848-x)

- <a id="elsevier-h0105"></a>H. Gu, Y. Qiao, Z. Xi, S. Rossi, N.G. Smith, J. Liu, L. Chen Warming-induced increase in carbon uptake is linked to earlier spring phenology in temperate and boreal forests Nat. Commun., 13 (1) (2022), p. 3698 \[Gu et al., 2022\]

- <a id="elsevier-h0110"></a>Guanter, L., Zhang, Y., Jung, M., Joiner, J., Voigt, M., Berry, J.A., Frankenberg, C., Huete, A.R., Zarco-Tejada, P., Lee, J.E., Moran, M.S., Ponce-Campos, G., Beer, C., Camps-Valls, G., Buchmann, N., Gianelle, D., Klumpp, K., Cescatti, A., Baker, J.M., Griffis, T.J., 2014. Global and time-resolved monitoring of crop photosynthesis with chlorophyll fluorescence. Proc. Natl. Acad. Sci. U.S.A. 111(14), E1327-E1333. \[Guanter et al., 2014\]

- <a id="elsevier-h0115"></a>L. Guo, J. Gao, S. Ma, Q. Chang, L. Zhang, S. Wang, Y. Zou, S. Wu, X. Xiao Impact of spring phenology variation on GPP and its lag feedback for winter wheat over the North China Plain Sci. Total Environ. (2020), Article 138342 \[Guo et al., 2020\]

- <a id="elsevier-h0120"></a>B. He, C. Chen, S. Lin, W. Yuan, H.W. Chen, D. Chen, Y. Zhang, L. Guo, X. Zhao, X. Liu, S. Piao, Z. Zhong, R. Wang, R. Tang Worldwide impacts of atmospheric vapor pressure deficit on the interannual variability of terrestrial carbon sinks Natl. Sci. Rev., 9 (4) (2022) nwab150 \[He et al., 2022\]

- <a id="elsevier-h0125"></a>M. Huang, S. Piao, P. Ciais, J. Peñuelas, X. Wang, T.F. Keenan, S. Peng, J.A. Berry, K. Wang, J.F. Mao, R. Alkama, A. Cescatti, M. Cuntz, D.D. Hannes, M. Gao, Y. He, Y. Liu, Y. Luo, R.B. Myneni, I.A. Janssens Air temperature optima of vegetation productivity across global biomes Nat. Ecol. Evol., 3 (5) (2019), pp. 772-779 \[Huang et al., 2019\] [DOI](https://doi.org/10.1038/s41559-019-0838-x)

- <a id="elsevier-h0130"></a>Ipcc Summary for Policymakers Climate Change 2021: The Physical Science Basis. Contribution of Working Group I to the Sixth Assessment Report of the Intergovernmental Panel on Climate Change, Cambridge University Press (2021) In Press \[Ipcc, 2021\]

- <a id="elsevier-h0135"></a>IPCC Climate Change 2013: The Physical Science Basis. Contribution of working Group I to the Fifth Assessment Report of the Intergovernmental Panel on Climate Change (eds Stocker, T.F. et al.) (Cambridge Univ. Press, 2013). \[IPCC Climate Change, 2013\]

- <a id="elsevier-h0140"></a>B. Jia, G. Zhou Estimation of global karst carbon sink from 1950s to 2050s using response surface methodology Geo. Spat. Inf. Sci. (2023), pp. 1-18 \[Jia and Zhou, 2023\]

- <a id="elsevier-h0145"></a>T.F. Keenan, X. Luo, M.G. Kauwe, B.E. Medlyn, I.C. Prentice, B.D. Stocker, N. Smith, C. Terrer, H. Wang, Y. Zhang, S. Zhou A constraint on historic growth in global photosynthesis due to increasing CO<sub>2</sub> Nature, 600 (2021), pp. 253-258 \[Keenan et al., 2021\] [DOI](https://doi.org/10.1038/s41586-021-04096-9)

- <a id="elsevier-h0150"></a>T.F. Keenan, W.J. Riley Greening of the land surface in the world’s cold regions consistent with recent warming Nat. Clim. Change, 8 (9) (2018), pp. 825-828 \[Keenan and Riley, 2018\] [DOI](https://doi.org/10.1038/s41558-018-0258-y)

- <a id="elsevier-h0155"></a>T.F. Keenan, J. Gray, M.A. Friedl, M. Toomey, G. Bohrer, D.Y. Hollinger, J.W. Munger, J. O’Keefe, H.P. Schmid, I.S. Wing, B. Yang, A.D. Richardson Net carbon uptake has increased through warming-induced changes in temperate forest phenology Nat. Clim. Change, 4 (7) (2014), pp. 598-604 \[Keenan et al., 2014\] [DOI](https://doi.org/10.1038/nclimate2253)

- <a id="elsevier-h0160"></a>E.W. Koch, E.B. Barbier, B.R. Silliman, D.J. Reed, G.M. Perillo, S.D. Hacker, E.F. Granek, J.H. Primavera, N. Muthiga, S. Polaske, B.S. Halpern, C.J. Kennedy, C.V. Kappel, E. Wolanski Non-linearity in ecosystem services: temporal and spatial variability in coastal protection Front. Ecol. Environ., 7 (1) (2009), pp. 29-37 \[Koch et al., 2009\] [DOI](https://doi.org/10.1890/080126)

- <a id="elsevier-h0165"></a>C. Körner, D. Basler Phenology under global warming Science, 327 (5972) (2010), pp. 1461-1462 \[Körner and Basler, 2010\] [DOI](https://doi.org/10.1126/science.1186473)

- <a id="elsevier-h0170"></a>G. Lasslop, M. Reichstein, D. Papale, A.D. Richardson, A. Arneth, A. Barr, P. Stoy, G. Wohlfahrt Separation of net ecosystem exchange into assimilation and respiration using a light response curve approach: critical issues and global evaluation Glob. Chang Biol., 16 (1) (2010), pp. 187-208 \[Lasslop et al., 2010\] [DOI](https://doi.org/10.1111/j.1365-2486.2009.02041.x)

- <a id="elsevier-h0175"></a>J. Li, M. Convertino Inferring ecosystem networks as information flows Sci. Rep., 11 (1) (2021), p. 7094 \[Li and Convertino, 2021\]

- <a id="elsevier-h0180"></a>X. Li, J. Xiao A Global, 0.05-Degree Product of Solar-Induced Chlorophyll Fluorescence Derived from OCO-2, MODIS, and Reanalysis Data Remote Sens., 11 (5) (2019), p. 517 \[Li and Xiao, 2019\]

- <a id="elsevier-h0185"></a>X. Lian, S. Piao, L.Z.X. Li, Y. Li, C. Huntingford, P. Ciais, A. Cescatti, I.A. Janssens, J. Peñuelas, W. Buermann, A. Chen, X. Li, R.B. Myneni, X. Wang, Y. Wang, Y. Yang, Z. Zeng, Y. Zhang, T.R. McVicar Summer soil drying exacerbated by earlier spring greening of northern vegetation Sci. Adv., 6 (1) (2020), p. eaax0255 \[Lian et al., 2020\]

- <a id="elsevier-h0190"></a>L. Liu, L. Gudmundsson, M. Hauser, D. Qin, S. Li, S.I. Seneviratne Soil moisture dominates dryness stress on ecosystem production globally Nat. Commun., 11 (1) (2020), p. 4892 \[Liu et al., 2020a\]

- <a id="elsevier-h0195"></a>Y. Liu, M. Kumar, G.G. Katul, X. Feng, A.G. Konings Plant hydraulics accentuates the effect of atmospheric moisture stress on transpiration Nat. Clim. Change, 10 (7) (2020), pp. 691-695 \[Liu et al., 2020b\] [DOI](https://doi.org/10.1038/s41558-020-0781-5)

- <a id="elsevier-h0200"></a>J. Liu, X. Li, Q. Ma, X. Zhang, Y. Chen, F. Isbell, D. Wang, Y. Le Bagousse-Pinguet Nitrogen addition reduced ecosystem stability regardless of its impacts on plant diversity J. Ecol., 107 (5) (2019), pp. 2427-2435 \[Liu et al., 2019\] [DOI](https://doi.org/10.1111/1365-2745.13187)

- <a id="elsevier-h0205"></a>A. Menzel, T.H. Sparks, N. Estrella, E. Koch, A. Aasa, R. Ahas, K. Alm-K Kübler, P. Bissolli, O. Braslavská, A. Briede, F.M. Chmielewski, Z. Crepinsek, Y. Curnel, A. Dahl, C. Defila, A. Donnelly, Y. Filella, K. Jatczak, F. Mage, A. Mestre, Ø. Nordli, J. Peñuelas, P. Pirinen, V. Remisova, H. Scheifinger, M. Striz, A. Susnik, A.J.H.V. Vliet, F.-E. Wielgolaski, S. Zach, A.N.A. Zust European phenological response to climate change matches the warming pattern Glob. Chang Biol., 12 (10) (2006), pp. 1969-1976 \[Menzel et al., 2006\] [DOI](https://doi.org/10.1111/j.1365-2486.2006.01193.x)

- <a id="elsevier-h0210"></a>R.R. Nemani, C.D. Keeling, H. Hashimoto, W.M. Jolly, S.C. Piper, C.J. Tucker, R.B. Myneni, S.W. Running Climate-driven increases in global terrestrial net primary production from 1982 to 1999 Science, 300 (5625) (2003), pp. 1560-1563 \[Nemani et al., 2003\]

- <a id="elsevier-h0215"></a>T. Newbold, D.P. Tittensor, M.B.J. Harfoot, J.P.W. Scharlemann, D.W. Purves Non-linear changes in modelled terrestrial ecosystems subjected to perturbations Sci. Rep., 10 (1) (2020), p. 14051 \[Newbold et al., 2020\]

- <a id="elsevier-h0220"></a>A.M.E. Ngolo, T. Watanabe Integrating geographical information systems, remote sensing, and machine learning techniques to monitor urban expansion: an application to Luanda Angola. Geo. Spat. Inf. Sci. (2022), pp. 1-19 \[Ngolo and Watanabe, 2022\]

- <a id="elsevier-h0225"></a>F. Pianosi, K. Beven, J. Freer, J.W. Hall, J. Rougier, D.B. Stephenson, T. Wagener Sensitivity analysis of environmental models: A systematic review with practical workflow Environ. Model. Softw., 79 (2016), pp. 214-232 \[Pianosi et al., 2016\]

- <a id="elsevier-h0230"></a>S. Piao, P. Ciais, P. Friedlingstein, P. Peylin, M. Reichstein, S. Luyssaert, H. Margolis, J. Fang, A. Barr, A. Chen, A. Grelle, D.Y. Hollinger, T. Laurila, A. Lindroth, A.D. Richardson, T. Vesala Net carbon dioxide losses of northern ecosystems in response to autumn warming Nature, 451 (7174) (2008), pp. 49-52 \[Piao et al., 2008\] [DOI](https://doi.org/10.1038/nature06444)

- <a id="elsevier-h0235"></a>S. Piao, Z. Liu, T. Wang, S. Peng, P. Ciais, M. Huang, A. Ahlstrom, J.F. Burkhart, F. Cgevallier, I.A. Janssens, S.-J. Jeong, X. Lin, J. Mao, J. Miller, A. Mohammat, R.B. Myneni, J. Peñuelas, X. Shi, A. Stohl, Y. Yao, Z. Zhu, P.P. Tans Weakening temperature control on the interannual variations of spring carbon uptake across northern lands Nat. Clim. Change, 7 (5) (2017), pp. 359-363 \[Piao et al., 2017\] [DOI](https://doi.org/10.1038/nclimate3277)

- <a id="elsevier-h0240"></a>Rao, C. R., 1964. The use and interpretation of principal component analysis in applied research. Sankhyā: The Indian Journal of Statistics, Series A (1961-2002) 26 (4), 329-358. \[Rao, 1964\]

- <a id="elsevier-h0245"></a>P.B. Reich, K.M. Sendall, A. Stefanski, R.L. Rich, S.E. Hobbie, R.A. Montgomery Effects of climate warming on photosynthesis in boreal tree species depend on soil moisture Nature, 562 (7726) (2018), pp. 263-267 \[Reich et al., 2018\] [DOI](https://doi.org/10.1038/s41586-018-0582-4)

- <a id="elsevier-h0250"></a>M. Reichstein, E. Falge, D. Baldocchi, D. Papale, M. Aubinet, P. Berbigier, C. Bernhofer, N. Buchmann, T. Gilmanov, A. Granier, T. Grünwald, K. Havránková, H. Ilvesniemi, D. Janous, A. Knohl, T. Laurila, A. Lohila, D. Loustau, G. Matteucci, T. Meyers, F. Miglietta, J.-M. Ourcival, J. Pumpanen, S. Rambal, E. RoTenberg, M. Sanz, J. Tenhunen, G. Seufert, F. Vaccar, T. Vesala, D. Yakir, R. Valentini On the separation of net ecosystem exchange into assimilation and ecosystem respiration: review and improved algorithm Glob. Change Biol., 11 (9) (2005), pp. 1424-1439 \[Reichstein et al., 2005\] [DOI](https://doi.org/10.1111/j.1365-2486.2005.001002.x)

- <a id="elsevier-h0255"></a>A.D. Richardson, T. Andy Black, P. Ciais, N. Delbart, M.A. Friedl, N. Gobron, D.Y. Hollinger, W.L. Kutsch, B. Longdoz, S. Luyssaert, M. Migliavacca, L. Montagnani, J.W. Munger, E. Moors, S. Piao, C. Rebmann, M. Reichstein, N. Saigusa, E. Tomelleri, R. Vargas, A. Varlagin Influence of spring and autumn phenological transitions on forest ecosystem productivity Philosophical Transactions of the Royal Society B: Biological Sciences, 365 (1555) (2010), pp. 3227-3246 \[Richardson et al., 2010\] [DOI](https://doi.org/10.1098/rstb.2010.0102)

- <a id="elsevier-h0260"></a>J. Runge, P. Nowack, M. Kretschmer, S. Flaxman, D. Sejdinovic Detecting and quantifying causal associations in large nonlinear time series datasets Sci. Adv., 5 (11) (2019) eaau4996 \[Runge et al., 2019\]

- <a id="elsevier-h0265"></a>M.C. Scalon, I. Oliveras Menor, R. Freitag, K.S. Peixoto, S.W. Rifai, B.S. Marimon, B.H. Marimon Junior, Y. Malhi Contrasting strategies of nutrient demand and use between savanna and forest ecosystems in a neotropical transition zone Biogeosciences, 19 (15) (2022), pp. 3649-3661 \[Scalon et al., 2022\] [DOI](https://doi.org/10.5194/bg-19-3649-2022)

- <a id="elsevier-h0270"></a>S.I. Seneviratne, T. Corti, E.L. Davin, M. Hirschi, E.B. Jaeger, I. Lehner, B. Orlowsky, A.J. Teuling Investigating soil moisture–climate interactions in a changing climate: A review Earth Sci. Rev., 99 (3–4) (2010), pp. 125-161 \[Seneviratne et al., 2010\]

- <a id="elsevier-h0275"></a>Z. Shao, W. Wu, D. Li Spatio-temporal-spectral observation model for urban remote sensing Geo. Spat. Inf. Sci., 24 (3) (2021), pp. 372-386 \[Shao et al., 2021\] [DOI](https://doi.org/10.1080/10095020.2020.1864232)

- <a id="elsevier-h0280"></a>D.A. Sims, A.F. Rahman, V.D. Cordova, B.Z. El-Masri, D.D. Baldocchi, P.V. Bolstad, L.B. Flanagan, A.H. Goldstein, D.Y. Hollinger, L. Misson, R.K. Monson, W.C. Oechel, H.P. Schmid, S.C. Wofsy, L. Xu A new model of gross primary productivity for North American ecosystems based solely on the enhanced vegetation index and land surface temperature from MODIS Remote Sens. Environ., 112 (2008), pp. 1633-1646 \[Sims et al., 2008\]

- <a id="elsevier-h0285"></a>S. Sitch, P. Friedlingstein, N. Gruber, S.D. Jones, G. Murray-Tortarolo, A. Ahlstrom, S.C. Doney, H. Graven, C. Heinze, C. Huntingford, S. Levis, P.E. Levy, M. Lomas, B. Poulter, N. Viovy, S. Zaehle, N. Zeng, A. Arneth, G. Bonan, R. Myneni Recent trends and drivers of regional sources and sinks of carbon dioxide Biogeosciences, 12 (3) (2015), pp. 653-679 \[Sitch et al., 2015\] [DOI](https://doi.org/10.5194/bg-12-653-2015)

- <a id="elsevier-h0290"></a>P. Smilauer, J. Leps Multivariate Analysis of Ecological Data Using CANOCO5 (2nd ed), Cambridge University Press, New York (2014) \[Smilauer and Leps, 2014\]

- <a id="elsevier-h0295"></a>Y. Sun, C. Frankenberg, J.D. Wood, D.S. Schimel, M. Jung, L. Guanter, D.T. Drewry, M. Verma, A. Porcar-Castell, T.J. Griffis, L. Gu, T.S. Magney, P. Köhler, B. Evans, K. Yuen OCO-2 advances photosynthesis observation from space via solar-induced chlorophyll fluorescence Science, 358 (6360) (2017) eaam5747 \[Sun et al., 2017\]

- <a id="elsevier-h0300"></a>Ter Braak, C.J., Smilauer, P., 2002. CANOCO reference manual and CanoDraw for Windows user's guide: software for canonical community ordination (version 4.5). https://www.canoco.com. \[Ter Braak and Smilauer, 2002\]

- <a id="elsevier-h0305"></a>M. Ueyama, Y. Harazono, K. Ichii Satellite-based modeling of the carbon fluxes in mature black spruce forests in Alaska: a synthesis of the eddy covariance data and satellite remote sensing data Earth Interact., 14 (13) (2010), pp. 1-27 \[Ueyama et al., 2010\]

- <a id="elsevier-h0310"></a>L. Vergutz, S. Manzoni, A. Porporato, R.F. Novais, R.B. Jackson Global resorption efficiencies and concentrations of carbon and nutrients in leaves of terrestrial plants Ecol. Monogr., 82 (2) (2012), pp. 205-220 \[Vergutz et al., 2012\] [DOI](https://doi.org/10.1890/11-0416.1)

- <a id="elsevier-h0315"></a>G.-R. Walther, E. Post, P. Convey, A. Menzel, C. Parmesan, T.J.C. Beebee, J.-M. Fromentin, O. Hoegh-Guldberg, F. Bairlein Ecological responses to recent climate change Nature, 416 (6879) (2002), pp. 389-395 \[Walther et al., 2002\]

- <a id="elsevier-h0320"></a>S. Wang, Y. Zhang, W. Ju, J.M. Chen, P. Ciais, A. Cescatti, J. Sardans, I.A. Janssens, M. Wu, J.A. Berry, E. Campbell, M. Fernández-Martínez, R. Alkama, S. Sitch, P. Friedlingstein, W.K. Smith, W. Yuan, W. He, D. Lombardozzi, M. Kauts, D. Zhu, S. Lienert, E. Kato, B. Poulter, T.G.M. Sanders, I. Krüger, R. Wang, N. Zeng, H. Tian, N. Vuichard, A.K. Jain, A. Wiltshire, V. Haverd, D.S. Goll, J. Peñuelas Recent global decline of CO<sub>2</sub> fertilization effects on vegetation photosynthesis Science, 370 (6522) (2020), pp. 1295-1300 \[Wang et al., 2020\] [DOI](https://doi.org/10.1126/science.abb7772)

- <a id="elsevier-h0325"></a>M.A. White, P.E. Thornton, S.W. Running A continental phenology model for monitoring vegetation responses to interannual climatic variability Global Biogeochem. Cy., 11 (2) (1997), pp. 217-234 \[White et al., 1997\]

- <a id="elsevier-h0330"></a>L.E. Williams, P. Baeza, P. Vaughn Midday measurements of leaf water potential and stomatal conductance are highly correlated with daily water use of thompson seedless grapevines Irrigation Sci., 30 (3) (2012), pp. 201-212 \[Williams et al., 2012\] [DOI](https://doi.org/10.1007/s00271-011-0276-2)

- <a id="elsevier-h0335"></a>Wu, G.L., Cheng, Z., Alatalo, J.M., Zhao, J., Liu, Y., 2021. Climate warming consistently reduces grassland ecosystem productivity. Earth's Future 9(6), e2020EF001837. \[Wu et al., 2021\]

- <a id="elsevier-h0340"></a>C. Xu, N.G. McDowell, R.A. Fisher, L. Wei, S. Sevanto, B.O. Christoffersen, E. Weng, R.S. Middleton Increasing impacts of extreme droughts on vegetation productivity under climate change Nat. Clim. Change, 9 (12) (2019), pp. 948-953 \[Xu et al., 2019\] [DOI](https://doi.org/10.1038/s41558-019-0630-6)

- <a id="elsevier-h0345"></a>L. Xu, R.B. Myneni, F.S. Chapin III, T.V. Callaghan, J.E. Pinzon, C.J. Tucker, Z. Zhu, J. Bi, P. Ciais, H. Tømmervik, E.S. Euskirchen, B.C. Forbes, S.L. Piao, B.T. Anderson, S. Ganguly, R.R. Nemanil, S.J. Goets, P.S.A. Beck, A.G. Bunn, C. Cao, J.C. Stroeve Temperature and vegetation seasonality diminishment over northern lands Nat. Clim. Change, 3 (6) (2013), pp. 581-586 \[Xu et al., 2013\] [DOI](https://doi.org/10.1038/nclimate1836)

- <a id="elsevier-h0350"></a>C. Yue, P. Ciais, R.A. Houghton, A.A. Nassikas Contribution of land use to the interannual variability of the land carbon cycle Nat. Commun., 11 (1) (2020) \[Yue et al., 2020\]

- <a id="elsevier-h0355"></a>X. Zeng, Z. Hu, A. Chen, W. Yuan, G. Hou, D. Han, M. Liang, K. Di, R. Cao, D. Luo The global decline in the sensitivity of vegetation productivity to precipitation from 2001 to 2018 Global Change Biology, 28 (22) (2022), pp. 6823-6833 \[Zeng et al., 2022\] [DOI](https://doi.org/10.1111/gcb.16403)

- <a id="elsevier-h0360"></a>Y. Zhang, R. Commane, S. Zhou, A.P. Williams, P. Gentine Light limitation regulates the response of autumn terrestrial carbon uptake to warming Nat. Clim. Change, 10 (8) (2020), pp. 739-743 \[Zhang et al., 2020\] [DOI](https://doi.org/10.1038/s41558-020-0806-0)

- <a id="elsevier-h0365"></a>Y. Zhang, P. Gentine, X. Luo, X. Lian, Y. Liu, S. Zhou, A.M. Michalak, W. Sun, J.B. Fisher, S. Piao, T.F. Keenan Increasing sensitivity of dryland vegetation greenness to precipitation due to rising atmospheric CO2 Nat. Commun., 13 (2022), p. 4875 \[Zhang et al., 2022a\]

- <a id="elsevier-h0370"></a>Y. Zhang, S. Piao, Y. Sun, B.M. Rogers, X. Li, X. Lian, Z. Liu, A. Chen, J. Peñuelas Future reversal of warming-enhanced vegetation productivity in the Northern Hemisphere Nat. Clim. Change, 12 (2022), pp. 581-586 \[Zhang et al., 2022b\] [DOI](https://doi.org/10.1038/s41558-022-01374-w)

- <a id="elsevier-h0375"></a>Z. Zhu, S. Piao, R.B. Myneni, M. Huang, Z. Zeng, J.G. Canadell, P. Ciais, S. Sitch, P. Friedlingstein, A. Arneth, C. Cao, L. Cheng, E. Kato, C. Koven, Y. Li, X. Lian, Y. Liu, R. Liu, J. Mao, Y. Pan, S. Peng, J. Peñuelas, B. Poulter, T.A.M. Pugh, B.D. Stocker, N. Viovy, X. Wang, Y. Wang, Z. Xiao, H. Yang, S. Zaehle, N. Zeng Greening of the Earth and its drivers Nat. Clim. Change, 6 (8) (2016), pp. 791-795 \[Zhu et al., 2016\] [DOI](https://doi.org/10.1038/nclimate3004)

- <a id="elsevier-h0380"></a>Q. Zhuang, Z. Shao, D. Li, X. Huang, O. Altan, S. Wu, Y. Li Isolating the direct and indirect impacts of urbanization on vegetation carbon sequestration capacity in a large oasis city: evidence from Urumqi China. Geo. Spat. Inf. Sci. (2022), pp. 1-13 \[Zhuang et al., 2022a\] [DOI](https://doi.org/10.1155/2022/4601696)

- <a id="elsevier-h0385"></a>Q. Zhuang, Z. Shao, D. Li, X. Huang, B. Cai, O. Altan, S. Wu Unequal weakening of urbanization and soil salinization on vegetation production capacity Geoderma, 411 (2022), Article 115712 \[Zhuang et al., 2022b\]
