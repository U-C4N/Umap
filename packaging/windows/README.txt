UMAP STUDIO — WINDOWS 10 / 11, 64 BIT

KULLANIM
1. ZIP dosyasinin tamamini bir klasore cikart.
2. UmapStudio.exe dosyasina cift tikla. Studio varsayilan tarayicinda acilir.
3. Python, terminal veya sanal ortam kurmana gerek yoktur.

UmapStudio.exe dosyasini _internal klasorunden ayirma. Uygulamayi tasirken
UmapStudio klasorunun tamamini tasi. README ve lisans dosyalarini koru.

Projelerin kullanici veri klasorunde saklanir:
%LOCALAPPDATA%\umap-art\umap-art\studio (platformdirs tarafindan belirlenir).
Kesin klasor, calisan uygulamanin logs\studio.log dosyasinin yanindadir.
Uygulama klasorunu yenilemek projelerini silmez.

Uygulama zaten aciksa EXE'ye tekrar cift tiklamak mevcut Studio'yu yeniden acar.
Ornek Kadikoy projeleri ve kayitli projeler ag olmadan calisir. Yeni bir bolgenin
verisi ve konum aramasi yalnizca istedigin zaman acik veri servislerine baglanir.

Acilis hatasi olursa Windows iletisi kayit dosyasinin yerini gosterir.
Kayitlar studio\logs\studio.log dosyasinda sinirli boyutla donusturulur;
oturum baglantisindaki gizli anahtar kayitlara yazilmaz.

PORTABLE USE
To create a second map offline, open a bundled example or import a map project.
In a new project, choose Saved region under Map data, then select the saved
area, layout and title. In Turkish the source option is "Kayitli bolge".

Extract the entire ZIP, then double-click UmapStudio.exe. No Python installation,
terminal activation or npm is required. Keep _internal beside the executable.
Your projects live in your Windows user-data folder, outside this application
directory. Replacing the app does not remove your projects. Double-click again
to reopen an already running instance.

This is a local browser application. Opening it does not check for updates or
contact map providers. Bundled examples work offline; creating a new area uses
public data services only when explicitly requested.

BUILD AND VERIFICATION
build-manifest.json lists bundled file hashes and build versions.
self-test.json records real frozen-worker rendering of five offline presets,
the pocket reverse, and full PNG/SVG/PDF/portable ZIP export. Automated evidence
does not replace release manual acceptance.

Source: https://github.com/U-C4N/Umap
Software: MIT. Map data, fonts and third-party dependencies keep their respective
licenses. Geographic attribution and font notices travel with exported projects.
