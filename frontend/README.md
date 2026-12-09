# VirtualVet — Interface de chat

Interface web React + Vite + Tailwind CSS pour discuter avec un assistant vétérinaire IA en
français, avec possibilité de joindre des images.

## Démarrage

```bash
cd frontend
npm install
npm run dev
```

L'application est ensuite disponible sur http://localhost:5173.

## Configuration

Copier `.env.example` vers `.env` :

```bash
cp .env.example .env
```

| Variable | Description |
| --- | --- |
| `VITE_API_URL` | URL de base du backend, par exemple `http://localhost:8000`. Si vide, le **mode démo** est activé automatiquement. |
| `VITE_USE_DEMO` | `true` pour forcer le mode démo même si une API est configurée. |

Le mode démo permet de tester toute l'interface (envoi, pièces jointes, historique) sans backend :
les réponses sont simulées localement.

## Contrat API attendu

`POST {VITE_API_URL}/chat` avec `multipart/form-data` :

- `message` : texte du message (1 à 4000 caractères)
- `history` : chaîne JSON des 20 derniers messages `[{"role":"user","content":"..."}]`
- `images` : fichiers images joints (0 à 5, `image/jpeg`, `image/png`, `image/webp`, `image/gif`, 5 Mo max par image)
- `conversation_id` : identifiant de conversation (optionnel)

Réponse JSON attendue : `{ "reply": "texte de la réponse" }` (avec `conversation_id` et `meta`
optionnels). Les clés `response`, `answer`, `content`, `message.content` et `data.reply` sont
également acceptées.

En cas d'erreur, le backend renvoie `{ "detail": "message en français" }` que l'interface affiche
directement. Un timeout de 60 s est appliqué à chaque appel.

> La couche d'appel est isolée dans `src/lib/api.js` : adaptez ce fichier si votre backend
> utilise un autre format (route, streaming, authentification…).

## Fonctionnalités

- Chat en français avec bulles utilisateur/assistant et rendu léger du texte (gras, listes, code).
- Pièces jointes images : bouton, glisser-déposer, collage depuis le presse-papier, aperçus,
  suppression et visualisation plein écran.
- Historique des conversations conservé dans `localStorage` (création, sélection, suppression,
  effacement d'une conversation).
- Panneau des discussions réductible : croix à côté de « VirtualVet » pour le masquer, bouton dans
  l'en-tête pour le réafficher (état mémorisé).
- Indicateur de saisie, gestion des erreurs, raccourcis `Entrée` / `Maj + Entrée`.
- Interface responsive avec menu latéral sur mobile.
- Avertissement : les réponses ne remplacent pas une consultation vétérinaire.

## Structure

```
src/
├── App.jsx                  Composition générale
├── components/              Interface (sidebar, en-tête, messages, composeur, icônes)
├── hooks/useChat.js         État et logique des conversations
└── lib/                     API, stockage local, constantes et utilitaires
```

## Commandes utiles

```bash
npm run dev      # serveur de développement
npm run build    # build de production
npm run lint     # vérification ESLint
npm run preview  # prévisualisation du build
```
