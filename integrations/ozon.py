import ssl

import aiohttp
import certifi

from core import config

BASE_URL = 'https://api-seller.ozon.ru'
PAGE_SIZE = 100
PERSONAL_CHATS = {'BUYER_SELLER', 'SELLER_SUPPORT'}


class OzonNotifications:
    async def channels(self, session: aiohttp.ClientSession) -> dict[str, int]:
        found, cursor = {}, ''
        while True:
            page = await self._post(session, '/v3/chat/list', {
                'filter': {'chat_status': 'ALL', 'unread_only': False}, 'limit': PAGE_SIZE, 'cursor': cursor})
            for item in page.get('chats') or []:
                if item['chat']['chat_type'].upper() not in PERSONAL_CHATS:
                    found[item['chat']['chat_id']] = int(item.get('last_message_id') or 0)
            previous, cursor = cursor, page.get('cursor') or ''
            if not page.get('has_next') or cursor in ('', previous):
                break
        if not found:
            raise RuntimeError('OZON не отдал ни одного канала уведомлений')
        return found

    async def messages_after(self, session: aiohttp.ClientSession, chat_id: str, after: int) -> list[dict]:
        fresh, start = [], None
        while True:
            body = {'chat_id': chat_id, 'direction': 'Backward', 'limit': PAGE_SIZE}
            if start:
                body['from_message_id'] = start
            page = await self._post(session, '/v3/chat/history', body)
            messages = page.get('messages') or []
            fresh += [message for message in messages if int(message['message_id']) > after]
            oldest = min((int(message['message_id']) for message in messages), default=0)
            if not page.get('has_next') or oldest <= after or oldest == start:
                break
            start = oldest
        unique = {int(message['message_id']): message for message in fresh}
        return [unique[number] for number in sorted(unique)]

    async def _post(self, session: aiohttp.ClientSession, path: str, body: dict) -> dict:
        headers = {'Client-Id': config.OZON_CLIENT_ID, 'Api-Key': config.OZON_API_KEY}
        context = ssl.create_default_context(cafile=certifi.where())
        async with session.post(BASE_URL + path, json=body, headers=headers, ssl=context) as response:
            if response.status >= 500:
                raise RuntimeError(f'OZON был недоступен, ошибка {response.status}. Бот попробует снова через 10 минут.')
            if response.status >= 400:
                answer = (await response.text()).strip()
                details = 'без пояснений' if answer.startswith('<') else answer[:200]
                raise RuntimeError(f'OZON отклонил запрос {path}, ошибка {response.status}: {details}')
            return await response.json()
