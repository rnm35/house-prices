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
| Who a visitor is, for the 5-an-hour limit | Taken from the first address in `X-Forwarded-For`, which the visitor can write themselves: on the live site, a request with a new made-up address got a fresh hour's allowance. (The 20-a-day limit for everyone held throughout.) | **Fixed**: the entry Google's front end adds is used, counted from the end of the list; `Ai:ProxyHops` allows for a load balancer in front. Only the number of entries is logged, to check this against real traffic without keeping addresses. Checked on the live site (see below) |
| Text from the AI on the page | Answers and quotes are shown as text by React; nothing is inserted as HTML, and links are built only from the site's own ids. | Sound |
| Pasted listings | Treated as untrusted: the model is told so, has no tools, and must answer in a fixed JSON shape; unknown flags are dropped. | Sound |
| Keys | All in Secret Manager, given to the service as settings; the Ordnance Survey key is sent as a header so it stays out of logged addresses; none reach the browser. | Sound |
| Cloud | At most 2 Cloud Run instances. The database has no open networks (only the Cloud SQL connector reaches it), requires encryption, keeps 7 backups and can't be deleted by accident. GitHub can deploy only from the main branch of this repository, without stored keys. | Sound |
| Dependencies | `dotnet list package --vulnerable` and `npm audit`: none known. | Sound |

## Checking the visitor address on the live site

After the fix was deployed (15 December 2026), six questions too short to answer were sent from
one computer: the first with no `X-Forwarded-For`, the other five each starting it with a
different made-up address. Too-short questions are turned away before they count against the
day's 20 uses, but the hourly limit still counts them.

- The sixth was refused (429), so all six counted as one visitor, whatever they claimed.
- The logs showed the header had **1 entry** with nothing sent and **2 entries** with a made-up
  address. So Cloud Run, reached directly, adds exactly one entry, the visitor's own address, at
  the end: the last entry is the visitor, not a Google proxy that everyone would share, and
  `Ai:ProxyHops` stays at 0.

Before the fix, the same test showed the hole: after five requests under one made-up address,
the next under a new made-up address was answered as a new visitor.

## Still open

- The AI's SQL can still be slow on purpose for up to 8 seconds, up to 6 times a question. With
  20 questions a day that is at most 16 minutes of one database connection, which the database
  can bear; raising the daily limit a lot would mean revisiting this.
