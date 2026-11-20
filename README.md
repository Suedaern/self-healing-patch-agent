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
| 5 | Docker test runner, baseline karşılaştırması, onarım döngüsü, yerel deneyler | ✅ |
| 6 | GitHub PR entegrasyonu, retry/cancel API, uçtan uca iş akışı | ✅ |
| 7A | Akademik deney protokolü, benchmark veri kümesi, tekrarlanabilir değerlendirme | ✅ |
| 7B | Büyük ölçekli LLM deneyleri, dağıtım, CI | ⏳ |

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
| `GET /runs/{id}` | Run durumu, retry zinciri ve PR operasyonu (`X-API-Key`) |
| `POST /runs/{id}/retry` | Yeni bağlı run (`retry_of`); idempotent (201 / 200) |
| `POST /runs/{id}/cancel` | Terminal olmayan run'ı iptal eder; idempotent |
| `POST /runs/{id}/pull-request` | `VERIFIED` run için PR aşamasını (yeniden) kuyruğa alır |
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
- `PATCH_FORMAT`: `block_replacement` (varsayılan; LLM eski/yeni blok verir, diff'i sistem üretir;
  eski ad `search_replace` takma ad olarak kabul edilir) veya `unified_diff` (LLM diff'i kendisi
  yazar). İkisi de aynı güvenlik doğrulamasından geçer (FAZ 4).
- `TEST_RUNNER=docker` (varsayılan) onarım döngüsünü açar; `none` tek seferlik patch moduna döner.
  `PATCH_PROMPT_VERSION=patch-v2` geri bildirimli prompt'tur. `TEST_INSTALL_NETWORK` varsayılan
  `none`'dır (ağsız); `host` reddedilir. Docker sınırları `DOCKER_*` ayarlarıyla belirlenir.
- `PR_ENABLED=false` (varsayılan): GitHub'a hiçbir şey yazılmaz; doğrulanmış run'lar `VERIFIED`
  kalır. `GITHUB_AUTH_MODE=app` GitHub App, `token` fine-grained PAT kullanır. Ayrıntılar:
  [docs/github-setup.md](docs/github-setup.md).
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
- **Sonuç:** uygulanmış patch test aşamasına geçer (aşağıya bakın). **Uygulanmış patch, onarılmış
  hata demek değildir**; onarım yalnızca testler doğrularsa `VERIFIED` olur. `TEST_RUNNER=none`
  ile tek seferlik mod korunur (deneme `READY_FOR_TESTING`, run `FAILED (test_stage_unavailable)`).
  Hiçbir push, merge veya varsayılan dala yazma işlemi yoktur.

Örnek red nedenleri (`patch_rejected: <kod>`): `block_not_found`, `block_ambiguous`,
`diff_context_mismatch`, `diff_malformed`, `path_unsafe`, `sensitive_file`, `workflow_file`,
`git_metadata`, `test_file_forbidden`, `file_not_in_context`, `binary_file`, `unsupported_operation`,
`limit_exceeded`, `duplicate_patch`, `post_apply_violation`. Tam liste: [docs/architecture.md §12](docs/architecture.md).

### Üç metrik ayrı ölçülür

| Metrik | Tanım | Durum |
|---|---|---|
| Patch Generation Rate | geçerli formatta (ve reddedilmemiş) patch / model çağrılan patch adımları | FAZ 4 |
| Patch Application Rate | güvenlik kontrollerinden geçip uygulanan patch / model çağrılan patch adımları | FAZ 4 |
| Repair Success Rate | run düzeyinde, açık paydalı (aşağıya bakın) | FAZ 5 |

```bash
python scripts/export_metrics.py --table patch --output results/patches.csv
python scripts/export_metrics.py --summary      # model ve format bazında oranlar (JSON)
```

## Docker test runner ve onarım döngüsü

```text
analiz → baseline testleri (patch'siz base) ──yeniden üretilmedi──→ UNSUPPORTED (failure_not_reproduced)
      → deneme 1..MAX_REPAIR_ATTEMPTS: temiz çalışma alanı → patch (+ önceki denemelerin geri bildirimi)
      → git archive (commit) → Docker testleri → baseline ile karşılaştırma
      → VERIFIED  |  REPAIRING → sonraki deneme  |  FAILED (repair_failed: max_attempts_exceeded)
```

- **Önce bir kez imajı oluşturun:**
  `docker build -f benchmark/v1/                   # shpa-bench vakaları + manifest (hash'lerle sabitlenmiş)
experiments/configs/            # deney matrisleri (pilot, oracle, ablasyon)
docker/test-runner.Dockerfile -t self-healing-test-runner:py3.13 .`
- **Testler ağsız çalışır** (`--network none`), root olmayan kullanıcıyla (65534), `--cap-drop ALL`,
  `no-new-privileges`, salt okunur kök dosya sistemi, bellek/CPU/PID/dosya boyutu/açık dosya
  sınırları ve timeout ile. Docker soketi, host dizini, `.env`, token veya SSH anahtarı konteynere
  girmez. Test edilen içerik commit'in `git archive` çıktısıdır (canlı çalışma ağacı değil).
- **Bağımlılık kurulumu ayrı bir fazdır** ve varsayılan olarak **ağsızdır**
  (`TEST_INSTALL_NETWORK=none`): gereksinimlerin imajda zaten bulunduğu kontrol edilir. Ağ yalnızca
  açıkça bir Docker ağı adı verilirse kullanılır (ör. egress proxy'li ağ); `host` reddedilir.
  Kurulum hatası `INSTALL_FAILED` olarak ayrı raporlanır.
- **Karar:** pytest çıkış kodu belirleyicidir (rapor güvenilmez veridir). 0 test başarı sayılmaz.
  `VERIFIED` = baseline başarısızlığı yeniden üretti + patch'li testler geçti + yeni başarısızlık,
  kaybolan veya yeni atlanan test yok. Test silmek/atlamak `REGRESSION` olarak yakalanır.
  Altyapı hataları (daemon/imaj yok, konteyner hatası) patch'e yüklenmez.
- **Her deneme temiz base'den başlar**; önceki patch'ler modele yalnızca yapılandırılmış geri
  bildirim olarak gider (`patch-v2` prompt'u: diff, test sonucu, başarısız testler, regresyonlar;
  güvenilmeyen veri olarak işaretli, boyut sınırlı, maskeli). Aynı patch tekrar edilirse
  `duplicate_patch` ile reddedilir ve bütçeden düşer.
- İptal çalışan konteyneri `docker kill` ile durdurur; tüm konteyner/volume'ler her yolda silinir,
  açılışta önceki çökmelerden kalanlar temizlenir.

> Docker güçlü bir izolasyon sınırı değildir (paylaşılan çekirdek). Güvenilmeyen depolar için
> üretimde ayrı, tek kullanımlık bir worker VM önerilir. Ayrıntılar: [docs/architecture.md §13](docs/architecture.md).

### Repair Success Rate (açık payda)

- **Payda:** onarım döngüsüne girip modelin onarım yeteneğini ölçen run'lar: `VERIFIED`,
  `PASSED_UNVERIFIED_BASELINE`, `FAILED_MAX_ATTEMPTS`, `MODEL_DECLINED`.
- **Paydadan hariç, ayrıca raporlanır:** `NOT_REPRODUCED`, `INFRA_ERROR`, `PROVIDER_ERROR`,
  `CANCELLED` ve döngüye hiç girmeyen (analizde biten) run'lar.
- **RSR (katı)** = `VERIFIED` / payda · **esnek** = (`VERIFIED` + `PASSED_UNVERIFIED_BASELINE`) / payda ·
  **ilk deneme başarı oranı** ayrıca. Hata kategorisine göre kırılım vardır.

```bash
python scripts/export_metrics.py --table test --output results/tests.csv
python scripts/export_metrics.py --table repair --output results/repairs.csv
python scripts/export_metrics.py --summary
```

### Yerel deneyler (GitHub gerekmez)

```bash
python scripts/run_experiment.py --list
python scripts/run_experiment.py                                   # 10 senaryo, mock LLM, oracle runner
python scripts/run_experiment.py --runner docker                   # gerçek Docker testleri
python scripts/run_experiment.py --llm ollama --model qwen2.5:7b-instruct-q4_K_M --runner docker \
    --scenario name_error --scenario syntax_error --repetitions 3 --experiment-id qwen7b
```

Senaryolar gerçek üretim aşamalarından geçer (log alma → analiz → baseline → onarım döngüsü).
Sonuçlar `data/experiments/<id>/` altına yazılır (SQLite, `analysis/patch/test/repair.csv`,
`summary.json`). Gerçek modelle betikli patch'ler kullanılmaz; sonuç modelin başardığıdır.

**Örnek gerçek çalıştırma** (qwen2.5:7b-instruct-q4_K_M, Ollama, CPU; Docker runner; tek tekrar;
istatistiksel genelleme için yeterli değildir):

| Senaryo | Sonuç | Denemeler |
|---|---|---|
| syntax_error | VERIFIED | 1 |
| module_not_found | VERIFIED | 1 |
| assertion_failure | VERIFIED | 1 |
| name_error | FAILED_MAX_ATTEMPTS | 3 (test başarısız, `duplicate_patch`, test başarısız) |
| not_reproduced | NOT_REPRODUCED (paydadan hariç) | 0 |

Katı RSR = 3/4 = 0.75. `name_error`'da model `c` değişkenini düzeltmek yerine imzaya `c` parametresi
ekledi (`def add(a, b, c)`, sonra `c=0`); geri bildirim davranışı değiştirdi ama doğru düzeltmeye
ulaşamadı.

## GitHub Pull Request aşaması (FAZ 6)

```text
VERIFIED → önkoşullar (doğrulanmış commit = testleri geçen commit, depo allowlist, commit varsayılan dalda)
        → uzak dal kontrolü → git push <tam-sha>:refs/heads/self-healing/<run-id> (force yok)
        → mevcut PR araması → draft PR → PR_CREATED
```

- **Asla otomatik merge yok.** İstemci ve publisher'da merge, PR kapatma, dal silme, force-push
  veya varsayılan dala yazma yeteneği yoktur (testlerle statik olarak da doğrulanır).
- Push edilen commit, FAZ 5'te test edilen commit'in kendisidir; çalışma alanı testten sonra
  değişmişse (kirli ağaç, HEAD farklı) push reddedilir.
- **Tutarlılık:** GitHub ile veritabanı arasında transaction yoktur; bu yüzden run başına kalıcı
  bir `pull_request_operations` kaydı, lease (tek worker) ve "yazmadan önce oku" kuralı
  kullanılır. Yanıtı kaybolan PR oluşturma körlemesine tekrarlanmaz, önce aranır; geçici
  hatalar `NEEDS_RECONCILIATION` olarak bekler ve açılışta otomatik uzlaştırılır.
- PR açıklaması yapılandırılmıştır; model/log kaynaklı metinler güvenilmez kabul edilip kod
  bloklarında aynen gösterilir (prompt injection, mention, HTML etkisiz), secret'lar maskelenir.
- **PR başarısı onarım başarısı değildir:** `verified_to_pr_rate` ayrı raporlanır; PR hatası
  Repair Success Rate'i değiştirmez.

Kurulum (GitHub App / PAT izinleri, webhook), PR yaşam döngüsü ve retry/cancel kullanımı:
**[docs/github-setup.md](docs/github-setup.md)**.

```bash
python scripts/run_experiment.py --pull-requests git   # yerel bare repo'ya gerçek push + sahte GitHub API
python scripts/export_metrics.py --table pr --output results/pull_requests.csv
python scripts/export_metrics.py --table run --output results/runs.csv
python scripts/export_metrics.py --summary              # analysis / patch / repair / operations
```

Operasyonel metrikler (`operations` özeti): branch push süresi, PR oluşturma süresi, GitHub API
çağrı / hata / retry sayıları, webhook → PR süresi, `VERIFIED → PR_CREATED` dönüşüm oranı, PR
başarısızlık nedenleri, retry ve iptal sayıları, uçtan uca sonuç dağılımı; model ve doğrulanmış
commit kimlikleri `pr` tablosundadır.

## Akademik değerlendirme (FAZ 7A)

- **Araştırma soruları:** [docs/research-questions.md](docs/research-questions.md)
- **Benchmark veri kümesi** (`shpa-bench` 1.0.0, 54 vaka: 7 kategori × 7 + 5 kapsam dışı):
  [docs/benchmark-dataset.md](docs/benchmark-dataset.md)
- **Metrik tanımları** (pay/payda/hariç tutulanlar): [docs/metrics-definition.md](docs/metrics-definition.md)
- **Deney protokolü** (matris, tekrarlanabilirlik, istatistik, geçerlilik tehditleri):
  [docs/experimental-protocol.md](docs/experimental-protocol.md)

```bash
python scripts/validate_benchmark.py --execute docker          # 54 vakanın doğrulanması
python scripts/run_benchmark.py --config experiments/configs/pilot.yaml --dry-run   # 1296 deneme
python scripts/run_benchmark.py --config experiments/configs/oracle-docker.yaml     # oracle tavanı
python scripts/run_benchmark.py --config <cfg> --resume <experiment_run_id>          # devam
python scripts/analyze_benchmark.py data/benchmarks/<experiment_run_id>
```

Her deneme gerçek pipeline'dan geçer (log → analiz → baseline → ≤ 3 deneme); ajan yalnızca
hatalı depoyu ve CI logunu görür, referans düzeltme ve değerlendirme meta verisi prompt'a girmez.
Vakalar hash'lerle sabitlenir, anlık görüntü commit'leri deterministiktir; her deney
yapılandırma hash'i, benchmark hash'i, agent commit'i, model digest'leri, Docker imajı, ortam ve
donanım bilgisiyle kaydedilir. Kurulu olmayan modeller **otomatik indirilmez** (`SKIPPED`).
`oracle` koşulu referans düzeltmeyi oynatarak harness'i doğrular; araştırma sonucu değildir.

### FAZ 7B hazırlığı: sistem sürümleri ve bağlam oluşturucu v2

Bağlam oluşturucunun iki sürümü vardır (`CONTEXT_BUILDER_VERSION` / yapılandırmada
`context_builder`, varsayılan `v1`); v2 üç genel kural (R1–R3) ekler, v1 altın kayıtla byte
düzeyinde sabittir ([docs/architecture.md](docs/architecture.md) §16). Her deney sistem
sürümünü kaydeder; v1 ve v2 oracle sonuçları `experiments/archive/` altında ayrı kimliklerle
dondurulmuştur.

```bash
python scripts/context_snapshot.py --version v2 --check tests/fixtures/context/context_v2_golden.json
python scripts/run_benchmark.py --config experiments/configs/oracle-docker-v2.yaml   # v2 tavanı
python scripts/run_benchmark.py --config experiments/configs/smoke-llm.yaml --dry-run  # 8 deneme
python scripts/compare_experiments.py --a experiments/archive/oracle-docker-v1-confirm \
    --b experiments/archive/oracle-docker-v2 --output data/comparisons/v1-vs-v2
```

**Bağlam oluşturucu v3 (FAZ 8C-1B):**
- Sembol düzeyinde ve ilgi sırasına göre seçim yapar.
- Dışarıda kalan satırları açıkça kaydeder.
- Bütçeyi gerçek Qwen2 tokenizer'ıyla ölçebilir.
- Ayrıntılar ve LLM'siz v2/v3 karşılaştırması:
  [docs/context-builder-v3.md](docs/context-builder-v3.md).

```bash
python scripts/context_snapshot.py --version v3 --check tests/fixtures/context/context_v3_golden.json
python scripts/context_eval.py --out <dizin> --benchmark benchmark/validation-v1 --benchmark benchmark/v1
```

Gerçek LLM smoke testi (`smoke-llm-1`) ve geri bildirim ablasyonu (`feedback-ablation-v2-1`)
tamamlanmış ve `experiments/archive/` altında dondurulmuştur. İstatistiksel birim vakadır;
tekrarlar bağımsız gözlem sayılmaz.

### FAZ 7C-0: üç koşullu, tekrarlı deney altyapısı

Bu altyapı hazırlanmıştır ama henüz çalıştırılmamıştır. Ayrıntılar:
[docs/experimental-protocol.md](docs/experimental-protocol.md) §12.

**Stratejiler:**
- `single`: tek deneme.
- `retry_no_feedback`: ≤ 3 deneme; modele yalnızca önceden kayıtlı nötr bildirim gider.
- `retry_with_feedback`: ≤ 3 deneme; `patch-v2` test geri bildirimi verilir.

**Deney düzeni ve kayıtlar:**
- **Sıralama:** seed'li ve dengeli (`order: counterbalanced`). Planlanan sıra `schedule.json`'a,
  gerçek sıra `executions.csv`'ye yazılır.
- **Tanı kaydı:** reddedilen patch'ler dahil, her deneme için maskelenmiş ve boyut sınırlı bir
  tanı kaydı tutulur.
- **Ölçümler:** Ollama bağlantı ölçümü ve cgroup tabanlı test kaynak sayaçları alınır.
- **Sınıflandırma:** `outcome-taxonomy-v1`.

```bash
python scripts/run_benchmark.py --config experiments/configs/strategy-pilot-v1.yaml --dry-run    # 42
python scripts/run_benchmark.py --config experiments/configs/strategy-ablation-v1.yaml --dry-run # 441
python scripts/probe_llm_connection.py --url http://localhost:11434 --url http://127.0.0.1:11434
python scripts/estimate_experiment_cost.py --trials experiments/archive/feedback-ablation-v2-1/trials.csv
python scripts/reanalyze_archive.py --archive experiments/archive/feedback-ablation-v2-1 \
    --output experiments/reanalysis/feedback-ablation-v2-1/strategy-analysis-v1
```

Pilot ve ana deney **ayrı onay olmadan çalıştırılmaz**.

### FAZ 8C-2A: bağımsız benchmark ve SHPA-v2 ablation planı

Bu aşama hazırlanmıştır ama çalıştırılmamıştır.

- **Benchmark:** `benchmark/validation-v2` (`shpa-validation` 2.0.0). 24 desteklenen vaka
  (7 proje) ve 11 desteklenmeyen vaka içerir. Seçim modelsiz yapıldı. Kural ve sonuçlar:
  [docs/validation-set-protocol-v2.md](docs/validation-set-protocol-v2.md). Kayıt:
  `experiments/validation-set/validation-v2/`.
- **Ablation:** A/B/C kollarıyla blok dengeli bir plan (`abc-latin-blocks-v1`), önceden kayıtlı
  analiz ve pilot. Ayrıntılar: [docs/ablation-protocol-v2.md](docs/ablation-protocol-v2.md).

```bash
python scripts/validate_benchmark.py --root benchmark/validation-v2 --execute docker   # 35/35
python scripts/run_ablation.py --plan experiments/plans/shpa-v2-ablation/plan.json \
    --output data/benchmarks/shpa-v2-ablation --i-have-approval    # yalnızca onaydan sonra
```

### FAZ 8C-2B: genişletilmiş benchmark, r2 planı ve pilot

- **Benchmark:** `benchmark/validation-v2-1` (`shpa-validation` 2.1.0). 40 desteklenen vaka
  (16 proje) ve 12 desteklenmeyen vaka; 2.0.0'ın 35 vakası bayt düzeyinde aynen içindedir.
  Kural ve sonuçlar: [docs/validation-set-protocol-v2-1.md](docs/validation-set-protocol-v2-1.md).
  Kayıt: `experiments/validation-set/validation-v2-1/`. 2.0.0 değişmeden korunur.
- **Ablation r2:** aynı tasarım ve analiz, yalnızca benchmark değişti
  ([docs/ablation-protocol-v2-r2.md](docs/ablation-protocol-v2-r2.md),
  `experiments/plans/shpa-v2-ablation-r2/`). Tam ablation ayrı onay gerektirir.
- **Pilot:** yalnızca geliştirme vakalarında 30 deneme
  (`experiments/plans/shpa-v2-pilot/`; ön kontrol `scripts/pilot_precheck.py`). Bağımsız
  doğrulama değildir. Sonuç arşivi: `experiments/archive/shpa-v2-pilot-1/` (30/30 tamamlandı,
  0/24 doğrulanmış onarım, güvenlik ihlali yok, 2,13 saat).

```bash
python scripts/validate_benchmark.py --root benchmark/validation-v2-1 --execute docker   # 52/52
python scripts/pilot_precheck.py --plans experiments/plans/shpa-v2-pilot \
    --out experiments/plans/shpa-v2-pilot/precheck.json
```

### FAZ 8C-2C: pilot kök neden analizi

- **Rapor:** [docs/faz8c2c-pilot-root-cause-analysis.md](docs/faz8c2c-pilot-root-cause-analysis.md).
  Kanıt: `experiments/audits/shpa-v2-pilot-1-rca/`; düzeltmeler:
  `experiments/errata/shpa-v2-pilot-1/`.
- **Başlıca bulgular:**
  - U+200B etkisizleştirmesi kesin blok kopyalamayı bozuyor.
  - A kolunda istem sağlayıcı tarafından kırpılıyor.
  - v3 bağlam iki vakada düzeltmeyi içeren bağımlılığı düşürüyor.
  - Bellek koruması yalnızca deneme başında ölçüyor.
- **Öneriler uygulanmadı;** onay bekliyor. Tam ablation onaylanmadı.

### FAZ 8C-2D-1: sistem hatalarının giderilmesi (çevrimdışı; gerçek LLM yok)

- **Rapor:** [docs/faz8c2d1-system-fixes.md](docs/faz8c2d1-system-fixes.md).
- **Yeni bileşen sürümleri** (varsayılanlar eski davranışı ve karmaları korur):
  - `patch_marker_escape: reversible-v2` (U+200B geri çevirme);
  - `prompt_diagnostics` (prompt-diag-v1, salt ölçüm);
  - `memory-guard-v2`;
  - `analysis-validation-v3`;
  - `context_builder: v4` (kısaltılmış görünüm).
- **r3 taslağı:** kollar `experiments/configs/shpa-v2-{a,b,c}-r3.yaml` ve
  `shpa-v2-pilot-{a,b,c}-r3.yaml`; planlar `experiments/plans/shpa-v2-ablation-r3/` ve
  `experiments/plans/shpa-v2-pilot-r3/`. Hiçbiri çalıştırılmadı.
- **Düzeltme:** `experiments/errata/shpa-v2-pilot-1-e3/`.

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
| Contents | Read and write | Kaynak dosya okuma; `self-healing/*` dalına push (FAZ 6) |
| Pull requests | Read and write | Draft PR açma ve mevcut PR'ı sorgulama (FAZ 6) |

GitHub App (önerilen) aynı dört izinle kurulur; ayrıntılar [docs/github-setup.md](docs/github-setup.md).
İstemci yalnızca `self-healing/*` dalları ve PR'lar oluşturabilir; merge, kapatma, silme veya
force-push işlemi içermez. Hedef depoda varsayılan dal için branch protection önerilir.

## Testler ve kalite kontrolleri

```bash
pytest                         # unit + integration + mock E2E (gerçek GitHub/LLM/Docker gerektirmez)
pytest --cov --cov-report=term-missing
ruff check . && ruff format --check .
mypy
```

`benchmark` işareti tüm benchmark vakalarını çalıştırır (yavaş; `pytest -m benchmark`,
Docker ile `pytest -m "benchmark and docker"`). Pytest işaretleri: `live` (gerçek GitHub/LLM kimlik bilgisi gerekir) ve `docker` (Docker daemon
ve runner imajı gerekir) varsayılan olarak çalıştırılmaz: `pytest -m "docker and not live"`
gerçek konteyner testlerini, `pytest -m live` gerçek Ollama + Docker uçtan uca testini çalıştırır
(`OLLAMA_MODEL` ile model seçilir; kurulu değilse atlanır). Varsayılan test paketi Docker
gerektirmez: Docker CLI sahte bir istemciyle, testler deterministik bir oracle ile simüle edilir. Git çalışma alanı testleri `git`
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
│   ├── run_actions.py          # retry (bağlı yeni run) ve cancel, idempotent
│   ├── pull_requests/          # PR aşaması (lease, uzlaştırma), güvenli PR içeriği
│   ├── webhook_service.py      # olay filtreleme, idempotency, run kaydı
│   ├── repair_pipeline.py      # arka plan pipeline'ı (doğrulama, log alma, analiz)
│   ├── log_archive.py          # güvenli ZIP işleme → yapılandırılmış loglar
│   ├── log_analyzer.py         # deterministik hata sınıflandırma
│   ├── context_builder.py      # hatayla ilişkili kod parçalarının seçimi
│   ├── analysis_service.py     # analiz aşaması (kayıt, artifact, durum geçişleri)
│   ├── patch_service.py        # patch aşaması (üretim, doğrulama, atomik uygulama, kayıt)
│   ├── patching/               # şemalar, blok değiştirme, katı diff parser, kanonik diff, PatchValidator
│   ├── repair_controller.py    # onarım döngüsü: baseline, denemeler, test kararı, sonuç kaydı
│   ├── repair_feedback.py      # sonraki deneme için sınırlı, maskeli geri bildirim
│   ├── testing/                # pytest sonuç ayrıştırma, baseline karşılaştırma, oracle runner
│   ├── stage_support.py        # aşamalar için ortak durum geçişi / iptal yardımcıları
│   ├── metrics_export.py       # ölçüm kayıtlarını CSV/JSONL'e aktarma
│   └── metrics_summary.py      # PGR / PAR / Repair Success Rate özetleri
├── benchmark/                  # benchmark şeması, doğrulama, deney matrisi, yürütücü, metrikler, istatistik
├── experiments/                # yerel deney senaryoları ve çalıştırıcı (GitHub'sız)
├── infrastructure/
│   ├── database/               # engine, ORM, repository'ler, Alembic migration'ları, migrator
│   ├── docker/                 # Docker CLI, test runner, pytest rapor eklentisi, kurulum yardımcısı
│   ├── git/                    # sertleştirilmiş git runner, izole çalışma alanı, branch publisher
│   ├── github/                 # REST istemcisi (PR uçları dahil), App/PAT kimlik doğrulama
│   ├── source/providers.py     # yerel / GitHub Contents kaynak okuyucuları
│   └── storage/artifacts.py    # run başına artifact dosyaları
└── workers/queue.py            # arka plan iş kuyruğu (JobQueue protokolü + in-process)
docker/test-runner.Dockerfile   # test runner imajı (python:3.13-slim + pytest, USER 65534)
scripts/run_experiment.py       # yerel deneyler (mock/Ollama × oracle/Docker)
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
- GitHub'a yazma yalnızca `PR_ENABLED=true` iken, yalnızca doğrulanmış commit için ve yalnızca
  `self-healing/<run-id>` dalına yapılır; PR başlığı sabit şablondur, açıklamadaki güvenilmez
  metinler kod bloklarında gösterilir ve gönderimden önce son bir doğrulamadan geçer.
- Yönetim uçları (`/runs/...`) `X-API-Key` ister; anahtar yoksa kapalıdır (503).
- Depo testleri güvenilmeyen koddur ve yalnızca kısıtlı Docker konteynerlerinde çalışır: ağ yok,
  root yok, capability yok, salt okunur kök dosya sistemi, kaynak sınırları, timeout; host dizini,
  Docker soketi veya kimlik bilgisi bağlanmaz; ortam değişkenleri açıkça verilir. Bağımlılık
  kurulumu hiçbir zaman kendiliğinden ağ erişimine dönüşmez.
- Test raporu güvenilmez veridir; karar pytest çıkış kodu ve baseline karşılaştırmasıyla verilir.
  Test silen, atlayan veya zayıflatan patch'ler politika (test dosyaları) ve regresyon kontrolüyle
  engellenir.

## Bilinen sınırlılıklar

- Arka plan kuyruğu süreç içidir; süreç yeniden başlarsa yarım kalan run'lar `FAILED`
  (`interrupted`) olarak kapatılır ve retry ile yeniden başlatılabilir.
- SQLite'ta Alembic `ALTER` işlemleri batch modunda (tablo yeniden oluşturma) yapılır; büyük
  tablolarda yavaş olabilir. Downgrade'ler yalnızca açık komutla çalıştırılır ve FAZ 4 tablolarını
  siler. Ayrıntılar: [docs/architecture.md §12.7](docs/architecture.md).
- Kuyruk doluyken gelen olay `FAILED (queue_full)` olarak kaydedilir ve 503 döner; GitHub'ın
  aynı delivery'yi yeniden göndermesi `duplicate` sayılır. Yeniden deneme retry endpoint'iyle
  yapılacaktır (FAZ 6).
- PR aşaması gerçek GitHub'a karşı henüz çalıştırılmadı (yalnızca sahte GitHub API'si ve yerel
  bare depoya gerçek `git push` ile test edildi); ilk gerçek bağlantı için
  [docs/github-setup.md §6](docs/github-setup.md).
- Yalnızca varsayılan dalda başarısız olan run'lar için PR açılır (başka dallar
  `run_not_on_default_branch` ile reddedilir).
- İş kuyruğu süreç içidir; birden fazla süreç aynı veritabanını kullanırsa PR operasyonu lease
  ile korunur ama run pipeline'ı için dağıtık kilit yoktur.
- Push zaman aşımına uğrayıp uzak dal da okunamazsa işlem `NEEDS_RECONCILIATION`'da bekler;
  çalışma alanı silinirse doğrulanmış commit kaybolur ve PR `verified_commit_unavailable` ile
  başarısız olur.
- Docker güçlü bir izolasyon sınırı değildir; güvenilmeyen depolar için ayrı worker VM önerilir.
  Docker Desktop (Windows) altında ek VM katmanı ve ~1–1.5 s konteyner başlatma maliyeti vardır.
- Varsayılan çevrimdışı kurulum yalnızca imajda bulunan bağımlılıklarla çalışır; başka paketler
  gerektiren depolar için açıkça bir kurulum ağı (tercihen egress proxy'li) ve/veya özel imaj gerekir.
- Test runner yalnızca pytest destekler.
- Tepe bellek / maks CPU `docker stats` örneklemesiyle (~1 s) ölçülür; çok kısa testlerde değer
  `None` olabilir.
- Oracle test runner (varsayılan testler ve mock deneyler) gerçek kodu çalıştırmaz; gerçek davranış
  `--runner docker` ve `pytest -m docker` ile doğrulanır.
- Çalışma alanları `WORKSPACES_DIR` altında run başına tutulur ve otomatik temizlenmez (inceleme ve
  FAZ 6 için); disk kullanımı izlenmelidir.
- UNIFIED_DIFF modunda eklenen satırlar dosyanın satır sonu stilini alır; yalnızca satır sonu
  değiştiren (CRLF→LF) bir değişiklik ifade edilemez (Hypothesis ile bulundu, belgelendi).
- Büyük dosyalar modele alıntı (excerpt) olarak gösterilir; alıntı da bütçeye sığmazsa dosya
  düzenlenemez.
- Token tahmini `karakter/4` yaklaşımıdır (tokenizer kullanılmaz); gerçek token sayısı yalnızca
  sağlayıcı bildirdiğinde kaydedilir.
- Sınıflandırıcı kural tabanlıdır; desteklenen formatlar dışındaki loglarda `UNKNOWN` döner.
- Prompt injection önlemleri riski azaltır ama ortadan kaldırmaz; bu nedenle çıktı doğrulaması
  ve yama güvenlik politikası ayrı katmanlar olarak korunur.
