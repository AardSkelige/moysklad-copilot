import pytest

from services.ozon_removals.notices import message_for

pytestmark = pytest.mark.unit

DRAFT = 'https://seller.ozon.ru/app/fbo-operations/returns/stock/automatic-draft/'
PLACE = 'В ПВЗ по адресу Россия, Москва, Тестовая улица, 1. График работы — Ежедневно 10:00 - 22:00'


def created(*numbers):
    requests = ''.join(f'**— Заявка **[№{n}]({DRAFT}{n})  \nСклад отправки: СКЛАД_{n}  \nКак и куда доставим:  {PLACE}  \n'
                       for n in numbers)
    return f'**FBO: создали автозаявку на вывоз**  \nСоздали заявку. [Подробнее](https://x)  \n{requests}[Настройки](https://y)'


def pickup(title, lead):
    return (f'**{title}**  \n{lead}  \n• **Номер заявки** №555 - номера тар ii1, ii2  \n'
            '**Адрес пункта вывоза** — Россия, Москва, Тестовая улица, 1  \n**График работы** — Ежедневно 10:00 - 22:00.  \n')


class TestCreated:
    def test_every_request_is_listed_with_its_link(self):
        text = message_for(created(101, 102))
        assert f'{DRAFT}101' in text and f'{DRAFT}102' in text and 'склад СКЛАД_102' in text
        assert text.count('Тестовая улица, 1') == 1 and '2 рабочих дней' in text

    def test_unreadable_request_falls_back_to_original_text(self):
        text = message_for(created(101, 102).replace('Склад отправки: СКЛАД_102', 'Откуда: СКЛАД_102'))
        assert 'OZON пишет про вывоз' in text and '№102' in text


class TestPickup:
    def test_arrived_shows_deadline_place_and_boxes(self):
        text = message_for(pickup('FBO: Заберите товары из пункта вывоза до 29.11.2026 12:46', 'Приехали.'))
        assert 'Забрать до 29.11.2026 12:46' in text and 'заявка №555, коробки: ii1, ii2' in text

    def test_missing_deadline_is_said_openly(self):
        text = message_for(pickup('FBO: Заберите товары из пункта вывоза до ', 'Приехали.'))
        assert 'Срок OZON не указал' in text

    def test_last_day_is_not_mistaken_for_arrival(self):
        text = message_for(pickup('FBO: заберите товары из пункта вывоза — завтра последний день размещения',
                                  'Завтра, 28.11.2026, последний день.'))
        assert 'Завтра последний день' in text and '28.11.2026' in text


class TestOther:
    def test_cancelled_by_ozon(self):
        text = message_for('**FBO: отменили автозаявку на вывоз — создайте её вручную**  \nНе смогли взять заявку  №777 на вывоз')
        assert '№777' in text and 'вручную' in text

    def test_unknown_removal_notice_is_forwarded_escaped(self):
        text = message_for('**FBO: вывезите товары <скоро>**  \nСрок [5 дней](https://z) & всё')
        assert '&lt;скоро&gt;' in text and '5 дней &amp; всё' in text and 'https://z' not in text

    @pytest.mark.parametrize('title', ['Как прошла отгрузка?', 'Возвраты в пути на склад Ozon — вернём их в продажу'])
    def test_everything_else_is_ignored(self, title):
        assert message_for(f'**{title}**  \nПро вывоз в тексте') is None
