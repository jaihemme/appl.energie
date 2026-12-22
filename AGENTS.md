# Consignes pour appl.energie

## Reprendre le projet

Lire [docs/README.md](docs/README.md), puis le guide concerné. Vérifier la branche, le dernier commit et les modifications locales avant de travailler. GitHub synchronise le Mac, le Raspberry Pi et Codex. Préserver les changements en cours sur chaque machine.

- Développement sur MacBook Air M1, macOS 27.3, Python 3.15, PyCharm.
- Production sur `pi2.local`, compte `pi`, dépôt `/home/pi/gPlug`. Maintenir la compatibilité Python 3.9+ des scripts.
- Rédiger la documentation et les commentaires en français. Mettre à jour les guides en même temps que les options, formats, calculs et procédures concernés.
- Les fichiers de `services/` décrivent systemd et Monit. Monit tourne sous `pi` avec `~/.monitrc` et `~/monit/conf.d/`. Une publication Git et un déploiement sur le Pi sont deux opérations distinctes.

## Préserver les mesures

Cottens utilise un compteur MQTT et un SolarEdge SE10K sans batterie, en heure suisse. Conserver les options de lancement, les chemins par défaut, les noms des archives, les en-têtes et les unités. Distinguer une valeur absente d’un zéro. Tester les quarts d’heure, les transitions de jour et les données partielles lors d’un changement de calcul.

Garder les secrets OAuth, SMTP, les mesures et les journaux hors du dépôt. Ne pas lancer de collecte réelle pour les tests. L’import des modules doit rester sans effet sur le réseau ou les données. Utiliser des fichiers temporaires et des réponses simulées.

## Vérifier avant publication

Depuis la racine dans un environnement virtuel, installer les dépendances avec `python -m pip install -r requirements.txt`. Exécuter `python -m unittest discover -s tests -v` puis `git diff --check`. Ajouter un test pour les corrections de comportement. Vérifier les vues Jours, Semaines et Mois dans le navigateur si l’interface change. Signaler les vérifications impossibles ou les limites du test.

## Tags de version

Lorsqu’une version est demandée, utiliser **V<aaaammjj>-<no>**. La date est celle du marquage à Cottens (`Europe/Zurich`). La séquence décimale commence à 1, sans zéro initial, et repart à 1 chaque jour. Par exemple, après `V20261222-9`, utiliser `V20261222-10`.

1. Récupérer les références avec `git fetch origin --tags`. Vérifier que le commit testé est publié sur `main`.
2. Calculer le préfixe avec `TZ=Europe/Zurich date +V%Y%m%d`. Examiner les tags locaux et distants de cette date. Retenir le plus grand suffixe numérique et ajouter 1, même si des numéros manquent.
3. Créer un tag annoté sur le SHA vérifié, puis publier uniquement ce tag. Vérifier la cible avec `git rev-parse "$tag^{commit}"` et `git ls-remote origin "refs/tags/$tag^{}"`.
4. Ne jamais déplacer ou écraser un tag publié. En cas de collision, relire les tags et choisir le numéro suivant. Un tag identifie le code testé, indépendamment de la version déployée sur le Pi.
