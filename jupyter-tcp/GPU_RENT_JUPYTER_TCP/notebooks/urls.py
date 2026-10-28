from django.urls import path
from . import agent_views, views

app_name = 'notebooks'
urlpatterns = [
    path('rentals/<int:rental_id>/status/',views.status,name='status'),
    path('rentals/<int:rental_id>/launch/',views.launch,name='launch'),
    path('rentals/<int:rental_id>/download/',views.download,name='download'),
    path('agent/hosts/<int:host_id>/checkpoint/<str:runtime_id>/<int:sequence>/',agent_views.checkpoint,name='checkpoint'),
    path('agent/hosts/<int:host_id>/<str:operation>/', agent_views.agent_endpoint, name='agent'),
]
