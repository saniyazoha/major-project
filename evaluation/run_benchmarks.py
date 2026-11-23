"""Quantitative Evaluation Suite for Sabha Smart Classroom Platform.

Evaluates:
1. Speech-to-Text / Translation accuracy (WER, CER, Word Accuracy).
2. STT latency and Real-Time Factor (RTF).
3. End-to-end study-material generation latency and yield (Flashcards, Quizzes, Glossary).
4. Schema validation conformance.

Saves raw hypothesis transcripts, metrics.csv, and publication-ready paper_tables.md.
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
from app.core.config import settings
from app.services.audio_chunking_service import get_audio_duration_seconds
from app.services.transcription_service import translate_audio_to_english
from app.services.generation_service import (
    segment_transcript_into_topics,
    build_topic_segment_prompt,
    call_groq_llm,
    parse_and_validate_generation_json,
)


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
    audio_path: Path,
    ground_truth_path: Path,
    results_dir: Path,
) -> Dict[str, Any]:
    """Execute end-to-end benchmark on a single audio sample."""
    print(f"\n==================================================")
    print(f"Benchmarking Sample: {sample_id} ({category})")
    print(f"Audio file: {audio_path}")
    print(f"==================================================")

    # 1. Measure exact audio duration
    audio_duration_sec = get_audio_duration_seconds(str(audio_path))
    print(f"[1/4] Audio Duration: {audio_duration_sec:.2f} s")

    # 2. Time STT / Translation
    print(f"[2/4] Running STT Translation via Groq ({settings.GROQ_MODEL})...")
    stt_start_time = time.perf_counter()
    stt_result = translate_audio_to_english(str(audio_path), filename=audio_path.name)
    stt_latency_sec = time.perf_counter() - stt_start_time
    stt_rtf = stt_latency_sec / audio_duration_sec if audio_duration_sec > 0 else 0.0

    hypothesis_raw = stt_result.get("text", "").strip()
    print(f"      STT Latency: {stt_latency_sec:.2f} s | RTF: {stt_rtf:.4f}")

    # Save hypothesis transcript
    hypothesis_path = results_dir / f"{sample_id}_hypothesis.txt"
    with open(hypothesis_path, "w", encoding="utf-8") as f:
        f.write(hypothesis_raw + "\n")
    print(f"      Hypothesis saved to: {hypothesis_path.name}")

    # 3. Load ground truth and compute WER, CER, Word Accuracy
    if not ground_truth_path.exists():
        raise FileNotFoundError(f"Ground truth not found: {ground_truth_path}")

    with open(ground_truth_path, "r", encoding="utf-8") as f:
        reference_raw = f.read().strip()

    ref_norm = normalize_text(reference_raw)
    hyp_norm = normalize_text(hypothesis_raw)

    wer = jiwer.wer(ref_norm, hyp_norm)
    cer = jiwer.cer(ref_norm, hyp_norm)
    wer_pct = wer * 100.0
    cer_pct = cer * 100.0
    word_acc_pct = max(0.0, 100.0 - wer_pct)

    print(f"[3/4] ASR Metrics: WER = {wer_pct:.2f}% | CER = {cer_pct:.2f}% | Word Acc = {word_acc_pct:.2f}%")

    # 4. Study Material Generation Pipeline
    print(f"[4/4] Running Structured Generation via Groq ({settings.GROQ_LLM_MODEL})...")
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

    print(f"      LLM Latency: {llm_latency_sec:.2f} s | Total Latency: {total_pipeline_latency_sec:.2f} s")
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
        "llm_latency_sec": round(llm_latency_sec, 2),
        "total_pipeline_latency_sec": round(total_pipeline_latency_sec, 2),
        "flashcards_count": flashcards_count,
        "quizzes_count": quizzes_count,
        "glossary_count": glossary_count,
        "schema_valid": schema_valid,
        "schema_valid_pct": round(schema_valid_pct, 1),
    }


def generate_reports(metrics_list: List[Dict[str, Any]], results_dir: Path) -> None:
    """Generate metrics.csv and publication-ready paper_tables.md."""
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

    # Calculate Summary / Means
    total_audio_duration = sum(m["audio_duration_sec"] for m in metrics_list)
    mean_wer = sum(m["wer_pct"] for m in metrics_list) / len(metrics_list)
    mean_cer = sum(m["cer_pct"] for m in metrics_list) / len(metrics_list)
    mean_word_acc = sum(m["word_acc_pct"] for m in metrics_list) / len(metrics_list)

    total_stt_latency = sum(m["stt_latency_sec"] for m in metrics_list)
    mean_rtf = sum(m["stt_rtf"] for m in metrics_list) / len(metrics_list)
    total_llm_latency = sum(m["llm_latency_sec"] for m in metrics_list)
    total_pipeline_latency = sum(m["total_pipeline_latency_sec"] for m in metrics_list)
    total_flashcards = sum(m["flashcards_count"] for m in metrics_list)
    total_quizzes = sum(m["quizzes_count"] for m in metrics_list)
    total_glossary = sum(m["glossary_count"] for m in metrics_list)
    mean_schema_valid_pct = sum(m["schema_valid_pct"] for m in metrics_list) / len(metrics_list)

    # 2. paper_tables.md
    tables_md_path = results_dir / "paper_tables.md"
    with open(tables_md_path, "w", encoding="utf-8") as f:
        f.write("# Quantitative Evaluation Results for Sabha Smart Classroom\n\n")
        f.write(f"**Evaluation Date:** {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"**ASR Model:** Groq `{settings.GROQ_MODEL}` (`/audio/translations`)\n")
        f.write(f"**Generation Model:** Groq `{settings.GROQ_LLM_MODEL}`\n\n")
        f.write("---\n\n")

        # Table 1
        f.write("## Table 1: Speech-to-English Transcription & Translation Accuracy\n\n")
        f.write("| Sample ID | Category | Audio Duration (s) | WER (%) | CER (%) | Word Accuracy (%) |\n")
        f.write("|:---|:---|:---:|:---:|:---:|:---:|\n")
        for m in metrics_list:
            f.write(
                f"| `{m['sample_id']}` | {m['category']} | {m['audio_duration_sec']:.2f} | "
                f"{m['wer_pct']:.2f}% | {m['cer_pct']:.2f}% | {m['word_acc_pct']:.2f}% |\n"
            )
        f.write(
            f"| **Overall / Mean** | **—** | **{total_audio_duration:.2f}** | "
            f"**{mean_wer:.2f}%** | **{mean_cer:.2f}%** | **{mean_word_acc:.2f}%** |\n\n"
        )

        # Table 2
        f.write("## Table 2: End-to-End Pipeline Latency & Structured Learning Material Yield\n\n")
        f.write(
            "| Sample ID | STT Latency (s) | Real-Time Factor (RTF) | LLM Latency (s) | "
            "Total Latency (s) | Flashcards | Quiz MCQs | Glossary Terms | Schema Validity (%) |\n"
        )
        f.write("|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|\n")
        for m in metrics_list:
            f.write(
                f"| `{m['sample_id']}` | {m['stt_latency_sec']:.2f} | {m['stt_rtf']:.4f} | "
                f"{m['llm_latency_sec']:.2f} | {m['total_pipeline_latency_sec']:.2f} | "
                f"{m['flashcards_count']} | {m['quizzes_count']} | {m['glossary_count']} | "
                f"{m['schema_valid_pct']:.1f}% |\n"
            )
        f.write(
            f"| **Overall / Total** | **{total_stt_latency:.2f}** | **{mean_rtf:.4f}** | "
            f"**{total_llm_latency:.2f}** | **{total_pipeline_latency:.2f}** | "
            f"**{total_flashcards}** | **{total_quizzes}** | **{total_glossary}** | "
            f"**{mean_schema_valid_pct:.1f}%** |\n"
        )

    print(f"[+] Publication Markdown tables written to: {tables_md_path}\n")


def main():
    samples_dir = EVAL_DIR / "samples"
    ground_truth_dir = EVAL_DIR / "ground_truth"
    results_dir = EVAL_DIR / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    benchmark_targets = [
        {"id": "eng_01", "category": "Pure English"},
        {"id": "mix_01", "category": "Code-Switched Kanglish"},
    ]

    metrics_list = []
    for target in benchmark_targets:
        sample_id = target["id"]
        category = target["category"]
        audio_path = samples_dir / f"{sample_id}.wav"
        gt_path = ground_truth_dir / f"{sample_id}.txt"

        if not audio_path.exists():
            print(f"Warning: Audio file not found: {audio_path}")
            continue

        metrics = run_benchmark_for_sample(
            sample_id=sample_id,
            category=category,
            audio_path=audio_path,
            ground_truth_path=gt_path,
            results_dir=results_dir,
        )
        metrics_list.append(metrics)

    if metrics_list:
        generate_reports(metrics_list, results_dir)
        print("Benchmark run successfully finished!")
    else:
        print("No samples were evaluated.")


if __name__ == "__main__":
    main()
