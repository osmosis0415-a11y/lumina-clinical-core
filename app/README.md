# Lumina Clinical app

Photograph the case sheet, check every fact, get the consultant's approval, download the discharge summary in Word.

| Part | Where |
|---|---|
| Phone app (installable) | `web/` |
| Server: sign-in, cases, review, approval | `lumina/api.py` |
| Page reader: two readings per page | `lumina/worker.py`, `lumina/ai.py` |
| Clinical rules and summary assembly | `lumina/clinical.py` |
| Encryption, passwords, activity log | `lumina/security.py` |

## GitHub Pages version (no server)

`pages/` builds a version that runs entirely on one device: `python pages/build.py <folder>`, then publish the folder as the `gh-pages` branch. Same screens and clinical rules, with records encrypted by the owner's password in the browser. Differences: one doctor per device, sign-off by that doctor in place of a second person's approval, no shared cases, no password reset, and the API key belongs to the user. Pages under the same `github.io` address share browser storage, so keep untrusted pages off that account.

## Put it online from a phone (Render)

`render.yaml` in the repository root uses Render's free web service with a free Neon database. It sleeps when nobody uses it and takes about a minute to wake. For daily hospital use, switch to the paid plan in `app/deploy/render-paid.yaml`, which adds a private database.

1. At neon.com, create a project in Singapore and copy its connection string.
2. In Render, choose **New > Blueprint**, pick this repository and branch, and paste the connection string as `DATABASE_URL`. Paste the Anthropic API key, or type `later`. Until a real key is set, the app works by hand: photos are stored and facts are typed.
3. When it is live, open the web service's **Environment** page. Copy `LUMINA_SETUP_CODE`. Also save `LUMINA_DATA_KEYS` somewhere safe outside Render: without it, no record can ever be read again.
4. Open the app's address, enter the setup code and create the administrator.
5. Add your doctors, sign in as one of them, and tap **Install app** (Android) or Share > Add to Home Screen (iPhone, in Safari).

## Put it on your own server

Needs a Linux server with Docker, a domain name pointing at it, and an Anthropic API key. The reader container stops if there is no key.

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
- Each page is read from the whole photo and three close-ups with shadows lifted. A second model reads it again without seeing the first answers. Where the two differ, a third reading breaks the tie, but a person still decides.
- With a free Google key the strongest free model is used first. When its limit for the day is used up, a smaller one takes over and the page says so.
- Facts are confirmed page by page, each under the part of the photo it came from. Allergies, discharge medicines, anything flagged and any reading that is doubtful or differs are confirmed one at a time. The rest of the page, including ward medicines on which both readings agree, is confirmed with one tap.
- Nothing downloads until every fact is checked. Only the chosen consultant can approve, with their password. Any later change cancels the approval.
- The summary is built by code from confirmed facts. AI can suggest only the hospital-course paragraph, which a person must accept.

## The summary's layout

`build()` in `lumina/clinical.py` decides the order and headings; `lumina/word.py` draws them. `pages/local.js` holds the same two steps for the GitHub Pages version, and `tests/test_pages.py` fails if they differ.

## The second look

`web/hints.js` points at likely slips: unusual doses, allergy clashes, impossible lab values, dates that don't fit, repeated or missing discharge medicines. A flagged fact must be confirmed by itself. The rules never change or block anything. **The dose list was written by an AI from general knowledge. A senior clinician or pharmacist must review it before patient use.**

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
Tests use a stubbed reader in `tests/`. The app itself has none: without a real key it does not read pages at all.
