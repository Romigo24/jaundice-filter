import logging
from aiohttp import web
from functools import partial


logger = logging.getLogger('article-analyzer')


MAX_URLS_PER_REQUEST = 10


async def handle_analysis(request, process_articles_func):
    """Обрабатывает запрос на анализ статей."""
    urls_param = request.query.get('urls', '').strip()

    if not urls_param:
        return web.json_response(
            {'error': 'Не указан параметр urls'}, 
            status=400
        )

    urls = [url.strip() for url in urls_param.split(',') if url.strip()]

    if not urls:
        return web.json_response(
            {'error': 'Не найдено валидных URL'}, 
            status=400
        )

    if len(urls) > MAX_URLS_PER_REQUEST:
        return web.json_response(
            {'error': f'Превышен лимит {MAX_URLS_PER_REQUEST} URL на запрос'},
            status=400
        )

    logger.info(f"Анализ {len(urls)} статей")

    try:
        results = await process_articles_func(urls)

        formatted_results = []
        for result in results:
            formatted_result = {
                "status": result['status'].value,
                "url": result['url'],
                "score": result.get('rating'),
                "words_count": result.get('words_count')
            }
            formatted_results.append(formatted_result)

        return web.json_response(formatted_results)

    except Exception as e:
        logger.error(f"Ошибка обработки запроса: {e}")
        return web.json_response(
            {'error': f'Внутренняя ошибка сервера: {str(e)}'}, 
            status=500
        )


async def handle_root(request):
    """Корневой endpoint с информацией о API."""
    return web.json_response({
        'service': 'Анализатор тональности статей',
        'endpoints': {
            '/': 'Информация о сервисе',
            '/analysis': 'Анализ статей (GET параметр: urls)'
        },
        'limits': {
            'max_urls_per_request': MAX_URLS_PER_REQUEST
        },
        'example': 'http://127.0.0.1:8080/analysis?urls=https://inosmi.ru/example1,https://inosmi.ru/example2'
    })


async def handle_health(request):
    """Конечная точка проверки работоспособности."""
    return web.json_response({'status': 'healthy'})


def create_app(process_articles_func):
    """Создает и настраивает приложение aiohttp."""
    app = web.Application()

    analysis_handler = partial(
        handle_analysis, 
        process_articles_func=process_articles_func
    )

    app.router.add_get('/', handle_root)
    app.router.add_get('/analysis', analysis_handler)
    app.router.add_get('/health', handle_health)

    return app