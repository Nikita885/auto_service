"""Страницы сайта.

Сайт — витрина, а не приложение: записываются клиенты в мобильных
приложениях или по телефону. Поэтому лендинг рендерится на сервере и
работает без JavaScript, а живой JS остаётся только там, где без него
никак — в рабочих панелях сотрудников.
"""

import hashlib
import json
import re
from urllib.parse import urlencode

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_GET
from django.views.generic import TemplateView

from apps.accounts.consent import PHONE_CONSENT_VERSION
from apps.catalog.models import ServicePoint
from apps.common.exceptions import NotFoundError
from apps.referral.services import tree as referral_tree

INVITE_CODE_RE = re.compile(r"^[A-Z0-9]{4,10}$")


def clean_invite(raw) -> str:
    """Код приглашения из адреса — только если он похож на код.

    Код попадает в манифест и ссылки; всё, что не выглядит как код, просто
    отбрасываем — подставлять в них мусор из адресной строки незачем.
    """
    code = (raw or "").strip().upper()
    return code if INVITE_CODE_RE.match(code) else ""


def detect_platform(request) -> str:
    """ios, android или other — по строке браузера.

    Нужна, чтобы предлагать ровно один способ установки: на iPhone —
    веб-приложение, на Android — Google Play. Компьютеру показываем оба:
    по нему не угадать, на какой телефон человек будет ставить.
    """
    ua = request.META.get("HTTP_USER_AGENT", "").lower()
    if any(device in ua for device in ("iphone", "ipad", "ipod")):
        return "ios"
    if "android" in ua:
        return "android"
    return "other"


def install_links(request, invite: str = "") -> dict:
    """Ссылки «установить приложение» под устройство посетителя.

    На iPhone — веб-приложение с `install=1`: оно само откроет инструкцию
    «На экран „Домой“». В ссылку Google Play код приглашения кладётся
    стандартным параметром `referrer`: приложение прочитает его после
    установки через Install Referrer, даже если ссылку открыли до того, как
    приложение стояло на телефоне.
    """
    company = settings.COMPANY
    platform = detect_platform(request)

    ios_query = {"install": "1"}
    if invite:
        ios_query["invite"] = invite
    ios_url = reverse("web:app") + "?" + urlencode(ios_query)

    play_url = company["GOOGLE_PLAY_URL"]
    if play_url and invite:
        joiner = "&" if "?" in play_url else "?"
        play_url += joiner + urlencode({"referrer": "invite=" + invite})

    browser_url = reverse("web:app")
    if invite:
        browser_url += "?" + urlencode({"invite": invite})
    if platform == "ios":
        cta = company["APP_STORE_URL"] or ios_url
    elif platform == "android":
        cta = play_url or browser_url
    else:
        cta = browser_url

    return {
        "platform": platform,
        "ios_install_url": ios_url,
        "play_url": play_url,
        "app_cta_url": cta,
    }


class CompanyMixin:
    """Название и контакты компании в контекст любой страницы сайта.

    Шапка и заголовок вкладки одинаковые на всех трёх страницах, а брать
    название из `.env` и подставлять его руками в каждом шаблоне — верный
    способ однажды переименовать компанию только на двух из них.
    """

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["company"] = settings.COMPANY
        context.update(install_links(self.request))
        return context


class LandingView(CompanyMixin, TemplateView):
    """Главная: о компании, цены, адреса, ссылки на приложения и телефон."""

    template_name = "web/landing.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["points"] = ServicePoint.objects.filter(is_active=True)
        # Прайс на витрине — справочные цены, без остатков: наличие на
        # конкретной точке клиент увидит в приложении, когда будет выбирать.
        from django.db.models import Prefetch

        from apps.catalog.models import Service, ServiceCategory

        public_services = Service.objects.filter(is_active=True, show_on_landing=True)
        if settings.BOOKING.get("FLAT_SERVICES", False):
            from apps.onec.services.public_catalog import visible_choices

            public_services = public_services.filter(
                booking_choice_id__in=visible_choices().values("pk"),
            ).order_by(
                "-booking_choice__is_featured", "booking_choice__sort_order", "booking_choice_id",
            )
        else:
            public_services = public_services.order_by("sort_order", "name")
        context["service_categories"] = ServiceCategory.objects.filter(
            is_active=True, service_point__is_active=True,
        ).select_related("service_point").prefetch_related(
            Prefetch(
                "services", to_attr="public_services",
                queryset=public_services,
            ),
        ).order_by("sort_order", "name", "service_point__name")
        context["service_categories"] = [
            category for category in context["service_categories"] if category.public_services
        ]
        # Сроки, которые витрина обещает клиенту, — из тех же настроек, по
        # которым работает сервер. Напоминание обещаем, только если такие
        # SMS вообще отправляются: их можно выключить в SMS_ENABLED_KINDS.
        context["booking"] = settings.BOOKING
        context["reminder_enabled"] = "booking_reminder" in settings.SMS["ENABLED_KINDS"]
        # Вопрос о баллах — только когда программа включена; потолок оплаты
        # баллами — из той же настройки, по которой считает мастер.
        context["referral_enabled"] = settings.REFERRAL["ENABLED"]
        context["max_discount"] = settings.REFERRAL["MAX_DISCOUNT_PERCENT"]
        return context


class MasterView(CompanyMixin, TemplateView):
    """Рабочее место мастера: записи в реальном времени, действия по ним."""

    template_name = "web/staff.html"


class ReviewDemoView(CompanyMixin, TemplateView):
    """Public synthetic preview; never authenticates a user or accesses client data."""

    template_name = "web/review_demo.html"

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "REVIEW_DEMO_ENABLED", False):
            from django.http import Http404
            raise Http404
        response = super().dispatch(request, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response


class PhoneConsentView(CompanyMixin, TemplateView):
    template_name = "web/phone_consent.html"

    def get_context_data(self, **kwargs):
        from apps.accounts.consent import PHONE_CONSENT_VERSION, phone_consent_text
        context = super().get_context_data(**kwargs)
        context.update(consent_text=phone_consent_text(), consent_version=PHONE_CONSENT_VERSION)
        return context


class TermsView(CompanyMixin, TemplateView):
    template_name = "web/terms.html"


class PrivacyView(CompanyMixin, TemplateView):
    template_name = "web/privacy.html"


class DeleteAccountPageView(CompanyMixin, TemplateView):
    template_name = "web/delete_account.html"


class AdminView(CompanyMixin, TemplateView):
    """Панель администратора: то же, что у мастера, плюс метрики по сети.

    Отдельный URL, а не флаг: администратору открывается вкладка аналитики,
    а мастеру она и не нужна, и не доступна — `/api/v1/master/metrics/`
    пускает только роль `admin`.
    """

    template_name = "web/admin.html"


class InviteView(CompanyMixin, TemplateView):
    """Страница по ссылке-приглашению: `/i/<код>`.

    Ссылку пересылают в мессенджер, и открыть её могут где угодно — с
    установленным приложением, без него, с айфона, с компьютера. Поэтому
    страница не пытается никуда перенаправлять: она показывает код,
    который человек введёт в приложении сам. На Android с настроенными
    App Links до неё дело обычно не дойдёт — система откроет приложение.

    Неизвестный код не 404: ссылка могла скопироваться не целиком, и
    объяснить это полезнее, чем показать страницу ошибки.
    """

    template_name = "web/invite.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        code = (self.kwargs.get("code") or "").strip().upper()
        context["code"] = code

        try:
            node = referral_tree.find_by_code(code)
        except NotFoundError:
            context["found"] = False
            return context

        context["found"] = True
        # Наружу только имя: по коду не должно быть видно ни телефона
        # пригласившего, ни размера его ветки.
        context["inviter_name"] = node.user.full_name or "Клиент"
        # Кнопки установки несут код: после установки приложение привяжет
        # человека само, вводить ничего не придётся.
        context.update(install_links(self.request, invite=node.code))
        return context


@require_GET
def android_assetlinks(request):
    """`/.well-known/assetlinks.json` — без него Android App Links не
    работают: система проверяет, что домен признаёт это приложение своим.

    Отпечаток подписи лежит в `.env`, а не в коде: у отладочной и релизной
    сборки он разный, ключ ещё может смениться, а выкатка ради одной
    строки — лишний повод уронить сайт. Пока отпечаток не задан, отдаём
    404: пустой или выдуманный файл Android молча считает провалом
    проверки, и отлаживать это потом очень неприятно.
    """
    android = settings.ANDROID_APP
    if not android["FINGERPRINTS"]:
        raise Http404

    return JsonResponse(
        [
            {
                "relation": ["delegate_permission/common.handle_all_urls"],
                "target": {
                    "namespace": "android_app",
                    "package_name": android["PACKAGE"],
                    "sha256_cert_fingerprints": android["FINGERPRINTS"],
                },
            }
        ],
        safe=False,
    )


# ------------------------------------------------------------ веб-приложение
#: Модули и файлы веб-приложения. Одним списком для трёх мест: карта
#: импорта на странице, предзагрузка в service worker и версия его кеша.
APP_MODULES = {
    "preact": "web/app/vendor/preact-htm.js",
    "app/lib": "web/app/lib.js",
    "app/auth": "web/app/auth.js",
    "app/booking": "web/app/booking.js",
    "app/assistant": "web/app/assistant.js",
    "app/home": "web/app/home.js",
    "app/bonus": "web/app/bonus.js",
    "app/profile": "web/app/profile.js",
    "app/cars": "web/app/cars.js",
    "app/garage": "web/app/garage.js",
    "app/scan": "web/app/scan.js",
    "app/install": "web/app/install.js",
    "app/main": "web/app/main.js",
}
APP_ASSETS = (
    "web/css/app.css",
    "web/app/app.css",
    "web/js/core.js",
    "web/app/vendor/qrcode.js",
    "web/app/icons/apple-touch-icon.png",
    *APP_MODULES.values(),
)


def _app_urls() -> dict:
    """Адреса модулей с хешем в имени (в проде) — для карты импорта.

    Относительный `import "./lib.js"` внутри модуля ушёл бы на имя без
    хеша, а nginx отдаёт `/static/` с годовым `immutable`: обновление
    никогда не доехало бы до телефона, который уже открывал приложение.
    """
    return {name: static(path) for name, path in APP_MODULES.items()}


class ClientAppView(CompanyMixin, TemplateView):
    """Веб-приложение клиента для iPhone: `/app/`.

    Те же экраны, что в приложении под Android, поверх того же API. Для
    iPhone без App Store: Safari предлагает «На экран „Домой“», и дальше
    оно запускается на весь экран с иконкой, как обычное приложение.
    """

    template_name = "web/app.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Адреса — наши собственные пути из {% static %}, экранировать в них
        # нечего; json.dumps всё равно экранирует «</» не хуже шаблона.
        context["import_map_json"] = json.dumps(
            {"imports": _app_urls()}, ensure_ascii=False
        ).replace("</", r"<\/")
        # Код приглашения уезжает в адрес манифеста, а оттуда — в start_url:
        # iPhone запоминает его при «На экран „Домой“», и установленное
        # приложение откроется уже с кодом, хотя хранилище у него своё.
        invite = clean_invite(self.request.GET.get("invite"))
        context["manifest_url"] = reverse("web:app-manifest") + (
            "?" + urlencode({"invite": invite}) if invite else ""
        )
        company = settings.COMPANY
        context["app_config"] = {
            "company": company["NAME"],
            "phone": company["PHONE"],
            "siteUrl": company["SITE_URL"],
            "swUrl": reverse("web:app-sw"),
            "icon": static("web/app/icons/icon-192.png"),
            "draftTtl": settings.BOOKING["DRAFT_TTL_SECONDS"],
            "flatServices": settings.BOOKING.get("FLAT_SERVICES", False),
            "onecModelsOnly": settings.GARAGE.get("ONEC_MODELS_ONLY", False),
            "cancelDeadline": settings.BOOKING["CANCEL_DEADLINE_MINUTES"],
            "maxDiscount": settings.REFERRAL["MAX_DISCOUNT_PERCENT"],
            # Распознаватель QR грузится только при открытии сканера.
            "qrDecoderUrl": static("web/app/vendor/jsQR.js"),
            # Android видит кнопку Google Play (с кодом приглашения в referrer).
            "playUrl": install_links(self.request, invite=invite)["play_url"],
            # Первая запись и запрос удаления доступны без установки.
            "allowBrowser": True,
            "privacyUrl": reverse("web:privacy"),
            "termsUrl": reverse("web:terms"),
            "phoneConsentUrl": reverse("web:phone-consent"),
            "phoneConsentVersion": PHONE_CONSENT_VERSION,
            "deleteAccountUrl": reverse("web:delete-account"),
        }
        return context


@require_GET
def app_manifest(request):
    """Манифест: имя, иконки и то, что приложение открывается без рамки браузера."""
    company = settings.COMPANY
    invite = clean_invite(request.GET.get("invite"))
    start_url = "/app/" + ("?" + urlencode({"invite": invite}) if invite else "")
    icons = [
        {"src": static("web/app/icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
        {"src": static("web/app/icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
        {
            "src": static("web/app/icons/maskable-512.png"),
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "maskable",
        },
    ]
    return JsonResponse(
        {
            "name": company["NAME"],
            "short_name": company["NAME"],
            "description": company["TAGLINE"],
            "lang": "ru",
            "start_url": start_url,
            "scope": "/app/",
            "display": "standalone",
            "orientation": "portrait",
            "background_color": "#030b14",
            "theme_color": "#030b14",
            "icons": icons,
        },
        content_type="application/manifest+json",
        json_dumps_params={"ensure_ascii": False},
    )


@require_GET
def app_service_worker(request):
    """Service worker веб-приложения.

    Отдаётся из `/app/`, а не из `/static/`: область действия воркера — его
    собственный путь, и из `/static/` он не видел бы страницу приложения.
    Кешировать сам файл браузеру нельзя — иначе новая версия не установится.
    """
    assets = [static(path) for path in APP_ASSETS]
    # Версия кеша меняется, когда меняется хоть один файл: в проде у них
    # в именах хеш содержимого.
    version = hashlib.sha256("|".join(assets).encode()).hexdigest()[:12]
    body = render_to_string("web/app_sw.js", {"assets": assets, "version": version})
    response = HttpResponse(body, content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/app/"
    response["Cache-Control"] = "no-cache"
    return response
