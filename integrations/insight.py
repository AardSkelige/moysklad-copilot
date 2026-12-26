import aiohttp

from core import config
from core.logger import logger

TIMEOUT = aiohttp.ClientTimeout(total=10)


async def allowed(scenario: str) -> bool:
    answer = await _post(f'{scenario}/start/', {})
    return answer.get('enabled') is not False


async def report(scenario: str, found: int, error: str = '') -> None:
    await _post(f'{scenario}/finish/', {'found': found, 'error': error[:2000]})


async def _post(path: str, body: dict) -> dict:
    if not (config.INSIGHT_REPORT_URL and config.INSIGHT_REPORT_KEY):
        return {}
    url = f'{config.INSIGHT_REPORT_URL.rstrip("/")}/api/integrations/bot/{path}'
    try:
        async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
            async with session.post(url, json=body, headers={'X-Starpony-Key': config.INSIGHT_REPORT_KEY}) as response:
                response.raise_for_status()
                answer = await response.json()
                return answer if isinstance(answer, dict) else {}
    except Exception as failure:
        logger.warning(f'[insight] {path}: {type(failure).__name__}: {failure}')
        return {}
