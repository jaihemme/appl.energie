# Énergie de Cottens

Ce dossier décrit les scripts de cette révision et l’installation déclarée sur `pi2.local`. La collecte MQTT et l’autorisation SolarEdge ont été confirmées sur le Raspberry Pi. Les fichiers du dépôt décrivent la configuration prévue. Pour vérifier les services réellement actifs, utiliser les commandes ci-dessous.

## Par où commencer ?

| Besoin | Document |
|---|---|
| Installer le projet, lancer un test sur Mac ou autoriser le site solaire | [Installation et accès SolarEdge](installation.md) |
| Comprendre les chiffres, les fichiers CSV et les périodes incomplètes | [Tableau de bord et données](donnees.md) |
| Déployer une mise à jour, gérer Monit ou résoudre une panne | [Exploitation et dépannage](exploitation.md) |

## De la mesure à l’écran

```text
Compteur de Cottens → Tasmota → MQTT → logger.py       → energy*.csv ─┐
                                                                       ├→ dashboard.py → navigateur
Onduleur SE10K → SolarEdge V2 → OAuth → logger_solar.py → solar*.csv ──┘
                                                       → solar_overview.json → Monit
```

Les trois programmes s’exécutent séparément sous le compte `pi`. Le [dashboard](../dashboard.py) lit les CSV à chaque requête. Ouvrir la page ne consomme aucun crédit SolarEdge. Les collecteurs continuent à fonctionner pendant un redémarrage du dashboard.

| Composant | Fonction | Cadence |
|---|---|---|
| [logger.py](../logger.py) | Enregistre les mesures réseau publiées par Tasmota | À chaque message exploitable |
| [logger_solar.py](../logger_solar.py) | Télécharge les quarts d’heure solaires terminés | Au lancement, puis 45 min après chaque cycle |
| [dashboard.py](../dashboard.py) | Calcule les bilans et affiche les graphiques | Actualisation toutes les 30 s pour les périodes se terminant aujourd’hui |

Sur le réseau local, l’accès Flask direct par défaut est [http://pi2.local:5000](http://pi2.local:5000). Une éventuelle adresse HTTPS dépend de la configuration externe au dépôt.

## Vérification rapide sur le Raspberry Pi

Depuis une session SSH sous `pi`, ces commandes consultent l’état sans interrompre la collecte.

```bash
cd /home/pi/gPlug
git status --short --branch
systemctl is-active gplug-logger gplug-logger-solar gplug-dashboard
monit -c "$HOME/.monitrc" summary
tail -n 2 data/energy.csv
ls -l data/solar_overview.json
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5000/
```

On attend trois lignes `active`, un compteur qui progresse, un résumé solaire récent et un statut HTTP 200. Un statut 200 confirme que la page répond. Vérifier également la date et les valeurs affichées.

## Emplacements à retenir

| Emplacement | Rôle |
|---|---|
| `/home/pi/gPlug/` | Dépôt sur le Raspberry Pi |
| `/home/pi/gPlug/data/` | Mesures, archives et état de synchronisation, exclus de Git |
| [services/](../services/) | [Correspondance des fichiers et services actifs](exploitation.md#fichiers-du-dépôt-et-noms-en-production) et [test d’alerte](../services/test_mail.monit) |
| `/etc/systemd/system/` | Unités installées sur le Pi |
| `~/.monitrc` et `~/monit/conf.d/` | Configuration Monit du compte `pi` |
| `~/.config/cottens/` | Identifiants et jetons SolarEdge privés |

Ne jamais publier les secrets, les jetons ou une URL de retour OAuth. Le fichier [.gitignore](../.gitignore) exclut les mesures, les secrets courants et les fichiers de travail. Vérifier les fichiers ajoutés à Git avant chaque publication. Sauvegarder les mesures séparément du dépôt.

## Développement et versions

Le fichier [AGENTS.md](../AGENTS.md) décrit les conventions et la numérotation des versions. Les [tests automatisés](../tests/) s’exécutent sur Mac ou Linux avec les [dépendances du projet](../requirements.txt). Voir [Installation](installation.md) pour les commandes.

Pour retrouver la version de la copie locale, exécuter les commandes suivantes depuis le dépôt.

```bash
git fetch origin --tags
git describe --tags --always --dirty
git tag --points-at HEAD
```

Un nom comme `V20261222-1` désigne la première version marquée le 22 décembre 2026 à Cottens. Si la dernière commande ne renvoie rien, le commit courant ne porte aucun tag. Récupérer les tags ne change ni le code local ni les processus en cours.
