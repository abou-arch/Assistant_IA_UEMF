# Revue du projet (22 décembre 2026)

Portée : `rag/`, `api/`, `frontend/`, la base Q/R et le dépôt, sur la branche `Abou`. Les points marqués **vérifié** ont été reproduits en exécutant le code ; les autres viennent de la lecture. Rien n'a été corrigé dans le cadre de cette revue.

## En bref

L'architecture est saine : les sources viennent de la base et jamais du LLM, les citations sont vérifiées, le prompt est défensif et le pipeline est testé. Trois points sont à traiter avant une démo publique : les refus affichés avec une source sans rapport (1), la recherche faible sur les filières (2) et la base que personne n'a relue (3).

## À corriger en priorité

### 1. Un refus s'affiche comme une réponse sourcée — vérifié
`rag/pipeline.py`, fonction `answer` : `used = [...] or [hits[0]]`. Quand le LLM ne cite aucune fiche, le code prend la plus proche. Une demande de recette de tajine, avec un LLM simulé qui refuse, a renvoyé `comportement = repondre_citer`, la source « Acte d'engagement 2024-2025 » et une validité 2024-2025.

**Correction proposée :** si rien n'est cité, renvoyer `sources=[]`, `fiches=[]` et un indicateur « sans citation », que l'API traduit en `refus_perimetre` ou `non_publie_orienter`. Aujourd'hui, l'API ne produit jamais les comportements de refus du contrat.

### 2. La recherche rate souvent les fiches des filières — vérifié
Calculé depuis `rag/reports/retrieval_eval.csv` (68 fiches indexées, 204 requêtes) :

| Langue | @1 | @3 | @5 |
|---|---|---|---|
| FR (variantes) | 63 % | 84 % | 90 % |
| EN | 87 % | 93 % | 96 % |
| AR | 68 % | 94 % | 96 % |

Q011 (cybersécurité) est hors du top 5 dans les trois langues, Q012 (IA) en français et en anglais, Q014 (robotique) en français. Or les cartes de filières du site envoient justement ces questions.

**Correction proposée :** d'abord indexer aussi la variante et les questions EN / AR (peu de travail, sans entraînement). Il faudra alors de nouvelles questions pour évaluer, car celles du test seraient dans l'index. Ensuite, si besoin, affiner le modèle : voir [entrainement/README.md](../entrainement/README.md).

### 3. Aucune fiche n'est relue — vérifié
`python -m rag.check_corpus` : 77 fiches sur 77 sans relecteur, 20 « à confirmer », 6 encore en 2024-2025 (Q037, Q039 à Q042, Q068) et Q047 à compléter. Entraîner un modèle sur ces textes fixerait leurs erreurs : la relecture passe avant.

### 4. Aucun seuil hors périmètre
`MIN_SCORE=0.0` : le LLM est toujours appelé, même sans fiche pertinente. Lancer `python -m rag.eval_retrieval`, qui propose un seuil s'il en existe un. Si les scores se chevauchent, le refus repose sur le prompt seul.

## Importants

| # | Constat | Où | Proposition |
|---|---|---|---|
| 5 | Le détail technique des erreurs est envoyé au visiteur (adresse du serveur, par exemple). Tout échec est annoncé `llm_indisponible`, même un index absent. **Vérifié** | `api/main.py`, `chat` | Journaliser le détail, renvoyer un message fixe, distinguer les causes |
| 6 | Les conversations restent en mémoire sans limite ni expiration | `api/main.py`, `CONVERSATIONS` | SQLite comme prévu, ou un plafond |
| 7 | Pas de limite de débit, alors que chaque message coûte jusqu'à 2 appels au LLM | `api/main.py` | `slowapi`, 20 messages par minute |
| 8 | « Nouvelle conversation » pendant une attente : l'ancienne réponse arrive dans la nouvelle conversation | `ChatWidget.tsx` | Annuler la requête en cours |
| 9 | Un clic sur la FAQ pendant une attente ouvre le chat, mais la question est ignorée sans message | `ChatWidget.tsx`, `envoyer` | Mettre en attente ou prévenir |
| 10 | Un message fait d'espaces est accepté (200), et l'erreur 422 n'a pas le format du contrat. **Vérifié** | `api/main.py` | Nettoyer avant de valider, ajouter un gestionnaire 422 |
| 11 | Écarts avec le contrat : 500 caractères au lieu de 1 000 ; `/categories`, `/conversations/{id}` et `/avis` absents | `docs/02-contrat-api.md` | Aligner le contrat ou l'API |
| 12 | La langue choisie dans l'interface n'est pas utilisée : le pipeline la devine, et choisit le français en cas de doute | `api/main.py`, `rag/pipeline.py` | La passer comme valeur par défaut |

## Dépôt — vérifié

- `.env` est suivi par Git. La clé API y est vide, donc rien n'a fui, mais une clé ajoutée plus tard partirait sur GitHub.
- `rag/__pycache__/`, `rag/rag_EIDIA.zip` et l'index `rag/chroma_db_st/` sont aussi versionnés.

À faire par l'auteur de ces fichiers, qui les garde sur son disque :

```powershell
git rm -r --cached .env rag/__pycache__ rag/rag_EIDIA.zip
```

## Tests

Les 7 tests du pipeline passaient lors de leur dernière exécution. Il manque des tests pour l'API et le front, et une évaluation des réponses du LLM : `entrainement/evaluer.py` couvre ce dernier point.
