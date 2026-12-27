# Setting up micro-viva

One container, one SQLite file, and one AI model that you choose. Without a model it still runs, but
only the built-in example works.

## Choose a model

Copy [.env.example](../.env.example) to `.env` and fill in one of these.

**A Gemini key.** Get one at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and set
`GEMINI_API_KEY`. That is all. Google may use what is sent on its free tier to improve its products, so
use a paid key for anything confidential.

**Any OpenAI-compatible service.** Set `MODEL_URL`, `MODEL` and `MODEL_KEY`.

**A model on your own computer.** Your documents then never leave it. With
[Ollama](https://ollama.com):

```bash
ollama pull gpt-oss:20b
```

```
MODEL_URL=http://localhost:11434/v1
MODEL=gpt-oss:20b
MODEL_TIMEOUT_S=900
MODEL_PARALLEL=1
MODEL_WINDOW=40000
```

Two things to know about that. Ollama's default context is short and it cuts long prompts without
saying so, so start it with `OLLAMA_CONTEXT_LENGTH=32768`. And if micro-viva runs in Docker, use
`http://host.docker.internal:11434/v1`, because `localhost` would mean the container.

The start page always says where documents are sent, using the address in `MODEL_URL`.

## Run it with Docker

```bash
docker compose up --build -d
```

It listens on port 8000 and keeps its data in the `data` volume.

## Run it on Render

[render.yaml](../render.yaml) is a blueprint: in Render, choose **New**, then **Blueprint**, and pick
your copy of this repository. It asks for the Gemini key. The free plan has no disk, so documents
disappear whenever the service restarts or goes to sleep. Use a paid plan and uncomment the disk to
keep them.

## Run it anywhere else

Any host that runs a Dockerfile will do. It needs to:

- send traffic to the port in `PORT` (8000 if unset)
- mount storage at `/data` that user 10001 can write to
- check `/api/health`
- run **one** instance, because the data is in one SQLite file and the hourly limits are in memory

## Before you open it to the public

**Use HTTPS.** Links are the only keys here: whoever has the link to a document can read it. Browsers
also refuse the microphone on pages without HTTPS.

**Cap the cost.** Every document and every answer calls the model. `DOCUMENTS_PER_DAY` covers all
visitors together. Set a spending limit with your model provider as well.

**Tell it about your proxy.** Behind a proxy every visitor looks the same, so they share one hourly
limit until you set `FORWARDED_ALLOW_IPS` to the proxy's address. Use `*` only if nothing can reach the
container except through the proxy, because anyone who can reach it directly could then pose as someone
else.

## What it keeps

The text of the files, the claims, the questions and the answers, for `RETENTION_DAYS` (7 unless you
change it) or until someone presses delete. The files themselves are read in memory and not stored.
Request paths are kept out of the server's logs, because they contain those links.

To back it up:

```bash
docker compose exec microviva python -c "import sqlite3; sqlite3.connect('/data/microviva.db').backup(sqlite3.connect('/data/backup.db'))"
```
