# -*- coding: utf-8 -*-
"""Small Selenium helpers for public career pages rendered by JavaScript."""
import os
import re
import shutil
import threading
import time


def _existing_executable(candidates):
    for candidate in candidates:
        if not candidate:
            continue
        if os.path.isabs(candidate):
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
            continue
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


def _positive_int_env(name, default, minimum=1, maximum=8):
    try:
        value = int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        value = default
    return min(maximum, max(minimum, value))


# A single catalog runner can exhaust the Chromium process/file-descriptor budget when
# several rendered portals start browsers at the same time. Keep source-level
# HTTP concurrency unchanged, but serialize browser sessions to a small pool.
_BROWSER_SLOTS = _positive_int_env("COLLECTOR_BROWSER_WORKERS", 2, maximum=4)
_BROWSER_START_RETRIES = _positive_int_env(
    "COLLECTOR_BROWSER_START_RETRIES", 3, maximum=5
)
_BROWSER_SLOT_TIMEOUT = max(
    15.0,
    float(os.environ.get("COLLECTOR_BROWSER_SLOT_TIMEOUT") or 90.0),
)
_BROWSER_SEMAPHORE = threading.BoundedSemaphore(_BROWSER_SLOTS)


def _webdriver():
    """Create a bounded, retrying headless driver for rendered career pages.

    Selenium Manager may download or select a driver for the wrong architecture
    on mixed hosted/self-hosted runners. Prefer explicitly configured/system
    binaries, while retaining Selenium Manager as a fallback for hosted CI
    environments.
    Browser sessions are limited independently from source HTTP workers so one
    unstable portal cannot exhaust the runner and make other rendered portals
    fail with the same Chrome startup error.
    """
    try:
        from selenium import webdriver
    except ImportError as error:
        raise RuntimeError("Selenium is required for this rendered careers page") from error

    last_error = None
    for attempt in range(1, _BROWSER_START_RETRIES + 1):
        acquired = _BROWSER_SEMAPHORE.acquire(timeout=_BROWSER_SLOT_TIMEOUT)
        if not acquired:
            raise RuntimeError(
                "timed out waiting for an available rendered-browser slot"
            )
        try:
            options = webdriver.ChromeOptions()
            for argument in (
                "--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                "--disable-gpu", "--disable-extensions",
                "--disable-background-networking", "--disable-notifications",
                "--window-size=1440,3000", "--lang=pt-BR",
            ):
                options.add_argument(argument)
            options.page_load_strategy = "eager"

            browser_binary = _existing_executable((
                os.environ.get("CHROME_BINARY"),
                os.environ.get("CHROMIUM_BINARY"),
                "chromium",
                "chromium-browser",
                "google-chrome",
                "google-chrome-stable",
            ))
            if browser_binary:
                options.binary_location = browser_binary

            driver_binary = _existing_executable((
                os.environ.get("CHROMEDRIVER_PATH"),
                "chromedriver",
            ))
            if driver_binary:
                from selenium.webdriver.chrome.service import Service
                driver = webdriver.Chrome(
                    service=Service(executable_path=driver_binary),
                    options=options,
                )
            else:
                driver = webdriver.Chrome(options=options)
            setattr(driver, "_collector_browser_slot", True)
            return driver
        except Exception as error:
            _BROWSER_SEMAPHORE.release()
            last_error = error
            if attempt < _BROWSER_START_RETRIES:
                time.sleep(min(8.0, 2.0 * attempt))
    raise RuntimeError(
        "Chrome session could not start after "
        f"{_BROWSER_START_RETRIES} attempts: {last_error}"
    ) from last_error


def _close_driver(driver):
    """Quit a driver and always return its bounded browser slot."""
    if driver is None:
        return
    try:
        driver.quit()
    finally:
        if getattr(driver, "_collector_browser_slot", False) is True:
            setattr(driver, "_collector_browser_slot", False)
            _BROWSER_SEMAPHORE.release()

def _visible_links(driver, href_pattern):
    rows = driver.execute_script(
        """
        const pattern = arguments[0];
        const regex = new RegExp(pattern, "i");
        const seen = new Set(), rows = [];
        for (const anchor of document.querySelectorAll("a[href]")) {
          const href = anchor.href || "";
          if (!regex.test(href) || seen.has(href)) continue;
          const text = (anchor.innerText || anchor.textContent || "")
            .replace(/\\s+/g, " ").trim();
          if (!text) continue;
          seen.add(href);
          rows.push([href, text]);
        }
        return rows;
        """,
        href_pattern,
    ) or []
    return [(str(href), str(text)) for href, text in rows]


def rendered_links(url, href_pattern, timeout=45):
    """Return unique (href, text) pairs from visible public vacancy links."""
    driver = _webdriver()
    try:
        driver.set_page_load_timeout(timeout)
        driver.get(url)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rows = _visible_links(driver, href_pattern)
            if rows:
                return rows
            time.sleep(1)
        raise RuntimeError("no public vacancy links after JavaScript rendering")
    finally:
        _close_driver(driver)


def _next_pagination_control(driver):
    """Return the next enabled pagination control from common public boards."""
    return driver.execute_script(
        r"""
        const visible = element => {
          if (!element) return false;
          const style = window.getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          return style.display !== "none" && style.visibility !== "hidden" &&
            rect.width > 0 && rect.height > 0;
        };
        const disabled = element => {
          if (!element) return true;
          const parent = element.closest("li");
          return element.disabled || element.getAttribute("aria-disabled") === "true" ||
            element.classList.contains("disabled") ||
            (parent && parent.classList.contains("disabled"));
        };
        const label = element => [
          element.getAttribute("aria-label") || "",
          element.getAttribute("title") || "",
          element.innerText || element.textContent || ""
        ].join(" ").replace(/\s+/g, " ").trim().toLowerCase();

        const explicit = [...document.querySelectorAll('a[rel="next"],button[rel="next"]')]
          .find(element => visible(element) && !disabled(element));
        if (explicit) return explicit;

        const containers = [
          ...document.querySelectorAll(
            'nav, ul.pagination, .pagination, [class*="pagination"], [aria-label*="pag"]'
          )
        ];
        const candidates = [];
        for (const container of containers) {
          for (const element of container.querySelectorAll("a,button")) {
            if (!visible(element) || disabled(element)) continue;
            const text = label(element);
            if (/pr[oó]xim|next/.test(text) || /^(>|›|»)$/.test(text)) {
              candidates.push(element);
            }
          }
        }
        if (candidates.length) return candidates[0];

        const active = document.querySelector(
          'li.active, li.page-item.active, [aria-current="page"]'
        );
        if (active) {
          let sibling = active.nextElementSibling;
          while (sibling) {
            const element = sibling.matches("a,button")
              ? sibling : sibling.querySelector("a,button");
            if (element && visible(element) && !disabled(element)) return element;
            sibling = sibling.nextElementSibling;
          }
        }
        return null;
        """
    )


def rendered_paginated_links(
    url,
    href_pattern,
    timeout=120,
    max_pages=100,
    initial_timeout=25,
    page_change_timeout=15,
):
    """Collect vacancy links across a JavaScript-rendered paginated board.

    The helper follows the board's visible "next" control instead of guessing
    query-string parameters. It stops when there is no enabled next control,
    when a page repeats, when a pagination wait expires, or when ``max_pages``
    is reached.
    """
    driver = _webdriver()
    try:
        driver.set_page_load_timeout(timeout)
        driver.get(url)
        deadline = time.monotonic() + timeout
        first_wait = max(1.0, min(float(timeout), float(initial_timeout)))
        change_wait = max(1.0, min(float(timeout), float(page_change_timeout)))
        collected = {}
        seen_pages = set()

        for page_index in range(max_pages):
            rows = []
            page_limit = first_wait if page_index == 0 else change_wait
            page_deadline = min(deadline, time.monotonic() + page_limit)
            while time.monotonic() < page_deadline:
                rows = _visible_links(driver, href_pattern)
                if rows:
                    break
                time.sleep(0.5)
            if not rows:
                if collected:
                    break
                raise RuntimeError("no public vacancy links after JavaScript rendering")

            fingerprint = tuple(sorted(href for href, _text in rows))
            if fingerprint in seen_pages:
                break
            seen_pages.add(fingerprint)
            for href, text in rows:
                collected.setdefault(href, text)

            if time.monotonic() >= deadline:
                break

            control = _next_pagination_control(driver)
            if control is None:
                break

            previous_url = driver.current_url
            driver.execute_script(
                "arguments[0].scrollIntoView({block: 'center'});", control
            )
            driver.execute_script("arguments[0].click();", control)

            changed = False
            change_deadline = min(deadline, time.monotonic() + change_wait)
            while time.monotonic() < change_deadline:
                time.sleep(0.25)
                current = _visible_links(driver, href_pattern)
                current_fingerprint = tuple(sorted(href for href, _text in current))
                if current_fingerprint and (
                    current_fingerprint != fingerprint or driver.current_url != previous_url
                ):
                    changed = True
                    break
            if not changed:
                break
        else:
            raise RuntimeError(
                f"pagination exceeded the safety limit of {max_pages} pages"
            )

        if not collected:
            raise RuntimeError("rendered pagination returned no public vacancy links")
        return list(collected.items())
    finally:
        _close_driver(driver)
