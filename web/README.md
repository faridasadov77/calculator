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
- `js/decimal.js` — keyfi duyarlıklı ondalık aritmetik (`Decimal`, BigInt
  katsayı + ondalık üs): toplama/çıkarma/çarpma/bölme/üs/karekök, `pi`/`e`
  sabitleri, `ln`/`log`/`exp`, trigonometri ve ters trigonometri, yuvarlama
  kipleri. `--precision` kipinin (2–1000 basamak) motorudur.
- `js/complex.js` — karmaşık sayı modu: `Complex{re,im}` (binary64), dört işlem,
  üs, `sqrt`/`exp`/`ln`/`sin`/`cos`/`tan`/`asin`/`acos`/`atan`/`abs`; desteklenmeyen
  işleçlerde `complex_unsupported`.
- `js/units.js` — birim tanımları ve `convertUnits` (rasyonel ölçek + ofset,
  sıcaklık mutlak okuma değerleri, varsayılan 50 basamak). Arayüzdeki
  `1 km to mi` / `1 m → ft` ifadeleri bunu kullanır.
- `js/cas.js` — sembolik CAS çekirdeği: BigInt rasyonel + çok değişkenli
  polinom temeli üzerinde `expand`, `factor`, `simplify`, `cancel`, `apart`,
  `trigsimp`, `diff`, `integrate`, `solve`/`nsolve`, `limit`, `series`, `subs`,
  `analyze`; Pratt ayrıştırıcı, `f(a,b) := gövde` fonksiyon tanımları,
  `n = ifade` atamaları, `lhs = rhs` otomatik çözümü ve sondaki `?` raporu.
  SymPy yoktur; yalnızca yukarıdaki işlemler desteklenir.
- `js/tools.js` — çevrimdışı araçlar (`calculator-tools` karşılıkları): kredi,
  bileşik/basit faiz, KDV, indirim, bahşiş, VKİ, kalori, yaş, gün farkı, saat
  arası süre, tarihe ekleme, daire, üçgen, yakıt, alt ağ (CIDR), parola ve
  rastgele tam sayı. Her araç `TOOL_SPECS` şemasıyla tanımlanır; arayüz formu
  bu şemadan üretilir.
- `js/app.js` — arayüz mantığı (tuş takımı, geçmiş, değişkenler, kip çipleri,
  hassasiyet kutusu, araç paneli, localStorage).
  Saklanan oturum geri yüklenirken doğrulanır: koleksiyonlar 10 000 öğeyle,
  kayıtlar geçerli ad/değer biçimiyle sınırlanır; tek bozuk kayıt oturumun
  geri kalanını silmez. Saklama sırasında kota aşılırsa geçmiş budanarak
  yeniden denenir.
- `tests/engine.test.mjs` — motor testleri (Node test koşucusu)
- `tests/features.test.mjs` — yeni kiplerin testleri: ondalık hassasiyet,
  karmaşık sayılar, birim dönüşümü, CAS ve çevrimdışı araçlar (Python/CLI ile
  aynı değer ve hata kodları)
- `tests/modes.test.mjs` — kip çipleri, hassasiyet kutusu ve araç panelinin
  arayüz bağlantısı (sahte DOM ile: çip → oturum, form → araç → tablo,
  kip geçişinde değişkenlerin taşınması, localStorage)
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

## Kipler ve yeni özellikler

### Canlı önizleme

İfade kutusuna yazdıkça geçerli ifadenin sonucu `Önizleme: …` satırında,
`Enter`a basmadan görünür (Python CLI'daki canlı önizlemenin karşılığı).
Önizleme gerçek oturumu değiştirmez: değişkenler, `ans`, geçmiş ve
localStorage yalnızca `Enter` ile güncellenir. Eksik/geçersiz ifadelerde,
`?` sorgularında ve denklem çözümlerinde önizleme gösterilmez; atamalarda
(`x = 5`) değer gösterilir ama `x` tanımlanmaz.

Arayüzdeki üç kip çipi **birbirini dışlar** (Python CLI'daki
`--complex` / `--precision` / `--cas` kurallarıyla aynı); birini açmak
diğerlerini kapatır, aynı çipe tekrar tıklamak standart kipe döner.

| Kip | Ne yapar | Örnek |
| --- | --- | --- |
| **Karmaşık** | `i` birimi, karmaşık aritmetik ve fonksiyonlar (yalnız radyan) | `(1+2i)^2` → `-3+4i`, `sqrt(-4)` → `0+2i` |
| **Ondalık** | İfadeler 2–1000 basamaklı ondalık aritmetikle hesaplanır (varsayılan 50) | `1/3` → `0.333…` (50 basamak), `0.1+0.2` → `0.3` |
| **CAS** | Semboller, denklemler, türev/integral/limit/seri, `f(a,b) := …`, `?` raporu | `x^2-5*x+6 = 0` → `[2, 3]`, `diff(sin(x)*x, x)` |

**Sayı biçimi** seçici (Python `--number-style`) ondalık/binlik
ayırıcı kuralını belirler: `1.5` (point, varsayılan), `1,5` (comma),
`auto` (iki biçimi de kabul eder, belirsiz `1,000` reddedilir), `1,000.5`
(grouped-point) ve `1.000,5` (grouped-comma). Virgül biçiminde boşluklu
yazım da tek sayı sayılır (`1, 5` = 1.5); fonksiyon argümanları biçime
göre `,` ya da `;` ile ayrılır. Seçim kaydedilir ve tüm kiplerde geçerlidir.

Sonucun ardına `?` eklemek sayıyı sorgular (Python `describe_number`):
`42?` → tip, işaret, bit uzunluğu, 2'lik/8'lik/16'lık gösterim ve
asal çarpanlar raporlanır. Rapor zincirlenmez; altındaki değer `ans`'e
yazılır. Standart kiplerde `x + 1 = 0` gibi denklemler de CAS çözücüyle
çözülür (`[-1]`, `x^2 + 1 = 0` → `[I, -I]`).

Birim dönüşümü her kipte çalışır: `değer birim to birim` (`to`, `→`, `->`):
`1 km to mi`, `32 F to C`, `1 kWh to J`, `2+3 km to m`.

Kip değişimi hesap geçmişini silmez: değişkenler, `ans` ve geçmiş, hedef
kipin temsil edebildiği ölçüde taşınır (sayılar CAS'ta sembolik metne,
CAS'taki sayısal metinler ondalık kipte `Decimal`'e çevrilir; `x + 1` gibi
sembolik metinler sayısal kiplerde düşer). `del` ile silinen adlar bir daha
geri gelmez.

**Çevrimdışı araçlar** paneli (sayfanın altında) Python `calculator-tools`
komutlarının tarayıcıdaki karşılıklarıdır; ağ isteği yapmaz. Sonuçlar kuruşa
yuvarlanmış para birimi dahil 50 basamaklı ondalık aritmetikle üretilir,
parola/rastgele sayılar `crypto.getRandomValues` ile gelir.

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
  tazeler; açıkken beliren **bit** seçici (8/16/32/64, Python `--bit-width`)
  gösterimi sıfırlarla doldurur, `auto` doğal uzunluğu kullanır. 256 bitten
  uzun tam sayılarda (`10000!`) tam onaltılık/ikilik metin yerine bit sayısını
  içeren kısa bir özet gösterilir; `formatIntegerBases` API'si sınırsız kalır.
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
- **Virgül:** Varsayılan `point` biçiminde fonksiyon çağrısı dışında
  `1,5` yazımı hata verir; **sayı biçimi** seçiciden `comma`/`auto`/
  `grouped-*` biçimleri de seçilebilir (bkz. "Kipler ve yeni özellikler").
- **Ondalık hassasiyet (`Ondalık` + basamak kutusu):** Python'daki
  `precision` (2–1000 basamak) artık web sürümünde de var ve BigInt tabanlı
  `decimal.js` ile hesaplanır. Çıktı biçimi Python'un `_format_decimal`
  çıktısından farklıdır: sondaki sıfırlar kırpılır ve bilimsel gösterim kısa
  yazılır (`sin(pi/6)` 30 basamakta JS `0.5`, Python
  `0.500000000000000000000000000000`; `sqrt(2)^2` JS `2`, Python
  `2.0000000000000000000`). Bu nedenle ondalık kip Python ile *parite
  külliyatında* karşılaştırılmaz; değerler `tests/features.test.mjs` içinde
  Python'dan alınmış örneklerle sabitlenmiştir. Ayrıca ondalık kipte derece
  modu açıktır (Python CLI `--precision` ile dereceyi birlikte reddeder).
- **Karmaşık sayılar (`Karmaşık`):** Python `complex` ile aynı değerler
  (binary64) üretilir ve `{re}{+/-}{im}i` biçiminde yazılır (`0+1i`,
  `-3+4i`). Yalnızca radyan; `log(8, 2)` gibi tabanlı logaritma ve derece
  modu desteklenmez (`complex_unsupported`).
- **Sayı sorgusu (`?`):** Standart/ondalık kiplerde `42?` raporu Python'un
  `describe_number` çıktısıyla aynı alanları verir (karmaşık kipte `?`
  desteklenmez, Python'daki gibi `invalid_character`). CAS `?` raporu
  ayrıca `approximation` alanı içerir.
- **Sembolik CAS (`CAS`):** `cas.py` (SymPy) yerine kendi yazdığımız
  sembolik çekirdek kullanılır. Desteklenenler: rasyonel polinomlarda
  açma/çarpanlara ayırma/sadeleştirme/kısmi kesirler, karesal-kübik
  rasyonel kökler, temel trigonometrik özdeşlikler (`sin^2+cos^2 → 1`),
  polinom ve temel aşkın türevler (ters trigonometrik/hiperbolik ve
  `sinc`/`erf` dahil), polinom + `1/(ax+b)`, `1/(x^2+a^2)`,
  `c/(ax+b)^m`, kısmi kesirli rasyonel integraller ve basit parçalı
  integrasyon (ör. `x*exp(x)`), `a^(bx+c) = d` üstel denklemleri,
  sonlu/sonsuz limitler (rasyonel Laurent baş terimi ve
  pay/payda Taylor serisiyle), Taylor serileri, `together`/`powsimp`/
  `powdenest`/`radsimp`/`sqrtdenest`/`logcombine`/`expand_trig`/`collect`
  dönüşümleri, geometrik/harmonik/polinom toplamları
  (`summation(1/2^k, (k, 1, oo))` → `1`, `summation(k, (k, 1, n))` →
  `n^2/2 + n/2`) ve `?` analiz raporu.
  Desteklenmeyenler: genel sembolik integrasyon (ör. `exp(x^2)`), çok
  değişkenli denklem sistemleri, `tan(pi/2)` gibi kutup limitleri
  (`cas_operation_error`/`division_zero`), özel fonksiyonların genel
  değerlendirilmesi ve matrisler. Tek bağımsız değişkenli
  `diff(expr)` / `integrate(expr)` / `apart(expr)` değişkeni kendisi
  çıkarır (Python'da `diff(expr)` hata verir). CAS sonuçları tam biçimle
  basılır; yaklaşık ondalık yalnızca `?` raporundaki `approximation`
  alanındadır.
- **Birim dönüşümü:** sonuç 50 basamaklı bir `Decimal`'dir ve `x = 5 km to mi`
  gibi atamalarda saklanır. Standart kipte böyle bir değişken sonraki bir
  ifadede binary64'e indirgenir (`x * 2` → `6.2137119223733395`); ondalık
  kipte tam basamaklar korunur (`6.2137119223733396962`). `convertUnits` Python `units.py` ile aynı rasyonel
  ölçek/ofset tanımlarını kullanır ve varsayılan 50 basamaklı sonuç
  Python'un `_format_decimal` çıktısıyla bire bir aynıdır (sıcaklık
  mutlak okuma değerleridir). Arayüzde `1 km to mi` biçimi desteklenir;
  Python'da bu yalnızca `--convert` bayrağıyla mümkündür.
- **Çevrimdışı araçlar:** `tools_cli.py` alt komutlarının karşılıkları
  `tools.js` içindedir; sayısal sonuçlar (kuruş/0.001/0.0001
  yuvarlamaları dahil) Python ile aynıdır. Farklar: çıktı etiketleri
  Türkçedir, `str(Decimal)` yerine sondaki sıfırlar kırpılmış düz gösterim
  kullanılır (`circle` alanı Python `…4380`, JS `…438`), tarih girdileri
  `YYYY-MM-DD`, `GG.AA.YYYY`, `GG/AA/YYYY` ve `17 Mayıs 2024` biçimleriyle
  sınırlıdır (Python'un doğal dil tarih ayrıştırıcısı yoktur) ve araç
  hataları `calculator_input` koduyla `{parameter, expected}` ayrıntısı
  taşır. Parola ve rastgele sayı üretimi tarayıcının `crypto` API'sini
  kullanır; Python'daki `secrets` ile aynı dağılım özelliklerine sahiptir
  ancak değerler doğal olarak farklıdır.
- **Parite kapsamı:** `tests/parity-corpus.json` varsayılan (standart) kipte
  çalışır; yeni kipler (ondalık, karmaşık, CAS, birim, araçlar) bu
  külliyatta yoktur, çünkü Python tarafındaki karşılıkları ya farklı bir
  API'dir ya da SymPy gerektirir. Bu kiplerin Python karşılığı değerleri
  `tests/features.test.mjs` içinde sabitlenmiştir.
