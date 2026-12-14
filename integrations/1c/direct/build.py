"""Собрать модуль HTTP-сервиса без форм из общих функций обмена."""

import argparse
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
HELPERS = (
    "ЗаполнитьЗаявку", "Установить", "ПричинаОбращения", "Комментарий",
    "ЗаполнитьРесурс", "ЦехИПостТочки", "ПлатныйВидРемонта",
    "НайтиИлиСоздатьКонтрагента", "СостояниеЗаявок",
    "ВJSON", "ИзJSON", "ПолеJSON", "ОбъектJSON", "СписокJSON", "ДатаИзСтроки",
    "СтрокаДаты", "НомерДляПоиска", "Число_", "Непустые",
)


def generate(output: Path) -> Path:
    old = (SOURCE.parent / "exchange_object.bsl").read_text(encoding="utf-8-sig")
    modules = (
        "http.bsl", "catalogs.bsl", "identity.bsl", "employees.bsl", "posts.bsl", "orders.bsl",
    )
    parts = [(SOURCE / name).read_text(encoding="utf-8-sig") for name in modules]
    for name in HELPERS:
        matches = list(re.finditer(
            rf"^(?:Функция|Процедура) {name}\([^\n]*\).*?^Конец(?:Функции|Процедуры)",
            old, re.MULTILINE | re.DOTALL,
        ))
        if len(matches) != 1:
            raise ValueError(f"Не найдена единственная функция {name}")
        body = matches[0].group(0)
        if name == "ЗаполнитьЗаявку":
            before = (
                'НайтиИлиСоздатьКонтрагента(ПолеJSON(Клиент, "name"), '
                'ПолеJSON(Клиент, "phone"))'
            )
            if body.count(before) != 1 or body.count("Комментарий(Запись)") != 1:
                raise ValueError("Изменились точки подключения прямого протокола")
            body = body.replace(before, "КлиентПрямогоОбмена(Клиент)")
            body = body.replace("Комментарий(Запись)", "КомментарийПрямогоОбмена(Запись)")
            marker = "\tЕсли ЗаполнитьРесурс(Объект, ЦехИПост.Пост, Начало, Окончание) Тогда"
            if body.count(marker) != 1:
                raise ValueError("Изменилась точка заполнения исполнителей заявки")
            body = body.replace(marker, (
                '\tЕсли ЗаполнитьИсполнителейТочки(Объект, Настройки, '
                'ПолеJSON(Точка, "id"), Новая) Тогда\n'
                '\t\tИзменено = Истина;\n\tКонецЕсли;\n\n' + marker
            ))
            body = body.replace(
                "ЗаполнитьРесурс(Объект, ЦехИПост.Пост, Начало, Окончание)",
                "ЗаполнитьРесурсПрямогоОбмена(Объект, Настройки, Запись, Начало, Окончание)",
            )
        body = body.replace(
            "Нет платного вида ремонта — выберите его во вкладке «Настройки».",
            "Не настроен платный вид ремонта (МСОбменНастройки).",
        )
        parts.append(body)
    text = "\n\n".join(parts) + "\n"
    output.mkdir(parents=True, exist_ok=True)
    target = output / "Module.bsl"
    target.write_text(text, encoding="utf-8-sig", newline="\n")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    print(generate(parser.parse_args().out.resolve()))
