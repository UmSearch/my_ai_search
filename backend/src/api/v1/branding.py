from fastapi import APIRouter

from src.config import settings

branding_router = APIRouter(prefix="/branding", tags=["Branding"])


@branding_router.get("")
async def get_branding():
    """White-label конфигурация: имя продукта, компании, логотип, акцентный цвет.

    Задаётся переменными окружения BRAND_* — один деплой перепродаётся
    другому клиенту без правки кода.
    """
    return {
        "product_name": settings.BRAND_PRODUCT_NAME,
        "company_name": settings.BRAND_COMPANY_NAME,
        "tagline": settings.BRAND_TAGLINE,
        "logo_url": settings.BRAND_LOGO_URL,
        "primary_color": settings.BRAND_PRIMARY_COLOR,
    }
