"""Comprobación automática de las páginas del repo.

Errores (hacen fallar la comprobación):
  - errores de JavaScript en la página
  - desborde horizontal en móvil (390 px) o escritorio (1280 px)
  - archivos o enlaces internos que no existen (404)
Avisos (se muestran, pero no hacen fallar):
  - botones o campos táctiles de menos de 44 px en móvil
  - textos de menos de 11 px en móvil

Uso: python check_pages.py http://localhost:8000 pagina1.html pagina2.html ...
"""
import asyncio, os, sys
from urllib.parse import urljoin, urlparse
from playwright.async_api import async_playwright

BASE = sys.argv[1].rstrip('/') + '/'
PAGES = sys.argv[2:]

VIEWS = {
    'móvil': dict(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, device_scale_factor=2),
    'escritorio': dict(viewport={'width': 1280, 'height': 800}),
}

OVERFLOW_JS = """() => {
  const w = document.documentElement.clientWidth;
  return Math.max(document.documentElement.scrollWidth, document.body ? document.body.scrollWidth : 0) - w;
}"""

LINKS_JS = """() => [...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href'))"""

SMALL_JS = """() => {
  const out = [];
  for (const e of document.querySelectorAll('button,a[href],input:not([type=hidden]),select,[role=button]')) {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    if (s.display === 'none' || s.visibility === 'hidden' || !r.width || !r.height) continue;
    if (r.right <= 0 || r.bottom <= 0) continue;
    let hid = false; for (let x = e; x; x = x.parentElement) if (getComputedStyle(x).opacity === '0') { hid = true; break; }
    if (hid) continue;                                                   // dentro de un panel invisible                        // fuera de pantalla (p. ej. «saltar al contenido»)
    if (e.tagName === 'A' && s.display === 'inline') continue;          // enlaces dentro de un texto: exentos
    if (e.type === 'range' || e.type === 'checkbox' || e.type === 'radio') continue;
    // área real de pulsación, contando un ::after ampliado
    const a = getComputedStyle(e, '::after');
    let w = r.width, h = r.height;
    if (a.content !== 'none' && a.position === 'absolute') {
      const t = -parseFloat(a.top) || 0, l = -parseFloat(a.left) || 0;
      w += 2 * Math.max(0, l); h += 2 * Math.max(0, t);
    }
    if (w < 44 || h < 44) {
      const name = e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') +
        (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\\s+/)[0] : '');
      out.push(name + ' ' + Math.round(w) + '×' + Math.round(h));
    }
  }
  return [...new Set(out)];
}"""

TINY_JS = """() => {
  const m = new Map();
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) {
    const n = w.currentNode; if (!n.textContent.trim()) continue;
    const p = n.parentElement; if (!p || p.closest('svg')) continue;
    const s = getComputedStyle(p);
    if (s.display === 'none' || s.visibility === 'hidden' || !p.getBoundingClientRect().width) continue;
    const fs = parseFloat(s.fontSize);
    if (fs > 0 && fs < 11) {
      const k = p.tagName.toLowerCase() + (typeof p.className === 'string' && p.className.trim() ? '.' + p.className.trim().split(/\\s+/)[0] : '') + ' ' + fs.toFixed(1) + 'px';
      m.set(k, (m.get(k) || 0) + 1);
    }
  }
  return [...m].map(([k, v]) => k + ' (' + v + ')');
}"""


def is_local(url):
    return url.startswith(BASE)


async def check(browser, page_path):
    errors, warnings = [], []
    url = BASE + page_path
    for view, opts in VIEWS.items():
        ctx = await browser.new_context(**opts)
        pg = await ctx.new_page()
        js_errors, missing = [], set()
        pg.on('pageerror', lambda e: js_errors.append(str(e).split('\n')[0]))
        pg.on('response', lambda r: missing.add(r.url[len(BASE):]) if is_local(r.url) and r.status >= 400 else None)
        await pg.goto(url, wait_until='load')
        await pg.wait_for_timeout(1500)

        for e in dict.fromkeys(js_errors):
            errors.append(f'[{view}] error de JavaScript: {e}')
        over = await pg.evaluate(OVERFLOW_JS)
        if over > 1:
            errors.append(f'[{view}] desborde horizontal de {over} px')
        if view == 'móvil':
            for m in sorted(missing):
                errors.append(f'archivo que no existe: {m}')
            for s in await pg.evaluate(SMALL_JS):
                warnings.append(f'objetivo táctil pequeño: {s}')
            for t in await pg.evaluate(TINY_JS):
                warnings.append(f'texto de menos de 11 px: {t}')
            # enlaces internos a otras páginas del repo
            for href in await pg.evaluate(LINKS_JS):
                if not href or href.startswith(('#', 'mailto:', 'tel:', 'javascript:', 'data:')):
                    continue
                target = urljoin(url, href).split('#')[0].split('?')[0]
                if not is_local(target) or target in checked_links:
                    continue
                checked_links.add(target)
                r = await ctx.request.get(target)
                if r.status >= 400:
                    errors.append(f'enlace roto: {href}')
        await ctx.close()
    return errors, warnings


checked_links = set()


async def main():
    total = 0
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=os.environ.get("CHROME_PATH") or None, args=["--no-sandbox"] + ['--use-gl=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'])
        for page_path in PAGES:
            errors, warnings = await check(browser, page_path)
            total += len(errors)
            print(f'\n== {page_path}: {len(errors)} errores, {len(warnings)} avisos')
            for e in errors:
                print('  ✗', e)
                print(f'::error file={page_path}::{e}')
            for w in warnings:
                print('  ·', w)
                print(f'::warning file={page_path}::{w}')
        await browser.close()
    print(f'\nTotal: {total} errores en {len(PAGES)} páginas')
    sys.exit(1 if total else 0)


asyncio.run(main())
