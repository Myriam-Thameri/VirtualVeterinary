"""Démo multi-tours complète et mode interactif en ligne de commande pour VirtualVet."""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

from virtualvet.config import get_config
from virtualvet.session import VetSession


def _create_sample_images(tmp_dir: Path) -> list[Path]:
    """Crée de petites images locales de test pour illustrer l'entrée multimodale."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    img_dog = tmp_dir / "chien_patte.jpg"
    img_cat = tmp_dir / "chat_litiere.jpg"
    if not img_dog.exists():
        Image.new("RGB", (640, 480), color=(210, 175, 110)).save(img_dog)
    if not img_cat.exists():
        Image.new("RGB", (500, 500), color=(180, 180, 190)).save(img_cat)
    return [img_dog, img_cat]


def run_multi_turn_demo() -> None:
    """Exécute un scénario multi-tours couvrant relance, mise à jour d'état, RAG et rapport final."""
    config = get_config()
    session = VetSession(config=config)
    sample_imgs = _create_sample_images(Path("/tmp/virtualvet_demo_imgs"))

    turns: list[tuple[str, list[str] | None]] = [
        (
            "Bonjour, mon chien a commencé à boiter et semble un peu patraque.",
            [str(sample_imgs[0])],
        ),
        (
            "Il a environ 4 ans, pèse 28 kg, pas de perte de poids récente. "
            "Il mange un peu, boit normalement de l'eau, et il est plutôt faible depuis hier, ça reste stable.",
            None,
        ),
        (
            "Peux-tu me faire un rapport complet avec les repères et signes d'alerte ?",
            None,
        ),
    ]

    print("=== DÉMO MULTI-TOURS VIRTUALVET ===")
    for idx, (text, imgs) in enumerate(turns, start=1):
        print(f"\n--- Tour {idx} ---")
        print(f"Utilisateur : {text}" + (f" [Images: {imgs}]" if imgs else ""))
        res = session.send_message(text=text, image_paths=imgs)
        print(f"[Route: {res.decision.route} | Chunks RAG: {len(res.retrieved_chunks)}]")
        print(
            f"[État : espèce={res.state.species}, appétit={res.state.appetite}, "
            f"hydratation={res.state.hydration}, énergie={res.state.energy}, "
            f"symptômes={res.state.symptoms}]"
        )
        print(res.reply_text)


def run_interactive() -> None:
    """Boucle interactive CLI (séparez les chemins d'images par ' :: ' et plusieurs images par ';')."""
    session = VetSession(config=get_config())
    print("VirtualVet CLI interactif ('exit' ou 'quit' pour quitter).")
    print("Astuce : tapez `texte :: img1.jpg;img2.png` pour joindre des images.\n")

    while True:
        try:
            raw = input("Vous > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAu revoir.")
            break
        if not raw:
            continue
        if raw.lower() in ("exit", "quit"):
            break

        if " :: " in raw:
            text_part, imgs_part = raw.split(" :: ", 1)
            img_list = [p.strip() for p in imgs_part.split(";") if p.strip()]
        else:
            text_part, img_list = raw, []

        res = session.send_message(text=text_part, image_paths=img_list)
        print(f"\n[Route: {res.decision.route}]\n{res.reply_text}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="CLI VirtualVet")
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Lance une session conversationnelle interactive au lieu de la démo multi-tours.",
    )
    args = parser.parse_args()
    if args.interactive:
        run_interactive()
    else:
        run_multi_turn_demo()


if __name__ == "__main__":
    main()