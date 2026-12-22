# Guide d'entraînement

Pour la personne chargée d'améliorer les modèles de l'assistant EIDIA. Il n'est pas nécessaire de connaître le reste du projet.

## À savoir avant de commencer

L'assistant fonctionne en deux temps : un **modèle de recherche** (`multilingual-e5-base`) trouve les 4 fiches les plus proches de la question, puis un **LLM** (`qwen2.5:7b` dans Ollama) rédige la réponse à partir de ces fiches.

- **Les faits ne s'apprennent pas.** Frais, dates et contacts restent dans la base, qui change chaque année. On entraîne la recherche et la façon de répondre.
- **La recherche d'abord.** Si la bonne fiche n'est pas trouvée, aucun LLM ne peut bien répondre. L'étape LLM est facultative.
- **La base doit être relue avant.** Aucune fiche ne l'est aujourd'hui (voir [la revue](../docs/05-revue.md)).

| Étape | Script | Matériel | Obligatoire |
|---|---|---|---|
| 1. Données | `preparer_donnees` | Tout ordinateur | Oui |
| 2. Recherche | `entrainer_embeddings` | Processeur possible, GPU plus rapide | Oui |
| 3. LLM | `entrainer_llm` | GPU NVIDIA, 16 Go conseillés (Colab T4) | Non |
| 4. Évaluation | `evaluer` | Ollama lancé | Oui, avant et après |

## Installation

Toutes les commandes se lancent **à la racine du dépôt**, avec Python 3.10 ou plus.

```powershell
python -m venv .venv-train
```
```powershell
.venv-train\Scripts\Activate.ps1
```

Installez d'abord PyTorch pour votre carte ([sélecteur officiel](https://pytorch.org/get-started/locally/)), puis :

```powershell
pip install -r entrainement/requirements.txt
```

Sur **Google Colab** (Exécution → Modifier le type d'exécution → GPU), PyTorch est déjà installé :

```python
!git clone -b Abou https://github.com/abou-arch/Assistant_IA_UEMF.git
%cd Assistant_IA_UEMF
!pip install -q -r entrainement/requirements.txt
```

## Étape 0 : mesurer l'existant

Sans mesure de départ, impossible de savoir si l'entraînement a servi.

```powershell
python -m entrainement.preparer_donnees
```
```powershell
python -m rag.build_index
```
```powershell
ollama pull qwen2.5:7b
```
```powershell
python -m entrainement.evaluer --nom avant
```

L'évaluation pose 51 questions. Sur un ordinateur sans GPU, comptez environ une minute par question ; `--limite 10` fait un essai rapide.

## Étape 1 : les données

`preparer_donnees` crée 204 exemples pour la recherche et 138 pour le LLM. C'est peu : **ajouter de bonnes données aura plus d'effet que changer les réglages.** Deux fichiers facultatifs, une ligne JSON par exemple, à créer dans `entrainement/` :

`questions_supplementaires.jsonl` : de vraies questions d'étudiants, avec fautes et abréviations. Visez 5 par fiche, en commençant par les filières (Q009 à Q014), les plus mal retrouvées.

```json
{"fiche_id": "Q011", "langue": "fr", "question": "c koi la filiere cyber"}
```

`reponses_traduites.jsonl` : la base n'a que des réponses en français. Sans ce fichier, le LLM n'apprend à répondre qu'en français, ce qui peut **dégrader l'anglais et l'arabe**. Faites relire les traductions.

```json
{"id": "Q011", "reponse_en": "...", "reponse_ar": "..."}
```

Relancez ensuite `preparer_donnees`. Les 9 fiches « Évaluation seulement » (Q069, Q074…) servent d'examen : ne les ajoutez jamais aux données d'entraînement.

## Étape 2 : le modèle de recherche

```powershell
python -m entrainement.entrainer_embeddings
```

Le script affiche le recall avant et après, sur des formulations jamais vues. **@4** est le chiffre à suivre : l'assistant lit 4 fiches. S'il ne progresse pas, gardez le modèle d'origine.

Résultat de référence, obtenu le 22 décembre 2026 avec les réglages par défaut et sans question supplémentaire (23 minutes sur processeur) :

| Langue | Questions | @1 avant | @1 après | @4 avant | @4 après |
|---|---|---|---|---|---|
| FR | 23 | 56,5 % | 69,6 % | 87,0 % | 91,3 % |
| EN | 23 | 82,6 % | 95,7 % | 95,7 % | 100 % |
| AR | 22 | 72,7 % | 100 % | 95,5 % | 100 % |
| **Toutes** | 68 | **70,6 %** | **88,2 %** | **92,6 %** | **97,1 %** |

Le français reste le point faible. Le gain @4 ne porte que sur 3 questions, et les questions de test sont des reformulations ou des traductions de questions vues à l'entraînement : attendez-vous à moins bien sur de vraies questions d'étudiants. L'effet sur les réponses finales n'a pas été mesuré.

Pour l'utiliser, modifiez `.env`, puis reconstruisez l'index. Sans cette reconstruction, les résultats n'ont aucun sens :

```dotenv
EMBED_MODEL=entrainement/modeles/e5-eidia
```
```powershell
python -m rag.build_index
```

Le nom du dossier doit contenir `e5` : `rag/embeddings.py` s'en sert pour ajouter les préfixes `query:` et `passage:`.

## Étape 3 : le LLM (facultatif)

À faire seulement si l'évaluation montre de mauvais comportements (citations absentes, refus ratés) alors que la bonne fiche est trouvée.

```powershell
python -m entrainement.entrainer_llm
```

Mémoire insuffisante ? Prenez `--modele Qwen/Qwen2.5-1.5B-Instruct`. La fusion finale demande aussi environ 16 Go de mémoire vive pour le modèle 7B : si Colab s'arrête à ce moment, l'adaptateur est déjà enregistré dans `modeles/qwen-eidia/adaptateur`.

Importez ensuite le modèle dans Ollama. Le script a déjà écrit le `Modelfile` :

```powershell
ollama create qwen-eidia --quantize q4_K_M -f entrainement/modeles/qwen-eidia/Modelfile
```
```powershell
ollama run qwen-eidia "Bonjour, qui es-tu ?"
```

Si la réponse n'est qu'une suite de « @@@@ », l'import est mauvais : le `config.json` du modèle fusionné doit contenir `rope_theta` à la racine (le script l'ajoute).

<details>
<summary>Entraîné sur Colab ? Réduisez le modèle avant de le télécharger (environ 5 Go au lieu de 15)</summary>

Cette variante avec [llama.cpp](https://github.com/ggml-org/llama.cpp) n'a pas été testée dans ce projet.

```bash
git clone --depth 1 https://github.com/ggml-org/llama.cpp
pip install -r llama.cpp/requirements.txt
python llama.cpp/convert_hf_to_gguf.py entrainement/modeles/qwen-eidia/fusionne --outfile qwen-eidia-f16.gguf --outtype f16
cmake -S llama.cpp -B llama.cpp/build && cmake --build llama.cpp/build --target llama-quantize -j
./llama.cpp/build/bin/llama-quantize qwen-eidia-f16.gguf qwen-eidia-q4.gguf Q4_K_M
```

Téléchargez `qwen-eidia-q4.gguf` et `Modelfile` dans le même dossier, remplacez la première ligne du `Modelfile` par `FROM ./qwen-eidia-q4.gguf`, puis lancez `ollama create qwen-eidia -f Modelfile` (sans `--quantize`).

</details>

Puis, dans `.env` : `LLM_PROVIDER=ollama` et `LLM_MODEL=qwen-eidia`.

## Étape 4 : comparer

```powershell
python -m entrainement.evaluer --nom apres
```

Comparez `rapports/avant.csv` et `rapports/apres.csv` (ils s'ouvrent dans Excel). Changez **un seul modèle à la fois**, sinon on ne sait pas lequel a agi.

| Mesure | Lecture |
|---|---|
| Bonne fiche retrouvée | Qualité de la recherche |
| Bonne fiche citée | Le LLM s'appuie sur la bonne fiche |
| Bonne langue | Doit rester stable en anglais et en arabe |
| Avec nombre inventé | Nombre absent des fiches lues : **chaque cas est à vérifier** |

Ces mesures sont indicatives. Relisez les réponses et notez-les dans `note_humaine_0_2` (0 faux, 1 incomplet, 2 correct). Les 4 pièges Q074 à Q077 doivent tous être refusés.

**Gardez le nouveau modèle si** la recherche ou les notes progressent, sans nouveau nombre inventé, sans perte en anglais ou en arabe, et avec les 4 pièges refusés.

## À rendre à l'équipe

1. Les deux rapports CSV et `modeles/e5-eidia/mesures.json`.
2. Les fichiers de données ajoutés, à commiter.
3. Les modèles, par Drive ou Hugging Face en dépôt privé : trop lourds pour Git, qui les ignore.
4. Les lignes à changer dans `.env`.

## Limites

- `entrainer_llm` a été testé de bout en bout sur un petit modèle (Qwen 0.5B, 2 étapes, sans GPU). Le modèle 7B et la quantification 4 bits sur GPU n'ont pas encore été essayés : commencez par `--max-etapes 2`.
- Le test de recherche contient 68 questions : un écart d'une ou deux questions (1,5 à 3 points) n'est pas significatif.
- Les textes indexés sont vus pendant l'entraînement de la recherche. Il mesure de nouvelles formulations, pas de nouvelles fiches : réentraînez ou réévaluez quand la base change beaucoup.

## En cas de problème

| Message | Solution |
|---|---|
| `Données absentes` | Lancer `python -m entrainement.preparer_donnees` |
| `No module named rag` | Se placer à la racine du dépôt |
| `CUDA out of memory` | `--lot 8` (recherche), ou un modèle plus petit (LLM) |
| `Des exemples dépassent --longueur` | Reprendre la valeur proposée par le message |
| `Aucun GPU NVIDIA détecté` | Utiliser Colab |
| Réponses incohérentes après un changement de modèle | Relancer `python -m rag.build_index` |
