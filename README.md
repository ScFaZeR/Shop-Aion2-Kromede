# Marché Aion 2 : Kromede

Site qui suit le marché de Kromede (Asmodiens, Europe) **24 h/24**, sans PC allumé :

- une GitHub Action relève les prix toutes les 30 minutes et garde 30 jours d'historique ;
- le site est publié sur GitHub Pages, consultable par tout le monde ;
- chaque visiteur a **sa propre liste** d'items suivis et ses alertes de prix, gardées dans son navigateur ;
- les noms des items et des catégories sont en français.

Ce que montre le site : tous les items en vente, la liste perso avec un verdict par item (bon prix, normal, cher, cible atteinte), les bonnes affaires du moment, et pour chaque item une fiche avec la courbe sur 30 jours, l'heure et le jour où il est d'habitude le moins cher, et une alerte de prix.

## Mise en place (une seule fois)

1. **Crée un dépôt public** sur GitHub (par exemple `marche-aion2`). GitHub Pages est gratuit pour les dépôts publics.
2. **Envoie tous les fichiers** de ce dossier dans le dépôt, sur la branche `main`. Le plus simple : *Add file → Upload files*, puis glisse le contenu du dossier depuis l'Explorateur Windows. Vérifie ensuite que le dossier `.github/workflows` est bien présent dans le dépôt : certains outils masquent les dossiers qui commencent par un point.
3. **Active GitHub Pages** : *Settings → Pages → Build and deployment → Source : GitHub Actions*.
4. **Lance la première collecte** : onglet *Actions* → *Collecte du marché* → *Run workflow*. Le site est en ligne dès la fin de ce premier passage (environ 25 minutes), avec tous les prix actuels. L'historique sur 30 jours se remplit ensuite au fil des passages, en quelques heures, parce que la source répond lentement (plusieurs secondes par item) : les courbes et les verdicts apparaissent item par item. Une fois tout rempli, chaque passage dure environ une minute.
5. **Ouvre le site** : l'adresse s'affiche dans *Settings → Pages*, de la forme `https://<ton-pseudo>.github.io/<nom-du-depot>/`. Partage-la à tes potes.

## Bon à savoir

- **Fraîcheur des prix** : la source relève le marché à peu près toutes les heures, et le site se met à jour toutes les 30 minutes. Ce n'est pas de la seconde près.
- **Alertes** : elles sont personnelles et marchent tant que la page est ouverte (même dans un onglet en arrière-plan) : notification du navigateur et petit son. Le bouton « Enregistrer dans un fichier » de *Ma liste* permet de sauvegarder sa liste ou de la passer sur un autre PC.
- **Changer ou ajouter un serveur** : modifie `collecteur/config.json`, par exemple `"serveurs": ["Kromede", "Bakarma"]`. Un sélecteur de serveur apparaît alors dans le site.
- **Planning** : GitHub met en pause les tâches planifiées d'un dépôt public resté 60 jours sans commit. Le workflow s'en charge tout seul avec un commit vide tous les 50 jours.
- **Si le site affiche « Les prix n'ont pas été relevés depuis… »** : regarde l'onglet *Actions*. Une collecte en échec ne casse pas le site, il garde simplement la dernière version.

## Tester sur ton PC avant de publier

Double-clique sur `Apercu local.bat` (il faut Python 3). Il fait une collecte rapide (2 à 3 minutes, historique d'une partie des items seulement) dans `_apercu/` puis ouvre http://localhost:8765. N'ouvre pas `site/index.html` directement : la page a besoin du dossier `data/` créé par la collecte.

## Sources et crédits

- Prix : [aion2.exchange](https://aion2.exchange), API publique en lecture seule. Le collecteur l'interroge une à deux fois par passage, en espaçant ses requêtes.
- Noms français : [MetaBot.GG](https://metabot.gg/fr_FR/aion-2/items), noms officiels tirés des fichiers du jeu. Chaque fiche du site renvoie vers la page MetaBot de l'item.
- Projet de fans, sans lien avec NCSOFT. Aucune donnée du jeu ni du compte n'est lue : tout vient de ces deux sites publics.
