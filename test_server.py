import asyncio
import pytest
import aiohttp

from main import process_article, ProcessingStatus
from adapters.exceptions import ArticleNotFound


class MockSession:
    """Фейковая aiohttp-сессия для тестирования."""
    def __init__(self, html: str = "<html>Test</html>", raise_error: Exception = None):
        self.html = html
        self.raise_error = raise_error

    class MockResponse:
        def __init__(self, html: str):
            self.html = html

        async def __aenter__(self): 
            return self
        async def __aexit__(self, *args): 
            pass
        async def text(self): 
            return self.html
        def raise_for_status(self): 
            pass

    def get(self, url, ssl=False):
        if self.raise_error:
            raise self.raise_error
        return self.MockResponse(self.html)


def run_process_article_test(session, monkeypatch=None, **mocks):
    """Запускает process_article с заданными параметрами."""
    results = []
    morph = object()
    charged_words = ["война", "кризис"]

    if monkeypatch and mocks:
        for target, mock in mocks.items():
            monkeypatch.setattr(f"main.{target}", mock)

    asyncio.run(process_article(session, morph, charged_words, "https://inosmi.ru/test.html", results))

    assert len(results) == 1
    return results[0]


def test_process_article_fetch_errors():
    """Тест различных ошибок скачивания статей."""
    session = MockSession(raise_error=aiohttp.ClientError("Network error"))
    result = run_process_article_test(session)
    assert result["status"] == ProcessingStatus.FETCH_ERROR
    assert "Ошибка загрузки" in result["error"]

    session = MockSession(raise_error=asyncio.TimeoutError("Download timeout"))
    result = run_process_article_test(session)
    assert result["status"] == ProcessingStatus.TIMEOUT


def test_process_article_parsing_errors(monkeypatch):
    """Тест различных ошибок парсинга статей."""
    def mock_sanitize_not_found(html, plaintext=True):
        raise ArticleNotFound()

    session = MockSession()
    result = run_process_article_test(session, monkeypatch, sanitize=mock_sanitize_not_found)
    assert result["status"] == ProcessingStatus.PARSING_ERROR
    assert "не поддерживается" in result["error"]

    def mock_sanitize_generic_error(html, plaintext=True):
        raise Exception("Parsing failed")

    session = MockSession()
    result = run_process_article_test(session, monkeypatch, sanitize=mock_sanitize_generic_error)
    assert result["status"] == ProcessingStatus.PARSING_ERROR
    assert "Ошибка обработки" in result["error"]


def test_process_article_timeouts(monkeypatch):
    """Тест различных таймаутов."""
    async def mock_fetch_success(session, url):
        return "<html>Test content</html>"

    def mock_sanitize_success(html, plaintext=True):
        return "Test content"

    async def mock_split_timeout(morph, text, yield_every=500):
        raise asyncio.TimeoutError()

    session = MockSession()
    result = run_process_article_test(
        session, monkeypatch,
        fetch_article_content=mock_fetch_success,
        sanitize=mock_sanitize_success,
        split_by_words=mock_split_timeout
    )

    assert result["status"] in [ProcessingStatus.TIMEOUT, ProcessingStatus.PARSING_ERROR]
    assert result["rating"] is None
    assert result["words_count"] is None


def test_process_article_success(monkeypatch):
    """Тест успешной обработки статьи."""
    async def mock_fetch_success(session, url):
        return "<html>Test content</html>"

    async def mock_split_success(morph, text, yield_every=500):
        return ["тест", "контент", "война"]

    def mock_calculate_rate(words, charged_words):
        return 33.33

    def mock_sanitize(html, plaintext=True):
        return "Test content война"

    session = MockSession()
    result = run_process_article_test(
        session, monkeypatch,
        fetch_article_content=mock_fetch_success,
        split_by_words=mock_split_success,
        calculate_jaundice_rate=mock_calculate_rate,
        sanitize=mock_sanitize
    )

    assert result["status"] == ProcessingStatus.OK
    assert result["rating"] == 33.33
    assert result["words_count"] == 3
    assert result["error"] is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])