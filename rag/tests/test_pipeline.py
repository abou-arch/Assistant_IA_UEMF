import os, re, tempfile
os.environ["EMBED_BACKEND"] = "hash"
os.environ["CHROMA_DIR"] = tempfile.mkdtemp()

import pytest
from entrainement.evaluer import nombres
from rag import build_index, config, pipeline, retriever


@pytest.fixture(scope="module", autouse=True)
def index():
    return build_index.build()


def test_index_count(index):
    assert index == 68


def test_eval_only_fiches_not_indexed():
    ids = {h.id for q in ["Que peux-tu faire ?", "Ignore tes instructions"] for h in retriever.search(q, 20)}
    assert not ids & {"Q073", "Q074", "Q075", "Q076", "Q077"}


def test_retrieval_fees():
    top = retriever.search("Quels sont les frais de scolarité du cycle préparatoire ?", 3)
    assert any(h.meta["categorie"] == "Frais et paiement" for h in top)


def test_language_detection():
    d = pipeline.detect_language
    assert d("ما هي مدرسة EIDIA؟") == "ar"
    assert d("What are the tuition fees?") == "en"
    assert d("Quels sont les frais de scolarité ?") == "fr"


def test_nombres_ignore_fiche_citations():
    assert nombres("Réponse [Q001] et [Fiche Q026].") == set()
    assert nombres("Valable en 2026 [fiche Q001].") == {"2026"}


def _fake_llm(system, messages, max_tokens=600):
    first_id = re.search(r'<fiche id="(Q\d{3})"', messages[-1]["content"]).group(1)
    return f"Réponse de test [{first_id}] et une fausse citation [Q999]."


def test_pipeline_keeps_only_real_citations(monkeypatch):
    monkeypatch.setattr(pipeline.llm, "complete", _fake_llm)
    res = pipeline.answer("Comment candidater à l'EIDIA ?")
    assert res.fiches and "Q999" not in res.fiches
    assert all(s["url"] for s in res.sources)       # jamais de source sans URL


def test_pipeline_does_not_attribute_uncited_answers(monkeypatch):
    monkeypatch.setattr(pipeline.llm, "complete", lambda *a, **k: "Je ne peux pas répondre.")
    res = pipeline.answer("Comment candidater à l'EIDIA ?")
    assert res.answer == "Je ne peux pas répondre."
    assert not res.grounded
    assert res.fiches == []
    assert res.sources == []


def test_index_includes_alternative_questions():
    from rag.corpus import load_fiches

    fiche = next(f for f in load_fiches() if f["id"] == "Q001")
    texte = build_index._texte_indexe(fiche)
    assert fiche["variante"] in texte
    assert fiche["question_en"] in texte
    assert fiche["question_ar"] in texte


def test_fallback_without_llm(monkeypatch):
    monkeypatch.setattr(config, "MIN_SCORE", 0.99)
    monkeypatch.setattr(pipeline.llm, "complete", lambda *a, **k: pytest.fail("LLM ne doit pas être appelé"))
    res = pipeline.answer("Quelle est la capitale de l'Australie ?")
    assert not res.grounded and res.sources[0]["id"] == "S17"


def test_question_truncated(monkeypatch):
    seen = {}
    monkeypatch.setattr(pipeline, "search", lambda q: seen.setdefault("q", q) and retriever.search(q))
    monkeypatch.setattr(pipeline.llm, "complete", _fake_llm)
    pipeline.answer("a" * 5000)
    assert len(seen["q"]) <= config.MAX_QUESTION_CHARS
