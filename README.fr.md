# House Mind

Intégration Home Assistant qui gère l'énergie de la maison (budget solaire, réseau, batterie) et le chauffage ou la climatisation par pièce, avec un arbitre commun qui partage la puissance disponible selon des priorités.

**Statut : 0.1.0.** Le lot 1 livre l'arbitre énergétique complet, le module appareils avec la parité Energy Priority 1.10.1 (voir [ADR-040](docs/adr/ADR-040-devices-parity.md) pour les écarts décidés), la couche Home Assistant (coordinateur planifié, stockage versionné, entités, commandes WebSocket admin, forçage manuel borné à 24 h) et la carte énergie construite à la release. Le module pièces (lot 2), le couplage (lot 3) et le panneau de configuration (lot 4) ne sont pas encore inclus ; il n'y a pas d'écran de configuration, les réglages passent par les commandes WebSocket admin jusqu'au lot 4. Voir [`CHANGELOG.fr.md`](CHANGELOG.fr.md) et [`ARCHITECTURE.md`](ARCHITECTURE.md) / [`SECURITY.md`](SECURITY.md) pour la conception et les règles de sécurité.

## Installation

House Mind nécessite Home Assistant 2026.5.0 ou plus. Il est distribué comme dépôt personnalisé HACS :

1. Dans HACS, ajouter `https://github.com/Antonin-Bruzard/housemind` comme dépôt personnalisé de type Intégration.
2. Installer **House Mind** puis redémarrer Home Assistant.
3. Ajouter l'intégration depuis Appareils et services. Elle crée une seule instance de configuration sans paramètre et, sans réglage configuré, n'accorde rien.

Les bundles frontend (`housemind-card.js`, `housemind-panel.js`) sont construits à la release et livrés dans l'archive de release ; ils ne sont jamais versionnés dans le dépôt.

## Aperçu

House Mind repose sur un arbitre unique et des modules consommateurs :

- chaque cycle, un module déclare une `Demand` par consommateur ;
- l'arbitre renvoie un `Grant` par consommateur ;
- le contrat module ↔ arbitre dans `custom_components/housemind/core/contract.py` est gelé depuis le lot 0.

Les sources d'énergie (solaire, consommation, réseau, batterie, SoC, entité heures creuses) et les appareils (nom, entité pilotée, puissance nominale, priorité, durées minimales de marche/arrêt, hystérésis, flexibilité, repli heures creuses, quota sur 24 h, grâce manuelle) se configurent avec les commandes WebSocket admin sous `housemind/` : `config/get`, `energy/set`, `devices/list`, `devices/add`, `devices/update`, `devices/remove` et `plan/get`. Toutes les commandes exigent un compte administrateur (S9). L'entité `housemind_energy_plan` et la carte `custom:housemind-energy-card` affichent la répartition en cours.

## Développement

Nécessite Python 3.14 ; les tests tournent sur Home Assistant 2026.5.0 (le minimum déclaré).

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest --cov=custom_components/housemind --cov-fail-under=95
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy
```

Le frontend est vérifié et testé séparément sous `frontend/` avec `npm ci --ignore-scripts`, `npx tsc --noEmit`, `npx eslint src/`, `npx prettier --check src/` et `npm test`.

## Provenance

House Mind reprend et fusionne, sans historique de fork, du code de deux projets sous licence MIT :

- [RoomMind](https://github.com/snazzybean/roommind) (SnazzyBean) pour le chauffage et la climatisation par pièce ;
- [Energy Priority](https://github.com/guillian77/ha-energy-priority) (guillian77) pour la répartition du surplus solaire entre appareils.

Les mentions de copyright des deux auteurs figurent dans [`LICENSE`](LICENSE). Le détail par dossier est dans [`PROVENANCE.md`](PROVENANCE.md).
