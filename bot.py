import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

SEARCH_URL = os.environ["SEARCH_URL"].strip()
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"].strip()
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"].strip()

SEEN_FILE = Path("seen.json")
MAX_NEW_PER_RUN = int(os.getenv("MAX_NEW_PER_RUN", "10"))

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
}

def load_seen() -> set[str]:
    if not SEEN_FILE.exists():
        return set()
    try:
        return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return set()

def save_seen(items: set[str]) -> None:
    # Keep the file reasonably small.
    SEEN_FILE.write_text(
        json.dumps(sorted(items)[-3000:], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

def telegram_send(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text,
            "disable_web_page_preview": False,
        },
        timeout=30,
    )
    response.raise_for_status()

def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()

def extract_listings(html: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, dict[str, str]] = {}

    # Immowelt listing URLs commonly contain /expose/ or /expose2/.
    for a in soup.select("a[href]"):
        href = a.get("href", "")
        if "/expose/" not in href and "/expose2/" not in href:
            continue

        url = urljoin(SEARCH_URL, href.split("?")[0])
        container = a.find_parent(["article", "li", "div"])
        text = clean(container.get_text(" ", strip=True) if container else a.get_text(" ", strip=True))
        title = clean(a.get_text(" ", strip=True))

        if not title:
            title = text[:160] if text else "Нове оголошення"
        if len(title) > 180:
            title = title[:177] + "..."

        found[url] = {"url": url, "title": title}

    # Fallback: search raw HTML for expose URLs if markup changes.
    if not found:
        patterns = [
            r'https?://(?:www\.)?immowelt\.de/expose2?/[A-Za-z0-9_-]+',
            r'["\'](/expose2?/[A-Za-z0-9_-]+)',
        ]
        for pattern in patterns:
            for match in re.findall(pattern, html):
                url = urljoin(SEARCH_URL, match)
                found[url] = {"url": url, "title": "Нове оголошення Immowelt"}

    return list(found.values())

def main() -> None:
    response = requests.get(SEARCH_URL, headers=HEADERS, timeout=45)
    response.raise_for_status()

    listings = extract_listings(response.text)
    if not listings:
        raise RuntimeError(
            "Оголошень не знайдено. Сайт міг змінити розмітку або заблокувати запит."
        )

    seen = load_seen()
    current_urls = {item["url"] for item in listings}

    # First run initializes storage without flooding Telegram.
    if not seen:
        save_seen(current_urls)
        telegram_send(
            f"✅ Бот запущено. Знайдено {len(current_urls)} поточних оголошень. "
            "Надалі надсилатиму лише нові."
        )
        return

    new_items = [item for item in listings if item["url"] not in seen]
    for item in reversed(new_items[:MAX_NEW_PER_RUN]):
        telegram_send(f"🏠 {item['title']}\n{item['url']}")
        time.sleep(1)

    save_seen(seen | current_urls)
    print(f"Found: {len(listings)}; new: {len(new_items)}")

if __name__ == "__main__":
    main()
