# Tableau de bord et données

[Accueil](README.md) · [Installation](installation.md) · [Dépannage](exploitation.md)

## Lire le tableau de bord

- **Jours** revient à aujourd’hui et affiche 96 créneaux de 15 minutes. **Semaines** et **Mois** couvrent respectivement 7 et 30 jours glissants, aujourd’hui inclus.
- Les chevrons avancent ou reculent d’une période complète. Exemple pour une semaine se terminant le 21 décembre 2026 : `/?period=week&end=2026-12-21`. Les autres valeurs de `period` sont `day` et `month`.
- La poignée **⠿** déplace un bloc à la souris ou avec les flèches du clavier. Le navigateur conserve la disposition pour cette adresse et ce port. **↺** rétablit la disposition initiale.
- Survoler un graphique pour voir les valeurs. Un tiret signale une mesure indisponible. Un zéro correspond à une valeur numérique enregistrée ou calculée.
- Les nombres utilisent l’apostrophe pour les milliers. La puissance s’exprime en W et l’énergie en kWh.

| Bloc | Interprétation |
|---|---|
| Échanges avec le réseau | Soutirage au-dessus de zéro, injection au-dessous. Les deux cumuls sont positifs. |
| Bilan cumulé du réseau | Somme progressive du soutirage moins l’injection sur les points disponibles dans les deux séries. |
| Production solaire | Production mesurée et consommation estimée de la maison sur les quarts exploitables. |
| Flux d’énergie | Moyennes du dernier quart solaire disponible dans la période. Sans relevé solaire, le bloc affiche les dernières puissances réseau disponibles en fin de période. |
| Cumuls de la période | Les deux jauges indiquent la part de chaque sens dans le total soutiré + injecté. |
| Index du compteur | Relevés cumulés total, haut tarif (HT) et bas tarif (BT) de la dernière ligne du jour de fin. |
| Bilan solaire | Production, maison, énergie autoconsommée et deux pourcentages. Vérifier le nombre de quarts communs. |
| Mesures du réseau | Dernier relevé du jour de fin, avec soutirage en W négatif, injection positive et moyennes triphasées. |

Les puissances du schéma de flux et celles du bloc réseau peuvent différer. Le schéma se cale sur SolarEdge, tandis que les dernières mesures du compteur peuvent être plus récentes.

## Fichiers réseau

[logger.py](../logger.py) écrit un CSV séparé par des virgules. À la première réception après un changement de jour, le processus en cours archive `energy.csv` sous `energy_AAAA-MM-JJ.csv` et crée un fichier avec en-tête. La rétention configurée est de 365 jours. Le dashboard accepte aussi le préfixe `energie`, avec priorité à `energy`.

| Colonnes | Origine et unité |
|---|---|
| `timestamp` | Heure locale du Pi à réception, sans décalage UTC |
| `power_w`, `power_injected_w` | Puissances soutirée et injectée en W, champs Pi et Po |
| `voltage_v`, `current_a` | Moyennes des phases disponibles, en V et A |
| `energy_soutiree_hp_kwh`, `energy_soutiree_hc_kwh` | Index B1 et B2, affichés HT et BT |
| `energy_injectee_hp_kwh`, `energy_injectee_hc_kwh` | Index E1 et E2, affichés HT et BT |
| `energy_soutiree_totale_kwh`, `energy_injectee_totale_kwh` | Somme des index disponibles pour chaque sens, en kWh |

Le dashboard calcule chaque différence positive ou nulle entre deux index successifs et l’affecte au quart contenant le second relevé. Le dernier index de la veille sert de référence si disponible. Un premier relevé sans référence ne produit aucun écart. Les baisses de compteur sont ignorées. Les lignes où un seul tarif est renseigné sont exclues du calcul des écarts.

**Limites.** Une interruption peut concentrer plusieurs quarts d’énergie sur le créneau de reprise. Un relevé à 16 h 15 est affecté au créneau commençant à 16 h 15. Le découpage du compteur reste donc approximatif. Si le collecteur MQTT était arrêté à minuit, vérifier les dates en tête et en fin de fichier courant, car la rotation repose sur la date mémorisée en cours d’exécution.

## Fichiers solaires

[logger_solar.py](../logger_solar.py) fusionne les relevés par horodatage et remplace les fichiers par écriture atomique. Il archive `solar.csv` sous `solar_AAAA-MM-JJ.csv`. Aucune purge automatique des archives solaires n’est prévue.

```csv
timestamp,energy_wh,average_power_w
2026-12-21T16:00:00+01:00,56.0,224.0
2026-12-21T16:15:00+01:00,40.0,160.0
```

Chaque horodatage indique le **début** du quart en heure suisse. Sur 15 minutes, 56 Wh correspondent à 0,056 kWh et à une puissance moyenne de 224 W. Un quart absent reste inconnu, même de nuit.

| Fichier dans data/ | Fonction |
|---|---|
| `solar_overview.json` | Heure de collecte, dernier quart du jour, puissance moyenne, cumuls du jour et du mois disponibles localement, nombre de points mensuels et index de vie interrogé une fois par jour |
| `.solar_v2_sync` | Fin UTC de la dernière tranche synchronisée. Le collecteur relit normalement les 12 dernières heures et rattrape les interruptions par tranches de 12 h maximum. |
| `.solar_calls.json` | Réservations locales d’appels, y compris les échanges OAuth et tentatives en échec |

Le résumé JSON permet à Monit de suivre les cycles réussis. Un résumé récent ne garantit pas la présence de chaque quart. Le total mensuel est partiel si des archives manquent.

Le script plafonne ses réservations à 1’950 sur 31 jours glissants et espace les appels par groupes de neuf. Le quota du fournisseur se vérifie dans la console. Plusieurs machines ou dossiers ne partagent pas le décompte local.

## Calculs du bilan solaire

Pour le SE10K de Cottens sans batterie, chaque quart exploitable comporte trois énergies en kWh. On note **P** la production, **S** le soutirage et **I** l’injection, toutes positives ou nulles.

| Grandeur | Formule |
|---|---|
| Énergie autoconsommée | P − I |
| Consommation maison | P − I + S |
| Taux d’autoconsommation | 100 × somme autoconsommée / somme produite sur les quarts communs |
| Autonomie | 100 × somme autoconsommée / consommation maison sur les quarts communs |

Exemple sur un quart avec 0,80 kWh produits, 0,30 kWh injectés et 0,10 kWh soutirés. La maison a consommé 0,60 kWh, dont 0,50 kWh solaires. L’autoconsommation atteint 62,5 % et l’autonomie 83,3 %.

Les ratios excluent les quarts incomplets et ceux où l’injection dépasse la production. Un dénominateur nul donne un tiret. La production affichée inclut tous les quarts solaires disponibles, même sans relevé réseau. Elle peut donc dépasser la base utilisée pour les ratios. En particulier, des lacunes nocturnes peuvent sous-estimer la consommation et surestimer l’autonomie.

Le dashboard utilise toujours 96 cases horaires locales. Au passage à l’heure d’hiver, deux quarts solaires portant la même heure locale occupent la même case, même si les décalages UTC diffèrent. Interpréter avec prudence les bilans des jours de changement d’heure.
