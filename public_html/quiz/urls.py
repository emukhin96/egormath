"""Адреса хоста викторин (quiz/middleware.py), не основного сайта."""
from django.urls import path

from core import views as core_views

from . import views_play

urlpatterns = [
    path('healthz', core_views.healthz, name='healthz'),
    path('robots.txt', core_views.robots_txt, name='robots_txt'),
    path('', views_play.index, name='index'),
]
