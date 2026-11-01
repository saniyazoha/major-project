import re
import unicodedata
from typing import List, Dict, Any, Set, Tuple, Optional
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.models.subject_glossary import SubjectGlossary

# Words ending in 's' that are inherently singular or irregular abbreviations
IRREGULAR_OR_INHERENT_S = {
    "os", "qos", "saas", "paas", "iaas", "faas", "cas", "dbms", "rdbms", "dns", "lan", "wan",
    "robotics", "physics", "mathematics", "statistics", "economics", "analytics", "mechanics",
    "bias", "loss", "process", "class", "cross", "bus", "status", "radius", "k-means", "series"
}

# Conversational fillers and grammatical stop phrases that must never be standalone glossary terms
CONVERSATIONAL_FILLERS = {
    "etc", "e.g.", "eg", "i.e.", "ie", "for example", "as well as", "in addition",
    "of course", "you know", "like this", "so on", "furthermore", "however",
    "therefore", "moreover", "in conclusion", "meanwhile", "actually", "basically",
    "step 1", "step 2", "step 3", "part 1", "part 2", "introduction", "summary",
    "conclusion", "overview", "agenda", "lecture", "slide", "slides"
}

# Pure English pronouns, conjunctions, and articles that cannot be technical terms alone
GENERIC_STOPWORDS = {
    "the", "a", "an", "this", "that", "these", "those", "they", "them", "their",
    "it", "its", "what", "which", "who", "whom", "whose", "and", "or", "but",
    "if", "then", "else", "when", "where", "why", "how", "with", "without",
    "into", "through", "about", "above", "below", "between", "under", "again"
}

# Everyday non-academic physical analogy objects commonly used in conversational explanations
COMMON_ANALOGY_OBJECTS = {
    "bulb", "light bulb", "lightbulb", "traffic light", "car", "door"
}


def normalize_unicode_text(text: str) -> str:
    """Normalize text using NFKC to collapse Unicode variants (non-breaking hyphens, smart quotes, etc.)."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", text)
    # Replace non-breaking hyphen and other dash variants with standard hyphen
    norm = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]", "-", norm)
    # Replace curly quotes with standard quotes
    norm = re.sub(r"[\u2018\u2019]", "'", norm)
    norm = re.sub(r"[\u201C\u201D]", '"', norm)
    # Collapse multiple whitespaces
    norm = re.sub(r"\s+", " ", norm).strip()
    return norm


def clean_term_string(raw_term: str) -> str:
    """Strip surrounding punctuation, quotes, brackets, and markdown artifacts from term while preserving balanced parentheses."""
    cleaned = normalize_unicode_text(raw_term)
    changed = True
    while changed:
        orig = cleaned
        if (cleaned.startswith('"') and cleaned.endswith('"')) or (cleaned.startswith("'") and cleaned.endswith("'")):
            cleaned = cleaned[1:-1].strip()
        if cleaned.startswith("`") and cleaned.endswith("`"):
            cleaned = cleaned[1:-1].strip()
        if cleaned.startswith("*") and cleaned.endswith("*"):
            cleaned = cleaned[1:-1].strip()
        if cleaned.startswith("[") and cleaned.endswith("]"):
            cleaned = cleaned[1:-1].strip()
        if cleaned.startswith("(") and cleaned.endswith(")") and "(" not in cleaned[1:-1]:
            cleaned = cleaned[1:-1].strip()
        cleaned = re.sub(r"^[•\-\s]+", "", cleaned)
        cleaned = re.sub(r"[\s.,;:]+$", "", cleaned)
        changed = (cleaned != orig)
    return cleaned.strip()


def is_kannada_term(term: str) -> bool:
    """Check if the term contains characters in the Kannada Unicode block (\u0C80-\u0CFF)."""
    return any("\u0C80" <= c <= "\u0CFF" for c in term)


def get_singular_form(word: str) -> str:
    """Safely obtain singular form for an English word without mangling acronyms or inherently singular words."""
    w = word.lower()
    if w in IRREGULAR_OR_INHERENT_S or len(w) <= 3:
        return w
    if w.endswith("sses"):
        return w[:-2]  # processes -> process, classes -> class
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"  # categories -> category
    if w.endswith("es") and len(w) > 4 and (w[-3] in "shxz" or w.endswith("ches")):
        return w[:-2]  # branches -> branch
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]  # pointers -> pointer, features -> feature, networks -> network
    return w


def extract_canonical_and_keys(term: str) -> Tuple[str, Set[str]]:
    """Extract the canonical display term and a set of normalized equivalence keys for deduplication.

    Handles parenthetical acronyms/symbols, singular/plural forms, and acronym initials.
    Examples:
        'Artificial Intelligence (AI)' -> ('Artificial Intelligence (AI)', {'artificial intelligence (ai)', 'artificial intelligence', 'ai'})
        'Pointers' -> ('Pointers', {'pointers', 'pointer'})
    """
    clean = clean_term_string(term)
    if not clean:
        return "", set()

    canonical = clean
    keys: Set[str] = {clean.lower()}

    # Check for parenthetical alias: e.g. "Term (ALIAS)" or "Term (symbol)"
    paren_match = re.match(r"^(.*?)\s*\(([^)]+)\)$", clean)
    if paren_match:
        base = paren_match.group(1).strip()
        alias = paren_match.group(2).strip()
        if base:
            keys.add(base.lower())
            base_singular = get_singular_form(base)
            keys.add(base_singular.lower())
        if alias:
            keys.add(alias.lower())

    # Add singular form of term (or singular of the final word if multi-word)
    words = clean.split()
    if words:
        last_word = words[-1]
        sing_last = get_singular_form(last_word)
        if sing_last != last_word.lower():
            singular_term = " ".join(words[:-1] + [sing_last])
            keys.add(singular_term.lower())

    # If multi-word capitalized phrase, generate its acronym key (e.g. "Virtual Machine" -> "vm")
    if len(words) >= 2 and all(w and w[0].isupper() for w in words):
        acronym = "".join(w[0] for w in words).lower()
        if len(acronym) >= 2:
            keys.add(acronym)

    return canonical, keys


def is_valid_technical_term(term: str, definition: Optional[str] = None) -> bool:
    """Conservative technical relevance validation.

    Accepts:
    - Subject-specific terminology, algorithms, models, and acronyms.
    - Two-letter technical acronyms (AI, ML, OS, IP, VM, etc.).
    - Contextual technical terms (Input, Output, Switch, Server, Storage, Class, Process).
    - Kannada script and mixed-language technical terms.

    Rejects:
    - Empty, whitespace, or single-character terms.
    - Pure numbers or pure punctuation.
    - Full sentences/paragraphs dumped into term field (> 6 words or > 80 chars).
    - Ordinary English conversational fillers (etc, for example, you know, basically).
    - Pure generic English stopwords/pronouns (the, this, that, which).
    - Obvious everyday physical analogy objects (bulb, car).
    """
    if not term:
        return False

    clean = clean_term_string(term)
    if len(clean) < 2:
        return False

    if len(clean) > 80:
        return False

    words = clean.split()
    if len(words) > 6:
        return False

    # Must contain at least one letter, number, or Kannada character
    if not re.search(r"[\w\u0C80-\u0CFF]", clean, re.UNICODE):
        return False

    # If Kannada term, accept immediately (avoid English stopword/filler rules)
    if is_kannada_term(clean):
        return True

    clean_lower = clean.lower()

    # Reject everyday physical analogy objects when used as isolated terms
    if clean_lower in COMMON_ANALOGY_OBJECTS:
        return False

    # Reject conversational fillers and stop phrases
    if clean_lower in CONVERSATIONAL_FILLERS:
        return False

    # Reject pure generic stopwords/pronouns
    if clean_lower in GENERIC_STOPWORDS:
        return False

    # Reject pure numbers
    if re.fullmatch(r"[\d\s\-_.,]+", clean):
        return False

    return True


def upsert_subject_glossary_terms(
    db: Session, subject_id: int, glossary_items: List[Dict[str, Any]]
) -> List[SubjectGlossary]:
    """Upsert/add generated glossary terms to subject_glossary with Unicode normalization,

    canonical deduplication, and conservative technical relevance validation.

    Guarantees:
    - Safe Unicode normalization (collapses non-breaking hyphens, smart quotes).
    - Deduplicates singular/plural variations and acronym parenthetical variants.
    - Preserves valid technical acronyms (AI, ML, OS, IP, VM, etc.).
    - Preserves Kannada-script and mixed-language technical terms.
    - Does not blindly reject valid contextual terms (Input, Output, Switch, Server, Storage).
    """
    if not glossary_items:
        return []

    # Retrieve existing terms for this subject and build comprehensive normalized key lookup
    existing_records = (
        db.query(SubjectGlossary.term, SubjectGlossary.normalized_term)
        .filter(SubjectGlossary.subject_id == subject_id)
        .all()
    )

    existing_term_keys: Set[str] = set()
    for raw_t, raw_norm in existing_records:
        if raw_norm:
            existing_term_keys.add(raw_norm.lower().strip())
        if raw_t:
            _, keys = extract_canonical_and_keys(raw_t)
            existing_term_keys.update(keys)

    inserted_items: List[SubjectGlossary] = []

    for item in glossary_items:
        raw_term = item.get("term", "")
        raw_def = item.get("definition", "")

        clean_term = clean_term_string(raw_term)
        clean_def = normalize_unicode_text(raw_def)

        # 1. Conservative technical relevance filter
        if not is_valid_technical_term(clean_term, clean_def):
            continue

        # 2. Canonical & Alias Key Extraction
        canonical_term, candidate_keys = extract_canonical_and_keys(clean_term)
        if not canonical_term or not candidate_keys:
            continue

        # 3. Deduplication Check against existing subject keys
        if any(k in existing_term_keys for k in candidate_keys):
            continue

        norm_term = canonical_term.lower()

        entry = SubjectGlossary(
            subject_id=subject_id,
            term=canonical_term,
            normalized_term=norm_term,
            definition=clean_def,
        )
        try:
            db.add(entry)
            db.flush()
            existing_term_keys.update(candidate_keys)
            inserted_items.append(entry)
        except IntegrityError:
            db.rollback()
            existing_term_keys.update(candidate_keys)

    return inserted_items
