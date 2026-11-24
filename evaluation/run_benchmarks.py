"""Quantitative Evaluation Suite for Sabha Smart Classroom Platform.

Evaluates 4 representative lecture clips:
- eng_01, eng_02 (Pure English technical engineering lectures)
- mix_01, mix_02 (Code-switched Kannada-English / Kanglish engineering lectures)

Metrics:
1. Speech-to-Text / Translation accuracy (WER, CER, Word Accuracy).
2. Semantic similarity (all-MiniLM-L6-v2 cosine similarity between reference and hypothesis).
3. Pipeline latency and Real-Time Factor (RTF).
4. Structured study-material generation yield and schema validity.
5. Subject-glossary prompt ablation (Baseline vs. Guided WER, CER, Semantic Sim).

Outputs:
- <stem>_hypothesis.txt and <stem>_hypothesis_glossary.txt for all clips
- metrics.csv (all raw metrics per sample)
- paper_tables.md (Table 1: Accuracy & Semantic Sim, Table 2: Latency & Yield, Table 3: Glossary Prompt Ablation, with Category and Overall Means)
"""

import csv
import os
import re
import sys
import time
from pathlib import Path
from typing import Dict, Any, List

# Ensure backend directory is in sys.path
EVAL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = EVAL_DIR.parent
BACKEND_DIR = PROJECT_ROOT / "backend"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Load backend environment variables
from dotenv import load_dotenv
load_dotenv(BACKEND_DIR / ".env")

import jiwer
from sentence_transformers import SentenceTransformer, util
from app.core.config import settings
from app.services.audio_chunking_service import get_audio_duration_seconds
from app.services.transcription_service import translate_audio_to_english
from app.services.generation_service import (
    segment_transcript_into_topics,
    build_topic_segment_prompt,
    call_groq_llm,
    parse_and_validate_generation_json,
)

# Load SentenceTransformer model once at startup
print("[+] Initializing SentenceTransformer('all-MiniLM-L6-v2')...")
embed_model = SentenceTransformer("all-MiniLM-L6-v2")


def normalize_text(text: str) -> str:
    """Standard ASR text normalization: lowercase, remove punctuation, collapse extra whitespace."""
    if not text:
        return ""
    text = text.lower()
    # Replace non-alphanumeric characters (excluding whitespace) with a space
    text = re.sub(r"[^\w\s]", " ", text)
    # Collapse multiple whitespaces and strip
    text = re.sub(r"\s+", " ", text).strip()
    return text


def run_benchmark_for_sample(
    sample_id: str,
    category: str,
    domain_glossary_prompt: str,
    audio_path: Path,
    ground_truth_path: Path,
    results_dir: Path,
) -> Dict[str, Any]:
    """Execute end-to-end benchmark on a single audio sample, including baseline and glossary ablation."""
    print(f"\n==================================================")
    print(f"Benchmarking Sample: {sample_id} ({category})")
    print(f"Audio file: {audio_path}")
    print(f"==================================================")

    # 1. Measure exact audio duration
    audio_duration_sec = get_audio_duration_seconds(str(audio_path))
    print(f"[1/5] Audio Duration: {audio_duration_sec:.2f} s")

    # Load ground truth text
    if not ground_truth_path.exists():
        raise FileNotFoundError(f"Ground truth not found: {ground_truth_path}")

    with open(ground_truth_path, "r", encoding="utf-8") as f:
        reference_raw = f.read().strip()
    ref_norm = normalize_text(reference_raw)
    ref_emb = embed_model.encode(reference_raw, convert_to_tensor=True)

    # 2. Baseline STT Translation (without glossary prompt)
    print(f"[2/5] Running Baseline STT Translation via Groq ({settings.GROQ_MODEL})...")
    stt_start_time = time.perf_counter()
    stt_result = translate_audio_to_english(str(audio_path), filename=audio_path.name, prompt=None)
    stt_latency_sec = time.perf_counter() - stt_start_time
    stt_rtf = stt_latency_sec / audio_duration_sec if audio_duration_sec > 0 else 0.0

    hypothesis_raw = stt_result.get("text", "").strip()
    print(f"      Baseline STT Latency: {stt_latency_sec:.2f} s | RTF: {stt_rtf:.4f}")

    # Save baseline hypothesis transcript
    hypothesis_path = results_dir / f"{sample_id}_hypothesis.txt"
    with open(hypothesis_path, "w", encoding="utf-8") as f:
        f.write(hypothesis_raw + "\n")
    print(f"      Baseline Hypothesis saved to: {hypothesis_path.name}")

    # Compute baseline ASR metrics
    hyp_norm = normalize_text(hypothesis_raw)
    wer = jiwer.wer(ref_norm, hyp_norm)
    cer = jiwer.cer(ref_norm, hyp_norm)
    wer_pct = wer * 100.0
    cer_pct = cer * 100.0
    word_acc_pct = max(0.0, 100.0 - wer_pct)

    # Compute baseline semantic similarity
    hyp_emb = embed_model.encode(hypothesis_raw, convert_to_tensor=True)
    semantic_sim_pct = round(util.cos_sim(ref_emb, hyp_emb).item() * 100.0, 2)
    print(
        f"      Baseline Metrics: WER = {wer_pct:.2f}% | CER = {cer_pct:.2f}% | "
        f"Word Acc = {word_acc_pct:.2f}% | Semantic Sim = {semantic_sim_pct:.2f}%"
    )

    # 3. Glossary-Guided STT Translation (Ablation Pass)
    print(f"[3/5] Running Glossary-Guided STT Translation with Domain Prompt...")
    print(f"      Prompt: \"{domain_glossary_prompt}\"")
    stt_guided_start_time = time.perf_counter()
    stt_guided_result = translate_audio_to_english(
        str(audio_path), filename=audio_path.name, prompt=domain_glossary_prompt
    )
    stt_guided_latency_sec = time.perf_counter() - stt_guided_start_time

    hypothesis_guided_raw = stt_guided_result.get("text", "").strip()
    hypothesis_guided_path = results_dir / f"{sample_id}_hypothesis_glossary.txt"
    with open(hypothesis_guided_path, "w", encoding="utf-8") as f:
        f.write(hypothesis_guided_raw + "\n")
    print(f"      Guided Hypothesis saved to: {hypothesis_guided_path.name}")

    # Compute guided ASR metrics
    hyp_guided_norm = normalize_text(hypothesis_guided_raw)
    guided_wer = jiwer.wer(ref_norm, hyp_guided_norm)
    guided_cer = jiwer.cer(ref_norm, hyp_guided_norm)
    guided_wer_pct = guided_wer * 100.0
    guided_cer_pct = guided_cer * 100.0
    guided_word_acc_pct = max(0.0, 100.0 - guided_wer_pct)

    # Compute guided semantic similarity
    hyp_guided_emb = embed_model.encode(hypothesis_guided_raw, convert_to_tensor=True)
    guided_semantic_sim_pct = round(util.cos_sim(ref_emb, hyp_guided_emb).item() * 100.0, 2)

    wer_delta = round(guided_wer_pct - wer_pct, 2)
    sim_delta = round(guided_semantic_sim_pct - semantic_sim_pct, 2)
    print(
        f"      Guided Metrics: WER = {guided_wer_pct:.2f}% (Δ {wer_delta:+.2f}%) | "
        f"Semantic Sim = {guided_semantic_sim_pct:.2f}% (Δ {sim_delta:+.2f}%)"
    )

    # 4. Study Material Generation Pipeline (from Baseline Transcript)
    print(f"[4/5] Running Structured Generation via Groq ({settings.GROQ_LLM_MODEL})...")
    llm_start_time = time.perf_counter()
    segments = segment_transcript_into_topics(hypothesis_raw)
    if not segments:
        segments = [{"segment_index": 0, "text": hypothesis_raw}]

    total_segments = len(segments)
    flashcards_count = 0
    quizzes_count = 0
    glossary_count = 0
    valid_segments_count = 0

    for idx, seg in enumerate(segments):
        prompt = build_topic_segment_prompt(seg["text"], segment_index=idx, total_segments=total_segments)
        response_text = call_groq_llm(prompt)
        try:
            parsed = parse_and_validate_generation_json(response_text)
            flashcards_count += len(parsed.get("flashcards", []))
            quizzes_count += len(parsed.get("quizzes", []))
            glossary_count += len(parsed.get("glossary", []))
            valid_segments_count += 1
        except Exception as e:
            print(f"      Warning: Schema validation error on segment {idx}: {e}")

    llm_latency_sec = time.perf_counter() - llm_start_time
    total_pipeline_latency_sec = stt_latency_sec + llm_latency_sec
    schema_valid = (valid_segments_count == total_segments)
    schema_valid_pct = (valid_segments_count / total_segments) * 100.0

    print(f"[5/5] Pipeline Summary:")
    print(f"      STT: {stt_latency_sec:.2f} s | LLM: {llm_latency_sec:.2f} s | Total: {total_pipeline_latency_sec:.2f} s")
    print(f"      Yield: {flashcards_count} Flashcards, {quizzes_count} Quizzes, {glossary_count} Glossary Terms")
    print(f"      Schema Validity: {schema_valid_pct:.1f}%")

    return {
        "sample_id": sample_id,
        "category": category,
        "audio_duration_sec": round(audio_duration_sec, 2),
        "stt_latency_sec": round(stt_latency_sec, 2),
        "stt_rtf": round(stt_rtf, 4),
        "wer_pct": round(wer_pct, 2),
        "cer_pct": round(cer_pct, 2),
        "word_acc_pct": round(word_acc_pct, 2),
        "semantic_similarity_pct": round(semantic_sim_pct, 2),
        "guided_wer_pct": round(guided_wer_pct, 2),
        "guided_cer_pct": round(guided_cer_pct, 2),
        "guided_word_acc_pct": round(guided_word_acc_pct, 2),
        "guided_semantic_similarity_pct": round(guided_semantic_sim_pct, 2),
        "wer_delta": wer_delta,
        "sim_delta": sim_delta,
        "llm_latency_sec": round(llm_latency_sec, 2),
        "total_pipeline_latency_sec": round(total_pipeline_latency_sec, 2),
        "flashcards_count": flashcards_count,
        "quizzes_count": quizzes_count,
        "glossary_count": glossary_count,
        "schema_valid": schema_valid,
        "schema_valid_pct": round(schema_valid_pct, 1),
    }


def compute_category_stats(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute aggregate sums and means for a subset of metric dictionaries."""
    n = len(items)
    if n == 0:
        return {}
    return {
        "count": n,
        "total_duration": sum(m["audio_duration_sec"] for m in items),
        "mean_wer": sum(m["wer_pct"] for m in items) / n,
        "mean_cer": sum(m["cer_pct"] for m in items) / n,
        "mean_word_acc": sum(m["word_acc_pct"] for m in items) / n,
        "mean_semantic_sim": sum(m["semantic_similarity_pct"] for m in items) / n,
        "total_stt_latency": sum(m["stt_latency_sec"] for m in items),
        "mean_rtf": sum(m["stt_rtf"] for m in items) / n,
        "total_llm_latency": sum(m["llm_latency_sec"] for m in items),
        "total_pipeline_latency": sum(m["total_pipeline_latency_sec"] for m in items),
        "total_flashcards": sum(m["flashcards_count"] for m in items),
        "total_quizzes": sum(m["quizzes_count"] for m in items),
        "total_glossary": sum(m["glossary_count"] for m in items),
        "mean_schema_valid_pct": sum(m["schema_valid_pct"] for m in items) / n,
        "mean_guided_wer": sum(m["guided_wer_pct"] for m in items) / n,
        "mean_wer_delta": sum(m["wer_delta"] for m in items) / n,
        "mean_guided_sim": sum(m["guided_semantic_similarity_pct"] for m in items) / n,
        "mean_sim_delta": sum(m["sim_delta"] for m in items) / n,
    }


def generate_reports(metrics_list: List[Dict[str, Any]], results_dir: Path) -> None:
    """Generate metrics.csv and publication-ready paper_tables.md with category subtotals and overall means."""
    # 1. metrics.csv
    csv_path = results_dir / "metrics.csv"
    fieldnames = [
        "sample_id",
        "category",
        "audio_duration_sec",
        "stt_latency_sec",
        "stt_rtf",
        "wer_pct",
        "cer_pct",
        "word_acc_pct",
        "semantic_similarity_pct",
        "guided_wer_pct",
        "guided_cer_pct",
        "guided_word_acc_pct",
        "guided_semantic_similarity_pct",
        "wer_delta",
        "sim_delta",
        "llm_latency_sec",
        "total_pipeline_latency_sec",
        "flashcards_count",
        "quizzes_count",
        "glossary_count",
        "schema_valid",
        "schema_valid_pct",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(metrics_list)
    print(f"\n[+] Raw metrics saved to: {csv_path}")

    # Category splits
    eng_items = [m for m in metrics_list if m["category"] == "Pure English"]
    mix_items = [m for m in metrics_list if m["category"] == "Code-Switched Kanglish"]

    eng_stats = compute_category_stats(eng_items)
    mix_stats = compute_category_stats(mix_items)
    overall_stats = compute_category_stats(metrics_list)

    # 2. paper_tables.md
    tables_md_path = results_dir / "paper_tables.md"
    with open(tables_md_path, "w", encoding="utf-8") as f:
        f.write("# Quantitative Evaluation Results for Sabha Smart Classroom\n\n")
        f.write(f"**Evaluation Date:** {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"**ASR Model:** Groq `{settings.GROQ_MODEL}` (`/audio/translations`)\n")
        f.write(f"**Generation Model:** Groq `{settings.GROQ_LLM_MODEL}`\n")
        f.write(f"**Semantic Similarity Model:** `sentence-transformers/all-MiniLM-L6-v2`\n\n")
        f.write("---\n\n")

        # Table 1: Accuracy & Semantic Similarity
        f.write("## Table 1: Speech-to-English Transcription & Translation Accuracy\n\n")
        f.write(
            "| Sample ID | Category | Audio Duration (s) | WER (%) | CER (%) | Word Accuracy (%) | Semantic Similarity (%) |\n"
        )
        f.write("|:---|:---|:---:|:---:|:---:|:---:|:---:|\n")
        for m in eng_items:
            f.write(
                f"| `{m['sample_id']}` | {m['category']} | {m['audio_duration_sec']:.2f} | "
                f"{m['wer_pct']:.2f}% | {m['cer_pct']:.2f}% | {m['word_acc_pct']:.2f}% | "
                f"**{m['semantic_similarity_pct']:.2f}%** |\n"
            )
        if eng_stats:
            f.write(
                f"| **Pure English Mean** | **Subtotal** | **{eng_stats['total_duration']:.2f}** | "
                f"**{eng_stats['mean_wer']:.2f}%** | **{eng_stats['mean_cer']:.2f}%** | "
                f"**{eng_stats['mean_word_acc']:.2f}%** | **{eng_stats['mean_semantic_sim']:.2f}%** |\n"
            )
        for m in mix_items:
            f.write(
                f"| `{m['sample_id']}` | {m['category']} | {m['audio_duration_sec']:.2f} | "
                f"{m['wer_pct']:.2f}% | {m['cer_pct']:.2f}% | {m['word_acc_pct']:.2f}% | "
                f"**{m['semantic_similarity_pct']:.2f}%** |\n"
            )
        if mix_stats:
            f.write(
                f"| **Code-Switched Mean** | **Subtotal** | **{mix_stats['total_duration']:.2f}** | "
                f"**{mix_stats['mean_wer']:.2f}%** | **{mix_stats['mean_cer']:.2f}%** | "
                f"**{mix_stats['mean_word_acc']:.2f}%** | **{mix_stats['mean_semantic_sim']:.2f}%** |\n"
            )
        if overall_stats:
            f.write(
                f"| **Overall / Mean** | **All Samples** | **{overall_stats['total_duration']:.2f}** | "
                f"**{overall_stats['mean_wer']:.2f}%** | **{overall_stats['mean_cer']:.2f}%** | "
                f"**{overall_stats['mean_word_acc']:.2f}%** | **{overall_stats['mean_semantic_sim']:.2f}%** |\n\n"
            )

        # Table 2: Latency & Yield
        f.write("## Table 2: End-to-End Pipeline Latency & Structured Learning Material Yield\n\n")
        f.write(
            "| Sample ID | Category | STT Latency (s) | Real-Time Factor (RTF) | LLM Latency (s) | "
            "Total Latency (s) | Flashcards | Quiz MCQs | Glossary Terms | Schema Validity (%) |\n"
        )
        f.write("|:---|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|\n")
        for m in eng_items:
            f.write(
                f"| `{m['sample_id']}` | {m['category']} | {m['stt_latency_sec']:.2f} | {m['stt_rtf']:.4f} | "
                f"{m['llm_latency_sec']:.2f} | {m['total_pipeline_latency_sec']:.2f} | "
                f"{m['flashcards_count']} | {m['quizzes_count']} | {m['glossary_count']} | "
                f"{m['schema_valid_pct']:.1f}% |\n"
            )
        if eng_stats:
            f.write(
                f"| **Pure English Subtotal** | **Subtotal** | **{eng_stats['total_stt_latency']:.2f}** | "
                f"**{eng_stats['mean_rtf']:.4f}** | **{eng_stats['total_llm_latency']:.2f}** | "
                f"**{eng_stats['total_pipeline_latency']:.2f}** | **{eng_stats['total_flashcards']}** | "
                f"**{eng_stats['total_quizzes']}** | **{eng_stats['total_glossary']}** | "
                f"**{eng_stats['mean_schema_valid_pct']:.1f}%** |\n"
            )
        for m in mix_items:
            f.write(
                f"| `{m['sample_id']}` | {m['category']} | {m['stt_latency_sec']:.2f} | {m['stt_rtf']:.4f} | "
                f"{m['llm_latency_sec']:.2f} | {m['total_pipeline_latency_sec']:.2f} | "
                f"{m['flashcards_count']} | {m['quizzes_count']} | {m['glossary_count']} | "
                f"{m['schema_valid_pct']:.1f}% |\n"
            )
        if mix_stats:
            f.write(
                f"| **Code-Switched Subtotal** | **Subtotal** | **{mix_stats['total_stt_latency']:.2f}** | "
                f"**{mix_stats['mean_rtf']:.4f}** | **{mix_stats['total_llm_latency']:.2f}** | "
                f"**{mix_stats['total_pipeline_latency']:.2f}** | **{mix_stats['total_flashcards']}** | "
                f"**{mix_stats['total_quizzes']}** | **{mix_stats['total_glossary']}** | "
                f"**{mix_stats['mean_schema_valid_pct']:.1f}%** |\n"
            )
        if overall_stats:
            f.write(
                f"| **Overall / Total** | **All Samples** | **{overall_stats['total_stt_latency']:.2f}** | "
                f"**{overall_stats['mean_rtf']:.4f}** | **{overall_stats['total_llm_latency']:.2f}** | "
                f"**{overall_stats['total_pipeline_latency']:.2f}** | **{overall_stats['total_flashcards']}** | "
                f"**{overall_stats['total_quizzes']}** | **{overall_stats['total_glossary']}** | "
                f"**{overall_stats['mean_schema_valid_pct']:.1f}%** |\n\n"
            )

        # Table 3: Subject-Glossary Prompt Biasing Ablation
        f.write("## Table 3: Impact of Subject-Glossary Prompt Biasing on Transcription/Translation Accuracy\n\n")
        f.write(
            "| Sample ID | Category | Baseline WER (%) | Guided WER (%) | WER Delta | Baseline Sim. (%) | Guided Sim. (%) | Sim. Delta |\n"
        )
        f.write("|:---|:---|:---:|:---:|:---:|:---:|:---:|:---:|\n")
        for m in eng_items:
            f.write(
                f"| `{m['sample_id']}` | {m['category']} | {m['wer_pct']:.2f}% | "
                f"{m['guided_wer_pct']:.2f}% | **{m['wer_delta']:+.2f}%** | {m['semantic_similarity_pct']:.2f}% | "
                f"{m['guided_semantic_similarity_pct']:.2f}% | **{m['sim_delta']:+.2f}%** |\n"
            )
        if eng_stats:
            f.write(
                f"| **Pure English Mean** | **Subtotal** | **{eng_stats['mean_wer']:.2f}%** | "
                f"**{eng_stats['mean_guided_wer']:.2f}%** | **{eng_stats['mean_wer_delta']:+.2f}%** | "
                f"**{eng_stats['mean_semantic_sim']:.2f}%** | **{eng_stats['mean_guided_sim']:.2f}%** | "
                f"**{eng_stats['mean_sim_delta']:+.2f}%** |\n"
            )
        for m in mix_items:
            f.write(
                f"| `{m['sample_id']}` | {m['category']} | {m['wer_pct']:.2f}% | "
                f"{m['guided_wer_pct']:.2f}% | **{m['wer_delta']:+.2f}%** | {m['semantic_similarity_pct']:.2f}% | "
                f"{m['guided_semantic_similarity_pct']:.2f}% | **{m['sim_delta']:+.2f}%** |\n"
            )
        if mix_stats:
            f.write(
                f"| **Code-Switched Mean** | **Subtotal** | **{mix_stats['mean_wer']:.2f}%** | "
                f"**{mix_stats['mean_guided_wer']:.2f}%** | **{mix_stats['mean_wer_delta']:+.2f}%** | "
                f"**{mix_stats['mean_semantic_sim']:.2f}%** | **{mix_stats['mean_guided_sim']:.2f}%** | "
                f"**{mix_stats['mean_sim_delta']:+.2f}%** |\n"
            )
        if overall_stats:
            f.write(
                f"| **Overall / Mean** | **All Samples** | **{overall_stats['mean_wer']:.2f}%** | "
                f"**{overall_stats['mean_guided_wer']:.2f}%** | **{overall_stats['mean_wer_delta']:+.2f}%** | "
                f"**{overall_stats['mean_semantic_sim']:.2f}%** | **{overall_stats['mean_guided_sim']:.2f}%** | "
                f"**{overall_stats['mean_sim_delta']:+.2f}%** |\n"
            )

    print(f"[+] Publication Markdown tables written to: {tables_md_path}\n")


def main():
    samples_dir = EVAL_DIR / "samples"
    ground_truth_dir = EVAL_DIR / "ground_truth"
    results_dir = EVAL_DIR / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    # 4 representative lecture clips with domain technical terms
    benchmark_targets = [
        {
            "id": "eng_01",
            "category": "Pure English",
            "prompt": "Glossary terms: supervised learning, classification, regression, discrete output variable, continuous output variable, labeled data, random forest, model prediction",
        },
        {
            "id": "eng_02",
            "category": "Pure English",
            "prompt": "Glossary terms: artificial neural networks, neural networks, high-performance computing, application potential, neural network definition",
        },
        {
            "id": "mix_01",
            "category": "Code-Switched Kanglish",
            "prompt": "Glossary terms: DBMS, Database Management System, database, structured data, data storage, administrating, digital library, librarian",
        },
        {
            "id": "mix_02",
            "category": "Code-Switched Kanglish",
            "prompt": "Glossary terms: SQL, Structured Query Language, MySQL, Oracle, NoSQL DBMS, Redis, MongoDB, Object-Oriented DBMS, Graph DBMS, Neo4j, nodes and relationships",
        },
    ]

    metrics_list = []
    for target in benchmark_targets:
        sample_id = target["id"]
        category = target["category"]
        prompt = target["prompt"]
        audio_path = samples_dir / f"{sample_id}.wav"
        gt_path = ground_truth_dir / f"{sample_id}.txt"

        if not audio_path.exists():
            print(f"Warning: Audio file not found: {audio_path}")
            continue

        metrics = run_benchmark_for_sample(
            sample_id=sample_id,
            category=category,
            domain_glossary_prompt=prompt,
            audio_path=audio_path,
            ground_truth_path=gt_path,
            results_dir=results_dir,
        )
        metrics_list.append(metrics)

    if metrics_list:
        generate_reports(metrics_list, results_dir)
        print("4-Clip Enhanced benchmark run successfully finished!")
    else:
        print("No samples were evaluated.")


if __name__ == "__main__":
    main()
