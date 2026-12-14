# House Mind

Intégration Home Assistant qui gère l'énergie de la maison (budget solaire, réseau, batterie) et le chauffage ou la climatisation par pièce, avec un arbitre commun qui partage la puissance disponible selon des priorités.

**Statut : en conception.** Aucun code n'est publié ; les grilles `ARCHITECTURE.md` et `SECURITY.md` sont en cours de validation.

## Provenance

House Mind reprend et fusionne, sans historique de fork, du code de deux projets sous licence MIT :

- [RoomMind](https://github.com/snazzybean/roommind) (SnazzyBean) pour le chauffage et la climatisation par pièce ;
- [Energy Priority](https://github.com/guillian77/ha-energy-priority) (guillian77) pour la répartition du surplus solaire entre appareils.

Les mentions de copyright des deux auteurs figurent dans [`LICENSE`](LICENSE).
