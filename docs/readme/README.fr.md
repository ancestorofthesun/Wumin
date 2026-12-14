<h1 align="center">Wumin</h1>

<p align="center">
  <b>Créez des images de style anime sur votre propre PC Windows en les décrivant avec des mots simples.</b><br>
  Wumin installe les outils gratuits dont il a besoin, les fait tourner en arrière-plan et garde tout sur votre ordinateur.
</p>

<p align="center">
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-c0392b?style=flat-square">
  <img alt="Carte graphique NVIDIA" src="https://img.shields.io/badge/GPU-NVIDIA-555?style=flat-square">
  <img alt="Fonctionne en local" src="https://img.shields.io/badge/runs-on%20your%20PC-c0392b?style=flat-square">
  <img alt="Licence" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

<p align="center">
  <a href="../../README.md">English</a> ·
  <a href="README.es.md">Español</a> ·
  <b>Français</b> ·
  <a href="README.sv.md">Svenska</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.ko.md">한국어</a>
</p>

<!-- SCREENSHOT: docs/screenshots/create.png — l'écran Créer avec une image terminée, une description et un style sélectionné -->

---

## Ce qu'est Wumin

Wumin est une application de bureau pour générer des images par IA en local. Vous écrivez ce que vous voulez voir
(« une épéiste qui se repose sous un prunier au crépuscule »), vous choisissez un style, et Wumin le peint avec votre
carte graphique. Rien n'est envoyé à un service d'images en ligne.

En coulisses, Wumin pilote deux programmes gratuits :

- **[Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo)** peint les images. Wumin l'installe
  pour vous, le démarre quand il le faut et l'arrête quand vous avez fini.
- **[LM Studio](https://lmstudio.ai)** (facultatif) fait tourner un petit modèle de langage qui transforme votre
  description en un prompt que le modèle d'image comprend. Sans lui, Wumin construit le prompt à partir de vos mots et
  des tags propres au style.

Wumin fonctionne uniquement sous Windows.

## Fonctionnalités

- **Décrivez, ne taguez pas.** Écrivez des phrases ordinaires : l'assistant de prompt déduit le sujet, le décor, le
  cadrage et l'ambiance, puis construit le prompt. Les détails de chaque image montrent le prompt exact envoyé par
  Wumin.
- **11 styles sélectionnés** pour deux familles de modèles : sur **Anima**, Anime Through the Lens, Flat Color,
  Madruga3D, MeMaAni, Painterly et Wumin's Enhanced ; sur **Illustrious XL**, Marvel Rivals, Xu Er Thick Paint, Disney
  Golden Age, Breath of the Wild et Pixel Art. Plus un style de base pour chaque modèle. Enregistrez n'importe quel
  style comme le vôtre.
- **Des réglages simples** pour ce qui demande d'habitude des tags ou des LoRA : la lumière (Anima), l'âge et le teint
  (Illustrious).
- **Des personnages** à enregistrer et réutiliser, chacun décrit dans sa propre phrase.
- **Une galerie** avec tous les réglages de chaque image, image vers image, inpainting (peindre sur une partie pour la
  changer) et agrandissement.
- **Bibliothèque et Découvrir :** voyez vos modèles et LoRA, cherchez sur Civitai et Hugging Face, et installez des
  fichiers dans le bon dossier de Forge, sommes de contrôle vérifiées. Les publications de la communauté montrent
  comment d'autres ont fait leurs images.
- Correction **Visages et mains** (ADetailer), installée avec Forge Neo pendant la configuration.
- **Sûr par défaut.** Le mode Sûr est activé dès le départ, et les images d'enfants ou d'adolescents sont toujours
  générées en mode Sûr.
- **Sept langues :** English, Español, Français, Svenska, 简体中文, 日本語 et 한국어, avec un thème sombre et un thème
  clair.
- Une **visite guidée** de l'application après la configuration.

<!-- SCREENSHOT: docs/screenshots/gallery.png — la Galerie avec une image ouverte et son panneau de réglages -->
<!-- SCREENSHOT: docs/screenshots/library.png — Découvrir avec des résultats Civitai pour une recherche de style -->

## Configuration requise

| | |
|---|---|
| Système | Windows 10 ou 11, 64 bits |
| Carte graphique | NVIDIA (Forge Neo en a besoin). Wumin a été développé et mesuré sur une RTX 4060 de 8 Go ; les cartes avec moins de mémoire n'ont pas été testées |
| Mémoire | Testé avec 32 Go de RAM. Le plus grand modèle de l'assistant est suggéré à partir de 15 Go de RAM et 7,5 Go de mémoire vidéo |
| Espace disque | Environ 20 Go libres pour Forge Neo, plus 5,6 Go pour Anima, 6,9 Go pour WAI-Illustrious et 2,7 à 5,6 Go pour le modèle de l'assistant |
| Internet | Nécessaire pendant la configuration et pour installer des modèles ou des styles. La création d'images fonctionne hors ligne |
| Comptes | Un compte Civitai gratuit et sa clé d'API pour les modèles de départ et la plupart des styles (voir plus bas) |

## Installation

1. Téléchargez **`WuminSetup.exe`** depuis la page Releases de ce dépôt.
2. Lancez-le. Il s'installe pour votre seul utilisateur Windows, sans droits d'administrateur. Choisissez la langue de
   l'installation sur le premier écran.
3. Windows peut afficher **« Windows a protégé votre ordinateur »**, car l'installateur n'est pas encore signé.
   Choisissez **Informations complémentaires → Exécuter quand même**.
4. Lancez Wumin depuis le menu Démarrer ou le raccourci du bureau. La configuration s'ouvre la première fois.

### Ce que contient l'installateur, et ce qu'il ne contient pas

L'installateur est léger (environ 14 Mo) car il ne contient que Wumin :

| Dans l'installateur | Téléchargé pendant la configuration, depuis la source officielle |
|---|---|
| L'application Wumin (`wumin.exe`) | Forge Neo, depuis GitHub |
| Son propre Python 3.13 (embarqué), utilisé seulement par le moteur de Wumin | Git et uv portables, pour installer Forge Neo |
| Le moteur de Wumin | PyTorch et les autres paquets de Forge (installés par la configuration de Forge elle-même) |
| Les 11 styles sélectionnés et 15 profils de LoRA (réglages uniquement, aucun fichier de modèle) | Modèles de départ : Anima (avec son encodeur de texte et son VAE) et WAI-Illustrious v17 |
| | Le modèle de l'assistant (Qwen3.5 9B ou 4B), dans le dossier des modèles de LM Studio |
| | Le LoRA de chaque style, quand vous installez ce style |

Wumin ne télécharge pas LM Studio lui-même : il a son propre installateur et ses propres conditions, la configuration
vous guide donc pas à pas. Python, Git et uv n'ont pas besoin d'être déjà sur votre PC, et Wumin ne modifie pas ceux
que vous avez.

## Première configuration

La configuration est une liste d'étapes que vous pouvez suivre dans l'ordre, passer et reprendre plus tard
(Paramètres → Configuration et visite).

1. **Langue.** Choisie sur le premier écran, ou celle de Windows.
2. **Forge Neo.** Wumin trouve un Forge Neo existant ou installe sa propre copie dans `C:\Wumin\Forge-Neo` (vous pouvez
   choisir un autre dossier vide). Comptez 6 à 10 Go et 15 à 40 minutes. En cas d'interruption, **Continuer** reprend
   là où l'installation s'est arrêtée.
3. **LM Studio** (facultatif). Wumin ouvre la page de téléchargement de LM Studio et montre chaque clic de son
   installateur avec des captures d'écran.
4. **Clé Civitai.** Collez votre clé d'API (voir la section suivante).
5. **Modèles de départ.** Téléchargez Anima, Illustrious ou les deux. Wumin les place dans les dossiers de Forge et
   les vérifie.
6. **Modèle de l'assistant.** Wumin suggère Qwen3.5 9B ou 4B selon votre matériel et le télécharge dans LM Studio.
7. **Connexion.** Wumin démarre le serveur local de LM Studio et vérifie que l'assistant répond.

Une courte visite de l'application suit.

<!-- SCREENSHOT: docs/screenshots/setup.png — l'écran de configuration pendant l'étape Forge Neo -->

## Clé d'API Civitai

Civitai héberge les modèles de départ et les LoRA des styles, et beaucoup de créateurs n'autorisent le téléchargement
qu'aux utilisateurs connectés. Wumin utilise votre propre clé pour les télécharger, comme le ferait votre navigateur.

1. Connectez-vous sur [civitai.com](https://civitai.com) (le compte est gratuit).
2. Ouvrez vos **Account settings**, puis **Security & Apps**, et sous **API Keys** choisissez **Add API key**.
3. Donnez-lui un nom, créez-la et copiez-la.
4. Collez-la dans la configuration de Wumin, ou plus tard dans **Paramètres → Comptes**.

La clé est conservée dans le Gestionnaire d'identification de Windows, jamais dans un fichier de réglages ni dans un
journal, et Wumin n'en montre que les quatre derniers caractères. Vous pouvez la supprimer à tout moment dans les
Paramètres. La navigation dans Civitai depuis Wumin fonctionne sans clé.

## LM Studio et l'assistant de prompt

L'assistant de prompt est facultatif mais recommandé : il lit vos phrases et les transforme en un prompt anglais à
base de tags, celui sur lequel les modèles d'image ont été entraînés.

- **Modèle :** Wumin suggère **Qwen3.5 9B** (Q4_K_M, 5,6 Go) quand votre carte graphique a 7,5 Go ou plus et votre PC
  15 Go de RAM ou plus, et **Qwen3.5 4B** (Q4_K_M, 2,7 Go) sinon. Sur une RTX 4060, le modèle 9B a mis environ 5,4 s
  par description et le 4B environ 2,8 s ([mesures](../LLM_HARDWARE_PROFILES.md)).
- **Mémoire :** Wumin décharge le modèle de langage pendant qu'une image est peinte, pour que les deux tiennent sur une
  seule carte graphique.
- **Serveur :** Wumin démarre le serveur local de LM Studio quand il a besoin de l'assistant. Si vous l'avez démarré
  vous-même, Wumin le laisse tourner.

## Confidentialité et vos fichiers

Wumin n'a ni compte, ni télémétrie, ni statistiques d'usage. Il ne se connecte à internet que pour télécharger ce que
vous choisissez (Forge Neo, modèles, LoRA, aperçus) et pour chercher sur Civitai et Hugging Face quand vous utilisez
Bibliothèque ou Découvrir. Vos descriptions et vos images restent sur votre PC.

| Quoi | Où |
|---|---|
| L'application | `%LOCALAPPDATA%\Wumin` |
| Réglages, historique, profils, téléchargements, journaux et caches | `%LOCALAPPDATA%\com.wumin.desktop` |
| Vos images | `Images\Wumin` (`Pictures\Wumin`) |
| Forge Neo, ses modèles et LoRA (si Wumin l'a installé) | `C:\Wumin\Forge-Neo`, ou le dossier choisi |
| Le modèle de l'assistant | Le dossier des modèles de LM Studio |
| Clés d'API | Gestionnaire d'identification de Windows |

Wumin et son moteur communiquent uniquement via `127.0.0.1`, avec un port aléatoire et un nouveau jeton à chaque
session.

## Mettre à jour et désinstaller

- **Mettre à jour :** lancez un `WuminSetup.exe` plus récent. Vos réglages, votre historique et vos images sont
  conservés.
- **Désinstaller :** Paramètres Windows → Applications → **Wumin**. Le programme de désinstallation garde vos données
  sauf si vous cochez « delete app data ». Vos images dans `Images\Wumin`, Forge Neo avec ses modèles et LM Studio sont
  à part et restent jusqu'à ce que vous les supprimiez vous-même.

## Dépannage

| Problème | Que faire |
|---|---|
| « Windows a protégé votre ordinateur » | L'installateur n'est pas encore signé. Choisissez **Informations complémentaires → Exécuter quand même**. |
| L'installation de Forge Neo s'arrête | Vérifiez votre connexion et l'espace disque, puis choisissez **Continuer**. Elle reprend là où elle s'est arrêtée. |
| Un téléchargement échoue avec « connexion requise » (401/403) | Ajoutez ou vérifiez votre clé d'API Civitai dans **Paramètres → Comptes**. |
| La première image est longue, sans pourcentage | Forge charge le modèle et n'indique pas de progression pendant ce temps (environ 45 s sur le PC de référence). |
| L'assistant de prompt ne répond pas | Vérifiez que LM Studio est installé et le modèle téléchargé, puis ouvrez **Paramètres → Configuration et visite** et refaites l'étape Connexion. |
| Visages et mains est grisé | L'extension ADetailer de Forge ou ses modèles de détection manquent. Choisissez **Ajouter Visages et mains** sous l'option (ou dans la configuration) et Wumin les installe. |
| Un LoRA dont le nom de fichier est en chinois, en japonais ou contient un emoji échoue dans un Forge lancé par vous | Laissez Wumin démarrer Forge, ou définissez `PYTHONIOENCODING=utf-8` avant de lancer le vôtre. |
| Autre chose | Voir les [problèmes connus](../KNOWN_ISSUES.md) (en anglais). Les journaux sont dans `%LOCALAPPDATA%\com.wumin.desktop\logs`. |

## Signaler un bug et contribuer

Les rapports de bug et les pull requests sont les bienvenus. Lisez d'abord [CONTRIBUTING.md](../../CONTRIBUTING.md)
(en anglais) : il explique quoi mettre dans un rapport (version de Wumin, version de Windows, carte graphique, étapes
et lignes de journal utiles, sans aucune clé), comment lancer les tests et comment fonctionnent les traductions.
Utilisez les modèles d'issue de GitHub.

## Compiler depuis les sources

Voir [docs/BUILDING.md](../BUILDING.md) pour compiler `WuminSetup.exe` sous Windows, et
[docs/DEVELOPMENT.md](../DEVELOPMENT.md) pour le moteur, son API locale et l'application de bureau (en anglais).

## Pourquoi Wumin est libre et open source

J'ai utilisé Claude comme outil pour m'aider à construire cette application. Je ne suis ni pro-IA ni anti-IA ; je suis
pro-consommateur. Je veux que les entreprises ne possèdent rien et que les utilisateurs possèdent tout. Vous ne
devriez pas avoir à louer votre créativité ni vous voir refuser l'accès aux outils dont vous avez besoin pour créer.
Ce projet est open source parce que le pouvoir appartient à ceux qui créent.

<sub><i>Avertissement : ce projet a été construit avec l'aide de Claude (Anthropic) comme outil de programmation.</i></sub>

### Un mot sur les forks

Wumin est libre et open source, et il est fait pour qu'on construise dessus : forkez-le, modifiez-le, appropriez-le.
Si vous le faites, gardez la mention de copyright d'origine (`© 2026 Aden`) dans le code, gardez le nom Wumin sur ce
qui est encore Wumin et laissez l'attribution en place. Je l'ai fait pour la communauté, pas pour que quelqu'un y
mette son propre nom et vous le revende.

## Remerciements

Wumin repose sur le travail d'autres personnes : Forge Neo de Haoming02 (basé sur Forge de lllyasviel et sur Stable
Diffusion WebUI d'AUTOMATIC1111), LM Studio, le modèle Anima de CircleStone Labs, WAI-Illustrious de WAI0731 (basé sur
Illustrious XL d'OnomaAI), Qwen de l'équipe Qwen d'Alibaba, Tauri, React et Python, ainsi que chaque créateur de LoRA
dont le style figure ici.

Licences des composants inclus dans l'installateur : [docs/THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) (en anglais).

## Licence

MIT. Voir [LICENSE](../../LICENSE).

© 2026 Aden. All rights reserved.
