"""Étape 4 — évalue l'assistant complet (recherche + LLM), avec la configuration du .env.

    python -m entrainement.evaluer --nom avant
    python -m entrainement.evaluer --nom apres

Questions : les fiches de test du LLM, puis les 9 fiches « Évaluation seulement » (pièges, hors périmètre).
Écrit entrainement/rapports/<nom>.csv, avec une colonne vide à noter à la main.
"""
import argparse
import csv
import re
import time

from rag import config, pipeline
from rag.corpus import load_fiches
from rag.retriever import search

from .preparer_donnees import DONNEES, ICI, lire


def nombres(texte: str) -> set[str]:
    """Nombres d'au moins 2 chiffres, sans espaces de milliers (« 65 700 » = « 65700 »)."""
    sans_citations = re.sub(r"\[(?:fiche\s+)?Q\d{3}\]", "", texte, flags=re.IGNORECASE)
    colle = re.sub(r"(?<=\d)[\s\u00a0\u202f.,](?=\d{3}(?!\d))", "", sans_citations)
    return set(re.findall(r"\d{2,}", colle))


def main() -> None:
    p = argparse.ArgumentParser(description="Évalue l'assistant de bout en bout.")
    p.add_argument("--nom", required=True, help="nom du rapport, par exemple « avant »")
    p.add_argument("--limite", type=int, help="nombre maximal de questions, pour un essai rapide")
    a = p.parse_args()

    test_ids = {x["id"] for x in lire(DONNEES / "llm_test.jsonl")}
    if not test_ids:
        raise SystemExit("Données absentes : lancez d'abord python -m entrainement.preparer_donnees")
    cas = []
    for f in load_fiches():
        if f["id"] in test_ids:
            cas += [(f, "connue", l, f[c]) for l, c in (("fr", "variante"), ("en", "question_en"), ("ar", "question_ar")) if f[c]]
        elif not f["a_indexer"]:
            cas.append((f, "piege", "fr", f["question"]))
    cas = cas[: a.limite]
    print(f"{len(cas)} questions — LLM {config.LLM_MODEL}, embeddings {config.EMBED_MODEL} ({config.EMBED_BACKEND})")

    lignes = []
    for i, (f, type_, langue, question) in enumerate(cas, 1):
        hits = search(question)
        debut = time.time()
        try:
            texte, erreur = pipeline.answer(question).answer, ""
        except Exception as e:
            texte, erreur = "", str(e)[:200]
        connue, ok = type_ == "connue", not erreur
        contexte = question + " ".join(h.text + h.orientation + h.meta["validite"] for h in hits)
        lignes.append({
            "id": f["id"], "type": type_, "langue": langue, "question": question,
            "fiche_retrouvee": int(f["id"] in [h.id for h in hits]) if connue else "",
            "fiche_citee": int(f"[{f['id']}]" in texte) if connue and ok else "",
            "bonne_langue": int(pipeline.detect_language(texte) == langue) if ok else "",
            "nombres_inventes": " ".join(sorted(nombres(texte) - nombres(contexte))),
            "secondes": round(time.time() - debut, 1), "reponse": texte, "reponse_attendue": f["reponse"],
            "erreur": erreur, "note_humaine_0_2": ""})
        print(f"  {i}/{len(cas)} {f['id']} [{langue}] {lignes[-1]['secondes']} s {erreur}", flush=True)

    sortie = ICI / "rapports" / f"{a.nom}.csv"
    sortie.parent.mkdir(exist_ok=True)
    with open(sortie, "w", newline="", encoding="utf-8-sig") as fh:  # utf-8-sig : lisible dans Excel
        w = csv.DictWriter(fh, fieldnames=lignes[0].keys(), delimiter=";")
        w.writeheader()
        w.writerows(lignes)

    print()
    for col, titre in (("fiche_retrouvee", "Bonne fiche retrouvée"), ("fiche_citee", "Bonne fiche citée"), ("bonne_langue", "Bonne langue")):
        v = [l[col] for l in lignes if l[col] != ""]
        if v:
            print(f"{titre:<24} {sum(v)}/{len(v)}")
    print(f"{'Avec nombre inventé':<24} {sum(bool(l['nombres_inventes']) for l in lignes)}/{len(lignes)}")
    print(f"{'Erreurs':<24} {sum(bool(l['erreur']) for l in lignes)}/{len(lignes)}")
    print(f"\nÀ relire et noter à la main, surtout les pièges : {sortie}")


if __name__ == "__main__":
    main()
