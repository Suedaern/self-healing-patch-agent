# FAZ 8C-1C: tam istem bütçesi, analiz ve patch güvenilirliği

Bu belge FAZ 8C-1C'de eklenen bileşenleri ve deterministik geliştirme değerlendirmesini kaydeder.

**Bu aşamada yapılmayanlar:**
- Gerçek LLM çağrısı, onarım denemesi veya başarı deneyi yapılmadı.
- `num_ctx` 8192'nin üzerine çıkarılmadı.
- Patch formatı (`block_replacement`), patch prompt'u (`patch-v2`), `analysis-v1`, sınıflandırıcı
  ve retry politikası değişmedi.
- `fail-closed-v1` doğrulama politikası değişmedi.

## 1. Mimari ve sürümler

| Bileşen | Sürüm adı | Varsayılan | Seçim |
|---|---|---|---|
| Tam istem bütçesi | `prompt-budget-v1` | kapalı | deney: `prompt_budget: {num_ctx, reserve_output}`; uygulama: `PROMPT_BUDGET_NUM_CTX` |
| Bağlam bütçesi | `context_max_tokens` | 6000 | deney: `context_max_tokens: 3500` |
| Analiz prompt'u | `analysis-v2` | `analysis-v1` | deney: `analysis_prompt_version`; uygulama: `PROMPT_VERSION` |
| Analiz doğrulaması | `analysis-validation-v2` | v1 | `analysis-v2` ile birlikte gelir (ayrı anahtar yok) |
| Patch uygulama politikası | `safe-v2` | `exact-v1` | deney: `patch_apply_policy`; uygulama: `PATCH_APPLY_POLICY` |

- **Yapılandırma karması:** yeni alanlar varsayılan değerlerindeyken yapılandırma kimliğine
  girmez. FAZ 8B yapılandırmasının karması (`a5ecd495…`) değişmedi; bu testle sabitlendi.
- **`system_version` kaydı:** her yeni deneyde `analysis_prompt`, `analysis_validation`,
  `patch_apply` ve `prompt_budget` kaydedilir; bağlam bütçesi değiştirildiyse o da kaydedilir.
- **Yeni modüller:**
  - `app/services/prompt_budget.py`
  - `app/services/patching/safe_apply.py`
  - `app/agents/prompts/analysis-v2/`
- **Değişen modüller:** `token_counter`, `structured`, `analysis_agent`, `patch_agent`,
  `output_models`, `analysis_service`, `patch_service`, `patching/builder`, `patching/models`,
  `benchmark/config`, `benchmark/executor`, `experiments/runner`, `core/config`, `main`.

## 2. Tam istem bütçesi (`prompt-budget-v1`)

**Kural:** her istek için gerçek istem tokenı ≤ `num_ctx − reserve_output` = 8192 − 2048 = 6144.

1. **Sayım:**
   - Qwen2 tokenizer'ı ile, Ollama'nın Qwen2.5 sohbet şablonu (`<|im_start|>…<|im_end|>`, özel
     tokenlar, asistan üretim öneki) dahil, istemin tamamı sayılır: sistem mesajı ve JSON şeması,
     görev metni, log kesiti, kod bağlamı, patch aşamasında analiz çıktısı ve önceki deneme
     bildirimi.
   - Çok turlu JSON onarım konuşmaları da aynı şablonla sayılır.
2. **Analiz isteminin azaltılması:**
   - Sığmazsa bağlam parçaları sondan (v3'te en düşük öncelikli) tek tek çıkarılır ve istem
     yeniden oluşturulur.
   - CI logundaki hata konumunu (bulgu `dosya:satır` ve yığın çerçeveleri) içeren parçalar
     **kritiktir** ve çıkarılmaz.
   - Yalnızca kritik parçalarla da sığmazsa model çağrılmaz. Çalıştırma `FAILED` olur, neden
     `prompt_budget_exceeded: …` olarak kaydedilir.
3. **Patch isteminin azaltılması:**
   - Kritik satırlar her zaman kesite eklenir.
   - Her görünüm boyutunda (`max_context_chars` × 1,0 / 0,8 / … / 0,12; küçük boyut tam
     dosyayı kesite çevirir) kritik olmayan odak aralıkları düşük öncelikliden başlayarak tek
     tek çıkarılır.
   - Kritik satır görünmez hâle gelirse veya düzenlenebilir dosya kalmazsa model çağrılmaz.
4. **Son güvenlik ağı (`call_structured`):**
   - Her istek gönderilmeden hemen önce yeniden sayılır.
   - JSON onarım turunda yalnızca geri gönderilen önceki cevap kısaltılabilir; asıl istem
     kısaltılmaz.
   - Yine sığmayan istek gönderilmez.
5. **Kayıt:**
   - Analiz ve patch istem artefaktlarına bütçe tanımı (`prompt_budget`), azaltma raporu
     (`prompt_fit`: başlangıç ve son token, adımlar, çıkarılanlar, kritik konumlar,
     başarı/neden) ve gönderilen her isteğin tokenı (`prompt_tokens`) yazılır.
   - Analiz çıktısı patch istemine eklendiğinde bütçe o istem için yeniden hesaplanır.
6. **Tokenizer:**
   - Deneylerde her modelin kurulu Ollama manifestinden GGUF dosyası bulunur.
   - Manifest, yapılandırmadaki model özetini (digest) içermelidir.
   - Bulunamazsa deney hiçbir şey yazmadan başlamayı reddeder
     (`PromptBudgetUnavailableError`).
   - Hiçbir şey indirilmez.

**3500 bağlam bütçesi tek başına yeterli değil:**
- Testle gösterildi (`test_3500_token_context_budget_alone_does_not_make_the_prompt_safe`).
- Gerçek veride de görüldü:
  - subschema analiz istemi 6193 token;
  - arşivdeki gerçek 8B analizleriyle oluşturulan patch istemlerinden biri 6357 token.

## 3. Analiz güvenilirliği (`analysis-v2` + `analysis-validation-v2`)

**Prompt (`analysis-v2`, `analysis-v1` değişmedi):**
- **Başarısız testler belirtimdir:** hata, testin çalıştırdığı üretim kodunda aranır.
- **Test dosyaları:** değiştirilemiyorsa `affected_files` yalnızca üretim dosyalarını içerir.
- **Gerekçeli ret:** kaynak değiştirilerek çözülemiyorsa somut gerekçeyle ret verilir.
- **Kanıta dayanma:** iddialar `dosya:SATIR` biçiminde, gösterilen satırlara atıfla yazılır.
- **`confidence`:** 0–1 arasında bir sayıdır; yüzde geçersizdir.

**Doğrulama (`analysis-validation-v2`):** reddedilen çıktı, açık gerekçeyle JSON onarım turuna
gider.

| Kural | Sonuç |
|---|---|
| `confidence` aralık dışı (ör. 95) | Ret: "confidence must be a number between 0 and 1 (got 95); percentages are not accepted, e.g. write 0.95 instead of 95". Değer asla dönüştürülmez |
| Diğer şema hataları | Alan adı, kısıt ve alınan değerle açık mesaj (ör. "missing required field 'proposed_fix'") |
| `affected_files` yalnızca test dosyası | Ret |
| Düzeltme testi değiştiriyor veya suçluyor ("update the test", "the test is wrong", "relax the expected value"…) | Ret |
| Test ve üretim dosyaları karışık | Test dosyası atılır; uyarı `dropped_test_file`, insan incelemesi |
| `is_supported=false` ama `limitations` boş | Ret |
| Gösterilmemiş satıra veya dosyaya atıf | Uyarı `ungrounded_line_reference` / `ungrounded_file_reference`, insan incelemesi |
| Etkilenen dosya bağlamda gösterilmemiş | Uyarı `ungrounded_file_not_shown` |

Test değiştirmeye izin verilen yapılandırmada (`allow_test_modification`) test kuralları
uygulanmaz.

## 4. Patch üretimi ve uygulama (`safe-v2`)

`exact-v1` değişmedi; `safe-v2` yalnızca deterministik adımlar ve ek retler ekler:

1. **Kesin eşleşme önce aranır.** Birden fazla eşleşme varsa `block_ambiguous` ile reddedilir.
2. **Kesin eşleşme yoksa** yalnızca bütün satır normalizasyonları denenir. İkisi de **tekil**
   eşleşmede kabul edilir; birden fazla eşleşme yine `block_ambiguous`:
   - satır sonu boşlukları;
   - tutarlı girinti kayması: aynı satırlar, aynı göreli girinti, yalnızca boşluk karakteri.
     Yeni blok aynı miktarda kaydırılır.

   Benzerlik puanı, kısmi satır veya sekme toleransı yoktur.
3. **Konum denetimi:** eşleşen satırlar modele gösterilen satırların içinde olmalıdır; değilse
   `block_outside_shown_context`.
4. **Boşluk dışında değişiklik yoksa** `no_op_change`.
5. **Sözdizimi denetimi:** önceden ayrıştırılabilen bir Python dosyası patch sonrası
   ayrıştırılamıyorsa `syntax_error_after_patch`; test çalıştırması harcanmaz. Unified diff
   biçimine de uygulanır.
6. **Kayıt:** her uygulanan değişiklik için dosya, satır aralığı ve eşleşme türü önerinin
   `applied_changes` alanına yazılır. Tam diff `canonical_diff` alanında kalır.

**Bu aşamada ele alınmayanlar:**
- `duplicate_patch` tespiti değişmedi; hâlâ birebir aynı diff karmasına bakar.
- Hatalı dosya hedefleme mevcut kurallarla reddedilir: gösterilmeyen dosya
  `file_not_in_context`, test dosyası `test_file_forbidden`. Benzer adlı dosyaya yönlendirme
  tahmini yapılmaz.

## 5. Güvenlik değişmezleri

`fail-closed-v1` modülleri (`verification.py`, `repair_controller.py`, PR aşaması,
`run_service`) ile yol, workflow, secret, symlink ve binary kurallarında (`file_policy.py`,
`patching/validator.py`) değişiklik yok. Docker çalıştırıcısı da değişmedi.

Sahte LLM ile uçtan uca testler (`tests/integration/test_reliability_pipeline.py`) şunları
doğrular:
- **Bütçeyi aşan istem:** hiçbir model çağrısı ve test çalıştırması yapılmadan `FAILED`; PR yok.
- **v2-C bileşenleri birlikte:** onarım `VERIFIED`/`PR_CREATED` olur ve `fail-closed-v1`
  kanıtı yazılır.
- **Sözdizimi bozan patch:** test çalıştırılmadan reddedilir; PR yok.
- **Test dosyası patch'i:** `safe-v2` altında da reddedilir.
- **Testi suçlayan analiz:** patch aşamasına geçemez.
- **`exact-v1` varsayılanı:** davranış aynıdır.

Önceki güvenlik testleri (`test_verification_safety.py` ve diğerleri) aynen geçiyor.

## 6. Deterministik geliştirme değerlendirmesi

Kayıt: `experiments/dev-eval/faz8c1c-reliability-1/`. LLM çağrısı yok.

**Uyarı:** FAZ 8B vakaları daha önce incelendi; bu bir geliştirme ölçümüdür.

### 6.1 Tam istem bütçesi (gerçek tokenizer, sınır 6144)

| İstem | Vaka/istem | Azaltmasız sığan | Azaltma gereken | Reddedilen | En uzun (başlangıç → son) | Kritik satır korunma |
|---|---|---|---|---|---|---|
| SHPA-v1 yapılandırması (v2/6000, analysis-v1), karşılaştırma | 11 | 7 | 4 | 0 | 9533 → 6096 | 20/20 |
| v2-B analiz (v3/3500, analysis-v1) | 11 | 10 | 1 | 0 | 6193 → 6068 | 18/18 |
| v2-C analiz (v3/3500, analysis-v2) | 11 | 10 | 1 | 0 | 6429 → 5850 | 18/18 |
| v2-B/C patch (FAZ 8B'nin gerçek analizleriyle) | 50 | 47 | 3 | 0 | 6357 → 6143 | 3/3 istem |
| Geliştirme benchmark'ı, analiz (v2-B / v2-C) | 49 / 49 | 49 / 49 | 0 | 0 | 2354 (v2-C) | 79/79 |
| Geliştirme benchmark'ı, patch (nötr analiz metniyle) | 49 | 49 | 0 | 0 | 1615 | 34/34 istem |

- **Sığma oranı:** bütçe uygulandıktan sonra bütün istemler sınır içinde (%100). Azaltma
  gereken istemlerin hiçbirinde kritik hata satırı kaybolmadı.
- **Patch istemleri** 8B analizlerinin metnini içerir. Patch modeline gerçekten hangi analizin
  gideceği gerçek deneyde değişecektir; bu sayılar bir alt sınır tahmini değil, yalnızca
  örnektir.

### 6.2 Analiz doğrulaması (arşivdeki 62 ilk ham analiz çıktısı)

Bu çıktılar `analysis-v1` prompt'uyla üretildi; v2 doğrulayıcısı sonradan uygulandı.

| | v1 | v2 |
|---|---|---|
| Kabul | 44 | 18 |
| Ret: `confidence` aralık dışı (3B, ör. 95) | 18 (genel "schema violation" mesajıyla) | 18 (açık mesajla) |
| Ret: yalnızca test dosyası hedefleniyor | – | 23 |
| Ret: testi suçlayan düzeltme | – | 3 |

**FAZ 8C-0'daki elle verilmiş kodlara göre v2 kararı:**

| Elle kod | Sayı | v2 kabul | v2 ret |
|---|---|---|---|
| T (testi suçluyor) | 18 | 1 | 17 (15 yalnızca test dosyası, 2 testi suçlama) |
| V (geçerli) | 7 | 4 | 3 (yalnızca test dosyası) |
| P (kısmen geçerli) | 20 | 13 | 7 (5 test dosyası, 1 suçlama, 1 `confidence`) |
| D / W / kodsuz | 17 | 0 | 17 (hepsi `confidence` aralık dışı; v1 de reddetmişti) |

- **Tespit:** testi suçlayan analizlerin 18'inin 17'si tespit edildi.
- **3 "geçerli" analizin reddi:** omd vakasında v2 bağlamı üretim dosyasını hiç göstermedi;
  model doğru nedeni yazıp yalnızca izin verilen test dosyalarını adlandırdı. v2 kuralı bunu
  patch aşamasına geçirmez (zaten test dosyası düzenlenemezdi). v3 bağlamıyla bu durumun
  değişmesi beklenir, ancak gerçek model olmadan ölçülemez.
- **Atıf uyarıları:** arşivdeki çıktılarda `dosya:satır` biçiminde atıf olmadığı için
  `ungrounded_*` uyarısı üretilmedi. `analysis-v2` bu biçimi ister.

### 6.3 Patch tekrar oynatma (arşivdeki 138 deneme)

- **Kapsam:** 130 öneri tekrar oynatılabildi. 8'inde ayrıştırılmış çıktı yoktu (şema ihlali,
  kesilme veya model reddi).
- **`exact-v1` tekrarı arşivi birebir üretiyor:** 130/130.

| Sonuç | exact-v1 | safe-v2 |
|---|---|---|
| Uygulandı | 35 | 32 |
| `block_not_found` | 49 | 47 |
| `test_file_forbidden` | 45 | 45 |
| `syntax_error_after_patch` | – | 5 |
| `no_op_change` | 1 | 1 |
| `block_outside_shown_context` / `block_ambiguous` | 0 | 0 |

**Geçişler:**
- **2 öneri `block_not_found` → uygulandı:** tekil girinti eşleşmesi (pozisyon 17/2, 35/1).
  Bu patch'lerin testleri geçip geçmeyeceği bilinmiyor; test çalıştırılmadı.
- **5 öneri uygulandı → `syntax_error_after_patch`:**
  - 3'ü FAZ 8B'de test toplama hatası (`SyntaxError`, 2× `IndentationError`) veren patch'ler;
    `safe-v2` bunları Docker test çalıştırmasından önce reddederdi.
  - 2'si aynı patch'lerin arşivde `duplicate_patch` olarak reddedilen tekrarlarıdır.
- **Değişmeyenler:** `ImportError` ve `RecursionError` toplama hataları sözdizimi hatası
  değildir; `safe-v2` bunları yakalamaz.
- **Test dosyası:** 45 test dosyası girişiminin hepsi iki politikada da reddedildi.

## 7. Geriye dönük uyumluluk

- **Varsayılanlar eski davranışı korur:** bütçe kapalı, `analysis-v1` +
  `analysis-validation-v1`, `exact-v1`, bağlam bütçesi 6000. FAZ 8C-1C öncesi 1595 testin
  hepsi geçiyor.
- **`exact-v1` önerileri bayt düzeyinde aynı serileştirilir:** yeni alanlar yalnızca `safe-v2`
  ile yazılır.
- **SHPA-v1 yeniden çalıştırılamaz:** `fail-closed-v1` kodda koşulsuzdur. SHPA-v1, arşivlenmiş
  `validation-v1-1` sonuçlarıdır (bkz. `docs/ablation-plan-shpa-v2.md`).

## 8. Sınırlar

- Değerlendirme gerçek model davranışını ölçmez. `analysis-v2`'nin model çıktılarını gerçekten
  değiştirip değiştirmediği ve `safe-v2`'nin uyguladığı 2 patch'in işe yarayıp yaramadığı ancak
  onaylı bir gerçek deneyde ölçülebilir.
- Patch istemi ölçümleri FAZ 8B analiz metinlerine dayanır.
- Testi suçlama tespiti İngilizce kalıplara dayanır. Kalıp dışı ifadeler kaçabilir; bilinen
  yanlış pozitif örnekleri testlerle sınandı.
