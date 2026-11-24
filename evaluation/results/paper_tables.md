# Quantitative Evaluation Results for Sabha Smart Classroom

**Evaluation Date:** 2026-11-24 00:38:53
**ASR Model:** Groq `whisper-large-v3` (`/audio/translations`)
**Generation Model:** Groq `openai/gpt-oss-20b`
**Semantic Similarity Model:** `sentence-transformers/all-MiniLM-L6-v2`

---

## Table 1: Speech-to-English Transcription & Translation Accuracy

| Sample ID | Category | Audio Duration (s) | WER (%) | CER (%) | Word Accuracy (%) | Semantic Similarity (%) |
|:---|:---|:---:|:---:|:---:|:---:|:---:|
| `eng_01` | Pure English | 76.08 | 1.95% | 0.79% | 98.05% | **97.08%** |
| `eng_02` | Pure English | 70.20 | 8.74% | 4.48% | 91.26% | **98.98%** |
| **Pure English Mean** | **Subtotal** | **146.28** | **5.34%** | **2.64%** | **94.66%** | **98.03%** |
| `mix_01` | Code-Switched Kanglish | 60.01 | 41.04% | 22.76% | 58.96% | **94.49%** |
| `mix_02` | Code-Switched Kanglish | 84.86 | 35.60% | 23.32% | 64.40% | **93.07%** |
| **Code-Switched Mean** | **Subtotal** | **144.87** | **38.32%** | **23.04%** | **61.68%** | **93.78%** |
| **Overall / Mean** | **All Samples** | **291.15** | **21.83%** | **12.84%** | **78.17%** | **95.91%** |

## Table 2: End-to-End Pipeline Latency & Structured Learning Material Yield

| Sample ID | Category | STT Latency (s) | Real-Time Factor (RTF) | LLM Latency (s) | Total Latency (s) | Flashcards | Quiz MCQs | Glossary Terms | Schema Validity (%) |
|:---|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `eng_01` | Pure English | 2.50 | 0.0328 | 1.91 | 4.41 | 1 | 1 | 5 | 100.0% |
| `eng_02` | Pure English | 3.99 | 0.0569 | 1.95 | 5.94 | 3 | 2 | 2 | 100.0% |
| **Pure English Subtotal** | **Subtotal** | **6.49** | **0.0449** | **3.86** | **10.35** | **4** | **3** | **7** | **100.0%** |
| `mix_01` | Code-Switched Kanglish | 2.78 | 0.0464 | 1.58 | 4.37 | 3 | 1 | 3 | 100.0% |
| `mix_02` | Code-Switched Kanglish | 5.12 | 0.0603 | 2.74 | 7.86 | 4 | 2 | 4 | 100.0% |
| **Code-Switched Subtotal** | **Subtotal** | **7.90** | **0.0533** | **4.32** | **12.23** | **7** | **3** | **7** | **100.0%** |
| **Overall / Total** | **All Samples** | **14.39** | **0.0491** | **8.18** | **22.58** | **11** | **6** | **14** | **100.0%** |

## Table 3: Impact of Subject-Glossary Prompt Biasing on Transcription/Translation Accuracy

| Sample ID | Category | Baseline WER (%) | Guided WER (%) | WER Delta | Baseline Sim. (%) | Guided Sim. (%) | Sim. Delta |
|:---|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| `eng_01` | Pure English | 1.95% | 1.46% | **-0.49%** | 97.08% | 93.04% | **-4.04%** |
| `eng_02` | Pure English | 8.74% | 5.83% | **-2.91%** | 98.98% | 99.02% | **+0.04%** |
| **Pure English Mean** | **Subtotal** | **5.34%** | **3.65%** | **-1.70%** | **98.03%** | **96.03%** | **-2.00%** |
| `mix_01` | Code-Switched Kanglish | 41.04% | 47.76% | **+6.72%** | 94.49% | 95.93% | **+1.44%** |
| `mix_02` | Code-Switched Kanglish | 35.60% | 52.36% | **+16.75%** | 93.07% | 84.02% | **-9.05%** |
| **Code-Switched Mean** | **Subtotal** | **38.32%** | **50.06%** | **+11.73%** | **93.78%** | **89.97%** | **-3.81%** |
| **Overall / Mean** | **All Samples** | **21.83%** | **26.85%** | **+5.02%** | **95.91%** | **93.00%** | **-2.90%** |
