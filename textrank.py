"""
textrank.py
-----------
Modul Ekstraksi Algoritma TextRank (TF-IDF + Lemmatization + Cosine Similarity + PageRank).
Menggunakan logika dan struktur dari textrank_summarizer.py, dengan tambahan
adapter `textrank_summarize(text, ratio)` untuk integrasi berbasis rasio di Streamlit.

Dikhususkan untuk peringkasan teks berbahasa Inggris.
"""

import os
import re
import nltk
import numpy as np
import networkx as nx
from nltk.corpus import stopwords
from nltk.stem import WordNetLemmatizer
from nltk.tokenize import sent_tokenize
from scipy import spatial
from sklearn.feature_extraction.text import TfidfVectorizer

# Gunakan lokasi privat milik user (~/nltk_data) agar sesuai kebijakan keamanan NLTK >= 3.9
# dan kompatibel dengan Streamlit Community Cloud maupun server lokal.
_NLTK_DATA_DIR = os.path.join(os.path.expanduser("~"), "nltk_data")
try:
    os.makedirs(_NLTK_DATA_DIR, mode=0o700, exist_ok=True)
except OSError:
    pass
if _NLTK_DATA_DIR not in nltk.data.path:
    nltk.data.path.insert(0, _NLTK_DATA_DIR)

_REQUIRED_NLTK_RESOURCES = [
    ("corpora/stopwords", "stopwords"),
    ("tokenizers/punkt", "punkt"),
    ("tokenizers/punkt_tab", "punkt_tab"),
    ("corpora/wordnet", "wordnet"),
    ("corpora/omw-1.4", "omw-1.4"),
]

_STOP_WORDS = None
_LEMMATIZER = None


def init_nlp_resources() -> tuple[set[str], WordNetLemmatizer]:
    """
    Memastikan resource NLTK tersedia dan menginisialisasi stopwords serta lemmatizer
    sekali saja (dapat dibungkus dengan @st.cache_resource di Streamlit).
    """
    global _STOP_WORDS, _LEMMATIZER

    if _STOP_WORDS is not None and _LEMMATIZER is not None:
        return _STOP_WORDS, _LEMMATIZER

    for resource_path, package_name in _REQUIRED_NLTK_RESOURCES:
        try:
            nltk.data.find(resource_path)
        except LookupError:
            nltk.download(package_name, download_dir=_NLTK_DATA_DIR, quiet=True)

    _STOP_WORDS = set(stopwords.words("english"))
    _LEMMATIZER = WordNetLemmatizer()
    return _STOP_WORDS, _LEMMATIZER


def extract_title_and_sentences(
    raw_text: str,
    has_title_header: bool = False,
) -> tuple[str, list[str]]:
    """
    Memecah teks mentah menjadi (judul, daftar_kalimat_bersih).

    - Jika has_title_header=True: memisahkan baris pertama (judul) dari isi berita
      berdasarkan baris kosong pertama.
    - Jika has_title_header=False: seluruh teks dianggap sebagai isi artikel.
    """
    init_nlp_resources()
    cleaned_raw = str(raw_text).strip()
    if not cleaned_raw:
        return "", []

    if has_title_header:
        parts = re.split(r'\r?\n\s*\r?\n', cleaned_raw, maxsplit=1)
        if len(parts) == 2:
            title = parts[0].strip()
            body = parts[1].strip()
        else:
            title = ""
            body = parts[0].strip()
    else:
        title = ""
        body = cleaned_raw

    clean_sentences = [
        s.strip().replace("\n", " ") for s in sent_tokenize(body) if s.strip()
    ]
    return title, clean_sentences


def summarize_sentences_textrank(
    doc_sentences: list[str],
    top_n: int = 3,
    damping_factor: float = 0.85,
) -> tuple[str, list[int], dict[int, float]]:
    """
    Algoritma inti TextRank pada daftar kalimat yang sudah tersegmentasi:
    1. Case folding, cleaning, word tokenization, stopword removal, & lemmatization (pos='n' lalu pos='v')
    2. Representasi vektor TF-IDF
    3. Matriks Cosine Similarity tanpa self-loop
    4. Konstruksi graf & perhitungan skor PageRank (alpha=damping_factor)
    5. Seleksi Top-N kalimat tertinggi & pengurutan ulang sesuai posisi kemunculan asli
    """
    stop_words, lemmatizer = init_nlp_resources()
    n = len(doc_sentences)
    if n == 0:
        return "", [], {}

    if n <= top_n:
        selected_indices = list(range(n))
        equal_scores = {i: 1.0 / n for i in selected_indices}
        return " ".join(doc_sentences), selected_indices, equal_scores

    # 1. Preprocessing (Case folding, cleaning, stopword removal, lemmatization)
    clean_sents = [re.sub(r'[^\w\s]', '', s.lower()) for s in doc_sentences]
    joined_sents = []
    for s in clean_sents:
        tokens = [w for w in s.split(' ') if w not in stop_words and w != '']
        lemmas = [
            lemmatizer.lemmatize(lemmatizer.lemmatize(w, pos='n'), pos='v')
            for w in tokens
        ]
        joined_sents.append(' '.join(lemmas))

    # 2. Representasi Vektor TF-IDF
    try:
        vec = TfidfVectorizer()
        tfidf_mat = vec.fit_transform(joined_sents)
        embeddings = tfidf_mat.toarray()
    except ValueError:
        fallback_indices = list(range(min(top_n, n)))
        return " ".join(doc_sentences[:top_n]), fallback_indices, {}

    # 3. Matriks Cosine Similarity tanpa self-loop
    sim_mat = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            if i != j and np.any(embeddings[i]) and np.any(embeddings[j]):
                sim_mat[i][j] = 1 - spatial.distance.cosine(embeddings[i], embeddings[j])

    # 4. Konstruksi Graf & Perhitungan Skor PageRank
    graph = nx.from_numpy_array(sim_mat)
    try:
        pr_scores = nx.pagerank(graph, alpha=damping_factor)
    except nx.PowerIterationFailedConvergence:
        fallback_indices = list(range(min(top_n, n)))
        return " ".join(doc_sentences[:top_n]), fallback_indices, {}

    # 5. Seleksi Top-N kalimat dan urutkan kembali sesuai urutan kemunculan asli
    top_indices = sorted(pr_scores, key=pr_scores.get, reverse=True)[:top_n]
    ordered_indices = sorted(top_indices)
    summary_text = " ".join([doc_sentences[i] for i in ordered_indices])

    return summary_text, ordered_indices, pr_scores


def summarize_textrank(
    raw_text: str,
    top_n: int = 3,
    damping_factor: float = 0.85,
    has_title_header: bool = False,
) -> dict:
    """
    Fungsi utama TextRank berbasis jumlah kalimat (Top-N).

    Parameters
    ----------
    raw_text : str
        Teks artikel berbahasa Inggris yang akan diringkas.
    top_n : int, default=3
        Jumlah kalimat ringkasan yang dihasilkan.
    damping_factor : float, default=0.85
        Faktor redaman (alpha) pada algoritma PageRank.
    has_title_header : bool, default=False
        Set True jika baris pertama teks dipisahkan baris kosong sebagai judul artikel.
    """
    title, doc_sentences = extract_title_and_sentences(
        raw_text=raw_text,
        has_title_header=has_title_header,
    )

    if not doc_sentences:
        return {
            "title": title,
            "summary": "",
            "selected_sentences": [],
            "selected_indices": [],
            "total_sentences": 0,
            "is_shorter_than_top_n": True,
        }

    summary_text, ordered_indices, _ = summarize_sentences_textrank(
        doc_sentences=doc_sentences,
        top_n=top_n,
        damping_factor=damping_factor,
    )

    return {
        "title": title,
        "summary": summary_text,
        "selected_sentences": [doc_sentences[i] for i in ordered_indices],
        "selected_indices": ordered_indices,
        "total_sentences": len(doc_sentences),
        "is_shorter_than_top_n": len(doc_sentences) <= top_n,
    }


def textrank_summarize(
    text: str,
    ratio: float = 0.45,
    damping_factor: float = 0.85,
) -> dict:
    """
    Wrapper berbasis rasio (0.10-0.50) untuk antarmuka Streamlit yang ada,
    menggunakan pipeline extract_title_and_sentences + summarize_sentences_textrank.
    """
    ratio = max(0.10, min(0.50, ratio))

    _, doc_sentences = extract_title_and_sentences(
        raw_text=text,
        has_title_header=False,
    )
    n = len(doc_sentences)

    if n == 0:
        return {
            "summary": "",
            "original_sents": 0,
            "summary_sents": 0,
            "scores": [],
            "error": "No valid sentences found in the input.",
        }

    top_n = max(1, round(n * ratio))
    summary_text, ordered_indices, pr_scores = summarize_sentences_textrank(
        doc_sentences=doc_sentences,
        top_n=top_n,
        damping_factor=damping_factor,
    )

    score_list = sorted(
        [(doc_sentences[i], round(pr_scores.get(i, 0.0), 6)) for i in range(n)],
        key=lambda x: x[1],
        reverse=True,
    )

    return {
        "summary": summary_text,
        "original_sents": n,
        "summary_sents": len(ordered_indices),
        "scores": score_list,
        "error": None,
    }
