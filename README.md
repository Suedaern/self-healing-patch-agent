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
| 3 | Hata sınıflandırma, context builder, LLM katmanı, ölçüm altyapısı | ✅ |
| 4 | Güvenli patch üretimi, doğrulama, izole Git dalında uygulama, Alembic | ✅ |
| 5 | Docker test runner ve onarım döngüsü | ⏳ |
| 6 | Pull Request ve uçtan uca entegrasyon | ⏳ |
| 7 | Dağıtım, CI, dokümantasyon | ⏳ |

Mimari ayrıntılar: [docs/architecture.md](docs/architecture.md)

## Teknolojiler

Python 3.13 · FastAPI · Pydantic v2 / pydantic-settings · SQLAlchemy 2 + SQLite · httpx ·
pytest · Ruff · mypy (strict) · Docker · Ollama / OpenAI-uyumlu API

## Kurulum (geliştirme)

Gereksinimler: Python ≥ 3.12 (3.13.3 ile test edildi), Git, analiz için Ollama veya OpenAI-uyumlu
bir API. Sonraki fazlar için Docker.

```bash
git clone <repo-url> self-healing-patch-agent
cd self-healing-patch-agent
python -m venv .venv
# Windows (Git Bash): source .venv/Scripts/activate   |   PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env      # değerleri düzenleyin; .env asla commit edilmez
```

VS Code kullanıyorsanız yorumlayıcı olarak `.venv` seçin (*Python: Select Interpreter*).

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
için [.env.example](.env.example) dosyasına bakın. `.env` içinde boş bırakılan değer (`KEY=`)
"ayarlanmamış" sayılır ve varsayılan kullanılır. Önemli noktalar:

- `APP_ENV=production` iken `ADMIN_API_KEY`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_TOKEN`,
  `GITHUB_REPOSITORY` ve `LLM_MODEL` zorunludur; eksikse uygulama açılışta anlaşılır bir hatayla durur.
- `LLM_PROVIDER=openai_compatible` için `LLM_API_BASE_URL` zorunludur.
- `MAX_REPAIR_ATTEMPTS` varsayılan 3'tür (1–10).
- `PATCH_FORMAT`: `search_replace` (varsayılan; LLM eski/yeni blok verir, diff'i sistem üretir) veya
  `unified_diff` (LLM diff'i kendisi yazar). İkisi de aynı güvenlik doğrulamasından geçer (FAZ 4).
- `ADMIN_API_KEY` boşsa yönetim API'si kapalı kalır (fail-closed).
- Geçersiz `PROMPT_VERSION` uygulamanın açılışında hata verir.

## Hata analizi ve LLM

Başarısız bir run için arka plan pipeline'ı şu adımları izler:

1. **Deterministik sınıflandırma** ([log_analyzer.py](app/services/log_analyzer.py)): loglar
   temizlenir (ANSI, zaman damgaları, tekrarlar); Python traceback'leri, pytest çıktıları ve
   pip/poetry çözümleme hataları ayrıştırılır. Kategoriler: `SYNTAX_ERROR`, `IMPORT_ERROR`,
   `MODULE_NOT_FOUND`, `ATTRIBUTE_ERROR`, `NAME_ERROR`, `PYTEST_ASSERTION_FAILURE`,
   `DEPENDENCY_CONFLICT`, `UNKNOWN`. Her bulgu dosya, satır, mesaj ve kanıt log satırlarını içerir.
   Birden fazla hata varsa kök nedene en yakın olan seçilir (bağımlılık → sözdizimi → eksik modül →
   import → isim/öznitelik → assertion); eşit öncelikte farklı kategoriler `UNKNOWN (ambiguous)`
   olur. `UNKNOWN` varsayılan olarak LLM'e gönderilmez ve run `UNSUPPORTED` biter.
2. **Repository context** ([context_builder.py](app/services/context_builder.py)): yalnızca hatayla
   ilişkili dosyalar ve kod parçaları seçilir (hata satırını içeren fonksiyon, import bloğu,
   bağımlılık dosyaları, başarısız testin import ettiği tanımlar). Dosya/parça/token bütçeleri
   uygulanır; her parça için dosya yolu, satır aralığı ve seçilme gerekçesi kaydedilir.
   Hassas dosyalar, symlink'ler, repo dışı yollar ve binary dosyalar okunmaz.
3. **LLM analizi** ([analysis_agent.py](app/agents/analysis_agent.py)): sürümlü prompt şablonları
   ([app/agents/prompts/](app/agents/prompts/)), güvenilmeyen veriler için sınır işaretleri,
   Pydantic şema doğrulaması, bozuk JSON için sınırlı onarım denemesi, dosya yolu doğrulaması.

Kaynak kod, run için oluşturulan izole klondan (hatanın oluştuğu commit) okunur.
Başarılı analiz patch aşamasına devredilir. **Analiz başarısı onarım başarısı değildir.**

### Model değiştirme

Sağlayıcı ve model yalnızca ortam değişkenleriyle seçilir; kod değişikliği gerekmez:

```env
# Yerel Ollama
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
LLM_MODEL=qwen2.5-coder:7b

# OpenAI uyumlu herhangi bir API (vLLM, LM Studio, llama.cpp server, barındırılan servisler)
LLM_PROVIDER=openai_compatible
LLM_API_BASE_URL=https://<host>/v1
LLM_API_KEY=<anahtar>
LLM_MODEL=<model-adı>
```

Ollama kurulumu: <https://ollama.com> → `ollama pull qwen2.5-coder:7b` (veya donanımınıza uygun
başka bir model, ör. `qwen2.5-coder:3b`). Sistem belirli bir modelin kurulu olduğunu varsaymaz;
model yoksa run `llm_model_not_found` koduyla ve `ollama pull <model>` ipucuyla `FAILED` olur.
Tekrarlanabilir deneyler için `LLM_TEMPERATURE=0` ve `LLM_SEED=42` önerilir.

### Analiz çıktısı

```json
{
  "error_category": "NAME_ERROR",
  "root_cause": "...", "explanation": "...", "proposed_fix": "...",
  "affected_files": ["src/calc.py"], "evidence": ["NameError: name 'c' is not defined"],
  "confidence": 0.9, "is_supported": true, "requires_human_review": false, "limitations": []
}
```

`confidence` modelin **kendi bildirdiği** değerdir; kalibre edilmiş bir başarı olasılığı değildir.
Bağlamda olmayan dosya yolları atılır ve insan incelemesi zorunlu kılınır; güvensiz veya hassas
dosya yolu içeren çıktı tamamen reddedilir.

### Ölçümler ve dışa aktarma

Her analiz adımı (başarılı veya başarısız) `analysis_records` tablosuna yazılır: sağlayıcı/model,
generation ayarları, prompt sürümü ve hash'i, girdi hash'i (aynı girdiyi farklı modellerle
karşılaştırmak için), sınıflandırıcı/model/nihai kategori, şema doğrulama sonucu, JSON deneme
sayısı, token sayıları (yalnızca sağlayıcı bildirirse; tahmin ayrı kolonda), LLM süresi, context
oluşturma süresi, toplam analiz süresi, context boyutu ve hata kodları. Alan tanımları:
[docs/architecture.md §11](docs/architecture.md).

```bash
python scripts/export_metrics.py --output results/analysis.csv
python scripts/export_metrics.py --experiment-id qwen-7b --format jsonl --output qwen.jsonl
```

Her run için `ARTIFACTS_DIR/<run_id>/` altında `workflow_logs.json`, `analysis.json` ve modele
gönderilen tam prompt ile ham yanıtları içeren `analysis_prompt.json` saklanır.

## Patch üretimi ve izole uygulama

```text
ValidatedAnalysis → PatchGenerationAgent → şema doğrulaması → PatchValidator (güvenlik)
  → izole Git çalışma alanı → atomik uygulama (git apply) → gerçek git diff doğrulaması
  → yerel commit (self-healing/<run-id>) → patch.diff / patch.json artifact'leri
```

- **İki format** (`PATCH_FORMAT`):
  - `block_replacement` (varsayılan): model dosya + eski blok + yeni blok döndürür. Eski blok doğrulanmış
    base dosyada **tam olarak bir kez** bulunmalıdır; sıfır eşleşme `block_not_found`, birden fazla
    eşleşme `block_ambiguous` ile reddedilir. Yeni içerik deterministik olarak üretilir.
  - `unified_diff`: model diff yazar; katı parser fuzz/offset kabul etmez, hunk'lar yalnızca
    belirtilen satırda ve birebir eşleşirse uygulanır.
  - Her iki format da aynı kanonik `difflib` diff'ine dönüştürülür: eşdeğer değişiklikler aynı patch
    hash'ini üretir ve iki format adil biçimde karşılaştırılabilir.
- **Model yalnızca kendisine içeriği gösterilen dosyaları** değiştirebilir (doğrulanmış base, hedef
  commit). Güvenli bir düzeltme yoksa `declined=true` ile açıkça vazgeçebilir (run `UNSUPPORTED`).
- **Atomiklik:** tüm değişiklikler önce bellekte hesaplanıp doğrulanır; uygulamadan hemen önce base
  dosya hash'leri yeniden kontrol edilir (eşzamanlı değişiklik → `base_changed`); `git apply` ya hep
  ya hiç çalışır; çalışma ağacı değiştikten sonraki her hata `reset --hard` + `clean` ile geri alınır.
  Commit yalnızca gerçek `git diff` doğrulamadan geçerse atılır.
- **Sonuç:** başarılı bir uygulama deneme sonucunu `READY_FOR_TESTING` yapar; testler FAZ 5'te
  çalışacağı için run `FAILED (test_stage_unavailable)` ile kapanır. **Uygulanmış patch, onarılmış
  hata demek değildir.** Hiçbir push, merge veya varsayılan dala yazma işlemi yoktur.

Örnek red nedenleri (`patch_rejected: <kod>`): `block_not_found`, `block_ambiguous`,
`diff_context_mismatch`, `diff_malformed`, `path_unsafe`, `sensitive_file`, `workflow_file`,
`git_metadata`, `test_file_forbidden`, `file_not_in_context`, `binary_file`, `unsupported_operation`,
`limit_exceeded`, `duplicate_patch`, `post_apply_violation`. Tam liste: [docs/architecture.md §12](docs/architecture.md).

### Üç metrik ayrı ölçülür

| Metrik | Tanım | Durum |
|---|---|---|
| Patch Generation Rate | geçerli formatta (ve reddedilmemiş) patch / model çağrılan patch adımları | FAZ 4 |
| Patch Application Rate | güvenlik kontrollerinden geçip uygulanan patch / model çağrılan patch adımları | FAZ 4 |
| Repair Success Rate | testlerle doğrulanmış onarım | FAZ 5 (şimdilik `None`) |

```bash
python scripts/export_metrics.py --table patch --output results/patches.csv
python scripts/export_metrics.py --summary      # model ve format bazında oranlar (JSON)
```

## Veritabanı ve migration'lar (Alembic)

Şema Alembic migration'larıyla yönetilir ve uygulama açılışında otomatik olarak `head`'e yükseltilir.
**Mevcut veritabanı hiçbir zaman silinmez.** FAZ 1–3'te `create_all` ile oluşturulmuş sürüm bilgisiz
veritabanları otomatik algılanır, uygun revizyona `stamp` edilir ve oradan yükseltilir (eski enum
değerleri — `TEST_FAILURE`, `search_replace` — veri migration'ıyla dönüştürülür).

```bash
python scripts/migrate.py current
python scripts/migrate.py upgrade
python scripts/migrate.py downgrade 0003   # yalnızca açık komutla
```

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

Webhook yalnızca doğrulama ve kayıt yapar; GitHub API çağrıları, log indirme ve analiz arka plan
worker'ında çalışır. Her run'ın durumu ve hata nedeni (`failure_reason`) veritabanında tutulur.

### GitHub token izinleri (fine-grained PAT, yalnızca hedef depo)

| İzin | Seviye | Neden |
|---|---|---|
| Metadata | Read | Zorunlu |
| Actions | Read | Workflow run, job ve log okuma |
| Contents | Read and write | Kaynak dosya okuma (FAZ 3); onarım dalı oluşturma (FAZ 4–6) |
| Pull requests | Read and write | PR açma (FAZ 6) |

İstemci yalnızca `self-healing/*` adlı dallar oluşturabilir; merge, silme veya force-push
işlemi içermez. Hedef depoda `main` için branch protection (zorunlu inceleme) önerilir.

## Testler ve kalite kontrolleri

```bash
pytest                         # unit + integration + mock E2E (gerçek GitHub/LLM/Docker gerektirmez)
pytest --cov --cov-report=term-missing
ruff check . && ruff format --check .
mypy
```

Pytest işaretleri: `live` (gerçek GitHub/LLM kimlik bilgisi gerekir) ve `docker` (Docker daemon
gerekir) varsayılan olarak çalıştırılmaz; ör. `pytest -m docker`. Git çalışma alanı testleri `git`
gerektirir (yoksa atlanır). Symlink testleri, symlink oluşturma yetkisi olmayan Windows ortamlarında
atlanır (Linux CI'da çalışır); Windows junction testleri yalnızca Windows'ta çalışır. Patch parser
ve yol politikası Hypothesis ile property-based olarak da test edilir.

## Proje yapısı (güncel)

```text
app/
├── main.py                     # uygulama fabrikası, bağımlılık bağlantıları, lifespan
├── api/                        # HTTP katmanı: route'lar, şemalar, hata formatı, bağımlılıklar
├── core/                       # config, logging, security, file_policy, http, exceptions
├── domain/                     # enum'lar, durum makinesi, domain modelleri, portlar (saf, I/O yok)
├── agents/                     # analiz ve patch ajanları, çıktı şemaları, sürümlü prompt'lar
├── llm/                        # sağlayıcı arayüzü, Ollama, OpenAI-uyumlu, mock, fabrika
├── services/
│   ├── run_service.py          # run/attempt yaşam döngüsü
│   ├── webhook_service.py      # olay filtreleme, idempotency, run kaydı
│   ├── repair_pipeline.py      # arka plan pipeline'ı (doğrulama, log alma, analiz)
│   ├── log_archive.py          # güvenli ZIP işleme → yapılandırılmış loglar
│   ├── log_analyzer.py         # deterministik hata sınıflandırma
│   ├── context_builder.py      # hatayla ilişkili kod parçalarının seçimi
│   ├── analysis_service.py     # analiz aşaması (kayıt, artifact, durum geçişleri)
│   ├── patch_service.py        # patch aşaması (üretim, doğrulama, atomik uygulama, kayıt)
│   ├── patching/               # şemalar, blok değiştirme, katı diff parser, kanonik diff, PatchValidator
│   ├── stage_support.py        # aşamalar için ortak durum geçişi / iptal yardımcıları
│   ├── metrics_export.py       # ölçüm kayıtlarını CSV/JSONL'e aktarma
│   └── metrics_summary.py      # Patch Generation / Application Rate özetleri
├── infrastructure/
│   ├── database/               # engine, ORM, repository'ler, Alembic migration'ları, migrator
│   ├── git/                    # sertleştirilmiş git runner, izole çalışma alanı
│   ├── github/                 # REST istemcisi, hata tipleri, fabrika
│   ├── source/providers.py     # yerel / GitHub Contents kaynak okuyucuları
│   └── storage/artifacts.py    # run başına artifact dosyaları
└── workers/queue.py            # arka plan iş kuyruğu (JobQueue protokolü + in-process)
scripts/export_metrics.py       # ölçüm kayıtlarını dışa aktarma / oran özetleri
scripts/migrate.py              # şema yönetimi (upgrade / current / downgrade)
tests/
├── unit/                       # saf modüller
├── integration/                # SQLite, servisler, sağlayıcılar (respx), FastAPI, mock E2E
└── fixtures/logs/              # gerçekçi CI log örnekleri
docs/architecture.md
```

## Güvenlik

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
- Saklanan yapılandırılmış loglar ve kod parçaları secret maskelemesinden geçer.
- Repository okumaları ortak yol politikasından geçer ([file_policy.py](app/core/file_policy.py)):
  traversal, mutlak yol, symlink/junction ile repo dışına çıkış reddedilir; `.env`, anahtar,
  sertifika, credential ve `.git/` dosyaları hiçbir zaman okunmaz.
- Log ve kaynak kod güvenilmeyen veri olarak ele alınır: prompt'ta içerikten türetilen ve tahmin
  edilemeyen sınır işaretleri arasına konur, içerideki işaret benzeri diziler etkisizleştirilir,
  sistem talimatı bu bloklardaki talimatların uygulanmamasını açıkça belirtir.
- LLM çıktısı güvenilmeyen veridir: şema ve dosya yolu doğrulamasından geçer; hiçbir çıktı
  çalıştırılmaz.
- Patch güvenlik politikası ([validator.py](app/services/patching/validator.py)) üç aşamada
  uygulanır: beyan edilen yollar, bellekte hesaplanan değişiklikler ve uygulama sonrası **gerçek**
  `git diff`. Hassas dosyalar, `.github/workflows/**` ve `.github/actions/**`, git metadata
  (`.git/`, `.gitattributes`, `.gitmodules`), test dosyaları (varsayılan), binary dosyalar, dosya
  oluşturma/silme/yeniden adlandırma/mod değişikliği reddedilir; dosya, satır ve bayt limitleri vardır.
- Git komutları shell olmadan, argüman listesi ve timeout ile çalışır; kullanıcının global/sistem
  git yapılandırması (alias, hook, filtre, credential helper) yok sayılır, hook dizini boştur,
  symlink'ler gerçek dosya olarak açılır, yalnızca `file` ve `https` protokollerine izin verilir.
  Token URL'ye veya `.git/config`'e yazılmaz; yalnızca GitHub host'una giden isteklerde header olarak
  ortam değişkeniyle iletilir.
- Çalışma alanı run başına ayrı bir klondur; varsayılan dal ve kaynak depo değiştirilmez, mevcut
  dallar yeniden kullanılmaz; push/merge/force işlemi kod tabanında yoktur.

## Bilinen sınırlılıklar

- Arka plan kuyruğu süreç içidir; süreç yeniden başlarsa yarım kalan run'lar `FAILED`
  (`interrupted`) olarak kapatılır ve retry ile yeniden başlatılabilir.
- SQLite'ta Alembic `ALTER` işlemleri batch modunda (tablo yeniden oluşturma) yapılır; büyük
  tablolarda yavaş olabilir. Downgrade'ler yalnızca açık komutla çalıştırılır ve FAZ 4 tablolarını
  siler. Ayrıntılar: [docs/architecture.md §12.7](docs/architecture.md).
- Kuyruk doluyken gelen olay `FAILED (queue_full)` olarak kaydedilir ve 503 döner; GitHub'ın
  aynı delivery'yi yeniden göndermesi `duplicate` sayılır. Yeniden deneme retry endpoint'iyle
  yapılacaktır (FAZ 6).
- FAZ 4 sonunda pipeline patch uygulandıktan sonra durur (`test_stage_unavailable`); Docker
  testleri ve test sonucuna göre yeniden deneme döngüsü FAZ 5'te. Patch reddi şimdilik run'ı
  sonlandırır (yeniden deneme yok).
- Çalışma alanları `WORKSPACES_DIR` altında run başına tutulur ve otomatik temizlenmez (FAZ 5
  testleri ve inceleme için); disk kullanımı izlenmelidir.
- UNIFIED_DIFF modunda eklenen satırlar dosyanın satır sonu stilini alır; yalnızca satır sonu
  değiştiren (CRLF→LF) bir değişiklik ifade edilemez (Hypothesis ile bulundu, belgelendi).
- Büyük dosyalar modele alıntı (excerpt) olarak gösterilir; alıntı da bütçeye sığmazsa dosya
  düzenlenemez.
- Token tahmini `karakter/4` yaklaşımıdır (tokenizer kullanılmaz); gerçek token sayısı yalnızca
  sağlayıcı bildirdiğinde kaydedilir.
- Sınıflandırıcı kural tabanlıdır; desteklenen formatlar dışındaki loglarda `UNKNOWN` döner.
- Prompt injection önlemleri riski azaltır ama ortadan kaldırmaz; bu nedenle çıktı doğrulaması
  ve yama güvenlik politikası ayrı katmanlar olarak korunur.
