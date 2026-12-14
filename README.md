# МойАвтоСервис

Сайт автосервиса, клиентское приложение и рабочее место мастера. Проект связывает запись клиента, загрузку постов и «1С:Автосервис».

## Быстрый старт

Для локальной разработки нужны Git и Docker Compose. На Windows удобнее использовать путь с латинскими буквами. Выполните в PowerShell:

    git clone --branch codex/release-handoff https://github.com/Nikita885/auto_service.git
    cd auto_service
    Copy-Item .env.example .env
    docker compose build api
    docker compose up -d
    docker compose ps

На Linux вместо Copy-Item используйте cp. Это конфигурация разработки. Перед подключением реальных сервисов определите отдельное окружение, настройки и секреты.

| Экран | Локальный адрес |
| --- | --- |
| Сайт | http://localhost:8000/ |
| Приложение клиента | http://localhost:8000/app/ |
| Мастерская | http://localhost:8000/master/ |
| Панель администратора | http://localhost:8000/admin-panel/ |
| Django-админка | http://localhost:8000/admin/ |
| Документация API | http://localhost:8000/api/docs/ |
| Состояние сервиса | http://localhost:8000/health/ |

Настройки демо, SMS и входа задаются в локальном .env. Для отдельной локальной БД с примерами есть команда bootstrap_demo, для учётной записи администратора — createsuperuser. Перед их запуском сверяйте выбранное окружение.

## Как устроен проект

- apps/booking, apps/catalog и apps/garage — запись, расписание, услуги, машины и история.
- apps/master и apps/web — API сотрудника, диспетчерская, сайт и клиентское веб-приложение.
- apps/onec и integrations/1c — обмен, справочники, рабочее место 1С и снимки заказ-нарядов.
- apps/accounts, apps/notifications и apps/referral — вход, сообщения и программа лояльности.
- config/settings, deploy и docker-compose*.yml — окружения и эксплуатация.
- [Android](mobile/android/README.md) — клиентская оболочка. [Ориентир диспетчерской](prototypes/workshop/dispatcher.html) — согласованный прототип.

Сервер использует Django, DRF, PostgreSQL, Redis, Celery и ASGI. Основной домен по текущей конфигурации — https://mautoservice.ru. Фактические настройки действующего развёртывания проверяются отдельно.

## Проверки

    docker compose run --rm api python manage.py check
    docker compose run --rm api python manage.py makemigrations --check --dry-run
    docker compose run --rm api pytest
    npm ci
    npm run test:ui

Для отдельных браузерных проверок мастерской с вымышленными ответами API подготовьте HTML реального шаблона. После установки Python-зависимостей можно выполнить в PowerShell:

    python deploy/render-master-preview.py
    $env:MASTER_PREVIEW_HTML=(Resolve-Path test-results/master-workshop-preview.html).Path
    node --test tests/ui/calendar.test.cjs tests/ui/master.test.cjs

Вместо первой команды при использовании Docker можно выполнить `docker compose run --rm --no-deps --entrypoint python api deploy/render-master-preview.py`. Для Playwright нужен установленный Chromium (`npx playwright install chromium`); существующий Chrome можно указать через `PW_EXECUTABLE`.

Проверки клиентского приложения требуют работающий тестовый сервер и `UI_BASE_URL`; условия запуска находятся в tests/ui. CI подготавливает шаблон мастерской автоматически. Pytest использует PostgreSQL для тестов блокировок и конкурентного доступа.

## 1С и выпуск

См. [обзор обмена](integrations/1c/README.md), [прямой обмен](integrations/1c/direct/README.md) и [рабочее место](integrations/1c/workplace/README.md). Рабочую и тестовую 1С подключают раздельно.

Перед публичным выпуском нужно завершить сквозное тестирование финансов на реальных движениях тестовой 1С, проверить роли, персональные данные, расчёт, восстановление из резервной копии и конфигурацию развёртывания.

Для нового чата скопируйте [подробный промпт передачи проекта](PROMPT.md). В нём контекст, известные незавершённые проверки и критерии выпуска. Датированные аудиты и старые инструкции описывают своё время.