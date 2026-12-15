# Journal des modifications

Tous les changements notables de House Mind sont documentés dans ce fichier. Le projet suit la gestion sémantique des versions depuis `0.1.0`.

## Non publié

## 0.1.0 — 2026-12-15

### Ajouté

- Intégration Home Assistant pour le domaine `housemind` : `manifest.json`, `hacs.json`, flux de configuration à instance unique sans paramètre, chargement avec retour arrière des modules en cas d'échec, déchargement et coordinateur planifié exécutant l'arbitre toutes les 10 secondes.
- Contrat module/arbitre gelé dans `core/contract.py` : `Demand`, `Grant`, trois niveaux de flexibilité, codes de raison stables et protocole `ConsumerModule`.
- Validation des entrées et des valeurs dans `core/validation.py` : nombres finis, bornes, horodatages et fraîcheur.
- Budget énergétique dans `core/budget.py` : modes estimé et compteur réseau, charge de base excluant les consommateurs gérés actifs, plancher/plafond de décharge batterie et zone morte de charge, option `battery_use_cap`, validation de la fraîcheur par relevé et signalement d'un budget invalide (A14, A19, S3, S20).
- Arbitre complet dans `core/allocator.py` : les six invariants A15, l'ordre par priorité et le départage (A16), l'hystérésis et les durées minimales de marche/arrêt (A17), la préemption avec coupure des moins prioritaires et retrait des coupures superflues (A18), le `grid_max`, l'arrêt de sécurité et les demandes invalides (A19), et la gestion prudente du redémarrage (A20).
- Logique pure du module appareils dans `modules/devices/logic/` : `DeviceConfig` et `DeviceState` validés, `Action`, et `build_demand`, `decide_action`, `deficit_s`, `detect_manual_action`, `update_runtime` avec compteur de marche glissant sur 24 h, quota minimal sur 24 h, repli heures creuses (`hc_fallback`), forçage manuel, grâce manuelle et détection d'action manuelle (sémantique d'Energy Priority 1.10.1).
- Suite de parité Energy Priority 1.10.1 dans `tests/parity/` : scénarios de référence rejoués sur le cœur et la logique appareils, avec sorties attendues et écarts décidés documentés dans `docs/adr/ADR-040-devices-parity.md` (A46).
- Couche Home Assistant : stockage versionné (`housemind`, `housemind_state`) avec migrations, écritures différées et vidage à l'arrêt (A32, S4) ; lecture de l'instantané énergétique et configuration (A14) ; adaptateurs et registre du module appareils ; pilotage par appareil avec forçage manuel borné à 24 heures.
- Entités au `unique_id` stable généré par `ha/ids.py` (A33) : `housemind_energy_available_power`, `_base_load`, `_grid_import`, `_plan` (attributs de consommateurs sûrs, A35), et par appareil `housemind_devices_<key>_{granted_power,runtime_today,decision,force}` ; traductions anglaise et française, dont chaque code de raison.
- Commandes WebSocket admin sous `housemind/` : `config/get`, `energy/set`, `devices/list`, `devices/add`, `devices/update`, `devices/remove`, `plan/get` (admin uniquement selon S9), avec validation des entrées et refus des non-admins (S2, S3, S5, S10).
- Outillage frontend sous `frontend/` (TypeScript strict, Lit, Vite, ESLint, Prettier, Vitest + happy-dom) et carte Lovelace `custom:housemind-energy-card` avec locales anglaise/française, mise en page étroite, bandeau de préemption, état capteurs indisponibles et entrée minimale du panneau pour le lot 4 (A35, A37, A38, A40, S8). Les bundles sont construits à la release et jamais versionnés.
- Tests du contrat, de la validation, du budget, de chaque règle de l'arbitre A14–A20, du module factice, des scénarios de parité, de la couche Home Assistant (stockage, coordinateur, instantané énergétique, adaptateur appareils, entités, identifiants, traductions, commandes WebSocket), des règles d'architecture et du flux de configuration.
- Configuration de l'outillage de développement (`pyproject.toml`, `requirements-dev.txt` épinglé), `README.md`, `README.fr.md`, `CHANGELOG.fr.md`, `PROVENANCE.md`, `ARCHITECTURE.md` et `SECURITY.md`.

### Corrigé

- Garde de redémarrage A20 : la protection du premier cycle et la limite d'un seul allumage préemptible ne sont désormais consommées que par le premier cycle à budget valide, afin qu'un cycle de démarrage invalide ne provoque pas de rafale d'allumages (A20).
- Les sources énergétiques non configurées (comme `grid` en mode estimé) ne figurent plus dans `unavailable_sources` et ne s'affichent plus comme indisponibles sur la carte.

### Écarts connus par rapport à Energy Priority 1.10.1

House Mind conserve le comportement d'Energy Priority 1.10.1 lorsqu'il est compatible avec les règles gelées ; chaque différence décidée est justifiée et gardée par des scénarios de parité dans [`docs/adr/ADR-040-devices-parity.md`](docs/adr/ADR-040-devices-parity.md) (A46) :

- La préemption suit A18 : les consommateurs éligibles les moins prioritaires sont coupés d'abord, les coupures superflues sont retirées en essayant les plus prioritaires d'abord, rien n'est coupé si la puissance libérée est insuffisante, et les accords préemptés portent `preempted_by = "<module>:<key>"`.
- À priorité égale, le départage suit A16 (ordre stable par `module` et `key`, les consommateurs déjà accordés ou actifs gardent leur budget), et non la marche sur 24 h ni le déficit de quota en heures creuses d'Energy Priority.
- Sur un budget invalide avec arrêt de sécurité activé, les consommateurs `preemptible` et `protected` sont coupés tandis que les accords `forced` restent servis sauf refus `grid_max` (A19, y compris le forçage manuel `on` et le forçage heures creuses par déficit de quota).
- `grid_max` l'emporte sur le forçage manuel `on` : un accord `forced` au-dessus de la limite est refusé avec `grid_limit` et l'appareil n'est pas allumé.
- Une demande `active` périmée ou invalide n'est plus comptée comme un consommateur géré : sa puissance reste dans la charge de base mesurée.
- Un consommateur `protected` est servi sans contrôle `grid_max` ; seuls les accords `forced` sont contrôlés par `grid_max`.
- Une mesure batterie absente, périmée ou invalide contribue pour zéro à la décharge en mode compteur réseau ; le signe batterie est fixé (positif = charge, négatif = décharge) et la couche Home Assistant inverse le capteur si nécessaire.
- Le compteur de marche sur 24 h est stocké en seaux d'une minute (au plus 1 440, S14), avec une erreur d'arrondi bornée à 60 secondes près d'une frontière de quota ou de fenêtre.
- Au premier cycle après un redémarrage, un consommateur actif n'est jamais coupé (considéré allumé depuis `now − min_on_s`) et au plus un consommateur préemptible est allumé (A20) ; une commande n'est ni renvoyée ni inversée pendant la fenêtre de stabilisation de 30 secondes.
