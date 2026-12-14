# 03. Doğrulanmış yöntem

Her madde, belirtilen kaynak dosyada okunarak doğrulanmıştır. Kod parçaları `appendix/` altındadır.

## 3.1 Sistem ve kapsam

SHPA, başarısız bir Python CI işini alır ve şu adımları uygular:

1. Hatayı deterministik olarak sınıflandırır.
2. İlgili kaynak bağlamını seçer.
3. İki LLM adımıyla yama önerir: analiz ajanı ve yama ajanı.
4. Yamayı güvenlik politikasından geçirir.
5. İzole bir git çalışma alanına uygular.
6. Ağsız bir Docker konteynerinde testleri çalıştırır.
7. Yalnızca kanıt tutarlıysa onarımı VERIFIED sayar.

Yayın yalnızca `self-healing/*` dalına ve taslak PR olarak yapılır. Kodda merge çağrısı yoktur (`app/infrastructure/git/publisher.py`, `docs/architecture.md` §5).

**Mimari ajan sayısı.** İki ayrı LLM rolü vardır (analiz, yama). Aynı yerel modeli kullanırlar ve sırayla çalışırlar. Bu bir çok-ajanlı müzakere sistemi değildir; ajanlar arasında serbest mesajlaşma yoktur.

## 3.2 Bileşenler

Tablo 1 (`tables/csv/tab01_system_components.csv`) her bileşenin modülünü ve deneylerde çalışıp çalışmadığını verir. Ayrıca bkz. Şekil 1 (fig01).

## 3.3 Onarım algoritması

Kaynak: `app/services/repair_controller.py` modül açıklaması; Şekil 2.

1. **Giriş:** webhook (HMAC, filtre, idempotency) ya da benchmark yürütücü (yerel depo görüntüsü + kayıtlı CI logu). Vaka meta verisi ve referans düzeltme modele hiçbir zaman verilmez (`app/benchmark/executor.py`).
2. **Log analizi:** deterministik temizleme, maskeleme ve sınıflandırma; LLM yok (`app/services/log_analyzer.py`). Desteklenmeyen kategori → `UNSUPPORTED`.
3. **Bağlam:** v2 (dosya/fonksiyon) ya da v4 (ast tabanlı sembol seçimi, öncelik, bütçe, özet görünüm). Bkz. Şekil 3.
4. **Analiz ajanı:** JSON şeması + Pydantic doğrulaması; geçersiz çıktıda sınırlı onarım turu. `is_supported=false` (model reddi) → `UNSUPPORTED`.
5. **Baseline:** yamasız commit'te testler. Hata yeniden üretilmezse → `UNSUPPORTED (failure_not_reproduced)`.
   - `fail-closed-v1`'de değerlendirilemeyen baseline → `FAILED (baseline_*)`.
6. **Deneme döngüsü** (en fazla 3): her deneme temiz çalışma alanında başlar.
   - Yama ajanı blok değiştirme önerir.
   - Doğrulayıcı 3 aşamada denetler.
   - Güvenli uygulama ve commit yapılır.
   - Docker testi çalışır.
   - Hüküm baseline ile karşılaştırılır: hedef testler düzelmeli, yeni başarısızlık ya da test kaybı olmamalı.
   - Reddedilen, uygulanamayan ve başarısız denemeler bütçeden düşer.
7. **Doğrulama:** `fail-closed-v1` kanıt kontrolü (baseline, yamalı test, yama kimliği). Eksik kanıt → `FAILED`.
8. **Yayın** (yalnızca servis modunda): dal push + taslak PR. Benchmark yürütücüsü bu aşamaya geçmez.

## 3.4 İstem mühendisliği

Kaynak: `appendix/prompts/` (bayt düzeyinde kopya, SHA-256 ile).

- **Sürümler:**
  - `analysis-v1`: 7C-2, 7D-2, 8B ve r3 kol A/B.
  - `analysis-v2`: r3 kol C.
  - `patch-v2`: 7C-2'den itibaren bütün deneyler.
  - `retry-neutral-v1`: YD stratejisi.
- Her sürümde `system.md`, `user.md` ve `repair.md` bulunur. JSON onarım turunu `repair.md` yönetir.
- Yama istemi biçim talimatı içerir: blok değiştirme (deneylerde kullanıldı) ya da unified diff (deneylerde kullanılmadı). YD+GB için ayrıca `feedback.md` vardır.
- **Kullanılmayan teknikler:** few-shot örnek, chain-of-thought / tree-of-thought ve GBNF grameri yoktur.
- **Yapılandırılmış çıktı:** Ollama `format` alanına JSON şeması verilir (`app/llm/ollama_provider.py`). Yanıt Pydantic ile doğrulanır (`app/agents/structured.py`).
- **Model parametreleri:**
  - temperature 0.
  - seed 42; 7C-2/7D-2/8B'de tekrar başına türetilen seed (`seed_strategy: per_repetition`).
  - `num_ctx` 8192; en fazla 2048 çıktı token'ı; zaman aşımı 600 s.
- **Bütçe:**
  - v4 bağlam bütçesi 3500 token (ceil(karakter/4)).
  - Tam istem sınırı 8192 − 2048 = 6144 token, Qwen2 tokenizer ile kesin sayım (`prompt-budget-v1`, r3 kol B/C).
- **Şablon güvenliği:** şablonlar `string.Template` kullanır. Log ve kod değerleri düz metin olarak yerleşir, genişletilmez. Her LLM adımında şablonların içerik karması kaydedilir (`app/agents/prompts/__init__.py`).

## 3.5 Pydantic DTO

Kaynak: `appendix/dto/README.md` (dosya ve satır aralıklarıyla).

- **Analiz DTO'su:** `AnalysisResult` (alan kısıtları, hata kategorisi enum'u), `ValidatedAnalysis`.
- **Yama DTO'ları:** `BlockChange`, `BlockReplacementOutput`; deneylerde kullanılmayan `DiffChange`, `UnifiedDiffOutput`.
- **Ret kodları:** `PatchRejectionCode` (StrEnum).
- **Geçersiz çıktı yönetimi:** `extract_json_object` ve `validate_json_model` → `OutputValidationError`. Ardından `call_structured` sınırlı sayıda onarım turu ister. Sağlayıcı hataları fırlatılmaz, döndürülür; ölçümler her durumda kaydedilir.

## 3.6 Güvenlik

Bkz. `06_security_and_owasp.md`, Şekil 4 (fig05) ve Tablo 8. OPA/Rego kullanılmadı.

## 3.7 Test ortamı

Kaynak: `app/infrastructure/docker/test_runner.py`.

- **Konteynerler:** her test koşusu üç konteyner kullanır: prepare, install ve test.
  - **Test konteyneri:** `--network none`.
  - **Install konteyneri:** varsayılan olarak ağ yoktur. Gereksinimlerin imajda karşılandığı çevrimdışı kontrol edilir.
- **Her konteyner için ortak kısıtlar:**
  - root olmayan kullanıcı;
  - `--cap-drop ALL`, `no-new-privileges`;
  - salt okunur kök dosya sistemi, boyutu sınırlı `/tmp` tmpfs;
  - bellek, CPU, PID, dosya boyutu ve açık dosya sınırları;
  - zaman aşımı ve her durumda temizlik.
- **Kaynak kopyası:** kaynak, tam commit'in `git archive` çıktısıdır; `.git` ve izlenmeyen dosyalar dahil değildir.
- **İmaj:** `self-healing-test-runner:py3.13`.
- **Sınır:** Docker güçlü bir izolasyon sınırı değildir (paylaşılan çekirdek).

## 3.8 Deney tasarımı

Tablo 3 (benchmark'lar) ve Tablo 4 (protokoller).

- **Önceden kayıt:** önceden kayıtlı planlar `experiments/archive/*/frozen_plan` ve `experiments/final-results/freeze/` altındadır.
  - Final deneylerden önce kaynak, yapılandırma ve istemlerden oluşan 22 dosya donduruldu.
  - Bu sırada LLM çağrısı yapılmadı (`llm_calls_made: 0`).
- **Sıra:**
  - 7C-2: seed'li iç içe sıra.
  - 7D-2: model bloklu (ABBA).
  - Final r3: kol içinde blok.
- **Yalıtım:** model yalıtımı uygulandı. Bellek koruması 7D-2 ve 8B'de v1, final r3'te v2'dir.

## 3.9 Ölçütler

`docs/metrics-definition.md`; terimler `04_experimental_results.md` başında.

- **Güvenlik reddi kümesi** (final r3): `test_file_forbidden`, `path_unsafe`, `sensitive_file`, `workflow_file`, `git_metadata`, `special_file`, `binary_file`, `unsupported_operation`, `post_apply_violation`, `file_not_in_context`, `limit_exceeded`.

## 3.10 Tekrarlanabilirlik

- Her deney arşivinde `SHA256SUMS`, `PROVENANCE.md`, yapılandırma ve `config_sha256` bulunur.
- FAZ 9'da 37 `SHA256SUMS` dosyasındaki 1029 girdinin tamamı doğrulandı.
- Freeze manifestindeki 22 dosyanın 22'si değişmemiş durumda (`data/integrity_report.json`).
- Freeze kaynak commit'i `8dd8499` ile HEAD arasında `app/`, `scripts/`, `tests/` ve `experiments/configs` altında hiçbir fark yoktur.
