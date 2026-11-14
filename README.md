# Self-Healing Patch Agent

GitHub Actions'ta başarısız olan Python CI çalıştırmalarını analiz eden, tek bir LLM ajanıyla
minimal yama üreten, yamayı ayrı bir dalda izole Docker ortamında test eden ve yalnızca testler
geçerse geliştirici incelemesi için **Pull Request** açan bir sistem.

> **Sistem hiçbir koşulda main/master dalına merge yapmaz.** Son karar her zaman geliştiricidedir.

Ders projesi ve akademik araştırma prototipidir; mühendislik standartlarında geliştirilmektedir.

## Proje durumu

| Faz | Kapsam | Durum |
|---|---|---|
| 0 | Mimari ve risk analizi | ✅ |
| 1 | Backend altyapısı: config, logging, veritabanı, durum makinesi, health/ready | ✅ |
| 2 | GitHub entegrasyonu: webhook, HMAC, loglar, dosya erişimi | ⏳ |
| 3 | Log analizi, context builder, LLM katmanı | ⏳ |
| 4 | Patch üretimi ve doğrulama | ⏳ |
| 5 | Docker test runner ve onarım döngüsü | ⏳ |
| 6 | Pull Request ve uçtan uca entegrasyon | ⏳ |
| 7 | Dağıtım, CI, dokümantasyon | ⏳ |

Mimari ayrıntılar: [docs/architecture.md](docs/architecture.md)

## Teknolojiler

Python 3.13 · FastAPI · Pydantic v2 / pydantic-settings · SQLAlchemy 2 + SQLite · httpx ·
pytest · Ruff · mypy (strict) · Docker · Ollama / OpenAI-uyumlu API

## Kurulum (geliştirme)

Gereksinimler: Python ≥ 3.12 (3.13.3 ile test edildi), Git. Sonraki fazlar için Docker ve Ollama.

```bash
git clone <repo-url> self-healing-patch-agent
cd self-healing-patch-agent
python -m venv .venv
# Windows (Git Bash): source .venv/Scripts/activate   |   PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env      # değerleri düzenleyin; .env asla commit edilmez
```

## Çalıştırma

```bash
uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

| Endpoint | Açıklama |
|---|---|
| `GET /health` | Liveness: süreç ayakta mı? Bağımlılık kontrol etmez. |
| `GET /ready` | Readiness: veritabanı erişilebilir ve arka plan worker'ı çalışıyor mu? Değilse `503`. |
| `GET /docs` | Swagger UI |
| `GET /openapi.json` | OpenAPI şeması |

Tüm hatalar tek tip bir formatta döner ve her yanıtta `X-Request-ID` başlığı bulunur:

```json
{"error": {"code": "not_found", "message": "The requested resource was not found.", "request_id": "…"}}
```

## Konfigürasyon

Tüm ayarlar environment variable'lardan (veya `.env` dosyasından) okunur. Tam liste ve açıklamalar
için [.env.example](.env.example) dosyasına bakın. Önemli noktalar:

- `APP_ENV=production` iken `ADMIN_API_KEY`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_TOKEN`,
  `GITHUB_REPOSITORY` ve `LLM_MODEL` zorunludur; eksikse uygulama açılışta anlaşılır bir hatayla durur.
- `LLM_PROVIDER=openai_compatible` için `LLM_API_BASE_URL` zorunludur.
- `MAX_REPAIR_ATTEMPTS` varsayılan 3'tür (1–10).
- `PATCH_FORMAT`: `search_replace` (varsayılan; LLM eski/yeni blok verir, diff'i sistem üretir) veya
  `unified_diff` (LLM diff'i kendisi yazar). İkisi de aynı güvenlik doğrulamasından geçer.
- `ADMIN_API_KEY` boşsa yönetim API'si kapalı kalır (fail-closed).

## Testler ve kalite kontrolleri

```bash
pytest                         # unit + integration (gerçek GitHub/LLM/Docker gerektirmez)
pytest --cov --cov-report=term-missing
ruff check . && ruff format --check .
mypy
```

Pytest işaretleri: `live` (gerçek GitHub/LLM kimlik bilgisi gerekir) ve `docker` (Docker daemon
gerekir) varsayılan olarak çalıştırılmaz; ör. `pytest -m docker`.

## Proje yapısı (güncel)

```text
app/
├── main.py                     # uygulama fabrikası, lifespan (şema, kurtarma, worker)
├── api/                        # HTTP katmanı: route'lar, şemalar, hata formatı, bağımlılıklar
├── core/                       # config, logging (redaksiyonlu), security, exceptions
├── domain/                     # enum'lar, durum makinesi, domain modelleri (saf, I/O yok)
├── services/run_service.py     # run/attempt yaşam döngüsü
├── infrastructure/database/    # engine, ORM tabloları, repository'ler
└── workers/queue.py            # arka plan iş kuyruğu (JobQueue protokolü + in-process)
tests/
├── unit/                       # saf modüller
└── integration/                # SQLite, servisler, FastAPI
docs/architecture.md
```

## Güvenlik (bu fazda uygulananlar)

- Secret'lar yalnızca environment'tan okunur, `SecretStr` ile tutulur, repr/loglarda görünmez.
- Tüm log kayıtları (mesaj, argümanlar, `extra` alanları, exception metni) GitHub token'ları,
  API anahtarları, JWT, private key, `password=…` kalıpları ve kayıtlı secret değerleri için maskelenir.
- API hata yanıtları iç ayrıntı veya girdi değeri sızdırmaz; ayrıntılar loglarda kalır.
- Yönetim endpoint'leri için sabit zamanlı `X-API-Key` karşılaştırması.
- `X-Request-ID` yalnızca güvenli karakterlerle kabul edilir (log injection'a karşı).

## Bilinen sınırlılıklar

- Arka plan kuyruğu süreç içidir; süreç yeniden başlarsa yarım kalan run'lar `FAILED`
  (`interrupted`) olarak kapatılır ve retry ile yeniden başlatılabilir.
- Şema `create_all` ile oluşturulur; şema değişiklikleri için ileride Alembic eklenecektir.
