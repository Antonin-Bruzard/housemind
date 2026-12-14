# House Mind

Intégration Home Assistant qui gère l'énergie de la maison (budget solaire, réseau, batterie) et le chauffage ou la climatisation par pièce, avec un arbitre commun qui partage la puissance disponible selon des priorités.

**Statut : en développement.** L'intégration est un squelette ; aucune version n'est encore publiée. Voir [`CHANGELOG.md`](CHANGELOG.md) pour ce qui est en cours et [`ARCHITECTURE.md`](ARCHITECTURE.md) / [`SECURITY.md`](SECURITY.md) pour la conception et les règles de sécurité.

## Aperçu

House Mind repose sur un arbitre unique et des modules consommateurs :

- chaque cycle, un module déclare une `Demand` par consommateur ;
- l'arbitre renvoie un `Grant` par consommateur ;
- le contrat module ↔ arbitre dans `custom_components/housemind/core/contract.py` est gelé depuis le lot 0.

L'intégration a une seule instance de configuration, sans paramètre. Les réglages seront dans le panneau House Mind dans un lot ultérieur.

## Développement

Nécessite Python 3.14 ; les tests tournent sur Home Assistant 2026.5.0 (le minimum déclaré).

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest --cov=custom_components/housemind --cov-fail-under=95
.venv/bin/ruff check .
.venv/bin/mypy
```

## Provenance

House Mind reprend et fusionne, sans historique de fork, du code de deux projets sous licence MIT :

- [RoomMind](https://github.com/snazzybean/roommind) (SnazzyBean) pour le chauffage et la climatisation par pièce ;
- [Energy Priority](https://github.com/guillian77/ha-energy-priority) (guillian77) pour la répartition du surplus solaire entre appareils.

Les mentions de copyright des deux auteurs figurent dans [`LICENSE`](LICENSE). Le détail par dossier est dans [`PROVENANCE.md`](PROVENANCE.md).
