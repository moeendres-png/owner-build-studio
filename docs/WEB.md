# Owner Build Studio: web version on Cloudflare

The Studio runs as Python in the browser (Pyodide, `web/`), on the PC and on the phone. Cloudflare only
serves files. Decks, notes and drafts stay in the browser of each device; nothing is sent anywhere except
the requests for card images at Scryfall.

> **Owner-only (`AGENTS.md` §7):** connecting, publishing, Access rules and variables. Agents build and
> check the package locally.

## 1. Set up once (Owner)

Keep this order: the sign-in then stands before anything of the Studio is online. Menu names can differ.

1. Cloudflare **Workers & Pages → Create application**: publish an empty template ("Hello World") with
   exactly the name `owner-build-studio`.
2. If the account has never used Zero Trust: open **Zero Trust** once, choose a team name and the free
   plan. Then open the Worker, tab **Access → Protect this Worker behind Access → All traffic**, policy
   **Cloudflare account**, then **Apply Access**
   ([guide](https://developers.cloudflare.com/workers/configuration/cloudflare-access/)). Nobody else may
   be a member of the account.
3. Check in a private window: the address must lead to the sign-in. Only then go on.
4. Worker **Settings → Variables and Secrets**, add two text variables:
   - `ACCESS_TEAM_DOMAIN`: `<team>.cloudflareaccess.com`, the domain shown on the sign-in page
   - `ACCESS_AUD`: Zero Trust **Access → Applications →** the application of this Worker, field
     **Application Audience (AUD) Tag**
5. Worker **Settings → Builds → Connect**: this GitHub repository, branch `main`. The build command stays
   empty, the deploy command stays `npx wrangler deploy`. Add the build variable
   `SKIP_DEPENDENCY_INSTALL` = `1` and switch off builds for other branches.
6. Start the build. The first one takes several minutes, because it seeds the whole database.
7. Open the address, sign in, and check in a private window that it still asks for the sign-in.

After that every merge to `main` publishes by itself, with the Scryfall card file of that day.

If the page only shows "Sign-in check is not set up", the two variables of step 4 are missing. If it shows
"Forbidden", one of them is wrong.

## 2. What protects the site

- Cloudflare Access asks for the sign-in before the Worker runs.
- `site_worker.js` checks the signed Access token of every request again. It serves nothing (`403`) when a
  variable is missing or the token does not fit. Only `wrangler dev` on `localhost` works without them.
- `keep_vars` in `wrangler.jsonc` keeps the two variables when a new version is published.

## 3. What is in the package

`scripts/build_cloudflare.sh` is what Cloudflare runs. It calls
`scripts/build_web.py --from-repo --requests web/requests.json`, which

- seeds a fresh store from `data/` and today's Scryfall card file, with the starter decks of Chulane and Tam;
- removes storage locations and refuses drafts, marks, notes and price tables;
- scans the package, the database and the data files for private e-mail addresses and local user paths, and keeps every file below 25 MB;
- packs the 7 pages with English first and German to switch on, and the slow first answers ready-made.

The Owner's own database on the PC is never read.

`web/requests.json` lists the answers to prepare. Record it again when pages ask for something new: delete
it and build with Playwright installed. An outdated entry only makes the first load slower; the build
prints how many it could not answer.

## 4. Check locally

```bash
bash scripts/build_cloudflare.sh          # writes ./dist-web
node --test tests/js/*.test.mjs
npx wrangler dev                          # builds, then serves on localhost; publishes nothing
```

## 5. Limits and moving decks

- Devices do not sync. Deleting the website data of the browser deletes the decks there; save a backup
  first (**Backup** in the frame, then **Save backup**, `.json.gz`).
- To play or simulate, export the deck as a text list and paste it in `commander-playtest-lab`.
