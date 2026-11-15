# Mimari — CI/CD Self-Healing Patch Agent

> Durum: FAZ 3 tamamlandı (2026-11-15). Uygulama notları §9 (FAZ 1), §10 (FAZ 2), §11 (FAZ 3).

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
    PATCH_GENERATED --> PATCH_APPLIED
    PATCH_GENERATED --> REPAIRING: yama doğrulanamadı / uygulanamadı
    PATCH_APPLIED --> TESTING
    TESTING --> PR_CREATED: testler geçti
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
