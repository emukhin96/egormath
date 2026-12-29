"""Адреса хоста викторин (quiz/middleware.py), не основного сайта."""
from django.contrib.auth import views as auth_views
from django.urls import path, re_path

from core import views as core_views
from livefile import views as livefile_views

from . import views_host, views_play

handler403 = 'quiz.views_host.denied'

urlpatterns = [
    path('healthz', core_views.healthz, name='healthz'),
    path('robots.txt', core_views.robots_txt, name='robots_txt'),
    path('accounts/login/', views_host.LoginView.as_view(), name='login'),
    path('accounts/logout/', auth_views.LogoutView.as_view(next_page='login'), name='logout'),
    path('', views_host.index, name='index'),
    path('sets/new/', views_host.set_new, name='set_new'),
    path('sets/condition/', views_host.condition_check, name='condition_check'),
    path('sets/mask/', views_host.mask_view, name='mask_view'),
    path('sets/mask/draft/', views_host.mask_draft, name='mask_draft'),
    path('sets/mask/check/', views_host.mask_check, name='mask_check'),
    path('sets/<int:pk>/', views_host.set_edit, name='set_edit'),
    path('sets/<int:pk>/save/', views_host.set_save, name='set_save'),
    path('sets/<int:pk>/copy/', views_host.set_copy, name='set_copy'),
    path('sets/<int:pk>/delete/', views_host.set_delete, name='set_delete'),
    path('sets/<int:pk>/launch/', views_host.launch, name='launch'),
    path('host/<int:pk>/', views_host.host, name='host'),
    path('host/<int:pk>/state/', views_host.host_state, name='host_state'),
    path('host/<int:pk>/command/', views_host.host_command, name='host_command'),
    path('screen/<str:token>/', views_play.screen, name='screen'),
    path('screen/<str:token>/state/', views_play.screen_state, name='screen_state'),
    path('g/<str:code>/state/', views_play.play_state, name='play_state'),
    path('g/<str:code>/join/', views_play.join, name='join'),
    path('g/<str:code>/answer/', views_play.answer, name='answer'),
    path('g/<str:code>/signal/', views_play.signal, name='signal'),
    path('g/<str:code>/beat/', views_play.beat, name='beat'),
    path('g/<str:code>/leave/', views_play.leave, name='leave'),
    # На проде файлы-версии отдаёт Caddy, сюда запрос приходит только от runserver
    path('live/<str:token>.txt', livefile_views.serve, name='live_file'),
    path('img/', views_host.image_upload, name='image_upload'),
    path('img/<str:token>', views_host.image, name='image'),
    # Короткий адрес игры: game.egor.am/K7MA, регистр не важен
    re_path(r'^(?P<code>[A-Za-z0-9]{4})/?$', views_play.play, name='play'),
]
