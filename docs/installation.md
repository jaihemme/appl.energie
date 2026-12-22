# Installation et accès SolarEdge

[Accueil](README.md) · [Exploitation](exploitation.md)

## Raspberry Pi

Les unités fournies utilisent `/usr/bin/python3` et le compte `pi`. Le projet suppose Python 3.9 ou plus récent, Flask, Paho MQTT 2.x et les données de fuseaux horaires. Le collecteur solaire utilise la bibliothèque standard, notamment `fcntl` et `zoneinfo`.

Depuis la copie existante du dépôt, vérifier l’interpréteur réellement employé par systemd.

```bash
cd /home/pi/gPlug
/usr/bin/python3 --version
/usr/bin/python3 -c 'import flask, paho.mqtt.client as m; print(m.CallbackAPIVersion.VERSION2)'
/usr/bin/python3 -c 'from zoneinfo import ZoneInfo; print(ZoneInfo("Europe/Zurich"))'
timedatectl
```

Sur une nouvelle installation Raspberry Pi OS, les paquets à vérifier sont `python3-flask`, `python3-paho-mqtt`, `tzdata` et `monit`. Si la distribution fournit Paho 1.x, utiliser un environnement virtuel avec Paho 2.x et adapter l’interpréteur dans l’unité MQTT. Activer un environnement dans le terminal ne change pas le Python de systemd.

Régler l’horloge du Pi sur l’heure suisse. Le compteur et le dashboard utilisent la date locale de la machine. Le solaire utilise explicitement `Europe/Zurich`.

### Entrée MQTT

[logger.py](../logger.py) contient les constantes de connexion et le dossier de sortie. Il crée le dossier et l’en-tête de `energy.csv` si nécessaire. Vérifier le sujet configuré sur Tasmota et la présence de `z.TS` dans les messages.

**Confidentialité.** La version documentée se connecte à `broker.emqx.io` sur le port 1883, sans authentification ni TLS. Ce courtier public ne garantit ni confidentialité ni authenticité des mesures. Pour migrer vers un courtier privé, adapter ensemble la publication Tasmota et l’abonnement du collecteur. L’ordre de démarrage après Mosquitto dans systemd ne sélectionne pas le courtier.

## SolarEdge Monitoring V2

L’installation de Cottens comporte un onduleur SE10K sans batterie. Pour un site déjà autorisé et en fonctionnement, passer directement à [l’exploitation](exploitation.md). Un lancement ordinaire réutilise les jetons.

### 1. Enregistrer l’application

Dans la [console SolarEdge](https://developer.solaredge.com/), choisir Monitoring API, accès **Site Access** et permission **SITE_DATA**. Cette permission est configurée dans la console. Une ancienne clé V1 ne permet pas cet accès.

| Champ | Valeur pour le collecteur |
|---|---|
| Origine, si demandée | `http://localhost:8080` |
| Redirection par défaut recommandée | `http://localhost:8080/oauth/callback` |
| Autre chemin accepté par le script | `http://localhost:8080/` |
| Returned URL | Laisser vide |

Le lien généré laisse SolarEdge utiliser la redirection enregistrée. Le port 8080 accueille temporairement la réponse OAuth. Le dashboard utilise un autre port.

### 2. Configurer le compte pi

```bash
mkdir -p ~/.config/cottens
chmod 700 ~/.config/cottens
touch ~/.config/cottens/solar.env
chmod 600 ~/.config/cottens/solar.env
nano ~/.config/cottens/solar.env
```

Renseigner les trois valeurs localement, une par ligne.

```dotenv
SOLAREDGE_SITE_ID=IDENTIFIANT_NUMERIQUE_DU_SITE
SOLAREDGE_CLIENT_ID=IDENTIFIANT_APPLICATION
SOLAREDGE_CLIENT_SECRET=SECRET_APPLICATION
```

Les variables d’environnement ont priorité sur le fichier. `--env-file` permet de choisir un autre fichier d’identifiants. Les jetons restent sous le dossier personnel du compte qui exécute le script.

### 3. Autoriser le Raspberry Pi depuis Safari sur le Mac

Si le service solaire tourne déjà, suivre la [procédure de maintenance](exploitation.md) avant de lancer une nouvelle instance. Libérer le port 8080 du Mac puis ouvrir cette session depuis le Mac.

```bash
ssh -o ExitOnForwardFailure=yes -L 8080:127.0.0.1:8080 pi@pi2.local
```

Dans la session du Pi, exécuter sans sudo :

```bash
cd /home/pi/gPlug
/usr/bin/python3 logger_solar.py --authorize --once --days 7
```

Ouvrir le **nouveau lien** affiché dans Safari, sélectionner Cottens et approuver dans les dix minutes. Le tunnel transfère le retour du navigateur au Pi. Le terminal doit afficher « Autorisation SolarEdge enregistrée » puis les périodes téléchargées. Attendre le retour à l’invite avant de fermer la session avec `exit`.

Le fichier `tokens-<site>.json` contient les jetons renouvelés automatiquement. Le fichier `.lock` peut rester après la fin du programme. Sa présence ne prouve ni une connexion réussie ni une instance active. Le tunnel est inutile pour les collectes suivantes.

| Option de logger_solar.py | Effet |
|---|---|
| `--authorize` | Lance le consentement interactif avant la collecte |
| `--once` | Termine après un cycle |
| `--days N` | Demande de 1 à 365 jours, aujourd’hui inclus. Une reprise en retard peut remonter plus loin |
| `--data-dir DOSSIER` | Choisit le dossier des mesures et du suivi des appels |
| Sans option | Collecte continue, quatre jours à la première synchronisation, puis reprise enregistrée |

Pour démarrer les services, suivre [la procédure systemd](exploitation.md).

## Installer les dépendances et exécuter les tests

Sur macOS ou Linux, depuis la racine du projet, utiliser un environnement virtuel. Dans PyCharm, sélectionner le même interpréteur. Les intervalles de versions de [requirements.txt](../requirements.txt) couvrent Flask, Paho MQTT et la base des fuseaux horaires. Le module unittest est fourni avec Python.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -v
```

Les [tests réseau et dashboard](../tests/test_energie.py) couvrent notamment le démarrage MQTT simulé, les index, la rotation des archives, les lacunes et les trois vues Flask. Les [tests SolarEdge](../tests/test_solaire.py) vérifient la synchronisation, les corrections tardives, la rotation, le renouvellement OAuth et le plafond local.

Après installation, la suite fonctionne sans Internet, clé SolarEdge, courtier MQTT ni copie des mesures. Elle ne contrôle pas les services du Raspberry Pi ou le rendu JavaScript. Pour valider une modification visuelle, ouvrir les trois vues avec les données de test et vérifier les infobulles, la navigation et les widgets.

## Tester le dashboard sur Mac avec PyCharm

Depuis le dossier du projet, copier les mesures du Pi dans un dossier de test distinct. Les jetons et le fichier SMTP restent sur le Pi.

```bash
mkdir -p data/test
rsync -av --include='energy*.csv' --include='energie*.csv' --include='solar*.csv' --exclude='*' pi@pi2.local:/home/pi/gPlug/data/ ./data/test/
.venv/bin/python dashboard.py --data-dir ./data/test --port 5001
```

Dans PyCharm, choisir `.venv/bin/python`, le script `dashboard.py`, le dossier du projet comme répertoire de travail et `--data-dir ./data/test --port 5001` comme paramètres. Ouvrir [localhost:5001](http://localhost:5001). Une copie figée ne reçoit pas les mesures suivantes. Les CSV courants doivent correspondre à la date de consultation.

Flask écoute sur toutes les interfaces. Limiter l’accès au réseau de confiance, car le script ne fournit ni authentification ni terminaison HTTPS.

### Références SolarEdge

[Accès propriétaire](https://api-docs.solaredge.com/docs/developer-platform/df8kx5j4z9vi0-homeowner-and-self-access-guide) · [Authentification](https://api-docs.solaredge.com/docs/developer-platform/g09jmvp5t2cok-authentication) · [Énergie du site](https://api-docs.solaredge.com/docs/basic-monitoring-api/jauqhott7zjpo-site-energy) · [Quotas](https://api-docs.solaredge.com/docs/developer-platform/pwh8p4k2wtajh-tiers-and-rate-limits)
