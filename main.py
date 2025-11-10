import asyncio
import os
import logging
from contextlib import contextmanager
from enum import Enum

import aiohttp
import anyio
import async_timeout
import pymorphy2

from adapters.exceptions import ArticleNotFound
from adapters.inosmi_ru import sanitize
from text_tools import calculate_jaundice_rate, split_by_words
from server import create_app


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger('article-analyzer')


class ProcessingStatus(Enum):
    OK = 'OK'
    FETCH_ERROR = 'FETCH_ERROR'
    PARSING_ERROR = 'PARSING_ERROR'
    TIMEOUT = 'TIMEOUT'


REQUEST_TIMEOUT = 10
ANALYSIS_TIMEOUT = 3
MAX_URLS_PER_REQUEST = 10


morph_analyzer = pymorphy2.MorphAnalyzer()
charged_words_cache = None


@contextmanager
def track_processing_time():
    """Замеряет время обработки статьи."""
    start = asyncio.get_event_loop().time()
    yield
    end = asyncio.get_event_loop().time()
    track_processing_time.duration = end - start


def load_charged_words(dict_path="charged_dict"):
    """Загружает словарь заряженных слов."""
    if not os.path.exists(dict_path):
        logger.info("Словарь не найден, используем тестовые слова")
        return ['война', 'кризис', 'конфликт']

    charged_words = set()
    for filename in os.listdir(dict_path):
        if filename.endswith('.txt'):
            file_path = os.path.join(dict_path, filename)
            try:
                with open(file_path, encoding='utf-8') as f:
                    words = [line.strip() for line in f if line.strip()]
                    charged_words.update(words)
            except Exception as e:
                logger.error(f"Ошибка чтения {filename}: {e}")

    return list(charged_words)


def create_article_result(url, status, rating=None, words_count=None, error=None):
    """Создает стандартизированный результат обработки статьи."""
    return {
        'url': url,
        'status': status,
        'rating': rating,
        'words_count': words_count,
        'error': error
    }


async def fetch_article_content(session, url):
    """Загружает контент статьи и возвращает HTML."""
    async with async_timeout.timeout(REQUEST_TIMEOUT):
        async with session.get(url, ssl=False) as response:
            response.raise_for_status()
            return await response.text()


async def process_article(session, morph, charged_words, url, results):
    """Обрабатывает одну статью и добавляет результат в список."""
    try:
        html = await fetch_article_content(session, url)

        try:
            clean_text = sanitize(html, plaintext=True)

            async with async_timeout.timeout(ANALYSIS_TIMEOUT):
                with track_processing_time():
                    words = await split_by_words(morph, clean_text)
                    score = calculate_jaundice_rate(words, charged_words)

                logger.info(f"Анализ статьи {url} занял {track_processing_time.duration:.2f} сек")

                result = create_article_result(
                    url, ProcessingStatus.OK, 
                    rating=score, 
                    words_count=len(words)
                )

        except asyncio.TimeoutError:
            result = create_article_result(
                url, ProcessingStatus.TIMEOUT,
                error=f'Анализ превысил {ANALYSIS_TIMEOUT} секунд'
            )
        except ArticleNotFound:
            result = create_article_result(
                url, ProcessingStatus.PARSING_ERROR,
                error='Сайт не поддерживается'
            )
        except Exception as e:
            result = create_article_result(
                url, ProcessingStatus.PARSING_ERROR,
                error=f'Ошибка обработки: {e}'
            )

    except asyncio.TimeoutError as e:
        result = create_article_result(
            url, ProcessingStatus.TIMEOUT,
            error=str(e)
        )
    except aiohttp.ClientError as e:
        result = create_article_result(
            url, ProcessingStatus.FETCH_ERROR,
            error=f'Ошибка загрузки: {e}'
        )
    except Exception as e:
        result = create_article_result(
            url, ProcessingStatus.FETCH_ERROR,
            error=f'Неизвестная ошибка: {e}'
        )

    results.append(result)


async def process_articles_batch(urls):
    """Параллельно обрабатывает список статей."""
    charged_words = load_charged_words()
    results = []

    async with aiohttp.ClientSession() as session:
        async with anyio.create_task_group() as tg:
            for url in urls:
                tg.start_soon(process_article,
                              session,
                              morph_analyzer,
                              charged_words,
                              url,
                              results
                )

    return results


async def main():
    """Запускает сервер."""
    app = create_app(process_articles_batch)
    runner = aiohttp.web.AppRunner(app)

    await runner.setup()
    site = aiohttp.web.TCPSite(runner, '127.0.0.1', 8080)
    await site.start()

    logger.info("Сервер запущен на http://127.0.0.1:8080")
    await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Сервер остановлен")
    except Exception as e:
        logger.error(f"Ошибка сервера: {e}")