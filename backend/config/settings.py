from decouple import config

SECRET_KEY = config("DJANGO_SECRET_KEY", default="dev-secret-key-change-in-production")
DEBUG = config("DEBUG", default=True, cast=bool)
ALLOWED_HOSTS = config("ALLOWED_HOSTS", default="*").split(",")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "rest_framework",
    "corsheaders",
    "queue_app",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Redis 설정 (기능명세서 11.7: 큐/상태 저장소)
REDIS_URL = config("REDIS_URL", default="redis://redis:6379/0")

# 동시성 제어 (기능명세서 11.5)
MAX_CONCURRENT = config("MAX_CONCURRENT", default=10, cast=int)
MAX_ACTIVE_SESSIONS = config("MAX_ACTIVE_SESSIONS", default=MAX_CONCURRENT, cast=int)
ADMIT_RATE_PER_SEC = config("ADMIT_RATE_PER_SEC", default=5, cast=int)
INVITED_TTL_SECONDS = config("INVITED_TTL_SECONDS", default=45, cast=int)
ACTIVE_TTL_SECONDS = config("ACTIVE_TTL_SECONDS", default=300, cast=int)
# invited 과적재 방지 버퍼 (active 여유 + 버퍼까지만 invited 발급)
INVITED_BUFFER_SLOTS = config("INVITED_BUFFER_SLOTS", default=2, cast=int)

# Job TTL 정책 (기능명세서 11.6)
JOB_TTL_WAITING_SECONDS = config("JOB_TTL_WAITING_SECONDS", default=1800, cast=int)
JOB_TTL_ADMITTED_SECONDS = config("JOB_TTL_ADMITTED_SECONDS", default=600, cast=int)

# 가상 백엔드 처리 시뮬레이션 (워커에서 sleep에 사용)
AVG_PROCESSING_SECONDS = config("AVG_PROCESSING_SECONDS", default=5, cast=int)

# 클라이언트에 내려줄 기본 폴링 권장 주기 (ms, 기능명세서 11.2)
RECOMMENDED_POLL_INTERVAL_MS = config("RECOMMENDED_POLL_INTERVAL_MS", default=2000, cast=int)

# 로깅 설정 (기능명세서 §10.7 관측 가능성: Job ID 상관관계, 워커 동작 확인)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{levelname}] {asctime} {name} – {message}",
            "style": "{",
            "datefmt": "%Y-%m-%d %H:%M:%S",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        # queue_app 전체는 DEBUG까지 출력 (워커 동작 추적)
        "queue_app": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
        # Django request 로그
        "django.request": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}

CORS_ALLOW_ALL_ORIGINS = True

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
}

USE_TZ = True
