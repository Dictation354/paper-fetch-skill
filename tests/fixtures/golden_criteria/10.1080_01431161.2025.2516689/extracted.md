---
title: "An optimal composite interval index to produce remote-sensing time-series data"
authors: "Yang Chen, Jin Chen, Lijun Zuo, Ping Huang, Changping Huang, Zhifen Chen, Ruyin Cao"
journal: "International Journal of Remote Sensing"
doi: "10.1080/01431161.2025.2516689"
publication_dates: [{"kind": "unspecified", "value": "2025-07-18", "source": "dc.date"}]
source: "tandf_html"
acquisition:
  provider: "tandf"
  route: "browser_html"
  representation: "html"
  transport: "browser"
  fallback_used: false
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 10686
---

# An optimal composite interval index to produce remote-sensing time-series data

[Yang Chen](https://www.tandfonline.com/authored-by/Chen/Yang)

a State Key Laboratory of Earth Surface Processes and Resource Ecology, Institute of Remote Sensing Science and Engineering, Faculty of Geographical Science, Beijing Normal University, Beijing, China;b Aerospace Information Research Institute, Chinese Academy of Sciences, Beijing, China

[Jin Chen](https://www.tandfonline.com/authored-by/Chen/Jin)

a State Key Laboratory of Earth Surface Processes and Resource Ecology, Institute of Remote Sensing Science and Engineering, Faculty of Geographical Science, Beijing Normal University, Beijing, China

[Lijun Zuo](https://www.tandfonline.com/authored-by/Zuo/Lijun)

b Aerospace Information Research Institute, Chinese Academy of Sciences, Beijing, China

[Ping Huang](https://www.tandfonline.com/authored-by/Huang/Ping)

c Institute of Remote Sensing and Digital Agriculture, Sichuan Academy of Agricultural Sciences, Chengdu, Sichuan, China

[Changping Huang](https://www.tandfonline.com/authored-by/Huang/Changping)

b Aerospace Information Research Institute, Chinese Academy of Sciences, Beijing, China

[Zhifen Chen](https://www.tandfonline.com/authored-by/Chen/Zhifen)

d Xiongan Research Institute, China Academy of Urban Planning and Design, Beijing, China

[Ruyin Cao](https://www.tandfonline.com/authored-by/Cao/Ruyin)

e School of Resources and Environment, University of Electronic Science and Technology of China, Chengdu, Sichuan, China

Correspondence [cao.ruyin@uestc.edu.cn](mailto:cao.ruyin@uestc.edu.cn)<br>

## ABSTRACT

Complete remote-sensing time series with consistent length are important for obtaining reliable analytical results in regional applications. Temporal composite reconciles incomplete raw remote-sensing time series into a time series with fixed and equidistant time intervals, forming the basis for applications like crop classification. To our knowledge, no algorithms or indicators exist for determining the optimal composite interval while quantitatively considering cloud conditions and image acquisition capabilities across different latitudes. As a pioneering effort, we propose an optimal composite interval index (OCII) for producing remote-sensing composite time series. This index first calculates the proportion of valid (cloud-free) composite observations and the information loss from compositing, then describes the trade-off between these two aspects with a simple normalized difference form. We tested OCII using crop classification as an example, accessing classification accuracy with composite time-series data of varying intervals. Experimental results from three regions with different geographic conditions show that OCII suggested 16-day, 25-day and 30-day intervals for the sites with low cloud cover (37.56%), medium cloud cover (56.37%), and high cloud cover (82.11%), respectively. Classification accuracy was poor with either too short or too large composite intervals, and the optimal composite interval derived from OCII achieved a relative accuracy increase of 2.8–10.2%. This underscores the effectiveness of OCII considering differences in data availability at clear and cloudy sites. Calculating OCII requires only the data quality layer and can be easily implemented in various areas using the Google Earth Engine platform. We believe that OCII has great potential for crop classifications and other applications of remote-sensing time-series data.

## 1. Introduction

High-frequency time-series data from Earth observation satellites play an irreplaceable role in monitoring dynamic changes of the Earth’s surface (Woodcock et al. [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0030); Wulder et al. [2012](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0031)). With the proliferation of Earth observation missions, time-series data from satellites such as MODIS, VIIRS (the Visible Infrared Imaging Radiometer Suite), Landsat, Sentinel, and others are accumulating and becoming publicly accessible (Congalton [2018](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0004); Drusch et al. [2012](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0007); Friedl et al. [2002](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0010)). Unfortunately, the actual acquisition of time-series data is frequently marred by discontinuities and time gaps due to cloud contamination and other interfering factors (Kovalskyy and Roy [2013](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0014); Santos et al. [2021](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0021); Sudmanns et al. [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0023); Zhang et al. [2022](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0036)). More importantly, these missing and incomplete data vary across regions and seasons because of different meteorological conditions and image acquisition capabilities at different latitudes (Wilson, Jetz, and Loreau [2016](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0028); Xu et al. [2022](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0032)). To address these challenges, the process of reconciling these incomplete raw time-series data into a unified framework with fixed and equidistant time intervals, known as a temporal composite, has become a practical and widely accepted approach for producing standardized time-series data. This standardized time series can undergo further preprocessing (e.g. smooth; J. Chen et al. [2004](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0002); Y. Chen et al. [2021](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0003); Roy and Yan [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0020)) and be utilized in various applications, such as crop classification (Griffiths, Nendel, and Hostert [2019](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0012); You and Dong [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0033)).

Temporal composite has been commonly employed to obtain standard multi-day composite time-series products, such as the MODIS 16-day NDVI product (MOD13Q1, Didan et al. [2015](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0005); Wolfe, Roy, and Vermote [1998](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0029)) and the Copernicus Global Land Service (CGLS) Leaf Area Index (LAI) product (Fuster et al. [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0011)). Additionally, temporal compositing has gained attraction in creating cloud-free and gap-filled time-series data with consistent and suitable temporal intervals for specific regional applications. The process of temporal compositing is moving a fixed window forward one by one interval to select the cloud-free and best-qualified values as the composite data for each temporal interval. There are two key steps involved. First, it is necessary to determine an appropriate composite interval, i.e. the composite window width. Next, if there is more than one cloud-free raw observation, the best-qualified values for each pixel within each composite interval are selected as the valid observation of composite data. Currently, various algorithms have been developed to assist in the selection or calculation of the best-qualified values (Francini et al. [2023](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0009)). These algorithms include the Maximum Value Composite (MVC, Holben [1986](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0013)), the Best Available Pixel algorithm (White et al. [2014](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0027)), the Compositing based on Maximum ratio of Near Infrared to Blue band (MAX-RNB, Qiu et al. [2023](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0019)), and the Moving Median Composite (Potapov, Turubanova, and Hansen [2011](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0018); You and Dong [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0033)). However, a significant challenge that persists is the determination of the composite interval. Currently, there is still a lack of established algorithms or indicators for determining the composite interval, and the current determination is often arbitrary and based on empirical knowledge.

The most important empirical knowledge for time-series composite is to reduce the missing data fraction as much as possible. Theoretically, for an ideal composite interval, we expect that there is at least one valid (cloud-free) observation for each pixel within each composite window. Meanwhile, the composite interval is equal to the temporal resolution of the composite data, which should maintain a higher temporal resolution. However, these two aspects are in competition. For example, a narrow composite interval offers a higher temporal resolution for the composite time series with less information loss of the raw time series. But on the other hand, a narrow interval makes it difficult to select cloud-free valid observations, as there is little scope for searching valid observations. Consequently, setting the composite interval involves a trade-off between rebuilding cloud-free time-series data and maintaining a high temporal resolution of the composite data. Particularly, how to describe the balance boundary of this trade-off using an intuitive numerical index should be discussed.

For temporal compositing, it is crucial to ensure that all pixels in the study areas have a consistent composite interval, so that subsequent processing methods are not affected by differences of time-series length in pixels. It is a common practice in existing studies to adhere to a uniform composite interval for time-series compositing regardless of a defined region. For example, previous studies empirically used a single composite interval on a global scale (Holben [1986](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0013); Tucker et al. [2005](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0026)), which may lead to unsatisfactory quality of the derived composite time-series data due to non-uniform distribution of clouds and variations in image acquisition capabilities at different latitudes. Although CGLS offered LAI products with different composite windows on a global scale (Fuster et al. [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0011)), it remained unclear for users to determine which one is optimal in different sub-regions. Tian et al. ([2021](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0025)) recognized the spatial variability of cloud frequency and proposed optimal composite intervals for the MVC in each 5°×5° sub-region of the northern hemisphere to improve the accuracy of phenology detection. However, their recommendations for optimal composite intervals used multi-year average cloud frequency ratios and were limited to 5°×5° sub-regions, restricting their applicability to more specific time periods and areas.

For global analyses, setting a fixed composite interval (e.g. 8 or 10 days) that ignores regional and seasonal characteristics is generally acceptable. However, for regional applications with specific time periods (Man et al. [2018](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0016); You and Dong [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0033)), setting different composite intervals by considering regional characteristics as well as differences in image acquisition capabilities becomes crucial for ensuring the quality of composite data and maintaining a high temporal resolution. Taking crop classification as an illustrative case, You and Dong ([2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0033)) considered the spatial heterogeneity of data availability and examined how long the temporal interval should be set to obtain better accuracy of crop classification at a scale of one province in China. They generated time-series data with different composite windows and found that the performance of composite-based classification was sensitive to data availability across regions. However, this trial-and-error strategy heavily relied on pre-acquired crop samples and was only applicable to specific areas and periods. Therefore, it is very appealing to develop a simple and operational indicator to help determine optimal composite intervals in different regions.

In this study, we introduced an Optimal Composite Interval Index (OCII) for determining composite interval based on regional data availability. Compared to previous studies that rely on empirical knowledge, the OCII offers two key benefits. First, the OCII employs a numerical index, representing a pioneering attempt at quantifying the balance boundary of trade-off within determining composite interval. The OCII considers two aspects, the first is the proportion of valid observations in the composite time series, while the second is the potential information loss after compositing. Ideal composite time series requires both a high proportion of valid observations and sufficient temporal information. The two aspects quantitatively describe the positive effects (i.e. the increased proportion of valid observations resulting from a longer composite interval) and negative effects (i.e. the loss of temporal information associated with an extended composite interval) with increasing composite intervals. We combined the two aspects into the OCII to strike a balance between them. Second, the OCII has a simple form without relying on local prior assumptions or auxiliary data exploration, allowing it to provide corresponding optimal composite interval recommendations for various regions. To validate the effectiveness of the OCII, we tested it at three representative sites that varied in size and cloud cover. The results illustrated how the OCII balances positive and negative effects. We further compared its quantitative performances in crop classification using the optimal composite interval recommended by OCII with that of other intervals.

## 2. Materials and methods

### 2.1. The development of OCII

The OCII is an indicator to determine the composite interval (e.g. most commonly 8, 10, 16, 30, or 60 days) for optical reflectance/vegetation index time-series data. We assumed that a better composite interval should have a larger proportion of valid observations in composite time series and meanwhile have a lower information loss due to the composite operations. Following this assumption, the two aspects quantitatively in OCII are the following.

First, for a composite time series with a given composite interval, we calculated the Proportion of Valid Observations for the *i*-th pixel in the composite time series (referred to as $\mathit{PV}O_{i}$), namely as the ratio of valid observations to the length of the composite time series:

**(1)**

$$
\begin{matrix} {\mathit{PV}O_{i} = \mathit{valid}\_\mathit{nu}m_{i}^{\mathrm{c}\mathrm{o}\mathrm{m}}/\mathit{L}} \end{matrix}
$$

where *L* is the number of composite intervals in the length of the time series under a predefined composite interval, $\mathit{valid}\_\mathit{nu}m_{i}^{\mathrm{c}\mathrm{o}\mathrm{m}}$ represents the number of valid observations in composite *L* for the *i*-th pixel. It is conceivable that larger composite interval may have higher PVO value because it is easier to search valid observations in larger composite windows. For a study area, data availability of each pixel is not the same due to the random appearance of cloud. To represent the majority of the area, the pixel-level $\mathit{PV}O_{i}$ values were averaged to the area-level as:

**(2)**

$$
\begin{matrix} {\mathit{PVO} = \frac{\sum_{i = 1}^{N}\mathit{PV}O_{i}}{\mathit{N}}} \end{matrix}
$$

where *N* is the total number of pixels in the study area.

Secondly, the composite operation with a wider composite window may lead to a decrease in the number of composite intervals in the length of the composite time series, suggesting a decrease in temporal resolution with the potential loss of information. This effect was quantified by comparing the total number of valid observations in the composite time series to that in the raw time series. Information Loss of Composite for the *i*-th pixel ($\mathit{IL}C_{i}$) was expressed as:

**(3)**

$$
\begin{matrix} {\mathit{IL}C_{i} = \left({\mathit{valid}\_\mathit{nu}m_{i}^{\mathrm{r}\mathrm{a}\mathrm{w}} - \mathit{valid}\_\mathit{nu}m_{i}^{\mathrm{c}\mathrm{o}\mathrm{m}}} \right)/\mathit{valid}\_\mathit{nu}m_{i}^{\mathrm{r}\mathrm{a}\mathrm{w}}} \end{matrix}
$$

where $\mathit{valid}\_\mathit{nu}m_{i}^{\mathrm{r}\mathrm{a}\mathrm{w}}$ represents the number of valid observations in raw time series. Likewise, the $\mathit{IL}C_{i}$ values of all pixels in a study area were averaged to generate the area-level ILC value.

For a better composite interval, we expected a higher proportion of valid observations (i.e. a larger PVO value) and a less potential information loss (a smaller ILC value). However, the two aspects competed with each other and cannot achieve optimal results simultaneously. To account for the trade-off between PVO and ILC, OCII calculated the difference between them, expressed as:

**(4)**

$$
\begin{matrix} {\mathit{OCII} = \mathit{PV}O_{\mathrm{normalize}} - \mathit{IL}C_{\mathrm{normalize}}} \\ \begin{matrix} {\mathit{dat}a_{\mathrm{normalize}} = \frac{\mathit{data} - \mathit{dat}\mathit{a}_{\min }}{\mathit{dat}a_{\max } - \mathit{dat}a_{\min }}} \end{matrix} \end{matrix}
$$

Here, the normalized forms of PVO and ILC ($\mathit{PV}O_{\mathrm{normalize}}$ and $\mathit{IL}C_{\mathrm{normalize}}$) were used because the two components have different ranges of values. The PVO and ILC represent positive and negative aspects of composite interval increases, respectively, so as the composite interval increases, OCII first increases due to the greater influence of PVO and then decreases due to the greater influence of ILC. The highest OCII value is usually found at a value in the middle part of a predefined set of possible intervals (see in [section 4](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#s0004)). As the first attempt, OCII provides a simple approach to select the optimal compositing temporal interval, eliminating the need for trial-and-error exploration.

### 2.2. Study area

Because the dynamics of optical signals from crops are relatively complex and thus sensitive to the compositing interval, we tested the effectiveness of OCII for crop mapping at three study sites, which are predominantly croplands ([Figure 1(a)](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e799)). The first site is located in Yili County, Xinjiang, China, covering an area of 2,700 km<sup>2</sup> and having maize and spring wheat as its main crops. The second site is the state of Iowa, U.S.A., with an area of about 145,000 km<sup>2</sup> and is mainly planted with maize and soybeans. The third site is a cloudy area in the Sichuan Basin of China, covering about 60,000 km<sup>2</sup>, and the main spring crops are winter wheat and rapeseed. The target crops in classification experiments vary with testing sites (i.e. spring wheat, maize, and other small-field crops in Yili site, maize and soybean in Iowa site, and rapeseed and winter wheat in Sichuan site), which represent common crop dynamics. Moreover, data availability at the three testing sites is completely different. According to the Global 1-km Cloud Cover product (Wilson, Jetz, and Loreau [2016](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0028)), the annual cloud frequencies for the testing sites in Yili, Iowa and Sichuan are 37.56%, 56.37% and 82.11%, representing low, medium, and high cloud coverage, respectively. Such significant differences in cloud coverages allow us to fully evaluate the performance of OCII.

**Figure 1.**  Location and overview of the three study sites. In the experiment of crop mapping, we collected crop samples from the sub-region areas at each site (red rectangle) to avoid overfitting.

![Figure 1](https://www.tandfonline.com/cms/asset/661c1634-609c-4aa7-b8a1-6e1ef9df99d5/tres_a_2516689_f0001_c.jpg)

### 2.3. Satellite images

We collected Sentinel-2A&B level-2 surface reflectance (SR) imagery, which has an atmospheric correction applied to Top-Of-Atmosphere Level-1C orthoimage products, during the growing season of major crops from the Google Earth Engine platform at the three testing sites ([Table 1](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#t0001-table-wrapper)). [Figure 1(b)](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e799) clearly shows significant differences in the number of good observations at the three testing sites. Cloud-covered pixels were identified by the quality flags, which are pixels with values of 3, 9, or 10 in the Scene CLassification flags, or values greater than 65 in the S2\_CLOUD\_PROBABILITY product (Skakun et al. [2022](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0022)). The OCII was solely calculated based on the cloud flags. [Table 1](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#t0001-table-wrapper) gives detailed information of the images used for the three testing sites.

**Table 1.** Sentinel-2 image information at three sites. The number of scenes covering the study site and the regional averaged cloud-free (good) observations (obs.) in the target period were counted.

| Study area    | Time period           | Image Scene | Good Observations |
| ------------- | --------------------- | ----------- | ----------------- |
| Yili          | 2020/01/01–2020/10/01 | 362         | 69                |
| Iowa          | 2020/01/01–2020/10/01 | 2292        | 45                |
| Sichuan Basin | 2020/09/01–2021/06/01 | 384         | 15                |

## 3. Experiments

Quantitative assessments using composite time series with different intervals for crop classification at each testing site were conducted. We generated the composite time series with eight possible composite intervals (i.e. most commonly 8, 10, 16, 20, 25, 30, 60, and 90 days). An optimal composite interval can be suggested by OCII for each testing site. To determine the composite value in each composite interval, two compositing algorithms were considered for more comprehensive evaluation of OCII. One is the widely used median compositing algorithm, which is less affected by extreme outliers and has high computational efficiency (Teluguntla et al. [2018](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0024); You and Dong [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0033)). The other is the recently developed MAX-RNB compositing algorithm, which selects the value with the maximum Ratio of NIR to Blue reflectance within each composite window and was reported to be less affected by data noise (clouds, clouds shadows, snow/ice, and haze) (Qiu et al. [2023](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0019)).

For crop classification based on composite time-series data of different intervals, crop samples were collected from the corresponding reference crop maps. For non-crop samples (e.g. built-up areas, water bodies, and bare lands), we collected them according to ESA WorldCover 2021 (Zanaga et al. [2022](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0034)). Training crop samples were randomly selected from specific sub-regions within the study area, while validation samples were randomly chosen from the entire area outside these sub-regions, ensuring no overlap between the two. The reference crop map at the Iowa site containing the target crops, maize and soybeans, was collected from the Cropland Data Layer (CDL), which is provided by the United States Department of Agriculture and was reported to have an overall accuracy of greater than 90% (Boryan et al. [2011](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0001); Lark, Schelly, and Gibbs [2021](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0015)). Winter wheat and rapeseed are the target crops for Sichuan site. The reference crop map at the Sichuan site was obtained from the winter wheat map provided by Dong et al. ([2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0006)), which has producer’s and user’s accuracy higher than 89.30 % and 90.59 %, and the rapeseed map provided by Zang et al. ([2023](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0035)) with an average overall accuracy of 94.90%. The reference crop map at the Yili site containing spring wheat and maize were provided by local agricultural research institutions and were generated through visual interpretation of remotely sensed data and intensive field surveys. In brief, the accuracy of above used reference maps have been well evaluated by relevant studies to be above 90%, and the training and validation samples obtained from them are reliable and accurate.

We used a random forests (RF) model to conduct the composite-based crop classification experiment. Random Forest classifier is an ensemble learning method that is efficient, simple to parametrize, robust, and often used for crop type and cropping pattern mapping (Feyisa et al. [2020](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0008)). Considering the comparison of different composite intervals (i.e. 8, 10, 16, 20, 25, 30, 60, and 90 days), eight random forest classification scenarios were done based on same crop samples at each testing site. To avoid overfitting the RF model, a sub-to-whole classification approach was adopted, where training samples were taken not randomly from the entire region, but from one specific sub-region (as shown in the red blocks of each site in [Figure 1(a)](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e799)). The trained classifier was then applied to the whole region to obtain crop maps. Accuracy validation was done throughout the whole region. Because we selected three sub-regions at each site, one classification result can be obtained using each of the three sub-regions and the final classification accuracy was calculated as the average of the three classification results.

The input features in the RF model included both composite surface reflectance time series (i.e. green, red, two red edges, near-infrared, and two short wave infrared reflectance bands) and the composite NDVI time series. For each classification scenario at each site, the only difference is the composite interval of input features. Considering the balance between accuracy and computational efficiency, we set the minimum size of a terminal node as 10 and the number of decision trees as 100 in the RF model. Classification accuracy was evaluated by the F1-score, which better assesses the accuracy of each class rather than the overall accuracy.

## 4. Results

### 4.1. Qualitative assessment of OCII

The PVO and ILC constitute the two components in the OCII. Therefore, we showed the change patterns of PVO, ILC, and OCII with the increase in composite intervals at the three testing sites ([Figure 2](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e932)). At the Yili site, the PVO value rapidly reaches a high value of 0.8 at the 16-day composite interval and then increases only slightly after this composite interval; however, the ILC value exhibits a different change pattern with a continuous increase up to the 90-day interval. Therefore, for the Yili site where the percentage of clear days is relatively high, the peak value of OCII occurs at the16-day composite interval ([Figure 2](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e932)). At the Iowa site, PVO and ILC values have a relatively uniform increase until the 25-day interval. Beyond this point, the increase in ILC exceeds that of PVO, suggesting the peak of OCII at the 25-day interval. At the cloudy Sichuan site, the PVO value increases continuously due to the limited availability of valid data, and the increase speed of ILC exceeds that of PVO after the 30-day interval. As a result, the OCII value reaches its highest value at 30 days.

**Figure 2.**  The changes of normalized PVO, normalized ILC, and OCII under different composite intervals.

![Figure 2](https://www.tandfonline.com/cms/asset/28c204d4-8f33-43a9-82ca-a2f4c78eeb3b/tres_a_2516689_f0002_c.jpg)

Furthermore, we examined the composite images at four separate dates throughout growing seasons using different composite intervals (Figures 3–5). The four dates are Jan. 1 April 20011 June 200130, and 28 September 2020 for the Yili and Iowa sites and Sep. 1 December 200101, 1 March 2020, and 30 May 2021 for the Sichuan site. At the Yili site, most pixels have valid composite values even for narrow composite intervals. However, when the composite intervals are larger than 16-day, we observed that some areas remain green on Sep. 28 (e.g. see the red box in [Figure 3](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e955)), which does not align with the low NDVI values on this date due to maize harvests. At the Iowa site, composite images with intervals larger than 25-day all have high portions of valid observations ([Figure 4](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e969)). The composite images on Sep. 28 with large 60/90-day composite intervals exhibit obvious coverages of green vegetation, and this is not consistent with the harvest characteristics of maize and soybeans. At Sichuan site, for intervals shorter than 30-day, there are still serious missing values in the composite images ([Figure 5](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e982)). For the composition of Sentinel-2 time-series data, OCII provides a simple and operational criterion and suggests a small composite interval (16-day) for the Yili site and larger intervals (25-day and 30-day) for the cloudy Iowa and Sichuan sites, respectively.

**Figure 3.**  The composite images (true colour) with different composite intervals at Yili site. Four separate dates (Jan. 01, Apr. 01, Jun. 30, and Sep. 28, 2020) throughout growing seasons are shown here.

![Figure 3](https://www.tandfonline.com/cms/asset/7f3c5a70-0d28-42ef-8251-d57c991d5078/tres_a_2516689_f0003_c.jpg)

**Figure 4.**  The same as [Figure 3](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e955) but for the Iowa site.

![Figure 4](https://www.tandfonline.com/cms/asset/d18ea978-5ec2-4442-aa6f-63c1a1ea9c83/tres_a_2516689_f0004_c.jpg)

**Figure 5.**  The same as [Figure 3](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e955) but for the Sichuan site.

![Figure 5](https://www.tandfonline.com/cms/asset/b1828b7d-02e8-44da-a059-b6c9cda1fdd4/tres_a_2516689_f0005_c.jpg)

### 4.2. Application assessments of OCII in crop classification

We performed the quantitative assessments of OCII for the crop classification application. [Figure 6](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1019) shows the classification accuracy (F1-score) for main crops at the three testing sites under different composite intervals. [Figure 7](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1029) shows the classification maps at the three testing sites under small interval (8-day), optimal interval, and large interval (90-day). Both the median composition and MAX-RNB algorithms were used to generate the composition value in each interval. When using the median composition algorithm, at the Yili site, the classification accuracy of the main crops (spring wheat and maize) is relatively high under the OCII-derived 16-day composite interval and obviously decreases for composite intervals larger than 20–25 day ([Figure 6(a)](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1019)). At the Iowa site, the highest F1-score values are achieved for both maize and soybean using the OCII-derived 25-day composite interval ([Figure 6(b)](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1019)). At the Sichuan site, there is also relatively good performance of crop classification for winter wheat and rapeseed under the OCII-derived 30-day composite interval ([Figure 6c](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1019)). Similar results were achieved by using the MAX-RNB compositing (right column in [Figure 6](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1019)). Interestingly, we found that both the Iowa and Sichuan sites had less accurate classification compared to the OCII-derived crop classification under either small composite intervals (for example, 8 days) or large composite intervals (&gt;60 days). Regarding the classification maps, we found that at the Iowa site, the classification map produced by 8-day composite images showed salt-and-pepper noise, and obvious omission error existed in the classification map when 90-day composite interval was adopted. At the Sichuan site, rapeseed is misclassified as winter wheat using either a small composite interval (8-day) or a larger interval (90-day). The OCII-derived crop classification maps are more consistent with the reference maps ([Figure 7](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1029)).

**Figure 6.**  Changes in F1-scores of crop classification under different composite intervals at the three testing sites (a-c). The left and right columns are the results using the median compositing algorithm and the MAX-RNB algorithm, respectively. The red dashed line represents the optimal compositing interval determined by OCII.

![Figure 6](https://www.tandfonline.com/cms/asset/70d45a2a-5e78-4d58-8907-d790faa29708/tres_a_2516689_f0006_c.jpg)

**Figure 7.**  Classification maps of the three testing sites under different composite intervals (i.e. small interval (8-day), optimal interval, and large interval (90-day)).

![Figure 7](https://www.tandfonline.com/cms/asset/57f43574-e353-42c1-b57e-2c1b9a8bd11e/tres_a_2516689_f0007_c.jpg)

The performance of crop classification is affected by the determination of composite intervals. In the case of small composite time intervals, poor classification performance (lower F1-score values) may be attributed to severe data gaps in the composite time series. On the other hand, if the composite interval is too large, the loss of critical crop phenological information may be responsible for the lower classification accuracy. For example, at the Iowa site, the 60-day composite images on Sep. 28 lost important harvest characteristics using such a wide-interval composite (as shown in true colour in [Figure 4](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e969)). The OCII effectively balances the proportion of valid observations with the potential loss of information, producing composite time series suitable for practical applications.

## 5. Discussion

### 5.1. The effect of temporal distribution of valid observations on OCII

The item of PVO in OCII considers the proportion of valid observations in the composite time series ([Equation 1](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#m0001)). However, the temporal distribution of valid observations may be also considered to describe annual changes in land surface. Why not include the temporal distribution of valid observations into OCII? We explain this through the strong correlation between PVO and the temporal distribution of valid observations. As the composite interval increases, the composite time series has higher PVO values, lower temporal resolution, and meanwhile more uniform temporal distributions. Thus, the inclusion of a temporal distribution indicator contributes relatively limited information to the optimal composite interval index. To validate this explanation, here we used a widely used Gini index to measure the uniformity of composite time series and investigated the relationship between Gini index values and PVO values under eight different intervals for each testing site ([Figure 8](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1068)). In a brief way, the Gini index quantifies the uniformity of composite time series by comparing the actual Lorenz curve (i.e. the attribute value is the interval between each pair of valid observation dates) with an ideal Lorenz curve (i.e. absolute equal intervals for each observation) (Ortega et al. [1991](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#cit0017)). Both the PVO and the Gini index were averaged over all pixels in each study area. The Gini index ranges from 0 to 1, with smaller values indicating more uniform data distributions. We used the 1-Gini form for more intuitive comparisons with the PVO index. As we expected, there are strong linear correlations between the PVO values and the 1-Gini values at all three testing sites (R<sup>2</sup> &gt;0.98 in [Figure 8](https://www.tandfonline.com/doi/full/10.1080/01431161.2025.2516689#d1e1068)), suggesting that it is unnecessary to include temporal distribution information (e.g. Gini index).

**Figure 8.**  The correlation between area-level PVO index and 1-Gini index at three testing sites. Red points represent the different composite interval.

![Figure 8](https://www.tandfonline.com/cms/asset/4571224a-151c-48c9-94c6-a9a03fa48410/tres_a_2516689_f0008_c.jpg)

### 5.2. Land cover types impact

The calculation of OCII is simple and requires the data quality layer only. Because of the different complexity of spectral annual changes for different land covers, one may concern why not generate the composite time series according to land cover types? For example, OCII can be calculated by using the pixels of a given land cover type only instead of all pixels in the region. We interpret this to mean that the availability of raw data plays a dominant role in generating composite time series. Considering smaller composite intervals for each land cover type will neglect real data availability, leading to missing data and inconsistent lengths of time series in regional applications. For example, at the cloudy Sichuan site, a smaller composite interval cannot improve the classification accuracy for crops with complex spectral annual changes due to the limitations in the availability of valid data. In addition, precise land cover information is often unknown or unavailable prior to performing the composite task. Accordingly, it is unnecessary to consider land cover types in OCII to ensure that composite time series should have a consistent interval for all pixels in practical applications.

### 5.3. Uncertainties in OCII

First, accurate cloud and cloud shadow detection is crucial for time series composition. Uncertainty in the cloud mask may introduce bias into the calculation of OCII. The compositing algorithms (e.g. median composition) can reduce the effect of some omitted clouds and cloud shadows on the composited time series. Therefore, decreasing commission error in the cloud mask may improve the performance of OCII. Second, some particular application scenarios may focus more on either PVO or ILC. For example, more dense time series may be required in the applications of land cover change detection or land surface disturbance (e.g. fire) monitoring. Nearly cloud free images during specific crop growing season may be crucial for crop classification. For these objectives, it may increase the weights of ILC or the weights of PVO in the calculation of OCII (i.e. Equation 4). However, the determinations of weights are case dependent and require prior knowledge (e.g. the time scale of disturbance occurrence, or the crop calendar). Third, OCII was tested by using the median and the recently MAX-RNB algorithms to generate the composite value in each interval. The generally consistent experimental results in the assessments of OCII for crop classification suggest the robustness of this proposed index. Fourth, overlapping areas between adjacent swaths often exhibit higher observation frequencies. For these regions, finer sub-areas can be delineated within the overlapping zones. By calculating the OCII using only the pixels within these sub-areas, we can generate vegetation index (VI) time-series data with smaller compositing intervals tailored to these sub-areas. This may enhance the suitability of the data for specific applications within these particular sub-areas.

Considering these uncertainties of determining composite interval, future research may be focus on the following aspects to balance the PVO and ILC in OCII more intricately: To tailor the optimal composite interval index for complex applications, crafting appropriate weights is essential; using OCII with more composite algorithms is theoretically applicable and may be adopted in future studies; With the data-driven property of OCII, it presents an opportunity to generate composite datasets for crop classification, using different satellite sources like MODIS and Landsat, and for analysing more complex agricultural systems, such as smaller, fragmented crop fields.

## 6. Conclusions

Raw optical time-series data are usually incomplete and inconsistent across areas due to cloud contamination. The initial and crucial step in utilizing this data for time-series applications is to generate composite time series with an equal and uniform time interval. Unfortunately, the current practice of determining composite intervals is often based on empirical knowledge without specific algorithms or indicators. This study addresses this critical research gap by introducing an OCII to produce the composite time series of remote sensing images. The OCII considers the balance between positive aspect and negative aspect. In our case studies based on Sentinel-2 composite time series, OCII determines the optimal composite interval as the time interval exhibiting the highest OCII value based on different data availability for a given study region, which are 16-day for Yili site (with 37.56% cloud cover), 25-day for Iowa site (with 56.37% cloud cover), and 30-day for Sichuan site (with 82.11% cloud cover). Quantitatively assessments in our cases show that the composite time series generated based on the OCII-derived composite interval can generate relatively high crop classification accuracy at both clear and cloudy testing sites; the composite intervals selected by OCII can provide a classification accuracy improvement of at least 2.8% and up to 10.2% compared to either smaller or larger composite intervals. The OCII offers a simple form, with its calculation relying solely on the data quality layer. The selection of an appropriate composite interval for producing remote sensing time series is an ongoing challenge in the research community. We expect that the proposed OCII can be a useful tool for users working with remote sensing time-series data.

## Disclosure statement

No potential conflict of interest was reported by the author(s).

## Data availability statement

The data that support the findings of this study are available from the corresponding author and the first author upon reasonable request.

## Additional information

### Funding

This study is supported by the National Key Research and Development Program of Xizang autonomous region \[XZ202201ZY0008N\]; National Natural Science Foundation of China \[32401689, 42271379\]; Sichuan Science and Technology Program \[2025YFHZ0228\].

## References (36 total, showing 36)

1. Boryan, C., Z. Yang, R. Mueller, and M. Craig. 2011. “Monitoring US Agriculture: The US Department of Agriculture, National Agricultural Statistics Service, Cropland Data Layer Program.” *Geocarto International* 26 (5): 341–358. https://doi.org/10.1080/10106049.2011.562309. [DOI](https://doi.org/10.1080/10106049.2011.562309)

2. Chen, J., P. Jönsson, M. Tamura, Z. Gu, B. Matsushita, and L. Eklundh. 2004. “A Simple Method for Reconstructing a High-Quality NDVI Time-Series Data Set Based on the Savitzky–Golay Filter.” *Remote Sensing of Environment* 91 (3–4): 332–344. https://doi.org/10.1016/j.rse.2004.03.014. [DOI](https://doi.org/10.1016/j.rse.2004.03.014)

3. Chen, Y., R. Y. Cao, J. Chen, L. Liu, and B. Matsushita. 2021. “A Practical Approach to Reconstruct High-Quality Landsat NDVI Time-Series Data by Gap Filling and the Savitzky–Golay Filter.” *ISPRS Journal of Photogrammetry and Remote Sensing* 180:174–190. https://doi.org/10.1016/j.isprsjprs.2021.08.015. [DOI](https://doi.org/10.1016/j.isprsjprs.2021.08.015)

4. Congalton, R. G. 2018. “Landsat’s Enduring Legacy: Pioneering Global Land Observations from Space.” *Photogrammetric Engineering & Remote Sensing* 84 (1): 9–10. https://doi.org/10.14358/PERS.84.1.9. [DOI](https://doi.org/10.14358/pers.84.1.9)

5. Didan, K., A. B. Munoz, R. Solano, and A. Huete. 2015. “MODIS Vegetation Index user’s Guide (MOD13 Series).” *University of Arizona: Vegetation Index and Phenology Lab* 35:2–33.

6. Dong, J., Y. Fu, J. Wang, H. Tian, S. Fu, Z. Niu, and W. Han. 2020. “Early-Season Mapping of Winter Wheat in China Based on Landsat and Sentinel Images.” *Earth System Science Data* 12 (4): 3081–3095. https://doi.org/10.5194/essd-12-3081-2020. [DOI](https://doi.org/10.5194/essd-12-3081-2020)

7. Drusch, M., U. Del Bello, S. Carlier, O. Colin, V. Fernandez, F. Gascon, B. Hoersch, et al. 2012. “Sentinel-2: Esa’s Optical high-Resolution Mission for GMES Operational Services.” *Remote Sensing of Environment* 120:25–36. https://doi.org/10.1016/j.rse.2011.11.026. [DOI](https://doi.org/10.1016/j.rse.2011.11.026)

8. Feyisa, G. L., L. K. Palao, A. Nelson, M. K. Gumma, A. Paliwal, K. T. Win, K. H. Nge, et al. 2020. “Characterizing and Mapping Cropping Patterns in a Complex Agro-Ecosystem: An Iterative Participatory Mapping Procedure Using Machine Learning Algorithms and MODIS Vegetation Indices.” *Computers and Electronics in Agriculture* 175:105595. https://doi.org/10.1016/j.compag.2020.105595. [DOI](https://doi.org/10.1016/j.compag.2020.105595)

9. Francini, S., T. Hermosilla, N. C. Coops, M. A. Wulder, J. C. White, and G. Chirici. 2023. “An Assessment Approach for Pixel-Based Image Composites.” *ISPRS Journal of Photogrammetry and Remote Sensing* 202:1–12. https://doi.org/10.1016/j.isprsjprs.2023.06.002. [DOI](https://doi.org/10.1016/j.isprsjprs.2023.06.002)

10. Friedl, M. A., D. K. McIver, J. C. F. Hodges, X. Y. Zhang, D. Muchoney, A. H. Strahler, C. E. Woodcock, et al. 2002. “Global Land Cover Mapping from MODIS: Algorithms and Early Results.” *Remote Sensing of Environment* 83 (1–2): 287–302. https://doi.org/10.1016/S0034-4257(02)00078-0. [DOI](https://doi.org/10.1016/s0034-4257(02)00078-0)

11. Fuster, B., J. Sánchez-Zapero, F. Camacho, V. García-Santos, A. Verger, R. Lacaze, M. Weiss, et al. 2020. “Quality Assessment of proba-V LAI, fapar and fcover Collection 300 M Products of Copernicus Global Land Service.” *Remote Sensing* 12 (6): 1017. https://doi.org/10.3390/rs12061017. [DOI](https://doi.org/10.3390/rs12061017)

12. Griffiths, P., C. Nendel, and P. Hostert. 2019. “Intra-Annual Reflectance Composites from Sentinel-2 and Landsat for National-Scale Crop and Land Cover Mapping.” *Remote Sensing of Environment* 220:135–151. https://doi.org/10.1016/j.rse.2018.10.031. [DOI](https://doi.org/10.1016/j.rse.2018.10.031)

13. Holben, B. N. 1986. “Characteristics of Maximum-Value Composite Images from Temporal AVHRR Data.” *International Journal of Remote Sensing* 7 (11): 1417–1434. [DOI](https://doi.org/10.1080/01431168608948945)

14. Kovalskyy, V., and D. P. Roy. 2013. “The Global Availability of Landsat 5 TM and Landsat 7 ETM+ Land Surface Observations and Implications for Global 30 M Landsat Data Product Generation.” *Remote Sensing of Environment* 130:280–293. https://doi.org/10.1016/j.rse.2012.12.003. [DOI](https://doi.org/10.1016/j.rse.2012.12.003)

15. Lark, T. J., I. H. Schelly, and H. K. Gibbs. 2021. “Accuracy, bias, and Improvements in Mapping Crops and Cropland Across the United States Using the USDA Cropland Data Layer.” *Remote Sensing* 13 (5): 968. https://doi.org/10.3390/rs13050968. [DOI](https://doi.org/10.3390/rs13050968)

16. Man, C. D., T. T. Nguyen, H. Q. Bui, K. Lasko, and T. N. T. Nguyen. 2018. “Improvement of Land-Cover Classification Over Frequently Cloud-Covered Areas Using Landsat 8 Time-Series Composites and an Ensemble of Supervised Classifiers.” *International Journal of Remote Sensing* 39 (4): 1243–1255. https://doi.org/10.1080/01431161.2017.1399477. [DOI](https://doi.org/10.1080/01431161.2017.1399477)

17. Ortega, P., G. Martin, A. Fernandez, M. Ladoux, and A. García. 1991. “A New Functional Form for Estimating Lorenz Curves.” *Review of Income and Wealth* 37 (4): 447–452. https://doi.org/10.1111/j.1475-4991.1991.tb00383.x. [DOI](https://doi.org/10.1111/j.1475-4991.1991.tb00383.x)

18. Potapov, P., S. Turubanova, and M. C. Hansen. 2011. “Regional-Scale Boreal Forest Cover and Change Mapping Using Landsat Data Composites for European Russia.” *Remote Sensing of Environment* 115 (2): 548–561. https://doi.org/10.1016/j.rse.2010.10.001. [DOI](https://doi.org/10.1016/j.rse.2010.10.001)

19. Qiu, S., Z. Zhu, P. Olofsson, C. E. Woodcock, and S. Jin. 2023. “Evaluation of Landsat Image Compositing Algorithms.” *Remote Sensing of Environment* 285:113375. https://doi.org/10.1016/j.rse.2022.113375. [DOI](https://doi.org/10.1016/j.rse.2022.113375)

20. Roy, D. P., and L. Yan. 2020. “Robust Landsat-Based Crop Time Series Modelling.” *Remote Sensing of Environment* 238:110810. https://doi.org/10.1016/j.rse.2018.06.038. [DOI](https://doi.org/10.1016/j.rse.2018.06.038)

21. Santos, L. A., K. R. Ferreira, G. Camara, M. C. A. Picoli, and R. E. Simoes. 2021. “Quality Control and Class Noise Reduction of Satellite Image Time Series.” *ISPRS Journal of Photogrammetry and Remote Sensing* 177:75–88. https://doi.org/10.1016/j.isprsjprs.2021.04.014. [DOI](https://doi.org/10.1016/j.isprsjprs.2021.04.014)

22. Skakun, S., J. Wevers, C. Brockmann, G. Doxani, M. Aleksandrov, M. Batič, D. Frantz, et al. 2022. “Cloud Mask Intercomparison exercise (CMIX): An Evaluation of Cloud Masking Algorithms for Landsat 8 and Sentinel-2.” *Remote Sensing of Environment* 274:112990. https://doi.org/10.1016/j.rse.2022.112990. [DOI](https://doi.org/10.1016/j.rse.2022.112990)

23. Sudmanns, M., D. Tiede, H. Augustin, and S. Lang. 2020. “Assessing Global Sentinel-2 Coverage Dynamics and Data Availability for Operational Earth Observation (EO) Applications Using the eo-Compass.” *International Journal of Digital Earth* 13 (7): 768–784. https://doi.org/10.1080/17538947.2019.1572799. [DOI](https://doi.org/10.1080/17538947.2019.1572799)

24. Teluguntla, P., P. S. Thenkabail, A. OliphantJ. XiongM. K. GummaR. G. CongaltonK. Yadav, et al. 2018. “A 30-M Landsat-Derived Cropland Extent Product of Australia and China Using Random Forest Machine Learning Algorithm on Google Earth Engine Cloud Computing Platform.” *ISPRS Journal of Photogrammetry and Remote Sensing* 144:325–340. https://doi.org/10.1016/j.isprsjprs.2018.07.017. [DOI](https://doi.org/10.1016/j.isprsjprs.2018.07.017)

25. Tian, J. Q., X. L. Zhu, J. Chen, C. Wang, M. Shen, W. Yang, X. Tan, et al. 2021. “Improving the Accuracy of Spring Phenology Detection by Optimally Smoothing Satellite Vegetation Index Time Series Based on Local Cloud Frequency.” *ISPRS Journal of Photogrammetry and Remote Sensing* 180:29–44. https://doi.org/10.1016/j.isprsjprs.2021.08.003. [DOI](https://doi.org/10.1016/j.isprsjprs.2021.08.003)

26. Tucker, C. J., J. E. Pinzon, M. E. Brown, D. A. Slayback, E. W. Pak, R. Mahoney, E. F. Vermote, et al. 2005. “An Extended AVHRR 8‐Km NDVI Dataset Compatible with MODIS and SPOT Vegetation NDVI Data.” *International Journal of Remote Sensing* 26 (20): 4485–4498. https://doi.org/10.1080/01431160500168686. [DOI](https://doi.org/10.1080/01431160500168686)

27. White, J. C., M. A. Wulder, G. W. Hobart, J. E. Luther, T. Hermosilla, P. Griffiths, N. C. Coops, et al. 2014. “Pixel-Based Image Compositing for Large-Area Dense Time Series Applications and Science.” *Canadian Journal of Remote Sensing* 40 (3): 192–212. https://doi.org/10.1080/07038992.2014.945827. [DOI](https://doi.org/10.1080/07038992.2014.945827)

28. Wilson, A. M., W. Jetz, and M. Loreau. 2016. “Remotely Sensed High-Resolution Global Cloud Dynamics for Predicting Ecosystem and Biodiversity Distributions.” *PLOS Biology* 14 (3): e1002415. https://doi.org/10.1371/journal.pbio.1002415. [DOI](https://doi.org/10.1371/journal.pbio.1002415)

29. Wolfe, R. E., D. P. Roy, and E. Vermote. 1998. “MODIS Land Data Storage, Gridding, and Compositing Methodology: Level 2 Grid.” *IEEE Transactions on Geoscience and Remote Sensing* 36 (4): 1324–1338. https://doi.org/10.1109/36.701082. [DOI](https://doi.org/10.1109/36.701082)

30. Woodcock, C. E., T. R. Loveland, M. Herold, and M. E. Bauer. 2020. “Transitioning from Change Detection to Monitoring with Remote Sensing: A Paradigm Shift.” *Remote Sensing of Environment* 238:111558. https://doi.org/10.1016/j.rse.2019.111558. [DOI](https://doi.org/10.1016/j.rse.2019.111558)

31. Wulder, M. A., J. G. Masek, W. B. Cohen, T. R. Loveland, and C. E. Woodcock. 2012. “Opening the Archive: How Free Data Has Enabled the Science and Monitoring Promise of Landsat.” *Remote Sensing of Environment* 122:2–10. https://doi.org/10.1016/j.rse.2012.01.010. [DOI](https://doi.org/10.1016/j.rse.2012.01.010)

32. Xu, R., Y. Li, A. J. Teuling, L. Zhao, D. V. Spracklen, L. Garcia-Carreras, R. Meier, et al. 2022. “Contrasting Impacts of Forests on Cloud Cover Based on Satellite Observations.” *Nature Communications* 13 (1): 670. https://doi.org/10.1038/s41467-022-28161-7. [DOI](https://doi.org/10.1038/s41467-022-28161-7)

33. You, N., and J. Dong. 2020. “Examining Earliest Identifiable Timing of Crops Using All Available Sentinel 1/2 Imagery and Google Earth Engine.” *ISPRS Journal of Photogrammetry and Remote Sensing* 161:109–123. https://doi.org/10.1016/j.isprsjprs.2020.01.001. [DOI](https://doi.org/10.1016/j.isprsjprs.2020.01.001)

34. Zanaga, D., V. D. Kerchove, and D. Daems. 2022. “ESA worldcover 10m 2021 v200.” *Zenodo*. https://doi.org/10.5281/zenodo.7254221. [DOI](https://doi.org/10.5281/zenodo.7254221)

35. Zang, Y. Z., Y. A. Qiu, X. H. Chen, J. Chen, W. Yang, Y. Liu, L. Peng, et al. 2023. “Mapping Rapeseed in China During 2017-2021 Using Sentinel Data: An Automated Approach Integrating Rule-Based Sample Generation and a One-Class Classifier (rsg-Oc).” *GIScience & Remote Sensing* 60 (1): 2163576. https://doi.org/10.1080/15481603.2022.2163576. [DOI](https://doi.org/10.1080/15481603.2022.2163576)

36. Zhang, Y., C. Woodcock, P. Arévalo, P. Olofsson, X. Tang, R. Stanimirova, E. Bullock, et al. 2022. “A Global Analysis of the Spatial and Temporal Variability of Usable Landsat Observations at the Pixel Scale.” *Remote Sensing, Section on Remote Sensing Time Series Analysis* 3. https://doi.org/10.3389/frsen.2022.894618. [DOI](https://doi.org/10.3389/frsen.2022.894618)
