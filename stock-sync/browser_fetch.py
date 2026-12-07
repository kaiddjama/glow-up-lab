"""Real-browser reader for Amazon.ae pages, used by amazon_sync.py when FETCHER=browser.

Starts headless Chromium (Playwright), sets the delivery location to a UAE city (default Dubai) like a visitor
would in the "Deliver to" pop-up, and returns the HTML of product pages. The location is checked before
reading starts and again every CHECK_EVERY pages: if the page no longer shows the city, the address is set again
once and the page read again; if the city still does not show, reading stops (LocationLost) so no delivery date
from another location is ever used.

Settings (environment): BROWSER_CITY (default Dubai), BROWSER_DISTRICT (default Ras Al Khor), BROWSER_HEADLESS=0 for a visible window,
BROWSER_PROFILE (folder that keeps cookies between runs; default: a fresh profile each run), BROWSER_DEBUG=1.
"""
import os
import random
import re
import time

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0.0.0 Safari/537.36")
HOME = "https://www.amazon.ae/?language=en_AE"
LOCATION_LINK = "#nav-global-location-popover-link"
LOCATION_TEXT = "#glow-ingress-line2"
BUYBOX_LOCATION = "#contextualIngressPtLabel_deliveryShortLine"  # "Deliver to Dubai, Ras Al Khor" inside the buy box
CHECK_EVERY = 25


class LocationLost(RuntimeError):
    pass


class Captcha(RuntimeError):
    pass


def debug(*a):
    if os.environ.get("BROWSER_DEBUG") == "1":
        print("[browser]", *a, flush=True)


class BrowserReader:
    def __init__(self):
        self.city = os.environ.get("BROWSER_CITY", "Dubai")
        self.pw = self.ctx = self.page = None
        self.count = 0
        self.last_status = None
        self.city_picked = False

    def start(self):
        from playwright.sync_api import sync_playwright  # imported here: the HTTP-only sync does not need it
        self.pw = sync_playwright().start()
        opts = dict(headless=os.environ.get("BROWSER_HEADLESS", "1") != "0", args=["--lang=en-AE"])
        ctx_opts = dict(user_agent=UA, locale="en-AE", timezone_id="Asia/Dubai",
                        viewport={"width": 1366, "height": 900}, extra_http_headers={"Accept-Language": "en-AE,en;q=0.9"})
        profile = os.environ.get("BROWSER_PROFILE")
        if profile:
            self.ctx = self.pw.chromium.launch_persistent_context(profile, **opts, **ctx_opts)
        else:
            self.ctx = self.pw.chromium.launch(**opts).new_context(**ctx_opts)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(20000)
        self.set_location()
        # Only the page text is needed: do not download pictures, video or fonts (less load on Amazon, faster pages).
        self.page.route("**/*", lambda route: route.abort()
                        if route.request.resource_type in ("image", "media", "font") else route.continue_())
        return self

    def close(self):
        for c in (self.ctx, self.pw):
            try:
                c and (c.close() if hasattr(c, "close") else c.stop())
            except Exception:
                pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.close()

    # -- location ---------------------------------------------------------------------------------------
    def location_text(self):
        try:
            return re.sub(r"\s+", " ", self.page.inner_text(LOCATION_TEXT, timeout=5000)).strip()
        except Exception:
            return ""

    def location_ok(self):
        return self.city.lower() in self.location_text().lower()

    def buybox_city_ok(self):
        """The buy box itself says where it delivers: the line the delivery date of the page goes with."""
        try:
            return self.city.lower() in self.page.inner_text(BUYBOX_LOCATION, timeout=3000).lower()
        except Exception:
            return False

    def _captcha(self):
        """True for a real CAPTCHA (characters to type)."""
        return self.page.locator("#captchacharacters").count() > 0

    def _clear_gate(self):
        """Amazon sometimes shows a 'Click the button below to continue shopping' page; a visitor just presses it."""
        p = self.page
        for _ in range(2):
            if self._captcha() or p.locator("form[action*='validateCaptcha']").count() == 0:
                return
            debug("continue-shopping page, pressing the button")
            try:
                p.click("form[action*='validateCaptcha'] button, form[action*='validateCaptcha'] input[type=submit]", timeout=5000)
            except Exception:
                return
            p.wait_for_load_state("domcontentloaded")
            p.wait_for_timeout(2500)

    def set_location(self):
        """Choose the UAE city in the Deliver-to pop-up. Raises LocationLost when it cannot be confirmed."""
        p = self.page
        p.goto(HOME, wait_until="domcontentloaded")
        p.wait_for_timeout(2500)
        self._clear_gate()
        debug("home title:", p.title(), "| location:", self.location_text(), "| html size:", len(p.content()))
        if self._captcha():
            debug("page text:", re.sub(r"\s+", " ", p.inner_text("body"))[:300])
            raise Captcha("captcha on the home page")
        if self.location_ok():
            return
        p.click(LOCATION_LINK)
        try:
            p.wait_for_selector("#GLUXCityWithDistrictCityInput", state="visible", timeout=10000)
        except Exception:
            import pathlib
            out = pathlib.Path("out"); out.mkdir(exist_ok=True)
            n = len(list(out.glob("diag-*.png")))
            p.screenshot(path=str(out / f"diag-{n}.png"), full_page=False)
            (out / f"diag-{n}.html").write_text(p.content())
            print("DIAG title:", p.title(), "| url:", p.url, "| location:", self.location_text())
            print("DIAG GLUX:", p.evaluate("() => [...document.querySelectorAll('[id^=GLUX]')].map(e => e.id + (e.offsetParent ? '' : '(h)'))"))
            print("DIAG popover:", re.sub(r"\s+", " ", p.evaluate("() => { const d = document.querySelector('.a-popover'); return d ? d.innerText : 'none'; }"))[:600])
            print("DIAG body:", re.sub(r"\s+", " ", p.inner_text("body"))[:400])
            raise
        self._fill_city_and_district()
        p.wait_for_timeout(2500)
        for sel in ("#GLUXConfirmClose", "input#GLUXConfirmClose", "button:has-text('Continue')"):  # success dialog
            try:
                p.click(sel, timeout=3000)
                debug("clicked", sel)
                break
            except Exception:
                continue
        p.wait_for_timeout(2500)
        p.goto(HOME, wait_until="domcontentloaded")
        self._clear_gate()
        p.wait_for_timeout(2000)
        debug("location after change:", self.location_text())
        if not self.location_ok():
            raise LocationLost(f"delivery location is '{self.location_text()}', not {self.city}")

    def _suggestions(self, list_id):
        items = self.page.locator(f"#{list_id} li:visible")
        return items, [items.nth(i).inner_text().strip() for i in range(min(items.count(), 30))]

    def _fill_city_and_district(self):
        """The pop-up has two autocomplete boxes (city, then district) and an Apply button."""
        p = self.page
        p.click("#GLUXCityWithDistrictCityInput")
        p.keyboard.type(self.city, delay=90)
        p.wait_for_timeout(2000)
        items, texts = self._suggestions("GLUXCityWithDistrictCityList")
        debug("city suggestions:", texts)
        idx = next((i for i, t in enumerate(texts) if self.city.lower() in t.lower()), None)
        if idx is None:
            raise LocationLost(f"no {self.city} suggestion in the Deliver-to pop-up: {texts}")
        items.nth(idx).click()
        p.wait_for_timeout(1500)
        district = os.environ.get("BROWSER_DISTRICT", "Ras Al Khor")  # Hoodo's delivery area (2 Nov); set BROWSER_DISTRICT to another district to override
        box = p.locator("#GLUXCityWithDistrict_DistrictInput")
        if box.is_visible():
            box.click()
            if district:
                p.keyboard.type(district, delay=90)
            p.wait_for_timeout(2000)
            items, texts = self._suggestions("GLUXCityWithDistrict_DistrictList")
            debug("district suggestions:", texts[:15])
            if texts:
                items.nth(0).click()
                p.wait_for_timeout(1000)
        debug("pop-up inputs:", p.evaluate("() => [...document.querySelectorAll('#GLUXSpecifyLocationDiv input')].map(i => i.id + '=' + i.value)"))
        p.click("#GLUXCityWithDistrictApplyButton, #GLUXCityWithDistrictApplyButtonLabel")
        self.city_picked = True

    # -- reading ----------------------------------------------------------------------------------------
    def get(self, url):
        """HTML of a page. Raises LocationLost if the delivery location is no longer the chosen city."""
        self.count += 1
        self._load(url)
        if self.count % CHECK_EVERY == 0 and "/dp/" in url and not self.location_ok():
            # The header no longer shows the city. One odd header must not stop a whole reader (11 Nov: a reader stopped
            # after 24 of 163 pages on a header that said "Update location"). If the buy box still says it delivers to
            # the city, the page is good. Otherwise the address is set again, like at the start, and the page is read
            # again; reading stops only if the city still does not show.
            seen = self.location_text()
            if not self.buybox_city_ok():
                debug("location check failed:", seen, "| setting the address again")
                self.set_location()  # raises LocationLost when the city cannot be confirmed
                self._load(url)
                if not (self.location_ok() or self.buybox_city_ok()):
                    raise LocationLost(f"delivery location changed to '{seen}'")
        return self.page.content()

    def get_offers(self, url):
        """HTML of the "all buying options" list of a product: the list a visitor opens with "See All Buying Options"
        when the page has no featured offer. Same session, so the same delivery address."""
        p = self.page
        p.goto(url, wait_until="domcontentloaded")
        self._clear_gate()
        try:
            p.wait_for_selector("#aod-offer, #aod-pinned-offer, form[action*='validateCaptcha']", timeout=10000)
        except Exception:
            pass
        p.wait_for_timeout(int(random.uniform(600, 1200)))
        return p.content()

    def _load(self, url):
        p = self.page
        resp = p.goto(url, wait_until="domcontentloaded")
        self.last_status = resp.status if resp else None  # 404 = the listing was removed (see amazon_sync.parse)
        self._clear_gate()
        try:
            p.wait_for_selector("#productTitle, form[action*='validateCaptcha']", timeout=15000)
        except Exception:
            pass
        p.wait_for_timeout(int(random.uniform(800, 1800)))  # lets the buy box and delivery block render
