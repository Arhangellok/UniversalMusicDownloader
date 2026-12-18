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


class ArchiveDownloadWorker(QThread):
    finished_file = Signal(int, str)
    def __init__(self,item,row,destination):
        super().__init__(); self.item=item; self.row=row; self.destination=destination
    def run(self):
        try:
            ident=self.item["identifier"]
            meta=request_json("https://archive.org/metadata/"+urllib.parse.quote(ident),timeout=30)
            license_url=clean((meta.get("metadata") or {}).get("licenseurl")).lower()
            rights=clean((meta.get("metadata") or {}).get("rights")).lower()
            if not ("creativecommons.org" in license_url or "publicdomain" in license_url or "public domain" in rights):
                raise ValueError("У записи не подтверждена лицензия Creative Commons / Public Domain")
            files=meta.get("files",[])
            candidates=[]
            for f in files:
                name=clean(f.get("name")); low=name.lower()
                if not name or f.get("private")=="true":continue
                if low.endswith((".mp3",".ogg",".flac",".wav",".m4a")):
                    candidates.append((int(f.get("size") or 0),name))
            if not candidates:raise ValueError("На странице нет доступного аудиофайла")
            candidates.sort(reverse=True)
            size,name=candidates[0]
            url="https://archive.org/download/"+urllib.parse.quote(ident,safe="")+"/"+urllib.parse.quote(name,safe="/")
            target=self.destination/(re.sub(r'[^A-Za-z0-9._ -]','_',name)[:160] or "audio.mp3")
            req=urllib.request.Request(url,headers={"User-Agent":"UniversalMusicStudio/4.1"})
            with urllib.request.urlopen(req,timeout=180) as res,open(target,"wb") as out:shutil.copyfileobj(res,out)
            self.finished_file.emit(self.row,"Готово")
        except Exception as e:self.finished_file.emit(self.row,"Ошибка: "+str(e)[:100])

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


class TorrentSearchWorker(QThread):
    done = Signal(list, list)
    def __init__(self, query):
        super().__init__(); self.query=query
    def run(self):
        rows=[]; errors=[]
        # Internet Archive exposes downloadable torrents for items with explicit
        # Creative Commons / public-domain licensing. No private tracker scraping.
        try:
            q = 'mediatype:audio AND (' + ' OR '.join(
                'title:"'+w.replace('"','')+'"' for w in self.query.split()[:6]
            ) + ') AND (licenseurl:*creativecommons.org* OR licenseurl:*publicdomain*)'
            params=urllib.parse.urlencode({
                "q":q,
                "fl[]":["identifier","title","creator","licenseurl","downloads"],
                "rows":40,"output":"json","sort[]":"downloads desc"
            },doseq=True)
            data=request_json(IA+"?"+params,timeout=35)
            for x in data.get("response",{}).get("docs",[]):
                ident=clean(x.get("identifier"))
                if not ident: continue
                title=clean(x.get("title")) or ident
                creator=x.get("creator","")
                if isinstance(creator,list): creator=", ".join(creator[:2])
                rows.append({
                    "title":title,"artist":clean(creator),"identifier":ident,
                    "license":clean(x.get("licenseurl")),"downloads":int(x.get("downloads") or 0),
                    "page":"https://archive.org/details/"+urllib.parse.quote(ident),
                    "torrent":"https://archive.org/download/"+urllib.parse.quote(ident)+"/"+urllib.parse.quote(ident)+"_archive.torrent"
                })
        except Exception as e: errors.append("Internet Archive: "+str(e)[:140])
        rows.sort(key=lambda x:x["downloads"],reverse=True)
        self.done.emit(rows,errors)

class TorrentFileWorker(QThread):
    ready = Signal(str, str)
    failed = Signal(str)
    def __init__(self,url):
        super().__init__(); self.url=url
    def run(self):
        try:
            req=urllib.request.Request(self.url,headers={"User-Agent":"UniversalMusicStudio/4.1"})
            with urllib.request.urlopen(req,timeout=60) as r: data=r.read()
            if not data.startswith(b"d"): raise ValueError("Источник вернул не torrent-файл")
            target=HOME/"Torrents"/("catalog_"+str(int(time.time()*1000))+".torrent")
            target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(data)
            self.ready.emit(str(target),"")
        except Exception as e: self.failed.emit(str(e)[:160])


class TorrentPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.session=None; self.handles=[]; self.extracted=set(); self.search_worker=None; self.file_worker=None
        v=QVBoxLayout(self); v.setContentsMargins(2,2,2,2); v.setSpacing(12)
        title=QLabel("Торрент-центр"); title.setObjectName("pageTitle"); v.addWidget(title)
        desc=QLabel("Поиск раздач с открытой лицензией и управление своей очередью.")
        desc.setObjectName("muted"); v.addWidget(desc)
        self.tabs=QTabWidget(); v.addWidget(self.tabs,1)
        search=QWidget(); sv=QVBoxLayout(search); sv.setContentsMargins(4,10,4,4); sv.setSpacing(10)
        sr=QHBoxLayout(); self.search_input=QLineEdit(); self.search_input.setPlaceholderText("Название альбома, исполнителя или записи…")
        self.search_input.returnPressed.connect(self.search_torrents)
        sb=QPushButton("Искать раздачи"); sb.setObjectName("primary"); sb.clicked.connect(self.search_torrents)
        sr.addWidget(self.search_input,1); sr.addWidget(sb); sv.addLayout(sr)
        self.search_note=QLabel("Каталог: Internet Archive · показываются только записи с лицензией Creative Commons или Public Domain. Сиды для этого каталога не публикуются.")
        self.search_note.setObjectName("muted"); self.search_note.setWordWrap(True); sv.addWidget(self.search_note)
        self.search_table=QTableWidget(0,5); self.search_table.setHorizontalHeaderLabels(["НАЗВАНИЕ","ИСПОЛНИТЕЛЬ","ЛИЦЕНЗИЯ","ЗАГРУЗКИ","ИСТОЧНИК"])
        self.search_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
        self.search_table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        for i in range(2,5): self.search_table.horizontalHeader().setSectionResizeMode(i,QHeaderView.ResizeToContents)
        self.search_table.setSelectionBehavior(QAbstractItemView.SelectRows); sv.addWidget(self.search_table,1)
        sr2=QHBoxLayout(); add_result=QPushButton("Добавить выбранную раздачу в очередь"); add_result.setObjectName("primary"); add_result.clicked.connect(self.add_search_result)
        open_result=QPushButton("Открыть страницу источника"); open_result.clicked.connect(self.open_search_result)
        sr2.addWidget(add_result); sr2.addWidget(open_result); sr2.addStretch(); sv.addLayout(sr2)
        self.tabs.addTab(search,"Поиск раздач")
        queue=QWidget(); qv=QVBoxLayout(queue); qv.setContentsMargins(4,10,4,4); qv.setSpacing(10)
        row=QHBoxLayout(); self.link=QLineEdit(); self.link.setPlaceholderText("Вставь magnet-ссылку…")
        add=QPushButton("Добавить magnet"); add.setObjectName("primary"); add.clicked.connect(self.add_magnet)
        file=QPushButton("Открыть .torrent"); file.clicked.connect(self.open_torrent)
        row.addWidget(self.link,1); row.addWidget(add); row.addWidget(file); qv.addLayout(row)
        self.table=QTableWidget(0,5); self.table.setHorizontalHeaderLabels(["РАЗДАЧА","СОСТОЯНИЕ","ПРОГРЕСС","СКОРОСТЬ","ПИРЫ"])
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
        for i in range(1,5): self.table.horizontalHeader().setSectionResizeMode(i,QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows); qv.addWidget(self.table,1)
        actions=QHBoxLayout()
        pause=QPushButton("Пауза"); pause.clicked.connect(lambda:self.control(True))
        resume=QPushButton("Продолжить"); resume.clicked.connect(lambda:self.control(False))
        remove=QPushButton("Удалить из списка"); remove.clicked.connect(self.remove)
        actions.addWidget(pause); actions.addWidget(resume); actions.addWidget(remove); actions.addStretch(); qv.addLayout(actions)
        self.tabs.addTab(queue,"Мои загрузки")
        self.timer=QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(1200)
        try:
            import libtorrent as lt
            self.lt=lt; self.session=lt.session({"listen_interfaces":"0.0.0.0:6881"})
        except Exception:
            self.lt=None
            self.search_note.setText(self.search_note.text()+" Торрент-движок не установлен: поиск доступен, запуск загрузки — нет.")
    def search_torrents(self):
        q=self.search_input.text().strip()
        if not q:return
        self.search_note.setText("Ищем в каталоге открытых лицензий…")
        self.search_table.setRowCount(0)
        self.search_worker=TorrentSearchWorker(q); self.search_worker.done.connect(self.show_torrent_results); self.search_worker.start()
    def show_torrent_results(self,items,errors):
        self.torrent_results=items; self.search_table.setRowCount(len(items))
        for r,x in enumerate(items):
            license_name="Creative Commons" if "creativecommons.org" in x["license"].lower() else "Public Domain"
            vals=[x["title"],x["artist"],license_name,f'{x["downloads"]:,}',"Internet Archive"]
            for c,val in enumerate(vals): self.search_table.setItem(r,c,QTableWidgetItem(str(val)))
        self.search_note.setText(f"Найдено: {len(items)} · объединённый список без дублей. "+(" | ".join(errors) if errors else "Для этого источника нет открытых данных о сидах."))
    def open_search_result(self):
        r=self.search_table.currentRow()
        if 0<=r<len(getattr(self,"torrent_results",[])):
            QDesktopServices.openUrl(QUrl(self.torrent_results[r]["page"]))
    def add_search_result(self):
        r=self.search_table.currentRow()
        if not (0<=r<len(getattr(self,"torrent_results",[]))):return
        if not self.lt:
            QMessageBox.warning(self,"Торрент-движок","В этой сборке не найден libtorrent."); return
        x=self.torrent_results[r]
        self.file_worker=TorrentFileWorker(x["torrent"])
        self.file_worker.ready.connect(lambda p,_:self.add(p))
        self.file_worker.failed.connect(lambda e:QMessageBox.warning(self,"Не удалось получить torrent",e))
        self.file_worker.start()
        self.tabs.setCurrentIndex(1)
    def add_magnet(self):
        link=self.link.text().strip()
        if not link.startswith("magnet:?"): QMessageBox.warning(self,"Magnet","Проверь magnet-ссылку."); return
        self.add(link); self.link.clear()
    def open_torrent(self):
        p,_=QFileDialog.getOpenFileName(self,"Открыть торрент","","Torrent (*.torrent)")
        if p:self.add(p)
    def add(self,source):
        if not self.lt:
            QMessageBox.warning(self,"Торрент-движок","В этой сборке не найден libtorrent. Проверь установку или пересобери приложение с зависимостями."); return
        try:
            save=str(HOME/"Torrents"); Path(save).mkdir(parents=True,exist_ok=True)
            if source.startswith("magnet:"):h=self.lt.add_magnet_uri(self.session,source,{"save_path":save})
            else:h=self.session.add_torrent({"ti":self.lt.torrent_info(source),"save_path":save})
            self.handles.append(h); r=self.table.rowCount(); self.table.insertRow(r)
            self.table.setItem(r,0,QTableWidgetItem("Получение метаданных…"))
        except Exception as e:QMessageBox.critical(self,"Ошибка торрента",str(e))
    def control(self,pause):
        r=self.table.currentRow()
        if 0<=r<len(self.handles):
            h=self.handles[r]; h.pause() if pause else h.resume()
    def remove(self):
        r=self.table.currentRow()
        if 0<=r<len(self.handles):
            try:self.session.remove_torrent(self.handles[r])
            except Exception:pass
            self.handles.pop(r); self.table.removeRow(r)
            self.extracted.clear()
    def extract_archives(self,folder):
        if not folder.exists():return
        try:import py7zr
        except Exception:py7zr=None
        root=folder.resolve()
        for archive in list(folder.rglob("*")):
            if not archive.is_file():continue
            try:
                if archive.suffix.lower()==".zip":
                    with zipfile.ZipFile(archive) as z:
                        for member in z.infolist():
                            target=(root/member.filename).resolve()
                            if target==root or root in target.parents:
                                z.extract(member,root)
                elif archive.suffix.lower()==".7z" and py7zr:
                    with py7zr.SevenZipFile(archive,mode="r") as z:
                        for name in z.getnames():
                            target=(root/name).resolve()
                            if target==root or root in target.parents:z.extract(path=root,targets=[name])
            except Exception:pass
    def refresh(self):
        if not self.lt:return
        for i,h in enumerate(self.handles):
            try:
                s=h.status()
                self.table.setItem(i,0,QTableWidgetItem(clean(s.name) or "Торрент"))
                self.table.setItem(i,1,QTableWidgetItem(str(s.state)))
                self.table.setItem(i,2,QTableWidgetItem(f"{s.progress*100:.1f}%"))
                self.table.setItem(i,3,QTableWidgetItem(f"{s.download_rate/1024:.0f} KB/s"))
                self.table.setItem(i,4,QTableWidgetItem(str(s.num_peers)))
                key=str(s.info_hash) if hasattr(s,"info_hash") else str(i)
                if s.progress>=0.999 and key not in self.extracted:
                    self.extracted.add(key); self.extract_archives(Path(s.save_path)/clean(s.name))
            except Exception:pass

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle(APP); self.resize(1280,820); self.setMinimumSize(1000,650)
        HOME.mkdir(parents=True,exist_ok=True); PLAYLISTS.mkdir(parents=True,exist_ok=True)
        self.results=[]; self.worker=None; self.download_workers=[]
        root=QWidget(); self.setCentralWidget(root); outer=QHBoxLayout(root); outer.setContentsMargins(12,12,12,12); outer.setSpacing(12)
        side=QFrame(); side.setObjectName("sidebar"); side.setFixedWidth(205); sv=QVBoxLayout(side); sv.setContentsMargins(16,18,16,16)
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
        w=QWidget(); v=QVBoxLayout(w); v.setContentsMargins(8,6,8,6); v.setSpacing(10)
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
        row=self.downloads.rowCount(); self.downloads.insertRow(row)
        self.downloads.setItem(row,0,QTableWidgetItem(x["title"]))
        self.downloads.setItem(row,1,QTableWidgetItem("Internet Archive"))
        self.downloads.setItem(row,2,QTableWidgetItem("Проверка файлов…"))
        worker=ArchiveDownloadWorker(x,row,HOME)
        worker.finished_file.connect(lambda r,status:self.downloads.setItem(r,2,QTableWidgetItem(status)))
        self.download_workers.append(worker); worker.start()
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
