# Security review

A review of the whole service in December 2026, before calling it finished: what an attacker
could reach, what stops them, and what was changed as a result.

## What there is to protect

- **The database.** Land Registry data is public, so the risk isn't leaking it: it's someone
  changing it, or reading the parts that aren't meant to be public (the daily usage counter,
  the logins), or slowing it down so the site stops answering. It runs on the smallest Cloud SQL
  machine (db-f1-micro), so slowing it down is the easiest of these.
- **The bills.** Three things cost money per use: the AI model (Anthropic), Ordnance Survey map
  tiles past the free allowance, and Cloud Run instances.
- **The keys:** the Anthropic API key, the Ordnance Survey key, and the database passwords.
- **Visitors.** The site sets no cookies and loads nothing from other sites. That should stay
  true, and pages shouldn't be usable to attack the people reading them.

## What was checked

| Area | Finding | State |
|---|---|---|
| SQL written by the AI | The word check could be got round: `U&"\0073et_config"` (an escaped name), `query_to_xml('...')` and `ts_stat('...')` (SQL run from inside a string), and `E'\''` or `$$...$$` quoting, which made the check misread where a string ended. The worst this allowed was `set_config('work_mem', '1GB', false)`, letting one question use much of the small database's memory. The `asker` login still couldn't write anything or read other tables. | **Fixed**: those forms are turned away, with tests for each |
| The `asker` login | Can read only the `ask` schema; every transaction is read-only with an 8 second limit; at most 4 connections. Tried as that login: other tables are refused, `create` is refused, other sessions' queries show as `<insufficient privilege>`. | Sound |
| Size of requests | Requests could be up to 30 MB (the server's default), read in full before the length check. | **Fixed**: 64 KB at most |
| Map tiles | Any tile in the world could be asked for, and each one outside Great Britain went to Ordnance Survey (a miss isn't kept), using up the allowance. | **Fixed**: only tiles over Great Britain are fetched, at the free zoom levels |
| Response headers | Content Security Policy allowed only this site already. | **Tightened**: added `base-uri 'none'`, `form-action 'self'`, `object-src 'none'`, `Cross-Origin-Opener-Policy` and a `Permissions-Policy` turning off camera, microphone, location and payments |
| Who a visitor is, for the 5-an-hour limit | Taken from the first address in `X-Forwarded-For`, which the visitor can write themselves: on the live site, a request with a new made-up address got a fresh hour's allowance. Then, once Firebase Hosting was put in front for the site's own domain, the last address turned out to be one of Firebase's servers, which change every request, so through Firebase there was no hourly limit at all. (The 20-a-day limit for everyone held throughout.) | **Fixed** for both ways in, checked on the live site (see below). One gap is left, and accepted: going straight to the run.app address with exactly one made-up address |
| Text from the AI on the page | Answers and quotes are shown as text by React; nothing is inserted as HTML, and links are built only from the site's own ids. | Sound |
| Pasted listings | Treated as untrusted: the model is told so, has no tools, and must answer in a fixed JSON shape; unknown flags are dropped. | Sound |
| Keys | All in Secret Manager, given to the service as settings; the Ordnance Survey key is sent as a header so it stays out of logged addresses; none reach the browser. | Sound |
| Cloud | At most 2 Cloud Run instances. The database has no open networks (only the Cloud SQL connector reaches it), requires encryption, keeps 7 backups and can't be deleted by accident. GitHub can deploy only from the main branch of this repository, without stored keys. | Sound |
| Dependencies | `dotnet list package --vulnerable` and `npm audit`: none known. | Sound |

## Checking the visitor address on the live site

Questions too short to answer were sent from one computer: they are turned away before they
count against the day's 20 uses, but the hourly limit still counts them. The logs record only how
many entries `X-Forwarded-For` had, never the addresses.

The app's other log lines (searches, estimates, AI uses) hold only timings, counts and outcomes:
not the address searched for, the home's id or what was asked. See [observability](observability.md).

**Straight to run.app** (15 December 2026): the header had 1 entry with nothing sent, and 2 with a
made-up address in front. So Google's front end adds exactly one entry, the visitor's own, at the
end. Before the fix, after five requests under one made-up address, the next under a new made-up
address was answered as a new visitor; after it, six requests under six made-up addresses counted
as one visitor and the sixth was refused.

**Through Firebase Hosting** (the site's own domain, added the same day): the header had 2 entries
whether or not a made-up address was sent, so Firebase drops what the visitor sends. Thirteen
requests in a row were never refused, even after the same computer had used up its hour going
straight to run.app: the last entry was one of Firebase's servers, different each time, not the
visitor. So the first entry is the visitor on this path.

The rule is therefore: two entries, the first; otherwise the last. It is right for everyone on
either path. The one way round it is to go straight to run.app (not linked anywhere) and send
exactly one made-up address, which then looks like the Firebase path. Closing that would mean
recognising Firebase's servers by address, which change; the daily limit caps what it could cost.

## Still open

- The AI's SQL can still be slow on purpose for up to 8 seconds, up to 6 times a question. With
  20 questions a day that is at most 16 minutes of one database connection, which the database
  can bear; raising the daily limit a lot would mean revisiting this.
