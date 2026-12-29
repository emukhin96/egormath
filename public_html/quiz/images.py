"""Картинки вопросов: приём, копия для экранов, уборка.

Экраны получают копию до 2000 точек без сведений о съёмке; исходник остаётся
на диске. Адрес с длинным случайным токеном открыт без входа: участники
не регистрируются.
"""
import io
import secrets
import threading
from datetime import timedelta

from django.core.files.base import ContentFile
from django.db import IntegrityError
from django.urls import reverse
from PIL import Image, ImageCms, ImageOps

from .models import QuizImage

MAX_BYTES = 10 * 1024 * 1024
# JPEG уменьшается уже при чтении, а PNG и WebP целиком ложатся в память (4 байта
# на точку и копия), контейнер же на 700 МБ и общий с сайтом
MAX_PIXELS = {'jpg': 50_000_000, 'png': 24_000_000, 'webp': 24_000_000}
MAX_SIDE = 2000
# Картинку выбирают раньше, чем сохраняют набор: сутки её никто не трогает
KEEP = timedelta(days=1)
# MPO — так Pillow называет JPEG с нескольких камер телефона
FORMATS = {'PNG': 'png', 'JPEG': 'jpg', 'MPO': 'jpg', 'WEBP': 'webp'}
OPTIONS = {'png': {'format': 'PNG', 'optimize': True}, 'jpg': {'format': 'JPEG', 'quality': 88},
           'webp': {'format': 'WEBP', 'quality': 90}}
CONTENT_TYPES = {'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp'}


# Две большие картинки сразу один процесс не разбирает
_one_at_a_time = threading.Lock()


class ImageError(ValueError):
    def __init__(self):
        super().__init__('Подходят PNG, JPG и WebP до 10 МБ')


def accept(owner, uploaded):
    if not uploaded or uploaded.size > MAX_BYTES:
        raise ImageError
    raw = uploaded.read()
    try:
        # Размер известен из заголовка: огромный файл отклоняем до распаковки
        with _one_at_a_time, Image.open(io.BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP']) as image:
            suffix = FORMATS[image.format]
            if image.width * image.height > MAX_PIXELS[suffix]:
                raise ImageError
            copied = _copy(image)
            buffer = io.BytesIO()
            copied.save(buffer, **OPTIONS[suffix])
    except ImageError:
        raise
    except Exception:
        # Pillow на испорченных файлах бросает OSError, SyntaxError, ValueError…
        raise ImageError from None
    token = secrets.token_urlsafe(24)
    image = QuizImage(owner=owner, token=token, width=copied.width, height=copied.height)
    image.original.save(f'{token}-original.{suffix}', ContentFile(raw), save=False)
    image.copy.save(f'{token}.{suffix}', ContentFile(buffer.getvalue()), save=False)
    image.save()
    return image


def _copy(image):
    image.draft(None, (MAX_SIDE, MAX_SIDE))
    if image.mode.startswith('I'):
        # 16 бит на точку: convert('L') обрезал бы значения, а не сжал
        image = image.convert('I').point(lambda value: value / 256).convert('L')
    elif image.mode not in ('L', 'LA', 'RGB', 'RGBA'):
        image = image.convert('RGBA' if 'transparency' in image.info else 'RGB')
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    image = _to_srgb(ImageOps.exif_transpose(image))
    # Новый кадр без info: ни геометки, ни модели телефона
    clean = Image.new(image.mode, image.size)
    clean.paste(image)
    return clean


def _to_srgb(image):
    """Телефоны снимают в Display P3; без профиля цвета стали бы бледнее."""
    profile = image.info.get('icc_profile')
    if not profile or image.mode not in ('RGB', 'RGBA'):
        return image
    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        return ImageCms.profileToProfile(image, source, ImageCms.createProfile('sRGB'), outputMode=image.mode)
    except (ImageCms.PyCMSError, OSError):
        return image  # профиль испорчен или не для RGB


def url(image):
    return reverse('image', args=[image.token], urlconf='quiz.urls')


def content_type(image):
    return CONTENT_TYPES[image.copy.name.rsplit('.', 1)[-1]]


def public(image):
    """Картинка для экранов и редактора."""
    return {'token': image.token, 'url': url(image), 'width': image.width, 'height': image.height}


def cleanup(now, owner=None):
    """Удаляет картинки, которых нет ни в вопросах, ни в раундах (S128).
    С ``owner`` — его картинки сразу, не дожидаясь суток."""
    unused = QuizImage.objects.filter(questions=None, rounds=None)
    unused = unused.filter(owner=owner) if owner else unused.filter(created_at__lt=now - KEEP)
    count = 0
    for image in unused:
        try:
            image.delete()
        except IntegrityError:  # и ProtectedError тоже
            continue  # картинку успели поставить в вопрос
        for file in (image.original, image.copy):
            file.storage.delete(file.name)
        count += 1
    return count
