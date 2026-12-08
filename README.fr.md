# Sentient

[English documentation](README.md) · Résumé français ; consultez la documentation anglaise pour toutes les fonctions.

<p align="center"><img src="https://raw.githubusercontent.com/conahmorgan2304/sentient/main/docs/images/sentient.jpg" alt="Sentient" width="420"></p>

**Un cerveau IA évolutif pour Home Assistant.**

Sentient donne à votre maison un cerveau partagé. Chaque assistant vocal et chaque automatisation utilise la même mémoire, suit les mêmes règles de la maison (quand et où parler) et devient plus intelligent avec le temps.

Il fonctionne avec l’IA que vous avez déjà dans Home Assistant (Google Gemini, OpenAI, Ollama, ou tout agent de conversation). Il n’a pas besoin de sa propre clé API.

> **Statut : stable.** Utilisé quotidiennement ; retours et issues bienvenus. Nécessite Home Assistant 2025.10 ou plus récent, un agent de conversation et, pour les fonctions caméra et arrière-plan, une entité AI Task.

## Ce qu’il fait aujourd’hui

- **Mémoire partagée à long terme.** « Souviens-toi que le clapier des lapins est près de l’abri. » N’importe quelle voix de la maison peut ensuite le rappeler. Les quasi-doublons sont fusionnés.
- **Un seul cerveau pour toutes les voix.** Cochez **Sentient** dans *Contrôler Home Assistant* de n’importe quel agent. Il reçoit les souvenirs du foyer et des outils pour se souvenir, rappeler, oublier et annoncer.
- **Règles de parole de la maison.** `sentient.say` et les outils vocaux :
  - respectent les heures de silence (les messages urgents passent quand même) ;
  - suppriment les mots que vous ne voulez jamais entendre (« monsieur », …) ;
  - éliminent les doublons ;
  - restent silencieux un certain temps après certaines automatisations ;
  - parlent là où se trouvent réellement les personnes.
- **Annonces sur les Echo.** Via Alexa Media Player (type `tts` forcé pour une meilleure compatibilité).
- **Timeline.** Journal de ce que la maison a fait et remarqué.
- **Notifications téléphone.** Choisissez les téléphones et ce qui leur est envoyé.
- **Bienvenue à la maison.** Optionnel : un message quand quelqu’un rentre après une absence.
- **Jeux d’histoire.** Optionnel : des jeux à la voix (par exemple « échapper à la maison ») où les assistants sont le maître du jeu, chacun avec sa propre mémoire. Un modèle prêt à remplir (vos noms, vos pièces), à lancer à la voix ou depuis *Réglages → Jeux d’histoire*.
- **Livres, histoires et recettes.** Optionnel : ebooks et histoires lus en entier jusqu’à « stop » ou « pause », livres audio, une voix de lecture au choix (n’importe quel service de synthèse vocale), et un mode cuisine pas à pas depuis un dossier, Mealie ou Tandoor.
- **Compteurs d’eau, de gaz et de chaleur.** Optionnel : ce que la maison a consommé aujourd’hui par rapport à la même heure la semaine dernière, et un mot quand l’eau semble fuir ou être cassée.

## Installation

1. *Paramètres → Marketplace* (Home Assistant 2026.11 et plus), cherchez **Sentient** et installez-le — il est dans le catalogue, rien à ajouter par lien. Avant 2026.11 : même chose dans HACS, puis redémarrez Home Assistant.
2. Ajoutez l’intégration (*Paramètres → Appareils et services*) et suivez l’assistant. Le [guide de configuration](docs/SETUP.md) est en anglais.
3. Pour une mise à jour, installez-la de la même façon et redémarrez Home Assistant quand il le demande.

## Configuration minimale pour les Echo

- Ajoutez vos Echo (via Alexa Media Player) dans **Haut-parleurs**.
- Désactivez **Echo : alarmes et rappels uniquement** si vous voulez que tous les messages passent.
- Utilisez `sentient.say` pour les annonces.

---

*Consultez les versions GitHub pour la version actuelle.*
