# Production work plan

Prepared 25 December 2026. The founder asked Claude to build the complete app and divide the work. This plan proposes owners. It does not accept any BUILD gate.

## Who does what

| # | Work | Owner | Done when |
|---|---|---|---|
| 1 | App: phone app, server, database, sign-in, review, approval, Word file | Claude | **Built**, in `app/`. Tested with a stubbed reader |
| 2 | Encryption, access rules, activity log, limits, retention, backups, deployment files | Claude | **Built.** Containers not yet run on a server |
| 3 | Make the repository private | Sriram | GitHub shows "Private" |
| 4 | API key with a monthly spending limit, Render account (or own server and domain) | Sriram | `https://` address opens |
| 5 | Install, first administrator, restore practice | Claude with Sriram | A backup restored successfully |
| 6 | Accuracy test: at least 30 handwritten sheets from at least 5 writers, names never included | Sriram and residents | Error rate for drugs, doses and lab values written down |
| 7 | Prompt and image fixes from the accuracy results | GPT | Same sheets re-read, fewer errors, none hidden |
| 8 | Independent review of `app/` code | GPT, then an outside security tester | No unresolved high risks |
| 9 | Written approval, data agreement, patient notice, retention period | Hospital with a lawyer | Reference set in `LUMINA_HOSPITAL_APPROVAL` |
| 10 | Supervised pilot: 5 residents, 1 consultant, one ward, normal paper process kept alongside | Sriram and hospital | 4 weeks, every error logged |

3 comes first. 4, 6 and 9 can run together. 5 needs 4. 7 needs 6. 10 needs all the others.

## Stop the pilot if

- a wrong drug, dose, allergy or patient reaches an approved summary
- anyone sees a case that is not theirs
- the activity log check fails

## Relation to earlier work

`dsa/`, `contracts/` and their benchmarks are unchanged. `app/` does not import them. Its storage keeps one row per fact, so it avoids the snapshot growth recorded at B03. GPT may port recognition work behind the two calls in `app/lumina/ai.py`.

## Governance to settle

AGENTS.md still lists Claude as paused and GPT as the only developer, and the change-safety check rejects branches it does not list. The founder should update those files if this split is accepted. They were not edited here.
