# Secrets chiffrés de Youpi (installés sur srv1 le 18/12/2026)

```bash
install -m 700 deploy/secrets/youpi-secret /usr/local/sbin/youpi-secret
install -m 700 deploy/secrets/youpi-secrets-sante /usr/local/sbin/youpi-secrets-sante
install -m 644 deploy/secrets/youpi-secrets.service /etc/systemd/system/
systemd-creds setup            # crée /var/lib/systemd/credential.secret : à copier hors du serveur
systemctl daemon-reload && systemctl enable --now youpi-secrets
youpi-secret NOM               # pour chaque secret ; puis docker restart youpii
```

- Fichier chiffré : `/etc/youpii.secrets.cred` (clé de la machine, pas de TPM chez Contabo).
- Déchiffrés au démarrage, avant Docker, par `youpi-secret --ouvrir` dans `/run/youpii/secrets`
  (mémoire, uid 10001, 0400), monté sur `/run/secrets` dans le conteneur (`youpii/coffre.py`).
- La clé `/var/lib/systemd/credential.secret` n'est pas sauvegardée par `deploy/sauvegarde.sh` :
  en garder une copie hors du serveur, sinon les secrets sont à ressaisir après une restauration.

Monit (`/etc/monit/conf.d/10-youpi-surveillance`) :

```
check program youpi-secrets with path "/usr/local/sbin/youpi-secrets-sante" every 5 cycles
    if status != 0 then exec /usr/local/sbin/youpi-alerte-monit else if succeeded then exec /usr/local/sbin/youpi-alerte-monit
    if status != 0 for 2 cycles then exec "/bin/systemctl restart youpi-secrets"
```

`/usr/local/bin/youpi-alerte` lit le jeton Telegram dans `/run/youpii/secrets/YOUPII_TELEGRAM_TOKEN`
et envoie aussi ses alertes par le Postfix local (sans secret) à `YOUPII_ALERTE_EMAIL`.
