# LocalTC account server

The **optional** part of LocalTC that runs on a server: accounts, the synced logbook, and the companion
app's live view. LocalTC works fully without it; nothing contacts it until a pilot signs in.

It is a [Cloudflare Worker](https://developers.cloudflare.com/workers/) with a D1 (SQLite) database and one
Durable Object per account for the live view. It lives at `https://api.localtc.tech`.

## What it stores

| Table | What | Why |
|---|---|---|
| `users` | email, when it was first signed in to, a display name if the pilot sets one | signing in; "Flown by" on what they share |
| `sessions` | a hash of each sign-in token, the kind of device and its name, last used | staying signed in; "sign out that device" |
| `logins` | hashes of the emailed sign-in code and link, wrong-code count, 15-minute expiry | signing in by email |
| `flights` | the app's logbook lines: airports, gates, runways, times, distance, max altitude, landing rate, readback and alert counts | the dashboard and stats |
| `replays` | a flight's replay, only if the pilot uploads it: the track (a point every few seconds), the radio transcript as text, phases and alerts; gzipped, at most 1 MB ([`docs/replay-format.md`](../docs/replay-format.md)) | rewatching a flight on the dashboard and the phone |
| `shares` | a flight (or a Wrapped recap) the pilot chose to share: a random slug, a snapshot of the card (route, date, numbers, at most one radio line; no times of day), the flight's details (aircraft, runways), the mini replay if the pilot chose it (the path, the radio, the route, weather, livery; timed from the start), and the PNG their app drew | the public page at `localtc.tech/f/<slug>` or `/w/<slug>` |
| `push_tokens` | APNs device tokens | companion notifications |
| `attempts` | rate-limit counters, keyed by IP or email, gone within a day | stopping code guessing and email floods |
| `LiveRoom` (Durable Object) | stored: the flight's latest status (phase, frequencies, ATC's last line) and the PC's local-network address and key; **in memory only**, while a phone watches remotely: position, traffic, the radio log | the companion app |

Never stored, apart from the replays pilots upload: positions or tracks, the radio log. Never stored at all:
audio, recordings, settings. Position, traffic and radio
text pass through `LiveRoom`'s memory to a phone watching away from the PC's network (the desktop sends them
only while one is), and are gone when the room is evicted. Fields the server doesn't know are dropped
(`src/flights.ts` `clean`, `src/replays.ts` `cleanReplay`, `src/live.ts` `cleanStatus`, `cleanFrame`, `cleanRadio`). The messages are in
[`docs/companion-protocol.md`](../docs/companion-protocol.md).

**There are no passwords.** Signing in (and creating an account, the first time) emails a 6-digit code and a
link: the apps take the code, the website either. Each works once, for 15 minutes, only from the
newest email, and five wrong codes void it. Accounts asked for but never signed in to are deleted after a day, expired
sign-ins and codes daily (the cron trigger).
`DELETE /v1/me` deletes the account and everything in it at once; `GET /v1/export` gives it all as JSON.

## API

All JSON. The desktop and iOS apps send `Authorization: Bearer <token>`. The website signs in with
`"kind": "web"` and gets an HttpOnly cookie instead (the page never sees the token); requests that change
anything with the cookie must carry `X-LocalTC: 1` (CSRF), and CORS admits only `ALLOWED_ORIGINS`.

| | |
|---|---|
| `POST /v1/auth/start` `{email}` | emails a code and a link (creating the account the first time); the same answer whether or not the address has one |
| `POST /v1/auth/finish` `{email, code, kind: desktop\|ios\|web, device}` or `{token, kind: web}` | `{token, user}` (web: a cookie) |
| `POST /v1/auth/logout` | |
| `GET /v1/me`, `DELETE /v1/me` `{email}` | the account and its devices; delete it all (the address typed to confirm) |
| `PATCH /v1/me` `{display_name}` | the name on what the pilot shares ("Flown by ..."): up to 32 letters, digits, spaces and . _ ' -; "" for none |
| `DELETE /v1/sessions/:id` | sign out a device |
| `POST /v1/flights` `{flights: [...], stats?}` (up to 100) | upsert by the app's flight id; `{accepted: [ids]}`. `stats`: the app's Stats and metrics setting; on, each line's `metrics` (checked number by number) is kept; turned off, every flight's metrics are deleted |
| `GET /v1/flights?limit=&before=` | newest first; `next` pages on |
| `DELETE /v1/flights/:id`, `GET /v1/stats`, `GET /v1/export` | deleting a flight deletes its replay; the export includes the replays |
| `PUT /v1/flights/:id/replay` (body: the replay, gzipped JSON) | the flight must be in the account; rebuilt field by field, 50 a day |
| `GET /v1/flights/:id/replay`, `DELETE /v1/flights/:id/replay` | the replay as JSON; the list's `has_replay` says which flights have one |
| `GET /v1/flights/:id/moments` | the uploaded replay's lines worth quoting on a card, and its airports' names (kept with the replay, `replays.moments`) |
| `POST /v1/shares` `{kind: "flight", ref, quote?, names?, replay?}` or `{kind: "wrapped", period, from, to, tz, label}` | `{slug, url, card}`: the snapshot is built here, from the account's own data; the quote must be ATC talking to that flight. Sharing again keeps the link (and clears the picture). `replay: true` puts the flight's mini replay on the page, if its replay is uploaded; the answer's `replay` says whether it did |
| `PUT /v1/shares/:slug/image` (body: a PNG, at most 1 MB), `DELETE /v1/shares/:slug`, `GET /v1/shares` | the card's picture (drawn by the app: the free plan hasn't the CPU to draw it here), unsharing, the list; the flights list's `share` is the link |
| `GET /v1/wrapped?period=week\|month\|year&from=&to=&tz=&label=` | ATC Wrapped: the slides for that period (any finished one), worked out when asked, never stored |
| `GET /v1/wrapped/timeline?period=&tz=` | the flights and hours in every period with any, for the chart to pick one from |
| `GET /v1/stats/details` | the Stats page's lines and their metrics, only with Stats and metrics on (`{enabled: false}` otherwise) |
| `GET /v1/blog`, `GET /v1/blog/posts/:slug`, `GET /v1/blog/images/:id` (**no sign-in**) | the blog's published posts (newest first), one post whole, a picture |
| `POST /v1/blog/posts/:slug/read`, `POST /v1/blog/posts/:slug/react` `{kind: like\|love\|takeoff\|clap, on}` (**no sign-in**) | a reader counted once, a reaction given or taken back: `{reactions, mine}`. A reader is a salted hash of the IP address and user agent; the authors see the counts in `GET /v1/blog/drafts` |
| `GET\|PUT\|DELETE /v1/blog/follow`, `GET\|POST /v1/blog/unfollow/:token` (no sign-in) | following the blog by email; a new post goes to the followers once (Resend's batch, from `MARKETING_FROM`), each with its unfollow link |
| `GET /v1/blog/drafts`, `POST /v1/blog/posts` `{slug?, title, summary, body, cover, published}`, `DELETE /v1/blog/posts/:slug`, `PUT /v1/blog/images` (body: a JPEG, PNG, WebP or GIF, up to 1.5 MB) | writing the blog: only the accounts in `BLOG_AUTHORS` (wrangler.toml), confirmed; `GET /v1/me`'s `blog_author` says whether this one may |
| `GET /f/:slug`, `/f/:slug.png`, `/w/:slug`, `/w/:slug.png` (**no sign-in**) | the public page, with its own title and picture for chat apps (`noindex`, a strict CSP), and the picture. The Worker is routed `localtc.tech/f/*` and `/w/*` on the site's zone for these |
| `PUT /v1/live` (desktop), `GET /v1/live`, `GET /v1/live/ws` | the status; each answer to the desktop has `watchers`; the WebSocket gets every message (the website's Flight Tracker opens it with its cookie, from `ALLOWED_ORIGINS` only) |
| `PUT /v1/live/frame` `{own, traffic}`, `POST /v1/live/radio` `{lines}`, `POST /v1/live/alert`, `PUT /v1/live/airports` `{airports}` | desktop → phone or tracker, in memory only |
| `GET /v1/live/desktop` (desktop, its token only) | the same over one WebSocket for the flight, so a watched flight isn't a request a second; the room says who watches and passes typed calls on at once ([docs/companion-protocol.md](../docs/companion-protocol.md)) |
| `PUT /v1/live/connect` `{lan, key}`, `GET /v1/live/connect` | where the phone finds the PC on its network (private addresses only) |
| `POST /v1/push-tokens` `{token}`, `DELETE /v1/push-tokens/:token` | APNs, for the iOS app |
| `POST /v1/support` `{kind: bug\|support\|feedback, message, version?, platform?, source?, attachments?: [{name, data}]}` (up to 5 files, 25 MB, base64) | signed in; emailed to `SUPPORT_EMAIL` with the account's address as Reply-To, stored nowhere; 5 an hour per IP, 10 a day per account |

## Setting it up

Needs a Cloudflare account with the `localtc.tech` zone, and Node 20+.

```bash
cd server
npm install --legacy-peer-deps
npx wrangler login
npx wrangler d1 create localtc          # copy the database_id into wrangler.toml
npm run migrate                         # creates the tables
npx wrangler secret put RESEND_API_KEY  # the sign-in emails: a Resend account with localtc.tech verified
npx wrangler secret put SUPPORT_EMAIL   # where the Dashboard's and the app's support messages go (your own inbox)
npm run deploy                          # also creates the api.localtc.tech custom domain
```

It all fits the free plans: Workers Free, D1 Free, and Resend's free tier (100 emails a day). What counts against
Workers Free is requests (100,000 a day, cached answers too), so anything sent again and again goes over a WebSocket or
only when it changes: a flight is one connection and, with HTTP, one status a minute; a shared flight a heartbeat every
10 s, or 30 s in a steady cruise; an open Live Flights map a request every 30 s.

**Companion notifications** (optional): an Apple Developer account, an APNs key (.p8), and the app's bundle
id. Set `APNS_TOPIC` in `wrangler.toml` and the secrets `APNS_KEY_ID`, `APNS_TEAM_ID`, `APNS_PRIVATE_KEY`.
Development builds of the app need `APNS_HOST = "api.sandbox.push.apple.com"`.

## Developing

```bash
npm test                                   # vitest in the Workers runtime (Miniflare); no account needed
npx wrangler d1 migrations apply localtc --local --env dev
npx wrangler dev --env dev                 # http://localhost:8787; emails are printed, not sent
```

Point the app at it with `[account] api_url = "http://localhost:8787"` in the settings file.
