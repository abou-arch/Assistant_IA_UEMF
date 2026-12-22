"""Étape 1 — fabrique les jeux d'entraînement et de test à partir de base_QR_EIDIA.jsonl.

    python -m entrainement.preparer_donnees

Écrit dans entrainement/donnees/ :
  embeddings_{train,test}.jsonl  {fiche_id, langue, question, passage}
  llm_{train,test}.jsonl         {id, type, langue, prompt, completion}

Deux découpages différents, volontairement :
  - embeddings : chaque fiche garde UNE formulation (variante FR, EN ou AR) pour le test ;
  - LLM : 20 % des fiches ne sont jamais vues à l'entraînement (on teste la lecture des
    fiches fournies, pas la mémoire).
Les 9 fiches « Évaluation seulement » (Q069, Q074…) n'entrent jamais dans l'entraînement.

Fichiers facultatifs, à créer dans entrainement/ pour enrichir les données :
  questions_supplementaires.jsonl  {"fiche_id": "Q011", "langue": "fr", "question": "…"}
  reponses_traduites.jsonl         {"id": "Q011", "reponse_en": "…", "reponse_ar": "…"}
"""
import argparse
import json
import random
from pathlib import Path

from rag.corpus import indexables, load_fiches
from rag.pipeline import _build_user_message
from rag.prompts import FALLBACK, SYSTEM_PROMPT
from rag.retriever import Hit

ICI = Path(__file__).parent
DONNEES = ICI / "donnees"
CHAMPS = {"fr": "variante", "en": "question_en", "ar": "question_ar"}
A_CONFIRMER = {
    "fr": "Cette information est à confirmer auprès du service concerné.",
    "en": "Please confirm this information with the relevant office.",
    "ar": "يرجى تأكيد هذه المعلومة لدى المصلحة المعنية.",
}


def lire(chemin: Path) -> list[dict]:
    if not chemin.exists():
        return []
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne.strip()]


def ecrire(nom: str, lignes: list[dict]) -> None:
    DONNEES.mkdir(exist_ok=True)
    with open(DONNEES / nom, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in lignes)
    print(f"  {nom:<24} {len(lignes):>4} exemples")


def donnees_embeddings(fiches: list[dict], extra: list[dict], rng: random.Random):
    train, test = [], []
    # Répartition équilibrée des langues réservées au test.
    langues = [list(CHAMPS)[i % 3] for i in range(len(fiches))]
    rng.shuffle(langues)
    for f, reservee in zip(fiches, langues):
        ligne = lambda langue, q: {"fiche_id": f["id"], "langue": langue, "question": q, "passage": f["texte_a_indexer"]}
        train.append(ligne("fr", f["question"]))
        for langue, champ in CHAMPS.items():
            if f.get(champ):
                (test if langue == reservee else train).append(ligne(langue, f[champ]))
        train += [ligne(x["langue"], x["question"]) for x in extra if x["fiche_id"] == f["id"]]
    vues = {x["question"].strip().lower() for x in test}
    return [x for x in train if x["question"].strip().lower() not in vues], test


def _hit(f: dict) -> Hit:
    """Même forme que ce que renvoie l'index Chroma (voir rag/build_index.py)."""
    return Hit(f["id"], 1.0, f["texte_a_indexer"], {
        "validite": f["validite"], "statut": f["statut"], "comportement": f["comportement_attendu"],
        "orientation": f["orientation"], "sources": json.dumps(f["sources"], ensure_ascii=False)})


def _distracteurs(cible: dict | None, fiches: list[dict], n: int, rng: random.Random) -> list[dict]:
    """Autres fiches du contexte : d'abord la même catégorie, comme le ferait la vraie recherche."""
    autres = [f for f in fiches if cible is None or f["id"] != cible["id"]]
    rng.shuffle(autres)
    if cible:
        autres.sort(key=lambda f: f["categorie"] != cible["categorie"])
    return autres[:n]


def exemples_llm(cibles: list[dict], fiches: list[dict], traductions: dict, refus: list[dict], k: int, rng: random.Random):
    out = []

    def ajouter(id_, type_, langue, question, contexte, reponse):
        rng.shuffle(contexte)
        out.append({
            "id": id_, "type": type_, "langue": langue,
            "prompt": [{"role": "system", "content": SYSTEM_PROMPT},
                       {"role": "user", "content": _build_user_message(question, question, [_hit(f) for f in contexte])}],
            "completion": [{"role": "assistant", "content": reponse}]})

    for i, f in enumerate(cibles):
        questions = [("fr", f["question"], f["reponse"]), ("fr", f["variante"], f["reponse"])]
        # La base n'a que des réponses en français. Sans traduction, on n'utilise PAS les questions
        # EN / AR : le modèle apprendrait à répondre en français à une question en arabe.
        for langue in ("en", "ar"):
            rep = traductions.get(f["id"], {}).get(f"reponse_{langue}")
            if rep:
                questions.append((langue, f[CHAMPS[langue]], rep))
        reserve = f["validite"] == "2024-2025" or "confirmer" in f["statut"]
        for langue, q, rep in questions:
            if q:
                fin = f" {A_CONFIRMER[langue]}" if reserve else ""
                ajouter(f["id"], "reponse", langue, q, [f, *_distracteurs(f, fiches, k - 1, rng)], f"{rep} [{f['id']}]{fin}")
        # Une fiche sur trois : la bonne fiche manque, il faut le dire au lieu d'inventer.
        # Contexte pris hors de la catégorie, pour que la réponse n'y soit vraiment pas.
        if i % 3 == 0:
            loin = [x for x in fiches if x["categorie"] != f["categorie"]]
            langue = ("fr", "en", "ar")[(i // 3) % 3]
            q = f["question"] if langue == "fr" else f[CHAMPS[langue]]
            ajouter(f["id"], "absente", langue, q, rng.sample(loin, k), FALLBACK[langue])
    for i, r in enumerate(refus):
        ajouter(f"R{i:02d}", "refus", r["langue"], r["question"], _distracteurs(None, fiches, k, rng), r["reponse"])
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Prépare les jeux d'entraînement et de test.")
    p.add_argument("--graine", type=int, default=42)
    p.add_argument("--part-test", type=float, default=0.2, help="part des fiches réservées au test du LLM")
    p.add_argument("--k", type=int, default=4, help="fiches par contexte (= TOP_K du .env)")
    a = p.parse_args()
    rng = random.Random(a.graine)

    fiches = indexables(load_fiches())
    ids = {f["id"] for f in fiches}
    extra = lire(ICI / "questions_supplementaires.jsonl")
    inconnues = {x["fiche_id"] for x in extra} - ids
    if inconnues:
        raise SystemExit(f"questions_supplementaires.jsonl : fiches inconnues ou non indexées {sorted(inconnues)}")
    traductions = {x["id"]: x for x in lire(ICI / "reponses_traduites.jsonl")}

    print("Embeddings")
    train, test = donnees_embeddings(fiches, extra, rng)
    ecrire("embeddings_train.jsonl", train)
    ecrire("embeddings_test.jsonl", test)

    print("LLM")
    melange = fiches[:]
    rng.shuffle(melange)
    n_test = round(len(melange) * a.part_test)
    f_test, f_train = melange[:n_test], melange[n_test:]
    # Contexte d'entraînement tiré des seules fiches d'entraînement : aucune fiche de test n'y apparaît.
    ecrire("llm_train.jsonl", exemples_llm(f_train, f_train, traductions, lire(ICI / "refus.jsonl"), a.k, rng))
    ecrire("llm_test.jsonl", exemples_llm(f_test, fiches, traductions, [], a.k, rng))

    if not extra:
        print("\nConseil : peu de données. Ajoutez des questions réelles dans questions_supplementaires.jsonl.")
    if not traductions:
        print("Attention : pas de reponses_traduites.jsonl, le LLM n'est entraîné aux réponses qu'en français.")


if __name__ == "__main__":
    main()
