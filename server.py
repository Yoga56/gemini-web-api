# Run: SERVER_API_KEY=... .venv/bin/uvicorn server:app --port 8000   (needs Chrome logged in to gemini.google.com)
# Backend = a headless Chrome on the real Gemini page (browser_gemini.py); the model is whatever your account has selected there.
import asyncio, json, os, re, time
from fastapi import FastAPI, Header, Request
from fastapi.responses import StreamingResponse, JSONResponse
from browser_gemini import GeminiPage

MODELS = json.load(open("models.json")) if os.path.exists("models.json") else {}  # names only; the page picks the model
API_KEY = os.environ["SERVER_API_KEY"]  # required: anyone with this URL + key spends your Gemini session
app = FastAPI()


@app.middleware("http")
async def squash_slashes(request: Request, call_next):
    # SAP communication arrangements send "//v1/..." (path "/" + prefix "/v1")
    request.scope["path"] = re.sub("/{2,}", "/", request.scope["path"])
    return await call_next(request)
gem = GeminiPage()
LIMIT = 480  # seconds per request, above browser_gemini's own 420s answer timeout
lock = asyncio.Lock()  # shortcut: one request at a time (one browser), upgrade if you need concurrency

@app.on_event("startup")
async def _start():
    await gem.start()

@app.on_event("shutdown")
async def _stop():
    await gem.close()

async def answer(prompt):
    """final text, or raises"""
    text = ""
    try:
        async with asyncio.timeout(LIMIT):  # a hung browser would hold the lock forever and stall every request
            async for text in gem.ask(prompt):
                pass
    except TimeoutError:
        await gem.restart()
        raise RuntimeError(f"no answer within {LIMIT}s, browser restarted")
    if not text:
        raise RuntimeError("empty answer")
    return text

@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": n, "object": "model"} for n in ["gemini-web", *MODELS]]}

@app.post("/v1/chat/completions")
@app.post("/api/v3/chat/completions")  # BytePlus-style path, so the SAP BYTEPLUS vendor type works unchanged
async def chat(req: dict, authorization: str = Header(None)):
    if authorization != f"Bearer {API_KEY}":
        return JSONResponse({"error": {"message": "unauthorized"}}, status_code=401)
    def txt(c):  # content may be a string or a list of parts
        return c if isinstance(c, str) else "".join(p.get("text", "") for p in c)
    prompt = "\n".join(f"{m['role']}: {txt(m['content'])}" for m in req["messages"])
    if req.get("response_format", {}).get("type") == "json_object":  # shortcut: prompt-only JSON mode, no schema enforcement
        prompt += "\nReply with valid JSON only, no code fences."
    name = req.get("model")
    base = {"id": f"chatcmpl-{int(time.time()*1000)}", "created": int(time.time()), "model": name or "gemini-web"}
    chunk = lambda delta, fin=None: "data: " + json.dumps({**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}) + "\n\n"
    if req.get("stream"):
        async def sse():
            async with lock:
                try:
                    yield chunk({"role": "assistant", "content": ""})
                    prev = ""
                    async for snap in gem.ask(prompt):
                        if snap.startswith(prev) and len(snap) > len(prev):  # shortcut: only appended text is streamed, rewrites are dropped
                            yield chunk({"content": snap[len(prev):]})
                            prev = snap
                    yield chunk({}, "stop")
                except Exception as e:
                    yield chunk({"content": f"[error: {e}]"}, "stop")
                yield "data: [DONE]\n\n"
        return StreamingResponse(sse(), media_type="text/event-stream")
    async with lock:
        try:
            text = await answer(prompt)
        except Exception as e:
            return JSONResponse({"error": {"message": str(e)}}, status_code=502)
    return {**base, "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


# Native Gemini format, same as the SAP GEMINI vendor: host = tunnel, path prefix /v1beta, key in x-goog-api-key
@app.post("/v1beta/models/{name}:generateContent")
async def gemini_native(name: str, req: dict, x_goog_api_key: str = Header(None)):
    if x_goog_api_key != API_KEY:
        return JSONResponse({"error": {"code": 400, "message": "API key not valid", "status": "INVALID_ARGUMENT"}}, status_code=400)
    parts = lambda c: "".join(p.get("text", "") for p in c.get("parts", []))
    lines = [f"system: {parts(req['systemInstruction'])}"] if req.get("systemInstruction") else []
    lines += [f"{'assistant' if c.get('role') == 'model' else 'user'}: {parts(c)}" for c in req["contents"]]
    if req.get("generationConfig", {}).get("responseMimeType") == "application/json":  # shortcut: no responseSchema enforcement, prompt-only
        lines.append("Reply with valid JSON only, no code fences.")
    async with lock:
        try:
            text = await answer("\n".join(lines))
        except Exception as e:
            return JSONResponse({"error": {"code": 502, "message": str(e), "status": "UNAVAILABLE"}}, status_code=502)
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}]}
