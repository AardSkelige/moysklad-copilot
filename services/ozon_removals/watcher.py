from datetime import datetime, timedelta, timezone
from html import escape

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from core import config
from core.database import OzonChannelCursor
from core.logger import logger
from integrations import insight
from integrations.moysklad_base import new_session
from integrations.ozon import OzonNotifications
from services.ozon_removals.notices import message_for
from shared import session_scope

SCENARIO = 'bot-ozon-removals'
EVERY_MINUTES = 10
FAILURES_BEFORE_WARNING = 6
FRESH = timedelta(days=10)


class RemovalWatcher:
    def __init__(self, bot: Bot, client: OzonNotifications | None = None):
        self.bot = bot
        self.client = client or OzonNotifications()
        self.failures = 0

    async def scheduled(self) -> None:
        if not await insight.allowed(SCENARIO):
            logger.info('[ozon-removals] проверка пропущена: сценарий выключен в Insights')
            return
        sent, error = await self.check()
        await insight.report(SCENARIO, sent, error)

    async def check(self) -> tuple[int, str]:
        self.sent = 0
        try:
            if config.OZON_REMOVALS_MISSING:
                raise RuntimeError(f'В настройках бота не заполнено: {", ".join(config.OZON_REMOVALS_MISSING)}')
            async with new_session() as session:
                await self._read(session)
        except Exception as failure:
            logger.exception('[ozon-removals] проверка не удалась')
            error = str(failure) or type(failure).__name__
            await self._count_failure(error)
            return self.sent, error
        self.failures = 0
        return self.sent, ''

    async def _read(self, session) -> None:
        channels = await self.client.channels(session)
        async with session_scope() as db:
            seen = {row.chat_id: row.message_id for row in await db.scalars(select(OzonChannelCursor))}
        if not seen:
            for chat_id, last in channels.items():
                await _remember(chat_id, last)
            logger.info(f'[ozon-removals] первый запуск, запомнил каналов: {len(channels)}')
            return
        for chat_id, last in channels.items():
            after = seen.get(chat_id, 0)
            if last <= after:
                continue
            for message in await self.client.messages_after(session, chat_id, after):
                await self._handle(message)
                await _remember(chat_id, int(message['message_id']))

    async def _handle(self, message: dict) -> None:
        if (message.get('user') or {}).get('type') != 'NotificationUser' or not _fresh(message['created_at']):
            return
        text = message_for('\n'.join(message.get('data') or []))
        if text is None:
            return
        await self.bot.send_message(config.OZON_REMOVAL_RECIPIENT_ID, text, disable_web_page_preview=True)
        self.sent += 1

    async def _count_failure(self, error: str) -> None:
        self.failures += 1
        if self.failures != FAILURES_BEFORE_WARNING or not config.AUDIT_OWNER_TELEGRAM_ID:
            return
        try:
            await self.bot.send_message(
                config.AUDIT_OWNER_TELEGRAM_ID,
                f'⚠️ Уже час не получается переслать уведомления OZON о вывозе: {escape(error[:300])}. '
                'Пока не починим, автозаявки на вывоз нужно смотреть в кабинете.')
        except Exception:
            logger.exception('[ozon-removals] не удалось предупредить владельца')


async def _remember(chat_id: str, message_id: int) -> None:
    async with session_scope() as db:
        await db.merge(OzonChannelCursor(chat_id=chat_id, message_id=message_id))


def _fresh(created_at: str) -> bool:
    moment = datetime.fromisoformat(created_at[:19]).replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - moment < FRESH


def setup_ozon_removals(bot: Bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()
    scheduler.add_job(RemovalWatcher(bot).scheduled, 'interval', minutes=EVERY_MINUTES,
                      max_instances=1, coalesce=True, id='ozon_removals')
    scheduler.start()
    return scheduler
