# ADR-040 — Parité du module appareils avec Energy Priority 1.10.1

- **Date** : 2026-12-15
- **Statut** : accepté
- **Règles liées** : A14 à A21, A45, A46, S15
- **Référence de parité** : Energy Priority 1.10.1, commit `8e722eb` du fork (lecture seule)

## Contexte

Le lot 1p rejoue des scénarios factices dans le cœur (`core/`) et la logique pure du
module appareils (`modules/devices/logic/`), puis compare décision par décision les
allumages et extinctions avec le planificateur Energy Priority 1.10.1. Le générateur
de sorties attendues vit **hors du dépôt** (`hm-lot1-parity/parity_generator.py`, dans le
worktree Homelab à côté de `housemind/`, sha256
`17e0f0ffd410412d35922b61578a9c4a34846bb5c5f4cae11ccf019eac83c561`) : il extrait
`scheduler.py` et `const.py` du fork au commit `8e722eb` dans un dossier temporaire par
`git show`, sans importer le fork ni modifier le dépôt source (A6, S15). Les scénarios et
leurs sorties attendues sont dans `tests/parity/scenarios/` et
`tests/parity/expected/`.

Le rejoueur refuse tout réglage de scénario non pris en charge (`settle_s`, `hc_boost`,
`hc_ignore_min_times`, `battery_charge_positive` ou `charge_deadband_w` non par défaut,
clé inconnue) pour qu'aucun scénario ne repose sur une option silencieusement ignorée.
Chaque scénario compare la sortie EP à la sortie House Mind. Une décision différente est
un écart décidé, gardé par le scénario avec la sortie House Mind attendue et la référence
au présent ADR. Aucun scénario n'est ignoré.

## Écarts décidés

1. **Ordre de préemption (A18)** — La préemption House Mind suit A18 : on coupe d'abord
   les consommateurs `preemptible` les moins prioritaires, puis on retire les coupures
   devenues superflues en essayant les plus prioritaires d'abord ; une coupure partielle
   n'a pas lieu. Energy Priority ne préempte pas dans le même cycle : il sert d'abord les
   appareils allumés par priorité, puis alloue le reste aux appareils éteints. Dans
   `preemption_priority_order`, l'étape 0 (identique) est imposée par A20 (aucune
   préemption au premier cycle) ; l'écart apparaît à l'étape 1.
   Scénario : `preemption_priority_order`.

2. **Égalité de priorité (A16 contre EP)** — À priorité égale, Energy Priority départage
   par la marche sur 24 h (le moins servi d'abord) et, en heures creuses, par le déficit
   de quota décroissant. House Mind applique A16 : un consommateur déjà accordé ou actif
   garde son budget, puis ordre stable par `module` et `key`. `Demand` ne transporte pas
   la marche ni le déficit, donc l'arbitre ne peut pas reproduire ce départage.
   Scénarios : `equal_priority_runtime_tie`, `equal_priority_hc_deficit_tie`.

3. **Arrêt de sécurité et forçage (`forced`)** — Budget invalide et
   `EnergyConfig.fail_safe` activé : House Mind coupe les `preemptible` et `protected`,
   mais tout accord `forced` reste servi, sauf s'il est refusé pour `grid_limit`. Cet ADR
   précise A19 pour tout accord `forced`, qu'il vienne d'un forçage manuel `on` ou du
   forçage heures creuses par déficit de quota : Energy Priority sort de `build_plan` à
   `scheduler.py:242` avant l'étape de forçage manuel et avant le forçage heures creuses,
   et coupe donc aussi ces appareils. L'activation de l'arrêt de sécurité reste réglable
   par `EnergyConfig.fail_safe` ; désactivée, les deux laissent l'état observé. Un arrêt
   de sécurité coupe une grâce manuelle en cours sauf forçage manuel `on` resté servi.
   Scénarios : `sensors_unavailable_fail_safe`, `fail_safe_preserves_manual_on`,
   `hc_forced_sensors_unavailable`, `fail_safe_cuts_manual_grace`,
   `fail_safe_disabled_holds`.

4. **Forçage manuel et grâce, stabilisation des commandes** — Le forçage manuel
   `on`/`off` l'emporte sur la grâce manuelle (sauf `grid_limit`, voir §8), et les durées
   minimales sont ignorées tant que l'appareil est forcé. Une commande n'est pas renvoyée
   ni inversée pendant la fenêtre de stabilisation de 30 s après son envoi. Ces décisions
   sont communes aux deux implémentations et sont gardées par les scénarios.
   Scénarios : `manual_force_over_grace`, `override_ignores_min_times`,
   `command_settle_30s`, `manual_action_detected_grace_on`,
   `manual_action_grace_blocks_on`.

5. **Compteur 24 h en seaux minute** — House Mind range la marche passée dans des seaux
   d'une minute (au plus 1 440, S14), avec une erreur d'arrondi bornée à 60 s sur la
   fenêtre glissante de 24 h et un calcul au prorata du plus ancien seau. Energy Priority
   garde des segments exacts. Le comportement est identique hors frontière de seau ; un
   écart résiduel d'au plus 60 s est accepté près d'une frontière de quota ou de fenêtre.

6. **Écarts de la PR #4 (cœur)** —
   - batterie absente, périmée ou invalide : contribution de décharge nulle ; Energy
     Priority avec `battery_use_cap` suppose tout le plafond de décharge disponible quand
     la mesure batterie manque (scénario `battery_missing_use_cap`) ;
   - signe batterie fixé dans le cœur : positif = charge, négatif = décharge ; le
     réglage `battery_charge_positive` de Energy Priority n'a pas d'équivalent, la couche
     HA inverse la mesure si nécessaire ;
   - une demande active périmée ou invalide n'est plus comptée comme consommateur géré :
     sa puissance reste dans la charge de base mesurée ;
   - aucune vérification `grid_max` sur les consommateurs `protected` ; seuls les accords
     `forced` sont contrôlés par `grid_max` (A19).

7. **Redémarrage (A20)** — Au premier cycle après redémarrage, House Mind ne coupe pas un
   consommateur actif (il est considéré allumé depuis `now − min_on_s`) et n'accorde
   qu'un nouvel allumage `preemptible` par cycle, afin d'éviter une rafale. Energy
   Priority coupe un actif qui ne tient plus dans le budget et allume plusieurs appareils
   éteints dans le même cycle. Les mêmes règles s'appliquent quand le redémarrage survient
   à une étape ultérieure du scénario. Scénarios : `restart_no_cut_active`,
   `restart_no_burst`, `restart_on_second_step`.

8. **`grid_max` et forçage manuel** — Décidé (I1) : `grid_max` l'emporte sur le forçage
   manuel `on`. Le cœur refuse un accord `forced` qui dépasse `grid_max` (`grid_limit`) ;
   la logique appareils reprend ce refus dans `decide_action` : un appareil allumé est
   coupé et un appareil éteint n'est pas allumé, même forcé manuellement. Energy Priority
   applique le forçage manuel après le contrôle réseau et allume donc l'appareil ; l'écart
   est gardé par `manual_override_grid_max` (EP True, HM False).

## Tableau des scénarios

| Scénario | Résultat | Écart / référence |
|---|---|---|
| `battery_discharge_and_charging` | identique | — |
| `battery_missing_use_cap` | écart | ADR-040 §6 |
| `battery_soc_floor` | identique | — |
| `command_settle_30s` | identique | ADR-040 §4 |
| `equal_priority_hc_deficit_tie` | écart | ADR-040 §2 (A16) |
| `equal_priority_runtime_tie` | écart | ADR-040 §2 (A16) |
| `fail_safe_cuts_manual_grace` | identique | ADR-040 §3 |
| `fail_safe_disabled_holds` | identique | — |
| `fail_safe_preserves_manual_on` | écart | ADR-040 §3 (A19) |
| `hc_boost_grid_max` | identique | — |
| `hc_deficit_forces` | identique | — |
| `hc_forced_sensors_unavailable` | écart | ADR-040 §3 (A19) |
| `hc_quota_reached` | identique | — |
| `hysteresis_keeps_on` | identique | — |
| `manual_action_detected_grace_on` | identique | — |
| `manual_action_grace_blocks_on` | identique | — |
| `manual_force_over_grace` | identique | ADR-040 §4 |
| `manual_override_grid_max` | écart | ADR-040 §8 (A19) |
| `manual_override_on_off` | identique | — |
| `margin_reduces_budget` | identique | — |
| `measured_grid_mode` | identique | — |
| `min_off_blocks_restart` | identique | — |
| `min_on_protection` | identique | — |
| `override_ignores_min_times` | identique | ADR-040 §4 |
| `preemption_priority_order` | écart | ADR-040 §1 (A18, A20) |
| `restart_no_burst` | écart | ADR-040 §7 (A20) |
| `restart_no_cut_active` | écart | ADR-040 §7 (A20) |
| `restart_on_second_step` | écart | ADR-040 §7 (A20) |
| `sensors_unavailable_fail_safe` | identique | — |
| `surplus_drop_cuts_low_priority` | identique | — |
| `surplus_rising_priority` | identique | — |
