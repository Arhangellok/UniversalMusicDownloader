import json, os, re, sys, time, urllib.parse, urllib.request, zipfile, shutil, subprocess
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QFont, QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QListWidget, QListWidgetItem, QStackedWidget, QFrame,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox, QProgressBar,
    QComboBox, QCheckBox, QTabWidget, QAbstractItemView, QSplitter)

APP = "Universal Music Studio"
HOME = Path.home() / "Music" / "UniversalLibrary"
PLAYLISTS = HOME / "Playlists"
DEE = "https://api.deezer.com/search/track"
ITUNES = "https://itunes.apple.com/search"
MB = "https://musicbrainz.org/ws/2/recording/"
AUDIUS = "https://api.audius.co/v1/tracks/search"
IA = "https://archive.org/advancedsearch.php"

def clean(v):
    return re.sub(r"\s+", " ", str(v or "")).strip()

def norm(v):
    return re.sub(r"[^a-z0-9а-яё]+", " ", clean(v).lower()).strip()

def request_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent":"UniversalMusicStudio/4.0 (desktop app)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

def relevance(q, title, artist=""):
    q, t, a = norm(q), norm(title), norm(artist)
    full = (t + " " + a).strip()
    if q == t or q == full: return 1000
    if q and q in full: return 850
    words = [w for w in q.split() if len(w)>1]
    return int(700 * sum(w in full.split() for w in words) / max(1,len(words)))

class SearchWorker(QThread):
    done = Signal(list, list)
    def __init__(self, query):
        super().__init__(); self.query=query
    def run(self):
        q=self.query; out=[]; errors=[]
        try:
            d=request_json(DEE+"?"+urllib.parse.urlencode({"q":q,"limit":35}))
            for x in d.get("data",[]):
                title=clean(x.get("title")); artist=clean((x.get("artist") or {}).get("name"))
                out.append(dict(title=title,artist=artist,album=clean((x.get("album") or {}).get("title")),
                    source="Deezer",cover=(x.get("album") or {}).get("cover_medium",""),
                    popularity=int(x.get("rank") or 0),url=x.get("link",""),kind="catalog",download=False,
                    score=relevance(q,title,artist)))
        except Exception as e: errors.append("Deezer: "+str(e)[:100])
        try:
            d=request_json(ITUNES+"?"+urllib.parse.urlencode({"term":q,"entity":"song","limit":35,"country":"de"}))
            for x in d.get("results",[]):
                title=clean(x.get("trackName")); artist=clean(x.get("artistName"))
                if title: out.append(dict(title=title,artist=artist,album=clean(x.get("collectionName")),
                    source="Apple Music",cover=x.get("artworkUrl100",""),popularity=0,
                    url=x.get("trackViewUrl",""),kind="catalog",download=False,score=relevance(q,title,artist)))
        except Exception as e: errors.append("Apple: "+str(e)[:100])
        try:
            d=request_json(MB+"?"+urllib.parse.urlencode({"query":q,"fmt":"json","limit":25}),timeout=25)
            for x in d.get("recordings",[]):
                title=clean(x.get("title")); credits=x.get("artist-credit") or []
                artist="".join(clean((c.get("artist") or {}).get("name"))+clean(c.get("joinphrase")) for c in credits if isinstance(c,dict))
                if title: out.append(dict(title=title,artist=artist,album="",source="MusicBrainz",cover="",
                    popularity=int(x.get("score") or 0),url="https://musicbrainz.org/recording/"+x.get("id",""),
                    kind="catalog",download=False,score=relevance(q,title,artist)+int(x.get("score") or 0)/10))
        except Exception as e: errors.append("MusicBrainz: "+str(e)[:100])
        try:
            d=request_json(AUDIUS+"?"+urllib.parse.urlencode({"query":q,"limit":35,"sort_method":"popular","only_downloadable":"true"}))
            for x in d.get("data",[]):
                title=clean(x.get("title")); artist=clean((x.get("user") or {}).get("name"))
                tid=str(x.get("id") or "")
                if title: out.append(dict(title=title,artist=artist,album="",source="Audius",
                    cover=(x.get("user") or {}).get("profile_picture",""),popularity=int(x.get("play_count") or 0),
                    url="https://audius.co"+str(x.get("permalink","")),kind="audius",download=True,
                    download_url="https://api.audius.co/v1/tracks/"+urllib.parse.quote(tid,safe="")+"/download",
                    score=relevance(q,title,artist)))
        except Exception as e: errors.append("Audius: "+str(e)[:100])
        try:
            params=urllib.parse.urlencode({"q":'mediatype:audio AND "'+q.replace('"',' ')+'"',
                "fl[]":["identifier","title","creator","downloads"],"rows":25,"output":"json"},doseq=True)
            d=request_json(IA+"?"+params,timeout=25)
            for x in d.get("response",{}).get("docs",[]):
                title=clean(x.get("title")); artist=x.get("creator","")
                if isinstance(artist,list): artist=", ".join(artist[:2])
                ident=clean(x.get("identifier"))
                out.append(dict(title=title or ident,artist=clean(artist),album="",source="Internet Archive",
                    cover="",popularity=int(x.get("downloads") or 0),url="https://archive.org/details/"+ident,
                    kind="archive",download=True,identifier=ident,score=relevance(q,title,artist)))
        except Exception as e: errors.append("Internet Archive: "+str(e)[:100])
        dedup={}
        for x in out:
            key=(x["source"],norm(x["title"]),norm(x["artist"]))
            if key not in dedup or x["score"]>dedup[key]["score"]: dedup[key]=x
        result=list(dedup.values())
        result.sort(key=lambda x:(x["score"],x["popularity"]),reverse=True)
        self.done.emit(result,errors)

class FileDownloadWorker(QThread):
    finished_file = Signal(int, str)
    def __init__(self, url, path, row):
        super().__init__(); self.url=url; self.path=path; self.row=row
    def run(self):
        try:
            req=urllib.request.Request(self.url,headers={"User-Agent":"UniversalMusicStudio/4.0"})
            with urllib.request.urlopen(req,timeout=180) as res, open(self.path,"wb") as out:
                shutil.copyfileobj(res,out)
            self.finished_file.emit(self.row,"Готово")
        except Exception as e:
            self.finished_file.emit(self.row,"Ошибка: "+str(e)[:90])

class TorrentPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.session=None; self.handles=[]; self.extracted=set()
        v=QVBoxLayout(self); v.setContentsMargins(0,0,0,0); v.setSpacing(14)
        title=QLabel("Торрент-загрузки"); title.setObjectName("pageTitle"); v.addWidget(title)
        desc=QLabel("Добавляй magnet-ссылки или .torrent-файлы для раздач, которые имеешь право скачивать.")
        desc.setObjectName("muted"); v.addWidget(desc)
        row=QHBoxLayout(); self.link=QLineEdit(); self.link.setPlaceholderText("Вставь magnet-ссылку…")
        add=QPushButton("Добавить magnet"); add.setObjectName("primary"); add.clicked.connect(self.add_magnet)
        file=QPushButton("Открыть .torrent"); file.clicked.connect(self.open_torrent)
        row.addWidget(self.link,1); row.addWidget(add); row.addWidget(file); v.addLayout(row)
        self.table=QTableWidget(0,5); self.table.setHorizontalHeaderLabels(["Раздача","Состояние","Прогресс","Скорость","Пиры"])
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
        for i in range(1,5): self.table.horizontalHeader().setSectionResizeMode(i,QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows); v.addWidget(self.table,1)
        actions=QHBoxLayout()
        pause=QPushButton("Пауза"); pause.clicked.connect(lambda:self.control(True))
        resume=QPushButton("Продолжить"); resume.clicked.connect(lambda:self.control(False))
        remove=QPushButton("Удалить из списка"); remove.clicked.connect(self.remove)
        actions.addWidget(pause); actions.addWidget(resume); actions.addWidget(remove); actions.addStretch()
        v.addLayout(actions)
        self.timer=QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(1200)
        try:
            import libtorrent as lt
            self.lt=lt; self.session=lt.session({"listen_interfaces":"0.0.0.0:6881"})
        except Exception:
            self.lt=None
    def add_magnet(self):
        link=self.link.text().strip()
        if not link.startswith("magnet:?"): QMessageBox.warning(self,"Magnet","Проверь magnet-ссылку."); return
        self.add(link); self.link.clear()
    def open_torrent(self):
        p,_=QFileDialog.getOpenFileName(self,"Открыть торрент","","Torrent (*.torrent)")
        if p: self.add(p)
    def add(self, source):
        if not self.lt:
            QMessageBox.warning(self,"Торрент-движок","В этой сборке не найден libtorrent. Проверь установку или пересобери приложение с зависимостями."); return
        try:
            save=str(HOME/"Torrents"); Path(save).mkdir(parents=True,exist_ok=True)
            if source.startswith("magnet:"): h=self.lt.add_magnet_uri(self.session,source,{"save_path":save})
            else: h=self.session.add_torrent({"ti":self.lt.torrent_info(source),"save_path":save})
            self.handles.append(h); self.table.insertRow(self.table.rowCount())
            self.table.setItem(self.table.rowCount()-1,0,QTableWidgetItem("Получение метаданных…"))
        except Exception as e: QMessageBox.critical(self,"Ошибка торрента",str(e))
    def selected(self):
        r=self.table.currentRow()
        return self.handles[r] if 0<=r<len(self.handles) else None
    def control(self,pause):
        h=self.selected()
        if h: h.pause() if pause else h.resume()
    def remove(self):
        r=self.table.currentRow()
        if 0<=r<len(self.handles):
            try:self.session.remove_torrent(self.handles[r])
            except:pass
            self.handles.pop(r); self.table.removeRow(r)
    def extract_archives(self, folder):
        if not folder.exists(): return
        try:
            import py7zr
        except Exception:
            py7zr = None
        for archive in list(folder.rglob("*")):
            if not archive.is_file(): continue
            try:
                if archive.suffix.lower() == ".zip":
                    with zipfile.ZipFile(archive) as z: z.extractall(archive.parent)
                elif archive.suffix.lower() == ".7z" and py7zr:
                    with py7zr.SevenZipFile(archive, mode="r") as z: z.extractall(path=archive.parent)
            except Exception:
                pass
    def refresh(self):
        if not self.lt:return
        for i,h in enumerate(self.handles):
            try:
                s=h.status(); self.table.item(i,0).setText(clean(s.name) or "Торрент")
                self.table.setItem(i,1,QTableWidgetItem(str(s.state)))
                self.table.setItem(i,2,QTableWidgetItem(f"{s.progress*100:.1f}%"))
                self.table.setItem(i,3,QTableWidgetItem(f"{s.download_rate/1024:.0f} KB/s"))
                self.table.setItem(i,4,QTableWidgetItem(str(s.num_peers)))
                if s.progress >= 0.999 and i not in self.extracted:
                    self.extracted.add(i)
                    self.extract_archives(Path(s.save_path) / clean(s.name))
            except:pass

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle(APP); self.resize(1440,900); self.setMinimumSize(1120,720)
        HOME.mkdir(parents=True,exist_ok=True); PLAYLISTS.mkdir(parents=True,exist_ok=True)
        self.results=[]; self.worker=None; self.download_workers=[]
        root=QWidget(); self.setCentralWidget(root); outer=QHBoxLayout(root); outer.setContentsMargins(18,18,18,18); outer.setSpacing(18)
        side=QFrame(); side.setObjectName("sidebar"); side.setFixedWidth(235); sv=QVBoxLayout(side); sv.setContentsMargins(16,18,16,16)
        brand=QLabel("♫  UNIVERSAL\n      MUSIC STUDIO"); brand.setObjectName("brand"); sv.addWidget(brand)
        sv.addSpacing(25); navtitle=QLabel("WORKSPACE"); navtitle.setObjectName("eyebrow"); sv.addWidget(navtitle)
        self.nav=[]
        for label in ["Поиск музыки","Загрузки","Торренты","Плейлисты"]:
            b=QPushButton(label); b.setCheckable(True); b.setObjectName("nav"); b.clicked.connect(lambda checked=False,l=label:self.navigate(l))
            sv.addWidget(b); self.nav.append(b)
        sv.addStretch()
        src=QLabel("ИСТОЧНИКИ\n\n● Deezer\n● Apple Music\n● MusicBrainz\n● Audius\n● Internet Archive")
        src.setObjectName("sourcebox"); sv.addWidget(src)
        outer.addWidget(side)
        self.pages=QStackedWidget(); outer.addWidget(self.pages,1)
        self.search_page=self.make_search(); self.pages.addWidget(self.search_page)
        self.download_page=self.make_downloads(); self.pages.addWidget(self.download_page)
        self.torrents=TorrentPanel(); self.pages.addWidget(self.torrents)
        self.playlist_page=self.make_playlists(); self.pages.addWidget(self.playlist_page)
        self.navigate("Поиск музыки")
        self.setStyleSheet("""
        QWidget{background:#0b0e16;color:#edf0f8;font-family:'Segoe UI';font-size:10pt}
        #sidebar{background:#121827;border:1px solid #222d42;border-radius:16px}
        #brand{font-size:18pt;font-weight:800;color:#fff;padding:6px}
        #eyebrow{color:#7d8aa4;font-size:8pt;font-weight:700;padding:5px}
        #nav{background:transparent;text-align:left;padding:13px;border:0;border-radius:9px;color:#aab5ca;font-weight:600}
        #nav:hover{background:#202a40;color:white} #nav:checked{background:#6653db;color:white}
        #sourcebox{background:#192338;border:1px solid #283653;border-radius:12px;padding:14px;color:#a9b5cb}
        #pageTitle{font-size:26pt;font-weight:800;color:#fff}
        #muted{color:#8996ad}
        QLineEdit,QComboBox{background:#1b2435;border:1px solid #2a3852;border-radius:9px;padding:12px;color:#fff}
        QPushButton{background:#202b40;border:0;border-radius:9px;padding:11px 15px;color:#edf0f8;font-weight:600}
        QPushButton:hover{background:#303e59}
        QPushButton#primary{background:#715cf0;color:white}
        QPushButton#primary:hover{background:#846fff}
        QTableWidget{background:#121a29;border:1px solid #26334b;border-radius:12px;gridline-color:#202b40;selection-background-color:#5142ad}
        QHeaderView::section{background:#1b2639;color:#9eabc2;border:0;padding:12px;font-size:8pt;font-weight:700}
        QProgressBar{background:#202b40;border:0;border-radius:5px;height:7px;text-align:center}
        QProgressBar::chunk{background:#7c68ff;border-radius:5px}
        """)
    def navigate(self,label):
        names=["Поиск музыки","Загрузки","Торренты","Плейлисты"]
        self.pages.setCurrentIndex(names.index(label))
        for b in self.nav:b.setChecked(b.text()==label)
    def make_search(self):
        w=QWidget(); v=QVBoxLayout(w); v.setContentsMargins(10,8,10,8); v.setSpacing(14)
        v.addWidget(QLabel("Твоя музыка. Без лишних движений.",objectName="pageTitle"))
        v.addWidget(QLabel("Поиск по музыкальным каталогам с приоритетом точных совпадений.",objectName="muted"))
        row=QHBoxLayout(); self.query=QLineEdit(); self.query.setPlaceholderText("Например: Drake — God's Plan")
        self.query.returnPressed.connect(self.search); go=QPushButton("Найти музыку  →"); go.setObjectName("primary"); go.clicked.connect(self.search)
        row.addWidget(self.query,1); row.addWidget(go); v.addLayout(row)
        filters=QHBoxLayout(); self.downloadable=QCheckBox("Только прямые загрузки"); self.downloadable.setChecked(False)
        self.sort=QComboBox(); self.sort.addItems(["Сначала точные совпадения","Сначала популярные"])
        filters.addWidget(self.downloadable); filters.addStretch(); filters.addWidget(QLabel("Сортировка")); filters.addWidget(self.sort); v.addLayout(filters)
        self.count=QLabel("Готов к поиску"); self.count.setObjectName("muted"); v.addWidget(self.count)
        self.table=QTableWidget(0,5); self.table.setHorizontalHeaderLabels(["ТРЕК / АЛЬБОМ","ИСПОЛНИТЕЛЬ","ИСТОЧНИК","ПОПУЛЯРНОСТЬ","ДОСТУП"])
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch); self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        for i in range(2,5):self.table.horizontalHeader().setSectionResizeMode(i,QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows); self.table.setSelectionMode(QAbstractItemView.ExtendedSelection); v.addWidget(self.table,1)
        actions=QHBoxLayout(); dl=QPushButton("↓  Скачать выбранное"); dl.setObjectName("primary"); dl.clicked.connect(self.download_selected)
        add=QPushButton("＋  В плейлист"); add.clicked.connect(self.add_playlist)
        openb=QPushButton("Открыть страницу"); openb.clicked.connect(self.open_selected)
        actions.addWidget(dl); actions.addWidget(add); actions.addWidget(openb); actions.addStretch(); v.addLayout(actions)
        return w
    def make_downloads(self):
        w=QWidget(); v=QVBoxLayout(w); v.addWidget(QLabel("Очередь загрузок",objectName="pageTitle"))
        v.addWidget(QLabel("Файлы, которые загружены или ожидают загрузки.",objectName="muted"))
        self.downloads=QTableWidget(0,3); self.downloads.setHorizontalHeaderLabels(["ФАЙЛ","ИСТОЧНИК","СТАТУС"]); self.downloads.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch); v.addWidget(self.downloads,1); return w
    def make_playlists(self):
        w=QWidget(); v=QVBoxLayout(w); v.addWidget(QLabel("Твои плейлисты",objectName="pageTitle"))
        self.pl_name=QLineEdit(); self.pl_name.setPlaceholderText("Название нового плейлиста")
        b=QPushButton("Создать плейлист"); b.clicked.connect(self.create_playlist); v.addWidget(self.pl_name); v.addWidget(b)
        self.pl_list=QListWidget(); v.addWidget(self.pl_list,1); self.refresh_playlists(); return w
    def search(self):
        q=self.query.text().strip()
        if not q:return
        self.count.setText("Ищем в пяти каталогах…")
        self.worker=SearchWorker(q); self.worker.done.connect(self.show_results); self.worker.start()
    def show_results(self,items,errors):
        if self.downloadable.isChecked():items=[x for x in items if x["download"]]
        if self.sort.currentIndex()==1:items.sort(key=lambda x:x["popularity"],reverse=True)
        self.results=items; self.table.setRowCount(len(items))
        for r,x in enumerate(items):
            vals=[x["title"],x["artist"],x["source"],f'{x["popularity"]:,}' if x["popularity"] else "—","Можно скачать" if x["download"] else "Каталог"]
            for c,val in enumerate(vals):self.table.setItem(r,c,QTableWidgetItem(str(val)))
        self.count.setText(f"Найдено: {len(items)}"+(" · "+ " | ".join(errors) if errors else ""))
    def selected(self):
        return sorted({i.row() for i in self.table.selectedIndexes()})
    def open_selected(self):
        rows=self.selected()
        if rows and self.results[rows[0]].get("url"):QDesktopServices.openUrl(QUrl(self.results[rows[0]]["url"]))
    def download_selected(self):
        rows=self.selected()
        if not rows:return
        for r in rows:
            x=self.results[r]
            if x["kind"]=="audius": self.direct_download(x["download_url"],x["artist"]+" - "+x["title"],"Audius")
            elif x["kind"]=="archive": self.archive_download(x)
        self.navigate("Загрузки")
    def safe_name(self,s):
        return re.sub(r'[<>:"/\\|?*]','_',clean(s))[:180] or "audio"
    def direct_download(self,url,name,source):
        row=self.downloads.rowCount(); self.downloads.insertRow(row)
        self.downloads.setItem(row,0,QTableWidgetItem(name)); self.downloads.setItem(row,1,QTableWidgetItem(source)); self.downloads.setItem(row,2,QTableWidgetItem("В очереди…"))
        ext=Path(urllib.parse.urlparse(url).path).suffix or ".mp3"
        worker=FileDownloadWorker(url,HOME/(self.safe_name(name)+ext),row)
        worker.finished_file.connect(lambda r,status:self.downloads.setItem(r,2,QTableWidgetItem(status)))
        self.download_workers.append(worker); worker.start()
    def archive_download(self,x):
        self.downloads.insertRow(self.downloads.rowCount()); row=self.downloads.rowCount()-1
        self.downloads.setItem(row,0,QTableWidgetItem(x["title"])); self.downloads.setItem(row,1,QTableWidgetItem("Internet Archive")); self.downloads.setItem(row,2,QTableWidgetItem("Открой страницу и проверь доступность файла"))
    def refresh_playlists(self):
        if hasattr(self,"pl_list"):
            self.pl_list.clear()
            for p in sorted(PLAYLISTS.glob("*.json")):self.pl_list.addItem(p.stem)
    def create_playlist(self):
        name=self.safe_name(self.pl_name.text())
        if name: (PLAYLISTS/(name+".json")).write_text("[]",encoding="utf-8"); self.refresh_playlists(); self.pl_name.clear()
    def add_playlist(self):
        rows=self.selected()
        if not rows:return
        names=[p.stem for p in PLAYLISTS.glob("*.json")]
        if not names:QMessageBox.information(self,"Плейлист","Сначала создай плейлист во вкладке «Плейлисты».");return
        name=names[0]; p=PLAYLISTS/(name+".json")
        try:data=json.loads(p.read_text(encoding="utf-8"))
        except:data=[]
        data.extend(self.results[r] for r in rows)
        p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        QMessageBox.information(self,"Плейлист",f"Добавлено в «{name}».")

def main():
    app=QApplication(sys.argv); app.setFont(QFont("Segoe UI",10)); w=MainWindow(); w.show(); sys.exit(app.exec())
if __name__=="__main__":main()
