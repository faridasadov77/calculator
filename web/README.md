# Web Sürümü (GitHub Pages)

Bu klasör, faridasadov77'in hesap makinesinin tarayıcıda çalışan statik web sürümünü içerir.
Sunucu/backend yoktur; tüm hesaplamalar ziyaretçinin tarayıcısında yapılır.

## Dosyalar

- `index.html` — tek sayfalık arayüz (satır içi CSS, harici bağımlılık yok)
- `js/engine.js` — Python motorunun (`faridasadov_calculator`) JavaScript portu:
  tokenizer, örtük çarpma, sözdizimi doğrulama, shunting-yard/RPN değerlendirme,
  fonksiyonlar (trigonometri, istatistik, kombinatorik, bit işlemleri) ve oturum
  (atama, `ans`, `_n`, `who`, `del`)
- `js/app.js` — arayüz mantığı (tuş takımı, geçmiş, değişkenler, localStorage)
- `tests/engine.test.mjs` — Node test koşucusuyla çalışan motor testleri

## Yerelde çalıştırma

Statik bir sunucu yeterlidir (ES modülleri `file://` ile çalışmaz):

```bash
python3 -m http.server --directory web 8000
# ya da: npx serve web
```

Sonra tarayıcıda <http://localhost:8000> adresini açın.

## Testler

```bash
node --test web/tests/engine.test.mjs
```

Test beklentileri Python motorunun varsayılan ikili64 (float) davranışıyla
karşılaştırılarak doğrulanmıştır (164 ifadeden oluşan bir paralellik denetiminde
bilinçli farklar dışında bire bir uyum gözlenmiştir, bkz. aşağıda).

## GitHub Pages ile yayınlama (ücretsiz, sunucusuz)

1. Bu dalı `main` dalına birleştirin (veya değişiklikleri doğrudan `main`'e alın).
2. Depo **Settings → Pages** bölümünde *Source* olarak **GitHub Actions** seçin.
3. `.github/workflows/pages.yml`, `web/**` altında değişiklik olduğunda motor
   testlerini çalıştırıp siteyi yayınlar; adresi Actions çıktısında görünür.

## Bilinen farklar (Python sürümüne göre)

- **Sayı modeli:** Web sürümü ikili64 float + çok büyük tam sayılarda BigInt
  kullanır. Python'un 50 basamaklı Decimal yedeklemesi yoktur; çok büyük/küçük
  sonuçlar taşma hatası verir (örn. `1e308*10`). Buna karşılık `171!` gibi
  sonuçlar BigInt ile tam (yuvarlanmamış) basamaklarla gösterilir.
- **Trig görüntüleme modu:** Python CLI'daki gibi kesin kökler yakalanır:
  `sin(pi)` → `0`, `tan(pi/2)` → tan_pole hatası.
- **Mühendislik önekleri** (`1k`, `2M`, `3.2n`) web sürümünde her zaman etkindir;
  Python'da `unit_prefixes=True` gerektirir. Bağlanmış bir değişken adı öneke
  galip gelir.
- **Virgül:** Fonksiyon çağrısı dışında `1,5` biçimi hata verir (Python AUTO
  biçimiyle aynı yönde); ondalık ayırıcı olarak `.` kullanın. Fonksiyon
  argümanları hem `,` hem `;` ile ayrılabilir.
- **Hassasiyet ayarı:** Python'daki `precision` (2–1000 Decimal basamak)
  seçeneği web sürümünde yoktur.
- CAS/sembolik modüller (`cas.py`, denklem çözümü) web sürümüne dahil değildir.
