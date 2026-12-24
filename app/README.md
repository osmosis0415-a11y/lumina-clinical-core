# Lumina Clinical app

Photograph the case sheet, check every fact, get the consultant's approval, download the discharge summary in Word.

| Part | Where |
|---|---|
| Phone app (installable) | `web/` |
| Server: sign-in, cases, review, approval | `lumina/api.py` |
| Page reader: two readings per page | `lumina/worker.py`, `lumina/ai.py` |
| Clinical rules and summary assembly | `lumina/clinical.py` |
| Encryption, passwords, activity log | `lumina/security.py` |

## Put it online from a phone (Render)

`render.yaml` in the repository root describes one web service and one database in Singapore. Both are paid.

1. In Render, choose **New > Blueprint** and pick this repository and branch.
2. Paste the Anthropic API key when asked. Leave the hospital approval empty until there is one.
3. When it is live, open the web service's **Environment** page. Copy `LUMINA_SETUP_CODE`. Also save `LUMINA_DATA_KEYS` somewhere safe outside Render: without it, no record can ever be read again.
4. Open the app's address, enter the setup code and create the administrator.
5. Add your doctors, sign in as one of them, and tap **Install app** (Android) or Share > Add to Home Screen (iPhone, in Safari).

## Put it on your own server

Needs a Linux server with Docker, a domain name pointing at it, and an Anthropic API key.

```sh
cp .env.example .env
docker compose build
docker compose run --rm --no-deps web python -m lumina.cli keys   # needs any POSTGRES_PASSWORD and LUMINA_DOMAIN set
# paste both lines into .env, fill in the rest, then:
docker compose up -d
docker compose exec web python -m lumina.cli create-hospital --hospital "Hospital name" --username admin1 --name "Admin name"
```

Open `https://your-domain`, sign in as the administrator and add residents and consultants. On the phone, use the browser's "Add to Home Screen".

## Look after it

- **Backups:** run `deploy/backup.sh` nightly from cron and copy the file off the server. Restore with `docker compose exec -T db pg_restore -U lumina -d lumina --clean --if-exists < file.dump`. Practise a restore before go-live.
- **Keys:** to change the encryption key, put the new key first (`new,old`), restart, run `python -m lumina.cli rotate-keys`, then remove the old one. Older backups still need the old key.
- **Activity log:** `python -m lumina.cli check-audit` finds edits inside the log. It cannot detect entries cut from the end, so keep backups of it.
- **Update:** take a backup, `git pull`, `docker compose build`, `docker compose up -d`.

## What protects patients

- The second reading never sees the first one's values. Differences in a number, unit, dose frequency, negative or drug name are flagged beside the photo.
- Diagnoses, allergies, medicines, tests, procedures and anything with a number are confirmed one at a time.
- Nothing downloads until every fact is checked. Only the chosen consultant can approve, with their password. Any later change cancels the approval.
- The summary is built by code from confirmed facts. AI can suggest only the hospital-course paragraph, which a person must accept.

## Known limits

- **Accuracy on real handwriting has not been measured.**
- Two readings by models from one company can make the same mistake. The person checking is the real safeguard.
- Names are blacked out by hand. The app cannot tell if one was missed.
- Photos go to Anthropic's API. The hospital must agree to this, including processing outside India, before real use.
- No security audit by an outside tester yet.

## Tests

```sh
pip install -r requirements-dev.txt
TEST_POSTGRES_URL=postgresql+psycopg://user@localhost/postgres python -m pytest tests
```
Tests use a stubbed reader in `tests/`. The app itself has none and will not start without a real key.
