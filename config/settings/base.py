"""Базовые настройки проекта.

Разделение на base/dev/prod/test — чтобы прод-настройки нельзя было случайно
получить в разработке и наоборот. Всё окружение читается через django-environ.
"""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parents[2]

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

# ---------------------------------------------------------------- core
SECRET_KEY = env("SECRET_KEY", default="insecure-dev-key")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

# ---------------------------------------------------------------- apps
DJANGO_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Нужен лендингу: разряды в числах («14 000 машин»).
    "django.contrib.humanize",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "drf_spectacular",
    "corsheaders",
    "channels",
    "django_celery_beat",
]

LOCAL_APPS = [
    "apps.common",
    "apps.accounts",
    "apps.catalog",
    "apps.booking",
    "apps.notifications",
    "apps.master",
    "apps.referral",
    "apps.garage",
    "apps.assistant",
    "apps.onec",
    "apps.web",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "apps.common.middleware.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "apps" / "web" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# ---------------------------------------------------------------- db
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", default="autoservice"),
        "USER": env("POSTGRES_USER", default="autoservice"),
        "PASSWORD": env("POSTGRES_PASSWORD", default="autoservice"),
        "HOST": env("POSTGRES_HOST", default="localhost"),
        "PORT": env.int("POSTGRES_PORT", default=5432),
        "CONN_MAX_AGE": 60,
        "ATOMIC_REQUESTS": False,
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"

# ---------------------------------------------------------------- cache
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
    }
}

# ---------------------------------------------------------------- channels
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [env("CHANNELS_REDIS_URL", default="redis://localhost:6379/3")]
        },
    }
}

# ---------------------------------------------------------------- celery
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://localhost:6379/1")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default="redis://localhost:6379/2")
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "Europe/Moscow"
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BEAT_SCHEDULE = {
    "expire-stale-drafts": {
        "task": "apps.booking.tasks.expire_stale_drafts",
        "schedule": 20.0,
    },
    "send-booking-reminders": {
        "task": "apps.booking.tasks.send_booking_reminders",
        "schedule": 300.0,
    },
    "purge-old-drafts": {
        "task": "apps.booking.tasks.purge_old_drafts",
        "schedule": 86400.0,
    },
    "purge-expired-otp": {
        "task": "apps.accounts.tasks.purge_expired_otp",
        "schedule": 3600.0,
    },
    # Выплата по плечам — «в 00:00 по Челябинску». Задача идёт каждые
    # пять минут и сводит все сутки, которые уже закончились и ещё не
    # сведены. Так выплата приходит в первые минуты после полуночи, а если
    # воркер лежал всю ночь — догоняет пропущенное, по суткам и по порядку.
    "settle-referral-payouts": {
        "task": "apps.referral.tasks.settle_referral_payouts",
        "schedule": 300.0,
    },
}

# ---------------------------------------------------------------- DRF
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.DefaultPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": ("django_filters.rest_framework.DjangoFilterBackend",),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.common.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": ("rest_framework.throttling.ScopedRateThrottle",),
    "DEFAULT_THROTTLE_RATES": {
        "otp_request": "10/hour",
        "otp_verify": "20/hour",
        # Вход сотрудников по паролю: перебор с одного адреса. Перебор одного
        # номера с многих адресов держит отдельная блокировка номера
        # (STAFF_LOGIN в этом файле).
        "staff_login": "30/hour",
        # Опрос статуса обратного звонка: приложение спрашивает раз в
        # 2 секунды, пока клиент звонит. Лимит отсекает только долбёжку.
        "otp_poll": "400/hour",
        "booking_write": "60/min",
        # Проверка кода приглашения открыта без авторизации: по ней
        # можно перебирать шестизначные коды и собирать имена
        # пригласивших. Лимит делает перебор бессмысленным.
        "referral_check": "30/hour",
        # Обмен с 1С: цикл раз в минуту — три запроса и пачки «ещё».
        # Лимит только от зацикленной обработки, не от нормальной работы.
        "onec": "1200/hour",
        "assistant": "30/min",
        "account_delete": "5/hour",
        "logout": "60/hour",
    },
    # Сколько СВОИХ обратных прокси стоит перед приложением. Значение
    # обязательно: по умолчанию DRF берёт `X-Forwarded-For` целиком, а этот
    # заголовок начинает писать сам клиент — и тогда лимит «10 кодов в час
    # на IP» обходится сменой одной строки в запросе, то есть перебором
    # номеров за чужой счёт. 0 = приложение смотрит в сеть напрямую и
    # доверять нужно только REMOTE_ADDR; на проде за nginx это 1
    # (см. settings/prod.py).
    "NUM_PROXIES": env.int("NUM_PROXIES", default=0),
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(
        minutes=env.int("JWT_ACCESS_LIFETIME_MINUTES", default=60)
    ),
    "REFRESH_TOKEN_LIFETIME": timedelta(
        days=env.int("JWT_REFRESH_LIFETIME_DAYS", default=30)
    ),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": "HS256",
    "SIGNING_KEY": SECRET_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "МойАвтоСервис — API",
    "DESCRIPTION": (
        "Запись на услуги автосервиса: вход по телефону, пошаговая запись "
        "с черновиком на 5 минут, панель мастера."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": "/api/v1",
    # Поле `kind` есть и у истории баллов, и у дневника гаража: без явного
    # имени генератор называет одно из перечислений хешем (Kind896Enum).
    "ENUM_NAME_OVERRIDES": {
        "GarageEntryKindEnum": "apps.garage.models.EntryKind",
        # `status` есть у записи и у уведомления. Без явного имени генератор
        # приклеивает хеш, а хеш зависит от того, как версия Django
        # раскладывает choices, — и файл схемы менялся от машины к машине.
        "BookingStatusEnum": "apps.booking.constants.BookingStatus",
        # `role` появился и у сообщения подсказчику: без явных имён генератор
        # переименовал бы прежний RoleEnum, и сгенерированные клиенты сломались.
        "RoleEnum": "apps.accounts.constants.UserRole",
        "AssistantRoleEnum": ["user", "assistant"],
    },
}

CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])
CORS_ALLOW_CREDENTIALS = True

# Django 4+ сверяет Origin форм с этим списком, а не с ALLOWED_HOSTS. За HTTPS
# без него вход в админку и панели сотрудников отдаёт 403: браузер шлёт Origin,
# схему которого Django считает чужой.
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# ---------------------------------------------------------------- i18n
LANGUAGE_CODE = "ru-ru"
TIME_ZONE = "UTC"  # в БД всё в UTC, локальное время берём из часового пояса точки
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "static"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# ---------------------------------------------------------------- бизнес-правила
# Единая точка правды: любое из этих чисел меняется без правок кода.
BOOKING = {
    # Сколько живёт черновик записи с момента старта (ТЗ: 5 минут).
    "DRAFT_TTL_SECONDS": env.int("BOOKING_DRAFT_TTL_SECONDS", default=300),
    # Минимальный запас до слота: нельзя записаться на «через минуту».
    "MIN_LEAD_MINUTES": env.int("BOOKING_MIN_LEAD_MINUTES", default=30),
    # На сколько дней вперёд открыта запись.
    "HORIZON_DAYS": env.int("BOOKING_HORIZON_DAYS", default=14),
    # За сколько минут до слота клиент ещё может отменить сам.
    "CANCEL_DEADLINE_MINUTES": env.int("BOOKING_CANCEL_DEADLINE_MINUTES", default=60),
    # За сколько минут до слота слать напоминание.
    "REMINDER_LEAD_MINUTES": env.int("BOOKING_REMINDER_LEAD_MINUTES", default=120),
    # Через сколько дней физически удалять мёртвые черновики.
    "DRAFT_PURGE_AFTER_DAYS": env.int("BOOKING_DRAFT_PURGE_AFTER_DAYS", default=7),
    # Через сколько минут после начала записи клиент, который так и не
    # приехал, попадает в «Кому позвонить» как опаздывающий (решение
    # заказчика, октябрь 2026).
    "CALL_LATE_MINUTES": env.int("BOOKING_CALL_LATE_MINUTES", default=10),
}

OTP = {
    "TTL_SECONDS": env.int("OTP_TTL_SECONDS", default=300),
    "RESEND_COOLDOWN_SECONDS": env.int("OTP_RESEND_COOLDOWN_SECONDS", default=60),
    "MAX_VERIFY_ATTEMPTS": env.int("OTP_MAX_VERIFY_ATTEMPTS", default=5),
    "MAX_PER_PHONE_PER_HOUR": env.int("OTP_MAX_PER_PHONE_PER_HOUR", default=5),
    "CODE_LENGTH": 4,
    # В деве возвращаем код прямо в ответе, чтобы не поднимать SMS-шлюз.
    "DEBUG_EXPOSE_CODE": env.bool("OTP_DEBUG_EXPOSE_CODE", default=False),
    # ВРЕМЕННАЯ ЗАГЛУШКА. Номера, которым код возвращается в ответе API даже
    # в проде. Нужна, пока не согласован буквенный отправитель у SMS-шлюза:
    # без неё войти в приложение на живом сервере нельзя вообще.
    #
    # Каждый номер здесь — открытая дверь в этот аккаунт: кто угодно
    # запросит код и прочитает его в ответе. Держать список можно только
    # из своих тестовых номеров и только до запуска SMS.
    # `manage.py security_audit` считает непустой список провалом.
    "DEBUG_PHONES": env.list("OTP_DEBUG_PHONES", default=[]),
    # Режим входа:
    #   smsru       — SMS.RU звонит клиенту, код — последние 4 цифры
    #                 номера (OTP_CALL_PROVIDER), запасное SMS — SMS.RU;
    #   verificahub — клиент сам звонит на выданный номер (обратный
    #                 flash-call VerificaHub), код вводить не нужно;
    #                 запасное SMS тоже через VerificaHub.
    "MODE": env("OTP_MODE", default="smsru"),
    # Код приходит звонком: последние 4 цифры номера, с которого звонят.
    # console — никому не звонит, печатает код в лог; smsru — SMS.RU,
    # ключ тот же SMS_API_KEY.
    "CALL_PROVIDER": env("OTP_CALL_PROVIDER", default="console"),
    # Сколько звонков без входа, прежде чем предложить код в SMS. Каждый
    # повторный запрос кода значит, что предыдущий звонок не помог.
    "CALLS_BEFORE_SMS": env.int("OTP_CALLS_BEFORE_SMS", default=2),
}

# VerificaHub (OTP_MODE=verificahub). Ключи — в личном кабинете. Пустые —
# заглушка для разработки, на проде это провал security_audit.
VERIFICAHUB = {
    "API_KEY": env("VERIFICAHUB_API_KEY", default=""),
    "API_SECRET": env("VERIFICAHUB_API_SECRET", default=""),
}

# Вход сотрудников в панели — по паролю, а не кодом: вход кодом на номер
# сотрудника закрыт, иначе пароль обходился бы звонком на этот номер.
STAFF_LOGIN = {
    # Неверных паролей подряд на один номер, после чего номер закрыт на
    # LOCK_MINUTES — с любого адреса. Лимит DRF по IP перебор с разных
    # адресов не держит.
    "MAX_FAILURES": env.int("STAFF_LOGIN_MAX_FAILURES", default=5),
    "LOCK_MINUTES": env.int("STAFF_LOGIN_LOCK_MINUTES", default=15),
}

SMS = {
    "PROVIDER": env("SMS_PROVIDER", default="console"),
    "API_KEY": env("SMS_API_KEY", default=""),
    # Имя отправителя согласуется у оператора отдельно. Пока не согласовано,
    # оставьте пустым: шлюз отклонит отправку с чужим именем.
    "SENDER": env("SMS_SENDER", default=""),
    # Какие уведомления реально уходят. Каждое стоит денег, и основной
    # расход — не коды входа, а «запись создана» и «работы выполнены»: их
    # клиент и так видит в приложении. Пустой список = не слать ничего.
    "ENABLED_KINDS": env.list(
        "SMS_ENABLED_KINDS",
        default=[
            "otp",
            "booking_created",
            "booking_reminder",
            "booking_cancelled_by_master",
            "booking_completed",
        ],
    ),
}

# ---------------------------------------------------------------- бэкапы
# Снимки базы кладёт `deploy/backup.sh` — он работает на хосте, мимо Django.
# Приложению эти настройки нужны, чтобы `manage.py security_audit` мог
# сказать, что бэкапов нет или они протухли. Каталог лежит внутри проекта:
# прод монтирует его в контейнер вместе с кодом (`.:/app`).
BACKUPS = {
    "DIR": BASE_DIR / env("BACKUP_DIR", default="backups"),
    # Сколько дней держим снимки. Дамп этой базы весит мегабайты, а места
    # на сервере 2 недели истории не жалко.
    "KEEP_DAYS": env.int("BACKUP_KEEP_DAYS", default=14),
    # Старше скольких часов свежий снимок считается просроченным. Сутки на
    # ежедневный бэкап плюс запас на сдвиг расписания.
    "MAX_AGE_HOURS": env.int("BACKUP_MAX_AGE_HOURS", default=36),
}

# Часовой пояс, в котором сотрудники думают о «сегодня».
# Локальное время конкретной точки всегда берётся из ServicePoint.timezone.
BUSINESS_TIMEZONE = env("BUSINESS_TIMEZONE", default="Europe/Moscow")

DEFAULT_PHONE_REGION = "RU"

# ------------------------------------------------------- реферальная программа
# Схема — бинарное дерево со спиловером (правила заказчика): с выполненной
# записи баллы ложатся в плечи трёх вышестоящих, раз в сутки плечи
# сводятся — выплачивается меньшее, излишек сильного переносится.
REFERRAL = {
    "ENABLED": env.bool("REFERRAL_ENABLED", default=True),
    # Проценты по линиям вниз от получателя: первая, вторая, третья. Длина
    # списка задаёт и глубину — четвёртое число включит четвёртую линию.
    "LEVEL_PERCENTS": [
        Decimal(str(value))
        for value in env.list("REFERRAL_LEVEL_PERCENTS", default=["5", "4", "3"])
    ],
    # С какой части чека считаем: "total" — заплаченное деньгами (масло
    # плюс работа минус оплаченное баллами), "work" — только работа. Часть
    # чека, закрытая баллами, новых баллов не рождает: иначе баллы
    # воспроизводили бы сами себя.
    "BASE": env("REFERRAL_BASE", default="total"),
    # Сведение плеч и выплата — раз в сутки, в полночь этого пояса.
    # Asia/Yekaterinburg — это время Челябинска (UTC+5).
    "PAYOUT_TIMEZONE": env("REFERRAL_PAYOUT_TIMEZONE", default="Asia/Yekaterinburg"),
    "PAYOUT_TIMEZONE_LABEL": env("REFERRAL_PAYOUT_TIMEZONE_LABEL", default="по Челябинску"),
    # Сколько мест под участником. 2 — бинарная матрица.
    "WIDTH": env.int("REFERRAL_WIDTH", default=2),
    # Потолок оплаты баллами, % от чека: баллы — скидка, а не вторая касса.
    "MAX_DISCOUNT_PERCENT": env.int("REFERRAL_MAX_DISCOUNT_PERCENT", default=50),
}

# ---------------------------------------------------------------- гараж
GARAGE = {
    # Защита от мусора, а не правило бизнеса: автомобилей у одного клиента
    # больше десятка бывает только у автопарка, а ему нужен другой продукт.
    "MAX_CARS": env.int("GARAGE_MAX_CARS", default=10),
    # Интервал замены масла по умолчанию (решение заказчика): что наступит
    # раньше. Клиент меняет его у своей машины.
    "OIL_INTERVAL_KM": env.int("GARAGE_OIL_INTERVAL_KM", default=10000),
    "OIL_INTERVAL_MONTHS": env.int("GARAGE_OIL_INTERVAL_MONTHS", default=12),
    # Смена резины: с какого дня (ММ-ДД) пора на летнюю и на зимнюю. Даты
    # заказчика, поправит под свой регион.
    "SUMMER_TIRES_FROM": env("GARAGE_SUMMER_TIRES_FROM", default="04-20"),
    "WINTER_TIRES_FROM": env("GARAGE_WINTER_TIRES_FROM", default="10-01"),
    # Когда напоминание становится «скоро»: за столько км или дней до срока.
    "SOON_KM": env.int("GARAGE_SOON_KM", default=1000),
    "SOON_DAYS": env.int("GARAGE_SOON_DAYS", default=30),
}

# ------------------------------------------------------------ подсказчик
# Нейроподсказчик в записи: клиент пишет, что с машиной, и получает услугу
# из каталога точки. Лимиты и потолок трат — решения заказчика (октябрь
# 2026). Пока провайдер "off", кнопки в приложении нет.
ASSISTANT = {
    # off — выключен; yandex — YandexGPT; fake — без сети, для разработки.
    "PROVIDER": env("ASSISTANT_PROVIDER", default="off"),
    "YANDEX_API_KEY": env("ASSISTANT_YANDEX_API_KEY", default=""),
    "YANDEX_FOLDER_ID": env("ASSISTANT_YANDEX_FOLDER_ID", default=""),
    # Хвост URI модели: gpt://<каталог>/<это>.
    "YANDEX_MODEL": env("ASSISTANT_YANDEX_MODEL", default="yandexgpt-lite/latest"),
    "TIMEOUT_SECONDS": env.int("ASSISTANT_TIMEOUT_SECONDS", default=20),
    "MESSAGES_PER_DAY": env.int("ASSISTANT_MESSAGES_PER_DAY", default=10),
    # После стольких сообщений в одном разговоре — «дальше с мастером».
    "MESSAGES_PER_CHAT": env.int("ASSISTANT_MESSAGES_PER_CHAT", default=5),
    "MONTHLY_BUDGET_RUB": Decimal(env("ASSISTANT_MONTHLY_BUDGET_RUB", default="1000")),
    # Цена за 1000 токенов в рублях с НДС — по тарифу провайдера. Нужна,
    # чтобы считать потолок трат; счёт выставляет сам провайдер.
    "PRICE_INPUT_PER_1K_RUB": Decimal(env("ASSISTANT_PRICE_INPUT_PER_1K_RUB", default="0.20")),
    "PRICE_OUTPUT_PER_1K_RUB": Decimal(env("ASSISTANT_PRICE_OUTPUT_PER_1K_RUB", default="0.20")),
    "MAX_MESSAGE_CHARS": env.int("ASSISTANT_MAX_MESSAGE_CHARS", default=500),
}

# ---------------------------------------------------------------- 1С
# Прямой обмен записями через HTTP-сервис опубликованной базы 1С.
# Старые входящие API сайта остаются для прежней обработки; её расписание
# отключить перед включением DIRECT_URL. Настройка: integrations/1c/direct/.
ONEC = {
    # Адрес опубликованного HTTP-сервиса на Windows-сервере 1С.
    # Пусто — прямой обмен выключен. Фоновый worker + beat обязательны.
    "DIRECT_URL": env("ONEC_DIRECT_URL", default="").rstrip("/"),
    "DIRECT_TOKEN": env("ONEC_DIRECT_TOKEN", default=""),
    "DIRECT_USERNAME": env("ONEC_DIRECT_USERNAME", default=""),
    "DIRECT_PASSWORD": env("ONEC_DIRECT_PASSWORD", default=""),
    "DIRECT_TIMEOUT": env.int("ONEC_DIRECT_TIMEOUT", default=20),
    # Не короче 32 символов: python -c "import secrets; print(secrets.token_urlsafe(32))"
    "API_KEY": env("ONEC_API_KEY", default=""),
    # Сотрудник (мастер или администратор), от имени которого 1С меняет
    # записи: его имя в истории записи, его точки — то, что видит 1С.
    "USER_PHONE": env("ONEC_USER_PHONE", default=""),
    # Сколько дней назад от сегодня записи ещё уходят в 1С.
    "EXPORT_DAYS_BACK": env.int("ONEC_EXPORT_DAYS_BACK", default=1),
    "BATCH_SIZE": env.int("ONEC_BATCH_SIZE", default=50),
    # Сколько записей 1С сверяет за обмен — потолок от разросшегося списка.
    "LINKED_LIMIT": env.int("ONEC_LINKED_LIMIT", default=500),
}

CELERY_BEAT_SCHEDULE["onec-direct-exchange"] = {
    "task": "apps.onec.tasks.direct_exchange",
    "schedule": 15.0,
    "options": {"expires": 15},
}

# ---------------------------------------------------------------- лендинг
# Контакты и ссылки на магазины приложений. Лежат в .env, а не в шаблоне:
# телефон и ссылки меняет не программист, и правка не должна требовать
# ни редактирования кода, ни пересборки образа.
COMPANY = {
    "NAME": env("COMPANY_NAME", default="МойАвтоСервис"),
    # Публичный адрес сайта. Нужен там, где ссылку строит сервер и
    # подставить Host из запроса нельзя: приглашение уезжает в чужой
    # мессенджер и должно вести на канонический домен, а не на тот, с
    # которого его случайно открыли.
    "SITE_URL": env("COMPANY_SITE_URL", default="https://mautoservice.ru").rstrip("/"),
    "TAGLINE": env("COMPANY_TAGLINE", default="Обслуживание автомобиля по записи"),
    "PHONE": env("COMPANY_PHONE", default="+7 (3519) 48-12-12"),
    "EMAIL": env("COMPANY_EMAIL", default="support@mautoservice.ru"),
    "WORKING_HOURS": env("COMPANY_WORKING_HOURS", default="Ежедневно 09:00–21:00"),
    # Пока приложения не опубликованы, ссылки пустые — кнопки в этом случае
    # показываются неактивными с пометкой «скоро», а не ведут в никуда.
    "APP_STORE_URL": env("COMPANY_APP_STORE_URL", default=""),
    "GOOGLE_PLAY_URL": env("COMPANY_GOOGLE_PLAY_URL", default=""),
    # Цифры в шапке витрины. По умолчанию нули, а ноль шаблон не показывает:
    # на сайте должна стоять только реальная цифра заказчика. Выдуманная
    # по умолчанию «14 000 машин» попадала на живой сайт, если переменную
    # забыли, — а это уже недостоверная реклама, а не оформление.
    "YEARS_ON_MARKET": env.int("COMPANY_YEARS_ON_MARKET", default=0),
    "CARS_SERVED": env.int("COMPANY_CARS_SERVED", default=0),
    # Оценка клиентов и где она взята («Яндекс Картах»). Отзывов система
    # не собирает, поэтому число — только с внешней площадки, с источником.
    # Строкой, а не env.float: пустое `COMPANY_RATING=` из примера роняло
    # бы старт всего сайта, а «4,9» с запятой — естественная запись.
    "RATING": float(env("COMPANY_RATING", default="").replace(",", ".") or 0),
    "RATING_SOURCE": env("COMPANY_RATING_SOURCE", default=""),
    # Реквизиты в подвале. Нужны не для красоты: операторы связи при
    # регистрации имени отправителя SMS проверяют, что на сайте «при беглом
    # осмотре» видно, чьё это юрлицо или ИП. Без них заявку отклоняют.
    # Пустые значения просто не показываются.
    "LEGAL_NAME": env("COMPANY_LEGAL_NAME", default="ИП Жизнин Данил Викторович"),
    "INN": env("COMPANY_INN", default="744516225352"),
    "OGRN": env("COMPANY_OGRN", default="316745600206946"),
    "LEGAL_ADDRESS": env(
        "COMPANY_LEGAL_ADDRESS",
        default="455000, Челябинская обл., г. Магнитогорск, ул. Первомайска, 6-8",
    ),
}

PRIVACY_POLICY_APPROVED = env.bool("PRIVACY_POLICY_APPROVED", default=False)

# ------------------------------------------------- мобильное приложение
# Нужно для Android App Links: по `/.well-known/assetlinks.json` система
# проверяет, что домен признаёт приложение своим, и только тогда открывает
# ссылку-приглашение в нём, а не в браузере.
ANDROID_APP = {
    "PACKAGE": env("ANDROID_PACKAGE", default="ru.autoservice.client"),
    # SHA-256 отпечатки сертификата подписи, через запятую. У отладочной и
    # релизной сборки они разные, а в Google Play подписывает сам Google —
    # там отпечаток берётся из консоли, раздел «Целостность приложения».
    "FINGERPRINTS": env.list("ANDROID_CERT_FINGERPRINTS", default=[]),
}

# ---------------------------------------------------------------- logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {name}:{lineno} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "verbose"},
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django.db.backends": {
            "level": "WARNING",
            "handlers": ["console"],
            "propagate": False,
        },
        "apps": {
            "level": "DEBUG" if DEBUG else "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
    },
}

# Temporary synthetic preview for provider review; no authentication bypass.
REVIEW_DEMO_ENABLED = env.bool("REVIEW_DEMO_ENABLED", default=False)

# Switch after selecting and checking the five imported services.
BOOKING["FLAT_SERVICES"] = env.bool("BOOKING_FLAT_SERVICES", default=False)
GARAGE["ONEC_MODELS_ONLY"] = env.bool("GARAGE_ONEC_MODELS_ONLY", default=False)
