# Backups: levels, retention and checks

Backups follow 3-2-1-1-0: three copies, two providers, one off the server, one nobody can
delete for a while, and zero errors on restore, checked every week.

## Levels

| Level | For | Keeps | Who deletes |
|---|---|---|---|
| Agent disk | Fast restores | The last nightly (if more than a third of the disk is free), development pre-deploys and what has not uploaded yet | The agent, only what is confirmed remote |
| `primary` destination (B2) | Full history | 7 daily, 4 weekly, 3 monthly, production pre-deploys for 24 h and 3 manual | The orchestrator, only once the bucket confirms |
| `vault` destination (R2) | Last resort | The first nightly of each week | Nobody: the bucket locks it 14 days and expires it at 35 |

## Retention

The agent applies it every hour to every active environment.

- **Production:** 7 daily, 4 weekly, 3 monthly and 3 manual.
- **Development:** 2 manual.
- **Pre-deploy:** expires by time: 24 h in production, 6 h in development (development ones
  never leave the server), 72 h when the deploy failed, at most 3 at once. A backup younger
  than 15 minutes is reused instead of taking another.
- **Suspicious copy:** one a tenth or less the size of the previous of its kind takes no
  slot, is kept a week and raises an alert; three in a row at the new size are accepted.
- **Untouchable minimum:** production always keeps 2 good full copies.
- **Confirmed deletion:** a remote copy that cannot be deleted stays registered and the
  next round tries again.
- **Upload retries:** a copy that did not upload is sent again every hour for 24 h.

## Orchestrator rounds

- **Daily:** sweep half-finished uploads older than a day, pending or failed copies and
  expired vault copies, and measure what each environment takes. Bucket objects with no
  record are only counted; deleting them is the operator's call.
- **Every Sunday, in each server's maintenance window and time zone:** a test restore of
  the production environment least recently tested, into a separate database that is
  counted and dropped.

## Alerts

- **No remote copy:** the last copy off the server is older than 26 h, or none ever left.
- **Suspicious copy:** the last is a tenth or less the size of the previous.
- **Copies growing:** more than 20 % and more than 1 GB in a week.
- **Test restore failed.**

## Configuration (`config.toml`)

```toml
[platform_storage]
seal_key = ""   # empty: nothing is sealed

[[platform_storage.destinations]]
name = "dooservice-backups-eu-v1"
endpoint = "https://s3.eu-central-003.backblazeb2.com"
access_key = "…"
secret_key = "…"
bucket = "dooservice-backups-eu-v1"
region = "eu-central-003"
role = "primary"
area = "eu"

[[platform_storage.destinations]]
name = "dooservice-backups-us-v1"
endpoint = "https://<account>.r2.cloudflarestorage.com"
access_key = "…"
secret_key = "…"
bucket = "dooservice-backups-us-v1"
region = "auto"
role = "vault"
kept_days = 35
locked_days = 14
area = "na"
```

A destination's `name` is written on every copy: never change it. `area` is what the
panel shows (`eu`, `na`, `sa`, `ap`); the provider never is. `locked_days` is only shown:
the bucket enforces the lock and must match.

### At each provider

- **B2 (primary):** *Lifecycle Settings* → keep prior versions for **7** days; *Caps &
  Alerts* → storage $0.50/day, download $1/day.
- **R2 (vault):** Standard class, no jurisdiction; bucket lock of 14 days on the whole
  bucket; lifecycle deletes objects at 35 days and aborts incomplete uploads at 1 day; an
  API key with *Object Read & Write* on that bucket only.

### Sealing (`seal_key`)

With `seal_key`, every new copy in the platform's buckets is sealed with a key of its
organization derived from it; a customer's own bucket is not sealed. Panel downloads are
unsealed on the fly through the orchestrator. Keep the key **outside the server** too:
losing it loses every sealed copy.

```bash
python3 -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"
```

## Commands

- `backup-storage --leftovers [--apply]`: the copies of projects that no longer exist, a month
  after the last of them, which no server is left to delete. Vault copies expire by themselves.
- `retire-project <server> <project-id> [--apply]`: has a server finish removing a project the
  orchestrator no longer has.
- `backup-now [--environment <id>] [--apply]`: a full backup of each production
  environment, one at a time; offline servers are skipped.
- `backup-storage --prune [--org <id>] [--forget-history] [--apply]`: retention by hand;
  `--apply` needs `--org`.
- `backup-storage --sweep [--apply]`: the daily sweep, now.
- `backup-storage --orphans [--apply]`: objects with no record older than a week;
  `--apply` deletes them.
