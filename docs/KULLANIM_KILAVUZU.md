# Hesap Makinesi — Tüm Özellikler ve Kullanım Kılavuzu

**Canlı web sürümü:** <https://faridasadov77.github.io/calculator/>

Bu kılavuz, yukarıdaki adresteki web sürümünün **tüm özelliklerini** ve **nasıl kullanılacağını** adım adım anlatır. Kılavuzun sonunda, Python/CLI sürümünde olup web sürümünde olmayan ekstralar da özetlenmiştir.

> **Önemli:** Web sürümü tamamen tarayıcınızda çalışır. Sunucu yoktur, hesaplamalar ağa gönderilmez, kayıt gerekmez. Değişkenler, geçmiş ve ayarlar tarayıcınızın `localStorage` alanında saklanır.

---

## 1. Hızlı Başlangıç (30 saniyede ilk hesaplama)

1. Sayfayı açın: <https://faridasadov77.github.io/calculator/>
2. Üstteki **İfade** kutusuna bir işlem yazın, örneğin: `2 + 3 * 4`
3. `Enter` tuşuna basın (veya tuş takımındaki `=` düğmesine tıklayın).
4. Sonuç, kutunun altında yeşil renkle görünür: `14`

Hepsi bu. Başka bir şey kurmanıza, giriş yapmanıza veya dosya indirmenize gerek yoktur.

**İlk denemeler için önerilen ifadeler** (Örnekler panelinden de tıklayabilirsiniz):

| İfade | Sonuç | Ne gösterir? |
|---|---|---|
| `2(3+4)! + sqrt(16)` | `1012` | Örtük çarpma + faktöriyel + fonksiyon |
| `100 + 10%` | `110` | Yüzde ile artırma |
| `sin(90°) + cos(0)` | `1` | Derece işaretiyle trigonometri |
| `r = 7` | `r = 7` | Değişken atama |
| `pi*r^2` | `153.93...` | Sabit + üs |
| `gcd(1071, 462)` | `21` | Ortak bölen |
| `mean(12, 7, 5, 9, 21)` | `10.8` | Ortalama |
| `2KB + 3MB` | `3147776` | Boyut kısaltmaları |
| `to_binary(255)` | `0b11111111` | İkilik gösterim |
| `ans + 1` | — | Bir önceki sonucun üstüne ekleme |

---

## 2. Arayüzü Tanıyalım

Sayfa iki sütundan oluşur (mobilde alt alta dizilir):

### 2.1. Hesap alanı (sol / ana panel)

| Öğe | Ne işe yarar? | Nasıl kullanılır? |
|---|---|---|
| **İfade kutusu** | Hesaplanacak ifadeyi yazdığınız alan | Klavyeyle yazın veya tuş takımı / fonksiyon düğmeleriyle ekleyin. Örnek: `x = sqrt(2) + 10%` |
| **Sonuç alanı** | Hesap sonucu | `Enter` sonrası yeşil renkle görünür. Atamada `x = 5` biçiminde gösterilir. |
| **Taban alanı** (mavi, küçük) | Tam sayı sonucunun 16'lık / 2'lik karşılığı | `2'lik / 16'lık` düğmesi açıkken görünür. Örn. `dec = 0xFF = 0b11111111` |
| **Hata alanı** (kırmızı) | Hatalı ifadede Türkçe hata mesajı | Örn. `Sıfıra bölme veya mod alma tanımsızdır` |
| **RAD / DEG düğmesi** | Açı birimini değiştirir | Tıklayınca `RAD` ↔ `DEG` arasında geçer. Seçiminiz saklanır. |
| **2'lik / 16'lık düğmesi** | Tam sayı sonuçlarında taban gösterimini açar/kapatır | Tıklayınca açılır/kapanır. Seçiminiz saklanır. |
| **Kopyala düğmesi** | Sonucu panoya kopyalar | Hesaplama sonrası tıklayın; düğmede `Kopyalandı ✓` yazar. |
| **Fonksiyon düğmeleri** | Fonksiyonları tek tıkla ekler | Örn. `sin(` düğmesi ifadeye `sin(` yazar. Listesi §6'da. |
| **Tuş takımı** | Rakam ve işlem tuşları | Fare/dokunmatikle tıklayarak yazın. `C` temizler, `⌫` siler, `=` hesaplar. |

### 2.2. Yan paneller (sağ sütun)

| Panel | Ne işe yarar? | Nasıl kullanılır? |
|---|---|---|
| **Geçmiş** | Yaptığınız son 100 hesaplama | Bir kayda tıklayınca ifadesi İfade kutusuna geri yüklenir. |
| **Değişkenler** | Tanımladığınız değişkenler (`r = 7` gibi) | Bir değişkene tıklayınca adı ifadeye eklenir. Sayısı yanında `(n)` yazar. |
| **Örnekler** | 10 hazır örnek ifade | Tıklayınca örnek İfade kutusuna yazılır; `Enter` ile hesaplayın. |

### 2.3. Klavye kısayolları

| Tuş | İşlev |
|---|---|
| `Enter` | Hesapla |
| `Esc` | İfade kutusunu temizle (sonuç ve hata da silinir) |

> **Zincirleme hesap ipucu:** Hesaplama bittikten sonra sonuç otomatik olarak İfade kutusuna yazılır. Böylece `2+3` → `5` sonucunun üstüne `*4` ekleyip `Enter` ile `20` elde edebilirsiniz. Ayrıca `ans` değişkeni de aynı işi görür (§7).

---

## 3. Temel İşlemler

### 3.1. Dört işlem ve işlem önceliği

Standart matematik önceliği geçerlidir: `**` (üs) > `*` `/` `//` `%` > `+` `-`.

| İşlem | Örnek | Sonuç | Açıklama |
|---|---|---|---|
| Toplama `+` | `2 + 3` | `5` | |
| Çıkarma `-` | `10 - 4` | `6` | |
| Çarpma `*` | `3 * 4` | `12` | `×`, `·`, `⋅`, `∙`, `•` işaretleri de çalışır: `3×4` → `12` |
| Bölme `/` | `10 / 4` | `2.5` | `÷` işareti de çalışır: `10÷4` → `2.5` |
| Tam bölme `//` | `5.1 // 2.9` | `1` | Bölümün tam kısmı (aşağı yuvarlanır): `5 // 0.5` → `10`, `-5.1 // 2.9` → `-2` |
| Mod (kalan) ` % ` | `10 % 3` | `1` | Bölenin işaretini alır: `-5 % 3` → `1`, `5 % -3` → `-1` |
| Üs `**` veya `^` | `2 ** 3` / `2 ^ 3` | `8` | Sağdan ilişkilidir: `2 ** 3 ** 2` → `512` (yani `2 ** (3 ** 2)`) |
| Tekli eksi/plus | `-2 ** 2` | `-4` | Tekli eksi, üsten **daha gevşek** bağlanır: `-(2**2)`. Parantezle değiştirin: `(-2) ** 2` → `4` |

**Parantez** önceliği değiştirir: `(5 + 3) * 2 ** 2` → `32`.

**Boşluklar önemsizdir:** `(5+3)*2` ile `( 5 + 3 ) * 2` aynıdır.

### 3.2. Faktöriyel `!`

Sondan gelen `!`, sayının faktöriyelini alır (kendisinden 1'e kadar olan sayıların çarpımı).

| Örnek | Sonuç |
|---|---|
| `5!` | `120` |
| `5! - 1` | `119` |
| `(3 + 2)!` | `120` |
| `0!` | `1` |

- Yalnızca negatif olmayan tam sayılarda çalışır; `(-1)!` veya `2.5!` hata verir.
- En fazla `10000!` hesaplanabilir (üstünde taşma hatası verir).
- Büyük faktöriyeller tam basamaklarıyla gösterilir: `171!` 310 basamaklı tam sayıdır.

### 3.3. Karekök: `sqrt()` ve `√`

| Yazım | Örnek | Sonuç |
|---|---|---|
| `sqrt(25)` | `sqrt(25)` | `5` |
| `√25` | `√81 + √4` | `11` |
| `√(9 + 7)` | `√(9 + 7)` | `4` |

- `√` işareti, `sqrt(` ile aynıdır ve `**`'den daha sıkı bağlanır: `√2 ** 3` → `sqrt(2) ** 3` ≈ `2.828`.
- Negatif sayının karekökü hata verir: `sqrt(-4)` → `Karekök negatif sayı için tanımsızdır`.

### 3.4. Yüzde `%` — iki farklı anlamı vardır!

`%` işareti bağlama göre iki anlama gelir. Karıştırmamak için tabloya bakın:

| Kullanım | Örnek | Sonuç | Anlamı |
|---|---|---|---|
| Tek başına (sondan gelen) | `10%` | `0.1` | Sayı ÷ 100 |
| `+` / `-` sağında | `200 + 10%` | `220` | Sol sayıyı %10 artır |
| `+` / `-` sağında | `200 - 10%` | `180` | Sol sayıyı %10 azalt |
| Çarpma içinde | `200 * 10%` | `20` | `200 * 0.1` |
| Parantezli sağ operand | `200 + (-10%)` | `180` | Aynı kural, parantezle de çalışır |
| İki operand arasında (mod) | `10 % 3` | `1` | Kalan (mod) |
| İki operand arasında (mod) | `5 % -3` | `-1` | Kalan; işaret bölenin işaretidir |

**Nasıl ayırt edilir?** Sağında bir sayı varsa `%` = mod; yoksa `%` = yüzde.

**Yüzde hesabına `+`/`-` ile devam etmek isterseniz** parantez kapatın: `(200 + 10%) + 5` → `225`. Parantezsiz `(200 + 10%) + 5` yerine `200 + 10% + 5` yazarsanız son `%` yine yüzde sayılır ve sonuç farklı olur.

**İpucu:** Değişkene atadığınız değer düz sayıdır, yüzde değildir: `x = 10%` sonrası `x` → `0.1`.

### 3.5. Derece işareti `°`

Sayıdan sonra gelen `°`, dereceyi radyana çevirir. RAD modunda bile dereceyle çalışmanızı sağlar:

| Örnek | Sonuç | Açıklama |
|---|---|---|
| `180°` | `3.141592653589793` | π'ye eşit |
| `90°` | `1.5707963267948966` | π/2 |
| `sin(90°)` | `1` | RAD modunda dereceyle sinüs |
| `sin(30°) + cos(60°)` | `1` | |
| `50%°` | `0.008726...` | Sondan gelen işlemler soldan sağa zincirlenir |

### 3.6. Üst simgeler (süperskript)

| Yazım | Anlamı | Örnek |
|---|---|---|
| `x²` | `x ** 2` | `3²` → `9` |
| `x³` | `x ** 3` | `2³` → `8` |
| `10⁻²` | `10 ** -2` | `10⁻²` → `0.01` |
| `2³ + 10⁻²` | — | `8.01` |

Fonksiyon düğmelerindeki `x²` düğmesi ifadeye `²` ekler; `xʸ` düğmesi `**` ekler.

### 3.7. Örtük (gizli) çarpma

Çarpma işaretini yazmadan da çarpabilirsiniz. Aşağıdakilerin hepsi çalışır:

| Örnek | Anlamı | Sonuç |
|---|---|---|
| `2(3 + 4)` | `2 * (3 + 4)` | `14` |
| `(1 + 2)(3 + 4)` | `(1+2) * (3+4)` | `21` |
| `2pi` | `2 * pi` | `6.283...` |
| `2sin(pi/2)` | `2 * sin(pi/2)` | `2` |
| `pi2` | `pi * 2` | `6.283...` |

**Dikkat — yaygın hata:** Örtük çarpma `*` ile aynı önceliğe sahiptir, bu yüzden:

- `1 / 2pi` → `(1 / 2) * pi` ≈ `1.57` (beklediğiniz `1 / (2*pi)` ≈ `0.159` **değil**)
- Doğrusu: `1 / (2pi)` yazın.

**Diğer kurallar:**

- İki sayı yan yana gelemez: `5 3` hatalıdır (işleç gerekir).
- Harfler tek isimdir: `pie` bir isimdir, `pi * e` değildir. `pi e` veya `pi * e` yazın.
- Bilimsel gösterim önceliklidir: `2e3` → `2000`, `2e-3` → `0.002`. Ama `2e` → `2 * e` ≈ `5.436`. Boşluk fark yaratır: `2e - 3` → `2*e - 3`.
- Tanımlı bir değişken adı önceliklidir: `x2y = 17` tanımladıysanız `x2y` → `17` olur (çarpma değil).

---

## 4. Sayı Yazma Biçimleri

### 4.1. Ondalık ve bilimsel gösterim

| Biçim | Örnek | Değer |
|---|---|---|
| Ondalık nokta | `2.5 + 1` | `3.5` |
| Bilimsel gösterim | `2.5e-3` | `0.0025` |
| Bilimsel gösterim | `1e3` | `1000` |
| Alt çizgi (okunabilirlik) | `1_000.2_5` | `1000.25` |
| Alt çizgi + üs | `1e1_0` | `10000000000` |

- Ondalık ayırıcı **yalnızca noktadır (`.`)**. Virgül, fonksiyon argümanlarını ayırmak için kullanılır (§6). `1,5` yazarsanız hata alırsınız; `1.5` yazın.
- Alt çizgi kuralları: başta, sonda, art arda veya ayırıcı yanında olamaz. `1__000`, `_100`, `100_` hatalıdır.

### 4.2. Farklı tabanlarda sayılar

| Biçim | Örnek | Değer |
|---|---|---|
| İkilik `0b` | `0b1_010 << 2` | `40` |
| Onaltılık `0x` | `0xFF` | `255` |
| Sekizlik `0o` | `0o77` | `63` |

Alt çizgi burada da çalışır: `0b1111_0000` → `240`, `0xFF_FF` → `65535`.

### 4.3. Unicode rakamlar ve işaretler

Dünyanın her yerinden rakamlar ve işaretler kabul edilir:

| Örnek | Sonuç | Açıklama |
|---|---|---|
| `١٢ + ３` | `15` | Arapça-İslam ve tam genişlik rakamlar |
| `−6 ÷ 2 + 4 × 2` | `5` | Unicode eksi, bölme ve çarpma işaretleri |
| `2⋅3 + 4∙5 + 1•6` | `32` | Unicode çarpma noktaları |

### 4.4. Boyut kısaltmaları ve mühendislik önekleri

| Kısaltma | Değer | Örnek |
|---|---|---|
| `KB`, `MB`, `GB`, `TB` | 2¹⁰, 2²⁰, 2³⁰, 2⁴⁰ (ikili) | `4MB - 32KB` → `4161536` |
| `k`, `M`, `G` | 10³, 10⁶, 10⁹ | `2k` → `2000`, `1.5M` → `1500000` |
| `m`, `u`/`µ`/`μ`, `n`, `p` | 10⁻³, 10⁻⁶, 10⁻⁹, 10⁻¹² | `3.2n` → `0.0000000032` |

- Web sürümünde önekler **her zaman etkindir** (Python sürümünde `--unit-prefixes` gerekir).
- Örnek: `(34MB - 1024KB) / 1MB` → `33`; `4G / 3.2n` → `1.25e+18`.
- Tanımlı bir değişken adı öneke galip gelir: `k = 5` tanımladıysanız `2k` → `10` olur.
- Boyut kısaltmaları çarpma önceliğinden sıkı bağlanır: `1 / 2MB` → `1 / (2 * MB)` (bkz. §3.7'deki `2pi` uyarısı).

---

## 5. Sabitler

| Sabit | Değer | Örnek |
|---|---|---|
| `pi` | π ≈ `3.141592653589793` | `sin(pi / 2)` → `1` |
| `e` | e ≈ `2.718281828459045` | `exp(1)` → `2.718...` |
| `tau` | τ = 2π ≈ `6.283185307179586` | `tau / 2` → `3.141...` |

- Sabitler büyük/küçük harf duyarsızdır: `PI`, `Pi`, `pi` aynıdır.
- Sabitlerin üzerine atama yapılamaz: `pi = 3` → hata (`ayırtılmış ad`).

---

## 6. Fonksiyonlar (tam liste)

Fonksiyonlar parantezle çağrılır: `sqrt(25)`. Parantezsiz `sqrt 25` hatalıdır. Argümanlar virgülle (veya noktalı virgülle `;`) ayrılır. İsimler büyük/küçük harf duyarsızdır: `SIN(0)`, `sin(0)` aynıdır.

### 6.1. Trigonometri

Varsayılan açı birimi **radyandır**. RAD/DEG düğmesiyle dereceye çevirebilirsiniz (§8). `°` işareti her iki modda da çalışır.

| Fonksiyon | Örnek | Sonuç | Not |
|---|---|---|---|
| `sin(x)` | `sin(pi/2)` | `1` | |
| `cos(x)` | `cos(0)` | `1` | |
| `tan(x)` | `tan(0)` | `0` | `tan(pi/2)` hata verir (tanımsız) |
| `asin(x)` | `asin(1)` | `1.5707...` (π/2) | Girdi `[-1, 1]` aralığında olmalı |
| `acos(x)` | `acos(0)` | `1.5707...` | Girdi `[-1, 1]` aralığında olmalı |
| `atan(x)` | `atan(1)` | `0.7853...` (π/4) | |
| `atan2(y, x)` | `atan2(1, 1)` | `0.7853...` | İki argüman: önce `y`, sonra `x` |

DEG modunda ters fonksiyonlar derece döner: `asin(1)` → `90`.

**Tam kök düzeltmesi:** `sin(pi)` → `0`, `cos(pi/2)` → `0` olarak gösterilir (küçük yuvarlama artıkları temizlenir). `tan(pi/2)` ise `Tanjant π/2'nin tek katlarında tanımsızdır` hatası verir.

### 6.2. Logaritma ve üstel

| Fonksiyon | Örnek | Sonuç | Not |
|---|---|---|---|
| `log(x)` | `log(100)` | `2` | 10 tabanlı |
| `log(x, taban)` | `log(8, 2)` | `3` | İki argümanlı: taban ikinci |
| `log2(x)` | `log2(8)` | `3` | 2 tabanlı |
| `ln(x)` | `ln(e)` | `1` | Doğal logaritma |
| `exp(x)` | `exp(1)` | `2.718...` | eˣ |
| `sqrt(x)` | `sqrt(25)` | `5` | Negatifte hata |
| `cbrt(x)` | `cbrt(-8)` | `-2` | Gerçek küp kök (negatifte de çalışır) |

- `log(0)`, `log(-5)`, `ln(0)` hata verir (`Logaritma sıfır veya negatif için tanımsızdır`).
- `log` tabanı `1` olamaz: `log(10, 1)` hata verir.

### 6.3. Yuvarlama ve mutlak değer

| Fonksiyon | Örnek | Sonuç | Not |
|---|---|---|---|
| `abs(x)` | `abs(-7)` | `7` | Mutlak değer |
| `floor(x)` | `floor(2.9)` | `2` | Aşağı yuvarla |
| `ceil(x)` | `ceil(2.1)` | `3` | Yukarı yuvarla |
| `round(x)` | `round(2.5)` | `2` | Çifte yuvarlama (yarıda çift sayıya): `round(3.5)` → `4` |
| `trunc(x)` | `trunc(-2.9)` | `-2` | Sıfıra doğru kes |
| `chop(x)` | `chop(0.00000000001)` | `0` | Çok küçük artıkları sıfırla (varsayılan eşik 10⁻¹⁰) |
| `chop(x, eps)` | `chop(0.001, 0.01)` | `0` | Eşiği siz belirleyin |

### 6.4. İstatistik

Hepsi **en az 2 argüman** alır:

| Fonksiyon | Örnek | Sonuç | Not |
|---|---|---|---|
| `mean(...)` | `mean(2, 4, 9)` | `5` | Aritmetik ortalama |
| `median(...)` | `median(1, 2, 3, 4)` | `2.5` | Ortanca; çift sayıda ortadaki ikisinin ortalaması |
| `stdev(...)` | `stdev(2, 4, 9)` | `3.6055...` | Örneklem standart sapması (n−1'e bölünür) |
| `variance(...)` | `variance(2, 4, 9)` | `13` | Örneklem varyansı (n−1'e bölünür) |

### 6.5. Kombinatorik

| Fonksiyon | Örnek | Sonuç | Not |
|---|---|---|---|
| `ncr(n, r)` / `choose(n, r)` | `ncr(5, 2)` | `10` | Kombinasyon: n içinden r'li seçim |
| `npr(n, r)` | `npr(4, 2)` | `12` | Permütasyon: sıralı seçim |
| `factorial(n)` | `factorial(5)` | `120` | `5!` ile aynı |

- Tam olarak 2 argüman alır; ikisi de negatif olmayan tam sayı olmalı.
- `r > n` ise sonuç `0`'dır: `ncr(3, 5)` → `0`.
- `n` en fazla `10000` olabilir.

### 6.6. Toplu (çok argümanlı) fonksiyonlar

| Fonksiyon | Örnek | Sonuç | Not |
|---|---|---|---|
| `min(...)` | `min(5, 2, -1)` | `-1` | En az 2 argüman |
| `max(...)` | `max(5, 2, -1)` | `5` | En az 2 argüman |
| `hypot(...)` | `hypot(3, 4)` | `5` | Hipotenüs; 2+ argüman (3-4-5 üçgeni) |
| `sum(...)` | `sum(1, 2, 3)` | `6` | 1+ argüman |
| `product(...)` | `product(2, 3, 4)` | `24` | 1+ argüman |
| `gcd(...)` | `gcd(12, 18)` | `6` | En büyük ortak bölen; 2+ tam sayı, negatif de olur |
| `lcm(...)` | `lcm(4, 6)` | `12` | En küçük ortak kat; 2+ tam sayı |

Örnekler: `gcd(1071, 462)` → `21`; `gcd(12, 18) + lcm(4, 6)` → `18`; `sum(1, 2, 3) + product(2, 3, 4)` → `30`.

### 6.7. Bit işlemleri ve taban dönüşümleri

Bit fonksiyonları **tam sayı** ister; ondalık verirseniz `Tam sayı bekleniyordu` hatası alırsınız.

| Fonksiyon / İşleç | Örnek | Sonuç | Not |
|---|---|---|---|
| `&` (ve) | `5 & 3` | `1` | |
| `\|` (veya) | `5 \| 3` | `7` | |
| `^^` veya `xor(a, b)` | `5 ^^ 3` / `xor(5, 3)` | `6` | XOR |
| `~` (değil) | `~5` | `-6` | Bitwise NOT |
| `<<` (sola kaydır) | `1 << 4` | `16` | Kaydırma 0–1023 arası |
| `>>` (sağa kaydır) | `16 >> 2` | `4` | Kaydırma 0–1023 arası |
| `popcount(x)` | `popcount(7)` | `3` | 1 bitlerinin sayısı |
| `ctz(x)` / `trailing_zeros(x)` | `ctz(12)` | `2` | Sondan gelen 0 bit sayısı |
| `to_binary(x)` | `to_binary(5)` | `0b101` | Metin döner |
| `to_hex(x)` | `to_hex(255)` | `0xff` | Metin döner |
| `to_octal(x)` | `to_octal(8)` | `0o10` | Metin döner |
| `bin2int(x)` | `bin2int(0b101)` | `5` | İkilik metni sayıya çevirir |
| `bytes_to_hex(x)` | `bytes_to_hex(255)` | `ff` | Baytları hex metne çevirir |
| `to_signed(x, genişlik)` | `to_signed(128, 8)` | `-128` | 8 bitlik işaretli sayıya çevirir (genişlik 1–1024) |
| `twos_complement(x, genişlik)` | `twos_complement(-1, 8)` | `255` | İki tümleyen gösterimi |

**Not:** `to_binary(5)` gibi fonksiyonlar **metin** döndürür. Metni doğrudan işleme katamazsınız: `to_binary(5) + 1` → `Tam sayı bekleniyordu` hatası verir. Önce `bin2int(to_binary(5))` ile sayıya çevirin.

### 6.8. Fonksiyon düğmeleri (arayüzdeki sıra)

Arayüzdeki fonksiyon düğmeleri sırasıyla: `sin(`, `cos(`, `tan(`, `asin(`, `acos(`, `atan(`, `atan2(`, `√(`, `sqrt(`, `x²`, `xʸ`, `°`, `ln(`, `log(`, `log2(`, `eˣ` (=`exp(`), `abs(`, `floor(`, `ceil(`, `round(`, `min(`, `max(`, `gcd(`, `lcm(`, `mean(`, `median(`, `ncr(`, `npr(`, `hypot(`, `sum(`, `mod` (=`%`).

Tuş takımındaki tuşlar: `C` (temizle), `⌫` (sil), `(`, `)`, `÷` (`/`), `7 8 9`, `%`, `!`, `4 5 6`, `×` (`*`), `π` (`pi`), `1 2 3`, `−` (`-`), `e`, `0`, `.`, `,` (argüman ayırıcı), `+`, `=` (hesapla).

---

## 7. Değişkenler ve Oturum

Hesap makinesi **oturum** mantığıyla çalışır: değişkenler ve geçmiş, siz sayfayı kapatana (veya tarayıcı verilerini temizleyene) kadar saklanır.

### 7.1. Değişken atama

| Yazım | Sonuç | Açıklama |
|---|---|---|
| `x = 5` | `x = 5` | `x` değişkenine 5 atanır |
| `r = 7` | `r = 7` | Sonra `pi*r^2` ile kullanın |
| `rate = 0.2` | `rate = 0.2` | Sonra `100 * rate` → `20` |
| `x2y = 17` | `x2y = 17` | Harf + rakam karışık ad serbesttir |

**İsim kuralları:**

- Harfle başlar; sonra harf ve rakam gelebilir (`x2y` geçerli, `2x` geçersiz).
- Büyük/küçük harf duyarsızdır: `X = 5` sonrası `x` → `5`.
- Ayırtılmış adlara atama yapılamaz: `pi`, `e`, `tau`, fonksiyon adları (`sin` vb.), `ans`, `who` → hata verir.
- Atama başarısız olursa eski değer korunur: `x = 1/0` hatasında `x` değişmez.

### 7.2. `ans`, `_` ve `_n` — önceki sonuçlar

| Ad | Anlamı | Örnek |
|---|---|---|
| `ans` | Bir önceki başarılı sonucun değeri | `6 * 7` → `42`, sonra `ans / 2` → `21` |
| `_` | Son sonucun değeri (`ans` ile aynı) | `ans + 1` yerine `_ + 1` |
| `_1`, `_2`, ... | 1. , 2. , ... sonuçlar | `_1` ilk sonucunuzdur |

- Atama da `ans`'e yazılır: `x = 5` sonrası `ans` → `5`.
- Hatalı ifade `ans`'i değiştirmez.
- Sonuç, hesaplamadan sonra İfade kutusuna da yazılır; `ans`'e gerek olmadan zincirleme yapabilirsiniz.

### 7.3. `who` ve `del`

| Komut | Ne yapar? | Örnek |
|---|---|---|
| `who` | Tanımlı değişkenleri listeler | `who` → `r, x, ans` |
| `del x` | `x` değişkenini siler | `del x` → `5` (silinen değer) |
| `del ans` | Yalnızca `ans`'i temizler | `del ans` → silinen değer |

- Olmayan bir adı silmek hata verir: `del y` (y yoksa) → `Bilinmeyen fonksiyon veya sabit: 'y'`.
- Değişkenler panelindeki listeden de görebilir, tıklayarak ifadeye ekleyebilirsiniz.

### 7.4. Kalıcılık (localStorage)

- Değişkenler, `ans`, geçmiş (son 100 kayıt panelde görünür), açı birimi ve taban gösterimi seçimi **otomatik saklanır**.
- Sayfayı yenileseniz bile kaldığınız yerden devam edersiniz.
- Saklama kotası dolarsa geçmiş budanarak yeniden denenir; değişkenleriniz korunur.
- Tarayıcı verilerini temizlerseniz oturum sıfırlanır. Başka cihazda/browsersiz oturum taşınmaz.

---

## 8. Açı Birimi: RAD ve DEG

| Mod | Anlamı | Örnek |
|---|---|---|
| `RAD` (varsayılan) | Radyan | `sin(pi/2)` → `1`; `sin(30)` → `-0.988...` |
| `DEG` | Derece | `sin(30)` → `0.5`; `asin(1)` → `90` |

**Nasıl değiştirilir?** `RAD`/`DEG` düğmesine tıklayın. Seçim saklanır.

**Hangi fonksiyonlar etkilenir?** `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2` — hem girdi hem çıktı yönü değişir.

**İpucu:** Modu değiştirmeden dereceyle çalışmak için `°` işaretini kullanın: RAD modunda `sin(90°)` → `1`. Bu, mod hatalarını önlemenin en güvenli yoludur.

---

## 9. Taban Gösterimi: 2'lik / 16'lık

`2'lik / 16'lık` düğmesi açıkken, **tam sayı** sonuçlarının altında mavi renkle taban karşılıkları görünür:

| İfade | Sonuç | Taban satırı |
|---|---|---|
| `255` | `255` | `dec = 0xFF = 0b11111111` |
| `10` | `10` | `dec = 0xA = 0b1010` |
| `2.5` | `2.5` | *(ondalık olduğu için gösterilmez)* |

- Yalnızca tam sayılarda görünür; ondalık sonuçlarda satır boş kalır.
- Seçim saklanır; sayfayı yenileyince açık kalır.

---

## 10. Hatalar ve Anlamları

Hatalar kırmızı alanda Türkçe gösterilir. En sık karşılaşılanlar:

| Hata mesajı | Neden olur? | Çözüm |
|---|---|---|
| `Sıfıra bölme veya mod alma tanımsızdır` | `1/0`, `5 % 0` | Böleni sıfır yapmayın |
| `Karekök negatif sayı için tanımsızdır` | `sqrt(-4)` | Negatif girdiyi düzeltin |
| `Logaritma sıfır veya negatif için tanımsızdır` | `log(0)`, `log(-5)` | Pozitif girdi verin |
| `Tanjant π/2'nin tek katlarında tanımsızdır` | `tan(pi/2)`, `tan(90°)` | Açı tanım kümesinde olmalı |
| `Fonksiyonun tanım kümesi dışında` | `asin(2)`, `log(10, 1)` | Argüman aralığını düzeltin |
| `Tam sayı bekleniyordu` | `5.5 & 3`, `to_binary(5) + 1` | Bit fonksiyonlarına tam sayı verin; metni `bin2int` ile çevirin |
| `Bilinmeyen fonksiyon veya sabit: '...'` | `foo(2)`, `y + 1` (y tanımsız) | Adı düzeltin veya önce atama yapın (`y = 3`) |
| `Geçersiz karakter: '...'` | `2 + ?`, `2 $ 3` | Geçersiz karakteri kaldırın |
| `'sin' fonksiyonundan sonra '(' gerekir` | `sin 30` | `sin(30)` yazın |
| `Eşleşmeyen parantez` | `(2 + 3`, `2 + 3)` | Parantezleri dengeleyin |
| `İki operand arasında işleç gerekir` | `5 3` | `5 * 3` veya `5 + 3` yazın |
| `Eksik operand` | `2 +`, `* 3` | İfadenin tamamını yazın |
| `Sayı veya sonuç çok büyük (taşma)` | `1e308 * 10`, `2**1000!` | Daha küçük sayılar deneyin |
| `Sayı sıfıra yuvarlanacak kadar küçük (alt taşma)` | `1e-320` gibi aşırı küçükler | — |
| `Trigonometri girdisi çok büyük; açı duyarlılığı kayboldu` | `sin(1e20)` | Daha makul açılar kullanın |
| `... fonksiyonu ... argüman alır (verilen: ...)` | `min(5)`, `ncr(5)` | Argüman sayısını düzeltin (§6) |
| `'...' adı ayırtılmış (kullanılamaz)` | `pi = 3`, `sin = 5` | Başka ad seçin |
| `İfade çok uzun (en fazla 100000 karakter)` | Aşırı uzun girdi | İfadeyi kısaltın |

> Hatalı ifade geçmişe eklenmez ve `ans` değişmez; kaldığınız yerden düzeltip tekrar deneyebilirsiniz.

---

## 11. Sık Yapılan Hatalar ve İpuçları

| Durum | Yanlış | Doğru | Neden? |
|---|---|---|---|
| Bölme + örtük çarpma | `1 / 2pi` | `1 / (2pi)` | `1/2pi` = `(1/2)*pi` olur |
| Negatif tabanın kesirli üssü | `(-8) ** (1/3)` | `cbrt(-8)` | Kesirli üs negatif tabanda tanımsızdır |
| Yüzde + toplama zinciri | `200 + 10% + 5` | `(200 + 10%) + 5` | Son `%` yüzde sayılır |
| Fonksiyon parantezi | `sqrt 25` | `sqrt(25)` | Parantez zorunludur (`√25` hariç) |
| Ondalık virgül | `1,5` | `1.5` | Virgül argüman ayırıcıdır |
| Bilimsel gösterim | `2e` (2000 sanıp) | `2e3` | `2e` = `2*e` |
| Derece/radyan karışması | RAD modunda `sin(30)` | `sin(30°)` veya DEG modu | Varsayılan radyandır |
| Metin + sayı | `to_binary(5) + 1` | `bin2int(to_binary(5)) + 1` | `to_binary` metin döner |

---

## 12. Örnek Senaryolar

### 12.1. Daire alanı ve çevresi

```text
r = 7
pi*r^2        → 153.938...
2*pi*r        → 43.982...
```

### 12.2. KDV / indirim / bahşiş hesabı

```text
100 + 20%     → 120      (KDV dahil fiyat)
100 - 15%     → 85       (indirimli fiyat)
85 * 10%      → 8.5      (bahşiş tutarı)
85 + 8.5      → 93.5     (toplam)
```

### 12.3. İstatistik

```text
mean(12, 7, 5, 9, 21)   → 10.8
median(12, 7, 5, 9, 21) → 9
stdev(12, 7, 5, 9, 21)  → 6.34...
```

### 12.4. Kombinatorik (piyango / olasılık)

```text
ncr(49, 6)    → 13983816   (49 içinden 6'lı kombinasyon)
npr(10, 3)    → 720        (10 içinden 3'lü sıralı seçim)
```

### 12.5. Bit işlemleri ve tabanlar

```text
to_binary(255)          → 0b11111111
to_hex(255)             → 0xff
0xFF & 0b1010           → 10
popcount(255)           → 8
1 << 10                 → 1024
```

### 12.6. Boyut hesabı

```text
2KB + 3MB               → 3147776   (bayt)
(34MB - 1024KB) / 1MB   → 33
```

### 12.7. Zincirleme hesap

```text
2 + 3       → 5     (sonuç kutuya yazılır)
* 4         → 20    (üstüne ekleyip Enter)
ans + 1     → 21    (veya ans ile devam)
```

---

## 13. Gizlilik ve Güvenlik

- **Sunucu yok, ağ isteği yok:** Tüm hesaplamalar tarayıcınızda yapılır; ifade ve sonuçlarınız hiçbir yere gönderilmez.
- **Kod çalıştırma yok:** İfadeler güvenli bir sözdizimiyle ayrıştırılır; Python/JS kodu çalıştırılmaz (`eval()` kullanılmaz). Bilinmeyen adlar hata verir, sisteminize zarar veremez.
- **Veriler sizde:** Oturum yalnızca tarayıcınızın `localStorage` alanında durur. Tarayıcı verilerini temizleyerek tamamen silebilirsiniz.
- **Lisans:** Proje CC0 1.0 (kamu malı) lisanslıdır; ücretsiz ve kısıtlamasız kullanabilirsiniz.

---

## 14. Bilinen Sınırlar (Web Sürümü)

Web sürümü, Python motorunun tarayıcı portudur. Aşağıdakiler **web sürümünde yoktur** (Python/CLI sürümünde vardır, bkz. §15):

| Özellik | Web sürümü | Python/CLI |
|---|---|---|
| Temel ifadeler, fonksiyonlar, değişkenler | ✅ | ✅ |
| Büyük tam sayılar (BigInt, örn. `171!`) | ✅ | ✅ (Decimal ile) |
| Ondalık hassasiyet ayarı (`--precision`, 2–1000 basamak) | ❌ (binary64 + BigInt) | ✅ |
| Karmaşık sayılar (`i`, `--complex`) | ❌ | ✅ |
| Sembolik CAS, denklem çözme (`x+1=0`), türev/integral | ❌ | ✅ (`--cas`, `--solve` vb.) |
| Birim dönüşümü (`--convert km m`) | ❌ (boyut kısaltmaları var) | ✅ |
| Toplu/JSON/batch mod, config/session dosyası | ❌ (`localStorage` var) | ✅ |
| Çevrimdışı araçlar (kredi, BMI, tarih vb.) | ❌ | ✅ (`calculator-tools`) |
| LaTeX girişi, matris, tarih literali, `?` raporu | ❌ | ✅ |

**Diğer sınırlar:**

- İfade en fazla **100.000 karakter** olabilir.
- `factorial` en fazla `10000!` hesaplar.
- Çok büyük/küçük sonuçlar taşma hatası verir (örn. `1e308 * 10`). Python sürümünde bunlar Decimal yedeğiyle hesaplanır.
- Ondalık ayırıcı yalnızca `.`'dir; binlik ayırıcı desteklenmez (`1000` yazın, `1.000` değil — `1.000` = `1` sayılır).
- Fonksiyon argümanları `,` veya `;` ile ayrılır.

---

## 15. Python / CLI Sürümündeki Ekstralar (Özet)

Web sürümünü beğendiyseniz, aynı motorun Python sürümü çok daha fazlasını sunar. Kurulum: `python -m pip install .` (Python 3.10+), sonra `calculator` komutu.

| Özellik | Komut / Örnek |
|---|---|
| Tek ifade | `calculator -e "2 + 3 * 4"` → `Sonuç: 14` |
| Toplu işlem | `calculator expressions.txt` veya `calculator - < expressions.txt` |
| JSON çıktı | `calculator --json -e "0.1 + 0.2"` |
| Ondalık hassasiyet | `calculator --precision 50 -e "1/3"` |
| Derece modu | `calculator --angle-unit degrees -e "sin(30)"` |
| Karmaşık sayılar | `calculator --complex -e "(1+2i)^2"` → `-3+4i` |
| Denklem çözme | `calculator -e "x + 1 = 0"` → `[-1]`; `x^2 + 1 = 0` → `[i, -i]` |
| Sembolik CAS | `calculator --cas`, `--simplify`, `--differentiate`, `--integrate`, `--factor`, `--expand`, `--limit`, `--series`, `--analyze`, `--latex` |
| Birim dönüşümü | `calculator --convert km m -e "1.5"` → `2000` |
| Oturum dosyası | `calculator --session-file session.json` |
| Çevrimdışı araçlar | `calculator-tools loan 250000 6.25 360`, `calculator-tools bmi 70 1.75`, `calculator-tools subnet 192.168.1.42/24` vb. (18 araç: kredi, bileşik faiz, basit faiz, KDV, indirim, bahşiş, BMI, kalori, yaş, gün farkı, süre, tarih ekleme, daire, üçgen, yakıt, subnet, şifre, rastgele sayı) |

Detaylar için kök dizindeki `README.md` ve `docs/api_examples.md` dosyalarına bakın.

---

## 16. Sık Sorulan Sorular

**S1: İnternet olmadan kullanabilir miyim?**
Evet. Sayfa bir kez yüklendikten sonra hesaplamalar tamamen tarayıcınızda yapılır; internet gerekmez. (Sayfayı ilk yüklemek için bağlantı gerekir.)

**S2: Verilerim bir yere gönderiliyor mu?**
Hayır. Sunucu yoktur, ağ isteği yapılmaz. Oturum yalnızca tarayıcınızın `localStorage` alanındadır.

**S3: Sayfayı yeniledim, değişkenlerim silindi mi?**
Hayır, silinmez. Değişkenler, geçmiş ve ayarlar otomatik saklanır. Yalnızca tarayıcı verilerini temizlerseniz sıfırlanır.

**S4: `1,5` neden hata veriyor?**
Ondalık ayırıcı yalnızca noktadır (`.`). Virgül fonksiyon argümanlarını ayırır. `1.5` yazın.

**S5: `sin(30)` neden `-0.988...` veriyor?**
Varsayılan açı birimi radyandır. Ya `DEG` moduna geçin ya da `sin(30°)` yazın.

**S6: `to_binary(5) + 1` neden hata veriyor?**
`to_binary` metin (`"0b101"`) döndürür, sayı değil. `bin2int(to_binary(5)) + 1` yazın.

**S7: `x + 1 = 0` denklemini çözebilir mi?**
Web sürümünde hayır. Denklem çözme, türev/integral ve karmaşık sayılar Python/CLI sürümündedir (§15).

**S8: Ücretsiz mi?**
Evet. Proje CC0 lisanslıdır; kurulum, kayıt veya ücret yoktur.

---

*Motor: [faridasadov77/calculator](https://github.com/faridasadov77/calculator) (CC0) · Canlı sürüm: <https://faridasadov77.github.io/calculator/>*
