# gemini-web-api

Use your own Gemini web login (including Gemini Plus/Pro) as a local, OpenAI-compatible API.
A headless Chrome opens the real gemini.google.com page with the cookies from your Chrome profile, types your prompt and reads the reply.

> **Unofficial.** Not affiliated with Google. Automating the Gemini web app may break Google's terms of service and can stop working
> whenever the page changes. Use it for personal experiments, at your own risk.

## Credits

This project started on [HanaokaYuzu/Gemini-API](https://github.com/HanaokaYuzu/Gemini-API), the reverse-engineered Python wrapper
for the Gemini web app. Thanks to HanaokaYuzu and its contributors. When the web app changed
([#374](https://github.com/HanaokaYuzu/Gemini-API/issues/374), [#385](https://github.com/HanaokaYuzu/Gemini-API/pull/385)),
this project switched to driving a real browser, so it no longer depends on that library.

## Setup

Needs Python 3.10+, Google Chrome, and Chrome signed in to https://gemini.google.com.

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

```bash
SERVER_API_KEY="$(openssl rand -hex 24)"; echo "$SERVER_API_KEY"; SERVER_API_KEY="$SERVER_API_KEY" .venv/bin/uvicorn server:app --port 8000
```

On macOS, allow the Keychain prompt so the Chrome cookies can be read. For another browser set `GEMINI_BROWSER=safari|firefox|edge`
(a Chrome install is still needed to run the page).

## Endpoints

| Path | Format | Auth header |
|---|---|---|
| `GET /v1/models` | OpenAI | none |
| `POST /v1/chat/completions` (also `/api/v3/chat/completions`) | OpenAI, streaming supported | `Authorization: Bearer <key>` |
| `POST /v1beta/models/{model}:generateContent` | native Gemini | `x-goog-api-key: <key>` |

```bash
curl http://localhost:8000/v1/chat/completions -H "Authorization: Bearer YOUR_KEY" -H "Content-Type: application/json" -d '{"messages":[{"role":"user","content":"say hi"}]}'
```

A Postman collection is in `postman_collection.json` (set the `apiKey` variable).

## Limits

- One request at a time; an answer typically takes 10 to 60 seconds.
- The model name is only a label: the page uses whatever model your account has selected.
- Only text is sent. `temperature`, `max_tokens`, schemas and attachments are ignored; JSON mode is just a prompt hint.
- Token usage is always reported as 0.

## Security

Anyone who has the server address and the key can use your Gemini account's quota. The server reads your google.com cookies and keeps
them in memory only. If you expose it through a tunnel, use a long random key and never commit it.

## License

[MIT](LICENSE)
