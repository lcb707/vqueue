"""
Django 관리 커맨드: 대기열 워커 실행

사용법:
  python manage.py run_worker
"""

import logging

from django.core.management.base import BaseCommand

from queue_app.services.worker import run

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "가상 대기열 백그라운드 워커를 실행합니다."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("워커를 시작합니다..."))
        try:
            run()
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("워커가 종료되었습니다."))
