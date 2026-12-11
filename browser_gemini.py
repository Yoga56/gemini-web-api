"""Drives the real gemini.google.com page with Playwright (the page makes its own anti-bot tokens, so no reverse engineering).
Cookies come from your Chrome profile (GEMINI_BROWSER=chrome|safari|firefox|edge) and live only in this process."""
import asyncio, os, time
import browser_cookie3
from playwright.async_api import async_playwright

URL = "https://gemini.google.com/app"
# last reply -> markdown-ish text + whether Gemini is still writing it
READ = """() => {
  const r = [...document.querySelectorAll('model-response')].pop();
  const md = r && r.querySelector('.markdown');
  if (!md) return null;
  const conv = el => {
    let o = '';
    for (const n of el.childNodes) {
      if (n.nodeType === 3) { o += n.textContent; continue; }
      if (n.nodeType !== 1) continue;
      const t = n.tagName.toLowerCase();
      if (t === 'button' || n.getAttribute('role') === 'button' || /chip|suggest|elicitation/.test(t) || n.classList.contains('attachment-container')) continue;  // follow-up suggestions
      if (t === 'code-block') { const c = n.querySelector('code'); o += '\\n```\\n' + (c ? c.innerText : n.innerText) + '\\n```\\n'; }
      else if (t === 'ul' || t === 'ol') { let i = 0; for (const li of n.children) o += (t === 'ol' ? ++i + '. ' : '- ') + conv(li).trim() + '\\n'; o += '\\n'; }
      else if (/^h[1-6]$/.test(t)) o += '#'.repeat(+t[1]) + ' ' + conv(n).trim() + '\\n\\n';
      else if (t === 'p') o += conv(n) + '\\n\\n';
      else if (t === 'br') o += '\\n';
      else if (t === 'table') o += n.innerText + '\\n\\n';
      else if (t === 'strong' || t === 'b') o += '**' + conv(n) + '**';
      else if (t === 'code') o += '`' + n.innerText + '`';
      else o += conv(n);
    }
    return o;
  };
  return {text: conv(md).trim(), busy: md.getAttribute('aria-busy') === 'true'};
}"""


class SignedOut(RuntimeError):
    pass


class GeminiPage:
    async def start(self):
        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(channel="chrome", headless=True,
                                                     args=["--disable-blink-features=AutomationControlled"])
        self.ctx = None
        await self._login()

    async def _login(self):
        """(re)read the Chrome login and start a fresh browser context with it"""
        jar = await asyncio.to_thread(lambda: getattr(browser_cookie3, os.environ.get("GEMINI_BROWSER", "chrome"))(domain_name="google.com"))
        if self.ctx:
            await self.ctx.close()
        self.ctx = await self.browser.new_context(viewport={"width": 1280, "height": 900})
        for c in jar:
            try:
                await self.ctx.add_cookies([dict(name=c.name, value=c.value, domain=c.domain, path=c.path or "/",
                                                 secure=bool(c.secure), expires=int(c.expires) if c.expires else -1)])
            except Exception:
                pass  # a few cookie flavours Playwright refuses; the login ones load fine

    async def ask(self, prompt, timeout=420):
        """yields the growing reply text (full snapshot each time); last one is the final answer.
        If Gemini says signed out (Google replaced the session), re-read Chrome's cookies and retry once."""
        try:
            async for snap in self._ask(prompt, timeout):
                yield snap
        except SignedOut:
            await self._login()
            async for snap in self._ask(prompt, timeout):
                yield snap

    async def _ask(self, prompt, timeout):
        page = await self.ctx.new_page()  # new page = new chat, so requests never see each other's history
        try:
            await page.goto(URL, wait_until="domcontentloaded", timeout=60000)  # the full "load" event can hang on slow trackers; we only need the textbox
            box = page.get_by_role("textbox").first
            await box.wait_for(timeout=30000)
            if await page.get_by_role("link", name="Sign in").count():
                raise SignedOut("Gemini shows signed out even after re-reading Chrome: sign in to gemini.google.com in Chrome")
            # the box shows up before the page can send: retry until our message appears in the chat
            for _ in range(15):
                if not (await box.inner_text()).strip():
                    await box.click()
                    await page.keyboard.insert_text(prompt)
                await box.press("Enter")
                await asyncio.sleep(2)
                if await page.locator("user-query, model-response").count():
                    break
            else:
                raise RuntimeError("Gemini page did not accept the prompt")
            last, quiet, t0 = "", 0, time.time()
            while time.time() - t0 < timeout:
                await asyncio.sleep(0.3)
                r = await page.evaluate(READ)
                if not r or not r["text"]:
                    continue
                if r["text"] != last:
                    last, quiet = r["text"], 0
                    yield last
                else:
                    quiet += 1
                if not r["busy"] and quiet >= 3:
                    return
            raise TimeoutError(f"no finished answer after {timeout}s" + (" (partial text was streamed)" if last else ""))
        finally:
            try:
                await asyncio.wait_for(page.close(), 10)  # a dead browser can hang here too
            except Exception:
                pass

    async def restart(self):
        try:
            await asyncio.wait_for(self.close(), 15)
        except Exception:
            pass
        await self.start()

    async def close(self):
        await self.browser.close()
        await self.pw.stop()
