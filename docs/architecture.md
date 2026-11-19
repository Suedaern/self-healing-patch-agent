# Mimari — CI/CD Self-Healing Patch Agent

> Durum: FAZ 4 tamamlandı (2026-11-15). Uygulama notları §9 (FAZ 1), §10 (FAZ 2), §11 (FAZ 3), §12 (FAZ 4).

## 1. Kapsam

GitHub Actions'ta başarısız olan bir Python workflow'unu alır, hatayı analiz eder,
tek bir LLM ajanıyla minimal yama üretir, yamayı ayrı bir dalda izole Docker
ortamında test eder (en fazla `MAX_REPAIR_ATTEMPTS`, varsayılan 3 deneme) ve yalnızca
testler geçerse Pull Request açar. **Sistem hiçbir koşulda merge yapmaz.**

## 2. Veri akışı

```mermaid
flowchart TD
    GH[GitHub Actions<br/>workflow_run: completed/failure] -->|webhook + HMAC| WH[POST /webhooks/github]
    WH -->|imza, repo, workflow, dal filtresi,<br/>idempotency| DB[(SQLite<br/>runs / attempts / deliveries)]
    WH -->|202 Accepted + run_id| GH
    WH --> Q[In-process iş kuyruğu]
    Q --> RC[Repair Controller<br/>durum makinesi]
    RC --> GHC[GitHub Client<br/>run, job logları, PR]
    RC --> GIT[Git Workspace<br/>clone @ head_sha]
    RC --> LA[Log Analyzer<br/>temizle, maskele, sınıflandır]
    RC --> CB[Context Builder<br/>ilgili dosya/fonksiyon, bütçe]
    LA --> AG
    CB --> AG[Repair Agent<br/>tek ajan]
    AG --> LLM[LLM Provider<br/>Ollama / OpenAI-uyumlu]
    AG -->|RepairProposal| PV[Patch Validator]
    PV -->|geçerli diff| PM[Patch Manager<br/>self-healing/fix-*]
    PM --> TR[Docker Test Runner<br/>--network none, limitler]
    TR -->|başarısız: çıktı geri bildirimi| AG
    TR -->|başarılı| PR[PR Service<br/>push + PR aç]
    PR --> GH
    RC --> DB
```

## 3. Durum makinesi

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> VALIDATING
    VALIDATING --> FETCHING_CONTEXT
    VALIDATING --> UNSUPPORTED
    FETCHING_CONTEXT --> ANALYZING
    FETCHING_CONTEXT --> UNSUPPORTED
    ANALYZING --> PATCH_GENERATED
    ANALYZING --> UNSUPPORTED: is_fixable=false
    ANALYZING --> REPAIRING: ilk deneme test öncesi başarısız
    PATCH_GENERATED --> PATCH_APPLIED
    PATCH_GENERATED --> REPAIRING: yama doğrulanamadı / uygulanamadı
    PATCH_APPLIED --> TESTING
    TESTING --> VERIFIED: testler doğruladı (FAZ 5)
    VERIFIED --> PR_CREATED: dal + draft PR (FAZ 6)
    TESTING --> REPAIRING: testler başarısız
    REPAIRING --> PATCH_GENERATED
    REPAIRING --> UNSUPPORTED
    PR_CREATED --> [*]
    FAILED --> [*]
    UNSUPPORTED --> [*]
    CANCELLED --> [*]
```

- Terminal olmayan her durumdan `FAILED` ve `CANCELLED`'a geçiş vardır (diyagramda gösterilmedi).
- `CANCELLED` spesifikasyona eklenen tek durumdur (cancel endpoint'i için gerekli).
- Deneme bütçesi biterse `REPAIRING` yerine `FAILED` (`reason=max_attempts_exceeded`).
- Geçiş tablosu kodda tek bir yerde (`app/domain/state_machine.py`) tanımlanır; geçersiz
  geçiş `InvalidStateTransition` fırlatır ve her geçiş zaman damgasıyla kaydedilir.
- **Deneme tanımı:** LLM'den alınan her yama önerisi bir denemedir; doğrulama veya
  uygulama aşamasında reddedilen yama da bütçeden düşer.
- `retry` yalnızca `FAILED`/`UNSUPPORTED` run'lar için yeni bir run oluşturur (`retry_of`
  alanıyla bağlanır); eski run'ın kayıtları değişmez (deney kayıtlarının bütünlüğü için).

## 4. Bileşenler ve sorumluluk sınırları

| Modül | Sorumluluk | Dış bağımlılık |
|---|---|---|
| `api/` | HTTP katmanı, şemalar, yetkilendirme, hata formatı | FastAPI |
| `core/config.py` | Pydantic Settings, kritik ayar doğrulama | pydantic-settings |
| `core/security.py` | HMAC doğrulama, API key, secret maskeleme | stdlib |
| `domain/` | Enum'lar, durum makinesi, saf domain modelleri | yok |
| `services/webhook_service.py` | Olay filtreleme, idempotency, run oluşturma | DB |
| `services/log_analyzer.py` | Log temizleme, maskeleme, sınıflandırma, kısaltma | yok (saf) |
| `services/context_builder.py` | Traceback→dosya eşleme, `ast` ile fonksiyon çıkarma, bütçe | yok (saf) |
| `services/patch_validator.py` | Diff güvenlik politikası | yok (saf) |
| `services/repair_controller.py` | Orkestrasyon, deneme döngüsü, dedupe | arayüzler |
| `services/pull_request_service.py` | PR gövdesi üretimi, PR açma | GitHub client |
| `agents/` | Prompt'lar, `RepairProposal` şeması, LLM çağrısı + doğrulama | LLM provider |
| `llm/` | `LLMProvider` arayüzü, Ollama ve OpenAI-uyumlu adapter | httpx |
| `infrastructure/github/` | REST istemcisi (timeout, retry, rate-limit) | httpx |
| `infrastructure/git/` | clone, dal, apply, commit, push (`subprocess`, argüman listesi) | git CLI |
| `infrastructure/docker/` | Sertleştirilmiş test konteyneri | docker CLI |
| `infrastructure/database/` | SQLAlchemy ORM + repository sınıfları | SQLAlchemy |
| `workers/` | Sınırlı kuyruk, eşzamanlılık, açılışta yarım kalan run'ları kapatma | asyncio |

Controller yalnızca arayüzlere (Protocol) bağlıdır; testlerde GitHub, LLM ve test
runner sahte implementasyonlarla değiştirilir.

## 5. Temel mimari kararlar

1. **GitHub erişimi: `httpx` ile doğrudan REST** (PyGithub yerine). Timeout/retry/rate-limit
   kontrolü bizde, `respx` ile mock'lamak kolay, senkron/asenkron ayrımı net.
2. **Arka plan işleme: in-process kuyruk** (Celery/Redis yok). Webhook 10 sn içinde `202`
   döner. Kuyruk durumu DB'de olduğundan süreç çökerse açılışta yarım run'lar
   `FAILED(reason=interrupted)` yapılır.
3. **Veritabanı: SQLAlchemy 2.0 + SQLite (WAL)**, repository katmanı arkasında.
   `DATABASE_URL` değiştirilerek PostgreSQL'e geçilebilir.
4. **Yama formatı (öneri — onay bekliyor):** LLM `edits` listesi (dosya, eski blok, yeni blok)
   döndürür; sistem `difflib` ile kanonik unified diff üretir. Diff doğrulanır,
   `git apply --check` ile denenir, PR'da gösterilir. Gerekçe: 3B–7B yerel modeller satır
   numaralı unified diff'i sıklıkla bozuk üretir. `PATCH_FORMAT=unified_diff` ile modelin
   doğrudan diff üretmesi de desteklenecek (deneylerde iki mod karşılaştırılabilir).
5. **Patch güvenlik politikası** (`patch_validator`):
   - Yol normalizasyonu; mutlak yol, `..`, sembolik link, `.git/` reddi.
   - Binary yama, mod değişikliği, yeniden adlandırma, dosya silme reddi.
   - Denylist: `.env*`, `*.pem`, `*.key`, `id_rsa*`, `.github/workflows/**`, secret içeren dosyalar.
   - Allowlist: yalnızca bağlama dahil edilen dosyalar (+ dependency hatasında `requirements*.txt`/`pyproject.toml`).
   - Varsayılan olarak test dosyaları değiştirilemez (`ALLOW_TEST_MODIFICATION=false`) — ajanın
     testi silerek/gevşeterek "geçirmesini" engellemek için.
   - Boyut sınırları: değişen dosya sayısı, satır sayısı, diff bayt boyutu.
   - Aynı yamanın (normalize diff SHA-256) tekrar uygulanması engellenir.
6. **Docker test runner, iki aşamalı:**
   1. Bağımlılık kurulumu: ağ açık, salt bağımlılıklar bir volume'a kurulur.
   2. Test: `--network none`, `--cap-drop ALL`, `--security-opt no-new-privileges`,
      `--pids-limit`, `--memory`, `--cpus`, root olmayan kullanıcı, kaynak kodun kopyası
      salt okunur bağlanır, yalnızca rapor dizini yazılabilir, `pytest --junitxml` ile
      başarısız testler yapılandırılmış olarak alınır. Konteyner timeout'ta öldürülür, her
      durumda temizlenir. Docker socket test konteynerine **asla** bağlanmaz.
7. **Sonsuz döngü koruması:** `self-healing/*` dallarından veya bot kullanıcısından gelen
   başarısız workflow'lar işlenmez.
8. **Merge koruması:** Kod tabanında merge endpoint'i çağrısı yoktur; git katmanı varsayılan
   dala push'u reddeder; test, hiçbir senaryoda merge/default-branch push yapılmadığını
   doğrular. Ek olarak hedef repoda branch protection önerilir.
9. **Yönetim API'si:** `X-API-Key` başlığı (`ADMIN_API_KEY`, `hmac.compare_digest`).
   Webhook endpoint'i yalnızca HMAC ile korunur.
10. **Tekrarlanabilir deney modu:** GitHub katmanı arayüz arkasında olduğundan aynı
    pipeline yerel fixture repolarıyla (`LocalRepositorySource`) GitHub'sız çalıştırılabilir.
    `scripts/run_experiment.py` senaryoları N kez çalıştırıp kayıtları DB/JSONL'e yazar.
11. **Dil:** Kod, tanımlayıcılar ve log mesajları İngilizce; dokümantasyon Türkçe.
12. **Windows uyumluluğu:** Klonlar `core.autocrlf=false` ile yapılır, diff'ler LF ile
    normalize edilir (CRLF kaynaklı `git apply` hatalarını önlemek için).

## 6. Dosya yapısı

```text
self-healing-patch-agent/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── routes/ (health.py, webhooks.py, runs.py, metrics.py)
│   │   ├── dependencies.py
│   │   ├── errors.py
│   │   └── schemas.py
│   ├── core/ (config.py, logging.py, security.py, exceptions.py)
│   ├── domain/ (enums.py, models.py, state_machine.py, interfaces.py)
│   ├── services/
│   │   ├── webhook_service.py
│   │   ├── log_analyzer.py
│   │   ├── context_builder.py
│   │   ├── patch_validator.py
│   │   ├── patch_service.py
│   │   ├── test_result_parser.py
│   │   ├── repair_controller.py
│   │   ├── pull_request_service.py
│   │   └── metrics_service.py
│   ├── agents/ (repair_agent.py, output_models.py, prompts/*.md)
│   ├── llm/ (base.py, ollama_provider.py, openai_compatible_provider.py, factory.py)
│   ├── infrastructure/
│   │   ├── database/ (engine.py, orm.py, repositories.py)
│   │   ├── github/client.py
│   │   ├── git/workspace.py
│   │   └── docker/test_runner.py
│   └── workers/queue.py
├── tests/ (unit/, integration/, e2e/, fixtures/, conftest.py)
├── examples/sample-python-repository/   # demo hedef repo + senaryo dalları
├── experiments/scenarios/                # deney senaryoları (yerel fixture)
├── scripts/ (trigger_run.py, run_experiment.py, export_metrics.py)
├── docker/test-runner.Dockerfile
├── docs/ (architecture.md, setup.md, security.md, usage.md, metrics.md, troubleshooting.md)
├── .github/workflows/ci.yml
├── .env.example, .gitignore, Dockerfile, docker-compose.yml
├── pyproject.toml   # bağımlılıklar + ruff + mypy + pytest ayarları
└── README.md
```

`requirements.txt` ayrı tutulmaz; tek kaynak `pyproject.toml` (kilit dosyası için
`pip-tools`/`uv` sonradan eklenebilir).

## 7. Test stratejisi (özet)

- `unit/`: saf modüller (log analyzer, sınıflandırıcı, context builder, patch validator,
  durum makinesi, PR gövdesi, LLM çıktı doğrulama, retry).
- `integration/`: FastAPI `TestClient`, `respx` ile GitHub/LLM mock, gerçek git ile patch
  uygulama, geçici SQLite, Docker runner (`@pytest.mark.docker`, Docker yoksa skip).
- `e2e/`: 7 senaryo; sahte GitHub + senaryo betikli sahte LLM + gerçek git + gerçek Docker.
- `pytest` varsayılan olarak gerçek GitHub/LLM gerektiren testleri (`@pytest.mark.live`) çalıştırmaz.

## 8. Riskler

| # | Risk | Etki | Önlem |
|---|---|---|---|
| R1 | Küçük yerel modeller (qwen2.5 3B/7B) geçersiz JSON/diff üretir | Düşük başarı oranı | Yapılandırılmış çıktı (Ollama JSON schema), edit→diff dönüşümü, tek seferlik format düzeltme isteği, OpenAI-uyumlu sağlayıcı seçeneği |
| R2 | Webhook yerel makineye ulaşamaz | Canlı demo yapılamaz | smee.io / cloudflared tüneli; `scripts/trigger_run.py` ile workflow run ID'den manuel tetikleme |
| R3 | Ajan testleri silerek/gevşeterek "düzeltir" | Sahte başarı | Test/CI dosyası değişikliği varsayılan yasak, silme yasak, metriklerde "hatalı değişiklik" ölçümü |
| R4 | Güvenilmeyen kodun çalıştırılması | Ana makine güvenliği | Sertleştirilmiş konteyner, test aşamasında ağ yok, kaynak limitleri |
| R5 | Bağımlılık kurulumu ağ gerektirir | Kurulum sırasında kötü amaçlı paket | Kurulum ayrı aşamada, kaynak kod salt okunur; yalnızca güvenilen demo repolar; dokümante edilmiş sınırlılık |
| R6 | Agent Docker Compose'da çalışırsa Docker socket gerekir | Agent konteyneri ele geçirilirse host erişimi | Geliştirmede agent'ı host'ta çalıştırma önerisi; Compose'da socket yalnızca agent'a, açıkça dokümante |
| R7 | Bot'un kendi PR'ı CI'da kırılır → kendini tetikler | Sonsuz döngü | `self-healing/*` dal ve bot aktör filtresi |
| R8 | Secret'ların LLM'e/loglara sızması | Gizlilik ihlali | Maskeleme (token kalıpları, private key, parola, e-posta), dosya denylist'i, testler |
| R9 | SQLite eşzamanlı yazma kilitleri | İşlem hatası | WAL, tek worker varsayılanı, kısa transaction'lar |
| R10 | Süreç çökmesi | Yarım kalan run'lar | Açılışta kurtarma, idempotent adımlar |
| R11 | Windows CRLF / yol ayracı farkları | Patch uygulanamaz | `autocrlf=false`, POSIX yol normalizasyonu, CI'da Linux testi |
| R12 | Az sayıda senaryo | İstatistiksel geçerlilik zayıf | Tüm denemelerin kaydı, tekrar sayısı (N), seed/model/sıcaklık kaydı, sonuç uydurmama |

## 9. Uygulama notları — FAZ 1

### 9.1 Katmanlar ve bağımlılık yönü

```text
api  ──►  services  ──►  domain (saf)
  │          │
  │          └──►  infrastructure/database  (repositories ──► orm)
  └──►  workers (JobQueue)
```

- `domain` hiçbir katmanı import etmez (yalnızca `core.exceptions`). Durum makinesi burada.
- ORM sınıfları (`orm.py`) yalnızca `repositories.py` tarafından kullanılır; servisler ve API
  Pydantic domain modelleriyle (`Run`, `Attempt`, `StatusTransition`) çalışır.
- Repository'ler commit yapmaz; transaction sınırı `Database.session()` (unit of work).

### 9.2 Veritabanı şeması

| Tablo | Amaç | Önemli kısıtlar |
|---|---|---|
| `runs` | Her onarım işlemi | `delivery_id` UNIQUE (webhook tekrar koruması), `retry_of` → `runs.id`, indeksler: (repository, workflow_run_id, workflow_run_attempt), status, created_at |
| `attempts` | Her yama denemesi (patch, hash, öneri, doğrulama hataları, test sonucu, LLM gecikmesi, süre) | (run_id, number) UNIQUE, FK CASCADE |
| `run_status_transitions` | Append-only durum geçiş denetim kaydı | FK CASCADE |

- Zaman damgaları timezone-aware UTC'dir; `UTCDateTime` tipi naive değerleri reddeder.
- Enum'lar native DB enum yerine doğrulanan string olarak saklanır (SQLite/PostgreSQL taşınabilirliği).
- JSON alanları SQLAlchemy `JSON` tipiyle (PostgreSQL'de JSON/JSONB'ye eşlenebilir).
- SQLite: `foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=5000`.

### 9.3 Durum geçişleri ve eşzamanlılık

- `RunService.transition()` → `state_machine.ensure_transition()` → koşullu
  `UPDATE runs SET status=:new WHERE id=:id AND status=:expected`. Etkilenen satır yoksa
  `ConcurrentModificationError` (ör. worker ilerlerken kullanıcı iptal etti). Geçiş kaydı aynı
  transaction'da yazılır. SQLite satır kilidi desteklemediği için optimistic concurrency seçildi.
- `started_at` ilk geçişte, `finished_at` terminal duruma girişte otomatik atanır.
- `FAILED`/`UNSUPPORTED`/`CANCELLED` geçişlerinde `reason`, açıkça verilmemişse `failure_reason` olur.
- `start_attempt()` deneme numarasını koşullu `attempts_count` artışıyla ayırır; bütçe
  (`max_attempts`) aşılamaz, terminal run'da deneme açılamaz.

### 9.4 Arka plan işleri

- `JobQueue` bir `Protocol`'dür; webhook yalnızca `enqueue(RepairJob(run_id))` çağırır.
- `InProcessJobQueue`: sınırlı asyncio kuyruğu + sabit sayıda worker. Dolu kuyruk bloklamaz,
  `QueueFullError` (→ HTTP 503) fırlatır. Handler hatası worker'ı öldürmez. Worker, `run_id`'yi
  log bağlamına bağlar.
- Senkron pipeline adımları (git, docker, DB) handler içinde `asyncio.to_thread` ile çalışacaktır.
- Açılışta `recover_interrupted_runs()` terminal olmayan run'ları `FAILED(interrupted)` yapar ve
  bekleyen denemeleri `ERROR` ile kapatır.
- Redis/RQ veya Celery'ye geçiş: aynı protokolü uygulayan yeni bir sınıf; çağıranlar değişmez.

### 9.5 Health / readiness

- `/health`: bağımlılıksız liveness; DB çökse bile 200 (orkestratör sağlıklı süreci yeniden başlatmasın).
- `/ready`: DB `SELECT 1` + worker çalışıyor mu; biri başarısızsa 503 ve bileşen bazlı ayrıntı.

### 9.6 Hata formatı ve gözlemlenebilirlik

- Tüm hatalar `{"error": {"code", "message", "request_id", "details?"}}` biçimindedir.
  `AppError` alt sınıfları sabit `code`/HTTP durumu/kamuya açık mesaj taşır; iç ayrıntı yalnızca loglanır.
- Doğrulama hataları yalnızca konum ve mesaj döndürür, gönderilen değeri asla yansıtmaz.
- Loglama: `LOG_FORMAT=json` ile yapılandırılmış kayıt; her kayıtta `request_id` / `run_id`.
  Redaksiyon filtresi mesaj, argüman, `extra` alanları ve exception metnine uygulanır.

## 10. Uygulama notları — FAZ 2 (GitHub entegrasyonu)

### 10.1 Webhook akışı

```mermaid
sequenceDiagram
    participant GH as GitHub
    participant API as POST /webhooks/github
    participant WS as WebhookService
    participant DB as SQLite
    participant Q as JobQueue
    participant P as RepairPipeline (worker thread)
    GH->>API: workflow_run + X-Hub-Signature-256
    API->>API: secret var mı? · content-type · boyut · HMAC · header'lar
    API->>WS: handle(event, delivery_id, body)
    WS->>WS: parse + filtrele (event, action, conclusion, repo, workflow, dal)
    WS->>DB: tek transaction: delivery kaydı (+ run RECEIVED)
    WS->>Q: enqueue(RepairJob)
    API-->>GH: 202 accepted / 200 ignored|duplicate|pong
    Q->>P: run(run_id)
    P->>GH: GET run → stale kontrolü (VALIDATING)
    P->>GH: GET jobs, GET logs → 302 → imzalı URL (FETCHING_CONTEXT)
    P->>DB: durum + failure_reason
```

- **İmza:** `X-Hub-Signature-256` biçimi (`sha256=<64 hex>`) önce düzenli ifadeyle kontrol edilir,
  sonra `hmac.compare_digest` ile karşılaştırılır. Boş secret hiçbir zaman doğrulamaz.
- **Kayıt yalnızca kimlik doğrulamasından sonra:** imzasız istekler `webhook_deliveries` tablosuna
  yazılmaz; saldırgan delivery ID'lerini önceden "tüketip" gerçek olayları engelleyemez.
- **Filtre sırası ve nedenler:** `unsupported_event` → (geçersiz payload: 400) →
  `action_not_completed` → `conclusion_not_failure` → `repository_not_configured` /
  `repository_not_allowed` → `workflow_not_allowed` → `self_healing_branch`.
  Yalnızca `conclusion == "failure"` kabul edilir (`timed_out`, `cancelled` webhook'ta yok sayılır).
- **Idempotency (iki katman):**
  1. `webhook_deliveries.delivery_id` birincil anahtar → aynı delivery tekrar işlenmez (yok sayılan
     olaylar dahil).
  2. `runs` üzerinde `(repository, workflow_run_id, workflow_run_attempt) WHERE retry_of IS NULL`
     kısmi benzersiz indeks → farklı delivery ile gelen aynı başarısızlık ikinci run oluşturamaz.
     GitHub'da "Re-run" yapılırsa `run_attempt` artar ve yeni bir run açılır.
  Ön kontrol (SELECT) hızlı yol; yarış durumunda `IntegrityError` → `duplicate`.
- **Atomiklik:** delivery kaydı ve run aynı transaction'da; kuyruğa ekleme commit'ten sonra.
  Kuyruk doluysa run `FAILED (queue_full)`, delivery `FAILED`, yanıt 503.

### 10.2 GitHub REST istemcisi (`infrastructure/github/client.py`)

| Konu | Davranış |
|---|---|
| Kimlik doğrulama | `Authorization: Bearer`, `X-GitHub-Api-Version: 2022-11-28`, sabit `User-Agent` |
| Kapsam | Tek repository'ye bağlı; path parametreleri URL-encode edilir |
| Timeout | `GITHUB_TIMEOUT_SECONDS` (connect ≤ 10 sn) |
| Retry | Idempotent istekler: 5xx, timeout, bağlantı hatası, rate limit. `POST`: yalnızca rate limit ve bağlantı kurulamadan önceki hatalar (yan etkiyi tekrarlamamak için). Üstel backoff `base·2^n`, üst sınır 30 sn |
| Rate limit | `429` veya `403` + (`x-ratelimit-remaining: 0` / `Retry-After` / "rate limit" mesajı). Bekleme süresi `GITHUB_MAX_RATE_LIMIT_WAIT_SECONDS`'ı aşarsa beklemeden `GitHubRateLimitError` |
| Hata tipleri | 401 `GitHubAuthError`, 403 `GitHubPermissionError`, 404 `GitHubNotFoundError`, 410 `GitHubGoneError` (süresi dolmuş loglar), 409/422 `GitHubConflictError`, 5xx `GitHubServerError`, timeout/bağlantı, şema dışı yanıt `GitHubResponseError` |
| Log indirme | API `302` döner; hedef URL yalnızca HTTPS ve kimlik bilgisi içermiyorsa, **token'sız ayrı bir istemciyle** akış halinde ve `LOG_ARCHIVE_MAX_BYTES` sınırıyla indirilir |
| Yerel korumalar | Dosya yolu (traversal, mutlak yol, `\`, NUL, `.git/`), ref ve dal adı doğrulaması istek gönderilmeden yapılır; yalnızca `self-healing/*` dalı oluşturulabilir; merge/silme/force-push metodu yoktur |
| Performans | Doğrulanmış SSL context'i tüm istemcilerde paylaşılır |

Pipeline istemciye doğrudan değil `CIGateway` protokolüne (`domain/interfaces.py`) bağlıdır.

### 10.3 Log arşivi işleme (`services/log_archive.py`)

- Arşiv **diske açılmaz**; girdiler bellekte 64 KiB parçalar halinde okunur.
- Tüm arşivi reddeden durumlar: geçersiz/bozuk ZIP, `..` içeren yol, mutlak yol veya sürücü harfi,
  ters eğik çizgi, symlink, şifreli girdi, tekrarlanan girdi adı.
- Limitler: arşiv boyutu, girdi sayısı, girdi başına ve toplam boyut. Boyut sınırları başlıktaki
  beyana değil **gerçekten açılan bayta** uygulanır (yanlış beyanlı arşivlere karşı). 1 MiB üzeri
  girdilerde sıkıştırma oranı sınırı (zip bomb).
- Çıktı (`WorkflowLogs`): job → step yapısı; API job listesiyle normalize edilmiş ad üzerinden
  eşleştirilerek başarısız job ve step'ler işaretlenir. Eşleşme yoksa tüm job'lar korunur ve
  `matched_failed_jobs=false` ile işaretlenir (başarısızlığın sessizce kaybolmaması için).
  İçerik UTF-8 (hatalı baytlar değiştirilir), satır sonları LF, secret'lar maskelenmiş.
- Çıktı `ARTIFACTS_DIR/<run_id>/workflow_logs.json` olarak atomik yazılır.

### 10.4 Pipeline durumları ve hata nedenleri

| Durum | Neden kodu (`failure_reason` öneki) |
|---|---|
| `UNSUPPORTED` | `stale_event` (run yeniden çalıştırılmış, artık başarısız değil, farklı commit) |
| `FAILED` | `github_*` (yukarıdaki hata tipleri), `log_archive_invalid`, `log_archive_unsafe`, `log_archive_limit_exceeded`, `queue_full`, `internal_error`, `analysis_unavailable` (FAZ 3'e kadar) |
| `CANCELLED` | Kullanıcı iptali; pipeline bir sonraki geçişte durur ve iptal sonucunu ezmez |

Neden metinleri secret maskelemesinden geçer ve 1000 karakterle sınırlıdır; ayrıntılı yığın izleri
yalnızca uygulama loglarında tutulur.

## 11. Uygulama notları — FAZ 3 (hata analizi, context, LLM)

### 11.1 Akış

```mermaid
flowchart LR
    L[WorkflowLogs<br/>failed jobs] --> C[LogAnalyzer<br/>regex + kurallar]
    C -->|UNKNOWN ve ANALYZE_UNKNOWN_ERRORS=false| U[UNSUPPORTED<br/>LLM çağrısı yok]
    C -->|Classification| B[ContextBuilder]
    S[SourceProvider<br/>GitHub Contents @ head_sha<br/>veya yerel checkout] --> B
    B -->|RepositoryContext| A[AnalysisAgent]
    P[Prompt şablonları<br/>analysis-v1] --> A
    A -->|LLMRequest| M[LLMProvider<br/>Ollama / OpenAI-uyumlu / Mock]
    M -->|LLMResponse| A
    A -->|parse + şema + grounding| V{Geçerli?}
    V -->|hayır, deneme kaldı| A
    V -->|hayır| F[FAILED llm_invalid_output]
    V -->|is_supported=false| U2[UNSUPPORTED model_declined]
    V -->|evet| N[Patch aşaması<br/>FAZ 4 · yoksa FAILED patch_stage_unavailable]
    A --> R[(analysis_records)]
```

Durum geçişleri: `FETCHING_CONTEXT` (loglar + kaynak context) → `ANALYZING` (deneme 1 başlar,
LLM çağrısı) → `UNSUPPORTED` / `FAILED` / (FAZ 4) `PATCH_GENERATED`. İptal her geçişte ve LLM
çağrısından sonra kontrol edilir; iptal edilmiş bir run hiçbir zaman yeniden ilerletilmez.

### 11.2 Deterministik sınıflandırıcı (`services/log_analyzer.py`)

- **Temizleme:** ANSI kodları, runner zaman damgaları, `##[group]`/`##[error]` işaretleri;
  ardışık tekrar eden satırlar "repeated N times" olarak birleştirilir.
- **Tanınan yapılar:** Python traceback'leri (`File "...", line N`), pytest'in `E` önekli
  satırları, `path.py:N: ExcType` konum satırları, `FAILED/ERROR path::test - msg` özetleri,
  pip/poetry çözümleme çıktıları.
- **Kategori eşlemesi:** `SyntaxError/IndentationError/TabError` → `SYNTAX_ERROR`,
  `ModuleNotFoundError` → `MODULE_NOT_FOUND`, `ImportError` → `IMPORT_ERROR`,
  `AttributeError` → `ATTRIBUTE_ERROR`, `NameError/UnboundLocalError` → `NAME_ERROR`,
  pytest bağlamında `AssertionError` → `PYTEST_ASSERTION_FAILURE`, resolver çıktıları →
  `DEPENDENCY_CONFLICT`; diğer her şey `UNKNOWN`.
- **Yol eşleme:** runner çalışma dizinleri (`/home/runner/work/<r>/<r>/`, `D:\a\<r>\<r>\`,
  `/__w/...`, `/github/workspace/`) repo-göreli yola çevrilir; site-packages, stdlib,
  `<frozen ...>` ve bilinmeyen mutlak yollar dış kaynak (`None`) sayılır.
- **Önceliklendirme:** bağımlılık (0) → sözdizimi (1) → eksik modül (2) → import (3) →
  isim/öznitelik (4) → assertion (5) → bilinmeyen (9). En düşük sıralı bulgu birincildir;
  aynı sırada farklı kategoriler varsa sonuç `UNKNOWN` ve `ambiguous=true` olur. Tüm bulgular
  korunur; tekrarlar `occurrences` ile sayılır.
- **Çıktı:** her bulgu için kategori, istisna tipi, mesaj, dosya, satır, sembol (eksik modül /
  isim / öznitelik), stack frame'ler, kanıt satırları (en fazla 20, maskelenmiş), job adı ve log
  satır numarası; ayrıca prompt için sınırlı bir log özeti.

### 11.3 Context builder (`services/context_builder.py`)

| Aday | Ne zaman | Seçilen aralık |
|---|---|---|
| Birincil hata konumu | her zaman | hata satırını içeren en içteki fonksiyon/sınıf (≤ 80 satır), yoksa ±`CONTEXT_WINDOW_LINES` |
| Modül import bloğu | Python dosyalarında | modül düzeyindeki import'lar (≤ 40 satır) |
| Stack frame'ler | repo içindeki frame'ler, en derinden başlayarak | aynı kural |
| Bağımlılık dosyaları | `MODULE_NOT_FOUND`, `IMPORT_ERROR`, `DEPENDENCY_CONFLICT` | dosyanın başı (≤ 200 satır) |
| Test tarafından import edilen tanımlar | `PYTEST_ASSERTION_FAILURE` | yalnızca import edilen fonksiyon/sınıf tanımları |
| İkincil bulgular | kalan bütçe ile | aynı kural |

Bütçeler: `CONTEXT_MAX_FILE_BYTES` (dosya), `CONTEXT_MAX_SNIPPET_CHARS` (parça),
`CONTEXT_MAX_FILES` ve `CONTEXT_MAX_TOKENS` (toplam; `ceil(karakter/4)` ile **tahmini**).
Çakışan aralıklar birleştirilir. Okunamayan veya bütçe dışı kalan dosyalar gerekçesiyle
`omitted` listesine yazılır (`not_found`, `forbidden`, `too_large`, `binary_or_not_utf8`,
`max_files limit reached`, `token budget exhausted`).

Kaynak erişimi `SourceProvider` portu üzerindendir:
- `GitHubContentSource`: Contents API, `ref = head_sha` (hatanın oluştuğu commit). Dizin,
  symlink ve submodule girdileri metin dosyası sayılmaz. Kimlik doğrulama veya rate limit
  hataları "dosya yok" sayılmaz, run'ı `FAILED` yapar.
- `LocalRepositorySource`: yoldaki her bileşende symlink reddi; çözülmüş yol repo kökü içinde
  olmalı (Windows junction'larını da kapsar); boyut ve UTF-8 kontrolü.

### 11.4 LLM sağlayıcı mimarisi (`llm/`)

```text
LLMProvider (Protocol): name, model, config, generate(LLMRequest) -> LLMResponse, close()
├── OllamaProvider            POST /api/chat (stream=false, format=<JSON schema>|"json")
├── OpenAICompatibleProvider  POST /chat/completions (response_format json_schema|json_object)
└── MockLLMProvider           betikli yanıtlar / hatalar, istekleri kaydeder (testler)
```

- **Model değiştirme:** `build_llm_provider(settings)` sağlayıcıyı `LLM_PROVIDER`, modeli
  `LLM_MODEL`, parametreleri `LLM_TEMPERATURE`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_SEED`,
  `LLM_TIMEOUT_SECONDS`, `LLM_RESPONSE_FORMAT` ve `LLM_NUM_CTX` değişkenlerinden alır. Uygulama
  kodu yalnızca protokolü görür.
- **Hatalar:** `llm_not_configured`, `llm_unauthorized`, `llm_model_not_found` (Ollama'da
  `ollama pull` ipucu), `llm_timeout` (yeniden denenmez), `llm_connection_error`,
  `llm_rate_limited`, `llm_server_error` (bu üçü `LLM_MAX_RETRIES` kadar yeniden denenir),
  `llm_invalid_provider_response`, `llm_output_truncated`.
- **Token sayıları:** yalnızca sağlayıcının bildirdiği değerler (`prompt_eval_count`/`eval_count`,
  `usage.prompt_tokens`/`completion_tokens`). Eksikse `None` ve `token_source="unavailable"`.

### 11.5 Prompt yönetimi ve injection önlemleri (`agents/`)

- Şablonlar `app/agents/prompts/<sürüm>/{system,user,repair}.md` altındadır ve `string.Template`
  ile yalnızca metin yerleştirilir. Üç dosyanın içerik hash'i (`prompt_sha256`) her kayda yazılır;
  sürüm adı değiştirilmeden yapılan bir düzenleme de böylece tespit edilir.
- System prompt şunları tanımlar: görev, desteklenen kategoriler, güven sınırları,
  değiştirilemeyecek dosya ve işlemler, belirsizlikte davranış (`is_supported=false`, tahmin yok)
  ve JSON şeması.
- Güvenilmeyen veri (log özeti, kod parçaları) `BEGIN_UNTRUSTED_* id=…` / `END_UNTRUSTED_* id=…`
  işaretleri arasına konur. `id`, verinin SHA-256 özetinden türetilir: aynı girdi aynı prompt'u
  üretir (tekrarlanabilirlik), veri ise kendi sınır kimliğini önceden bilemez. Verideki üçlü açılı
  ayraç dizileri sıfır genişlikli karakterle etkisizleştirilir.
- `ALLOWED_FILES` listesi = context'teki dosyalar ∪ loglarda geçen repo içi dosyalar.

### 11.6 Çıktı şeması ve doğrulama (`agents/output_models.py`)

`AnalysisResult`: `error_category` (enum), `root_cause`, `explanation`, `affected_files` (≤ 10),
`evidence` (≤ 20), `proposed_fix`, `confidence` ∈ [0, 1], `is_supported`,
`requires_human_review`, `limitations`.

| Durum | Davranış |
|---|---|
| Boş yanıt, JSON yok, bozuk JSON, nesne olmayan JSON | geçersiz → onarım isteği (`LLM_JSON_REPAIR_ATTEMPTS`), sonra `llm_invalid_output` |
| Eksik alan, geçersiz enum, aralık dışı `confidence`, yanlış tip | aynı |
| Markdown çiti veya JSON çevresinde metin | tolere edilir (ilk `{` … son `}`) |
| Fazladan alanlar | yok sayılır |
| `affected_files` içinde güvensiz/hassas yol | çıktı tamamen reddedilir |
| Bağlamda olmayan (uydurma) dosya | atılır, `requires_human_review=true`, uyarı |
| Geçerli dosya kalmadıysa veya kategori `UNKNOWN` ise | `is_supported=false` |
| Sınıflandırıcıyla kategori uyuşmazlığı | `requires_human_review=true`; nihai kategori sınıflandırıcınınki |
| `confidence` < `ANALYSIS_REVIEW_CONFIDENCE_THRESHOLD` | `requires_human_review=true` |

`confidence` modelin öz değerlendirmesidir; kalibre edilmiş bir başarı olasılığı **değildir** ve
raporlarda öyle sunulmamalıdır.

### 11.7 Kayıtlar ve artifact'ler

- `attempts`: analiz, deneme 1'in parçasıdır. Olası sonuçlar: `NOT_FIXABLE` (model reddetti),
  `INVALID_RESPONSE`, `ERROR` (sağlayıcı), `INCOMPLETE` (iptal veya patch aşaması yok).
  Başarılı analizde `proposal` alanı doğrulanmış analizi içerir ve deneme patch aşamasına
  `PENDING` olarak devredilir.
- `runs.error_type` = nihai kategori, `runs.error_analysis` = kök neden.
- Artifact'ler: `analysis.json` (sınıflandırma, context, analiz) ve `analysis_prompt.json` (tam
  prompt, girdi hash'i, ham model yanıtları).

### 11.8 Ölçüm alanları (`analysis_records`)

Her analiz adımı için **bir** kayıt yazılır; başarısız ve desteklenmeyen sonuçlar dahil.

| Alan | Tanım |
|---|---|
| `run_id`, `attempt_id`, `experiment_id` | İlişkili run, deneme ve `EXPERIMENT_ID` etiketi |
| `outcome` | `SUCCESS`, `UNSUPPORTED_BY_CLASSIFIER`, `UNSUPPORTED_BY_MODEL`, `INVALID_OUTPUT`, `PROVIDER_ERROR`, `CANCELLED` |
| `error_code`, `error_detail` | Sağlayıcı veya geçersiz çıktı hata kodu ve açıklaması |
| `provider`, `model`, `model_config_json` | Sağlayıcı, model adı ve generation ayarları (temperature, max token, seed, response format, timeout, num_ctx) |
| `prompt_version`, `prompt_sha256` | Şablon sürümü ve şablon içerik hash'i |
| `input_sha256` | Gönderilen system+user mesajının hash'i; aynı değer = aynı girdi (modeller arası karşılaştırma) |
| `classifier_category`, `classifier_ambiguous`, `model_category`, `final_category`, `findings_count` | Sınıflandırma sonuçları |
| `schema_valid` | Nihai çıktı şema ve grounding doğrulamasından geçti mi |
| `json_attempts` | Toplam model çağrısı denemesi (1 = ilk yanıt geçerli) |
| `is_supported`, `requires_human_review`, `confidence`, `warnings` | Doğrulanmış analizden |
| `llm_calls`, `llm_latency_ms` | Çağrı sayısı ve toplam süre (sağlayıcı isteğinin duvar saati süresi) |
| `input_tokens`, `output_tokens`, `token_source` | Sağlayıcı bildirdiyse gerçek toplamlar (`provider`); herhangi bir çağrıda eksikse boş (`unavailable`) |
| `estimated_input_tokens` | `ceil(len(system+user)/4)`; **tahmindir**, gerçek değerle karıştırılmaz |
| `classification_ms`, `context_build_ms`, `total_analysis_ms` | Sınıflandırma, context oluşturma ve toplam analiz süresi |
| `context_files`, `context_snippets`, `context_chars`, `context_estimated_tokens`, `context_omitted` | Context boyutu |
| `log_excerpt_chars` | Prompt'a giren log özetinin uzunluğu |
| `result` | Doğrulanmış analizin tamamı (JSON) |

Dışa aktarma: `scripts/export_metrics.py` (CSV: düz kolonlar, `cfg_*` kolonları ve isteğe bağlı
`result_json`; JSONL: kaydın tamamı). Eksik değerler boş bırakılır.

**Karşılaştırmalı deney önerisi:** aynı senaryo setini farklı `LLM_MODEL` değerleriyle ve sabit
`LLM_TEMPERATURE=0`, `LLM_SEED` ve `PROMPT_VERSION` ile çalıştırın; her model için ayrı bir
`EXPERIMENT_ID` kullanın ve kayıtları `input_sha256` üzerinden eşleştirin. Analiz başarısı
(`schema_valid`, kategori doğruluğu) onarım başarısından ayrı raporlanmalıdır; onarım başarısı
ancak FAZ 5'teki testlerden geçen yamalarla ölçülebilir.

## 12. Uygulama notları — FAZ 4 (patch üretimi, doğrulama, izole uygulama)

### 12.1 Akış ve durum geçişleri

```mermaid
flowchart TD
    A[AnalysisHandoff<br/>ValidatedAnalysis + analysis_record_id<br/>+ classification + context] --> W[İzole çalışma alanı<br/>clone @ head_sha, self-healing/run-id]
    W --> B[Düzenlenebilir dosyalar<br/>context ∩ politika ∩ okunabilir metin]
    B -->|yok| X1[FAILED patch_rejected: no_editable_files<br/>LLM çağrısı yok]
    B --> G[PatchGenerationAgent<br/>patch-v1, format talimatı]
    G -->|şema geçersiz| X2[FAILED llm_invalid_patch_output]
    G -->|declined| X3[UNSUPPORTED model_declined_patch]
    G -->|şema geçerli| PG((PATCH_GENERATED))
    PG --> V[PatchValidator 1+2<br/>yollar, hedefler, blok/diff eşleşmesi, limitler, tekrar]
    V -->|red| X4[FAILED patch_rejected: kod]
    V --> H[base hash + HEAD + temizlik kontrolü]
    H -->|değişmiş| X5[FAILED patch_apply_failed: base_changed · geri alma]
    H --> AP[git apply --check · git apply]
    AP -->|git hatası/timeout| X6[FAILED patch_apply_failed · geri alma]
    AP --> PV[PatchValidator 3<br/>gerçek git diff, modlar, numstat, hash]
    PV -->|ihlal| X7[FAILED patch_rejected: post_apply_violation · geri alma]
    PV --> C[yerel commit · varsayılan dal kontrolü]
    C --> PA((PATCH_APPLIED))
    PA --> T[Test aşaması FAZ 5<br/>yoksa FAILED test_stage_unavailable<br/>deneme READY_FOR_TESTING]
```

- Durum makinesinde **yeni kenar gerekmedi**; kullanılan geçişler mevcut kurallardır ve testlerle
  doğrulanır: `ANALYZING → PATCH_GENERATED → PATCH_APPLIED`, ayrıca `ANALYZING/PATCH_GENERATED/
  PATCH_APPLIED → FAILED`, `ANALYZING → UNSUPPORTED`, her aşamada `→ CANCELLED`.
- İptal; çalışma alanından önce, LLM çağrısından önce ve sonra, uygulamadan önce ve commit'ten
  hemen önce kontrol edilir. Uygulama sonrası iptalde çalışma alanı geri alınır, commit atılmaz.
- Yeni deneme sonucu `READY_FOR_TESTING`: patch uygulandı, test edilmedi. Onarım başarısı sayılmaz.
- Analiz aşaması, patch aşamasına devretmeden önce teşhisi (`error_type`, `error_analysis`)
  run'a durum değiştirmeden yazar (`RunService.annotate`).

### 12.2 Patch çıktı şemaları (`services/patching/models.py`)

Model çıktısı (format başına ayrı Pydantic modeli, `$defs` satır içine alınmış JSON şeması):

| Alan | `block_replacement` | `unified_diff` |
|---|---|---|
| `patch_format` | `"block_replacement"` (sabit) | `"unified_diff"` (sabit) |
| `target_files` | değişen dosyalar | değişen dosyalar |
| `changes` | `[{path, old_block, new_block}]` | `[{path, diff}]` (değişiklik başına tek dosya) |
| `rationale`, `related_error_category` | zorunlu | zorunlu |
| `declined`, `decline_reason` | isteğe bağlı vazgeçme | isteğe bağlı vazgeçme |

Sistem tarafındaki doğrulanmış sonuç `PatchProposal`: format, hedefler, değişiklikler, gerekçe,
kategori, **`analysis_record_id`**, base commit, kanonik diff, istatistikler, patch hash'i ve dosya
başına önce/sonra SHA-256 değerleri.

### 12.3 Format semantiği

- **BLOCK_REPLACEMENT:** her `old_block` *orijinal* base dosyada tam bir kez geçmeli (örtüşen
  geçişler de sayılır). 0 → `block_not_found`, >1 → `block_ambiguous`. Aynı dosyadaki değişiklikler
  örtüşemez (`overlapping_changes`); sağdan sola uygulanır. Tek normalizasyon: blokların satır
  sonları dosyanın stiline çevrilir. `old == new` → `no_op_change`.
- **UNIFIED_DIFF:** katı parser (`diff_parser.py`). Kabul: isteğe bağlı `diff --git`/`index`,
  `--- a/P`/`+++ b/P`, `@@ -l,s +l,s @@`, `\ No newline at end of file`. Red: `/dev/null`
  (oluşturma/silme), rename/copy, mod değişikliği, binary patch, tırnaklı yollar, başlık/yol
  uyuşmazlığı, yanlış satır sayıları, tutarsız yeni-taraf başlangıcı, sırasız/örtüşen hunk, değişiklik
  içermeyen hunk ve **belirtilen konumda birebir eşleşmeyen** her bağlam/silinen satır. Fuzz ve
  offset araması yoktur.
- **Kanonik diff:** iki format da `FileEdit(original, new)` listesine çevrilir ve diff her zaman
  `difflib` ile yeniden üretilir. Bu diff saklanır, hash'lenir ve `git apply` ile uygulanır; eşdeğer
  değişiklikler formattan bağımsız aynı hash'i verir (test edildi).

### 12.4 Merkezi güvenlik politikası (`PatchValidator`)

| Aşama | Kontroller | Red kodları |
|---|---|---|
| 1. Beyan | yol normalizasyonu (mutlak, `..`, `\`, boş segment, kontrol karakteri), git metadata (`.git/`, `.gitattributes`, `.gitmodules`), `.github/workflows/**` ve `.github/actions/**`, hassas dosya/dizin (`.env*`, anahtarlar, credential, `.env/`, `secrets/` …), test dosyaları (varsayılan), yalnızca modele gösterilen dosyalar, `target_files` = değişen dosyalar, dosya sayısı limiti, çalışma alanında izlenen *normal* dosya (symlink 120000 / submodule 160000 / izlenmeyen dosya reddi; symlink/junction ile kaçış reddi) | `path_unsafe`, `git_metadata`, `workflow_file`, `sensitive_file`, `test_file_forbidden`, `file_not_in_context`, `target_mismatch`, `limit_exceeded`, `special_file`, `file_not_found`, `diff_header_mismatch` |
| 2. İçerik | blok/diff eşleşmesi, no-op, NUL bayt (binary), dosyayı boşaltma, değişen satır ve bayt limitleri, aynı run'da tekrar eden patch hash'i | `block_*`, `diff_*`, `no_op_change`, `binary_file`, `unsupported_operation`, `limit_exceeded`, `duplicate_patch` |
| 3. Uygulama sonrası | izlenmeyen yeni dosya yok; gerçek değişen dosya kümesi = doğrulanan küme; her değişiklik `M`; mod değişmemiş; numstat binary değil ve +/- sayıları doğrulananla aynı; dosya SHA-256 = doğrulanan sonuç; politika gerçek yollara yeniden uygulanır | `post_apply_violation`, `unsupported_operation`, `binary_file` |

Karar asla yalnızca modelin beyanına dayanmaz: 2. aşama doğrulanmış base üzerinde hesaplanan
içeriği, 3. aşama çalışma alanının gerçek durumunu denetler.

### 12.5 İzole Git çalışma alanı (`infrastructure/git/`)

- **Konum:** `WORKSPACES_DIR/<run_id>` (servisin kendi checkout'u değil). Run başına bir klon;
  analiz kaynakları da buradan okunur (FAZ 3'teki Contents API çağrıları kalktı).
- **Hazırlık:** `clone --no-checkout --no-recurse-submodules --template=<boş>` → hedef SHA'nın
  tam 40 haneli küçük harf olması, `^{commit}` ile çözülüp aynı SHA'yı vermesi (gerekirse
  `fetch origin <sha>`) → `self-healing/<run_id>` (yerel veya `origin/` altında varsa
  `branch_exists`) → `checkout -b` → `HEAD == sha`, temiz çalışma ağacı. Hata olursa yarım klon silinir.
- **Sertleştirme (runner):** `shell=True` yok; `--` ayırıcıları; minimal ortam
  (`GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=<null>`, `GIT_TERMINAL_PROMPT=0`, ayrı `HOME`);
  komut bazında `core.hooksPath=<boş dizin>`, `core.symlinks=false`, `core.autocrlf=false`,
  `core.fsmonitor=false`, `protocol.allow=never` + yalnızca `file`/`https`, LFS filtreleri boş,
  `submodule.recurse=false`, `credential.helper=` boş, imzalama ve otomatik gc kapalı. Her komutta
  timeout; stderr maskelenir. Testler: kötü niyetli global config (filtre + hooksPath) ve çalışma
  alanındaki hook'lar hiç çalışmaz.
- **Kimlik bilgisi:** `GIT_CONFIG_COUNT/KEY/VALUE` ile yalnızca `https://github.com/` için
  `http.extraHeader` (Basic `x-access-token`). Token argv'de, URL'de veya `.git/config`'de yer almaz;
  başka host'lara gönderilmez.
- **Atomik uygulama:** bkz. §12.1; `git apply` tek çağrıda ya tüm hunk'ları ya hiçbirini uygular
  (test edildi); geri alma `reset --hard HEAD` + `clean -fdx`, başarısız olursa çalışma alanı silinir.
- **Commit:** yalnızca doğrulanan dosyalar `git add` edilir; `--no-verify --no-gpg-sign`; yazar
  `GIT_AUTHOR_NAME/EMAIL`; mesaj "NOT yet tested. Requires developer review." içerir. Commit
  sonrası varsayılan dal ref'inin klon anındaki değerde kaldığı doğrulanır (`ref_changed`).
- **Push/merge/force/delete işlemi yoktur.** FAZ 6'da push yalnızca `self-healing/*` dalına yapılacaktır.
- **Windows/Linux:** `core.autocrlf=false`, CRLF dosyalar bayt düzeyinde korunur, salt-okunur git
  nesneleri silinirken izin düzeltilir, `os.path.isjunction` ile junction tespiti.

### 12.6 Patch ölçümleri (`patch_records`)

| Alan | Tanım |
|---|---|
| `run_id`, `attempt_id`, `analysis_record_id`, `experiment_id` | İlişkiler; patch her zaman analiz kaydına bağlanır |
| `patch_format`, `outcome` | `APPLIED`, `SCHEMA_INVALID`, `REJECTED`, `APPLY_FAILED`, `POST_APPLY_REJECTED`, `PROVIDER_ERROR`, `WORKSPACE_ERROR`, `CANCELLED` |
| `rejection_code`, `rejection_detail` | §12.4 kodları, `model_declined`, `llm_*`, `git_*`, `base_changed`, `workspace_dirty` |
| `provider`, `model`, `model_config_json`, `prompt_version`, `prompt_sha256`, `input_sha256` | Model/prompt kimliği; aynı girdi = aynı `input_sha256` |
| `base_commit_sha`, `branch_name`, `result_commit_sha` | Girdi commit'i, izole dal, yerel commit |
| `schema_valid`, `security_valid`, `applied`, `declined`, `json_attempts` | Aşama sonuçları |
| `llm_calls`, `llm_latency_ms`, `input_tokens`, `output_tokens`, `token_source`, `estimated_input_tokens` | Sağlayıcı metrikleri (tahmin ayrı kolonda) |
| `generation_ms`, `validation_ms`, `workspace_ms`, `apply_ms`, `total_ms` | Patch üretimi (LLM + ayrıştırma), doğrulama, çalışma alanı hazırlığı (klon), uygulama + sonrası doğrulama + commit, toplam |
| `files_shown`, `files_changed`, `lines_added`, `lines_removed`, `patch_bytes`, `patch_sha256` | Boyut ve kimlik (kanonik diff üzerinden) |
| `proposal` | Doğrulanmış `PatchProposal` (JSON) |

**Oran tanımları** (`services/metrics_summary.py`, `scripts/export_metrics.py --summary`):

- *Payda:* modelin gerçekten çağrıldığı (`llm_calls ≥ 1`) ve iptal edilmemiş patch adımları.
  Modele hiç ulaşılmayan adımlar (yapılandırma/çalışma alanı hataları, düzenlenebilir dosya yok)
  ve iptaller ayrı sayılır.
- **Patch Generation Rate** = şema geçerli ve vazgeçilmemiş patch'ler / payda.
- **Patch Application Rate** = tüm güvenlik kontrollerinden geçip uygulanan patch'ler / payda
  (`conditional_application_rate` = uygulanan / üretilen).
- **Repair Success Rate** run düzeyinde ölçülür (FAZ 5, §13.5); patch özeti bu alan için `None` ve açıklama döndürür.

### 12.7 Alembic migration altyapısı

| Revizyon | İçerik |
|---|---|
| `0001` | FAZ 1: `runs`, `attempts`, `run_status_transitions` |
| `0002` | FAZ 2: `webhook_deliveries`; `ix_runs_repo_workflow_run` → kısmi benzersiz `uq_runs_workflow_run_original` |
| `0003` | FAZ 3: `analysis_records`; veri: `error_type TEST_FAILURE → PYTEST_ASSERTION_FAILURE` |
| `0004` | FAZ 4: `patch_records`; veri: `patch_format search_replace → block_replacement` |
| `0005` | FAZ 5: `test_records`, `repair_outcomes`; `patch_records.attempt_number`, `feedback_chars` |
| `0006` | FAZ 6: `pull_request_operations`; `runs.retry_root`, `retry_number`, `uq_runs_retry_of` |
| `0007` | FAZ 7A: `experiment_runs`, `benchmark_trials` |

- Migration'lar ORM'den türetilmez (açık `op.create_table`); testte `compare_metadata` ile
  migration şeması ve ORM modelleri arasında **sıfır fark** doğrulanır.
- **Yükseltme stratejisi** (`migrator.upgrade_database`, açılışta otomatik): sürümlü → `upgrade head`;
  boş → baştan; sürümsüz eski (`create_all`) → tam olarak mevcut olan en yeni fazın revizyonuna
  `stamp` + `upgrade head`. `0002` ve `0003` mevcut nesneleri kontrol eder: FAZ 2 uygulamasının
  FAZ 1 veritabanında `create_all` ile tablo eklediği ama indeksi değiştirmediği durum da onarılır.
- **Veritabanı otomatik silinmez.** Downgrade yalnızca `scripts/migrate.py downgrade <rev>` ile.
- **SQLite sınırlamaları:** `ALTER` kısıt değişiklikleri desteklenmez → Alembic batch modu
  (`render_as_batch`, tablo yeniden oluşturma; büyük tablolarda yavaş, işlem süresince kilit).
  Enum'lar `VARCHAR(32)` olarak saklandığından enum değeri eklemek şema değişikliği gerektirmez;
  değer yeniden adlandırmaları veri migration'ıdır. Kısmi indeks `sqlite_where`/`postgresql_where`
  ile iki veritabanında da tanımlıdır.
- **Geriye dönük uyumsuzluklar:** `PATCH_FORMAT=search_replace` hâlâ kabul edilir (takma ad);
  `ErrorType.TEST_FAILURE` artık yoktur (veritabanında dönüştürülür); downgrade `0004 → 0003`
  `patch_records` tablosunu siler ve `patch_format` değerlerini eski adlara çevirir.

## 13. Uygulama notları — FAZ 5 (Docker test runner ve onarım döngüsü)

### 13.1 Akış

```mermaid
flowchart TD
    H[AnalysisHandoff] --> W[İzole çalışma alanı @ base]
    W --> BL[Baseline: git archive base → Docker testleri]
    BL -->|PASSED / NO_TESTS| NR[UNSUPPORTED failure_not_reproduced<br/>patch üretilmez]
    BL -->|FAILED / COLLECTION_ERROR / INSTALL_FAILED| L
    BL -->|INFRA / TIMEOUT| L2[döngü sürer; başarı en fazla<br/>PASSED_UNVERIFIED_BASELINE]
    L2 --> L
    L[Deneme n ≤ MAX_REPAIR_ATTEMPTS] --> R{n > 1?}
    R -->|evet| RS[reset_to_base: temiz çalışma alanı]
    R -->|hayır| P
    RS --> P[PatchStage.attempt + geri bildirim prompt'u patch-v2]
    P -->|declined| D[UNSUPPORTED model_declined_patch]
    P -->|sağlayıcı / workspace hatası| E[FAILED · PROVIDER_ERROR / INFRA_ERROR]
    P -->|red / şema / tekrar| F[geri bildirim kaydı]
    P -->|APPLIED| T[TESTING: git archive HEAD → Docker]
    T -->|INFRA_ERROR| E2[FAILED test_infra_error · patch suçlanmaz]
    T -->|VERIFIED / PASSED_UNVERIFIED_BASELINE| V((VERIFIED))
    T -->|TESTS_FAILED / REGRESSION / NO_TESTS / TIMEOUT / INSTALL_FAILED| F
    F -->|bütçe kaldı| RP[REPAIRING] --> L
    F -->|bütçe bitti| X[FAILED repair_failed: max_attempts_exceeded]
```

- **Yeni durum:** `VERIFIED`. Yalnızca `TESTING`'den ulaşılır. `PATCH_APPLIED` doğrulanmış
  onarım demek değildir. FAZ 6'da `VERIFIED → PR_CREATED` eklendi ve `VERIFIED` yerleşik
  (terminal olmayan) bir duruma dönüştü (§14.1).
- **Yeni kenarlar:** `ANALYZING → REPAIRING` (ilk deneme test öncesinde başarısız olursa;
  baseline `ANALYZING` sırasında çalışır) ve `TESTING → VERIFIED`.
- **Deneme tanımı değişmedi:** her LLM patch önerisi bütçeden düşer: şema hatası, güvenlik reddi,
  tekrar eden patch, uygulama hatası ve başarısız testler dahil. Bütçe `Run.max_attempts`'tır
  (varsayılan 3).
- **Çalışma alanı stratejisi: her denemede temiz başlangıç.** `reset_to_base()` dalı doğrulanmış
  base commit'e geri alır (`reset --hard` + `clean -fdx`). HEAD, ağaç hash'i, temizlik ve
  varsayılan dal referansını doğrular. Önceki denemenin commit'i yalnızca yerel
  `refs/self-healing/attempts/<sha12>` altında izlenebilirlik için tutulur. Önceki denemeler
  modele yalnızca yapılandırılmış geri bildirim olarak ulaşır. `RepairSettings.workspace_strategy`
  ileride birikimli strateji denemek için bir kancadır; şu an yalnızca `clean` desteklenir.
- **Tekrar eden patch:** kanonik diff hash'i aynı run'da daha önce denenmişse patch `duplicate_patch`
  ile reddedilir, test edilmez ve deneme `DUPLICATE_PATCH` sonucunu alır.
- İptal; baseline ve her test sırasında (konteyner `docker kill` ile durdurulur), LLM çağrısından
  önce ve sonra ve commit öncesinde kontrol edilir. Sonuç `CANCELLED`, deneme `INCOMPLETE` olur.

### 13.2 Docker güvenlik mimarisi (`infrastructure/docker/`)

Her test çalıştırması üç kısa ömürlü konteyner ve iki adlandırılmış volume kullanır. Hepsi
`io.self-healing-agent=1` etiketiyle işaretlenir; her yolda (başarı, hata, timeout, iptal,
istisna) `finally` ile silinir. Uygulama açılışında önceki çökmelerden kalan etiketli kaynaklar
temizlenir (`cleanup_orphans`).

| Konteyner | Ağ | Kullanıcı | Amaç |
|---|---|---|---|
| prepare | `none` | root, yalnızca `CHOWN`/`FOWNER` | `git archive` tar'ı `docker cp` ile volume'e kopyalanır ve 65534'e `chown` edilir. Depo kodu çalıştırılmaz |
| install | varsayılan `none` | 65534 | `TEST_INSTALL_NETWORK=none`: bağımlılıkların imajda zaten bulunduğunun çevrimdışı kontrolü (`pip install --no-index --dry-run`). Ağ yalnızca operatör açıkça bir Docker ağı adı verirse (ör. egress proxy'li ağ) kullanılır; `host` reddedilir. Kaynak volume salt okunurdur |
| test | **her zaman `none`** | 65534 | `python -m pytest -p shpa_report`; bağımlılık volume'ü salt okunurdur |

Her konteyner için ortak sınırlar: `--cap-drop ALL`, `--security-opt no-new-privileges`,
`--read-only` kök dosya sistemi, `/tmp` için `nosuid,nodev` ve boyut sınırlı tmpfs. Kaynaklar:
`--memory` = `--memory-swap` (ek swap yok), `--cpus`, `--pids-limit`, `ulimit fsize` ve `nofile`.
Ayrıca log sürücüsü sınırı (1 MB), `--init`, timeout (`docker kill`), ortam değişkenleri yalnızca
açıkça verilir (`HOME`, `PYTHONPATH`, `SHPA_*` vb.) ve host bind mount yoktur (yalnızca
adlandırılmış volume). Docker soketi, SSH anahtarı, git kimlik bilgisi, `.env` ve API anahtarı
konteynere hiçbir yoldan girmez. Docker CLI süreci de yalnızca izinli değişkenleri alır
(`PATH`, `DOCKER_HOST` …; token/API anahtarı yok).

- **Kaynak:** test edilen içerik canlı çalışma ağacı değil, commit'in `git archive` çıktısıdır.
  `.git`, izlenmeyen dosyalar ve commit edilmemiş değişiklikler girmez. Host çalışma alanı hiçbir
  zaman konteynere bağlanmaz.
- **Rapor eklentisi** (`pytest_report_plugin.py`) yalnızca standart kütüphaneyle yazılmıştır ve
  `.shpa/` altına eklenir. Depo aynı yolda dosya taşıyorsa bu dosya atılır (gölgeleme engellenir).
- **Rapor güvenilmez veridir:** test kodu raporu değiştirebilir. Bu yüzden **pytest çıkış kodu
  belirleyicidir**: çıkış ≠ 0 iken rapor "başarılı" diyorsa sonuç `FAILED` olur. 0 test hiçbir
  zaman başarı sayılmaz.
- **İmaj:** `docker/test-runner.Dockerfile` (python:3.13-slim + sabit `pytest==8.3.4`, `USER 65534`).
  İmaj kimliği ve digest'i her test kaydına yazılır.
- **Docker güçlü bir izolasyon sınırı değildir.** Konteynerler host çekirdeğini paylaşır; çekirdek
  veya runtime açıkları kaçışa izin verebilir. Bu prototip güvenilmeyen depoların testlerini
  çalıştırır. Üretimde testlerin **ayrı, tek kullanımlık bir worker VM'de** (veya gVisor/Kata gibi
  sandbox runtime'larında), hassas veri ve kimlik bilgisi olmayan bir makinede çalıştırılması
  önerilir. Docker Desktop (Windows/macOS) ayrıca bir Linux VM katmanı ekler.

### 13.3 Test sonuçları ve karar (`services/testing/results.py`)

| `TestRunStatus` | Anlamı |
|---|---|
| `PASSED` | çıkış 0, ≥1 test çalıştı, başarısız yok |
| `FAILED` | test hatası/başarısızlığı (rapor yoksa ama çıkış ≠ 0 ise de, ör. OOM) |
| `COLLECTION_ERROR` | toplama hatası (ör. SyntaxError, ImportError) |
| `NO_TESTS` | çıkış 5 veya hiç test çalışmadı (yalnızca skip) |
| `TIMEOUT` / `INSTALL_FAILED` / `CANCELLED` | ilgili faz durumu |
| `INFRA_ERROR` | daemon yok, imaj yok, konteyner hatası, pytest yok, rapor yok (çıkış 0), kullanım hatası (4) |

**Baseline karşılaştırması** (`compare`): hedef testler = baseline'da başarısız olanlar.
Hesaplananlar: düzelenler, hâlâ başarısız olanlar, yeni başarısızlıklar (önce geçen, şimdi
başarısız), kaybolan testler, yeni atlananlar ve test sayıları. **Karar** (`decide`):

- `VERIFIED`: baseline başarısızlığı yeniden üretti, patch'li çalıştırma `PASSED`, hedefler düzeldi,
  yeni başarısızlık / kaybolan / yeni atlanan test yok.
- `PASSED_UNVERIFIED_BASELINE`: testler geçti ama baseline çalıştırılamadı (altyapı/timeout).
- `REGRESSION`: önce geçen test başarısız, test silinmiş veya yeni atlanmış. Testler yeşil olsa
  bile bu karar verilir (testi silerek "onarma" yakalanır).
- `TESTS_FAILED`, `NO_TESTS`, `TIMEOUT`, `INSTALL_FAILED`, `INFRA_ERROR`.

Altyapı hataları patch'e yüklenmez: deneme `ERROR`, run `FAILED (test_infra_error: <kod>)` olur
ve RSR paydasına girmez.

### 13.4 Geri bildirim prompt'u (`patch-v2`, `services/repair_feedback.py`)

`patch-v2` = `patch-v1` + `$feedback_section` + `feedback.md`. Bölümde şunlar yer alır: deneme
numarası, kalan deneme, önceki patch'in diff'i ("atıldı, yukarıdaki dosyalarda yok"), test
sonucu ve kararı, hâlâ başarısız hedefler, regresyonlar, kaybolan/atlanan testler, başarısız
testlerin mesajı ve kırpılmış traceback'i. Reddedilen denemeler için red kodu verilir.

- Son deneme ayrıntılı gösterilir; bütçe (`FEEDBACK_MAX_CHARS`) aşılırsa eski denemeler tek
  satıra özetlenir, gerekirse sert kırpılır. Metin secret maskelemesinden geçer.
- Test çıktısı güvenilmeyen veridir: içerikten türetilen sınır işaretli
  `UNTRUSTED_TEST_FEEDBACK` bloğuna konur, içerideki işaret benzeri diziler etkisizleştirilir.
- Talimatlar: aynı patch'i tekrar etme; testleri silme, atlama veya zayıflatma, istisna yutma,
  test girdisine özel durum yazma; güvenli değilse `declined=true`.
- Geri bildirim desteklemeyen bir prompt sürümüyle (`patch-v1`) geri bildirim verilirse açık
  hata alınır. Geri bildirim boyutu `patch_records.feedback_chars` alanına yazılır.

### 13.5 Ölçümler (`test_records`, `repair_outcomes`)

- `test_records`: her baseline ve patch'li çalıştırma için bir satır. Alanlar: tür, durum,
  karar, sayılar, süreler (test + kurulum), çıkış kodu, timeout, altyapı kodu, imaj id/digest,
  Python/pytest sürümü, kurulum ağı, bağımlılık listesi + hash, sınırlar, tepe bellek / maks CPU,
  hata kategorileri, başarısız testler, karşılaştırma ve kırpılmış çıktı.
- `repair_outcomes`: döngüye giren her run için **tam olarak bir** satır. Alanlar: sonuç türü,
  hata kategorisi, model, format, prompt sürümü/hash, kullanılan ve başarıya kadar geçen deneme,
  baseline durumu, toplam süreler, LLM çağrı/token toplamları, son patch hash'i, doğrulanmış
  commit ve deneme özetleri.

**Repair Success Rate (açık payda):**

| Küme | Sonuçlar |
|---|---|
| Payda (uygun run'lar) | `VERIFIED`, `PASSED_UNVERIFIED_BASELINE`, `FAILED_MAX_ATTEMPTS`, `MODEL_DECLINED` |
| Paydadan hariç (ayrı raporlanır) | `NOT_REPRODUCED`, `INFRA_ERROR`, `PROVIDER_ERROR`, `CANCELLED` |
| Döngü öncesi biten (ayrı raporlanır) | analiz `UNSUPPORTED_*`, `INVALID_OUTPUT`, `PROVIDER_ERROR` |

- **RSR (katı)** = `VERIFIED` / payda. **RSR (esnek)** = (`VERIFIED` + `PASSED_UNVERIFIED_BASELINE`)
  / payda. **İlk deneme başarı oranı** = 1. denemede `VERIFIED` / payda. Payda 0 ise `None`
  döner (0 değil). Hata kategorisine göre kırılım ve deneme sayısı istatistikleri de verilir.
- Altyapı ve sağlayıcı hataları modelin onarım yeteneğini ölçmediği için paydaya girmez. Bu
  hataların sayısı her özette ayrıca yayımlanır (seçici raporlamayı önlemek için).

**Ölçüm yöntemi ve sınırları:** süreler `perf_counter`/monotonik saatle ölçülür. Test süresi
konteyner başlangıcından bitişine kadardır (imaj başlatma dahil, ~1–1.5 s sabit maliyet). Tepe
bellek ve maks CPU `docker stats --no-stream` ile ~1 s aralıklarla örneklenir. Bu en iyi çaba
ölçümüdür: 1–2 saniyeden kısa testlerde örnek alınamayabilir (`None`). Durmuş konteynerin
raporladığı `0B` ölçüm sayılmaz. CPU yüzdesi Docker'ın hesapladığı anlık değerdir. Docker Desktop
altında VM ek yükü ölçüme dahildir.

### 13.6 Yerel deney modu (`app/experiments/`, `scripts/run_experiment.py`)

GitHub olmadan, gerçek üretim aşamalarıyla (log alma → analiz → baseline → onarım döngüsü)
çalışır. Senaryo deposu geçici bir git deposunda oluşturulur. Yerel bir CI ağ geçidi senaryonun
log arşivini sunar.

- **Model:** senaryonun betikli mock yanıtları (varsayılan) veya gerçek Ollama (`--llm ollama`).
  Gerçek modelde betikli patch'ler yok sayılır; sonuç modelin başardığıdır.
- **Test runner:** deterministik oracle (`FakeTestRunner`, depo kodunu çalıştırmaz; varsayılan
  test paketinde kullanılır) veya gerçek Docker (`--runner docker`).
- **Senaryolar (10):** `syntax_error`, `name_error`, `module_not_found`, `assertion_failure`,
  `second_attempt_success`, `three_failures`, `security_rejected` (test dosyası değiştiren patch
  reddedilir), `docker_timeout` (sonsuz döngü → timeout, sonra düzeltme),
  `dependency_install_failure`, `not_reproduced`.
- Çıktılar: `data/experiments/<id>/` altında SQLite DB, `analysis/patch/test/repair.csv`,
  `summary.json`.

### 13.7 Alembic `0005`

`patch_records.attempt_number`, `feedback_chars`; yeni `test_records` ve `repair_outcomes`
(`run_id` benzersiz) tabloları ve indeksleri. Sürümsüz eski veritabanı algılaması `0005`'i tanır.
Downgrade yalnızca açık komutla yapılır ve bu tabloları siler.

## 14. Uygulama notları — FAZ 6 (GitHub PR, retry/cancel, uçtan uca iş akışı)

### 14.1 Uçtan uca akış ve durum makinesi

```text
webhook (HMAC) → RECEIVED → VALIDATING → FETCHING_CONTEXT → ANALYZING
  → [baseline] → PATCH_GENERATED → PATCH_APPLIED → TESTING ⇄ REPAIRING (≤ 3 deneme)
  → VERIFIED → (PR aşaması) → PR_CREATED
```

- `VERIFIED` artık **terminal değil, "yerleşik" (settled)** bir durumdur: çıkışları
  `PR_CREATED`, `FAILED` (kalıcı PR hatası), `CANCELLED`. `PR_ENABLED=false` iken run burada
  kalır. Yerleşik durumlar `finished_at` alır ve çökme kurtarması (`recover_interrupted_runs`)
  onları `FAILED` yapmaz; bunun yerine PR aşaması açılışta yeniden kuyruğa alınır.
- `TESTING → PR_CREATED` kenarı kaldırıldı: PR **yalnızca** `VERIFIED`'dan açılabilir.
- Her aşama hatası açık bir `failure_reason` önekine dönüşür: `stale_event`, `github_*`,
  `log_*`, `analysis_*`, `llm_*`, `patch_rejected`, `failure_not_reproduced`,
  `repair_failed: max_attempts_exceeded`, `test_infra_error`, `pr_failed: <kod>`, `queue_full`,
  `interrupted`.

### 14.2 PR aşaması (`services/pull_requests/stage.py`)

| Adım | Kural |
|---|---|
| Önkoşul | Run `VERIFIED`; `repair_outcomes.verified_commit_sha` = son başarılı `PATCHED` test kaydının `source_ref`'i; dal `self-healing/<run-id>`; run deposu = `GITHUB_REPOSITORY`. Önkoşul reddi GitHub'a hiç istek göndermez. |
| Depo kontrolü | `full_name` eşleşmesi, arşivlenmemiş, (PAT'te) `permissions.push`; varsayılan dal güvenli bir ad; run `head_branch` = varsayılan dal; `compare(default_head, head_sha)` = `behind`/`identical` (başarısız commit varsayılan dalda). İlerleme `base_behind_by` olarak kaydedilir ve PR'da belirtilir. |
| Dal | Uzak dal okunur. Yoksa `git push <sha>:refs/heads/<dal>` (refspec'te `+` yok, `--force/--delete/--mirror/--tags` yok); push hatasından sonra uzak dal **yeniden okunur** (push aslında başarılı olmuş olabilir). Farklı bir commit'i gösteren uzak dal asla üzerine yazılmaz. |
| Push öncesi | Publisher çalışma alanında dalı, `HEAD = doğrulanmış commit`'i ve temiz ağacı kontrol eder (testten sonra değişen çalışma alanı → `verified_commit_mismatch`). Yeniden klonlama yapılmaz (`WorkspaceManager.existing_path`). |
| PR | Önce mevcut PR aranır (yalnızca bu deponun dalı; fork'lar yok sayılır). Yoksa içerik oluşturulur, doğrulanır, kaydedilir ve PR açılır (`draft`, `maintainer_can_modify=false`). 422 "already exists" → arama ile benimseme; draft desteklenmiyorsa ayara göre normal PR veya `draft_not_supported`. |
| Belirsiz sonuç | `POST /pulls` zaman aşımı/5xx: istemci tekrar göndermez (idempotent değil); aşama arar, bulamazsa `NEEDS_RECONCILIATION`. Sonraki çalıştırma yine önce arar; GitHub da aynı head/base için ikinci açık PR'ı reddeder. |
| Bitiş | Operasyon `PR_CREATED` (numara, URL, draft, süreler), run `VERIFIED → PR_CREATED` (`pr_url`). |

**Hata sınıfları:** 401/403/404, 409/422 (yinelenen hariç), geçersiz yanıt, politika reddi →
kalıcı (`FAILED`, run `FAILED (pr_failed: …)`). Zaman aşımı, bağlantı, 5xx, 429/rate limit
(istemcinin sınırlı yeniden denemelerinden sonra) → geçici (`NEEDS_RECONCILIATION`, run
`VERIFIED`). `repair_outcomes` hiçbir durumda değiştirilmez.

### 14.3 Tutarlılık, idempotency ve uzlaştırma

GitHub ile SQLite arasında ortak transaction yoktur. Tasarım:

1. **Kalıcı operasyon kaydı** `pull_request_operations` (run başına benzersiz): durum, dal,
   doğrulanmış commit, PR kimliği, süreler, API sayaçları, hata kodu.
2. **Lease:** `claim()` koşullu UPDATE'tir (durum final değil ve lease boş/süresi dolmuş/aynı
   sahip). İkinci worker `busy_or_final` alır ve hiçbir şey yazmaz. Çöken worker'ın lease'i
   `PR_LEASE_SECONDS` sonra devralınabilir. Her güncelleme lease sahibini koşul olarak içerir.
3. **Yazmadan önce oku:** push'tan önce uzak dal, PR oluşturmadan önce PR araması; her
   çalıştırma kaldığı yerden devam eder (`branch_pushed_at` varsa push atlanır).

| Senaryo | Davranış |
|---|---|
| Dal push edildi, DB güncellenemedi | Sonraki çalıştırma uzak dalı doğrulanmış commit'te bulur → benimser, tekrar push etmez |
| Dal push edildi, PR oluşturulamadı | Geçici → `NEEDS_RECONCILIATION`; sonraki çalıştırmada push atlanır, PR açılır |
| PR oluşturuldu, yanıt alınamadı | Hemen arama → benimseme; arama da başarısızsa uzlaştırma bekler |
| PR oluşturuldu, DB yazılamadı / uygulama yeniden başladı | Açılışta `VERIFIED` run'lar yeniden kuyruğa alınır; arama mevcut PR'ı benimser |
| İki worker eşzamanlı | Lease: yalnızca biri GitHub'a yazar |
| Rate limit (429 / `x-ratelimit-remaining: 0`) | İstemci `Retry-After` ≤ `GITHUB_MAX_RATE_LIMIT_WAIT_SECONDS` ise bekler; değilse geçici hata |
| Yetki iptal edildi | 401/403 → kalıcı; push edilmiş dal bırakılır (silinmez) |
| Varsayılan dal ilerledi | İzin verilir, `base_behind_by` kaydedilir ve PR'da uyarılır; başarısız commit varsayılan dalda değilse ret |
| Doğrulanan ≠ gönderilen commit | Push öncesi publisher kontrolü + push sonrası uzak dal okuma + PR head SHA kontrolü (`pr_head_mismatch`) |

### 14.4 Kimlik doğrulama (`infrastructure/github/auth.py`)

- `StaticTokenProvider` (fine-grained PAT) veya `GitHubAppTokenProvider`: App özel anahtarıyla
  RS256 JWT (≤ 10 dk) → `POST /app/installations/{id}/access_tokens` ile **tek depo** ve
  `actions:read, contents:write, pull_requests:write, metadata:read` izinlerine daraltılmış
  kurulum token'ı; süresinden 5 dk önce yenilenir; alındığı anda log maskeleyicisine kaydedilir.
- Push için token, GitHub host'una özel `http.extraHeader` olarak ortamdan verilir; URL, argv,
  `.git/config` ve commit metadata'sı token içermez (testle doğrulanır).

### 14.5 PR içeriği (`services/pull_requests/content.py`)

Başlık sabit şablon: `[self-healing] Automated fix proposal: <KATEGORİ> in <workflow> (run <id>)`
(workflow adı karakter allowlist'i ile temizlenir). Gövde: uyarı bloğu (otomatik oluşturuldu,
insan incelemesi zorunlu, sistem merge yapmaz, testler her davranışı kanıtlamaz), CI hatası ve
kanıt, kök neden, değişen dosyalar, satır sayıları ve patch hash'i, gerekçe, base ve doğrulanmış
commit SHA'ları, hedef dal ve ilerleme, baseline/patch test sonuçları, deneme sayısı, retry
numarası, model ve prompt sürümleri, bilinen sınırlamalar.

- Model/log kaynaklı her metin: secret maskeleme → kontrol ve bidi karakterleri silme → uzunluk
  sınırı → içerikteki en uzun backtick dizisinden uzun bir fence ile kod bloğu.
- Tanımlayıcılar (yol, model adı) yalnızca güvenli karakter kümesine uyarsa gösterilir.
- `validate_content`: başlık öneki ve tek satır, gövde ≤ 60 000 karakter, maskelemeden sonra
  değişmeyen içerik (secret kalmamış), kod blokları dışında mention veya HTML yok, kapanmamış
  blok yok. Doğrulamayı geçemeyen içerik GitHub'a gönderilmez (`pr_content_rejected`).

### 14.6 Retry ve cancel (`services/run_actions.py`, `api/routes/runs.py`)

- **Retry:** `FAILED`/`UNSUPPORTED` → yeni run (`retry_of`, `retry_root`, `retry_number`);
  aynı depo, workflow run ve commit; `GITHUB_REPOSITORY` ve `GITHUB_ALLOWED_WORKFLOWS`
  kontrolü; zincir başına `MAX_RUN_RETRIES`. `runs.retry_of` üzerinde kısmi benzersiz indeks
  (`uq_runs_retry_of`): tekrarlanan/eşzamanlı istekler aynı yeni run'ı döndürür (201 → 200).
  Önceki run ve tüm analiz/patch/test kayıtları değişmez. Kuyruk doluysa yeni run
  `FAILED (queue_full)` ve 503.
- **Cancel:** terminal olmayan her durum (`VERIFIED` dahil) → `CANCELLED`; zaten iptal edilmiş →
  değişiklik yok (idempotent); `PR_CREATED/FAILED/UNSUPPORTED` → 409. Çalışan Docker konteyneri
  `cancel_check` ile öldürülür; LLM isteği yarıda kesilemez, dönüşünde kontrol edilir; kuyruktaki
  iş başladığında run `RECEIVED` olmadığı için işlem yapılmaz. Uzak dal/PR asla kapatılmaz.
- Yarış: iptal ↔ PR oluşturma testleri push öncesi, push ile PR arası ve PR oluşturma
  sırasında iptali kapsar (son durumda PR açık kalır, `run_cancelled=true`).

### 14.7 Metrikler (`summarize_operations`, `--table pr|run`)

`verified_repairs`, `pr_created`, `verified_to_pr_rate` (= `PR_CREATED` / doğrulanmış onarım),
`pr_states`, `pr_failure_reasons`, `push_ms`, `pr_ms`, `webhook_to_pr_ms`, `github_api_calls`,
`github_errors`, `github_retries`, `pr_stage_executions`, `api_retries`, `cancelled_runs`,
`end_to_end` (son durum dağılımı). PR başarısı Repair Success Rate ile birleştirilmez.

### 14.8 Alembic `0006`

`runs.retry_root`, `runs.retry_number`, `uq_runs_retry_of`; `pull_request_operations` tablosu.
SQLite'ta `runs` tablosunu yeniden oluşturan batch modu **kullanılmaz**: `foreign_keys=ON`
iken tablo yeniden oluşturma `attempts` ve tüm bağlı kayıtları cascade ile silerdi (testle
yakalandı). Bunun yerine yerel `ADD COLUMN` / `DROP COLUMN` kullanılır.

## 15. Uygulama notları — FAZ 7A (benchmark ve deney altyapısı)

Ürün davranışı değiştirilmedi; değerlendirme altyapısı mevcut pipeline'ın üzerine kuruldu.

| Modül (`app/benchmark/`) | Sorumluluk |
|---|---|
| `dataset.py` | vaka şeması (Pydantic, `extra=forbid`), yükleme, yapısal doğrulama, aile benzersizliği, yakın kopya taraması, vaka/benchmark hash'leri, manifest |
| `local_runner.py` | yalnızca güvenilir kod (doğrulama, oracle) için ana makine pytest çalıştırıcısı; Docker runner ile aynı fazlar ve sonuç ayrıştırıcısı |
| `validation.py` | yürütme kontrolleri (baseline hatayı üretir, referans tüm testleri geçirir), Docker'da gerçek çalıştırmadan CI logu üretimi, deterministik anlık görüntü commit'leri |
| `config.py` | deney yapılandırması (YAML/JSON), matris açılımı, deneme kimlikleri, yapılandırma hash'i; `local` runner'ı gerçek modellerle reddeder |
| `executor.py` | deneme başına `run_scenario` (gerçek pipeline), commit doğrulaması, model ön kontrolü (indirme yok), kaynak ölçümü, kalıcı deneme durumu ve devam ettirme |
| `environment.py` | git commit/kirli bayrak, paket sürümleri, donanım, GPU (`nvidia-smi`), Ollama digest/sürüm/bellek, Docker imajı, prompt hash'leri, bağlam bütçesi |
| `metrics.py`, `stats.py`, `report.py` | deneme satırları, grup metrikleri (Strict/E2E RSR ve patch oranları mevcut `summarize_*` ile), Wilson GA, kümeli bootstrap, kesin McNemar, Holm; CSV/JSONL/JSON raporları |

- `create_local_repo` artık sabit git kimliği ve zaman damgası kullanır: aynı dosyalar aynı
  commit SHA'sını üretir (benchmark anlık görüntü kimliği).
- `run_scenario` benzersiz depo adı/workflow run kimliği ve beklenen commit kontrolü alır
  (aynı veritabanında tekrar ve devam ettirme çakışmasız).
- Deney veritabanı servisle aynı şemadır (Alembic `0007`): `experiment_runs`, `benchmark_trials`.


## 16. Uygulama notları — FAZ 7B hazırlığı (bağlam oluşturucu v2, ölçüm altyapısı)

### 16.1 Sistem sürümleri

Deneylerin değiştirebildiği bileşenler bir **sistem sürümü** olarak kaydedilir
(`ExperimentConfig.system_version()` → `environment.system_version`):
`context_builder` (`v1` | `v2`), `classifier` (`v1`, değişmedi), `patch_prompt`. Ürün tarafında
`CONTEXT_BUILDER_VERSION` ayarı vardır; varsayılan **`v1`**'dir (v2'nin benimsenmesi ayrı bir
karardır). FAZ 7A'dan sonra eklenen yapılandırma alanları (`context_builder`, `warmup`)
varsayılan değerlerindeyken yapılandırma hash'ine katılmaz: mevcut dört yapılandırmanın hash'i
değişmez (testle sabitlenmiştir), v2 ise yeni hash ve yeni deney kimliği alır.

### 16.2 Bağlam oluşturucu v2 (`services/context_builder.py`)

v1 kod yolu korunur ve `tests/fixtures/context/context_v1_golden.json` ile byte düzeyinde
sabitlenmiştir (54 vaka; altın kayıt v2 yazılmadan önce değiştirilmemiş kodla üretildi). v2,
v1'e üç genel kural ekler; her kural seçilen parçanın gerekçesinde etiketlenir:

| Kural | Ne zaman | Ne yapar | Sınırlar |
|---|---|---|---|
| **R1** | birincil bulgunun dosya konumu yok | sınıflandırıcı sırasındaki, aynı kategoriden ilk konumlu bulguyu çapa yapar; konumu ve (assertion için) testin import'ları kullanılır | başka kategorideki bulgular kullanılmaz; deterministik |
| **R2** | assertion hatası | testin en üst düzey `import pkg.mod` ve `from pkg import altmodul` import'larını depo dosyalarına çözer | tek derinlik, kaynak sırasıyla en fazla 3 ek modül; depoda olmayan (stdlib, üçüncü taraf) modüller kendiliğinden elenir |
| **R3** | DependencyConflict / ModuleNotFound / ImportError | `requirements*.txt` içindeki `-r`, `-c`, `--requirement`, `--constraint` include'larını izler | yol, içeren dosyaya göre çözülür ve yol politikasından geçer (mutlak yol, `..` kaçışı, URL, `$`/`%` değişkenleri, sürücü harfi, ters bölü, hassas dosyalar reddedilir ve `omitted` listesinde `[R3]` ile görünür); derinlik ≤ 2, döngü korumalı; `max_files` ve token bütçesine tabidir |

Kurallar yalnızca sınıflandırma çıktısını ve `SourceProvider` üzerinden depo dosyalarını kullanır;
benchmark meta verisi ve referans düzeltmeler yapısal olarak erişilemez (okuma kaydı tutan
sağlayıcıyla test edilir). `app/benchmark/context_snapshot.py` ve
`scripts/context_snapshot.py` seçimin vaka bazında anlık görüntüsünü (parça içerikleri SHA-256
olarak) üretir, altın kayıtla karşılaştırır ve iki sürüm arasındaki farkı tetiklenen kurallarla
listeler.

**Bilinen sınıflandırıcı sorunu (classifier v1, bilinçli olarak değiştirilmedi):** pytest
assertion açıklaması boş bir `E` satırı içerdiğinde (ör. `At index 0 diff` çıktısı) sınıflandırıcı
tek hatayı iki bulguya böler: konumsuz bir `AssertionError` bulgusu (birincil seçilir) ve
`dosya:satır` içeren ikinci bir bulgu. Etkilenen vakalar: `ast-04`, `ast-06`, `ast-07`. R1 bu
durumu bağlam tarafında telafi eder; sınıflandırıcının düzeltilmesi bağlam değişikliğinin
etkisini izole etmek için ileride ayrı bir `classifier-v2` çalışmasıdır.

### 16.2a Bağlam oluşturucu v3 (FAZ 8C-1B, `services/context_builder_v3.py`)

`CONTEXT_BUILDER_VERSION=v3` (deneylerde `context_builder: v3`) sembol düzeyinde, ilgi
sırasına göre seçim yapar:
- traceback, başarısız testler ve testin çağırdığı tanımlar (AST, import ve alias çözümleme);
- tanım sınırları;
- açıkça kaydedilen dışarıda kalan satırlar;
- parça başlıklarını da sayan token bütçesi.

v1 ve v2 değişmedi. Tasarım ve LLM'siz değerlendirme: `docs/context-builder-v3.md`.

### 16.3 Ölçüm altyapısı

- `LLMResponse.provider_timings_ms`: Ollama `load/prompt_eval/eval/total` süreleri (ns → ms);
  bildirilmeyen alanlar yoktur, uydurulmaz.
- `app/benchmark/llm_recording.py`: deneme sağlayıcısını davranışını değiştirmeden saran
  `RecordingProvider` (çağrı başına gecikme, faz süreleri, token, hata kodu) ve model başına bir
  kez çalışan ısınma (`warmup: true`); soğuk yükleme `environment.warmup` altında ayrı kaydedilir.
- Alembic `0008`: `benchmark_trials.llm_metrics` (JSON, yerel `ADD COLUMN`; eski satırlar korunur).
- Alembic `0009` (FAZ 7C-0):
  - Yeni tablolar: `patch_attempt_diagnostics` (patch denemesi başına maskelenmiş ve boyut
    sınırlı tanı kaydı) ve `trial_executions` (gerçek çalıştırma sırası).
  - Yeni sütunlar: `test_records.cgroup_*` ve `benchmark_trials.planned_position`.
  - `benchmark_trials.feedback` 32 karaktere genişletildi. Bu değişiklik SQLite batch yeniden
    oluşturmasıyla yapılır; tablonun alt tablosu olmadığı için satırlar korunur.
  - Ayrıntı: [experimental-protocol.md](experimental-protocol.md) §12.3.
- `metrics.py`: başarısızlık kodu, LLM / bağımlılık kurulumu / test zaman aşımı sayaçları, vaka
  düzeyi E2E RSR; eşleştirilmiş karşılaştırmalarda birim vakadır (kesin işaret testi + kümeli
  bootstrap), deneme düzeyi McNemar betimseldir; `compare_experiments` iki deneyi eşleştirir.
- `scripts/compare_experiments.py`: iki deney dizinini (ör. arşivlenmiş v1 ve v2) salt okunur
  karşılaştırır; benchmark hash'leri farklıysa reddeder.
- `run_benchmark.py --dry-run`: sistem sürümü, vaka kimlikleri ve modelin kurulu olup olmadığı
  (salt okunur `GET /api/tags`; indirme yok) gösterilir.
