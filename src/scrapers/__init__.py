from __future__ import annotations

from src.config import AppConfig
from src.models import ThreadPost
from src.scrapers.base import BaseScraper
from src.scrapers.reddit import RedditScraper
from src.scrapers.threads import ThreadsScraper

SCRAPERS: list[BaseScraper] = [
    ThreadsScraper(),
    RedditScraper(),
]


def get_scraper(url: str) -> BaseScraper:
    for scraper in SCRAPERS:
        if scraper.can_handle(url):
            return scraper
    supported = ", ".join(s.name for s in SCRAPERS)
    raise ValueError(f"Chưa hỗ trợ link này: {url}. Hiện hỗ trợ: {supported}")


async def scrape_thread(url: str, cfg: AppConfig) -> ThreadPost:
    scraper = get_scraper(url)
    return await scraper.fetch(url, cfg)
