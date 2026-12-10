# Umap hızlı başlangıç

## Windows için Studio v0.5.0

Studio ilk açılışta İngilizcedir. Sağ üstteki **English** menüsünden Türkçe dahil
13 arayüz dili arasından seçim yapabilirsin. Basılı haritanın etiket dilini
editör ayarlarından İngilizce veya Türkçe olarak ayrıca seçebilirsin.

Windows için Studio sürümü **0.5.0**, PyPI'deki Python paketi **0.3.0**.
Kullandığın sürümü Studio ana ekranının en altında veya Python
ortamında `umap-art --version` komutuyla görebilirsin. [PyPI paketi](https://pypi.org/project/umap-art/0.3.0/)

Windows 10/11 x64 için taşınabilir uygulamayı kullan:

1. [Windows ZIP'ini indir](https://github.com/U-C4N/Umap/releases/download/v0.5.0/UmapStudio-0.5.0-windows-x64.zip) ve **tamamını** bir klasöre çıkar.
2. İçindeki `UmapStudio` klasörünü açıp **`UmapStudio.exe`** dosyasına çift tıkla.
   Önceki sürüm açıksa üst çubuktaki **⏻** düğmesiyle kapattıktan sonra yeni EXE'yi aç.
3. Studio varsayılan tarayıcında açılır. Python kurman, terminal açman, ortam
   etkinleştirmen veya Node kurman gerekmez.

`_internal` klasörünü ve diğer yan dosyaları EXE'nin yanında tut. Taşırken bütün
`UmapStudio` klasörünü birlikte taşı. Bu uygulama ZIP'i ile harita projesinin
Studio içinden açılan `project.zip` arşivi farklı dosyalardır.

Proje, taslak ve geçmiş varsayılan olarak
`%LOCALAPPDATA%\umap-art\umap-art\studio` klasöründe saklanır; uygulama
klasörünü değiştirmek bunları silmez. Üst çubuktaki **⏻ Studio’yu kapat** düğmesi
taslağı koruyup yerel sunucuyu kapatır. Yalnız tarayıcı sekmesini kapatmak sunucuyu
durdurmaz. EXE'ye yeniden çift tıklamak açık Studio oturumunu yeniden gösterir.
Açılış hatasında Windows iletisi kayıt dosyasının yerini gösterir; kayıtlar proje
alanındaki `logs\studio.log` dosyasında tutulur ve oturum anahtarını içermez.

Python/CLI kullanımı alternatif olarak devam eder. Kaynak checkout'unda
Python 3.12–3.14 ile:

```sh
python -m pip install ".[studio]"
umap-art studio --workspace ./studio-workspace
```

**Aynı bölgeden çevrimdışı cep rehberi için** önce Kadıköy poster örneğini aç ve
önizlemeyi bekle. Projelere dönüp **Kendi haritanı oluştur → Cep rehberi** yolunu
izle. **Veri kaynağı** alanında **Kayıtlı bölge** seç, Kadıköy kaydını bul ve yeni
bir başlık gir. **Haritayı oluştur** ile ayrı bir proje açılır. Kendi duraklarını
ekleyip iki sayfalık A5 PDF ve proje ZIP'ini dışa aktarabilirsin. Çerçeve kayıtlı
alanı aşarsa merkezi düzelt veya ölçek paydasını küçült.

Tarayıcıda paketle gelen beş örnekten birini aç; başlık, tema ve noktaları düzenle.
Taslak otomatik kaydolur, **Uygula** düğmesi tek bir kayıtlı revizyon oluşturur.
Önizleme aktif sayfayı küçük PNG olarak gösterir; dışa aktarma seçilen kayıtlı
revizyonun tam PNG/SVG/PDF ve ZIP çıktısını üretir. Cep rehberinin iki yüzü ve
kamera kartları arasında revizyon oluşturmadan geçebilirsin. ZIP'i veya bütün
proje klasörünü açarak snapshot ve fotoğraflarla çevrimdışı devam edebilirsin.

Hesap ve API anahtarı gerekmez. Paketle gelen örnekler çevrimdışı çalışır; kendi
yeni bölgenin verisini indirmek internet ve çalışan veri servisleri gerektirir.
Veri edinimi başarısızsa tarifin ve taslağın korunur. Ekranda harita verisinin henüz
indirilemediği yazılır; **Harita verisini yeniden indir** ile aynı tariften tekrar
deneyebilirsin. Projeyi yeniden açınca da bu durum ve yeniden deneme düğmesi kalır.
Başarısız veri yenileme önceki kayıtlı veriyi, revizyonu ve çıktıları değiştirmez.

Varsayılan Overpass servisi bağlantı sorunu veya HTTP 502/503/504 döndürürse,
toplam zaman/veri sınırları içinde tek bir güvenilen Overpass kopyası denenebilir.
Kendi belirlediğin özel Overpass adresi bu genel kopyaya geçirilmez. Photon konum
araması ve Overture deniz verisi ayrı işlemlerdir; ürün OSM API'yi otomatik bir
harita indirme alternatifi olarak kullanmaz.

**7 Kasım 2026 geliştirme gözlemi:** ilk canlı iş ana Overpass servisinden HTTP 502
aldı. Sonraki ana servis ve güvenilen kopya denemeleri HTTP başlığı gelmeden zaman
aşımına uğradı. Photon ve OSM API HTTPS kontrolleri 200 döndü.

Aynı gün derlenmiş Windows uygulamasında özgün Kadıköy projesi için **Harita
verisini yeniden indir** seçildiğinde normal veri edinimi, worker ve çizim işlemi
**172,7 saniyede başarıyla tamamlandı**. Proje **1. revizyondan 2. revizyona** geçti;
**2.874 harita öğesi** üretildi ve tanı listesi boştu. Bu başarılı iş ana
`https://overpass-api.de/api/interpreter` adresini kullandı; kopyaya gerek kalmadı.
OSM veri zamanı `2026-11-07T13:27:21Z`, Overture sürümü `2026-10-21.0` idi ve deniz
verisi açıktı (`include_ocean=true`). Bu canlı yeniden deneme, ayrıca hazırlanan
elle kurtarma ZIP'inden bağımsızdı. Kanıt `.cache/desktop-live-retry.json` dosyasında
kayıtlıdır; bu sonuç bekleyen manuel sürüm kabullerinin tamamlandığı anlamına gelmez.

Python CLI'daki `--no-browser`, tarayıcı açmadan yerel oturum adresini yazdırır.
Studio ve MCP aynı workspace'e eşzamanlı sahip olamaz. Ayrıntılar ve Windows
paketini yeniden üretme komutları: [Studio rehberi](studio.md).

0.4.0 kararlı yayını gerçek SVG düzenleme, üç kullanıcı pilotu ve fiziksel referans
cihaz testleri tamamlanana kadar bekler. Aşağıdaki v0.3.0 kurulum ve örnekleri
önceki yayımlanan sürümün komutlarını kaydeder.

Umap, açık harita verisinden PNG, düzenlenebilir SVG ve vektör PDF üretir.
Paketle gelen örneği çevrimdışı deneyebilir, kendi bölgenin verisini çevrimiçi
alabilirsin. Hesap veya API anahtarı gerekmez.

## Kurulum ve ilk poster

Python **3.12–3.14** ile v0.3.0 paketini kur.

```sh
python -m pip install "umap-art==0.3.0"
umap-art doctor
umap-art demo
```

Komut bulunamazsa aynı Python ortamıyla `python -m umap_art` kullanabilirsin.

Kurulum Python bağımlılıklarını indirebilir; `demo` paketle gelen Kadıköy verisini
kullanır ve harita servislerine bağlanmaz. Varsayılan çıktı vintage temasında,
1:5000 ölçekte bir A4 portre posterdir.
Komut PNG önizlemelerinin, SVG/PDF'lerin, tarifin ve proje klasörünün yolunu gösterir.
Sonuçlar `outputs` altında her işlem için ayrı klasöre yazılır.

Önce bir PNG aç. Ardından SVG'yi vektör düzenleyicine al: tekil bina ve yol çizgileri,
katman grupları ve metinler düzenlenebilir. Yazı için teslim edilen Space Grotesk
fontunu kur; teslim paketi bu fontun lisansını da taşır.

## v0.3.0 ile cep rehberi ve Aynı Kadraj

Beş düzeni de varsayılan ayarlarla 4K PNG olarak alabilirsin. A5 kart
2706 × 3840 piksel, A4 poster 2715 × 3840 pikseldir. PDF ve SVG gerçek baskı
ölçüsünü korur. Hazır saha kartını `umap-art demo --preset field-cards` ile
deneyebilirsin. Karttaki mimari örnek, ImageGen ile üretilmiş temsili bir görseldir.

`umap-art demo --preset pocket` komutu, ön yüzünde harita ve arka yüzünde
numaralı duraklarla kısa notların bulunduğu `pocket-guide.pdf` dosyasını üretir.
Yazdırırken A5, gerçek boyut ve uzun kenardan çift taraflı çevirme seçeneklerini kullan.

Kendi durakların için UTF-8 kodlamalı, virgülle ayrılmış bir CSV hazırla.
İlk üç sütun zorunlu. Saha kartı için her satıra gerçek kuzeyden saat yönünde
çekim açısını (0 dahil, 360 hariç) ve kendi referans fotoğrafını ekle.
Fotoğraf yolları CSV'nin bulunduğu klasöre göredir.

```csv
ad,enlem,boylam,yön,fotoğraf,not
Sokak köşesi,40.9850,29.0250,75,kose.jpg,Kapı eşiğini kadrajın solunda tut.
```

```sh
umap-art demo --preset pocket --places-csv duraklar.csv
umap-art demo --preset field-cards --places-csv duraklar.csv
```

İlk komut listedeki 12 durağa kadar bir rehber oluşturur. İkinci komut her durak
için bir A5 sayfa üretip hepsini `field-cards.pdf` içinde toplar. Her kartta
konum, yön oku, çekim açısı, referans fotoğrafı ve varsa saha notu bulunur.
Fotoğraflar proje ZIP'ine de eklenir. Kendi bölgen için aynı CSV'yi
`umap-art render tarif.json --places-csv duraklar.csv` ile kullanabilirsin.

## Bir semt, üç anlatı

```sh
umap-art demo --preset guide --output outputs
umap-art demo --preset atlas --output outputs
umap-art demo --theme neon --output outputs
```

Rehber blueprint, atlas architectural, poster vintage temasıyla başlar;
`--theme` temayı değiştirir. Atlas dolu-boş, yollar, yeşil alanlar ve su için
dört ayrı A4 portre sayfa üretir; hepsi 1:5000 ölçektedir.
Üç örnek de aynı kayıtlı veriyi kullanır. Poster ve rehberdeki üç nokta örnek kullanıcı
seçimleridir; doğrulanmış işletme veya yürüyüş rotası değildir. Atlasın harita alanı
daha uzundur: aynı veri ve ölçek, bütün düzenlerin aynı kadrajı gösterdiği anlamına
gelmez. Veriler 12 Ekim 2026'da alınmıştır; güncel saha ölçümü değildir.

![Aynı Kadıköy verisinden mimari set, rehber ve poster](release-showcase.png)

Her çalıştırma kendi PNG, SVG, PDF, `recipe.json`, `snapshot.json`, kaynak bilgileri
ve `project.zip` dosyasını üretir. Önceki çıktılar korunur. Kurulu pakette bu demo
örnekleri bulunur; ayrı bir örnek dosyası indirmek gerekmez.

Kendi bölgeni çizmek için aşağıdaki konum akışını ve [Python örneğini](../README.md#create-a-poster-in-python)
kullan. İlk veri edinimi çevrimiçidir ve ortak servislerin hızına bağlıdır.

## Konum seçimi

```sh
umap-art locations "Kadıköy, İstanbul"
```

Sonuçlardan doğru ülke/il/ilçeyi seç ve `center` değerini tarife koy. Koordinat
sırası **boylam, enlem**; bbox sırası **batı, güney, doğu, kuzey**.

`area.center` ile `scale_denominator: 5000` kullanırsan kâğıt değişince kapsanan
alan değişir. `area.bbox` kullanırsan alan kâğıda sığdırılır ve ölçek hesaplanır.
Yer adı seçmek bütün ilçenin idari sınırını seçmek anlamına gelmez.

## Mimari görünüm seti

```sh
umap-art demo --preset atlas --output outputs
```

Aynı merkez ve ölçekte dolu-boş, yollar, yeşil alanlar ve su için dört ayrı sayfa
üretilir. Analiz görünümleri varsayılan `classic` düzenini kullanır.

## Kendi posterini oluşturma

[Depodaki tarifleri](../examples) indirip kendi bilgilerinle düzenleyebilir veya
[Python örneğiyle](../README.md#create-a-poster-in-python) başlayabilirsin.
Aşağıdaki komutlar depo kökünden çalışır; PyPI kurulumu bu dosyaları çalışma
klasörüne kopyalamaz:

```sh
umap-art render examples/kadikoy-poster.json --output outputs
umap-art render examples/kadikoy-guide.json --output outputs
umap-art styles
```

Altı tema: `architectural`, `city_poster`, `minimal`, `blueprint`, `vintage`, `neon`.
`page.layout="poster"` başlığı haritanın altında ortalar; `guide` üstte gösterir.
İkisi de `views=["general"]` ile kullanılır ve altta iki sütunlu mekân listesi sunar.
[Tema galerisi ve ayrıntılar](posters.md).

Tarifin `places` listesine en fazla 12 nesne ekle: `id`, `label` ve
`coordinates: [boylam, enlem]`. Örnek tariflerdeki noktalar gösterim amaçlıdır;
gerçek işletme önerileri değildir. Kendi seçtiğin koordinatlarla değiştir.
Numaralar liste sırasından gelir; `id` değerini aynı mekân için koru.

`style.ink` yazı rengini, `style.accent` işaret rengini, `page.title_size_pt` ve
`page.subtitle_size_pt` yazı boyutlarını ayarlar. Liste bandı boşken de sabittir;
nokta ekleyip çıkarmak harita alanını değiştirmez. Yazı taşarsa kısalt veya boyutunu
ayarla; metin otomatik kesilmez. Harita dışındaki konum hata, çakışan işaret uyarı verir.

v0.2 eski tarifleri okur. Yeni alanları taşıyan tarifleri açmak için v0.2 gerekir;
tarif şema numarası `1` olarak kalır.

## Kaydetme ve yeniden üretim

Her sonuç klasöründeki `recipe.json`, yanındaki `snapshot.json` dosyasına bağlanır.
Bu tarifi yeniden çizmek internet gerektirmez. Klasörün tamamını veya `project.zip`
arşivini sakla. Tarif dosyasını tek başına taşıma.

Renk değişikliği için kayıtlı tarifin `style.layers` alanını düzenleyip tekrar
`umap-art render` çalıştır. Yeni harita verisi almak için aynı tarif üzerinde
`umap-art refresh` kullan; başarısız yenileme eski dosyaları değiştirmez.
MCP'de kapsamı büyüten sayfa değişikliği için `refresh_map_data` aracına mevcut
`base_revision` ile `changes` gönder. Başarılı yenileme tek bir yeni revizyon üretir.

## MCP

```sh
python -m pip install "umap-art[mcp]==0.3.0"
umap-art mcp --workspace ./map-workspace
```

MCP istemcisine bu komutu, mutlak workspace yoluyla tanıt. İstemci harita oluşturup
iş kimliğini sorgulayabilir; yalnız yolların rengini değiştirebilir; revizyonları
geri yükleyebilir ve çıktıları alabilir. Sunucunun kendi model API anahtarına
ihtiyacı yoktur.

## Çıktıyı düzenleme

SVG öğeleri katman grupları ve nesne kimlikleri taşır. Metin düzenlemek için
teslim paketindeki Space Grotesk yazı tiplerini düzenleyici ortamına kur. Ek karakterler için pakette DejaVu Sans da bulunur. Fonta bağlı
kalmamak için `page.text_mode` değerini `outline` yap; bu modda harfler yola dönüşür.

Harita verisindeki eksiklikleri gerçek dünyada yapı veya yol yokluğu olarak
yorumlama. Kaynak tarihleri ve tanılar `manifest.json` içindedir. Kaynak atıflarını
paylaşılan çıktılarda koru.

## Geliştiriciler için kaynaktan kurulum

```sh
git clone https://github.com/U-C4N/Umap.git
cd Umap
python -m pip install ".[mcp]"
umap-art demo
```

MCP gerekmiyorsa `python -m pip install .` yeterlidir. Testler ve gösteri üretimi
için [geliştirme yönergesini](../README.md#development-and-verification) izle.
