---
title: "Current status and future direction of cancer research using artificial intelligence for clinical application"
authors: "Ryuji Hamamoto, Masaaki Komatsu, Masayoshi Yamada, Kazuma Kobayashi, Masamichi Takahashi, Mototaka Miyake, Shunichi Jinnai, Takafumi Koyama, Nobuji Kouno, Hidenori Machino, Satoshi Takahashi, Ken Asada, Naonori Ueda, Syuzo Kaneko"
journal: "Cancer Science"
doi: "10.1111/cas.16395"
publication_dates: [{"kind": "unspecified", "value": "2025/02/01", "source": "citation_publication_date"}, {"kind": "online", "value": "2024/11/18", "source": "citation_online_date"}]
source: "wiley_browser"
acquisition:
  provider: "wiley"
  route: "browser_html"
  representation: "html"
  transport: "browser"
  fallback_used: false
has_fulltext: true
content_kind: "fulltext"
has_abstract: true
token_estimate: 13109
---

# Current status and future direction of cancer research using artificial intelligence for clinical application

**Ryuji Hamamoto**

Corresponding Author

[orcid.org/0000-0002-2632-1334](https://orcid.org/0000-0002-2632-1334)

Division of Medical AI Research and Development, National Cancer Center Research Institute, Tokyo, Japan

Cancer Translational Research Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

**Correspondence**

Ryuji Hamamoto, Division of Medical AI Research and Development, National Cancer Center Research Institute, 5-1-1 Tsukiji, Chuo-ku, Tokyo 104-0045, Japan.

Email: [rhamamot@ncc.go.jp](mailto:rhamamot@ncc.go.jp)

Contribution: Conceptualization, Funding acquisition, ​Investigation, Project administration, Visualization, Writing - original draft, Writing - review & editing

**Masaaki Komatsu**

[orcid.org/0000-0003-0421-8085](https://orcid.org/0000-0003-0421-8085)

Division of Medical AI Research and Development, National Cancer Center Research Institute, Tokyo, Japan

Cancer Translational Research Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Masayoshi Yamada**

Department of Endoscopy, National Cancer Center Hospital, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Kazuma Kobayashi**

Division of Medical AI Research and Development, National Cancer Center Research Institute, Tokyo, Japan

Cancer Translational Research Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Masamichi Takahashi**

[orcid.org/0000-0001-8792-1993](https://orcid.org/0000-0001-8792-1993)

Department of Neurosurgery and Neuro-Oncology, National Cancer Center Hospital, Tokyo, Japan

Department of Neurosurgery, School of Medicine, Tokai University, Isehara, Kanagawa, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Mototaka Miyake**

Department of Diagnostic Radiology, National Cancer Center Hospital, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Shunichi Jinnai**

Department of Dermatologic Oncology, National Cancer Center Hospital East, Kashiwa, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Takafumi Koyama**

[orcid.org/0000-0001-5807-8458](https://orcid.org/0000-0001-5807-8458)

Department of Experimental Therapeutics, National Cancer Center Hospital, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Nobuji Kouno**

Division of Medical AI Research and Development, National Cancer Center Research Institute, Tokyo, Japan

Cancer Translational Research Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

Department of Surgery, Graduate School of Medicine, Kyoto University, Kyoto, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Hidenori Machino**

[orcid.org/0000-0001-6843-7696](https://orcid.org/0000-0001-6843-7696)

Division of Medical AI Research and Development, National Cancer Center Research Institute, Tokyo, Japan

Cancer Translational Research Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Satoshi Takahashi**

Division of Medical AI Research and Development, National Cancer Center Research Institute, Tokyo, Japan

Cancer Translational Research Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Ken Asada**

Division of Medical AI Research and Development, National Cancer Center Research Institute, Tokyo, Japan

Cancer Translational Research Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

**Naonori Ueda**

Disaster Resilience Science Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

Contribution: Supervision, Writing - review & editing

**Syuzo Kaneko**

[orcid.org/0000-0003-4558-9800](https://orcid.org/0000-0003-4558-9800)

Division of Medical AI Research and Development, National Cancer Center Research Institute, Tokyo, Japan

Cancer Translational Research Team, RIKEN Center for Advanced Intelligence Project, Tokyo, Japan

Contribution: Conceptualization, ​Investigation, Writing - review & editing

## Abstract

The expectations for artificial intelligence (AI) technology have increased considerably in recent years, mainly due to the emergence of deep learning. At present, AI technology is being used for various purposes and has brought about change in society. In particular, the rapid development of generative AI technology, exemplified by ChatGPT, has amplified the societal impact of AI. The medical field is no exception, with a wide range of AI technologies being introduced for basic and applied research. Further, AI-equipped software as a medical device (AI-SaMD) is also being approved by regulatory bodies. Combined with the advent of big data, data-driven research utilizing AI is actively pursued. Nevertheless, while AI technology has great potential, it also presents many challenges that require careful consideration. In this review, we introduce the current status of AI-based cancer research, especially from the perspective of clinical application, and discuss the associated challenges and future directions, with the aim of helping to promote cancer research that utilizes effective AI technology.

### Abbreviations

- **AI** artificial intelligence
- **CAD** computer-aided diagnosis
- **CNN** convolutional neural network
- **EAU** European association of urology
- **FDA** food and drug administration
- **GAN** generative adversarial networks
- **GPT** generative pre-trained transformer
- **GPU** graphics processing unit
- **HN** head and neck
- **IDATEN** improvement design within approval for timely evaluation and notice
- **ILSVRC** ImageNet large-scale visual recognition challenge
- **LLM** large language model
- **LMM** large multimodal model
- **MTB** Molecular Tumor Board
- **NLP** natural language processing
- **POC** proof of concept
- **SaMD** software as a medical device
- **SPECT** single-photon emission computed tomography
- **SVM** support vector machine
- **USMLE** US medical licensing examination
- **XAI** explainable AI

## 1 INTRODUCTION

The expectations for AI are rising due to rapid progress in machine learning brought about by the advent of deep learning, the development of high-performance GPUs and other computer analysis infrastructure, and the ability to utilize big data through the development and expansion of public databases.<sup>[1](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0001)-[3](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0003)</sup> Currently, we are in what is being referred to as the third AI boom,<sup>[4](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0004)</sup> defined by the broad social implementation of AI technology. AI technology is widely used in today's society, from the security field (e.g., facial recognition at airports) to automatic translation, automatic driving, and general consumer electronics.<sup>[5](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0005)-[7](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0007)</sup> The medical field is no exception, with more than 800 AI-based medical devices approved by the US FDA.<sup>[8](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0008)</sup> In Japan, a number of AI-equipped medical devices, including those developed by our group, have obtained regulatory approval and are already in clinical use. Since transformer was developed in 2017,<sup>[9](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0009)</sup> generative AI research, as represented by ChatGPT, has undergone rapid development, with ever-increasing expectations.<sup>[10](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0010), [11](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0011)</sup> Some experts have proposed that we are already in the fourth AI boom.<sup>[12](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0012)</sup> Following the LLM, LMM research has gained momentum, with Med-PaLM as an example from the medical field. Generative AI-driven medical research has been continuously published.<sup>[13](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0013), [14](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0014)</sup>

In cancer research, AI is actively explored for medical image analysis, such as an endoscope, radiation, and pathology image-based diagnostics, with advances already applied clinically.<sup>[15](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0015)-[21](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0021)</sup> In addition to medical image analysis, AI is also being used in various cancer research applications, including omics analysis, medical information analysis, electronic medical records using NLP, and the analysis of pathology and radiology reports.<sup>[22](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0022)-[27](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0027)</sup> Further, in 2003, the whole genome analysis project, which had been analyzed on the basis of an international consortium, was completed, and the world entered what is now known as the postgenomic era. The applications of genomic information in medicine have expanded, and the concept of personalized medicine emerged.<sup>[28](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0028)</sup> In particular, the announcement of the Precision Medicine Initiative by US President Barack Obama in January 2015 had a major impact on global healthcare policy.<sup>[29](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0029)</sup> This is especially true in the field of cancer research, where the concept of precision oncology is actively pursued. In this context, AI is increasingly used to optimize cancer treatment selection based on genomic and medical information.<sup>[30](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0030), [31](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0031)</sup>

While the expectations for AI in cancer research become ever greater, challenges remain. Examples include overfitting, wherein high accuracy is observed in training data but declines in test data; the black box problem, where AI analysis is so complex that humans (medical professionals) cannot understand it; and the domain shift problem, which arises due to differences in medical equipment and protocols between institutions. In order to advance AI-based cancer research and achieve optimal results, these issues should be considered.

In this review, the history of medical AI is first described, followed by an introduction to the current status of AI applications in cancer research, with a discussion on issues and future directions in AI-based cancer research.

## 2 BRIEF HISTORY OF MEDICAL AI

The concept of AI itself can be traced back to an anecdote in ancient mythology in which a divine master craftsman bestowed intelligence and consciousness onto an artifact.<sup>[32](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0032)</sup> The coining of the term “artificial intelligence” by John McCarthy and colleagues at the Dartmouth Conference of 1956 is considered the birth of modern AI.<sup>[33](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0033)</sup>

A key event in the foundation of medical AI is considered to be the initiation of research into CAD. These early CAD systems used flowcharts, statistical pattern matching, probability theory, and knowledge bases to drive the decision-making process.<sup>[34](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0034)</sup> In the 1970s, expert systems, an AI technology, attracted significant attention worldwide, and the MYCIN expert system, a very early CAD system and recognized as the world's first successful medical AI system, was developed (Figure [1](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-fig-0001)).<sup>[35](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0035)-[37](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0037)</sup> MYCIN, a backward-linked expert system, identified bacteria that cause serious infections such as bacteremia and meningitis, recommending antibiotics with dosage adjusted to the patient's weight. It uses a simple inference engine and works with a knowledge base consisting of about 500 rules. Physicians were asked a series of simple yes/no or text questions and provided a list of causative organisms ranked from high to low based on the probability of each diagnosis, their level of confidence in the probability of each diagnosis, the reason behind each diagnosis, and the recommended course of drug treatment. A study conducted at Stanford University School of Medicine showed a 65% correct response rate for bacterial infection diagnosis by MYCIN, which was not comparable with that of specialist physicians, but was higher than that (42.5%–62.5%; average 55%) of five non-specialist Faculty member clinicians.<sup>[37](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0037)</sup> However, MYCIN was never widely used in clinical practice, as there were concerns about liability issues upon misdiagnosis, and professionals were reluctant to accept the results produced via CAD. Furthermore, expert systems were often unable to formulate expert knowledge, especially with exceptions arising among the rules.<sup>[38](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0038)</sup> The shortcomings of expert systems were subject to discussion, which brought about a downturn in AI research (the second AI winter period). Although MYCIN has never been used in clinical practice, it is known worldwide as a pioneering medical AI system. Despite the fact that it showed higher accuracy than general physicians, although it did not reach the level of specialist physicians, the results of MYCIN have influenced the development of diagnostic and decision support tools using current AI technology, including those used in the field of oncology.

![Figure 1](https://onlinelibrary.wiley.com/cms/asset/97a72655-a3a8-4a2d-8556-2a66f32dbac9/cas16395-fig-0001-m.jpg)

**FIGURE 1** Schematic of MYCIN configuration for the human examination process (modified from Ref. [36](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0036)). The basis for all decisions is domain-specific knowledge (“static knowledge”) obtained from experts. A group of computer programs (“rule interpreter”) uses this knowledge and data about a particular patient to draw conclusions and, in turn, generate therapeutic advice. At the same time, it records what happened, and this record can be used by the explanation routine if the physician requests justification or explanation of the conclusions reached by the program. The illustrations in this figure are from royalty-free Adobe Stock ([https://stock.adobe.com/jp/](https://stock.adobe.com/jp/)).

Since then, CAD has remained actively studied, with the first commercial CAD system for mammography, the ImageChecker M1000 system, approved by the US FDA in 1998.<sup>[39](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0039)</sup> Subsequently, CAD for detecting lung cancer (nodule shadows) in simple chest radiographs and chest CT images and CAD for detecting polyps in colon CT examinations were successively approved by the US FDA.<sup>[40](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0040)</sup> Insurance coverage for the use of mammography CAD became available in the United States in April 2001 (Medicare coverage), a major factor in spurring the spread of CAD.<sup>[41](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0041)</sup>

In 2006, auto-encoder, a deep learning technology, was developed. This advent of deep learning was the main catalyst for the emergence of AI technology, which ushered in what is generally referred to as the third AI boom. In 2015, a group at Microsoft demonstrated recognition accuracy that exceeded the average human error rate in ILSVRC by using deep learning techniques.<sup>[42](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0042)</sup> In 2017, AlphaGo, an AI-based Go program, defeated the world's top Go player.<sup>[43](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0043)</sup> Thus, reports of AI surpassing human capabilities one after another invigorated AI research and development in various fields in society, including the medical field, where it has been centered on medical image analysis. Importantly, results are not only at the basic research level, but AI-powered software as a medical device (AI-SaMD) is also being applied clinically after receiving medical device approval. In response to this situation, an independent organization has published AI-based software (CE certified in the EU) that can be used in clinical radiology practice, with the aim of increasing the transparency of AI in radiology (Health AI Register: [https://radiology.healthairegister.com](https://radiology.healthairegister.com)).<sup>[44](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0044)</sup> The publicly available information is summarized in Figure [2](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-fig-0002) based on the type of medical imaging exam and the body part. Most approvals for medical imaging exams are for X-ray, CT, and MRI image analysis, and there are many approvals for AI-SaMD that target the neuro region and chest.

![Figure 2](https://onlinelibrary.wiley.com/cms/asset/1c6ac4fe-546c-4b7d-9ad8-6f0563519d01/cas16395-fig-0002-m.jpg)

**FIGURE 2** Status of AI-based diagnostic imaging program medical devices that have received the CE Mark in the EU (as of August 2024). Data were extracted from the Health AI Register ([https://radiology.healthairegister.com](https://radiology.healthairegister.com)), in which one program may overlap with both the type of examination and the body part (for example, being available for both CT and MRI). \*Including mammography.

## 3 AI TECHNOLOGIES USED IN CANCER RESEARCH

A major factor that has led to a significant focus on AI in recent years has been the emergence of deep learning, and since deep learning is also a machine learning method, it can be concluded that machine learning is used as the underlying technology for current AI. In Figure [3](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-fig-0003), we present the properties of machine learning and examples of its use in cancer research.

![Figure 3](https://onlinelibrary.wiley.com/cms/asset/bd4cf1ba-c7df-4d9e-930c-3d6fbacd640d/cas16395-fig-0003-m.jpg)

**FIGURE 3** The use of machine learning in the field of cancer research. The main analysis methods are not limited to one application (e.g., SVM is used for regression tasks in addition to classification tasks).

Machine learning can be divided into four types: supervised learning, unsupervised learning, semi-supervised learning, and reinforcement learning. Supervised learning corresponds to regression/classification tasks, unsupervised learning to clustering and dimensionality compression tasks, semi-supervised learning to tasks with generative or discriminative models, and reinforcement learning to optimization tasks. It should be emphasized that current AI is machine learning based and thus limited to the above tasks. There is a tendency to place excessive expectations on AI due to mass media and other factors; however, there are limits to the tasks that AI can actually handle, and it is thus necessary to understand its characteristics.

The main methods used and examples in cancer research are shown in Figure [3](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-fig-0003). Note that these methods are not limited to a single task (e.g., SVM is used for regression tasks in addition to classification tasks). Extensive work has been done in cancer research, particularly in supervised learning classification tasks, yielding results that have been applied clinically. This is attributed to the proficiency of deep learning at image analysis, with many researchers working on classification (benign or malignant, etc.) tasks, and also to supervised learning based on annotation by medical specialists being important to apply for the approval of AI-equipped medical devices.<sup>[45](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0045)-[49](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0049)</sup>

More recently, generative models have received considerable attention in cancer research. For example, Das et al. proposed the NAS-SGAN model for automated breast cancer classification using quantitative analysis of histopathological images to improve classification model performance with limited annotation data.<sup>[50](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0050)</sup> The model is a semi-supervised learning framework combined with deep neural network-based generative adversarial learning. Even a limited amount of labeled samples could better discriminate between tumor grade, thereby improving system robustness and accuracy. Pang et al. developed a semi-supervised GAN-based radiomics model for augmenting breast ultrasound images.<sup>[51](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0051)</sup> The model produced high-quality breast ultrasound images, validated by two experienced radiologists, with semi-supervised learning improving the quality of generated synthetic data compared with the baseline method. More accurate breast mass classification was thus achieved compared with other state-of-the-art methods.

## 4 CURRENT STATUS OF AI-BASED CANCER RESEARCH

In this section, we introduce the current state of cancer research using AI, focusing mainly on the condition in Japan. Table [1](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-tbl-0001) shows a list of AI SaMDs related to oncology that have been approved for use in Japan; they are all products related to medical image analysis. The classification of classes here is based on the international system that has been adopted in Pharmaceutical Affairs Law in Japan, with Class II defined as “those that are considered to have a relatively low risk to the human body even if a problem occurs” and Class III defined as “those that are considered to have a relatively high risk to the human body if a problem occurs.” One of the characteristics of AI SaMDs approved in Japan is that many of them are AI systems that support endoscopic diagnosis. Of the 18 types of AI-SaMD approved for tumor-related applications, nine (50%) are for the purpose of supporting endoscopic diagnosis. At the research level, in addition to image analysis, there is also active research on omics analysis, NLP, and analysis using LLMs. Here, we focus on three areas: 1. medical image analysis, 2. omics analysis, and 3. NLP and LLMs.

**TABLE 1.** AI-SaMD approved as a medical device in the field of oncology in Japan (as of May 2024).

| Research area              | Approval number  | Product                                                                        | Manufacturer            | Target inspection method                                                      | Class | Year of approval |
| -------------------------- | ---------------- | ------------------------------------------------------------------------------ | ----------------------- | ----------------------------------------------------------------------------- | ----- | ---------------- |
| Gastrointestinal endoscope | 23000BZX00372000 | Endoscopy Diagnostic Imaging Support Software EndoBRAIN                        | Cybernet Systems, Inc.  | Colonoscopy                                                                   | III   | 2018             |
|                            | 30200BZX00136000 | Endoscopy Diagnostic Imaging Support Software EndoBRAIN-UC                     | Cybernet Systems, Inc.  | Colonoscopy                                                                   | III   | 2020             |
|                            | 30200BZX00208000 | Endoscopic Imaging Support Program EndoBRAIN-EYE                               | Cybernet Systems, Inc.  | Colonoscopy                                                                   | II    | 2020             |
|                            | 30200BZX00288000 | Endoscopy Support Program EW10-EC02                                            | Fujifilm Corporation    | Colonoscopy                                                                   | III   | 2020             |
|                            | 30200BZX00235000 | Endoscopy Diagnostic Imaging Support Software EndoBRAIN-Plus                   | Cybernet Systems, Inc.  | Colonoscopy                                                                   | III   | 2020             |
|                            | 30200BZX00382000 | WISE VISION Endoscope Image Analysis AI                                        | NEC Corporation         | Colonoscopy                                                                   | II    | 2020             |
|                            | 30400BZX00217000 | Endoscopy Support Program EW10-EG01                                            | Fujifilm Corporation    | Upper gastrointestinal endoscopy                                              | II    | 2022             |
|                            | 30400BZX00259000 | Medical Image Analysis Software EIRL Colon Polyp                               | LPIXEL                  | Colonoscopy                                                                   | II    | 2022             |
|                            | 30500BZX00297000 | Endoscopic Imaging Support Software gastroAI-model G                           | AI Medical Service Co.  | Upper gastrointestinal endoscopy                                              | II    | 2023             |
| Radiation medicine         | 30100BZX00263000 | Similar Image Case Retrieval Software Model FS-CM687                           | Fujifilm Corporation    | Diagnostic imaging (lung nodules, liver masses, diffuse lung disease) support | II    | 2019             |
|                            | 30200BZX00150000 | Pulmonary nodule detection program FS-AI688                                    | Fujifilm Corporation    | CT scan of the chest                                                          | II    | 2020             |
|                            | 30200BZX00202000 | AI-Rad Companion                                                               | Siemens Healthcare      | CT scan of the chest                                                          | II    | 2020             |
|                            | 30200BZX00269000 | Medical Image Analysis Software EIRL X-ray Lung nodule                         | LPIXEL                  | Chest X-ray                                                                   | II    | 2020             |
|                            | 30300BZX00188000 | Chest X-ray image lesion detection (CAD) program LU-AI689                      | Fujifilm Corporation    | Chest X-ray                                                                   | II    | 2021             |
|                            | 30300BZX00271000 | Diagnostic Imaging Support Software KDSS-CXR-AI-101                            | Konica Minolta, Inc.    | Chest X-ray                                                                   | II    | 2021             |
|                            | 30500BZX00161000 | Radiation Therapy Planning Support Program Ai-Seg                              | Excel Creates Inc.      | CT scan                                                                       | III   | 2023             |
| Medical ultrasound         | 30200BZX00379000 | Breast Cancer Diagnosis Support Program RN-Decarte                             | CES Descartes Co., Ltd. | Breast ultrasound                                                             | II    | 2023             |
|                            | 30600BZX00086000 | Breast Cancer Ultrasound AI Diagnosis Support Software Smart Opinion METIS Eye | Smart Opinion Inc.      | Breast ultrasound                                                             | II    | 2024             |

### 4.1 Medical image analysis

In Japan, research on AI-based endoscopic image analysis is active, and its results are in the forefront worldwide. Of the 18 AI SaMDs related to oncology that have been approved for use in Japan, nine are related to endoscopes (Table [1](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-tbl-0001)).<sup>[52](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0052)-[54](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0054)</sup> This can be attributed to the fact that Japanese vendors (Olympus, Fujifilm, and HOYA) dominate the endoscope market, and that the Japanese gastrointestinal endoscope field is a leading discipline worldwide.<sup>[55](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0055)</sup> The target organ is often the colon, and working has been done on the development of real-time colonoscopy diagnosis support AI; in 2017, the National Cancer Center Japan announced the results of lesion detection in a world-leading manner.<sup>[56](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0056)</sup> After filing regulatory applications and presenting a paper,<sup>[17](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0017)</sup> the product received regulatory approval in Japan in 2020 and a CE mark in Europe, and is now being used clinically in Japan and Europe (where it is marketed by NEC).<sup>[57](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0057)</sup> The system was then applied to Barrett's esophagus for tumor detection,<sup>[58](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0058)</sup> which received the CE mark in 2021 and was clinically applied in Europe. As for colonoscopy diagnosis support, the system has been developed into an AI system that automatically and robustly predicts pathological diagnoses based on the revised Vienna Classification using standard colonoscopy images. The results showed that the developed AI system enables unskilled endoscopists to make the same differential diagnosis of colorectal neoplasms as skilled endoscopists.<sup>[59](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0059)</sup> For organs other than the colon and esophagus, endoscopic diagnostic support AI for the stomach is also under development, and was approved as a medical device in 2023 for clinical application in Japan (gastroAI-model G, Table [1](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-tbl-0001)).<sup>[60](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0060)</sup>

AI is also actively utilized for radiological image analysis, with several AI SaMDs approved as medical devices and clinically applied in Japan, mainly for chest X-ray and chest CT image diagnosis support (Table [1](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-tbl-0001)). Research has been published on various types of radiological image analysis, including X-ray, CT, MRI, and PET, for multiple cancer types, including lung, breast, brain, and others.<sup>[61](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0061)-[63](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0063)</sup> We previously developed an AI technology to precisely extract suspected glioma regions from MR images using Synapse Creative Space platform,<sup>[64](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0064)</sup> which was released in 2022, in collaboration with Fujifilm Corporation. Based on the POC for this AI technology, Fujifilm obtained certification under the Pharmaceutical Affairs Law for its “Region of Interest Segmentation Software for Head” and applied it clinically.<sup>[65](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0065)</sup> By precisely extracting glioma-suspect areas from MR images and measuring the volume of extracted areas, it is possible to perform pre-treatment image evaluation of gliomas with higher accuracy. This system is expected to be useful for early detection, improving diagnostic accuracy, and optimization of treatment plans such as radiotherapy and surgery.

Breast ultrasound diagnostic support AI is also being actively explored for breast cancer, with two systems approved by the pharmaceutical affairs bodies in Japan and now in clinical use (Table [1](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-tbl-0001)). Ultrasonography is performed in various medical fields owing to its simplicity, non-invasiveness, and real-time performance. However, as it involves manual scanning of probes to acquire images, there are large differences between technicians, with ultrasonic images being easily affected by acoustic shadows, which leads to deterioration in image quality and diagnostic accuracy. Due to these challenges unique to ultrasound examinations, AI technology is expected to provide support.<sup>[66](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0066)-[68](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0068)</sup> As for “shadows” among the issues in ultrasound images, we have developed a new method to automatically detect shadows by learning with unlabeled data using deep learning, which enables us to detect shadows with higher accuracy than conventional methods.<sup>[69](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0069)</sup> When analyzing using AI, it is important to be aware of the black box problem of not being able to obtain sufficient explanatory power regarding the basis for the AI's judgment. To address this problem, we developed a “barcode display of site detection results” function<sup>[70](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0070)</sup> and a “graph chart diagram” that uses an auto-encoder to analyze the variance representation obtained from the barcode to add explanatory power to the results of ultrasound image analysis using AI.<sup>[71](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0071)</sup> Furthermore, in collaboration with Fujitsu Japan, we applied these ultrasound-assisted AI technologies to fetal echocardiographic screening and obtained regulatory approval in Japan for clinical use in July 2024 as a world-leading achievement (Approval no. 30600BZX00155000).

AI is also actively explored for pathological and skin image analysis in the context of oncology.<sup>[15](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0015), [72](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0072)-[76](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0076)</sup> We developed a skin tumor prediction system by extracting brownish to dark skin lesions from 120,000 skin photograph data and utilizing deep learning techniques.<sup>[21](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0021)</sup> A discrimination test using six types of images (malignant melanoma, basal cell carcinoma, nevus \[mole\], seborrheic keratosis, hematoma/hemangioma, and senile pigmentation) showed that the accuracy of AI (86.2%) was higher than that of non-specialists (74.8%) and specialists (79.3%).

### 4.2 Omics analysis

Precision oncology, which promotes optimal cancer treatment based on genomic information, is actively pursued, with research conducted to introduce AI into the MTB, which is important for genome analysis and subsequent proposal of optimal treatment.<sup>[31](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0031)</sup> AI is also being used in epigenomic, transcriptomic, proteomic, and metabolomic analyses, as well as in multi-omics analysis research.<sup>[15](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0015), [77](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0077), [78](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0078)</sup> Deep learning has developed around CNNs, and, in the case of images, as there is a relationship between neighboring pixels, the positional invariance and compositional properties of convolutional computation can be fully exploited. However, when we consider genetic analysis, it is generally reported that there are about 20,000 protein-coding genes in humans, whose functions are not necessarily related even if located close to each other on the genome. Biological phenomena are complex, and information about protein–protein interactions, upstream or downstream signal transduction, etc. is more important than genomic proximity. Without understanding these characteristics, deep learning would not produce good results in omics analysis. Furthermore, the number of parameters in omics analysis (e.g., about 20,000 for protein-coding genes) is very large in relation to the number of samples (*n*), which is called the “*small n*, *large p* problem.”<sup>[79](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0079)</sup> This is known to be difficult to solve with conventional estimation methods, and caution should be exercised as the sample size is inevitably limited in the case of medical data.

We previously constructed an analysis system using modified Diet Networks, which inverts the relationship between *n* and *p* by transposing the input information, and narrows down the number of parameters encoded using a different network in advance. We then successfully predicted the pathological classification of lung cancer (adenocarcinoma or squamous cell carcinoma) with high accuracy from genomic mutation information.<sup>[23](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0023)</sup> In terms of multi-omics analysis, we have also built a platform for lung cancer prognosis prediction using auto-encoder, a form of deep learning.<sup>[22](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0022), [24](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0024)</sup> Six types of omics data (somatic mutation data, copy number polymorphism data, mRNA data, microRNA data, DNA methylation data, and reverse phase protein array data) and clinical data were used as the input, and each was auto-encoded into a 100-dimensional bottleneck feature space. Univariate Cox regression analysis was then performed on the reduced data set to select features significantly associated with patient survival. The feature selection criteria were (1) log-rank test *p* < 0.01 or (2) 0.01 < log-rank test *p* < 0.05 and the top three *p*-values in each category. In total, 29 features were selected, including three somatic mutations, five copy number variations, 12 mRNAs, three microRNAs, three DNA methylation modifications, and three reversed-phase protein arrays. These data were combined into a single matrix called the omics matrix, which was used to determine the appropriate number of clusters as two using the Calinski–Harabasz criterion and the Silhouette index. Survival analysis using the labels estimated from k-means clustering showed a significant difference in survival using cluster IDs (log-rank test: *p* = 0.003), so the clustered subtype was referred to as the integrated survival subtype. The number of patients belonging to the integrated survival subtype 1 (long survival) was 270, and the number of patients belonging to the integrated survival subtype 0 (short survival) was 213. There was no significant relationship between tumor histopathologic subtype and integrated survival subtype, indicating that our model can predict patient survival independent of tumor subtype, including both lung adenocarcinoma and lung squamous cell carcinoma.<sup>[24](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0024)</sup> Multimodal analysis of the integrated mRNA and microRNA dataset using autoencoders identified prognostic factors in lung adenocarcinoma, suggesting that they may be potential drug targets in novel lung adenocarcinomas.<sup>[22](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0022)</sup>

### 4.3 Cancer research using NLP and LLMs

NLP, one elemental technology of AI, has been reported to extract important clinical variables from free text in electronic medical records to identify cancer cases, quantify staging and treatment results, and automatically extract information on stage, histological type, tumor grade, treatment method, etc. with high accuracy from clinical notes, pathology reports, and surgical reports of patients with lung cancer.<sup>[80](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0080), [81](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0081)</sup> Nara Institute of Science and Technology and Osaka International Cancer Center are conducting automatic analysis using NLP technology on spoken language to evaluate the effects of cancer treatment on the cognitive abilities of cancer patients.<sup>[82](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0082)</sup> This study aims to assess cognitive function in cancer patients in a less burdensome manner.

An important point in the NLP field is the rapid development of LLMs with the advent of transformers, and their use in various aspects of society, as exemplified by ChatGPT, has had a significant impact. The introduction of LLMs into the medical field is also underway, with GPT-4 reportedly achieving passing scores on Steps 1–3 of the USMLE by more than 20 points, making it the first computer-based system to qualify for standardized US physician face-private examination.<sup>[83](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0083)</sup> Conversely, despite its potential to provide medical information, GPT-4's training data are not based on expert medical knowledge. Recent studies have reported that ChatGPT may obtain fundamentally flawed or inadequate information in the field of urologic oncology due to the extrapolation of data from relevant literature and abstracts without logic or accuracy.<sup>[84](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0084)</sup> Therefore, current LLM-based chatbots may not be reliable enough for direct use. To address these challenges, it has been reported that the integration of the EAU oncology guidelines into ChatGPT-4 has the potential to address questions that were previously difficult to answer accurately.<sup>[84](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0084)</sup> Fine tuning of LLMs is also underway to adapt these to specific medical reasoning tasks. Therefore, we would like to introduce the results of a study presented by a group from the Mayo Clinic, in which LLMs were retrained to be adapted to specific diseases, with favorable results. Zhu et al. at the Mayo Clinic developed an LLM retrained to meet the needs of patients with HN cancer (HN) undergoing radiation therapy, with an emphasis on symptom management and cybership care (Figure [4](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-fig-0004)).<sup>[83](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0083)</sup> Initially, they built a comprehensive external database to “educate” ChatGPT-4, integrating expert consensus guidelines on supportive care for HN patients and correspondence on 90 HN patients from physicians and nurses in the Mayo Clinic electronic health record. Performance was assessed using 20 patient post-treatment inquiries, and evaluated by three radiation oncologists (RadOncs). The custom-trained model was highly accurate in assisting HN patients with evidence-based information and guidance on symptom management and survivorship care. In contrast, the system introduced here uses a database from the United States, but when we consider factors such as differences in disease and treatment effects by race, medical systems, and language, the ideal method to build a more accurate system may be to build a similar system for each region and country (in the case of Japan, a Japanese system based on a Japanese database). In order to develop cancer research using NLP and LLMs, it is particularly important to construct high-quality large-scale medical databases. As medical information is sensitive personal information, care must be taken when handling it; however, by building a high-quality large-scale medical database, this field should develop constructively.

![Figure 4](https://onlinelibrary.wiley.com/cms/asset/84227fbf-0ea6-4563-b7bf-962ed7ec1751/cas16395-fig-0004-m.jpg)

**FIGURE 4** Schematic of LLM retrained to meet the needs of head and neck cancer patients undergoing radiation therapy (modified from Ref. [83](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0083)). The workflow and validation process with custom trained chatbots and external databases are shown. A specialized LLM-based model was proposed that was retrained using a high-quality external database running within the Gradio interface that facilitates ChatGPT-4 training with a custom external knowledge base. During the validation process, three certified radiation oncologists (RadOncs) specializing in the treatment of HN malignancies evaluated the answers to 20 questions generated by the LLM based on four criteria: accuracy, clarity, completeness, and relevance. An automated scoring method has also been developed to evaluate and score chatbot responses using GPT-4. The illustrations in this figure are from royalty-free Adobe Stock ([https://stock.adobe.com/jp/](https://stock.adobe.com/jp/)).

## 5 CHALLENGES IN CONDUCTING AI-BASED CANCER RESEARCH

Here we presented the current status of AI-based cancer research for clinical application. While the main focus was on successful AI-based cancer research, there are recurring challenges specific to medical AI.<sup>[15](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0015), [77](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0077)</sup> The first is “overfitting,” a condition in which the training error is small but the generalization error (the error when judging unknown data) is not. In the medical field, where the number of supervised data is limited, carefully judging the generalization performance of the constructed training unit is essential. The second is the “black box problem,” which refers to a situation in which the analysis process by AI is so complex that humans cannot understand it. This highlights the need to develop XAI/interpretable AI. The third issue is the “domain shift problem,” in which characteristics such as differences in the manufacturer, model number, and year of the medical equipment used, as well as differences in protocols at different facilities, can be stronger than the characteristics of the pathology, significantly affecting the robustness of the AI built as a result. The fourth issue is the “hallucination problem,” in which AI generates incorrect information, and should be noted in studies that utilize LLM.<sup>[85](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0085)</sup> Although we omit detailed descriptions in this review for reasons of space limitation, various countermeasures are being taken by us and others against the “overfitting,” “black box,” “domain shift,” and “hallucination” problems.<sup>[15](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0015), [71](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0071), [85](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0085), [86](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0086)</sup> In addition to technical issues, there are also related to legal systems and guidelines. Medical AI research and development involves the large-scale use of medical data, which is often sensitive personal information, resulting in many sensitive points in terms of privacy protection. In particular, as there are more opportunities to conduct cloud-based research when utilizing LLM, the utmost care must be taken to prevent the leakage of personal information. Furthermore, all medical devices using AI in clinical practice so far are “locked” AI medical devices with fixed algorithms that have been approved. To take full advantage of AI functions, “adaptive” AI medical devices that can learn and change through use must also be approved. The revised Pharmaceutical Affairs Law, which went into effect in Japan on September 1, 2020, introduced IDATEN (Improvement Design within Approval for Timely Evaluation and Notice) as an approval system for medical devices that appropriately considers the characteristics of medical devices that are continuously improved and enhanced as well as technological innovations such as AI.<sup>[87](https://onlinelibrary.wiley.com/doi/10.1111/cas.16395#cas16395-bib-0087)</sup> It is thus expected that “adaptive” AI medical devices will be approved in the near future.

## 6 CONCLUSION

Judging from its technological potential, there is no doubt that AI technology will be used in various aspects of cancer research in the future. Conversely, as mentioned above, there are multiple issues that need to be addressed. Thus, we believe that AI-based cancer research and its clinical application should not be rushed. Rather, considerable caution should be practiced. We would like to emphasize the need to rigorously verify the clinical utility of AI products by conducting appropriate clinical performance evaluation studies. Priority should be placed not on the interests of individual researchers, but on the benefits to patients and the public, and this cannot be pursued through short-sighted strategies. Thus, we believe that a common effort should be mobilized to advance the utilization of AI in cancer research, driven not only by experts in medicine and informatics, but also by experts in law, bioethics, sociology, and patient associations, aiming to benefit society through repeated discussion.

## AUTHOR CONTRIBUTIONS

**Ryuji Hamamoto:** Conceptualization; funding acquisition; investigation; project administration; visualization; writing – original draft; writing – review and editing. **Masaaki Komatsu:** Conceptualization; investigation; writing – review and editing. **Masayoshi Yamada:** Conceptualization; investigation; writing – review and editing. **Kazuma Kobayashi:** Conceptualization; investigation; writing – review and editing. **Masamichi Takahashi:** Conceptualization; investigation; writing – review and editing. **Mototaka Miyake:** Conceptualization; investigation; writing – review and editing. **Shunichi Jinnai:** Conceptualization; investigation; writing – review and editing. **Takafumi Koyama:** Conceptualization; investigation; writing – review and editing. **Nobuji Kouno:** Conceptualization; investigation; writing – review and editing. **Hidenori Machino:** Conceptualization; investigation; writing – review and editing. **Satoshi Takahashi:** Conceptualization; investigation; writing – review and editing. **Ken Asada:** Conceptualization; investigation; writing – review and editing. **Naonori Ueda:** Supervision; writing – review and editing. **Syuzo Kaneko:** Conceptualization; investigation; writing – review and editing.

## ACKNOWLEDGMENTS

The authors express their gratitude to the past and present members of the Hamamoto Laboratory.

## FUNDING INFORMATION

This work was supported by the Cabinet Office BRIDGE (programs for bridging the gap between R and D and the ideal society (Society 5.0) and generating economic and social value) and the RIKEN Center for the Advanced Intelligence Project.

## CONFLICT OF INTEREST STATEMENT

Dr. Ryuji Hamamoto is an editorial board member of *Cancer Science*. R.H. and M.K. have received research grants from Fujitsu Limited, and R.H. and K.K. have received research grants from the Fujifilm Corporation. The other authors declare no conflicts of interest.

## ETHICS STATEMENT

Approval of the research protocol by an Institutional Reviewer Board: N/A.

Informed Consent: N/A.

Registry and the Registration No. of the study/trial: N/A.

Animal Studies: N/A.

## References (87 total, showing 87)

1. LeCun Y, Bengio Y, Hinton G. Deep learning. *Nature*. 2015; 521: 436-444. [DOI](https://doi.org/10.1038/nature14539)

2. Pandey M, Fernandez M, Gentile F, et al. The transformational role of GPU computing and deep learning in drug discovery. *Nat Mach Intell*. 2022; 4: 211-221. [DOI](https://doi.org/10.1038/s42256-022-00463-x)

3. Elish MC, Boyd D. Situating methods in the magic of big data and AI. *Commun Monogr*. 2018; 85: 57-80. [DOI](https://doi.org/10.1080/03637751.2017.1375130)

4. Rosca C, Covrig B, Goanta C, van Dijck G, Spanakis G. Return of the AI: an analysis of legal research on artificial intelligence using topic modeling. Proceedings of the Natural Legal Language Processing Workshop. 2020 3–10.

5. Gupta S, Modgil S, Lee C-K, Sivarajah U. The future is yesterday: use of AI-driven facial recognition to enhance value in the travel and tourism industry. *Inf Syst Front*. 2023; 25: 1179-1195. [DOI](https://doi.org/10.1007/s10796-022-10271-8)

6. Moneus AM, Sahari Y. Artificial intelligence and human translation: a contrastive study based on legal texts. *Heliyon*. 2024; 10:e28106. [DOI](https://doi.org/10.1016/j.heliyon.2024.e28106)

7. Tan K, Wu J, Zhou H, Wang Y, Chen J. Integrating advanced computer Vision and AI algorithms for autonomous driving systems. *JTPES*. 2024; 4: 41-48.

8. U.S. Food and Drug Administration (FDA): Artificial intelligence and machine learning (AI/ML)-enabled medical devices. Accessed July 10, 2024. [https://www.fda.gov/medical-devices/software-medical-device-samd/artificial-intelligence-and-machine-learning-aiml-enabled-medical-devices](https://www.fda.gov/medical-devices/software-medical-device-samd/artificial-intelligence-and-machine-learning-aiml-enabled-medical-devices) 2024.

9. Vaswani A, Shazeer N, Parmar N, et al. Attention is all you need. *Adv Neural Inf Process Syst*. 2017; 30: 5998-6008.

10. Owens B. How nature readers are using ChatGPT. *Nature*. 2023; 615: 20. [DOI](https://doi.org/10.1038/d41586-023-00500-8)

11. Stokel-Walker C, Van Noorden R. What ChatGPT and generative AI mean for science. *Nature*. 2023; 614: 214-216. [DOI](https://doi.org/10.1038/d41586-023-00340-6)

12. Ichikawa T. Evolution of World's AI Governance Systems Driven by the Fourth AI Boom (ChatGPT): Social Risks of ChatGPT-type AI Systems and Trend of AI Regulation and Governance Policies in the World. *IIR Working paper*. 2023 WP#23-02.

13. Singhal K, Azizi S, Tu T, et al. Large language models encode clinical knowledge. *Nature*. 2023; 620: 172-180. [DOI](https://doi.org/10.1038/s41586-023-06291-2)

14. Tu T, Azizi S, Driess D, et al. Towards generalist biomedical AI. *NEJM Ai*. 2024; 1: AIoa2300138. [DOI](https://doi.org/10.1056/aioa2300138)

15. Hamamoto R, Suvarna K, Yamada M, et al. Application of artificial intelligence Technology in Oncology: towards the establishment of precision medicine. *Cancers (Basel)*. 2020; 12: 3532. [DOI](https://doi.org/10.3390/cancers12123532)

16. Yamada M, Saito Y, Yamada S, Kondo H, Hamamoto R. Detection of flat colorectal neoplasia by artificial intelligence: a systematic review. *Best Pract Res Clin Gastroenterol*. 2021; 52:101745. [DOI](https://doi.org/10.1016/j.bpg.2021.101745)

17. Yamada M, Saito Y, Imaoka H, et al. Development of a real-time endoscopic image diagnosis support system using deep learning technology in colonoscopy. *Sci Rep*. 2019; 9: 14465. [DOI](https://doi.org/10.1038/s41598-019-50567-5)

18. Kobayashi K, Hataya R, Kurose Y, et al. Decomposing Normal and abnormal features of medical images for content-based image retrieval of glioma imaging. *Med Image Anal*. 2021; 74:102227. [DOI](https://doi.org/10.1016/j.media.2021.102227)

19. Kobayashi K, Miyake M, Takahashi M, Hamamoto R. Observing deep radiomics for the classification of glioma grades. *Sci Rep*. 2021; 11: 10942. [DOI](https://doi.org/10.1038/s41598-021-90555-2)

20. Niazi MKK, Parwani AV, Gurcan MN. Digital pathology and artificial intelligence. *Lancet Oncol*. 2019; 20: e253-e261. [DOI](https://doi.org/10.1016/s1470-2045(19)30154-8)

21. Jinnai S, Yamazaki N, Hirano Y, Sugawara Y, Ohe Y, Hamamoto R. The development of a skin cancer classification system for pigmented skin lesions using deep learning. *Biomolecules*. 2020; 10: 1123. [DOI](https://doi.org/10.3390/biom10081123)

22. Asada K, Kobayashi K, Joutard S, et al. Uncovering prognosis-related genes and pathways by multi-omics analysis in lung cancer. *Biomolecules*. 2020; 10: 524. [DOI](https://doi.org/10.3390/biom10040524)

23. Kobayashi K, Bolatkan A, Shiina S, Hamamoto R. Fully-connected neural networks with reduced parameterization for predicting histological types of lung cancer from somatic mutations. *Biomolecules*. 2020; 10: 1249. [DOI](https://doi.org/10.3390/biom10091249)

24. Takahashi S, Asada K, Takasawa K, et al. Predicting deep learning based multi-omics parallel integration survival subtypes in lung cancer using reverse phase protein Array data. *Biomolecules*. 2020; 10: 1460. [DOI](https://doi.org/10.3390/biom10101460)

25. Edara DC, Vanukuri LP, Sistla V, Kolli VKK. Sentiment analysis and text categorization of cancer medical records with LSTM. *Ambient Intell Humaniz Comput*. 2023; 14: 5309-5325. [DOI](https://doi.org/10.1007/s12652-019-01399-8)

26. Santos T, Tariq A, Gichoya JW, Trivedi H, Banerjee I. Automatic classification of cancer pathology reports: a systematic review. *J Pathol Inform*. 2022; 13:100003. [DOI](https://doi.org/10.1016/j.jpi.2022.100003)

27. Plesner LL, Müller FC, Nybing JD, et al. Autonomous chest radiograph reporting using AI: estimation of clinical impact. *Radiology*. 2023; 307:e222268. [DOI](https://doi.org/10.1148/radiol.222268)

28. Verma M. Personalized medicine and cancer. *J Pers Med*. 2012; 2: 1-14. [DOI](https://doi.org/10.3390/jpm2010001)

29. Ginsburg GS, Phillips KA. Precision medicine: from science to value. *Health Aff*. 2018; 37: 694-701. [DOI](https://doi.org/10.1377/hlthaff.2017.1624)

30. Dlamini Z, Francies FZ, Hull R, Marima R. Artificial intelligence (AI) and big data in cancer and precision oncology. *Comput Struct Biotechnol J*. 2020; 18: 2300-2311. [DOI](https://doi.org/10.1016/j.csbj.2020.08.019)

31. Hamamoto R, Koyama T, Kouno N, et al. Introducing AI to the molecular tumor board: one direction toward the establishment of precision medicine using large-scale cancer clinical and biological information. *Exp Hematol Oncol*. 2022; 11: 82. [DOI](https://doi.org/10.1186/s40164-022-00333-7)

32. McCorduck P, Cfe C. Machines Who Think: A Personal Inquiry into the History and Prospects of Artificial Intelligence. AK Peters/CRC Press; 2004. [DOI](https://doi.org/10.1201/9780429258985)

33. Kaplan A, Haenlein M. Siri, Siri, in my hand: Who's the fairest in the land? On the interpretations, illustrations, and implications of artificial intelligence. *Bus Horiz*. 2019; 62: 15-25. [DOI](https://doi.org/10.1016/j.bushor.2018.08.004)

34. Yanase J, Triantaphyllou E. A systematic survey of computer-aided diagnosis in medicine: past and present developments. *Expert Syst Appl*. 2019; 138:112821. [DOI](https://doi.org/10.1016/j.eswa.2019.112821)

35. Shortliffe EH, Buchanan BG. A model of inexact reasoning in medicine. *Math Biosci*. 1975; 23: 351-379. [DOI](https://doi.org/10.1016/0025-5564(75)90047-4)

36. Shortliffe EH. Mycin: a knowledge-based computer program applied to infectious diseases. Proceedings of the Annual Symposium on Computer Application in Medical Care. 1977 66.

37. Yu VL, Fagan LM, Wraith SM, et al. Antimicrobial selection by a computer. A blinded evaluation by infectious diseases experts. *JAMA*. 1979; 242: 1279-1282. [DOI](https://doi.org/10.1001/jama.1979.03300120033020)

38. Laudon KC, Laudon JP. Management information systems: managing the digital firm. Pearson Educación; 2004.

39. Kim SJ, Moon WK, Kim S-Y, Chang JM, Kim SM, Cho N. Comparison of two software versions of a commercially available computer-aided detection (CAD) system for detecting breast cancer. *Acta Radiol*. 2010; 51: 482-490. [DOI](https://doi.org/10.3109/02841851003709490)

40. Li F, Engelmann R, Doi K, MacMahon H. True detection versus “accidental” detection of small lung cancer by a computer-aided detection (CAD) program on chest radiographs. *J Digit Imaging*. 2010; 23: 66-72. [DOI](https://doi.org/10.1007/s10278-009-9201-0)

41. Fenton JJ, Green P, Baldwin L-M. Internal validation of procedure codes on Medicare claims for digital mammograms and computer-aided detection. *Cancer Epidemiol Biomarkers Prev*. 2009; 18: 2186-2189. [DOI](https://doi.org/10.1158/1055-9965.epi-09-0338)

42. He K, Zhang X, Ren S, Sun J. Delving Deep into Rectifiers: Surpassing Human-Level Performance on ImageNet Classification. Proceedings of the 2015 IEEE International Conference on Computer Vision (ICCV). 2015 1026–1034.

43. Fu MC. Simulation-based algorithms for Markov decision processes: Monte Carlo tree search from AlphaGo to AlphaZero. *Asia-Pac J Oper Res*. 2019; 36:1940009. [DOI](https://doi.org/10.1142/s0217595919400098)

44. van Leeuwen KG, Schalekamp S, Rutten MJ, van Ginneken B, de Rooij M. Artificial intelligence in radiology: 100 commercially available products and their scientific evidence. *Eur Radiol*. 2021; 31: 3797-3804. [DOI](https://doi.org/10.1007/s00330-021-07892-z)

45. Li H, Zhuang S, Li D-a, Zhao J, Ma Y. Benign and malignant classification of mammogram images based on deep learning. *Biomed*. 2019; 51: 347-354.

46. Jeyaraj PR, Samuel Nadar ER. Computer-assisted medical image classification for early diagnosis of oral cancer employing deep learning algorithm. *J Cancer Res Clin Oncol*. 2019; 145: 829-837. [DOI](https://doi.org/10.1007/s00432-018-02834-7)

47. Cai L, Gao J, Zhao D. A review of the application of deep learning in medical image classification and segmentation. *Ann Transl Med*. 2020; 8: 713. [DOI](https://doi.org/10.21037/atm.2020.02.44)

48. Galbusera F, Cina A. Image annotation and curation in radiology: an overview for machine learning practitioners. *Eur Radiol Exp*. 2024; 8: 11. [DOI](https://doi.org/10.1186/s41747-023-00408-y)

49. Willemink MJ, Koszek WA, Hardell C, et al. Preparing medical imaging data for machine learning. *Radiology*. 2020; 295: 4-15. [DOI](https://doi.org/10.1148/radiol.2020192224)

50. Das A, Devarampati VK, Nair MS. NAS-SGAN: a semi-supervised generative adversarial network model for atypia scoring of breast cancer histopathological images. *IEEE J Biomed Health Inform*. 2021; 26: 2276-2287. [DOI](https://doi.org/10.1109/jbhi.2021.3131103)

51. Pang T, Wong JHD, Ng WL, Chan CS. Semi-supervised GAN-based radiomics model for data augmentation in breast ultrasound mass classification. *Comput Methods Prog Biomed*. 2021; 203:106018. [DOI](https://doi.org/10.1016/j.cmpb.2021.106018)

52. Hossain E, Abdelrahim M, Tanasescu A, et al. Performance of a novel computer-aided diagnosis system in the characterization of colorectal polyps, and its role in meeting preservation and incorporation of valuable endoscopic innovations standards set by the American Society of Gastrointestinal Endoscopy. *DEN Open*. 2023; 3:e178. [DOI](https://doi.org/10.1002/deo2.178)

53. Mori Y, Neumann H, Misawa M, Se K, Bretthauer M. Artificial intelligence in colonoscopy-now on the market. What's next? *J Gastroenterol Hepatol*. 2021; 36: 7-11. [DOI](https://doi.org/10.1111/jgh.15339)

54. Desai M, Ausk K, Brannan D, et al. Use of a novel artificial intelligence system leads to the detection of significantly higher number of adenomas during screening and surveillance colonoscopy: results from a large, Prospective, US multi-center, randomized clinical trial. *Am J Gastroenterol*. 2024; 119: 1383-1391. [DOI](https://doi.org/10.14309/ajg.0000000000002664)

55. Ministry of Economy TaIM. Medical and Welfare Equipment Industry Policy at the Ministry of Economy, Trade and Industry. 2018 [https://www.med-device.jp/pdf/20210218-kaigi\_11\_meti.pdf](https://www.med-device.jp/pdf/20210218-kaigi_11_meti.pdf)

56. National Cancer Center Japan. AI-Based Real-Time Endoscopy Diagnostic Support System Development Aiming to Avoid Missed Colonoscopy. NCC Press Release; 2017 [https://www.ncc.go.jp/jp/information/pr\_release/2017/0710/index.html](https://www.ncc.go.jp/jp/information/pr_release/2017/0710/index.html)

57. Byrne MF, Critchley-Thorne RJ. Move Over, Colon. It's time for the esophagus to take center stage for artificial intelligence and computer-aided detection of Barrett's! *Gastroenterology*. 2021; 161: 802-804. [DOI](https://doi.org/10.1053/j.gastro.2021.06.071)

58. Abdelrahim M, Saiko M, Maeda N, et al. Development and validation of artificial neural networks model for detection of Barrett's neoplasia: a multicenter pragmatic nonrandomized trial (with video). *Gastrointest Endosc*. 2023; 97: 422-434. [DOI](https://doi.org/10.1016/j.gie.2022.10.031)

59. Yamada M, Shino R, Kondo H, et al. Robust automated prediction of the revised Vienna classification in colonoscopy using deep learning: development and initial external validation. *J Gastroenterol*. 2022; 57: 879-889. [DOI](https://doi.org/10.1007/s00535-022-01908-1)

60. Fujimoto A, Higuchi K, Akimoto T, et al. Effect of an artificial intelligence-assisted endoscopy in the diagnosis of superficial gastric neoplasms: a multicenter PROSPECTIVE randomized CONTROL trial (gastro-ai-study). *Gastrointest Endosc*. 2024; 99: AB21. [DOI](https://doi.org/10.1016/j.gie.2024.04.672)

61. Kawaguchi RK, Takahashi M, Miyake M, et al. Assessing versatile machine learning models for glioma Radiogenomic studies across hospitals. *Cancers (Basel)*. 2021; 13: 3611. [DOI](https://doi.org/10.3390/cancers13143611)

62. Paudyal R, Shah AD, Akin O, et al. Artificial intelligence in CT and MR imaging for oncological applications. *Cancer*. 2023; 15: 2573. [DOI](https://doi.org/10.3390/cancers15092573)

63. Tariq A, Purkayastha S, Padmanaban GP, et al. Current clinical applications of artificial intelligence in radiology and their best supporting evidence. *J Am Coll Radiol*. 2020; 17: 1371-1381. [DOI](https://doi.org/10.1016/j.jacr.2020.08.018)

64. National Cancer Center Japan. Jointly developed AI development platform. NCC Press Release. 2021 [https://www.ncc.go.jp/jp/information/pr\_release/2021/0416/index.html](https://www.ncc.go.jp/jp/information/pr_release/2021/0416/index.html)

65. National Cancer Center Japan. Jointly developed AI technology to precisely extract suspected glioma regions from MRI images. NCC Press Release. 2024 [https://www.ncc.go.jp/jp/information/pr\_release/2024/0228/index.html](https://www.ncc.go.jp/jp/information/pr_release/2024/0228/index.html)

66. Komatsu M, Sakai A, Dozen A, et al. Towards clinical application of artificial intelligence in ultrasound imaging. *Biomedicine*. 2021; 9: 720.

67. Dozen A, Komatsu M, Sakai A, et al. Image segmentation of the ventricular septum in fetal cardiac ultrasound videos based on deep learning using time-series information. *Biomolecules*. 2020; 10: 1526. [DOI](https://doi.org/10.3390/biom10111526)

68. Shozu K, Komatsu M, Sakai A, et al. Model-agnostic method for Thoracic Wall segmentation in fetal ultrasound videos. *Biomolecules*. 2020; 10: 1691. [DOI](https://doi.org/10.3390/biom10121691)

69. Yasutomi S, Arakaki T, Matsuoka R, et al. Shadow estimation for ultrasound images using auto-encoding structures and synthetic shadows. *Appl Sci*. 2021; 11: 1127. [DOI](https://doi.org/10.3390/app11031127)

70. Komatsu M, Sakai A, Komatsu R, et al. Detection of cardiac structural abnormalities in fetal ultrasound videos using deep learning. *Appl Sci*. 2021; 11: 371. [DOI](https://doi.org/10.3390/app11010371)

71. Sakai A, Komatsu M, Komatsu R, et al. Medical professional enhancement using explainable artificial intelligence in fetal cardiac ultrasound screening. *Biomedicine*. 2022; 10:551.

72. Bera K, Schalper KA, Rimm DL, Velcheti V, Madabhushi A. Artificial intelligence in digital pathology—new tools for diagnosis and precision oncology. *Nat Rev Clin Oncol*. 2019; 16: 703-715. [DOI](https://doi.org/10.1038/s41571-019-0252-y)

73. Coudray N, Ocampo PS, Sakellaropoulos T, et al. Classification and mutation prediction from non-small cell lung cancer histopathology images using deep learning. *Nat Med*. 2018; 24: 1559-1567. [DOI](https://doi.org/10.1038/s41591-018-0177-5)

74. Echle A, Rindtorff NT, Brinker TJ, Luedde T, Pearson AT, Kather JN. Deep learning in cancer pathology: a new generation of clinical biomarkers. *Br J Cancer*. 2021; 124: 686-696. [DOI](https://doi.org/10.1038/s41416-020-01122-x)

75. Goyal M, Knackstedt T, Yan S, Hassanpour S. Artificial intelligence-based image classification methods for diagnosis of skin cancer: challenges and opportunities. *Comput Biol Med*. 2020; 127:104065. [DOI](https://doi.org/10.1016/j.compbiomed.2020.104065)

76. Tschandl P, Rinner C, Apalla Z, et al. Human–computer collaboration for skin cancer recognition. *Nat Med*. 2020; 26: 1229-1234. [DOI](https://doi.org/10.1038/s41591-020-0942-0)

77. Hamamoto R, Komatsu M, Takasawa K, Asada K, Kaneko S. Epigenetics analysis and integrated analysis of multiomics data, including epigenetic data, using artificial intelligence in the era of precision medicine. *Biomolecules*. 2020; 10: 62. [DOI](https://doi.org/10.3390/biom10010062)

78. He X, Liu X, Zuo F, Shi H, Jing J. Artificial intelligence-based multi-omics analysis fuels cancer precision medicine. *Semin Cancer Biol*. 2023; 88: 187-200. [DOI](https://doi.org/10.1016/j.semcancer.2022.12.009)

79. Li S, Harner EJ, Adjeroh DA. Random KNN feature selection-a fast and stable alternative to random forests. *BMC Bioinformatics*. 2011; 12: 1-11. [DOI](https://doi.org/10.1186/1471-2105-12-450)

80. Savova GK, Danciu I, Alamudun F, et al. Use of natural language processing to extract clinical cancer phenotypes from electronic medical records. *Cancer Res*. 2019; 79: 5463-5470. [DOI](https://doi.org/10.1158/0008-5472.can-19-0579)

81. Wang L, Luo L, Wang Y, Wampfler J, Yang P, Liu H. Natural language processing for populating lung cancer clinical research data. *BMC Med Inform Decis Mak*. 2019; 19: 1-10. [DOI](https://doi.org/10.1186/s12911-018-0723-6)

82. Aramaki E, Miyabe M, Honda C, et al. KOTOBAKARI study: using natural language processing of patient short narratives to detect cancer related cognitive impairment. MEDINFO 2019: Health and Wellbeing e-Networks for all. IOS Press; 2019: 1111-1115.

83. Zhu L, Rong Y, McGee LA, Rwigema J-CM, Patel SH. Testing and validation of a custom retrained large language model for the supportive care of HN patients with external knowledge base. *Cancers (Basel)*. 2024; 16:2311. [DOI](https://doi.org/10.3390/cancers16132311)

84. Khene ZE, Bigot P, Mathieu R, Roupret M, Bensalah K, French Committee of Urologic Oncology. Development of a personalized chat model based on the European Association of Urology oncology guidelines: harnessing the power of generative artificial intelligence in clinical practice. *Eur Urol Oncol*. 2024; 7: 160-162. [DOI](https://doi.org/10.1016/j.euo.2023.06.009)

85. Farquhar S, Kossen J, Kuhn L, Gal Y. Detecting hallucinations in large language models using semantic entropy. *Nature*. 2024; 630: 625-630. [DOI](https://doi.org/10.1038/s41586-024-07421-0)

86. Takahashi S, Takahashi M, Kinoshita M, et al. Fine-tuning approach for segmentation of gliomas in brain magnetic resonance images with a machine learning method to normalize image differences among facilities. *Cancers (Basel)*. 2021; 13: 1415. [DOI](https://doi.org/10.3390/cancers13061415)

87. Murakami M. Overview of medical device regulations and recent updates. *JNIPH*. 2022; 71: 156-162.
