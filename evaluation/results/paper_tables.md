# Quantitative Evaluation Results for Sabha Smart Classroom

**Evaluation Date:** 2026-11-23 16:42:08
**ASR Model:** Groq `whisper-large-v3` (`/audio/translations`)
**Generation Model:** Groq `openai/gpt-oss-20b`

---

## Table 1: Speech-to-English Transcription & Translation Accuracy

| Sample ID | Category | Audio Duration (s) | WER (%) | CER (%) | Word Accuracy (%) |
|:---|:---|:---:|:---:|:---:|:---:|
| `eng_01` | Pure English | 76.08 | 1.95% | 0.79% | 98.05% |
| `mix_01` | Code-Switched Kanglish | 60.01 | 41.04% | 22.76% | 58.96% |
| **Overall / Mean** | **—** | **136.09** | **21.50%** | **11.78%** | **78.50%** |

## Table 2: End-to-End Pipeline Latency & Structured Learning Material Yield

| Sample ID | STT Latency (s) | Real-Time Factor (RTF) | LLM Latency (s) | Total Latency (s) | Flashcards | Quiz MCQs | Glossary Terms | Schema Validity (%) |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `eng_01` | 2.60 | 0.0342 | 3.31 | 5.91 | 2 | 1 | 2 | 100.0% |
| `mix_01` | 4.22 | 0.0703 | 2.52 | 6.75 | 2 | 1 | 2 | 100.0% |
| **Overall / Total** | **6.82** | **0.0523** | **5.83** | **12.66** | **4** | **2** | **4** | **100.0%** |
