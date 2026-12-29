from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest

from core import config
from integrations import insight
from integrations.ozon import OzonNotifications
from services.ozon_removals import watcher
from tests.unit.stock_fakes import FakeSession

pytestmark = [pytest.mark.asyncio, pytest.mark.unit]


class Bot:
    def __init__(self):
        self.sent, self.blocked = [], False

    async def send_message(self, chat_id, text, **options):
        if self.blocked and chat_id == 5:
            raise RuntimeError('Forbidden')
        self.sent.append((chat_id, text))


def notice(number, title='FBO: вывезите товары', days=0, author='NotificationUser'):
    created = datetime.now(timezone.utc) - timedelta(days=days)
    return {'message_id': number, 'user': {'type': author}, 'data': [f'**{title} {number}**'],
            'created_at': created.strftime('%Y-%m-%dT%H:%M:%S.123456Z')}


class Ozon:
    def __init__(self, **chats):
        self.chats, self.down = chats, False

    async def channels(self, session):
        if self.down:
            raise RuntimeError('OZON лежит')
        return {chat: max((m['message_id'] for m in messages), default=0) for chat, messages in self.chats.items()}

    async def messages_after(self, session, chat_id, after):
        return [m for m in self.chats[chat_id] if m['message_id'] > after]


@pytest.fixture
def bot(monkeypatch, test_db):
    @asynccontextmanager
    async def scope():
        yield test_db
        await test_db.commit()
    monkeypatch.setattr(watcher, 'session_scope', scope)
    monkeypatch.setattr(watcher, 'new_session', lambda: FakeSession())
    monkeypatch.setattr(config, 'OZON_REMOVAL_RECIPIENT_ID', 5)
    monkeypatch.setattr(config, 'OZON_REMOVALS_MISSING', [])
    monkeypatch.setattr(config, 'AUDIT_OWNER_TELEGRAM_ID', 1)
    return Bot()


class TestDelivery:
    async def test_first_run_is_silent_then_each_notice_comes_once(self, bot):
        ozon = Ozon(a=[notice(1)], b=[])
        watch = watcher.RemovalWatcher(bot, ozon)
        assert await watch.check() == (0, '') and bot.sent == []
        ozon.chats['a'] += [notice(2), notice(3, 'Как прошла отгрузка?')]
        ozon.chats['b'] += [notice(4)]
        assert await watch.check() == (2, '') and await watch.check() == (0, '')
        assert [chat for chat, _ in bot.sent] == [5, 5]

    async def test_undelivered_notice_is_sent_again_without_repeating_others(self, bot):
        ozon = Ozon(a=[notice(1)])
        watch = watcher.RemovalWatcher(bot, ozon)
        await watch.check()
        ozon.chats['a'].append(notice(2))
        await watch.check()
        ozon.chats['a'].append(notice(3))
        bot.blocked = True
        assert await watch.check() == (0, 'Forbidden')
        bot.blocked = False
        assert await watch.check() == (1, '')
        assert ['2' in bot.sent[0][1], '3' in bot.sent[1][1], len(bot.sent)] == [True, True, 2]

    async def test_new_channel_skips_old_notices_and_people(self, bot):
        ozon = Ozon(a=[notice(1)])
        watch = watcher.RemovalWatcher(bot, ozon)
        await watch.check()
        ozon.chats['c'] = [notice(7, days=30), notice(8, author='Seller'), notice(9)]
        assert await watch.check() == (1, '') and '9' in bot.sent[0][1]


class TestFailures:
    async def test_owner_is_warned_once_after_an_hour(self, bot):
        ozon = Ozon(a=[notice(1)])
        ozon.down = True
        watch = watcher.RemovalWatcher(bot, ozon)
        for _ in range(watcher.FAILURES_BEFORE_WARNING - 1):
            assert await watch.check() == (0, 'OZON лежит')
        assert bot.sent == []
        await watch.check()
        await watch.check()
        [(chat, text)] = bot.sent
        assert chat == 1 and 'OZON лежит' in text

    async def test_switched_off_scenario_does_not_touch_ozon(self, bot, monkeypatch):
        async def off(scenario):
            return False
        monkeypatch.setattr(insight, 'allowed', off)
        ozon = Ozon()
        ozon.down = True
        watch = watcher.RemovalWatcher(bot, ozon)
        await watch.scheduled()
        assert watch.failures == 0

    async def test_missing_settings_are_reported(self, bot, monkeypatch):
        monkeypatch.setattr(config, 'OZON_REMOVALS_MISSING', ['OZON_API_KEY'])
        assert await watcher.RemovalWatcher(bot, Ozon()).check() == (0, 'В настройках бота не заполнено: OZON_API_KEY')


class TestClient:
    @pytest.mark.parametrize('status, start', [(503, 'OZON был недоступен'), (403, 'OZON отклонил запрос')])
    async def test_error_page_does_not_leak_into_message(self, status, start):
        class Answer(FakeSession):
            async def __aenter__(self):
                return self

            async def text(self):
                return '<!DOCTYPE html><html>'

        class Session:
            def post(self, url, **options):
                answer = Answer()
                answer.status = status
                return answer
        with pytest.raises(RuntimeError) as failure:
            await OzonNotifications().channels(Session())
        assert str(failure.value).startswith(start) and '<' not in str(failure.value)

    async def test_history_is_read_back_to_the_last_seen(self, monkeypatch):
        pages = {None: [9, 8, 7], 7: [7, 6, 5], 5: [5, 4, 3]}

        async def post(self, session, path, body):
            return {'messages': [{'message_id': n} for n in pages[body.get('from_message_id')]], 'has_next': True}
        monkeypatch.setattr(OzonNotifications, '_post', post)
        found = await OzonNotifications().messages_after(None, 'a', 4)
        assert [m['message_id'] for m in found] == [5, 6, 7, 8, 9]

    async def test_no_notification_channels_is_an_error(self, monkeypatch):
        async def post(self, session, path, body):
            return {'chats': [{'chat': {'chat_id': 'x', 'chat_type': 'BUYER_SELLER'}, 'last_message_id': 1}]}
        monkeypatch.setattr(OzonNotifications, '_post', post)
        with pytest.raises(RuntimeError, match='ни одного канала'):
            await OzonNotifications().channels(None)
