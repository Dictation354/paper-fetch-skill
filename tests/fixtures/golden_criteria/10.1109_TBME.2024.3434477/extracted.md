---
title: "Paediatric Prosthetic Knee Design: The Technical Requirements of a Swing Phase Control Mechanism Are Correlated With Parameters of Childhood Growth"
authors: "Caitlin E. Edgar, Richard K. Jones, Anthony M. J. Bull"
journal: "IEEE Transactions on Biomedical Engineering"
doi: "10.1109/tbme.2024.3434477"
publication_dates: [{"kind": "unspecified", "value": "December 2024", "source": "ieee:publicationDate"}, {"kind": "unspecified", "value": "2024", "source": "ieee:publicationYear"}]
source: "ieee_html"
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 9647
---

# Paediatric Prosthetic Knee Design: The Technical Requirements of a Swing Phase Control Mechanism Are Correlated With Parameters of Childhood Growth

## Abstract

*Objective*: There is a lack of innovation in affordable prosthetic knee joints for children. One significant reason is the absence of technical requirements which consider the foundation of childhood: growth. This study aims to develop and use a modelling tool to determine the technical requirements throughout childhood growth for one prosthetic knee design feature, a swing phase control mechanism (SPCM). *Methods:* 3D gait data of 31 non-disabled children across a range of physical maturities were analyzed. For each participant 2 models were created from a validated paediatric non-disabled musculoskeletal model. The model was first linearly scaled, then a corresponding unilateral right knee-disarticulation amputation model produced by removing segments below the knee and replacing with prosthetic componentry. Long established low-cost prosthetic componentry and a novel polycentric knee were implemented. For each participant, inverse dynamics were conducted and the SPCM torque requirements defined. *Results:* Prosthetic knee SPCM torque requirements were significantly less than the non-disabled knee to emulate non-disabled gait at free speed: 17.9% (± 10.2) and 66.3% (± 17.0) reduction in maximum extension and flexion torque, respectively. Maximum knee extension torque showed the strongest negative correlation with intact body mass (ρ = −0.6251) whereas flexion torque showed the strongest correlation with height (ρ = 0.6611). Corresponding linear regression fits produced RMSE of 1.91and 1.73 Nm, respectively. Results were also determined for slow and fast speeds. *Conclusion:* The torque requirements of an affordable paediatric prosthetic knee SPCM are defined and found to strongly correlate with parameters of childhood growth (body mass, height, and age). *Significance:* Current results recommend low-cost paediatric prosthetic SPCM designs can be tailored to accommodate growth. The creation of musculoskeletal models facilitate multiple future studies.

## I. Introduction

Children in low resourced environments (LREs) such as conflict and post-conflict zones and low to middle income countries have limited access to appropriate prosthetic devices to return functionality after limb loss \[1\]. This is especially pertinent for children with above knee amputation who require a prosthetic knee joint at as early an age as possible to allow for successful adoption of appropriate gait patterns \[2\]. In these LREs the most widely available device is the polypropylene technology delivered by the International Committee of the Red Cross (ICRC) \[3\], \[4\]. Although this technology is currently providing an effective basic solution to these children, the device was designed in the previous century and lacks features that are now deemed essential in mechanical prosthetic knee joints for successful non-disabled gait replication. These essential features include a swing phase control mechanism (SPCM).

An SPCM is a feature of the knee which acts during the swing phase of the walking gait cycle to ensure full extension on heel strike and an appropriate swing time. This allows the child user to trust that their prosthetic foot will be in the correct stable position before taking their next step. Without this feature, heel strike in early stance may occur at knee flexion angles outside the zone of stability of the knee resulting in the limb buckling beneath the child. Stance phase forms an important section of the gait cycle in which stability and control are critical. An SPCM can help to set up the prosthetic limb system such that the leg is in the correct angular positions to accept bodyweight during early stance. An SPCM can range from the inclusion of simple extension assist through a mechanical spring to damping using a pneumatic or friction-based system \[5\]. Extension assist allows the user to achieve an appropriate walking speed and physiological gait pattern through providing an extension torque during early swing. In this way the child need not wait for the leg to swing through due to gravity like a simple pendulum. A damping flexion torque towards the end of swing ensures the terminal swing impact is not too strong preventing a sudden jolting force as well as reducing the noise of impact \[6\]. A lack of an SPCM has been shown to result in asymmetric loading on the residual limb and increased metabolic energy demand \[5\]. Considering that these children will be using prosthetic devices for decades to come, preventing early asymmetric joint overload is essential to their continued healthy growth and the mitigation of secondary musculoskeletal complications \[7\], \[8\], \[9\].

Novel SPCM design solutions are required for this cohort but one major challenge hampering design innovation in this area is a lack of clearly defined technical requirements. Characterizing the design feature into a quantifiable measure, in this case the torques or moments required from the prosthetic knee joint during swing phase, will allow low-cost design innovation to follow. No published work has aimed to completely define this set of technical specifications for a single paediatric prosthetic knee design. As such it is additionally unclear how devices currently available on the global market have been designed or evaluated effectively. It is evident that plugging this knowledge gap will not only aid in low-cost innovation of one design but provide standardization and improvement for all future paediatric prosthetic knees across global markets. It must be recognized that there is a lack of business incentive to meet the needs of this comparably small cohort. Therefore, ensuring that all innovation is driven towards the same goals through clear technical specifications is critical.

It is not known if the specifications for a paediatric prosthetic knee joint torque solution should simply replicate non-disabled knee joint torque output. This is due to differing segment inertial parameters resulting in different kinetics as well as other prosthetic constraints such as a fixed ankle. Although, previous work from direct kinetic analysis of adult amputee gait and computational simulations targeting adult non-disabled gait with prosthetic componentry have shown this to be true, it is yet to be shown for the paediatric cohort \[10\], \[11\]. As current prosthetic designs seek to emulate non-disabled gait patterns, it would be appropriate to investigate this by targeting non-disabled gait patterns with prosthetic componentry to obtain knee joint torque in the swing phase. These results could then be used to quantify the torque requirements for a prosthetic knee to replicate non-disabled kinematics \[12\], \[13\].

One important consideration for this cohort is that childhood is defined by growth and development. This impacts prosthetic knee design as early as the surgical procedure when disarticulation amputation is preferred to maintain the distal growth plates and thus the future growth potential of the child \[14\]. As such, prosthetic knee designs that are suitable for knee-disarticulation (KD) amputation are essential for the paediatric population. Yet, few prosthetic knees are designed specifically with this amputation level in mind and the paediatric cohort is rarely the focus of research which inhibits the preferential surgical choice of this level \[15\], \[14\]. Data on the prevalence of KD in the paediatric population is sparse and inconsistent with example estimates ranging from 4.7% in the recent Türkiye earthquake \[16\] to 28% in an American single center retrospective sample \[17\]. Yet recognizing the benefits of disarticulation amputation versus above knee amputation to the physical growth of the child, this work has focused on the KD level.

However, the impact of other aspects due to growth on prosthetic design remains unknown. It has not been defined how growth and development relates to the specification and design of SPCMs in prosthetic knees. It is known that physical growth produces many of the changes in the non-disabled gait cycle apparent throughout childhood, from spatiotemporal changes to kinetic changes \[18\]. \[19\] have shown the mean cadence of children at different ages to change significantly from age 3-4yrs to age 9+ yrs and this also includes a change in knee extension torque with age \[19\], \[20\]. A few factors are at play in these changes: physical growth and the resulting anthropometric changes, muscle volume adaptations and subsequent loading of the developing bones \[21\] and finally, maturation of control pathways as the child develops increased motor control. However, motor control maturation occurs early on in childhood with physical growth continuing to impact until physical maturity is achieved \[18\].

This study hypothesizes that differing kinetics will be required from a prosthetic knee joint compared to a physiological knee joint for the accurate emulation of non-disabled gait \[10\]. This is due to the differences in body segment inertial properties (BSIPs) of prosthetic limbs and physiological limbs. The second hypothesis is that the torque required from the prosthetic knee to emulate non-disabled gait will change throughout childhood growth and that these changes are correlated to physical and maturational parameters of growth such as height, age, and body mass. If proven, these parameters of growth may be used to predict the torque requirements of an SPCM for a paediatric prosthetic knee joint.

To address the above hypotheses, a modelling methodology can be utilized. Modelling in the field of prosthetic design and innovation has been evidenced as an effective method if the user and prosthetic componentry are accurately defined \[22\], \[23\]. Additionally, where data collection for this cohort is sparse and challenging it provides an efficient method to begin quantification of the SPCM \[24\]. An inverse dynamics model has been produced previously to aid in the understanding of an adult SPCM design to best emulate non-disabled gait \[10\]. This showed that altering the prosthetic mass and center of mass (COM) had a significant effect on the torque values. However, they did not consider compounding changes due to maturation such as cadence \[25\], nor does it use exact prosthetic component inertial properties. This negates the results for use in direct design specifications. Furse et al. determined the torque curve produced by an adult hydraulic prosthetic knee to optimize an equivalent low-cost solution but did not consider growth and could not do so without collecting data from many paediatric hydraulic knee configurations \[5\]. The production of an inverse dynamics model representing a child with KD amputation and low-cost prosthetic componentry will enable the use of a target movement pattern of paediatric non-disabled gait whilst considering prosthetic componentry anthropometrics such as mass, COM, and moment of inertia (MOI).

The aim of this study is twofold. First to develop a novel inverse dynamics model of a child with KD. Second to utilize this model to determine the technical specifications of the prosthetic knee swing phase torque required to best emulate non-disabled gait kinematics throughout growth.

## II. Materials and Methods

### A. Non-Disabled Gait Data

3D gait data of typically developing children was required to form the target gait pattern for the KD prosthetic model to emulate. Datasets of 31 children walking across level ground were sourced from two existing datasets. Datasets formed a range of ages and maturities to ensure hypothesis 2 regarding the impact of growth could be assessed. 10 were sourced from the University of Salford and ethical approval for secondary data access was granted by Imperial College London Ethics Committee. Data at Salford were collected using a 13 camera Qualisys Oqus motion capture system with 4 AMTI BP400600 force plates. 133 gait trials were transferred for analysis along with a static trial for each participant \[26\]. Post processing of marker data was conducted on Qualisys Track Manager using a fourth order Butterworth filter at 6 Hz \[27\]. 21 datasets were sourced from an opensource dataset from Lencioni et al. \[28\]. These were collected using a 9 camera SMART motion capture system and 2 Kistler force plates. Post processing in the original study used fifth order Butterworth filter at 6 Hz on the marker data. 276 gait trials were downloaded for data analysis along with a static trial for each participant. Marker locations for the lower limbs used in the two datasets are shown in Fig. 1. The demographics of the datasets are shown in Table I. Both datasets included a wide range of heights, body masses, and ages, where range is presented to show the spread across childhood maturity rather than the mean and standard deviation (SD).

![Figure 1](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar1-3434477-large.gif)

**Fig. 1.**

The lower limb retroreflective motion capture markers used in the two gait databases of typically developing children. Red markers show anatomical landmark markers, green markers show segment cluster markers. Skeleton figures edited from another source ([https://pixabay.com/vectors/skeleton-human-skeletal-anatomy-41548/](https://pixabay.com/vectors/skeleton-human-skeletal-anatomy-41548/), [https://pixabay.com/vectors/skeleton-human-skeletal-anatomy-41550/](https://pixabay.com/vectors/skeleton-human-skeletal-anatomy-41550/) (a) the marker set used in the Salford data collection. (b) The marker set used in the Lencioni data collection \[27\].

**TABLE I** Participant Demographics Showing Median Value and the Range for Both Paediatric Non-Disabled Gait Datasets

![Table I](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar.t1-3434477-large.gif)

### B. Model Creation and Prosthetic Joint Definition

OpenSim 4.3 was chosen as the modelling platform due to its ease of modularity and the ability to edit existing models \[29\]. A literature search to identify opensource non-disabled base models that could be modified to represent the geometry and prosthetic componentry of a child with KD amputation returned 6 possible models built on OpenSim \[30\], \[31\], \[32\]. Only 2 aimed to represent the lower-limb musculoskeletal geometry of children and only the ‘Generic Juvenile Lower Limb Model’ was produced using subject specific MRI data whereas the other was scaled from adult geometry \[33\], \[34\]. Using adult cadaver based BSIPs is significantly incorrect when applied to the paediatric population, so paediatric specific geometry is required \[35\].

The ‘Generic Juvenile Model’ was then linearly scaled using the static motion capture data for each participant resulting in 31 non-disabled models representing each of the participants. Each scaling was analyzed using the standard protocol suggested by the OpenSim documentation \[36\]. All scaling errors were within the accepted OpenSim range of &lt;1 cm RMS and &lt;2 cm maximum marker error.

The non-disabled model for each participant was then altered to represent a unilateral right KD amputation with typical low-cost prosthetic componentry and a novel polycentric knee joint axis (Fig. 2). The physiological segments on the right side of the body below the femur were removed, namely the shank and foot \[32\]. The mass properties of the residual and intact limbs were unaltered from the non-disabled child, thus potential post-amputation muscular atrophy and hypertrophy was not accounted for. However, the choice of KD amputation level permitted reduced assumptions in the length of the femur used in the simulation as the full femur length is maintained with KD.

![Figure 2](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar2-3434477-large.gif)

**Fig. 2.**

The two types of models built on OpenSim and used in the inverse dynamics process to identify the difference in the kinetics required to emulate a target non-disabled movement. The non-disabled paediatric model (left) was scaled from Hainisch et al. ‘Generic Juvenile Lower Limb Model’ \[33\]. The equivalent knee-disarticulation prosthetic model (right) was created for this work using low-cost componentry including a polypropylene socket, SACH foot and a novel prosthetic knee. These two models were created for each of the 31 non-disabled paediatric gait datasets available resulting in a total of 62 models.

The distal segments were replaced with prosthetic bodies, namely a polycentric knee, typical shank pylon, prosthetic Solid Ankle Cushion Heel (SACH) foot and a polypropylene socket. All componentry was chosen to represent typical low-cost componentry available globally. It was important to be accurate in defining these bodies and therefore one set of componentry was chosen and maintained throughout simulations. The knee joint represented a novel polycentric mechanical knee design in which loading does not occur through the links during stance. The knee axis was defined using a spline function on OpenSim to allow for the typical vertical and horizontal translations present in a polycentric knee. The SACH ankle was locked to represent the lack of ankle joint motion in the typically available polypropylene technology \[3\]. A polypropylene socket was chosen to interface with the residual limb as is typically used in LREs. The interface was modelled as a rigidly fixed joint. The prosthetic model had 11 body segments compared to the non-disabled 12. The result was an non-disabled model and a KD model for each participant for which motion capture was available, producing 62 models.

Care was taken to reduce the number of assumptions in the KD model creation by following some of the principles laid out by Hicks et al. \[37\]. Previous prosthetic models have made significant assumptions such as inaccurate representation of BSIPs and prosthetic joint definitions \[38\]. BSIPs are related to both the geometry and the material properties of the prosthetic componentry used. Inaccurate BSIPs significantly affects the results of inverse dynamics with the greatest impact during swing \[32\], \[39\]. This was mitigated in this study by accurately defining the prosthetic inertial properties and joint definitions of the chosen low-cost componentry.

### C. Prosthetic Inertial Properties

The BSIPs of the componentry were determined experimentally \[40\]. A reaction board technique was used to determine the COM of each separate component (Fig. 3).

![Figure 3](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar3-3434477-large.gif)

**Fig. 3.**

The reaction board methodology employed to determine the center of mass of the prosthetic componentry used in the Openism paediatric knee-disarticulation mode (reproduced with permission from Toderita, 2022 \[41\].

OpenSim requires the MOI about the COM for each body. To determine the MOI for atypical shapes, an oscillation technique can be employed. This was used for the prosthetic feet, where the MOI about the axis (I<sub>axis</sub>) is related to its period of oscillation (τ) about that axis [(1)](https://ieeexplore.ieee.org/rest/document/10612240/?logAccess=true#deqn1), where mass of the total oscillating system (m) and the distance from the oscillation axis to the COM (d) are known.

$$
\begin{equation*}
{{I}_{axis}} = {{\left( {\frac{\tau }{{2\pi }}} \right)}^2}\ mgd \tag{1}
\end{equation*}
$$

A swing tester machine provided a minimal friction bearing about which the prosthetic componentry was oscillated. Each component's period was determined using a digital video camera (GoPro, 720p,120 FPS) to film the oscillation \[42\]. The software Kinovea (version 0.9.5, KiNOVEA) was used to analyze the film and determine the oscillation period. The parallel axis theorem determined the MOI about the COM (I<sub>COM</sub>) using the mass of the feet (m) [(2)](https://ieeexplore.ieee.org/rest/document/10612240/?logAccess=true#deqn2).

$$
\begin{equation*}
{{I}_{axis}} = \ {{I}_{COM}} + m{{d}^2} \tag{2}
\end{equation*}
$$

### D. Inverse Kinematics and Dynamics

Inverse kinematics (IK) followed by inverse dynamics (ID) was conducted for each motion capture trial that was available for each participant. OpenSim IK involves minimization of the sum of weighted squared errors of marker positions to find the pose that has the least error from the input marker coordinates \[43\]. OpenSim suggests an IK RMS error of &lt;2 cm and a maximum error of 2-4 cm is acceptable. All trials were checked to ensure errors were within this range. IK and ID were conducted first on the non-disabled model to give the non-disabled solution. Then IK and ID were conducted on the KD model using the same input motion capture data to provide the closest prosthetic kinematics to the non-disabled motion with the added restriction of no movement at the ankle. The torque requirements for both the non-disabled knee and prosthetic knee joint to emulate non-disabled gait were derived from the non-disabled and KD model ID solution, respectively.

### E. Statistics

To account for the confounding factor of differing walking speeds in the original motion capture collection, the kinetic results from both models were reported for 3 speeds. Each motion capture trial from each dataset was assigned to one of 3 walking speed categories: slow (&lt;1.2 ms<sup>-1</sup>), free (1.2–1.5 ms<sup>-1</sup>), or fast (&gt;1.5 ms<sup>-1</sup>). The categories were derived from work by Lythgo et al. who reported slow, self-selected, and fast walking speeds for age groups from 5.7 years to young adults \[25\]. An average torque was produced across the trials for each participant in each speed category where data was available.

To show the effect of the modelling approach, including locking the ankle joint in the KD prosthetic model, the cross subject mean trajectories of the hip and knee kinematics during swing were determined for both the non-disabled and KD solutions. These were plotted together to identify similarities and differences. Statistical parametric mapping with a one-way analysis of variance (ANOVA) was used to determine if any significant differences between the solutions existed with the significance level set at α = 0.05 \[44\].

To address hypothesis 1 and compare how the prosthetic solution varied from the non-disabled solution, cross subject mean trajectories of right knee torque during swing phase were determined for both non-disabled and KD solutions. These were plotted for the swing phase, which is the portion of gait relevant to the SPCM. Statistical parametric mapping with the same one-way ANOVA was used to test the hypothesis that there is a significant difference between non-disabled and KD torque.

To test the second hypothesis that knee torque is correlated to parameters of growth, Spearman's rank correlation coefficient and linear regression models were determined for the maximum extension and flexion torque against height, intact body mass, and age. Intact body mass was defined as the body mass of the child without the prosthesis. The linear regression model was first used to determine if there were any outliers in the datasets by analyzing the standardized residuals of the model fit and the Cook's Distance \[45\]. If the standardized residual of any data point was greater than or equal to 3.29 or −3.29, that observation may be an outlier and should be considered for alteration or deletion before further statistical analysis \[45\]. Additionally, if the Cook's Distance is greater than 1, the influence of the outlier can be said to be large so alteration or deletion of the datapoint should be considered. Following the potential removal of outliers, Spearman's rank correlation coefficient was determined for each comparison to show whether the second hypothesis (correlation between required torque and growth parameters) was correct. A strong correlation is defined as greater than 0.5 or less than −0.5 \[46\]. Finally, the equation of the line of best fit from the linear regression model was determined along with the root mean square error (RMSE) in the model and the R<sup>2</sup> value. The latter two were used to determine the predictive strength of the growth parameter for the torque required for other children with access to the same prosthetic componentry.

## III. Results

### A. Modelling Method: Knee-Disarticulation and Non-Disabled Model Kinematics

The modelling approach of locking the ankle joint resulted in zero plantar or dorsiflexion in the KD right ankle as well as small but statistically significant changes in the knee joint and hip joint flexion angles throughout gait. The knee- disarticulation kinematics continued to emulate the non-disabled kinematics (Fig. 4).

![Figure 4](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar4-3434477-large.gif)

**Fig. 4.**

Comparison of the cross subject mean swing phase kinematic solutions between the non-disabled (black) and knee-disarticulation (blue) OpenSim models throughout the gait cycle. Bold lines show the mean with the SD shown as lighter shading. (a) The right hip swing phase kinematic solution for both models across subjects (b) The right knee swing phase kinematic solutions for both models across subjects.

### B. Hypothesis 1: Non-Disabled Solution vs. Knee-Disarticulation Solution Right Knee Torque

The knee torque required by the SPCM for the KD model to emulate non-disabled gait was statistically significantly lower than the torque produced by the non-disabled participants for the swing phase (Fig. 5). This was true across free and fast walking speeds. For slow speed, only flexion torque was statistically significantly lower for KD. The maximum extension torque was reduced by 6.74% (± 18.9), 17.9% (± 10.2), 25.8% (± 9.15) at slow, free, and fast speeds, respectively. The maximum flexion torque was reduced by 69.4% (± 26.8), 66.3% (± 17.0), 61.8% (± 9.30) at slow, free, and fast speeds, respectively.

![Figure 5](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar5-3434477-large.gif)

**Fig. 5.**

(Left) Comparison of the cross subject mean right knee torque during swing phase from the non-disabled solution (black) and the knee-disarticulation (blue) prosthetic solution for the combined database. The solid line shows the cross subject mean and the shading shows the SD. (Right) the corresponding statistical parametric mapping during swing phase using a one-way ANOVA to determine where there is a significant difference between the solutions. Significance is set at a level of α = 0.05. Panels: (Top) slow speed; (middle) free speed; (bottom) fast speed.

### C. Hypotheses 2: The Interplay of Growth and the Torque Specifications

The torque required from the prosthetic knee joint differed across participants at different stages of physical growth. The linear regression models showed no outliers across the population. Maximum flexion and extension torque showed strong correlation with one or more parameters of growth at all speeds except maximum extension torque at slow speed. (Table II). The sign of correlation reflects the direction and not the magnitude. Scatter plots of the strongest correlation at free speed for maximum extension and flexion torques are shown in Fig. 6. with the linear regression line of best fit and the 95% confidence bounds. These plots show the range of torque required to cover an expected paediatric population. The equation of the line of best fit for each is shown in Table III along with the RMSE and the R<sup>2</sup> value of the fit.

**TABLE II** Spearman's Rank Correlation Analysis of the Maximum Torques Required From a Paediatric Knee-Disarticulation Prosthetic Knee Swing Phase Control Mechanism With Three Parameters of Growth (Age, Height, and Intact Body Mass). The Results Are Split by Walking Speed. The Strongest Correlations Are Shown in Bold

![Table II](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar.t2-3434477-large.gif)

![Figure 6](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar6-3434477-large.gif)

**Fig. 6.**

Scatter plots showing the linear regression line of best fit for the strongest correlations between growth parameters and the maximum torque required from a paediatric knee disarticulation prosthetic knee joint. The results are shown for free speed. Both graphs show the data points (blue), line of best fit (bold red) and the 95% confidence bounds (dashed red) for each fit. (a) The strongest correlation for the maximum extension torque at free speed is with intact body mass. The linear regression fit is shown. (b) The strongest correlation for the maximum flexion torque at free speed is with intact height. The linear regression fit is shown.

**TABLE III** The Equation of the Linear Line of Best Fit Is Given for Each Comparison Between the Three Growth Parameters (Age, Height, and Intact Body Mass) With Maximum Extension and Flexion Torque From a Paediatric Knee-Disarticulation Prosthetic Knee. The Results Are Split by Walking Speed. The RMSE for the Fit Is Provided Alongside the R2 Value. The Fits With the Smallest Errors Are Shown in Bold

![Table III](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10/10762826/10612240/edgar.t3-3434477-large.gif)

## IV. Discussion

The field lacked any toolsets to begin research with this unique cohort, and the starting point was almost unknown with no current specifications for paediatric prosthetic knee SPCM mechanisms available. Thus, the methodology utilized a novel inverse dynamics model of a child with knee-disarticulation amputation and low-cost prosthetic componentry. This is the first time this approach has been taken in the field of technical specification for paediatric prosthetic knee design and forms a key starting point from which multiple design specifications can be drawn. The model utilized will be widely available on OpenSim following further gait analysis work with children with limb loss.

The demographics of the participants covered a wide range of heights, masses, and ages which allowed for effective analysis of how SPCM requirements relate to anthropometric and maturational changes expected during childhood growth. This was essential in analyzing hypothesis 2. The broad demographics allowed the results to be sufficiently generalized across a paediatric population.

The kinematic solutions were statistically significantly different between the non-disabled and KD solution due to the prosthetic joint definitions required to represent prosthetic componentry. However, the kinematics remained sufficiently similar enough to be said to have emulated non-disabled gait. It is indeed an assumption that prosthetic design should seek to allow non-disabled gait replication or that it will be fully achievable to do so. However, it is a useful first method to employ when little is known about the ideal design for paediatric prosthetic knees. Future work with forward dynamics (FD) simulations and greater definition of prosthetic componentry (foot roll over shape and potential socket pistoning/rotation) will allow improvements upon these initial results. FD can account for the lack of ankle propulsion available with the SACH foot using passive components. This will give greater insight with specific knowledge on the timing of the torque requirement in the gait cycle.

Analysis of the non-disabled solution with the KD confirmed the first hypothesis. The SPCM torque requirement of the prosthetic knee joint is significantly reduced compared with the non-disabled solution when emulating non-disabled gait. As anticipated, the inertial properties of the prosthetic limb and fixing the ankle joint impacted the knee joint torque required to emulate the ideal non-disabled kinematics. This confirms for the first time that the requirements of a prosthetic knee joint for children are not a direct replication of the torque output during paediatric non-disabled gait. This negates the direct use of published non-disabled kinetic values in paediatric knee prosthetic design. The field requires opensource 3D gait datasets of children with limb loss to accelerate design innovation. However, it is encouraging that the torque required from a low-cost solution is reduced compared with the non-disabled as it allows for less challenging design requirements for the prosthetic knee. Future work should include gait data from children with KD who utilize low-cost componentry to verify this hypothesis.

The quantified percentage decrease in maximum extension and flexion torque from the non-disabled solution to the KD showed a larger decrease in flexion torque than the extension torque. It can therefore be extrapolated that the impact of the altered BSIPs was greater on the maximum flexion torque than on the extension torque. This finding is mirrored in the visualized results of the adult study by Narang et al. \[10\]. Relating this to physical design attributes, the BSIPs have a greater impact on the damping coefficient of the prosthetic knee joint than the extension assist system.

Hypothesis 2 was confirmed and for the first time the design parameters of paediatric prosthetic knee SPCMs were shown to strongly correlate with parameters of growth (Table II). Given that the technical specifications of paediatric prosthetic knees change with growth, the current industry approach of a single low-cost prosthetic solution for all of childhood is inappropriate and requires attention. It was shown that the maximum prosthetic knee extension torque strongly correlated with all parameters of growth at fast speed and all except age at free speed. The strongest correlation was seen with height and intact body mass at fast and free speed, respectively. Intact body mass was defined as the physiological mass of the child with limb loss without their prosthetic. This was used for the correlation as it is a quantifiable measure which is easy to determine clinically. This is also true of height. No strong correlation was seen for slow speed. However, this poses a reduced challenge when utilizing the results for design given one aim of an SPCM is to enable faster walking speeds. As such, the utility of an SPCM at slow speeds is limited. In contrast, the strongest correlations are shown for fast speed which is clearly beneficial to the SPCMs utility in enabling increased walking speed.

The maximum flexion torque correlates strongly with one or more parameters of growth at all speeds. The strongest correlation was shown for height and intact body mass at free and fast speeds, respectively. The correlation for maximum flexion torque with growth parameters was stronger than for maximum extension torque. The definition of these correlations is a first step in the quantification of the impact of growth on one aspect of paediatric prosthetic design.

Further analysis using a linear regression model showed the predictive strength of the fits for each growth parameter in Table III. The equations of these lines of best fit can be used to predict the torque required for an SPCM for a specific child given their parameters of growth. Fits are available for all 3 categories of walking speed. Many systems are currently set up to only allow one walking speed and therefore inhibit the child from integrating fully with other children during play. Design innovation to address this can now follow.

A stronger prediction is possible for the flexion torque than the extension torque with reduced RMSE error visible in all fits. Interestingly, at free speed, age shows a better fit with maximum flexion torque than the strongest correlated parameter height. Despite this it is still suggested to use height for predictions of flexion torque using the respective line of best fit as it can be directly measured. Although age is regularly used as a measure of maturity, children display growth spurts and changes in physical maturity at different ages. Gender, ethnicity, and nutritional health all affect the timing of these growth spurts suggesting that age is not an effective measure of growth for the global population \[47\], \[48\], \[49\]. Given that height only displays a 0.06 increase in RMSE error compared with age, the use of the height line of best fit is recommended. The predictive strength of all relationships would be increased with further data points.

The full identification of the range of maximum extension and flexion torques for an SPCM across this large anthropometric range will allow the sectioning of this range into physically achievable low-cost design solutions. Solutions with sufficient adjustability can be designed to allow for differing stages of maturity and walking speeds. This work pushes forward understanding of one key aspect of paediatric prosthetic knees: SPCMs. Future work must be continued in this field to identify other user needs and accelerate innovation in durable, lightweight solutions that can incorporate novel design features successfully.

## V. Limitations

The creation of the KD model minimized assumptions using the principles laid out by Hicks et al. however some remain \[37\]. It is known from work with adults that some muscular atrophy or hypertrophy can occur post amputation which may affect the BSIPs of the residual and intact limbs \[50\]. This has not been accounted for and could be addressed in the future using subject specific musculoskeletal models. Additionally, as this model is for a child with unilateral KD, direct extrapolation of the current reported results to a transfemoral or bilateral population is not yet possible, although similarities are envisioned population. Expected differences would be due to the greater variation in thigh segment length and thus BSIPs in the transfemoral population. Furthermore, the knee axis may be placed more proximally as the full length of the femur is not retained. Finally, one limitation in the model is the possible impact of the different types of footwear the child may wear. The differing BSIPs of the footwear choice could alter the torque required. To expand impact, the model can be continually developed and validated through future gait data collection with children with limb-loss and should therefore form a key resource for development within this field.

Regarding the demographics, the ethnicity and socioeconomic demographics of these children were unknown which may mean the results are representative of a select group. Potential differences due to variation in growth patterns for different demographics of children may exist \[48\], \[49\].

## VI. Conclusion

This work utilized a novel model to produce for the first time a set of technical specifications for paediatric prosthetic knee swing phase control mechanisms to be used with low-cost componentry. The work showed that direct use of non-disabled knee torque values in prosthetic knee design is not possible due to the impact of differing body segment inertial properties. Additionally, the first quantified correlation between the parameters of childhood growth and prosthetic knee design have been determined and the correlations shown to be strong. Future work should involve forward dynamic simulations and implementation into physical design solutions.

### ACKNOWLEDGMENT

The authors would like to acknowledge the benefit of opensource data and data sharing agreements without which this work would not have been possible. Secondary data used in this work was collected from two sources. Data from the University of Salford is lab specific normative data from the clinical gait laboratory service consented and held by the University of Salford. The second dataset is opensource and is available at: [https://doi.org/10.6084/m9.figshare.c.4494755.v1](https://doi.org/10.6084/m9.figshare.c.4494755.v1).

## Funding

Engineering and Physical Sciences Research Council EP/S02249X/1

Doctoral Training in Prosthetics and Orthotics and the Department of Bioengineering

Imperial College London

## References (51 total, showing 51)

1. ATscale, “Product narrative: Prostheses. A market landscape and strategic approach to increasing access to prosthetic devices and related services in low-and-middle-income countries. ATScale 2030 global partnership for assistive technology,” 2020. \[Online\]. Available: https://at2030.org/product-narrative-prostheses/

2. M. D. Geil, “Walking kinematics in young children with limb loss using early versus traditional prosthetic knee prescription protocols,” *PLoS One*, vol. 15, no. 4, 2020, Art. no. e0231401. [DOI](https://doi.org/10.1371/journal.pone.0231401)

3. International Committee of the Red Cross (ICRC), “Manufacturing guidelines, trans-femoral prosthesis, physical rehabilitation programme,” 2006. \[Online\]. Available: icrc.org/en/doc/assets/files/other/eng-transfemoral.pdf

4. S. R. Hamner, “Designing for scale: Development of the remotion knee for global emerging markets,” *Ann. Biomed. Eng.*, vol. 41, no. 9, pp. 1851–1859, 2013. [DOI](https://doi.org/10.1007/s10439-013-0792-8)

5. A. Furse, “Development of a low-technology prosthetic swing-phase mechanism,” *J. Med. Biol. Eng.*, vol. 31, pp. 145–150, 2011. [DOI](https://doi.org/10.5405/jmbe.821)

6. J. Andrysek and S. Redekop, “Role of internal friction in the attenuation of terminal impact noise in above-knee prostheses,” in *Proc. CMBES*, 2007, p. 30.

7. M. Finco, “A review of musculoskeletal adaptations in individuals following major lower-limb amputation,” *J. Musculoskelet. Neuronal Interact.*, vol. 22, no. 2, pp. 269–283, 2022.

8. C. A. Ford, “Effects of imbalanced muscle loading on hip joint development and maturation,” *J. Orthopaedic Res.*, vol. 35, no. 5, pp. 1128–1136, 2017. [DOI](https://doi.org/10.1002/jor.23361)

9. T. Kobayashi, “Effects of walking speed on magnitude and symmetry of ground reaction forces in individuals with transfemoral prosthesis,” *J. Biomech.*, vol. 130, Jan. 2021, Art. no. 110845. [DOI](https://doi.org/10.1016/j.jbiomech.2021.110845)

10. Y. S. Narang, V. N. M. Arelekatti, and A. G. Winter, “The effects of prosthesis inertial properties on prosthetic knee moment and hip energetics required to achieve non-disabled kinematics,” *IEEE Trans. Neural Syst. Rehabil. Eng.*, vol. 24, no. 7, pp. 754–763, Jul. 2016. [DOI](https://doi.org/10.1109/tnsre.2015.2455054)

11. R. E. Seroussi, “Mechanical work adaptations of above-knee amputee ambulation,” *Arch. Phys. Med. Rehabil.*, vol. 77, no. 11, pp. 1209–1214, 1996. [DOI](https://doi.org/10.1016/s0003-9993(96)90151-3)

12. M. A. Berringer, “Modular design of a passive, low-cost prosthetic knee mechanism to enable non-disabled kinematics for users with transfemoral amputation,” in *Proc. Int. Des. Eng. Tech. Conf. Comput. Inf. Eng.*, 2017.

13. M. Schlafly and K. B. Reed, “Novel passive ankle-foot prosthesis mimics non-disabled ankle angles and ground reaction forces,” *Clin. Biomech.*, vol. 72, pp. 202–210, 2020. [DOI](https://doi.org/10.1016/j.clinbiomech.2019.12.016)

14. G. Stark, “Overview of knee disarticulation,” *J. Prosthetics Orthotics*, vol. 16, no. 4, pp. 130–137, 2004. [DOI](https://doi.org/10.1097/00008526-200410000-00007)

15. P. R. Bryant and G. Pandian, “Acquired limb deficiencies. 1. Acquired limb deficiencies in children and young adults,” *Arch. Phys. Med. Rehabil.*, vol. 82, pp. S3–S8, 2001. [DOI](https://doi.org/10.1016/s0003-9993(01)80030-7)

16. E. E. Bilir, “Clinical properties and rehabilitation needs of earthquake survivors in a subacute rehabilitation setting,” *Turkish J. Trauma Emerg. Surg.*, vol. 30, no. 4, pp. 297–304, 2024. [DOI](https://doi.org/10.14744/tjtes.2024.27553)

17. J. McQuerry, “Effect of amputation level of quality of life and subjective function in children,” *J. Pediatr. Orthopaedics*, vol. 39, no. 7, pp. 524–530, 2019. [DOI](https://doi.org/10.1097/bpo.0000000000001321)

18. D. H. Sutherland, “The development of mature gait,” *J. Bone Joint Surg. Amer.*, vol. 62, no. 3, pp. 336–353, 1980. [DOI](https://doi.org/10.2106/00004623-198062030-00004)

19. V. L. Chester, “A comparison of kinetic gait parameters for 3-13yr olds,” *Clin. Biomech.*, vol. 21, no. 7, pp. 726–732, 2006. [DOI](https://doi.org/10.1016/j.clinbiomech.2006.02.007)

20. T. Cupp, “Age-related kinetic changes in normal pediatrics,” *J. Pediatr. Orthopaedics*, vol. 19, no. 4, pp. 475–478, 1999. [DOI](https://doi.org/10.1097/01241398-199907000-00010)

21. C. A. Ford, “Effects of imbalanced muscle loading on hip joint development and maturation,” *J. Orthopaedic Res.*, vol. 35, no. 5, pp. 1128–1136, 2017. [DOI](https://doi.org/10.1002/jor.23361)

22. E. P. Grabke and J. Andrysek, “Applications of musculoskeletal modelling and simulation for lower-limb prosthesis design optimization,” presented at Int. Des. Eng. Tech. Conf. and Comput. and Inf. in Eng. Conf., Quebec City, QC, Canada, Aug. 26–29, 2018, pp. 1–7. [DOI](https://doi.org/10.1115/detc2018-85957)

23. E. P. Grabke, “Lower limb assistive device design optimization using musculoskeletal modeling: A review,” *J. Med. Devices*, vol. 13, no. 4, 2019, Art. no. 040801. [DOI](https://doi.org/10.1115/1.4044739)

24. J. Hoogeveen and U. Pape, “Fragility and innovations in data collection,” in *Data Collection in Fragile States: Innovations From Africa and Beyond*. Washington, DC, USA : World Bank, 2020, pp. 1–12. [DOI](https://doi.org/10.1007/978-3-030-25120-8_1)

25. N. Lythgo, “Basic gait and symmetry measures for primary school-aged children and young adults. II: Walking at slow, free and fast speed,” *Gait Posture*, vol. 33, no. 1, pp. 29–35, 2011. [DOI](https://doi.org/10.1016/j.gaitpost.2010.09.017)

26. Qualisys, “Qualisys motion capture system,” 2022. \[Online\]. Available: https://www.qualisys.com/

27. Qualisys, “Qualisys track manager,” 2022. \[Online\]. Available: https://www.qualisys.com/software/qualisys-track-manager/

28. T. Lencioni, “Human kinematic, kinetic and EMG data during different walking and stair ascending and descending tasks,” *Sci. Data*, vol. 6, no. 1, 2019, Art. no. 309. [DOI](https://doi.org/10.1038/s41597-019-0323-z)

29. S. L. Delp, “OpenSim: Open-source software to create and analyze dynamic simulations of movement,” *IEEE Trans. Biomed. Eng.*, vol. 54, no. 11, pp. 1940–1950, Nov. 2007. [DOI](https://doi.org/10.1109/tbme.2007.901024)

30. S. L. Delp, “An interactive graphics-based model of the lower extremity to study orthopaedic surgical procedures,” *IEEE Trans. Biomed. Eng.*, vol. 37, no. 8, pp. 757–767, Aug. 1990. [DOI](https://doi.org/10.1109/10.102791)

31. A. Rajaopal, “Full-body musculoskeletal model for muscle-driven simulation of human gait,” *IEEE Trans. Biomed. Eng.*, vol. 63, no. 10, pp. 2068–2079, Oct. 2016. [DOI](https://doi.org/10.1109/tbme.2016.2586891)

32. A. M. Wilson, “Full body musculoskeletal model for simulations of gait in persons with transtibial amputation,” *Comput. Methods Biomech. Biomed. Eng.*, vol. 26, no. 4, pp. 412–423, 2022. [DOI](https://doi.org/10.1080/10255842.2022.2065630)

33. S. Schmid, “Musculoskeletal full-body models including a detailed thoracolumbar spine for children and adolescents aged 6–18 years,” *J. Biomech.*, vol. 102, 2020, Art. no. 109305.

34. R. Hainisch, “A generic musculoskeletal model of the juvenile lower limb for biomechanical analyses of gait,” *Comput. Methods Biomech. Biomed. Eng.*, vol. 24, no. 4, pp. 349–357, 2021. [DOI](https://doi.org/10.1080/10255842.2020.1817405)

35. K. J. Ganley and C. M. Powers, “Anthropometric parameters in children: A comparison of values obtained from dual energy X-ray absorptiometry and cadaver-based estimates,” *Gait Posture*, vol. 19, no. 2, pp. 133–140, 2004. [DOI](https://doi.org/10.1016/s0966-6362(03)00038-9)

36. Simtk-Confluence, “Getting started with scaling stanford,” 2022. \[Online\]. Available: https://simtk-confluence.stanford.edu:8443/display/OpenSim/Getting+Started+with+Scaling

37. J. L. Hicks, “Is my model good enough? Best practices for verification and validation of musculoskeletal models and simulations of movement,” *J. Biomech. Eng.*, vol. 137, no. 2, 2015, Art. no. 020905. [DOI](https://doi.org/10.1115/1.4029304)

38. L. A. Miller and D. S. Childress, “Problems associated with the use of inverse dynamics in prosthetic applications: An example using a polycentric prosthetic knee,” *Robotica*, vol. 23, no. 3, pp. 329–335, 2005. [DOI](https://doi.org/10.1017/s0263574704001353)

39. B. M. Gaffney, “The effects of prosthesis inertial parameters on inverse dynamics: A probabilistic analysis,” *J. Verification, Validation Uncertainty Quantification*, vol. 2, no. 3, 2017, Art. no. 031003. [DOI](https://doi.org/10.1115/1.4038175)

40. J. D. Smith, “Oscillation and reaction board techniques for estimating inertial properties of a below-knee prosthesis,” *J. Visualized Experiments*, vol. 87, 2014, Art. no. e50977. [DOI](https://doi.org/10.3791/50977)

41. D. Toderita, “The biomechanical effect of prosthetic design for transfemoral amputees: A combined experimental and computational study,” Ph.D. dissertation, Dept. Bioeng, Imperial College London, London, U.K., 2022.

42. J. M. Jimenez-Olmedo, “Validity and reliability of smartphone high-speed camera and Kinovea for velocity-based training measurement,” *J. Hum. Sport Exercise*, vol. 164, no. 11, pp. 878–888, 2021. [DOI](https://doi.org/10.14198/jhse.2021.164.11)

43. Simtk-Confluence, “Getting started with inverse kinematics,” 2022. \[Online\]. Available: https://simtk-confluence.stanford.edu:8443/display/OpenSim/Getting+Started+with+Inverse+Kinematics

44. T. C. Pataky, “Vector field statistical analysis of kinematic and force trajectories,” *J. Biomech.*, vol. 46, no. 14, pp. 2394–2401, 2013. [DOI](https://doi.org/10.1016/j.jbiomech.2013.07.031)

45. B. G. Tabachnick and L. S. Fidell, *Using Multivariate Statistics*, 6th ed., Pearson new international edition. Harlow, Essex, U.K.: Pearson, 2014. [DOI](https://doi.org/10.1007/978-3-642-16712-6_100636)

46. J. Pallant, *SPSS Survival Manual*. Maidenhead, U.K.: Open Univ. Press, 2016, pp. 1–137. [DOI](https://doi.org/10.4324/9781003117445)

47. R. Martorell, “The nature of child malnutrition and its long-term implications,” *Food Nutr. Bull.*, vol. 20, no. 3, pp. 288–292, 1999. [DOI](https://doi.org/10.1177/156482659902000304)

48. A. Schmeling, “Effects of ethnicity on skeletal maturation: Consequences for forensic age estimations,” *Int. J. Legal Med.*, vol. 113, no. 5, pp. 253–258, 2000. [DOI](https://doi.org/10.1007/s004149900102)

49. C. Cunningham, *Developmental Juvenile Osteology*. New York, NY, USA : Academic, 2016.

50. D. P. Henson, “Understanding lower limb muscle volume adaptations to amputation,” *J. Biomech.*, vol. 125, 2021, Art. no. 110599. [DOI](https://doi.org/10.1016/j.jbiomech.2021.110599)

51. C. Edgar, “Defining paediatric prosthetic knee technical specifications: An inverse dynamics approach using a novel OpenSim model of a child with limb-loss,” ISPO, Guadalajara, 2023.
