# Errata E3: FAZ 8C-2C kök neden analizi, C/7B boltons U+200B iddiası

Pilot arşivi (`experiments/archive/shpa-v2-pilot-1/`), FAZ 8C-2C denetimi
(`experiments/audits/shpa-v2-pilot-1-rca/`) ve errata E1/E2 (`experiments/errata/shpa-v2-pilot-1/`)
değiştirilmedi. Bu not FAZ 8C-2D-1'de fark edilen bir hatalı ifadeyi düzeltir.

## Düzeltilen ifade

- **`docs/faz8c2c-pilot-root-cause-analysis.md` §1 (madde 1) ve §4.1:** "C/7B boltons'un 3
  reddinin tek nedeni budur [U+200B]; karakter çıkarılınca yama uygulanır ve derlenir."
- **Aynı yorum:** FAZ 8C-2C sohbet raporunda da yer aldı.

## Neden yanlış

- FAZ 8C-2C'deki yeniden derleme denetimi `rca_attempts.json` içindeki `proposed_changes`
  alanını kullandı. Bu alan blokları **600 karakterde kesiyor**; ilk 600 karakterde yalnızca
  U+200B farkı vardı.
- Tam bloklar (`patch_diagnostics.jsonl`, `parsed_output`; 2407 karakter) ikinci bir fark daha
  içerir: model, docstring içindeki bir boş satırı kopyalamamıştır.
- FAZ 8C-2C'nin `apply_counterfactual.json` dosyası bu farkı doğru gösteriyordu (5 fark, biri
  `\n` eklenmesi); metinde atlanmıştır.

## Doğru durum (FAZ 8C-2D-1, `tests/unit/test_marker_escape.py`)

- **U+200B, zorunlu ama tek olmayan neden:**
  - `reversible-v2` üç önerideki bütün ayırıcıları kaldırır.
  - Kalan tek fark eksik boş satırdır; `exact-v1` ve `safe-v2` öneriyi tasarım gereği yine
    reddeder (`block_not_found`).
- **Boş satır doğru kopyalanmış olsaydı:**
  - `reversible-v2` ile öneri `safe-v2` altında uygulanır ve dosya derlenir.
  - `zwsp-v1` ile, birebir doğru bir kopya bile reddedilirdi.
- **Uygulanabilirlik onarım değildir:** önerinin hatayı düzeltip düzeltmeyeceği test edilmedi
  (FAZ 8C-2C §4.1'deki "düzeltmesi pek olası değil" değerlendirmesi geçerlidir).

## Etkisi

- FAZ 8C-2C'nin sayısal dağılımları, sınıfları ve P0-1 önceliği değişmez: U+200B sistem kaynaklı
  bir eşleşme engelidir ve giderilmesi gerekir.
- Değişen tek şey: C/7B boltons'un üç reddi yalnızca U+200B'ye atfedilemez; ikinci neden model
  kaynaklı bir kopyalama hatasıdır.
