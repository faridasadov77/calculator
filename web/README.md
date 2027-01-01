# Web Sürümü (GitHub Pages)

Bu klasör, faridasadov77'in hesap makinesinin tarayıcıda çalışan statik web sürümünü içerir.
Sunucu/backend yoktur; tüm hesaplamalar ziyaretçinin tarayıcısında yapılır.
Canlı sürüm: <https://faridasadov77.github.io/calculator/>

## Dosyalar

- `index.html` — tek sayfalık arayüz ve sayfa içi **Özellikler ve Kullanım Kılavuzu**
  (satır içi CSS, harici bağımlılık yok; tüm işlemler, sabitler, fonksiyonlar,
  değişkenler, ayarlar, hatalar ve sınırlar Türkçe olarak anlatılır; örnek
  ifadelere tıklayınca ifade kutusuna eklenir)
- `js/engine.js` — Python motorunun (`faridasadov_calculator`) JavaScript portu:
  tokenizer, örtük çarpma, sözdizimi doğrulama, shunting-yard/RPN değerlendirme,
  fonksiyonlar (trigonometri, istatistik, kombinatorik, bit işlemleri) ve oturum
  (atama, `ans`, `_n`, `who`, `del`)
- `js/app.js` — arayüz mantığı (tuş takımı, geçmiş, değişkenler, localStorage).
  Saklanan oturum geri yüklenirken doğrulanır: koleksiyonlar 10 000 öğeyle,
  kayıtlar geçerli ad/değer biçimiyle sınırlanır; tek bozuk kayıt oturumun
  geri kalanını silmez. Saklama sırasında kota aşılırsa geçmiş budanarak
  yeniden denenir.
- `tests/engine.test.mjs` — motor testleri (Node test koşucusu)
- `tests/app.test.mjs` — sahte DOM/localStorage ile arayüz testleri
  (hesaplama zinciri, `del` sonrası panel/canlı sonuç, bozuk kayıt geri
  yükleme, geçmiş sınırı, kota yedeği)
- `tests/parity-corpus.json` — iki motorun da çalıştırdığı ifade külliyatı
- `tests/parity-runner.mjs` — külliyatı JS motorunda çalıştıran koşucu
- `tests/parity_check.py` — Python/JS karşılaştırması (aşağıya bkz.)
- `tests/site-assets.mjs` — yayın artefaktı denetimi: `index.html`'in başvurduğu
  yerel varlıkları ve göreli `import` zincirini doğrular (Pages iş akışı aynı
  betiği aşamalı `_site` klasöründe çalıştırır; testi: `tests/site-assets.test.mjs`)
- `package.json` — `npm test` / `npm run parity` / `npm run site-assets`
  kısayolları (bağımlılık yoktur)

## Yerelde çalıştırma

Statik bir sunucu yeterlidir (ES modülleri `file://` ile çalışmaz):

```bash
python3 -m http.server --directory web 8000
# ya da: npx serve web
```

Sonra tarayıcıda <http://localhost:8000> adresini açın.

## Testler

```bash
node --test web/tests/*.test.mjs   # ya da kökten: make web-test; ya da web/ içinde: npm test
node web/tests/site-assets.mjs web # ya da kökten: make site-assets; web/ içinde: npm run site-assets
```

Python tarafını da kapsayan tek komut: `make check-all` (Node 22+ ve
`python -m pip install -e .` gerekir).

## Paralellik (parite) denetimi

`tests/parity-corpus.json` içindeki her ifade hem Python motorunda
(`CalculatorSession`, mühendislik önekleri etkin) hem JS motorunda çalıştırılır;
dizgiler bire bir, sayılar göreli toleransla (Python 50 basamaklı Decimal,
JS kesin BigInt/binary64 kullanır), hatalar hata koduyla karşılaştırılır.
Bilinen bilinçli sapmalar `tests/parity_check.py` içindeki
`KNOWN_DIVERGENCES` sözlüğünde tek tek gerekçeleriyle listelenir; bunun
dışındaki her fark denetimi başarısız yapar.

```bash
python3 web/tests/parity_check.py   # ya da kökten: make web-parity
```

Bu denetim CI'da **Web engine tests and parity** işiyle her pull request'te
çalışır. Yeni bir ifade davranışı eklerken külliyata da bir örnek ekleyin.

## GitHub Pages ile yayınlama (ücretsiz, sunucusuz)

1. Bu dalı `main` dalına birleştirin (veya değişiklikleri doğrudan `main`'e alın).
2. Depo **Settings → Pages** bölümünde *Source* olarak **GitHub Actions** seçin.
3. `.github/workflows/pages.yml`, `web/**` altında değişiklik olduğunda CI ile
   aynı kapıyı (motor testleri **ve** JS/Python parite denetimi) çalıştırıp
   siteyi yayınlar; adresi Actions çıktısında görünür. Yalnızca `index.html`
   ve `js/` ağacının tamamı aşamalı klasöre kopyalanır; `tests/`, `README.md`
   ve `package.json` yayımlanmaz. Kopyalama elle tutulan bir liste değildir:
   `node web/tests/site-assets.mjs _site` adımı, HTML'in başvurduğu her yerel
   varlığın ve göreli `import` zincirinin artefaktta bulunduğunu doğrular
   (`make site-assets` aynı denetimi `web/` üzerinde çalıştırır).

## Bilinen farklar (Python sürümüne göre)

- **Sayı modeli:** Web sürümü ikili64 float + çok büyük tam sayılarda BigInt
  kullanır. Python'un 50 basamaklı Decimal yedeklemesi yoktur; çok büyük/küçük
  sonuçlar taşma hatası verir (örn. `1e308*10`). Buna karşılık `171!` gibi
  sonuçlar BigInt ile tam (yuvarlanmamış) basamaklarla gösterilir ve `171! + 1`,
  `171! / 2`, `sqrt(171!)`, `gcd(171!, 2)` gibi karışımlar kesin/yaklaşık
  değerler üretir. Formatlanmış bilimsel BigInt çıktısı **yeniden girilebilir**:
  `171!` sonucu girdiye yazıldığında `Number()` ile float'a çevrilmez, tam
  sayı olarak yeniden ayrıştırılır, böylece zincirleme aynı BigInt'i verir
  (Python tarafında bu metin 50 basamaklı Decimal'e düşer, yani `171! % 7`
  gibi ifadeler yuvarlanmış sonuç üretir — bkz. `KNOWN_DIVERGENCES`). Aynı yol
  binary64 aralığını aşan tam hazır bilgileri de kesin okur (`1e309`,
  `1e400`, `2.5e400`), 1 000 000 bit sonuç sınırına kadar; sınırı aşan hazır
  bilgiler (`1e999999999`) taşma hatası verir. Tamsayı olmayan float ile karışımda ondalık rasyonel
  terfi uygulanır; float aralığı dışındaki kesirli kısım 1'den küçük kayıpla
  kesilir. `sqrt`/`cbrt`/`log2`/`ln` büyük BigInt'lerde en üst bitlere dayalı
  yaklaşık float üretir (15-16 anlamlı basamak).
- **Üs sınırı:** BigInt kuvvetlerinin sonucu 1 000 000 bit ile sınırlıdır;
  aşılırsa ayırma yapılmadan taşma hatası verilir (örn. `2**1000!`).
  Python tarafında bu büyüklükler Decimal üs aralığına ya da işlem
  bütçesinin `resource_limit`'ine düşer.
- **Trig görüntüleme modu:** Python CLI'daki gibi kesin kökler yakalanır:
  `sin(pi)` → `0`, `tan(pi/2)` → tan_pole hatası. Çok büyük açılarda JS
  açının duyarlılığını yitirdiği için `trig_precision` hatası verir;
  Python Decimal indirgemesi değer üretebilir.
- **Mühendislik önekleri** (`1k`, `2M`, `3.2n`, `1µ`, `1μ`) web sürümünde her zaman etkindir;
  Python'da `unit_prefixes=True` gerektirir. Bağlanmış bir değişken adı öneke
  galip gelir. Gruplama Python ile aynıdır: boyut kısaltmaları/önekler sayıya
  sıkı bağlanır (`*u`, öncelik 10), bu yüzden `1/2MB` → `4.768e-07` ve
  `√3MB` → `√(3MB)`; sıradan örtük çarpma (`1/2pi`) `*` önceliğinde kalır.
- **Taban gösterimi:** 2'lik/16'lık düğmesi geçerli sonucu yeniden hesaplamadan
  tazeler. 256 bitten uzun tam sayılarda (`10000!`) tam onaltılık/ikilik metin
  yerine bit sayısını içeren kısa bir özet gösterilir; `formatIntegerBases`
  API'si sınırsız kalır.
- **`who`/`who_ls`:** Bilgi komutudur; sonuç gösterilir ama girdiye zincirlenmez
  ve geçmişe yazılmaz (Python'da `_commit` çağrılmadığı için `ans`/geçmiş
  değişmez, web arayüzü de bunu `session.lastInfo` ile ayırır). Boş liste
  `(yok)` olarak görünür.
- **Bozuk önekli sayılar:** `0x`, `0b2`, `0o8` gibi yazımlarda JS
  `invalid_number` verir; Python son harfi ad sayıp `unknown_name` üretebilir.
- **Bit işlemleri:** Python, `_to_int` sınırıyla float aralığı dışındaki
  operandları bit fonksiyonlarında taşma sayar; JS büyük BigInt
  operandlarını kesin olarak işler (örn. `popcount(171!)`, `to_binary(171!)`)
  ve yalnızca sonuç float aralığını aşarsa taşma verir.
- **Toplamlar:** `variance`/`stdev` gibi ara float dönüşümü yapan toplu
  fonksiyonlar, float aralığı dışındaki BigInt girdilerinde taşma hatası
  verir (diğer toplu fonksiyonlar BigInt'i korur).
- **Virgül:** Fonksiyon çağrısı dışında `1,5` biçimi hata verir (Python AUTO
  biçimiyle aynı yönde); ondalık ayırıcı olarak `.` kullanın. Fonksiyon
  argümanları hem `,` hem `;` ile ayrılabilir.
- **Hassasiyet ayarı:** Python'daki `precision` (2–1000 Decimal basamak)
  seçeneği web sürümünde yoktur.
- CAS/sembolik modüller (`cas.py`, denklem çözümü) web sürümüne dahil değildir.
