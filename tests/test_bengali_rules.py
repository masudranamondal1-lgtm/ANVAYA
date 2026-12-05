"""modules/bengali_rules.py: the earlier rule-based analyser (kept, not used by the app).

It was renamed from modules/bengali_nlp.py, which was shadowed by the
modules/bengali_nlp/ package and therefore could never be imported.
"""
from modules.bengali_rules import BengaliAnalyzer, extract_candidates


def test_token_offsets_preserve_original_passage_positions():
    text = "নদীর ধারে ইছামতী বয়ে যায়।"
    tokens = BengaliAnalyzer().process_text(text)
    assert tokens
    for token in tokens:
        assert text[token["start"]:token["end"]] == token["surface"]


def test_progress_callback_runs_per_passage():
    seen = []
    passages = [{"doc_id": "D", "passage_id": "P1", "plain_text": "নদীর ধারে গ্রাম।"}]
    extract_candidates(passages, {"other": 1}, [], lambda current, total: seen.append((current, total)))
    assert seen == [(1, 1)]
