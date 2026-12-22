"""Étape 3 (facultative) — adapte le LLM au format des réponses, par LoRA.

    python -m entrainement.entrainer_llm

Le but est le COMPORTEMENT (citer [Qxxx], refuser, dire « je ne sais pas »), pas les faits :
ceux-ci restent dans la base et changent chaque année.
"""
import argparse
import json
from pathlib import Path

from .preparer_donnees import DONNEES, ICI, lire

MODELFILE = '''FROM ./fusionne
TEMPLATE """{{- range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
"""
PARAMETER stop <|im_end|>
PARAMETER temperature 0
PARAMETER num_ctx 4096
'''


def rendre_lisible_par_ollama(dossier: Path) -> None:
    """transformers 5 range rope_theta dans « rope_parameters » ; Ollama le cherche à la racine.

    Sans cette copie, l'import réussit mais le modèle ne produit que des « @@@@ ».
    """
    chemin = dossier / "config.json"
    cfg = json.loads(chemin.read_text(encoding="utf-8"))
    if "rope_theta" not in cfg and "rope_theta" in (cfg.get("rope_parameters") or {}):
        cfg["rope_theta"] = cfg["rope_parameters"]["rope_theta"]
        chemin.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description="Entraîne un adaptateur LoRA et fusionne le modèle.")
    p.add_argument("--modele", default="Qwen/Qwen2.5-7B-Instruct")
    p.add_argument("--sortie", type=Path, default=ICI / "modeles" / "qwen-eidia")
    p.add_argument("--epoques", type=float, default=3)
    p.add_argument("--lot", type=int, default=1)
    p.add_argument("--accumulation", type=int, default=8)
    p.add_argument("--taux", type=float, default=1e-4)
    p.add_argument("--rang", type=int, default=16, help="rang LoRA")
    p.add_argument("--longueur", type=int, default=3072, help="tokens max par exemple")
    p.add_argument("--max-etapes", type=int, default=-1, help="arrêt anticipé, pour un essai rapide")
    p.add_argument("--sans-4bit", action="store_true", help="ne pas quantifier (CPU, ou GPU de 24 Go et plus)")
    a = p.parse_args()

    import torch
    from datasets import Dataset
    from peft import AutoPeftModelForCausalLM, LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    gpu = torch.cuda.is_available()
    if not gpu and not a.sans_4bit:
        raise SystemExit("Aucun GPU NVIDIA détecté. Utilisez Colab, ou --sans-4bit avec un petit modèle pour un essai.")
    exemples = lire(DONNEES / "llm_train.jsonl")
    if not exemples:
        raise SystemExit("Données absentes : lancez d'abord python -m entrainement.preparer_donnees")

    tok = AutoTokenizer.from_pretrained(a.modele)
    longueurs = [len(tok(tok.apply_chat_template(x["prompt"] + x["completion"], tokenize=False))["input_ids"]) for x in exemples]
    print(f"{len(exemples)} exemples, longueur max {max(longueurs)} tokens")
    if max(longueurs) > a.longueur:
        # La réponse est à la fin : une coupe supprimerait justement ce qu'on veut apprendre.
        raise SystemExit(f"Des exemples dépassent --longueur {a.longueur} : passez --longueur {max(longueurs)}")

    bf16 = gpu and torch.cuda.is_bf16_supported()
    precision = torch.bfloat16 if bf16 else torch.float16 if gpu else torch.float32
    options = {"dtype": precision}
    if not a.sans_4bit:
        options["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=precision)
    if gpu:
        options["device_map"] = {"": 0}
    modele = AutoModelForCausalLM.from_pretrained(a.modele, **options)

    adaptateur = a.sortie / "adaptateur"
    trainer = SFTTrainer(
        model=modele, processing_class=tok,
        # Format prompt / completion : TRL ne calcule l'erreur que sur la réponse.
        train_dataset=Dataset.from_list([{"prompt": x["prompt"], "completion": x["completion"]} for x in exemples]),
        peft_config=LoraConfig(r=a.rang, lora_alpha=2 * a.rang, lora_dropout=0.05, task_type="CAUSAL_LM",
                               target_modules=["q_proj", "k_proj", "v_proj", "o_proj"]),
        args=SFTConfig(
            output_dir=str(ICI / "modeles" / "_points_de_controle"),
            num_train_epochs=a.epoques, max_steps=a.max_etapes, learning_rate=a.taux,
            per_device_train_batch_size=a.lot, gradient_accumulation_steps=a.accumulation,
            gradient_checkpointing=gpu, max_length=a.longueur, bf16=bf16, fp16=gpu and not bf16,
            use_cpu=not gpu, save_strategy="no", logging_steps=1, report_to="none", seed=42))
    trainer.train()
    trainer.save_model(str(adaptateur))

    # Fusion sur le processeur, à partir du modèle non quantifié.
    del trainer, modele
    if gpu:
        torch.cuda.empty_cache()
    fusion = a.sortie / "fusionne"
    print("Fusion de l'adaptateur…")
    entier = AutoPeftModelForCausalLM.from_pretrained(str(adaptateur), dtype=torch.float16, device_map={"": "cpu"})
    entier.merge_and_unload().save_pretrained(str(fusion))
    tok.save_pretrained(str(fusion))
    rendre_lisible_par_ollama(fusion)
    (a.sortie / "Modelfile").write_text(MODELFILE, encoding="utf-8")
    print(f"Modèle fusionné : {fusion}\nSuite : import dans Ollama, voir entrainement/README.md")


if __name__ == "__main__":
    main()
