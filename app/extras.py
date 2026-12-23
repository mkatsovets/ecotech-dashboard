"""Optional page extras: Google Analytics, Google AdSense, cookie consent, donation button.

Everything is configured by environment variables and is OFF unless set:
  GA_ID             Google Analytics 4 measurement id, e.g. G-XXXXXXXXXX
  ADSENSE_CLIENT    AdSense publisher id, e.g. ca-pub-1234567890123456
  ADSENSE_SLOT      (optional) ad unit id of a display unit; without it AdSense auto ads are used
  CONSENT_MODE      empty = own consent banner; "google" = no banner, Google's EEA/UK consent message
  TELEGRAM_BOT_TOKEN, TELEGRAM_BOT_USERNAME  Telegram bot for new-report notifications; the button shows only when both are set
  PUBLIC_URL        public address, e.g. https://ecotech-dashboard.pp.ua (links in social cards and Telegram)
  DONATE_URL        donation jar link (default: the Monobank jar)
Google scripts are loaded only AFTER the visitor accepts them in the consent banner.
"""
from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path

DEFAULT_DONATE = "https://send.monobank.ua/jar/94zSsnX2rm"
EEA = ["AT","BE","BG","HR","CY","CZ","DK","EE","FI","FR","DE","GR","HU","IE","IT","LV","LT","LU","MT","NL","PL","PT","RO","SK","SI","ES","SE","IS","LI","NO","GB","CH"]
_GA = re.compile(r"^G-[A-Z0-9]{4,20}$")
_PUB = re.compile(r"^ca-pub-\d{10,20}$")
_SLOT = re.compile(r"^\d{6,20}$")


def _env(name: str, pattern: re.Pattern | None = None) -> str:
    v = os.environ.get(name, "").strip()
    return v if v and (pattern is None or pattern.match(v)) else ""   # a malformed id is ignored, never injected


def ads_txt() -> str:
    pub = _env("ADSENSE_CLIENT", _PUB)
    return f"google.com, pub-{pub[len('ca-pub-'):]}, DIRECT, f08c47fec0942fa0\n" if pub else ""


def extras_html() -> str:
    ga, pub, slot = _env("GA_ID", _GA), _env("ADSENSE_CLIENT", _PUB), _env("ADSENSE_SLOT", _SLOT)
    parts = [
        '<style>.xfoot{max-width:1200px;margin:24px auto;padding:0 16px;text-align:center}'
        '.xfoot .sub{margin:8px 0 0}.xad{margin:16px auto;min-height:90px;text-align:center}'
        '#consent{position:fixed;left:0;right:0;bottom:0;z-index:50;background:var(--card,#fff);color:var(--ink,#111);'
        'border-top:1px solid var(--line,#ddd);padding:12px 16px;display:none;font-size:13px;'
        'box-shadow:0 -2px 10px rgba(0,0,0,.12)}#consent .in{max-width:1200px;margin:auto;display:flex;gap:12px;'
        'align-items:center;flex-wrap:wrap}#consent p{margin:0;flex:1 1 320px}#consent button{padding:7px 14px;'
        'border-radius:8px;border:1px solid var(--line,#ccc);background:var(--card,#fff);color:inherit;cursor:pointer;font:inherit}'
        '#consent button.y{background:var(--accent,#1a7f5a);border-color:var(--accent,#1a7f5a);color:#fff}</style>',
        '<div class="xfoot">',
    ]
    if pub and slot:
        parts.append(f'<div class="xad"><ins class="adsbygoogle" style="display:block" data-ad-client="{pub}" '
                     f'data-ad-slot="{slot}" data-ad-format="auto" data-full-width-responsive="true"></ins></div>')
    parts.append('<p class="sub"><a href="/">Дашборд</a> · <a href="/about">Про проєкт</a> · <a href="/how-it-works">Методика</a> · '
                 '<a href="/faq">Питання й відповіді</a> · <a href="/privacy">Політика конфіденційності</a></p></div>')
    if (ga or pub) and os.environ.get("CONSENT_MODE", "").strip().lower() == "google":
        # Google's own consent message (AdSense -> Privacy & messaging) is shown to EEA/UK visitors only.
        # Until they answer, Google tags stay denied there; elsewhere they run at once.
        cfg = json.dumps({"ga": ga, "pub": pub, "slot": slot, "eea": EEA})
        parts.append("<script>(function(){var C=" + cfg + ";window.dataLayer=window.dataLayer||[];"
                     "window.gtag=window.gtag||function(){dataLayer.push(arguments)};"
                     "function ld(src,cb,attrs){var s=document.createElement('script');s.async=true;s.src=src;"
                     "for(var k in(attrs||{}))s.setAttribute(k,attrs[k]);if(cb)s.onload=cb;document.head.appendChild(s)}"
                     "if(C.ga){gtag('js',new Date());gtag('config',C.ga);"
                     "ld('https://www.googletagmanager.com/gtag/js?id='+C.ga)}"
                     "if(C.pub&&C.slot){try{(adsbygoogle=window.adsbygoogle||[]).push({})}catch(e){}}"
                     "})();</script>")
    elif ga or pub:
        cfg = json.dumps({"ga": ga, "pub": pub, "slot": slot})
        names = " та ".join(n for n, on in (("Google Analytics", ga), ("Google AdSense", pub)) if on)
        verb = "які зберігають" if (ga and pub) else "який зберігає"
        parts.append(f'<div id="consent"><div class="in"><p>Сайт використовує {names}, {verb} cookie. <a href="/privacy">Докладніше</a>. Дозволити?</p>'
                     '<button class="y" id="c_yes">Дозволити</button><button id="c_no">Відмовитись</button></div></div>')
        parts.append("<script>(function(){var C=" + cfg + ",K='eti_consent',v=null;"
                     "try{v=localStorage.getItem(K)}catch(e){}"
                     "function ld(src,cb,attrs){var s=document.createElement('script');s.async=true;s.src=src;"
                     "for(var k in(attrs||{}))s.setAttribute(k,attrs[k]);if(cb)s.onload=cb;document.head.appendChild(s)}"
                     "function on(){"
                     "if(C.ga){window.dataLayer=window.dataLayer||[];window.gtag=function(){dataLayer.push(arguments)};"
                     "gtag('js',new Date());gtag('config',C.ga,{anonymize_ip:true});"
                     "ld('https://www.googletagmanager.com/gtag/js?id='+C.ga)}"
                     "if(C.pub){ld('https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client='+C.pub,function(){"
                     "try{if(C.slot){(adsbygoogle=window.adsbygoogle||[]).push({})}}catch(e){}},{crossorigin:'anonymous'})}}"
                     "var b=document.getElementById('consent');"
                     "if(v==='yes')on();else if(v!=='no')b.style.display='block';"
                     "function set(x){try{localStorage.setItem(K,x)}catch(e){}b.style.display='none';if(x==='yes')on()}"
                     "document.getElementById('c_yes').onclick=function(){set('yes')};"
                     "document.getElementById('c_no').onclick=function(){set('no')}})();</script>")
    return "\n".join(parts)


def telegram_html() -> str:
    user = os.environ.get("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")
    if not (os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() and re.fullmatch(r"[A-Za-z0-9_]{4,64}", user)):
        return ""                                  # the button exists only when the bot is configured
    return (f'<a class="btn btn-primary" href="https://t.me/{user}?start=site" target="_blank" rel="noopener">'
            '🔔 Сповіщати про нові звіти</a>')


def donate_html() -> str:
    donate = os.environ.get("DONATE_URL", "").strip() or DEFAULT_DONATE
    if not donate.startswith("https://"):
        donate = DEFAULT_DONATE
    return (f'<div class="header-actions">{telegram_html()}'
            f'<a class="btn btn-support" href="{donate}" target="_blank" rel="noopener">☕ Підтримати автора</a></div>')


def head_html(base_url: str = "", title: str = "", desc: str = "", path: str = "/") -> str:
    """Head extras: the AdSense ownership tag, in Google consent mode the static AdSense script (so the
    crawler sees it in the HTML source), and the Open Graph / Twitter card tags."""
    pub = _env("ADSENSE_CLIENT", _PUB)
    ga = _env("GA_ID", _GA)
    out = [f'<meta name="google-adsense-account" content="{pub}">'] if pub else []
    if (ga or pub) and os.environ.get("CONSENT_MODE", "").strip().lower() == "google":
        out.append("<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}"
                   "gtag('consent','default',{ad_storage:'denied',analytics_storage:'denied',ad_user_data:'denied',"
                   "ad_personalization:'denied',region:" + json.dumps(EEA) + ",wait_for_update:500});</script>")
        if pub:
            out.append(f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={pub}" '
                       'crossorigin="anonymous"></script>')
    base = (os.environ.get("PUBLIC_URL", "").strip() or base_url).rstrip("/")
    title = title or "Екотек Інвест: дашборд інвестора"
    desc = desc or "Виплати, дохідність і прогноз наступного кварталу кооперативу Екотек Інвест та розрахунок для вашої частки."
    out.append(f'<meta name="description" content="{html.escape(desc, quote=True)}">')
    if base.startswith(("http://", "https://")):
        out.append(f'<link rel="canonical" href="{html.escape(base + (path if path != "/" else "/"), quote=True)}">')
        for k, v in (("og:type", "website"), ("og:site_name", "Екотек Інвест"), ("og:locale", "uk_UA"),
                     ("og:title", title), ("og:description", desc), ("og:url", base + path),
                     ("og:image", base + "/og.png"), ("og:image:width", "1200"), ("og:image:height", "630")):
            out.append(f'<meta property="{k}" content="{html.escape(v, quote=True)}">')
        for k, v in (("twitter:card", "summary_large_image"), ("twitter:title", title), ("twitter:description", desc),
                     ("twitter:image", base + "/og.png")):
            out.append(f'<meta name="{k}" content="{html.escape(v, quote=True)}">')
    return "\n".join(out)


def render_privacy(path: Path, base_url: str = "") -> str:
    from .pages import nav_html
    return (path.read_text(encoding="utf-8")
            .replace("<!--HEAD-->", head_html(base_url, "Політика конфіденційності — Екотек Інвест",
                                              "Які дані збирає дашборд Екотек Інвест, як використовуються cookie, Google Analytics і AdSense.", "/privacy"), 1)
            .replace("<!--NAV-->", nav_html("/privacy"), 1)
            .replace("<!--EXTRAS-->", extras_html(), 1))


def render_index(path: Path, base_url: str = "") -> str:
    from .pages import nav_html
    return (path.read_text(encoding="utf-8").replace("<!--HEAD-->", head_html(base_url), 1)
            .replace("<!--NAV-->", nav_html("/"), 1)
            .replace("<!--DONATE-->", donate_html(), 1)
            .replace("<!--EXTRAS-->", extras_html(), 1))
