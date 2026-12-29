import re
from html import escape

CABINET = 'https://seller.ozon.ru/app/fbo-operations/returns'
DRAFT = CABINET + '/stock/automatic-draft/{number}'
UNKNOWN_LIMIT = 700

ABOUT_REMOVAL = re.compile(r'вывоз|вывез|утилиз', re.I)
CREATED = re.compile(r'\[№(\d+)\]\([^)]*\)\s*Склад отправки:\s*([^\n]+?)\s*\n\s*Как и куда доставим:\s*([^\n]+)')
NUMBER = re.compile(r'№\s*(\d+)')
BOXES = re.compile(r'№\s*(\d+)\s*-\s*номера?\s+тары?\s+([^\n]+)')
ADDRESS = re.compile(r'\*\*Адрес пункта вывоза\*\*\s*—\s*([^\n]+)')
HOURS = re.compile(r'\*\*График работы\*\*\s*—\s*([^\n]+)')
DEADLINE = re.compile(r'до\s+(\d{2}\.\d{2}\.\d{4} \d{2}:\d{2})')
LAST_DAY = re.compile(r'Завтра,\s*(\d{2}\.\d{2}\.\d{4})')


def message_for(text: str) -> str | None:
    title = text.strip().split('\n')[0].replace('*', '').strip()
    if not ABOUT_REMOVAL.search(title):
        return None
    for start, build in KINDS:
        if title.lower().startswith(start):
            return build(title, text) or _unknown(title, text)
    return _unknown(title, text)


def _created(title: str, text: str) -> str | None:
    requests = CREATED.findall(text)
    if not requests or len(requests) != text.count('[№'):
        return None
    places = dict.fromkeys(place.split('График работы')[0].strip(' .') for _, _, place in requests)
    many = len(requests) > 1
    lines = [f'📦 <b>OZON создал {"автозаявки" if many else "автозаявку"} на вывоз</b>', '']
    lines += [f'• {_link(DRAFT.format(number=number), f"№{number}")}, склад {escape(warehouse)}'
              for number, warehouse, _ in requests]
    lines += ['', f'Куда: {escape("; ".join(places))}', '',
              f'Если вывоз не нужен, {"отмени их" if many else "отмени её"} в течение 2 рабочих дней. '
              'Потом OZON повезёт товар в пункт вывоза, и его придётся забирать.']
    return '\n'.join(lines)


def _cancelled(title: str, text: str) -> str | None:
    number = NUMBER.search(text)
    if not number:
        return None
    return '\n'.join([
        f'↩️ <b>OZON сам отменил автозаявку на вывоз №{number[1]}</b>', '',
        'Причина по словам OZON: на складе не оказалось товара или закрылся пункт вывоза.',
        f'Если товар ещё лежит на складе и его нужно вывезти, создай заявку вручную: {_link(CABINET, "Вывоз и утилизация")}.',
    ])


def _last_day(title: str, text: str) -> str | None:
    day = LAST_DAY.search(text)
    if not day:
        return None
    return _pickup(text, '⚠️ <b>Завтра последний день, чтобы забрать вывоз OZON</b>',
                   f'Забрать до конца дня {day[1]}, потом OZON утилизирует товар за наш счёт.')


def _arrived(title: str, text: str) -> str | None:
    deadline = DEADLINE.search(title)
    until = (f'Забрать до {deadline[1]}, иначе OZON утилизирует товар за наш счёт.' if deadline
             else 'Срок OZON не указал. Обычно это 10 дней, потом товар утилизируют за наш счёт.')
    return _pickup(text, '📍 <b>Вывоз OZON приехал, можно забирать</b>', until)


def _pickup(text: str, header: str, until: str) -> str | None:
    boxes, address, hours = BOXES.findall(text), ADDRESS.search(text), HOURS.search(text)
    if not boxes or not address:
        return None
    lines = [header, until, '', f'Где: {escape(address[1].strip())}']
    if hours:
        lines.append(f'Часы работы: {escape(hours[1].strip(" ."))}')
    lines += [f'• заявка №{number}, коробки: {escape(codes.strip())}' for number, codes in boxes]
    return '\n'.join([*lines, '', f'Штрихкод для получения: {_link(CABINET, "Получить возвраты")}'])


def _unknown(title: str, text: str) -> str:
    body = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', text.strip().partition('\n')[2]).replace('*', '')
    body = re.sub(r'\s*\n\s*', '\n', body).strip()
    short = body if len(body) <= UNKNOWN_LIMIT else body[:UNKNOWN_LIMIT].rsplit(' ', 1)[0] + '…'
    return '\n'.join([f'ℹ️ <b>OZON пишет про вывоз: {escape(title)}</b>', '', escape(short), '',
                      _link(CABINET, 'Вывоз и утилизация')])


def _link(url: str, label: str) -> str:
    return f'<a href="{url}">{escape(label)}</a>'


KINDS = (
    ('fbo: создали автозаявк', _created),
    ('fbo: отменили автозаявк', _cancelled),
    ('fbo: заберите товары из пункта вывоза — завтра', _last_day),
    ('fbo: заберите товары из пункта вывоза до', _arrived),
)
