# Doğrulama politikası `fail-closed-v1` (FAZ 8C-1A)

Bu belge, bir onarımın `VERIFIED` sayılması ve yayımlanması için gereken koşulları ve altyapı
hatalarında sistemin nasıl davrandığını tanımlar.

- **Gerekçe:** FAZ 8C-0 kök neden analizindeki altyapı bulgusu
  (`docs/faz8c0-root-cause-analysis.md` §6).
- **Kod:** `app/services/verification.py`.
- **Önceki politika:** FAZ 8C-1A'dan önceki bütün çalıştırmalar örtük olarak `verify-v1`
  politikasıyla yapılmıştır. Arşivlenmiş sonuçlar değiştirilmez ve yeniden değerlendirilmez.
- **Sürüm kaydı:**
  - Yeni çalıştırmalarda `system_version.verification = "fail-closed-v1"` kaydedilir.
  - Her onarım sonucuna (`repair_outcomes.verification_policy`) politika adı yazılır.

## 1. Açık (yeniden üretildi)

- **Senaryo:** baseline Docker testi altyapı hatası verir, model patch üretir, patched testler
  geçer.
- **`verify-v1` altındaki sonuç:**
  - Run `PASSED_UNVERIFIED_BASELINE` sonucuyla `VERIFIED` oldu.
  - PR aşaması çalıştı ve run `PR_CREATED` durumuna geçti: taslak PR ve dal oluşturuldu
    (sahte GitHub ile).
- **Regresyon testi:** `tests/integration/test_verification_safety.py::
  test_reproduction_baseline_infra_error_never_reaches_verified_or_pr`.
  Düzeltmeden önce `PR_CREATED is FAILED` hatasıyla başarısız oldu; düzeltmeden sonra geçiyor.

## 2. Değişmezler

| No | Değişmez | Uygulandığı yer |
|---|---|---|
| D1 | Test altyapısı sağlıksızsa LLM çağrısı yapılmaz | `AnalysisStage` ön kontrolü (`check_runner_health`), executor altyapı koruması |
| D2 | Baseline değerlendirilemiyorsa onarım döngüsü başlamaz; patch üretilmez | `RepairController._baseline` → `assess_baseline` |
| D3 | Baseline altyapı hatası veya zaman aşımı test başarısızlığı sayılmaz; sonuç `INFRA_ERROR`'dır | `_fail_infra`, kod `baseline_<neden>` |
| D4 | Patched test sonucu yalnızca test edilen commit'e aitse kanıttır | `_test`: çalışma ağacı `HEAD` = patch commit'i; sonucun `source_ref` değeri = patch commit'i |
| D5 | `VERIFIED` yalnızca bütün zorunlu kanıt koşulları sağlanınca mümkündür | `_verified` → `check_evidence` |
| D6 | Baseline'ı doğrulanmamış geçen patch `VERIFIED` olmaz ve yayımlanmaz | `_verified`: `FAILED (verification_unavailable)` |
| D7 | PR aşaması push yapmadan önce kanıtı yeniden denetler; yalnızca `VERIFIED` sonucu kabul eder | `PullRequestStage._verified_commit` |
| D8 | Yeniden başlatmada kanıtı olmayan `VERIFIED` run geri yüklenmez; `FAILED` olur | `RunService.recover_interrupted_runs` |
| D9 | Belirsiz, bozuk veya kimliği eşleşmeyen her sonuç güvenli şekilde başarısız olur | Bütün yukarıdakiler |

### Baseline kararı (`assess_baseline`)

| Baseline durumu | Karar | Sonuç |
|---|---|---|
| `FAILED` ve en az bir başarısız test raporlanmış | Yeniden üretildi | Döngü başlar |
| `COLLECTION_ERROR`, `INSTALL_FAILED` (projenin kendi bağımlılık tanımı) | Yeniden üretildi | Döngü başlar |
| `PASSED`, `NO_TESTS` | Yeniden üretilmedi | `UNSUPPORTED (failure_not_reproduced)`; değişmedi |
| `INFRA_ERROR` | Değerlendirilemez | `FAILED (baseline_infra_error: <kod>)` |
| `TIMEOUT` | Değerlendirilemez | `FAILED (baseline_timeout)` |
| `FAILED` ama başarısız test yok (rapor eksik veya bozuk) | Değerlendirilemez | `FAILED (baseline_result_incomplete)` |
| Sonuç başka bir commit'e ait | Değerlendirilemez | `FAILED (baseline_identity_mismatch)` |
| Sonuç yok veya bilinmeyen bir durum | Değerlendirilemez | `baseline_missing` veya `baseline_status_unknown` |

Değerlendirilemez durumların hepsinde sonuç `INFRA_ERROR`'dır ve `infra_error_code` alanı yukarıdaki
koddur. Deneme hakkı harcanmaz; patch üretilmez.

### Kanıt denetimi (`check_evidence`)

Aşağıdaki koşulların hepsi sağlanmalıdır:

1. **Baseline kaydı:**
   - Tam olarak bir baseline test kaydı vardır.
   - Kayıt run commit'indedir.
   - Durumu yeniden üretme durumlarından biridir.
   - Altyapı hatası yoktur.
   - `FAILED` ise en az bir başarısız test raporlanmıştır.
2. **Patched test kaydı:** doğrulanan commit için bir patched test kaydı vardır ve şunları
   sağlar:
   - Durum `PASSED`, karar `VERIFIED`, çıkış kodu 0.
   - En az bir test var; başarısız test veya hata yok.
   - Zaman aşımı yok, altyapı hatası yok.
   - Baseline'a bağlı (`baseline_record_id`); baseline mevcut ve yeniden üretilmiş.
   - Yeni başarısızlık, kaldırılan test veya yeni atlanan test yok.
   - Bütün hedefler düzelmiş. İstisna: baseline'da `error` olan ve patch sonrası artık var
     olmayan toplama hedefleri; bu, `compare` ile aynı kuraldır.
3. **Patch kaydı:** bu test kaydının patch kaydı şunları sağlar:
   - `APPLIED` ve `applied` = doğru.
   - Sonuç commit'i = doğrulanan commit.
   - Temel commit = baseline commit'i.
   - Patch karması = sonuçtaki `final_patch_sha256`.

Kanıt (kayıt kimlikleri, commit'ler, patch karması) `repair_outcomes.verification_evidence`
alanına yazılır.

## 3. Durum makinesi

`state_machine.py` geçiş tablosu değişmedi. `TESTING → VERIFIED` kenarı, kodda tek bir yerden
kullanılır (`RepairController._verified`) ve artık kanıt denetimine bağlıdır.

Altyapı hataları ayrı durumlarla değil, mevcut `FAILED` durumu ve ayırt edilebilir neden kodlarıyla
gösterilir.

| Neden öneki | Anlamı | Repair outcome |
|---|---|---|
| `infra_preflight_failed:` | LLM'den önce altyapı ön kontrolü başarısız | yok (döngüye girilmedi; taksonomide `infra_error`) |
| `baseline_infra_error:`, `baseline_timeout`, `baseline_result_incomplete`, `baseline_identity_mismatch` | Baseline değerlendirilemedi | `INFRA_ERROR` |
| `test_infra_error:` (`test_result_identity_mismatch` dahil) | Patched test altyapısı | `INFRA_ERROR` |
| `workspace_identity_mismatch` | Test edilecek ağaç patch commit'i değil | `INFRA_ERROR` |
| `verification_evidence_invalid:<kod>` | Testler geçti ama kanıt tutarsız | `INFRA_ERROR` |
| `verification_unavailable` | Baseline çalıştırılmadan (`run_baseline=False`) geçen patch | `PASSED_UNVERIFIED_BASELINE` |
| `verification_evidence_missing:` | Yeniden başlatmada kanıtı olmayan `VERIFIED` run | (mevcut sonuç değişmez) |
| `pr_failed: verification_evidence_invalid` | PR öncesi kanıt denetimi reddetti | (mevcut sonuç değişmez) |

**Sıralama:**
1. Kanıt denetlenir.
2. Durum `VERIFIED` yapılır. Eşzamanlı bir iptal burada kazanır; böylece iptal edilmiş bir
   run'a `VERIFIED` sonucu yazılmaz.
3. Sonuç ve kanıt yazılır.

2 ile 3 arasında süreç çökerse geriye sonucu olmayan bir `VERIFIED` run kalır. Yeniden
başlatmada D8 bu run'ı `FAILED` yapar; PR aşaması (D7) da onu reddeder.

## 4. Deney yürütücüsü

- **Altyapı koruması:** her denemeden önce `check_runner_health` çalışır. Sağlıksızsa olay
  `experiment_runs.environment.infra_guard_stops` alanına kaydedilir; `stop_reason="infra_guard"`
  olur ve deneme `PENDING` kalır.
- **Devam ettirme:** `--resume` aynı yapılandırmayla devam eder ve her deneme tam bir kez
  yürütülür. Bu, bellek korumasıyla aynı davranıştır.
- **Değişmeyen davranış:** deneme içindeki altyapı hatası önceden kayıtlı kurala göre
  `infra_error` deneme sonucudur ve yeniden çalıştırılmaz. FAZ 8C-0'daki I4 önerisi
  (kesilen denemeyi yeniden çalıştırma) önceden kayıt gerektirdiği için uygulanmadı.

## 5. Geriye dönük uyumluluk

- **Migration 0010:** `repair_outcomes` tablosuna boş bırakılabilir iki sütun ekler. Eski
  satırlar `NULL` kalır (örtük `verify-v1`). Veri kopyalanmaz veya değiştirilmez; geri alma
  (downgrade) desteklenir.
- **Arşivler:** arşiv veritabanları değişmez. `scripts/reanalyze_archive.py` arşivin bir
  kopyasını yükseltir.
- **Benchmark başarı ölçütleri değişmedi:** E2E yalnızca `VERIFIED` sonucunu sayar; Strict
  paydası aynıdır.
- **Yeni sürümde değişen sonuç dağılımı:**
  - Baseline'ı değerlendirilemeyen denemeler artık LLM'e gitmeden `infra_error` olur.
  - Raporu olmayan `FAILED` baseline'lar `baseline_result_incomplete` olur.
- **Arşivlerin salt okunur taraması** (veritabanı içeren 7 arşiv: feedback-ablation-v2-1,
  strategy-pilot-v1-1, strategy-ablation-v1-1, smoke-llm-1, model-pilot-7b-v1-1,
  model-comparison-v1-1, validation-v1-1):
  - Hiçbir arşivde `PASSED_UNVERIFIED_BASELINE` sonucu yok.
  - Başarısız test raporlamayan `FAILED` baseline yok.
  - Baseline'ı değerlendirilemeyen tek deneme FAZ 8B pozisyon 71'dir (`INFRA_ERROR`). O deneme
    zaten `infra_error` ile bitmişti; yeni politikada patch LLM çağrısı yapılmadan biterdi.
  - Bu nedenle yeni politika, arşivlenmiş başarı sayılarından hiçbirini değiştirmezdi. Arşivler
    yeniden hesaplanmadı.
- **Deney yapılandırma karmaları değişmedi:** `system_version`, yapılandırma kimliğinin
  parçası değildir.
- **Değişen eski testler:**
  - `test_baseline_infra_error_gives_unverified_pass` açığı kodlayan beklentiyi içeriyordu;
    `test_baseline_infra_error_fails_closed` olarak güncellendi.
  - PR aşamasında commit uyuşmazlığı testi artık daha genel `verification_evidence_invalid`
    koduyla reddediliyor.
