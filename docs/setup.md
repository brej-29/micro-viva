# Running micro-viva

It is one container and one SQLite file. It needs no other services and no API keys. The image is
about 270 MB, and an idle server uses about 40 MB of memory. Give it 512 MB:
with that limit, it read three copies of a project with 325,000 lines at the same time, in 15 seconds,
and memory was at about 250 MB whenever it was checked.

## Docker

```bash
docker compose up --build -d
```

It listens on port 8000 and keeps its data in the `data` volume. To change a setting, copy
[.env.example](../.env.example) to `.env`. Each one is explained there.

## Render

[render.yaml](../render.yaml) is a blueprint: in Render, choose **New**, then **Blueprint**, and pick
your copy of this repository. The free plan is fine for a look around, but it has no disk, so results
disappear whenever the service restarts. For real exams use a paid plan and uncomment the disk.

## Anywhere else

Any host that runs a Dockerfile will do. It needs to:

- send traffic to the port in `PORT` (8000 if unset)
- mount storage at `/data` that user 10001 can write to
- check `/api/health`
- run **one** instance

One instance is a real limit. The data is in one SQLite file, and the import limits are counted in
memory. A single process answers a class sitting an exam together without trouble: the tests include
36 people whose browsers all send every request more than once.

## Before you open it to the public

**Use HTTPS.** Links are the only keys here. Whoever has a viva's link can read its report, and
whoever has an exam's private link can read every result.

**Tell it about your proxy.** Imports are limited per visitor. Behind a proxy, every visitor looks the
same until you set `FORWARDED_ALLOW_IPS` to the proxy's address. Use `*` only if nothing can reach the
container except through the proxy, because anyone who can reach it directly could then pose as someone
else.

**Think before setting `GITHUB_TOKEN`.** It raises GitHub's limit for pull request imports from 60 an
hour to 5,000. Private repositories the token can see stay hidden from visitors unless you also set
`ALLOW_PRIVATE_REPOS`, which is only for servers your team alone can reach. A token with no permissions
is enough for public code.

## What it keeps

Imported code is read in memory and thrown away. What stays is the question pool, which contains the
functions it asks about, along with the project's identifiers, the answers, and the names people typed.
All of it is deleted after `RETENTION_DAYS` (30 unless you change it), or straight away with the delete
buttons. Request paths are kept out of the server's logs, because they contain those links.

To back it up:

```bash
docker compose exec microviva python -c "import sqlite3; sqlite3.connect('/data/microviva.db').backup(sqlite3.connect('/data/backup.db'))"
```
