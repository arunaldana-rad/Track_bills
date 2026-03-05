from django.contrib import admin
from django.urls import path, include

from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path("admin/", admin.site.urls),

    # Django built-in login/logout
    path("accounts/", include("django.contrib.auth.urls")),

    # Our app URLs
    path("", include("billing.urls")),
    path("", include("accounts.urls")),

    path("autocomplete/", include("billing.autocomplete_urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)