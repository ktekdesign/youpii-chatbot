# Durcissement de sécurité — Youpi

## Corrections incluses

- **SSH fail-closed** : suppression de la confiance automatique au premier contact. Une clé d'hôte inconnue est refusée. Si `YOUPII_SSH_KNOWN_HOSTS` est configuré, le fichier doit exister et être chargé ; son absence provoque une erreur explicite.
- **DNS typé** : `ensure_a_record` recherche désormais uniquement les enregistrements de type `A`. Un CNAME ou TXT portant le même nom ne doit pas être réutilisé ni remplacé comme s'il s'agissait d'un A.
- **Configuration de déploiement** : le fichier `known_hosts` est monté en lecture seule dans le conteneur et sa préparation est documentée.

Le fichier `known_hosts` doit être provisionné par l'administrateur et son empreinte vérifiée hors bande. `ssh-keyscan` récupère une clé publique, mais ne prouve pas à lui seul son authenticité.

## Risques identifiés qui restent ouverts

### P0 — La garde SSH accepte un programme arbitraire sous l'utilisateur du site

Dans `youpii/garde_ssh.py`, `command_allowed` accepte tout segment de la forme `sudo -u webN -- ...`. Cela permet notamment de faire exécuter un interpréteur de commandes sous l'identité du site. Les droits Linux de cet utilisateur limitent l'impact, mais ils ne constituent pas une validation suffisante de l'opération demandée.

**Remédiation requise :**
- remplacer cette exception générique par un catalogue d'opérations et d'arguments strictement validés ;
- retirer les appels `sh -c` génériques et les remplacer par des commandes dédiées ou des transferts contrôlés ;
- lier chaque utilisateur `webN` à un site vérifié dans un registre côté serveur ;
- ajouter des tests négatifs pour `sh -c`, `bash -c`, les interpréteurs, les chemins, les opérateurs shell et les traversées de répertoires ;
- conserver les sous-commandes WP-CLI nécessaires via une liste explicite, pas via un préfixe générique.

Cette correction nécessite de cataloguer les commandes réellement utilisées par le provisionneur et de les migrer ensemble ; elle n'est pas incluse dans ce patch pour éviter une rupture non testée du déploiement existant.

### P1 — Isolation du navigateur de référence

Playwright s'exécute dans le processus/conteneur Youpi et Chromium est lancé avec `--no-sandbox`. Le filtrage SSRF existant est utile mais ne remplace pas une frontière de processus.

**Remédiation requise :** exécuter le navigateur dans un conteneur éphémère sans secrets, sans volumes de données, avec sandbox Chromium, egress contrôlé, limites de ressources et durée maximale.

### P1 — Isolation réseau Docker

`network_mode: host` est actuellement utilisé pour joindre ISPConfig et SSH sur loopback. Le retirer sans adapter les services hôtes casserait l'accès actuel ; ce changement ne doit donc pas être fait isolément.

**Remédiation requise :** concevoir une passerelle locale dédiée et authentifiée, ou un réseau privé avec ports hôtes explicitement liés à une interface/passerelle contrôlée. Redis doit rester non exposé. Ne jamais monter le socket Docker dans l'agent.

### P1 — Secrets et isolation multi-tenant

- Séparer les secrets par composant et ne donner à l'API/worker IA aucun secret d'administration serveur ou de paiement.
- Vérifier systématiquement la propriété tenant/site pour chaque session, job, fichier et opération.
- Persister durablement les jobs et étapes de provisionnement, avec idempotence, reprise et audit.
- Vérifier les webhooks de paiement contre le rejeu et les traitements concurrents.

## Critères d'acceptation avant production

- [ ] Une clé SSH inconnue ou modifiée est refusée.
- [ ] Une configuration SSH avec fichier `known_hosts` absent échoue explicitement.
- [ ] La recherche A ne modifie jamais un CNAME/TXT de même nom.
- [ ] Une commande SSH non cataloguée ne peut pas être exécutée, même sous `webN`.
- [ ] Une page de référence compromise ne peut accéder ni aux secrets ni aux volumes de Youpi.
- [ ] Un tenant ne peut lire, modifier ou supprimer aucune ressource d'un autre tenant.
- [ ] Un redémarrage au milieu du provisionnement permet une reprise sans double création ni double facturation.

## Décision de déploiement

Cette livraison n'est ni une certification de sécurité ni une remédiation complète. Le risque P0 de la garde SSH reste ouvert. Ne considérez pas le provisionnement comme durci tant que le catalogue de commandes n'est pas implémenté et testé.
