from django.conf import settings
from django.core.management.base import BaseCommand

from core import retention


class Command(BaseCommand):
    help = "清除結束超過保存期限(FILE_RETENTION_DAYS)的上傳檔與成果;排程器未執行時可手動使用"

    def handle(self, *args, **options):
        count = retention.purge_expired_files()
        self.stdout.write(f"已清除 {count} 個檔案(保存期限 {settings.FILE_RETENTION_DAYS} 天)")
