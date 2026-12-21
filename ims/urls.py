# Internship-Management-System\ims\urls.py

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from apps.core.documents import protected_upload

urlpatterns = [
    path('admin/', admin.site.urls),
    
    # Allauth URLs - KEEP THIS
    path('accounts/', include('allauth.urls')),
    
    # Your app URLs
    path('', include('apps.authentication.urls')),
    path('dashboard/', include('apps.core.urls')),
]

for directory in ('internship_documents', 'internship_certificates', 'internship_reports', 'assessment_documents'):
    urlpatterns.append(path(settings.MEDIA_URL.strip('/') + '/' + directory + '/<path:filename>', protected_upload,
                            {'directory': directory}))

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
