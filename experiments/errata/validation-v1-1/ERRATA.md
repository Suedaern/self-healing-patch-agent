# Errata: `validation-v1-1` (FAZ 8B)

Arşiv (`experiments/archive/validation-v1-1/`) bayt düzeyinde dondurulmuştur ve
değiştirilmedi. Bu not, arşivden sonra öğrenilen bir bilgiyi kaydeder.

## E1. Docker Desktop'ın kapanma nedeni (pozisyon 71)

- **Arşivdeki ifade:** `PROVENANCE.md`, "Altyapı hatası (pozisyon 71)": "Kapanmanın nedeni
  kayıtlı değildir; bellek yetersizliğinden kaynaklı bir çökme izi yoktur."
- **Ek bilgi (kullanıcı beyanı, 2026-11-18):** Docker Desktop'ı 16:09 UTC'de (19:09 yerel
  saat) kullanıcı kendisi kapattı. Bu, Docker günlüğündeki kontrollü kapanma kaydıyla
  ("stopped as requested", `ExitHealthyState`, çıkış 0) tutarlıdır.
- **Etkisi:** yok. Pozisyon 71'in sonucu (`infra_error`), E2E'de başarısızlık sayılması,
  Strict paydasından çıkarılması ve yeniden çalıştırılmaması değişmez. Hata, SHPA
  bileşenlerinden değil deney ortamına yapılan dış müdahaleden kaynaklanmıştır.
