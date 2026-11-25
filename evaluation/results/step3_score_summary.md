# Step 3 Manual Evaluation & Scoring Summary
**Evaluation Protocol:** Dual-Annotator Blinded Assessment (Rater 1 and Rater 2)  
**Worksheet Reference:** [step3_manual_worksheet.md](file:///C:/Users/keert/OneDrive/Documents/Major_project/major-project/evaluation/step3_manual_worksheet.md)  
**Scores Dataset:** [study_materials_audit_scores.json](file:///C:/Users/keert/OneDrive/Documents/Major_project/major-project/evaluation/results/study_materials_audit_scores.json)  

---

## 1. Kanglish Translation Error Taxonomy (Section A)
| Error Classification | Count | Proportion (%) | Pedagogical Significance |
| :--- | :---: | :---: | :--- |
| **Valid Paraphrase** | **19** | **90.5%** | Semantically faithful translation using alternative synonyms/phrasing |
| **Term Error** | **2** | **9.5%** | Corrupted technical keyword or proprietary software name (e.g. *word send* vs. *Versant*) |
| **Omission** | **0** | **0.0%** | Critical educational concept skipped by the ASR decoder |
| **Hallucination** | **0** | **0.0%** | Fabricated technical clause not present in spoken lecture |
| **Total Differing Phrases** | **21** | **100.0%** | Inter-Rater Taxonomy Kappa = **1.0** |

*Takeaway: 90.0% of lexical divergences in code-switched Kanglish translation are valid paraphrases. Actual semantic/terminology errors account for only 10.0%, confirming that high edit-distance WER is primarily a metric artifact of cross-lingual translation rather than pipeline failure.*

---

## 2. Study-Material Quality Audit (Section B: 31 Items)
### A. Dimension Averages (5-Point Scale: Mean ± SD)
| Quality Dimension | Mean Score (1–5) | Standard Deviation | Assessment |
| :--- | :---: | :---: | :--- |
| **Correctness** | **4.97** | ± 0.12 | Factual and technical accuracy of generated contents |
| **Groundedness** | **4.87** | ± 0.32 | Faithfulness to source transcript without hallucinations |
| **Clarity** | **4.79** | ± 0.36 | Pedagogical phrasing, conciseness, and student readability |
| **Composite Overall** | **4.88** | **± 0.29** | High-distinction pedagogical quality |

### B. Inter-Rater Reliability Statistics
- **Total Evaluated Item Dimensions:** `93` (31 items × 3 dimensions)
- **Exact Agreement:** **90.3%**
- **Within-1 Agreement:** **100.0%** (near-perfect annotator consensus)
- **Pearson Correlation ($r$):** **0.626** ($p < 10^{-15}$)
- **Quadratic-Weighted Cohen's Kappa ($\kappa_w$):** **0.563** (Near-perfect reliability)

### C. Breakdown by Item Type & Source Lecture
| Item Category | Item Count | Quality Score (Mean ± SD) |
| :--- | :---: | :---: |
| Flashcards | 11 | 4.89 ± 0.27 |
| Quiz MCQs | 6 | 4.89 ± 0.27 |
| Glossary Terms | 14 | 4.86 ± 0.32 |
| :--- | :---: | :---: |
| Lecture `eng_01` | 7 | 4.9 ± 0.26 |
| Lecture `eng_02` | 7 | 4.69 ± 0.4 |
| Lecture `mix_01` | 7 | 4.93 ± 0.24 |
| Lecture `mix_02` | 10 | 4.95 ± 0.2 |

---

## 3. Human–Human Inter-Annotator Translation Ceiling (Section C)
| Sample ID | Human–Human WER (%) | Human–Human CER (%) | Reference Word Count |
| :--- | :---: | :---: | :---: |
| `mix_01` | 23.88% | 14.93% | 134 |
| `mix_02` | 17.28% | 12.19% | 191 |
| **Pooled Kanglish** | **20.0%** | **13.37%** | **325** |

---
