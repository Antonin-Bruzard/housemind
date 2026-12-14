# Architecture : House Mind

Grille d'architecture du dépôt `Antonin-Bruzard/housemind` (intégration Home Assistant, domaine `housemind`). Chaque règle a un numéro stable (`A1`, `A2`…), cité dans les briefs, les PR et les revues. Ne renumérote pas : une règle retirée garde son numéro, marquée « retirée ». La grille de sécurité est dans `SECURITY.md` (règles `S…`).

Dans ce fichier, **RM** désigne le fork RoomMind (chauffage et climatisation par pièce) et **EP** le fork Energy Priority (surplus solaire par appareil). « Origine : RM A12 » veut dire : règle reprise de la grille RM, règle A12. Ces deux dépôts sont gelés (H7) ; leurs grilles ne sont plus la référence.

## Objet et périmètre

House Mind gère la maison avec un **cœur « énergie »** (l'arbitre) qui connaît le budget de puissance et l'accorde, et des **modules** qui demandent de la puissance avec une priorité (H6). Deux modules en v1 :

- **appareils** : ex-EP (appareils pilotés par le surplus, batterie, heures creuses, quotas) ;
- **pièces** : ex-RM (modèle thermique appris, MPC, planning, réveil, invité, absence, groupe compresseur).

Périmètre v1 (H4) : parité RM + parité EP + partage du surplus entre pièces et appareils. Rien d'autre.

Hors v1, à rouvrir un par un par ADR : volets, anti-moisissure, qualité d'air, humidité, prix dynamique, page d'analyse, historique d'occupation, sources de chaleur multiples, séchage clim, notifications.

## Couches

| Couche | Dossier | Responsabilité |
|---|---|---|
| Contrat et logique du cœur (pure) | `custom_components/housemind/core/` | Types du contrat (`Demand`, `Grant`), budget, allocation, préemption, validation des valeurs. Aucun import `homeassistant`. |
| Logique des modules (pure) | `custom_components/housemind/modules/<module>/logic/` | Règles métier du module (quotas, MPC, réveil, priorité d'une pièce…). Aucun import `homeassistant`. |
| Adaptateurs des modules | `custom_components/housemind/modules/<module>/adapters/` | Lire les états HA, appeler la logique, appliquer les décisions (services), fournir les entités du module. |
| Composition et plomberie HA | `custom_components/housemind/ha/` | Coordinateur, stockage, commandes WebSocket, enregistrement du panneau et de la carte, génération des `unique_id`. Seul endroit qui nomme les modules (A12). |
| Plateformes HA | `custom_components/housemind/{sensor,binary_sensor,switch,select,number,climate}.py` | Minces : lisent le plan publié par le coordinateur. Exigence de HA : à la racine du composant. |
| Config flow et textes | `custom_components/housemind/{config_flow.py,strings.json,translations/}` | Création de l'entrée, textes `en` et `fr`. |
| Panneau | `frontend/src/panel/` | Panneau House Mind, onglets (A36). |
| Carte Lovelace | `frontend/src/card/` | Cartes pour les dashboards (A37). |
| Partagé frontend | `frontend/src/shared/`, `frontend/src/locales/` | Composants, styles, traductions `en` et `fr`. |
| Tests | `tests/{core,modules/<module>,ha,architecture}/`, `frontend/**/*.test.ts` | Un dossier par couche. |

- **A1** : tout code vit dans les dossiers ci-dessus. Un nouveau dossier de premier niveau exige un ADR.

## Sens des dépendances

```
ha/  →  modules/<m>/adapters  →  modules/<m>/logic  →  core/contract, core/validation
ha/  →  core/allocator (arbitre)
```

- **A2** : `core/` et `modules/*/logic/` n'importent ni `homeassistant`, ni un adaptateur, ni `ha/`. Ils n'ont aucun accès au réseau, au disque ni à l'horloge : l'heure arrive en paramètre (`now`), les tests la figent.
- **A3** : `modules/<a>` n'importe jamais `modules/<b>`, et ne lit jamais ses entités ni son stockage. Un module n'importe du cœur que `core.contract` et `core.validation`, jamais `core.allocator`. Les modules ne se parlent qu'à travers l'arbitre.
- **A4** : `core/` ne cite aucun nom de module, de pièce ni d'appareil. Il ne connaît que des `Demand` et des `Grant`.
- **A5** : un test d'architecture (`tests/architecture/`) analyse les imports du dépôt et vérifie A2 à A4. Il échoue si une règle est enfreinte. Il lit aussi les identifiants des entités pour A33.
- **A6** : aucun import Python ni appel de service d'`energy_priority` ou de `roommind`, aucune lecture de leur stockage ni de leurs entités. House Mind est autonome et installable sans eux (H3, H7).

## Contrat module ↔ arbitre (H6)

Le contrat est un petit module de types dans `core/contract.py`. Il est **gelé dès le lot 0** : le changer exige un ADR et la mise à jour de tous les modules dans la même PR.

- **A7** : chaque cycle, un module **déclare** une `Demand` par consommateur qu'il gère (un appareil, une pièce). Champs :

| Champ | Type | Sens |
|---|---|---|
| `key` | texte | Identifiant stable du consommateur (A33). Unique dans le module. |
| `module` | texte | Identifiant du module (`devices`, `rooms`). |
| `priority` | entier 1–100 | **1 = le plus critique**. Borné par le cœur (S2, S3). |
| `power_w` | nombre fini ≥ 0 | Puissance à réserver : mesurée si fiable, sinon nominale. |
| `wants_power` | booléen | Le consommateur peut utiliser du surplus maintenant. Faux : il ne réserve rien. |
| `active` | booléen | Il consomme réellement. Sa puissance est alors déjà dans la charge mesurée (A15). |
| `flexibility` | `preemptible`, `protected` ou `forced` | Voir A9. |
| `min_on_s`, `min_off_s` | entiers ≥ 0 | Durées minimales de marche et d'arrêt de l'accord. |
| `hysteresis_w` | nombre ≥ 0 | Creux de budget toléré pour **garder** un accord déjà donné. |
| `declared_at` | horodatage | Pour la fraîcheur (A11). |

- **A8** : pour chaque `Demand`, l'arbitre renvoie un `Grant` : `key`, `granted` (booléen), `reason` (code, A10), `reserved_w`, et `preempted_by` (`"<module>:<key>"` du consommateur qui a causé la coupure, construit par `preempted_by_ref`, sinon vide). Un seul `Grant` par clé : si une clé apparaît plusieurs fois dans les demandes d'un module, elle est refusée une fois avec `invalid_demand`. Une demande sans clé exploitable ne reçoit aucun `Grant`. Un module ne reçoit que les `Grant` de ses propres consommateurs.
- **A9** : trois niveaux de flexibilité, et seulement ceux-là en v1 (un quatrième, par exemple une puissance modulable, exige un ADR) :
  - `preemptible` : peut être coupé par un consommateur plus prioritaire, une fois sa durée minimale de marche écoulée ;
  - `protected` : compté dans le budget, jamais coupé par préemption (grâce manuelle, durée minimale en cours) ;
  - `forced` : consomme quoi qu'il arrive, hors budget solaire (forçage manuel, heures creuses, pièce en créneau confort ou en préchauffage appris). Compté dans le budget, jamais préempté. La limite réseau et l'arrêt de sécurité l'emportent (A19).
- **A10** : la raison d'un accord ou d'un refus est un **code** stable (`ok`, `no_demand`, `insufficient_power`, `min_on`, `min_off`, `preempted`, `sensors_unavailable`, `grid_limit`, `stale_demand`, `invalid_demand`…), jamais une phrase. L'interface les traduit en `en` et `fr` (A38). La liste des codes est dans `core/contract.py` ; en ajouter un exige sa traduction.
- **A11** : le cœur tourne à son rythme (10 s par défaut) ; un module peut recalculer sa demande plus lentement (par exemple le MPC d'une pièce). Chaque module expose `interval_s` dans le protocole `ConsumerModule`. L'arbitre lit la dernière `Demand` déclarée. Une demande plus vieille que `3 × interval_s` du module est ignorée (code `stale_demand`) : refus par défaut. Un module en erreur déclare toutes ses demandes sans demande (`wants_power` faux) plutôt que de faire échouer le cycle des autres.
- **A12** : **ajouter un module ne modifie pas `core/`**. Une classe de module implémente le protocole `ConsumerModule` (`core/contract.py`) :
  - `module_id` et `interval_s` ;
  - `async_setup(host)` et `async_unload()` ;
  - `declare(now) → liste de Demand` ;
  - `apply(grants, now)` : applique les accords (appels de service, entités) ;
  - ses propres commandes WebSocket, son schéma de config (A13) et ses entités.

  Le module est ajouté en **une ligne** dans la liste `MODULES` de `ha/modules.py`, seul fichier qui nomme les modules. Un test de contrat enregistre un faux module (hors de `modules/`) et vérifie qu'il reçoit ses accords sans toucher au cœur.
- **A13** : un module possède sa propre section de configuration dans le stockage (A32), son schéma de validation et ses migrations. Le cœur ne lit jamais cette section ; il ne reçoit que des `Demand`.

## Règles de partage du surplus (cœur)

Les règles suivantes reprennent EP (A10, A11, A12, A21 et le planificateur d'origine) et RM (A12, A13) sous une forme unique. Chacune a au moins un test (A45).

- **A14** : budget disponible. Origine : EP.
  - Mode estimé : `solaire + décharge batterie − charge de base − marge`. Mode compteur réseau mesuré : `−import réseau + puissance des consommateurs actifs + appoint batterie − marge`.
  - La **charge de base** est la consommation totale moins la puissance des consommateurs que House Mind gère et qui sont actifs (appareils et pièces confondus). Sans cela, allumer un consommateur ferait baisser son propre budget et provoquerait une boucle.
  - Batterie : aucune décharge comptée sous le plancher de charge (`soc_min`), si la décharge est interdite, ou si la batterie est en charge au-dessus d'une petite zone morte. Un plafond de décharge est réglable.
  - Capteur solaire ou consommation indisponible, invalide ou périmé : budget invalide, **aucun surplus accordé** (A19).
- **A15** : invariants de budget, chacun couvert par un test :
  1. aucun watt n'est compté deux fois : un consommateur actif est dans la charge mesurée **ou** dans les réservations, jamais les deux ;
  2. un refus ne suppose pas que le consommateur s'arrête : un consommateur actif refusé reste une consommation réelle ;
  3. un consommateur accordé mais pas encore actif réserve quand même sa puissance ;
  4. un `forced` est réservé avant tout le reste ;
  5. un consommateur sans demande ne réserve rien ;
  6. la puissance réservée d'un consommateur non actif est au moins sa puissance nominale, même si un capteur de mesure affiche 0 W.
- **A16** : ordre de service : par priorité croissante (1 d'abord), tous modules confondus. À priorité égale : d'abord celui qui a déjà un accord ou qui est actif (il garde le budget qu'il occupait), puis ordre stable par `module` et `key`. Résultat identique pour des entrées identiques.
- **A17** : un accord respecte l'hystérésis (`hysteresis_w`) et les durées minimales de marche et d'arrêt, pour ne pas osciller. Un accord déjà donné est maintenu pendant `min_on_s` même si la demande retombe ; un redémarrage est refusé pendant `min_off_s`.
- **A18** : préemption. Origine : EP A21. Un consommateur qui demande et ne rentre pas dans le budget peut faire couper des consommateurs **moins prioritaires** si :
  - ils sont `preemptible`, accordés ou actifs, et ont fini leur durée minimale de marche ;
  - la coupure libère **assez** pour lui (sinon rien n'est coupé : une coupure partielle ne sert à rien et fait osciller) ;
  - on coupe le moins possible : d'abord les moins prioritaires, puis on **retire les coupures devenues superflues**, en essayant les plus prioritaires en premier.

  Un `protected` ou un `forced` n'est jamais préempté. Après une coupure, `min_off_s` et la stabilisation s'appliquent. Une demande ou une priorité qui oscille ne produit jamais de cycle plus court que les durées minimales (test).
- **A19** : sûretés du cœur. Origine : EP S13.
  - La limite réseau `grid_max` garde son effet : un accord `forced` qui la ferait dépasser est refusé (`grid_limit`).
  - Arrêt de sécurité : budget invalide et option activée, les appareils allumés sont coupés (comportement EP), sauf tout accord `forced` (forçage manuel ou heures creuses) qui reste servi sauf s'il est refusé pour `grid_limit` (ADR-040). Pour une pièce, budget invalide veut dire pas de surplus, donc retour au planning (A24), jamais une coupure du chauffage en créneau confort.
  - Une demande invalide (non finie, hors bornes) est refusée avec `invalid_demand` ; elle ne fait pas échouer le cycle.
- **A20** : redémarrage de Home Assistant. Au premier cycle, aucune coupure de préemption et aucune rafale d'allumages ; les durées d'accord sont reconstruites prudemment (détail dans la spec du lot 1). Un redémarrage ne perd pas ce que les modules ont appris (A32).

## Module « appareils » (ex-EP)

- **A21** : le module reprend, avec la même sémantique que EP 1.10.1 : appareils (entité pilotée, puissance nominale, priorité, durées minimales), quotas de marche sur 24 h, forçage heures creuses (lecture de l'entité de tarif), forçage manuel marche/arrêt, grâce manuelle après une action à la main, et la détection d'une action manuelle. Il traduit chaque appareil en `Demand` : forçage manuel, heures creuses en cours → `forced` ; grâce manuelle → `protected` ; le reste → `preemptible`. Le budget, la batterie, `grid_max` et la préemption sont dans le cœur (A14 à A19), pas dans le module. Origine : EP.

## Module « pièces » (ex-RM)

- **A22** : périmètre v1 du module : modèle thermique appris (filtre de Kalman) et MPC, planning et consignes, présence, absence et vacances, fenêtre ouverte, groupe compresseur, réveil, mode invité, couplage à l'énergie. Le reste de RM est hors v1 (voir « Objet et périmètre »), liste confirmée par l'utilisateur (ADR-032). Origine : RM.
- **A23** : le module **pilote directement** l'entité `climate` de chaque pièce (contrôle complet), chaud **et** froid dès le début, avec consignes chaud et froid séparées. Réveil, invité, absence et surplus s'appliquent aux deux. Origine : RM A20, A24, ADR-007, ADR-012.
- **A24** : couplage à l'énergie pour une pièce couplée. Origine : RM A13, ADR-009 ; reformulé avec le contrat interne :
  - le préchauffage ou pré-refroidissement **appris tourne toujours, même sans surplus**, pour que la pièce soit à la consigne au début du créneau confort. La pièce déclare alors `forced` ;
  - **pendant un créneau confort, le planning gagne**, avec ou sans surplus. Déclaration `forced` : la puissance est comptée dans le budget, les autres consommateurs voient un surplus réduit ;
  - hors créneau et hors préchauffage appris, sans accord (refus, demande périmée, budget invalide), la pièce reste en éco ;
  - avec accord, le démarrage peut avoir lieu plus tôt et stocker de la chaleur (ou du froid), **plafonné à la consigne confort** du prochain créneau. Déclaration `preemptible` ;
  - une pièce peut perdre son accord par préemption (retour en éco, sans toucher aux bornes de température).
- **A25** : le couplage est **un réglage par pièce, désactivé par défaut**. Une pièce non couplée se comporte exactement comme RM sans EP (aucune `Demand` déclarée). Origine : RM A8, ADR-017, adapté : EP est maintenant interne, mais l'opt-in protège la parité (A46).
- **A26** : priorité d'une pièce. Origine : RM A12, ADR-008. Elle dépend de l'écart de température que le modèle **prévoit** au début du prochain créneau confort (chaud : consigne − température prévue ; froid : température prévue − consigne ; jamais négatif). Plus l'écart est grand, plus la priorité monte (valeur plus petite), de façon continue et monotone, sans paliers ni rampe horaire. Réglages par pièce : priorité de base, priorité maximale (valeur ≤ base), écart qui donne la priorité maximale. Pendant un créneau : écart mesuré. Sans prévision fiable : écart actuel. Sans température valide : priorité de base. Fonction pure.
- **A27** : réveil. Origine : RM A9, A10, ADR-003, ADR-006, ADR-010. Par pièce : personnes concernées, sources de réveil par personne, fenêtre du matin (défaut 04:00–11:00) et durée minimale de confort après réveil (défaut 60 min). Seuls comptent les réveils dans la fenêtre des personnes **présentes** (présence inconnue = présente) ; le plus tôt gagne. Le créneau du matin démarre à ce réveil et finit au plus tard de : fin prévue, réveil + durée minimale. Sans réveil valide : planning inchangé. Le réveil retenu du jour est mémorisé et survit au redémarrage ; on ne lit de l'entité source que l'horodatage du réveil (S16).
- **A28** : retour en éco au départ. Origine : RM ADR-021. Si aucune personne présente n'a de réveil du jour, mais qu'une personne configurée **absente** a un réveil retenu aujourd'hui dans la fenêtre, le créneau du matin est retiré du planning du jour : la pièce repasse en éco. Une personne qui revient réactive la règle du réveil. La même décision sert au planning et à l'état on/off.
- **A29** : mode invité. Origine : RM A14, ADR-004, ADR-011. Interrupteur global, liste de pièces « chambre d'amis », un planning invité par pièce, date de fin facultative. Activé : ces pièces suivent le planning invité, sans réveil, et ignorent l'absence et les détecteurs « pièce vide ». Ordre : consigne manuelle > invité > vacances > présence. Désactivé : la configuration d'origine s'applique, rien n'a été réécrit.
- **A30** : groupe compresseur : durées minimales de marche et d'arrêt communes à des unités intérieures qui partagent une unité extérieure, avec la gestion de conflit de mode de RM. Origine : RM. Une panne du module ou d'une source retombe sur un comportement sûr (S19) : les bornes de température, la fenêtre ouverte et les protections de l'appareil ne sont jamais contournées.

## Stockage, config flow, entités

- **A31** : domaine `housemind`, **une seule instance**. Le config flow n'a qu'une étape de confirmation ; il crée l'entrée sans paramètre (le `unique_id` de l'entrée est le domaine). Tous les réglages se font dans le panneau (A36), réservé aux admins. Sans réglage, le cœur n'accorde rien (A19). Pas d'import (H3). Conséquence assumée : pas d'écran de réglage avant le lot 4 ; la QA des lots 1 à 3 passe par les commandes WebSocket, et la ressaisie H3 n'a lieu qu'au lot 5 (ADR-039).
- **A32** : trois stockages HA `Store`, avec version et migrations testées :
  - `housemind` : configuration (section `energy` du cœur, section `modules.<id>` par module, A13) ;
  - `housemind_state` : état appris et à garder (modèles thermiques, réveil retenu, compteurs de marche sur 24 h) ;
  - aucun autre fichier. Pas d'historique d'occupation.

  Une réinitialisation de l'état appris ne touche pas la configuration. Un fichier dont une valeur est invalide est chargé **élément par élément** : l'élément invalide est réinitialisé, les autres sont gardés (S4). Le stockage ne contient aucun secret.
- **A33** : identifiants stables.
  - `unique_id` d'une entité : `housemind_<module>_<key>_<suffixe>` ; pour le cœur : `housemind_energy_<suffixe>`. Préfixe obligatoire : `housemind_`.
  - `key` est un identifiant opaque généré à la création, **jamais dérivé d'un nom** et jamais modifié. Pour une pièce liée à une zone HA, c'est l'identifiant de la zone.
  - Les `entity_id` suggérés commencent par `housemind_`. Un seul module génère les `unique_id` : `ha/ids.py`.
  - Un test garde la **liste des suffixes** : en changer un exige un ADR et une migration du registre.
  - Le nettoyage des entités orphelines ne supprime que les `unique_id` `housemind_*` d'un consommateur supprimé.
- **A34** : pas de code d'import (H3). Les anciennes intégrations ne sont pas lues. Pendant la bascule, une pièce n'est pilotée que par une intégration à la fois : le guide de bascule demande de désactiver l'ancienne avant d'activer la pièce.
- **A35** : entités publiées par le cœur : budget disponible, charge de base, import réseau, plan. Par appareil : puissance accordée, durée de marche, décision, forçage. Par pièce : l'entité `climate` et, si la pièce est couplée, priorité, demande et accord. Le plan et les attributs ne contiennent que des codes (A10), des puissances et des noms de consommateurs, jamais une présence ni un horaire. Les entités qui exposent un horaire de personne (réveil retenu) sont en catégorie diagnostic et **désactivées par défaut** (ADR-036).

## Interface

- **A36** : un seul panneau `housemind` dans la barre latérale, réservé aux admins (ADR-035) ; les non-admins pilotent les pièces par les cartes et les entités `climate` (S9). Onglets v1 : **Énergie** (appareils, priorités, capteurs d'énergie, réglages du cœur, répartition en direct : budget et accords), **Pièces** (config et état), **Réglages** (mode invité, réglages globaux). Le design Figma précède tout développement d'écran (H5).
- **A37** : cartes Lovelace dans un bundle séparé : carte énergie (budget, sources, accords) et carte pièce. Elles lisent les entités et les commandes ouvertes aux non-admins (S9). Elles restent pour les dashboards.
- **A38** : interface traduite en `en` et `fr` : `strings.json` et `translations/{en,fr}.json` pour HA, `frontend/src/locales/{en,fr}` pour le panneau et les cartes. Un test vérifie que les deux langues ont les mêmes clés et que tout code de raison (A10) est traduit. Aucun texte visible en dur.
- **A39** : code, commentaires, identifiants, noms de fichiers et messages de commit en **anglais**. Seuls `ARCHITECTURE.md`, `SECURITY.md` et les textes `fr` sont en français.
- **A40** : frontend en TypeScript et Lit, dépendances à version fixée avec fichier de verrouillage, `npm ci --ignore-scripts`. Deux bundles (panneau, cartes) **construits à la release** et jamais versionnés dans git. La release vérifie leur présence dans l'archive.

## Provenance (H1)

- **A41** : House Mind est un dépôt neuf, sans historique de fork. `LICENSE` (MIT) garde les trois mentions de copyright : SnazzyBean 2026 (RoomMind), guillian77 2026 (Energy Priority), Antonin-Bruzard 2026. Le fichier `PROVENANCE.md` (créé au lot 0) liste, par dossier, ce qui vient de quel projet, avec la version amont de base (RM v2.1.0 ; EP v1.10.1) et la mention que les ajouts des forks sont repris aussi.

  | Partie | Origine |
  |---|---|
  | `modules/rooms/` (MPC, modèle thermique, planning, présence, fenêtre, groupe compresseur) | RM, base v2.1.0 |
  | `modules/rooms/` (réveil, invité, retour en éco, priorité d'une pièce, durcissements) | Ajouts du fork RM |
  | `modules/devices/`, budget, batterie, heures creuses, quotas | EP, base v1.10.1 |
  | `core/` (allocation de pièces, préemption) | Fonction « pièces » du fork EP, fusionnée dans le cœur |
  | `frontend/src/card/` | Cartes RM et EP |
  | `core/contract.py`, `ha/`, panneau, onglet Énergie | Nouveau |

- **A42** : aucun suivi automatique de l'amont, aucun remote vers les forks, aucune PR, issue ni commentaire vers `snazzybean` ou `guillian77` (H7). Une correction d'un projet source utile ici est reportée à la main, avec un test.
- **A43** : reprise de code. Le code est **adapté** : domaine, préfixes, noms, langue (A39), plus de crochets `fork-hook`. Les tests viennent avec lui, **avant** les changements de comportement. Chaque fichier repris est audité contre S15 (aucune donnée du foyer) avant son premier commit ; aucun média ni capture n'est copié, ils sont refaits avec des données factices. Un fichier repris sans changement de fond n'a pas besoin d'en-tête : `PROVENANCE.md` fait foi.

## Où va quoi

| Je veux ajouter | Il va dans |
|---|---|
| Un type ou un code du contrat | `core/contract.py` (ADR, A7 à A10) |
| Une règle de budget, d'allocation ou de préemption | `core/` |
| Une validation de valeur lue (nombre fini, bornes, âge) | `core/validation.py` |
| Une règle métier d'un module | `modules/<module>/logic/` |
| Une lecture d'état HA, un appel de service, une entité d'un module | `modules/<module>/adapters/` |
| Un nouveau module | `modules/<nouveau>/` + une ligne dans `ha/modules.py` (A12) |
| Un réglage | schéma du module + `ha/websocket.py` ou la commande du module + panneau + `strings` |
| Un `unique_id` | `ha/ids.py` (A33) |
| Un écran | `frontend/src/panel/` ; une carte : `frontend/src/card/` |
| Une traduction | `translations/`, `frontend/src/locales/` |
| Un test | `tests/<couche>/` |

- **A44** : tout nouveau code est placé selon ce tableau.

## Tests et livraison

- **A45** : chaque règle de comportement (A7 à A30) a au moins un test. Cas obligatoires :
  - **cœur** : les six invariants A15 ; ordre et égalité (A16) ; hystérésis et durées (A17) ; préemption (assez libéré ou rien, moins prioritaires d'abord, retrait des coupures superflues, jamais `protected` ni `forced`, pas d'oscillation) ; budget invalide ; `grid_max` ; arrêt de sécurité ; valeurs non finies ; demande périmée ; redémarrage ;
  - **contrat** : faux module (A12) ; module en erreur sans effet sur les autres ;
  - **appareils** : quota, heures creuses, forçage, grâce manuelle, action manuelle détectée ;
  - **pièces** : réveil absent, passé, hors fenêtre, après la fin du créneau, plusieurs personnes dont une absente, redémarrage après la sonnerie, changement d'heure ; retour en éco (A28) avec ses cas de bord ; invité avec vacances, pièce vide et date de fin ; couplage désactivé par défaut ; refus, `stale_demand`, accord ; préchauffage sans surplus ; planning gagnant en créneau ; stockage plafonné à la consigne confort ; chaud et froid ; priorité sans prévision ; groupe compresseur ;
  - **HA** : config flow ; migrations de stockage ; `unique_id` (A33) ; non-admin (S9) ;
  - **temps** : l'heure est figée ; matrice de fuseaux avec changement d'heure.
- **A46** : **parité (H4)**. Avant sa release, chaque module passe des scénarios de référence tirés du projet source, avec des données factices, comparés sortie contre sortie : appareils seuls = décisions EP 1.10.1 ; pièces non couplées = consignes RM sur les scénarios du simulateur. Un écart est une décision, notée dans la PR et dans un ADR, jamais un oubli.
- **A47** : une PR par changement. Titre au format commit conventionnel (`feat(core): …`). La PR cite les règles `A` et `S` concernées. Review par un agent d'une **autre famille** que l'auteur. QA sur un Home Assistant de test avec des critères d'acceptation écrits, jamais sur le Home Assistant du foyer avant le lot 5. Rien n'est fusionné sans CI verte.
- **A48** : CI locale `homelab-ci`, **aucun GitHub Actions**. La pipeline est décrite dans le dépôt privé de l'orchestrateur, jamais dans ce dépôt (une PR ne peut pas changer sa propre pipeline). Jobs attendus : tests Python avec couverture ≥ 95 %, `ruff`, `mypy` (strict sur `core/`), contrôles frontend (`tsc`, `eslint`, `prettier`, tests), `hassfest`, contrôle HACS local, test d'architecture (A5), parité de traductions (A38), contrôle de confidentialité (S15), contrôle d'affichage (S8). Le détail est rédigé au lot 0.
- **A49** : releases en semver depuis `0.1.0`, tag `v<version>`, version unique dans `manifest.json`. HACS en dépôt personnalisé puis, si l'utilisateur le décide, dépôt par défaut. `hacs.json` avec `zip_release`, archive `housemind.zip` construite par `homelab-ci release` depuis le SHA exact dont tous les jobs sont verts, jointe **avant** la publication ; releases non modifiables. Versions : une mineure par lot livré (0.1.0 au lot 1…), `1.0.0` quand la parité est validée sur le Home Assistant du foyer (lot 5, ADR-038). Un `CHANGELOG.md` tenu à chaque release. Version minimale de Home Assistant : celle de la plus exigeante des deux sources (2026.5.0), relevée par ADR seulement.
- **A50** : le code respecte les décisions ci-dessous ; un changement de décision passe par un nouvel ADR. Une règle de cette grille qui gêne se change par PR dédiée à la grille, jamais en passant.

## Compléments validés (2026-12-14)

Règles ajoutées après la validation de la première version des grilles. Les numéros suivent ceux déjà publiés.

- **A51** : plancher hors-gel. Le module pièces garde une **protection hors-gel indépendante** de l'interrupteur de régulation, du mode et du couplage : si la température d'une pièce valide descend sous un plancher réglable (borné, défaut prudent), la pièce est chauffée au minimum nécessaire, même régulation coupée par un non-admin (S28). Ce plancher passe avant le surplus et le planning, sans jamais contourner la fenêtre ouverte ni les protections de l'appareil. Absent du fork RM : nouveau code, test de parité écrit comme **écart décidé** (A46). Livré au lot 2 (ADR-033).
- **A52** : pas de consommateur « externe » en v1. Le cœur ne lit ni priorité ni demande sur des entités choisies par l'utilisateur : seuls les modules `devices` et `rooms` déclarent des `Demand`. Un chauffage ou une charge hors de ces modules entre dans le budget par la charge de base mesurée. Rouvrir exige un ADR et un nouveau type de module (ADR-034).
- **A53** : documentation publique (`README.md`, `CHANGELOG.md`, guide de bascule) en **anglais**, avec une version **française** tenue à jour dans le même changement (`*.fr.md`). Les grilles `ARCHITECTURE.md` et `SECURITY.md` restent en français (A39, ADR-037).

## Découpage en lots

Chaque lot est livrable et testable seul, avec sa release. Un lot ne casse pas les précédents.

| Lot | Contenu | Livrable testable seul | Dépend de | Version |
|---|---|---|---|---|
| **D** (parallèle) | Design Figma du panneau (onglets, répartition en direct) et des cartes. | Maquettes validées, tokens et composants documentés. Aucun code. | Grilles validées | – |
| **0** | Squelette du composant (`manifest`, `hacs.json`, config flow, instance unique, coquille vide). `core/contract.py` et `core/validation.py` gelés avec tests. Test d'architecture et faux module. `PROVENANCE.md`, `CHANGELOG.md`. Pipeline `homelab-ci` (dans le dépôt de l'orchestrateur) et contrôle de confidentialité. | L'intégration s'installe, charge et se décharge ; la CI est verte ; un faux module reçoit ses accords. | Grilles validées | – |
| **1** | Arbitre complet (budget, batterie, allocation, préemption, `grid_max`, arrêt de sécurité). Module appareils (parité EP). Stockage, commandes WebSocket admin, entités, carte énergie reprise de EP. Configuration par commandes WebSocket (pas encore d'écran). | Scénarios de parité EP verts ; QA sur HA de test en pilotant des appareils factices. | Lot 0 | 0.1.0 |
| **2** | Module pièces (parité RM) : durcissements S d'abord (affichage, valeurs non finies, bornes et fraîcheur, durées, accès), puis modèle thermique, MPC, planning, présence, fenêtre, groupe compresseur, réveil, invité, retour en éco. Écran « Pièces » repris de RM (sans refonte). Pièces **non couplées**. | Scénarios de parité RM verts ; QA sur HA de test avec climats factices. | Lot 0 (parallèle au lot 1) | 0.2.0 |
| **3** | Couplage : pièces couplées déclarent priorité et demande, reçoivent l'accord ; préemption entre pièces et appareils ; préchauffage appris, planning gagnant, plafond à la consigne confort. | Tests d'intégration du parcours complet (pièce et appareil se disputent le surplus) ; QA sur HA de test. | Lots 1 et 2 | 0.3.0 |
| **4** | Panneau complet : onglet Énergie (réglages et répartition en direct), cartes finales, i18n `en` et `fr`, selon le design du lot D. | Tests frontend, échappement (S8), QA visuelle sur HA de test. | Lots 3 et D | 0.4.0 |
| **5** | Bascule et `1.0.0` : guide de ressaisie sans donnée du foyer, QA sur le HA du foyer en lecture puis en pilotage, désactivation des anciennes intégrations, gel puis archivage des forks (H7). | Parité observée sur le HA du foyer ; ancienne config remplacée. | Lot 4 | 1.0.0 |

## Prérequis (utilisateur ou orchestrateur)

- **À faire (utilisateur)** : activer sur le dépôt public la protection de `main` (CI `ci/*` verte et review exigées), les releases non modifiables et le signalement privé de vulnérabilités (requis par `SECURITY.md` au lot 0).
- **À faire (orchestrateur)** : ajouter la pipeline `housemind` à `homelab-ci` avant la première PR de code (lot 0) ; fixer les motifs du contrôle de confidentialité **hors** de ce dépôt.
- **À faire (designer)** : design Figma avant le lot 4 (lot D).

## Décisions (ADR)

| ADR | Date | Décision | Origine / raison |
|---|---|---|---|
| ADR-001 | 2026-12-14 | Nouveau dépôt sans historique de fork ; code repris de RM et EP (MIT) ; les deux copyrights restent dans `LICENSE` (A41). | H1 |
| ADR-002 | 2026-12-14 | Dépôt public ; aucune donnée du foyer dans le dépôt, les commits, les PR (S15). | H2 |
| ADR-003 | 2026-12-14 | Bascule par ressaisie manuelle, sans code d'import ; le modèle thermique réapprend (A34). | H3 |
| ADR-004 | 2026-12-14 | Périmètre v1 = parité RM + parité EP + partage interne du surplus ; rien d'autre (A22). | H4 |
| ADR-005 | 2026-12-14 | Un seul panneau, onglet Énergie ; la carte Lovelace reste ; design Figma avant le développement (A36, A37). | H5 |
| ADR-006 | 2026-12-14 | Cœur arbitre + modules qui demandent de la puissance avec une priorité ; ajouter un module ne modifie pas le cœur (A7 à A13). | H6 |
| ADR-007 | 2026-12-14 | Forks gelés puis archivés après la bascule ; pas de PR amont (A42). | H7 |
| ADR-008 | 2026-12-14 | Dépôt `Antonin-Bruzard/housemind`, domaine `housemind`. | Orchestrateur |
| ADR-009 | 2026-12-14 | Code en anglais, interface `en` et `fr` (A38, A39). | Orchestrateur |
| ADR-010 | 2026-12-14 | Semver depuis 0.1.0, HACS, CI et releases locales `homelab-ci`, aucun GitHub Actions (A48, A49). | Orchestrateur |
| ADR-011 | 2026-12-14 | Contrat interne : `Demand` / `Grant`, trois niveaux de flexibilité, raisons en codes (A7 à A10). Remplace le couplage par entités (RM ADR-001, EP ADR-001). | Orchestrateur, H6 |
| ADR-012 | 2026-12-14 | Un consommateur actif est soit dans la charge mesurée, soit dans les réservations, jamais les deux ; budget commun aux appareils et aux pièces (A14, A15). | Fusion EP A11 et EP pièces |
| ADR-013 | 2026-12-14 | Pièce en créneau confort ou préchauffage appris = `forced` ; pièce qui stocke du surplus = `preemptible` (A24). | Orchestrateur, d'après RM ADR-009 |
| ADR-014 | 2026-12-14 | Couplage énergie par pièce, désactivé par défaut (A25). | Orchestrateur, d'après RM ADR-017 |
| ADR-015 | 2026-12-14 | Instance unique ; config flow sans paramètre ; tous les réglages dans le panneau, admins seulement (A31, A36). | Orchestrateur, d'après RM ADR-014 |
| ADR-016 | 2026-12-14 | Deux stockages (`housemind`, `housemind_state`) ; pas d'historique d'occupation (A32). | Orchestrateur |
| ADR-017 | 2026-12-14 | `unique_id` `housemind_<module>_<key>_<suffixe>`, `key` opaque, liste des suffixes testée (A33). | Orchestrateur, d'après RM A7 |
| ADR-018 | 2026-12-14 | Bundles frontend construits à la release, jamais versionnés (A40). | Orchestrateur |
| ADR-019 | 2026-12-14 | La pipeline de CI vit hors du dépôt testé (A48). | Orchestrateur, d'après les pipelines locales |
| ADR-020 | 2026-12-14 | Version minimale de Home Assistant : 2026.5.0 (A49). | Orchestrateur |
| ADR-021 | 2026-12-14 | Entités qui exposent un horaire de personne : diagnostic, désactivées par défaut (A35). | Orchestrateur, d'après RM ADR-006 |
| ADR-022 | 2026-12-14 | Priorité d'une pièce selon l'écart de température **prévu** au prochain créneau (A26). | Repris de RM ADR-002, ADR-008 |
| ADR-023 | 2026-12-14 | Début du créneau du matin = réveil le plus tôt des présents ; fenêtre et durée minimale par pièce (A27). | Repris de RM ADR-003, ADR-010 |
| ADR-024 | 2026-12-14 | Retour en éco quand la personne réveillée est partie (A28). | Repris de RM ADR-021 |
| ADR-025 | 2026-12-14 | Mode invité global, liste de pièces, invité prioritaire sur vacances (A29). | Repris de RM ADR-004, ADR-011 |
| ADR-026 | 2026-12-14 | Sans surplus : éco hors créneau ; le planning gagne en créneau ; l'accord permet de stocker, plafonné à la consigne confort (A24). | Repris de RM ADR-009 |
| ADR-027 | 2026-12-14 | Le module pièces pilote directement les climats, chaud et froid dès le début (A23). | Repris de RM ADR-007, ADR-012 |
| ADR-028 | 2026-12-14 | Deux niveaux d'accès : admin pour la configuration et les lectures sensibles, tout utilisateur pour piloter les pièces existantes (S9). | Repris de RM ADR-016 |
| ADR-029 | 2026-12-14 | Durcissements d'entrées et d'affichage de RM repris tels quels, avant toute fonction (S3 à S10, S18, S25, S26). | Repris de RM ADR-018, ADR-019 |
| ADR-030 | 2026-12-14 | Préemption : moins prioritaires d'abord, retrait des coupures superflues, rien si la coupure ne suffit pas, jamais `protected` ni `forced` (A18). | Repris de EP ADR-005 |
| ADR-031 | 2026-12-14 | Pièce = consommateur à priorité et demande, opt-in strict ; la priorité vient du module pièces, plus d'entités externes. Remplace EP ADR-002. | Repris de EP ADR-002, ADR-003, adapté |
| ADR-032 | 2026-12-14 | Hors v1, confirmé : volets, anti-moisissure, qualité d'air, humidité, prix dynamique, page d'analyse de RM ; un ADR par ajout ultérieur (A22). | Validation des grilles, question 1 |
| ADR-033 | 2026-12-14 | Plancher hors-gel indépendant de l'interrupteur de régulation, livré au lot 2 (A51, S28). | Validation des grilles, question 2 (revue RM, constat bas) |
| ADR-034 | 2026-12-14 | Pas de consommateur externe par entités en v1 ; seuls `devices` et `rooms` déclarent des demandes (A52). | Validation des grilles, question 3 |
| ADR-035 | 2026-12-14 | Panneau réservé aux admins ; les non-admins pilotent par les cartes et les entités (A36, S9). | Validation des grilles, question 4 |
| ADR-036 | 2026-12-14 | Entités de réveil par personne en diagnostic et désactivées par défaut, contrairement à RM (A35). | Validation des grilles, question 5 |
| ADR-037 | 2026-12-14 | Documentation publique en anglais avec version française ; grilles en français (A53). | Validation des grilles, question 6 |
| ADR-038 | 2026-12-14 | `1.0.0` = parité validée sur le Home Assistant du foyer, au lot 5 (A49). | Validation des grilles, question 7 |
| ADR-039 | 2026-12-14 | Réglages uniquement dans le panneau : pas d'écran de réglage avant le lot 4, QA des lots 1 à 3 par WebSocket, ressaisie H3 au lot 5 (A31). | Validation des grilles, question 8 |
| ADR-040 | 2026-12-15 | Parité appareils avec EP 1.10.1 : écarts décidés sur la préemption (A18), l'égalité de priorité (A16), l'arrêt de sécurité et le forçage manuel (A19), le compteur 24 h en seaux minute, les écarts de la PR #4 et le redémarrage (A20), gardés par `tests/parity/` (A46). | Lot 1p |

Décisions des sources **non reprises** : RM ADR-005, ADR-013, ADR-015 (suivi de l'amont, rythme de fusion, base du fork), RM ADR-001 et EP ADR-001 (couplage par entités, remplacé par ADR-011), EP ADR-004 et ADR-006 (grilles hors de `main`, validation sans essai réel : propres à une PR amont).
