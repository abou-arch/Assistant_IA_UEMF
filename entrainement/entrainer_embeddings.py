"""Étape 2 — affine le modèle de recherche (E5) sur les questions de la base.

    python -m entrainement.entrainer_embeddings

Mesure le recall avant et après sur des formulations jamais vues, puis enregistre le modèle.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from rag.corpus import indexables, load_fiches

from .preparer_donnees import DONNEES, ICI, lire


def mesurer(modele, test: list[dict]) -> dict:
    """Recall@1/3/4 (la bonne fiche est-elle parmi les k premières ?), par langue. @4 = TOP_K."""
    fiches = indexables(load_fiches())
    ids = [f["id"] for f in fiches]
    P = modele.encode(["passage: " + f["texte_a_indexer"] for f in fiches], normalize_embeddings=True)
    Q = modele.encode(["query: " + x["question"] for x in test], normalize_embeddings=True)
    ordre = np.argsort(-(Q @ P.T), axis=1)
    rangs = defaultdict(list)
    for x, o in zip(test, ordre):
        rang = [ids[j] for j in o].index(x["fiche_id"]) + 1
        rangs[x["langue"]].append(rang)
        rangs["tous"].append(rang)
    return {l: {"n": len(r), **{f"@{k}": round(float(np.mean([x <= k for x in r])), 3) for k in (1, 3, 4)}}
            for l, r in sorted(rangs.items())}


def main() -> None:
    p = argparse.ArgumentParser(description="Affine le modèle d'embeddings.")
    p.add_argument("--modele", default="intfloat/multilingual-e5-base")
    p.add_argument("--sortie", type=Path, default=ICI / "modeles" / "e5-eidia")
    p.add_argument("--epoques", type=int, default=4)
    p.add_argument("--lot", type=int, default=16)
    p.add_argument("--taux", type=float, default=2e-5)
    a = p.parse_args()
    if "e5" not in str(a.sortie).lower():
        # rag/embeddings.py n'ajoute « query: / passage: » que si le nom du modèle contient « e5 ».
        raise SystemExit("--sortie doit contenir « e5 », sinon rag/ n'ajoutera pas les préfixes attendus.")

    import torch
    from datasets import Dataset
    from sentence_transformers import (SentenceTransformer, SentenceTransformerTrainer,
                                       SentenceTransformerTrainingArguments, losses)
    from sentence_transformers.training_args import BatchSamplers

    train, test = lire(DONNEES / "embeddings_train.jsonl"), lire(DONNEES / "embeddings_test.jsonl")
    if not train:
        raise SystemExit("Données absentes : lancez d'abord python -m entrainement.preparer_donnees")
    print(f"{len(train)} exemples, appareil : {'GPU' if torch.cuda.is_available() else 'CPU'}")

    modele = SentenceTransformer(a.modele)
    avant = mesurer(modele, test)
    print("AVANT", json.dumps(avant, ensure_ascii=False))

    trainer = SentenceTransformerTrainer(
        model=modele,
        args=SentenceTransformerTrainingArguments(
            output_dir=str(ICI / "modeles" / "_points_de_controle"),
            num_train_epochs=a.epoques, per_device_train_batch_size=a.lot, learning_rate=a.taux,
            # Deux questions de la même fiche dans un lot seraient de faux négatifs.
            batch_sampler=BatchSamplers.NO_DUPLICATES,
            fp16=torch.cuda.is_available(), save_strategy="no", logging_steps=5, report_to="none", seed=42),
        train_dataset=Dataset.from_list(
            [{"anchor": "query: " + x["question"], "positive": "passage: " + x["passage"]} for x in train]),
        loss=losses.MultipleNegativesRankingLoss(modele))
    trainer.train()

    apres = mesurer(modele, test)
    print("APRÈS", json.dumps(apres, ensure_ascii=False))
    modele.save_pretrained(str(a.sortie))
    (a.sortie / "mesures.json").write_text(
        json.dumps({"base": a.modele, "epoques": a.epoques, "lot": a.lot, "taux": a.taux, "avant": avant, "apres": apres},
                   ensure_ascii=False, indent=2), encoding="utf-8")

    gain = apres["tous"]["@4"] - avant["tous"]["@4"]
    print(f"\nRecall@4 : {avant['tous']['@4']:.1%} -> {apres['tous']['@4']:.1%} ({gain * 100:+.1f} points)")
    print(f"Modèle enregistré : {a.sortie}" if gain > 0 else "Pas de gain : gardez le modèle d'origine.")


if __name__ == "__main__":
    main()
