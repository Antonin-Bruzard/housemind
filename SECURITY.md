# Sécurité : House Mind

Grille de sécurité du dépôt `Antonin-Bruzard/housemind`. Chaque règle a un numéro stable (`S1`, `S2`…), cité dans les briefs, les PR et les revues. Ne renumérote pas. Elle fusionne et remplace les grilles de sécurité des forks RoomMind (RM) et Energy Priority (EP) ; l'architecture est dans `ARCHITECTURE.md` (règles `A…`).

Le dépôt est **public**. Un point de cette grille qui ne tient pas bloque la fusion.

## Secrets

- **S1** : aucun secret (clé, token, mot de passe, URL de webhook, certificat privé) dans le code, les tests, les fixtures, la config, les captures ou l'historique git. La CI lit ses secrets hors du dépôt. Origine : RM S1, EP S1.

## Entrées

- **S2** : toute entrée externe est validée **au point d'entrée**. Commandes WebSocket : schéma `voluptuous` avec types, listes bornées, nombres bornés (`vol.Range`, refus des valeurs non finies) et domaine d'entité imposé (`person.`, `sensor.`, `binary_sensor.`, `switch.`, `climate.`, `schedule.`, `input_*`…). Config flow et import de réglages : mêmes exigences. Une valeur invalide est refusée à la saisie (admin) ou remplacée par la valeur de repli (lecture d'état), sans faire échouer le cycle. Origine : RM S2, EP S2.
- **S3** : toute valeur lue sur une entité (état ou attribut) passe par `core/validation.py` avant usage : nombre **fini** (rejet de `NaN` et des infinis), bornes physiques plausibles propres à chaque grandeur (températures, puissances, pourcentage de batterie, priorité 1–100), **âge maximal** du relevé. Hors règle : repli sûr du consommateur concerné (S19, S20), jamais une valeur « au mieux ». Un horodatage de réveil a un fuseau, est analysable et tombe dans la fenêtre acceptée ; une liste de réveils est tronquée à une taille fixe. Demande et activité ne sont vraies que pour l'état `on`. Origine : RM S2, S18, EP S2.
- **S4** : le modèle thermique appris et le stockage ne reçoivent ni ne gardent jamais de valeur non finie, y compris au rechargement. Un fichier de stockage dont une valeur est invalide est chargé **élément par élément** : l'élément invalide est réinitialisé, les autres sont gardés, toutes les pièces restent régulées. Un test charge un stockage corrompu. Origine : RM S18.
- **S5** : toute durée de chauffe ou de refroidissement forcée, toute durée de forçage ou d'override, et tout délai configurable ont une **borne maximale**, vérifiée côté serveur sur tous les chemins d'entrée (commande, service, entité, config flow). Origine : RM S19.

## Injections

- **S6** : SQL : sans objet. Toute base ajoutée exige un ADR et des requêtes paramétrées. Origine : RM S3, EP S3.
- **S7** : shell : aucune donnée externe n'est interprétée par un shell, dans le code comme dans les scripts de CI. Aucune valeur venue de GitHub (titre, nom de branche, tag, corps de PR) ne passe par un shell. Origine : RM S4, EP S4.
- **S8** : XSS. Le panneau et les cartes affichent toute donnée issue d'un état, d'un attribut ou de la configuration HA (noms, unités, valeurs) par une API qui **échappe** (`textContent`, gabarits `lit`). Pas d'`innerHTML`, d'`outerHTML`, d'`insertAdjacentHTML` ni d'`unsafeHTML` alimenté par une telle donnée, y compris dans les info-bulles des graphiques. Un contrôle de CI le refuse ; un test injecte du balisage dans ces champs et vérifie qu'il reste du texte. Origine : RM S5, S17, EP S5.

## Authentification et autorisations

- **S9** : deux niveaux d'accès, appliqués **côté serveur** sur chaque commande WebSocket :
  - **Admin** (`require_admin`) : toute écriture de configuration ; création ou suppression d'un consommateur ; lecture des réglages, des personnes, de la présence, des horaires, du plan complet et des diagnostics ; réinitialisation de l'état appris. Le panneau lui-même est réservé aux admins ;
  - **Tout utilisateur HA**, sur les consommateurs déjà configurés seulement : poser ou annuler un forçage ou override (durée bornée, S5), changer le mode, activer ou désactiver une pièce, lire la vue réduite nécessaire à l'affichage et au pilotage.

  La commande ouverte aux non-admins a une **liste blanche de champs** : tout autre champ, ou un consommateur inconnu, fait refuser la requête entière. La vue servie à un non-admin ne contient ni présence, ni horaire, ni liste de personnes, ni cible de notification. Des tests vérifient, pour un non-admin, chaque refus et chaque action permise. Origine : RM S6, S21, ADR-016.
- **S10** : refus par défaut. House Mind ne crée **aucune vue HTTP ni webhook**, hors le fichier statique qui sert les bundles `.js` (lecture seule, aucun contenu dynamique). Il n'appelle de service que sur une entité **configurée** pour le consommateur concerné, avec un domaine attendu. Sans information fiable, pas de surplus accordé. Origine : RM S7, EP S6, S7.

## Dépendances

- **S11** : `manifest.json` garde `"requirements": []`. Toute dépendance Python ou npm ajoutée est justifiée dans un ADR, à version fixée, avec fichier de verrouillage ; `npm ci --ignore-scripts`. Les dépendances de test et de développement sont fixées aussi. Origine : RM S8, EP S8.

## Logs et erreurs

- **S12** : aucun secret, aucune présence, aucun nom de personne, aucun horaire de réveil ou d'occupation, aucun `entity_id` de personne dans les logs au niveau `info` ou plus, ni dans les erreurs renvoyées par les commandes. Les messages détaillés restent en `debug`. Origine : RM S9, EP S9, revue RM (journaux d'occupation).

## Données personnelles

- **S13** : réveils et présence restent dans Home Assistant : aucun envoi vers l'extérieur, aucune télémétrie. Seule la valeur retenue du réveil du jour est stockée. Origine : RM S10, EP S10.
- **S14** : pas d'historique d'occupation ni de présence conservé par House Mind. Toute mémoire de durée (compteur de marche sur 24 h, réveil retenu) est la plus courte qui suffit, et sa durée est écrite dans le code et la doc. Origine : revue RM (rétention).
- **S15** : **aucune donnée réelle du foyer** dans le dépôt, les commits, les PR, les issues, les captures et les médias : noms de personnes, noms de pièces propres au foyer, `entity_id`, puissances relevées, horaires, adresses, identifiants d'appareils, coordonnées. Tests, exemples et maquettes utilisent des valeurs factices (`person.alice`, `person.bob`, `climate.example_room`, `sensor.example_solar_power`). Tout fichier repris d'un projet source est audité avant son premier commit (A43). Origine : RM S11, EP S11.
- **S16** : le module « pièces » lit d'une source de réveil **uniquement l'horodatage** du prochain réveil. Aucune autre donnée de santé, de sommeil ou d'activité de l'entité source n'est lue, stockée, journalisée ni exportée. Origine : RM A9, S10.
- **S17** : un contrôle de confidentialité passe sur le diff indexé avant chaque commit et dans la CI ; ses motifs propres au foyer restent **hors du dépôt**. Origine : RM S12.
- **S18** : l'export de diagnostic de HA, et tout autre export (commande, fichier téléchargé, capture de panneau), ne contient aucune personne, présence, information de vacances ou d'invité, horaire de réveil, liste de sources de réveil ni cible de notification. Liste blanche de champs, pseudonymes pour les entités. Un test vérifie chaque export. Origine : RM S13, S20, ADR-018.

## Sûreté de fonctionnement

- **S19** : chauffage sûr. Une panne d'un module, d'une source ou d'un capteur (exception, valeur invalide, relevé périmé) place la pièce en **repli sûr** : pas de consigne de boost, retour au comportement du planning sans surplus. House Mind n'élargit jamais les bornes de température, et ne contourne ni la fenêtre ouverte ni les protections de l'appareil. L'état de la pièce indique la raison du repli, et la régulation normale reprend dès qu'une valeur valide revient. Les erreurs d'un module sont attrapées au bord de l'arbitre : une pièce en échec ne change pas les décisions des autres consommateurs. Origine : RM S14, S18, EP S12.
- **S20** : sûreté de l'énergie. `grid_max` garde son effet ; l'arrêt de sécurité garde son effet quand le budget est invalide et que l'option est active. La préemption ne coupe que des consommateurs gérés par House Mind, **jamais** sur la base d'une donnée invalide ou indisponible, jamais un `protected` ni un `forced` (A18), et ne produit pas de cycles plus courts que les durées minimales. Capteurs solaire ou consommation indisponibles : aucun surplus accordé. Origine : EP S13, S14.

## Chaîne de livraison

- **S21** : CI locale `homelab-ci`, **aucun GitHub Actions** ni workflow dans ce dépôt. Modèle de confiance : seuls les commits du propriétaire du dépôt (même dépôt, pas un fork) sont exécutés avec les privilèges de la CI ; les PR d'un autre auteur ou d'un fork ne sont jamais exécutées. Le code d'un job tourne dans un conteneur sans jeton, sans clés SSH, sans socket Docker, sans privilège. La publication est une étape séparée qui n'exécute aucun code du dépôt. La pipeline est décrite hors du dépôt testé (A48). Origine : RM S15, S22, pipelines locales.
- **S22** : releases non modifiables ; archive construite depuis le SHA exact dont tous les jobs sont verts, jointe avant publication ; aucune release depuis une PR ; outils et images de CI épinglés par version exacte ou condensat. Origine : RM S22, revue RM.
- **S23** : pas de fusion automatique, y compris pour les mises à jour de dépendances : toute PR est relue (nouveaux appels réseau, nouveaux services, `manifest.json`, scripts de build). Aucune release automatique. Origine : RM S16, S22.
- **S24** : aucun outil de développement ou de déploiement du dépôt ne désactive la vérification de clé d'hôte SSH, ne tourne en réseau hôte par défaut ni n'installe sans versions fixées. Origine : revue RM (outillage).

## Dépôt public et gestion des failles

- **S25** : aucun détail exploitable d'une faiblesse (emplacement précis, scénario, charge utile, nature exacte) dans le code, les commentaires, les noms de tests, les commits, les PR, les issues ou les captures. Les libellés restent neutres (« durcissement des entrées », « validation des capteurs »). Origine : RM S24.
- **S26** : les **faiblesses connues du fork RoomMind** doivent rester corrigées dans House Mind. Il s'agit des trois constats de gravité haute de la revue de sécurité du fork, plus les durcissements qui les accompagnaient :
  1. l'affichage de données externes non échappées (S8) ;
  2. les valeurs non finies dans le modèle appris et le stockage (S3, S4) ;
  3. l'absence de bornes et de fraîcheur sur les capteurs (S3, S19) ;
  4. les durées non bornées (S5), les exports de diagnostic trop riches (S18), les lectures ouvertes aux non-admins (S9), et la chaîne de CI et de release (S21 à S23).

  Le code du module « pièces » est repris du fork **durci**, jamais de la version amont d'origine. Les tests qui couvrent ces points sont repris avec lui (A43) et se nomment de façon neutre (S25). **Aucune fonction nouvelle n'est fusionnée dans le module pièces et aucune release n'est publiée tant que ces tests ne sont pas dans le dépôt et verts** : c'est la première étape du lot 2. Origine : RM S23.
- **S27** : le fichier `SECURITY.md` est complété au lot 0 par la politique de signalement : signalement **privé** par le mécanisme de vulnérabilités de GitHub (jamais une issue publique), accusé de réception sous 48 h, et versions prises en charge (la dernière mineure).
- **S28** : le plancher hors-gel (A51) ne dépend d'aucun interrupteur accessible à un non-admin : couper la régulation, passer en mode absent ou désactiver une pièce ne supprime pas la protection. Son seuil est réglable par un admin seulement (S9), borné (S2, S5), et une température invalide ou périmée (S3) fait chauffer au minimum, jamais couper. Origine : revue RM (constat bas, non repris par le fork), ADR-033.
