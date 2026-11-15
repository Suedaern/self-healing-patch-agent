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
| 2 | GitHub entegrasyonu: webhook, HMAC, REST istemcisi, log indirme | ✅ |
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
| `POST /webhooks/github` | GitHub `workflow_run` webhook'u (HMAC-SHA256 ile korunur) |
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

## GitHub webhook kurulumu

1. Depoda **Settings → Webhooks → Add webhook**:
   - *Payload URL*: `https://<sunucu>/webhooks/github` (yerel geliştirmede smee.io veya cloudflared tüneli)
   - *Content type*: **`application/json`** (form-encoded desteklenmez → `415`)
   - *Secret*: güçlü rastgele bir değer → aynı değeri `GITHUB_WEBHOOK_SECRET` olarak ayarlayın
   - *Events*: **Let me select individual events → Workflow runs**
2. `GITHUB_REPOSITORY=owner/name` ayarlayın; başka depolardan gelen olaylar yok sayılır.
3. İsteğe bağlı: `GITHUB_ALLOWED_WORKFLOWS=["CI"]` ile yalnızca belirli workflow'lar.

Webhook yanıtları:

| Durum | HTTP | Açıklama |
|---|---|---|
| `accepted` | 202 | Başarısız `workflow_run` kaydedildi ve kuyruğa alındı (`run_id` döner) |
| `ignored` | 200 | Farklı event/action/conclusion, izin verilmeyen repo/workflow veya `self-healing/*` dalı (`reason` döner) |
| `duplicate` | 200 | Aynı `X-GitHub-Delivery` veya aynı workflow run zaten kayıtlı |
| `pong` | 200 | `ping` olayı |
| hata | 400 / 401 / 413 / 415 / 503 | Eksik header veya geçersiz payload / imza yok ya da hatalı / gövde çok büyük / yanlış content type / secret tanımlı değil veya kuyruk dolu |

Webhook yalnızca doğrulama ve kayıt yapar; GitHub API çağrıları ve log indirme arka plan
worker'ında çalışır. Her run'ın durumu ve hata nedeni (`failure_reason`) veritabanında tutulur.

### GitHub token izinleri (fine-grained PAT, yalnızca hedef depo)

| İzin | Seviye | Neden |
|---|---|---|
| Metadata | Read | Zorunlu |
| Actions | Read | Workflow run, job ve log okuma |
| Contents | Read and write | Kaynak dosya okuma; onarım dalı oluşturma (FAZ 4–6) |
| Pull requests | Read and write | PR açma (FAZ 6) |

İstemci yalnızca `self-healing/*` adlı dallar oluşturabilir; merge, silme veya force-push
işlemi içermez. Hedef depoda `main` için branch protection (zorunlu inceleme) önerilir.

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
├── services/
│   ├── run_service.py          # run/attempt yaşam döngüsü
│   ├── webhook_service.py      # olay filtreleme, idempotency, run kaydı
│   ├── repair_pipeline.py      # arka plan pipeline'ı (doğrulama, log alma)
│   └── log_archive.py          # güvenli ZIP işleme → yapılandırılmış loglar
├── infrastructure/
│   ├── database/               # engine, ORM tabloları, repository'ler
│   ├── github/                 # REST istemcisi, hata tipleri, fabrika
│   └── storage/artifacts.py    # run başına artifact dosyaları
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
- Webhook: HMAC-SHA256 (`X-Hub-Signature-256`) sabit zamanlı doğrulama; secret yoksa endpoint
  kapalı (503); imzasız istekler veritabanına yazılmaz; gövde boyutu akış sırasında sınırlanır.
- Delivery ID ve workflow run bazlı idempotency (veritabanı kısıtlarıyla, yarış durumunda da).
- `self-healing/*` dallarındaki başarısızlıklar yok sayılır (sonsuz döngü koruması).
- GitHub token'ı yalnızca `api.github.com`'a gider; log indirmedeki imzalı yönlendirme
  URL'leri kimlik bilgisi olmadan, yalnızca HTTPS üzerinden ve boyut sınırıyla indirilir.
- Log arşivleri diske açılmaz; path traversal, mutlak yol, symlink, şifreli ve tekrarlı girdiler
  reddedilir; arşiv/girdi/toplam boyut ve sıkıştırma oranı (zip bomb) sınırlanır.
- Saklanan yapılandırılmış loglar secret maskelemesinden geçer.

## Bilinen sınırlılıklar

- Arka plan kuyruğu süreç içidir; süreç yeniden başlarsa yarım kalan run'lar `FAILED`
  (`interrupted`) olarak kapatılır ve retry ile yeniden başlatılabilir.
- Şema `create_all` ile oluşturulur: yeni tablolar eklenir ama mevcut tablolardaki değişiklikler
  uygulanmaz. FAZ 2 `runs` tablosundaki indeksi değiştirdi; FAZ 1'den kalan bir yerel
  `data/app.db` varsa silinmelidir. Şema değişiklikleri için ileride Alembic eklenecektir.
- Kuyruk doluyken gelen olay `FAILED (queue_full)` olarak kaydedilir ve 503 döner; GitHub'ın
  aynı delivery'yi yeniden göndermesi `duplicate` sayılır. Yeniden deneme retry endpoint'iyle
  yapılacaktır (FAZ 6).
- FAZ 2 sonunda pipeline log alma aşamasında durur ve run'ı açık bir nedenle
  (`analysis_unavailable`) `FAILED` olarak kapatır; analiz aşaması FAZ 3'te eklenecektir.
