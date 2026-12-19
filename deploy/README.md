# Server configuration

Copies of the files on the Droplet that make the site run, so the server can be
rebuilt from this repo instead of from memory. The Droplet is the source of
truth for what is live; these are kept identical to it.

| In this folder | Live path on the Droplet |
|---|---|
| `nginx/jakewang` | `/etc/nginx/sites-available/jakewang` (symlinked into `sites-enabled/`) |
| `systemd/jakewang.service` | `/etc/systemd/system/jakewang.service` |
| `systemd/jakewang.service.d/run-as.conf` | `/etc/systemd/system/jakewang.service.d/run-as.conf` |
| `sudoers/jakewang-deploy` | `/etc/sudoers.d/jakewang-deploy` |
| `backup/jakewang-backup` | `/usr/local/bin/jakewang-backup` |
| `backup/jakewang-backup.service`, `.timer` | `/etc/systemd/system/` |
| `backup/recipient.txt` | `/etc/jakewang-backup/recipient.txt` |

Nothing copies them automatically: the deploy workflow only updates the app.
Change a file on the server and here in the same sitting, then check that the
two still agree:

```bash
deploy/check-drift.sh          # read-only; prints a diff and exits 1 on any difference
deploy/check-drift.sh --sudo   # also checks the sudoers rule (asks for your sudo password)
```

Root cannot log in over SSH, so the script logs in as `jake` by default
(pass another `user@host` to change that). The sudoers rule is readable by
root only, so it is skipped unless you pass `--sudo`, which opens a second,
interactive connection and compares its SHA-256 hash.

It opens at most two SSH connections on purpose. The Droplet's firewall
rate-limits new SSH connections, and a burst of them locks you out for
about 30 seconds.

## What is not here

- **TLS certificates.** certbot issues and renews them (`certbot.timer`); the
  nginx config only points at `/etc/letsencrypt/live/jakewang.dev/`.
- **`.env`.** It holds the two secrets. See the main README.
- **The data.** PostgreSQL runs on the same Droplet. It is backed up every
  night (see [Backups](#backups)). Restore the newest backup in step 2 below.

## Rebuilding the Droplet from scratch

Ubuntu 24.04, logged in as root. The current server runs nginx 1.24,
PostgreSQL 16 and the system Python 3.12.

1. **Packages**

   ```bash
   apt update
   apt install -y nginx postgresql python3-venv git certbot python3-certbot-nginx ufw age
   ufw limit OpenSSH && ufw allow 'Nginx Full' && ufw enable
   ```

2. **Database.** Create the role and the database the app's `DATABASE_URL`
   names, then restore the newest backup (see the `jakewang-backups` repo's
   README for decrypting it). Use `schema.sql` only to start empty:

   ```bash
   sudo -u postgres createuser --pwprompt jakewang_app
   sudo -u postgres createdb --owner jakewang_app jakewang_db
   sudo -u postgres pg_restore --no-owner --role=jakewang_app -d jakewang_db jakewang_db.dump
   ```

3. **The deploy user**, which owns the code and can only restart the service:

   ```bash
   useradd --create-home --shell /bin/bash deploy && passwd -l deploy
   install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
   # put the public half of the GitHub Actions deploy key here:
   install -m 600 -o deploy -g deploy /dev/null /home/deploy/.ssh/authorized_keys
   ```

4. **The code**, as `deploy`:

   ```bash
   install -d -o deploy -g deploy /var/www/jakewang
   sudo -iu deploy bash -c '
     git clone https://github.com/thatjakewang/jakewang.git /var/www/jakewang
     cd /var/www/jakewang
     python3 -m venv .venv
     .venv/bin/pip install -r requirements.lock
   '
   ```

   Then create `/var/www/jakewang/.env` (see `.env.example`) and lock it down so
   the app can read it but not change it:

   ```bash
   chown deploy:www-data /var/www/jakewang/.env && chmod 640 /var/www/jakewang/.env
   ```

5. **systemd and sudoers**, from this folder:

   ```bash
   cd /var/www/jakewang/deploy
   install -m 644 systemd/jakewang.service /etc/systemd/system/
   install -d /etc/systemd/system/jakewang.service.d
   install -m 644 systemd/jakewang.service.d/run-as.conf /etc/systemd/system/jakewang.service.d/
   install -m 440 sudoers/jakewang-deploy /etc/sudoers.d/
   visudo -c
   systemctl daemon-reload && systemctl enable --now jakewang
   curl -fsS http://127.0.0.1:8002/health
   ```

6. **DNS.** Point the `A` records for `jakewang.dev` and `www.jakewang.dev` at
   the new Droplet, and wait until they resolve to it. certbot cannot issue a
   certificate before then.

7. **Certificate, then nginx.** The site config refers to certificate files
   that do not exist yet, so get the certificate first, while only nginx's
   default site is enabled:

   ```bash
   certbot certonly --nginx -d jakewang.dev -d www.jakewang.dev
   ls /etc/letsencrypt/options-ssl-nginx.conf /etc/letsencrypt/ssl-dhparams.pem
   ```

   If either of those two files is missing, run `certbot install --nginx
   --cert-name jakewang.dev` once to have certbot create them, then continue.

   ```bash
   install -m 644 nginx/jakewang /etc/nginx/sites-available/jakewang
   ln -sf /etc/nginx/sites-available/jakewang /etc/nginx/sites-enabled/jakewang
   rm -f /etc/nginx/sites-enabled/default
   nginx -t && systemctl reload nginx
   systemctl list-timers certbot.timer     # renewals are scheduled
   ```

8. **GitHub Actions.** Update the repository secrets `DEPLOY_HOST` and
   `DEPLOY_KNOWN_HOSTS` (`ssh-keyscan <new IP>`). Then use **Run workflow** in
   the Actions tab to check that a deploy goes through end to end.

9. **Check:** `curl -fsS https://jakewang.dev/health`, open `/mytesla/`, and
   run `deploy/check-drift.sh --sudo <user>@<new IP>`.

## Backups

Every night at 18:00 UTC (02:00 Taipei), `jakewang-backup.timer` runs
`/usr/local/bin/jakewang-backup` as `postgres`. The script:

1. dumps `jakewang_db` with `pg_dump --format=custom`;
2. checks that `pg_restore --list` can read the dump;
3. encrypts it with age to the public key in `recipient.txt`;
4. keeps 14 days of `jakewang_db-<UTC time>.dump.age` in `/var/backups/jakewang`
   (`postgres:deploy`, files 640).

The plaintext dump is deleted as soon as it is encrypted. The private key is
not on the Droplet, so neither the server nor GitHub can read these files.

At 18:30 UTC the private `thatjakewang/jakewang-backups` repo's workflow logs
in as `deploy`, copies the newest file and commits it. Each night is one commit.
Nothing alerts you if backups stop, so check the date of that repo's last
commit now and then. That repo's README covers the key and how to restore.

To install it on a rebuilt Droplet, after step 3:

```bash
cd /var/www/jakewang/deploy/backup
install -d -m 755 /etc/jakewang-backup
install -m 644 recipient.txt /etc/jakewang-backup/
install -m 755 jakewang-backup /usr/local/bin/
install -m 644 jakewang-backup.service jakewang-backup.timer /etc/systemd/system/
install -d -m 2750 -o postgres -g deploy /var/backups/jakewang
systemctl daemon-reload && systemctl enable --now jakewang-backup.timer
systemctl start jakewang-backup.service && ls -l /var/backups/jakewang
```

Run a backup by hand at any time with `systemctl start jakewang-backup.service`.
