"""Адреса хоста викторин (quiz/middleware.py), не основного сайта."""
from django.contrib.auth import views as auth_views
from django.urls import path

from core import views as core_views

from . import views_host

handler403 = 'quiz.views_host.denied'

urlpatterns = [
    path('healthz', core_views.healthz, name='healthz'),
    path('robots.txt', core_views.robots_txt, name='robots_txt'),
    path('accounts/login/', views_host.LoginView.as_view(), name='login'),
    path('accounts/logout/', auth_views.LogoutView.as_view(next_page='login'), name='logout'),
    path('', views_host.index, name='index'),
    path('sets/new/', views_host.set_new, name='set_new'),
    path('sets/condition/', views_host.condition_check, name='condition_check'),
    path('sets/<int:pk>/', views_host.set_edit, name='set_edit'),
    path('sets/<int:pk>/save/', views_host.set_save, name='set_save'),
    path('sets/<int:pk>/copy/', views_host.set_copy, name='set_copy'),
    path('sets/<int:pk>/delete/', views_host.set_delete, name='set_delete'),
    path('img/', views_host.image_upload, name='image_upload'),
    path('img/<str:token>', views_host.image, name='image'),
]
