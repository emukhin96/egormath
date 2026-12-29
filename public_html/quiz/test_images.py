"""Картинки вопросов: приём, копия, отдача, уборка (серверная часть S111–S128)."""
import io
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError
from django.test import override_settings
from django.utils import timezone
from PIL import Image, ImageCms

from . import images, sets
from .models import Game, QuizImage, Round
from .samples import sample
from .test_sets import QuizCase, teacher

MEDIA = tempfile.TemporaryDirectory(prefix='egormath-quiz-')


def picture(size=(60, 40), kind='PNG', mode='RGB', color=None, name=None, **options):
    buffer = io.BytesIO()
    Image.new(mode, size, color if color is not None else 0).save(buffer, kind, **options)
    return SimpleUploadedFile(name or f'a.{kind.lower()}', buffer.getvalue())


@override_settings(MEDIA_ROOT=MEDIA.name)
class ImageTests(QuizCase):
    def accept(self, *args, **options):
        return images.accept(self.user, picture(*args, **options))

    def upload(self, file):
        return self.client.post('/img/', {'file': file}, HTTP_HOST='game.localhost')

    def test_s111_s117_upload_and_serve(self):
        response = self.upload(picture((3000, 1500)))
        self.assertEqual(response.status_code, 200)
        image = QuizImage.objects.get()
        self.assertEqual(response.json(), {
            'token': image.token, 'url': f'/img/{image.token}', 'width': 2000, 'height': 1000})
        self.client.logout()
        served = self.get(f'/img/{image.token}')
        self.assertEqual(served['Cache-Control'], 'public, max-age=31536000, immutable')
        self.assertEqual((served['Content-Type'], served['X-Content-Type-Options']), ('image/png', 'nosniff'))
        self.assertEqual(Image.open(io.BytesIO(b''.join(served.streaming_content))).size, (2000, 1000))
        self.assertEqual(self.get('/img/unknown').status_code, 404)

    def test_big_picture_gets_copy_and_keeps_original(self):
        image = self.accept((3000, 1500))
        self.assertEqual((image.width, image.height), (2000, 1000))
        self.assertEqual(Image.open(image.copy.path).size, (2000, 1000))
        self.assertEqual(Image.open(image.original.path).size, (3000, 1500))

    def test_small_picture_is_not_enlarged(self):
        self.assertEqual(Image.open(self.accept((60, 40)).copy.path).size, (60, 40))

    def test_photo_is_turned_and_loses_metadata(self):
        exif = Image.Exif()
        exif[0x0112], exif[0x010F] = 6, 'Phone'
        image = self.accept((60, 40), 'JPEG', exif=exif)
        self.assertEqual((image.width, image.height), (40, 60))
        self.assertEqual(dict(Image.open(image.copy.path).getexif()), {})

    def test_formats_and_modes(self):
        for kind, mode in (('PNG', 'RGB'), ('PNG', 'RGBA'), ('PNG', 'P'), ('PNG', '1'), ('PNG', 'I;16'),
                           ('JPEG', 'RGB'), ('JPEG', 'L'), ('JPEG', 'CMYK'), ('WEBP', 'RGBA')):
            with self.subTest(kind=kind, mode=mode):
                image = self.accept((2500, 50), kind, mode)
                copied = Image.open(image.copy.path)
                self.assertEqual((copied.format, copied.size), (kind, (2000, 40)))

    def test_grey_16_bit_keeps_its_tone(self):
        copied = Image.open(self.accept((50, 50), 'PNG', 'I;16', 32768).copy.path)
        self.assertAlmostEqual(copied.convert('L').getpixel((5, 5)), 128, delta=1)

    def test_s114_s115_s116_unsuitable_file(self):
        heavy = picture()
        heavy.size = 10 * 1024 * 1024 + 1
        whole = picture((300, 300), color=(1, 2, 3)).read()
        bad = [SimpleUploadedFile('a.png', b'just text'), SimpleUploadedFile('a.png', b''),
               SimpleUploadedFile('a.svg', b'<svg xmlns="http://www.w3.org/2000/svg"/>'),
               SimpleUploadedFile('a.png', whole[:len(whole) // 2]), picture(kind='GIF', mode='P'), heavy]
        for file in bad:
            with self.subTest(file.name), self.assertRaises(images.ImageError):
                images.accept(self.user, file)
        response = self.upload(bad[0])
        self.assertEqual((response.status_code, response.json()),
                         (400, {'error': 'Подходят PNG, JPG и WebP до 10 МБ'}))
        self.assertEqual(self.client.post('/img/', HTTP_HOST='game.localhost').status_code, 400)
        self.assertFalse(QuizImage.objects.exists())

    def test_too_many_pixels(self):
        with self.assertRaises(images.ImageError):
            self.accept((10_000, 5_001), 'PNG', '1')

    def test_large_photo_is_shrunk_while_reading(self):
        """48 Мп целиком в памяти — сотни мегабайт, а контейнер общий с сайтом."""
        exif = Image.Exif()
        exif[0x0112] = 6
        file = picture((8000, 6000), 'JPEG', exif=exif)
        sizes = []
        original = Image.Image.thumbnail
        with patch.object(Image.Image, 'thumbnail', autospec=True,
                          side_effect=lambda image, *args, **kwargs: (sizes.append(image.size), original(image, *args, **kwargs))):
            image = images.accept(self.user, file)
        self.assertEqual((sizes, image.width, image.height), ([(4000, 3000)], 1500, 2000))
        with self.assertRaises(images.ImageError):
            self.accept((8000, 6000), 'PNG', '1')

    def test_wide_gamut_photo_becomes_srgb(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('LAB')).tobytes()
        self.assertEqual(self.accept((50, 50), 'JPEG', icc_profile=profile).width, 50)
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        copied = Image.open(self.accept((50, 50), 'PNG', color=(200, 30, 40), icc_profile=profile).copy.path)
        self.assertEqual((copied.getpixel((5, 5)), copied.info.get('icc_profile')), ((200, 30, 40), None))

    def test_cleanup_survives_picture_taken_meanwhile(self):
        self.accept()
        with patch.object(QuizImage, 'delete', side_effect=IntegrityError):
            self.assertEqual(self.sweep(), 0)

    def test_stranger_cannot_upload(self):
        self.client.logout()
        self.assertEqual(self.upload(picture()).status_code, 302)
        self.assertFalse(QuizImage.objects.exists())

    def attach(self, *found):
        return self.make(*[sample('tf') | {'image_token': image.token} for image in found])

    def sweep(self, hours=25):
        return images.cleanup(timezone.now() + timedelta(hours=hours))

    def test_replaced_picture_stays_in_round(self):
        old, new = self.accept(), self.accept()
        quiz_set = self.attach(old)
        game = Game.objects.create(host=self.user, source=quiz_set, title='Игра', code='K7MA')
        Round.objects.create(game=game, no=1, snapshot={}, image=old)
        sets.save(quiz_set, quiz_set.version, {'title': 'Набор', 'questions': [
            sample('tf') | {'image_token': new.token}]})
        self.assertEqual((self.sweep(), game.rounds.get().image), (0, old))

    def test_s121_s128_unused_picture_is_deleted(self):
        image = self.accept()
        files = [Path(image.original.path), Path(image.copy.path)]
        quiz_set = self.attach(image)
        game = Game.objects.create(host=self.user, title='Игра', code='K7MA')
        Round.objects.create(game=game, no=1, snapshot={}, image=image)
        self.assertEqual(self.sweep(), 0)
        sets.save(quiz_set, quiz_set.version, {'title': 'Набор', 'questions': [sample('tf')]})
        self.assertEqual(self.sweep(), 0)
        game.delete()
        self.assertEqual(self.sweep(hours=23), 0)
        self.assertTrue(all(file.exists() for file in files))
        self.assertEqual(self.sweep(), 1)
        self.assertFalse(any(file.exists() for file in files))

    def test_command_for_owner_deletes_at_once(self):
        """Без этого недавняя картинка не дала бы удалить учётную запись (L1)."""
        self.accept()
        other = images.accept(teacher('other'), picture())
        call_command('cleanup_quiz', owner='egor', stdout=io.StringIO())
        self.assertEqual(list(QuizImage.objects.all()), [other])
        self.user.delete()
