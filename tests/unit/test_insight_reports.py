import pytest

from core import config
from integrations import insight
from services import stock_alerts
from services.audit import scheduler
from tests.unit.stock_fakes import Bot

pytestmark = [pytest.mark.asyncio, pytest.mark.unit]


@pytest.fixture
def insight_answers(monkeypatch):
    calls = []

    def answering(enabled):
        async def post(path, body):
            calls.append((path, body))
            return {'enabled': enabled} if path.endswith('/start/') else {'saved': True}
        monkeypatch.setattr(insight, '_post', post)
        return calls
    return answering


class TestGate:
    async def test_not_configured_bot_works_on_its_own(self, monkeypatch):
        monkeypatch.setattr(config, 'INSIGHT_REPORT_URL', '')
        assert await insight.allowed('bot-audit') is True

    async def test_unreachable_insight_does_not_stop_bot(self, monkeypatch):
        monkeypatch.setattr(config, 'INSIGHT_REPORT_URL', 'http://127.0.0.1:1')
        monkeypatch.setattr(config, 'INSIGHT_REPORT_KEY', 'key')
        assert await insight.allowed('bot-audit') is True
        await insight.report('bot-audit', 1)


class TestScheduledRuns:
    @pytest.mark.parametrize('job, module', [('scheduled_audit', scheduler), ('scheduled_stock_alerts', stock_alerts)])
    async def test_switched_off_scenario_does_nothing(self, monkeypatch, insight_answers, job, module):
        calls = insight_answers(False)

        async def forbidden(*args, **kwargs):
            raise AssertionError('сценарий выключен')
        monkeypatch.setattr(module, '_audit' if module is scheduler else '_send', forbidden)
        args = (Bot(), 'full') if module is scheduler else (Bot(),)
        await getattr(module, job)(*args)
        assert len(calls) == 1

    async def test_result_and_error_are_reported(self, monkeypatch, insight_answers):
        calls = insight_answers(True)

        async def audit(*args, **kwargs):
            return 3, 'МойСклад не ответил'
        monkeypatch.setattr(scheduler, '_audit', audit)
        await scheduler.scheduled_audit(Bot(), 'incremental')
        assert calls[-1] == ('bot-audit/finish/', {'found': 3, 'error': 'МойСклад не ответил'})
