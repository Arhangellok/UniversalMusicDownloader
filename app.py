import json
import os
import queue
import re
import threading
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_NAME = "Universal Music Downloader"
DEEZEER = "https://api.deezer.com/search/track"
AUDIUS = "https://api.audius.co/v1/tracks/search"
AUDIUS_DOWNLOAD = "https://api.audius.co/v1/tracks/"
IA_SEARCH = "https://archive.org/advancedsearch.php"
IA_META = "https://archive.org/metadata/"
ITUNES_SEARCH = "https://itunes.apple.com/search"
MUSICBRAINZ_SEARCH = "https://musicbrainz.org/ws/2/recording/"

BG, PANEL, PANEL2 = "#10111a", "#191b29", "#202337"
TEXT, MUTED, ACCENT, ACCENT2 = "#f3f4fa", "#9ca3b8", "#9b7bff", "#6d5ce7"
GREEN, ORANGE, RED = "#48d6a0", "#f0b35c", "#ef7777"


def http_json(url, timeout=18):
    req = urllib.request.Request(url, headers={"User-Agent": "UniversalMusicDownloader/3.0 (personal desktop music search; contact: github.com/Arhangellok/UniversalMusicDownloader)"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def norm(value):
    return re.sub(r"[^a-z0-9а-яё]+", " ", clean_text(value).lower()).strip()


def score_result(query, title, artist, popularity=0):
    q = norm(query)
    t = norm(title)
    a = norm(artist)
    full = (t + " " + a).strip()
    if not q:
        return 0
    if q == t or q == full:
        match = 1000
    elif q in full:
        match = 800
    else:
        words = [w for w in q.split() if len(w) > 1]
        hits = sum(1 for w in words if w in full.split())
        match = int(600 * hits / max(1, len(words)))
        if t and t in q:
            match += 80
    return match + min(100, int(popularity or 0) / 100000)


class App:
    def __init__(self, root):
        self.root = root
        root.title(APP_NAME)
        root.geometry("1280x790")
        root.minsize(1000, 650)
        root.configure(bg=BG)
        self.events = queue.Queue()
        self.items = {}
        self.download_dir = str(Path.home() / "Music" / "UniversalLibrary")
        self.playlists_dir = Path.home() / "Music" / "UniversalLibrary" / "Playlists"
        self.playlists_dir.mkdir(parents=True, exist_ok=True)
        self.current_playlist = tk.StringVar(value="Избранное")
        self.format_var = tk.StringVar(value="MP3")
        self.downloadable_only = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Готово к поиску")
        self._style()
        self._build()
        self._refresh_playlists()
        root.after(120, self._poll_events)

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background="#151b29", foreground=TEXT,
                        fieldbackground="#151b29", rowheight=39, borderwidth=0,
                        font=("Segoe UI", 9))
        style.configure("Treeview.Heading", background="#20283a", foreground="#aeb8cc",
                        relief="flat", borderwidth=0, padding=(10, 12),
                        font=("Segoe UI", 8, "bold"))
        style.map("Treeview", background=[("selected", "#5947b8")],
                  foreground=[("selected", "white")])
        style.configure("Vertical.TScrollbar", background="#20283a",
                        troughcolor="#151b29", bordercolor="#151b29",
                        arrowcolor="#aeb8cc")
        style.configure("TCombobox", fieldbackground="#20283a", background="#20283a",
                        foreground=TEXT, arrowcolor=TEXT, padding=6)
        style.map("TCombobox", fieldbackground=[("readonly", "#20283a")],
                  foreground=[("readonly", TEXT)])

    def label(self, parent, text, size=10, color=TEXT, bold=False):
        return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color,
                        font=("Segoe UI", size, "bold" if bold else "normal"))

    def button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command,
            bg=ACCENT2 if primary else PANEL2, fg="white" if primary else TEXT,
            activebackground=ACCENT, activeforeground="white", relief="flat", bd=0,
            padx=13, pady=9, font=("Segoe UI", 9, "bold"), cursor="hand2")

    def _build(self):
        self.root.configure(bg="#0b0e16")
        self.root.geometry("1360x850")
        self.root.minsize(1080, 700)

        # Top brand bar
        header = tk.Frame(self.root, bg="#0b0e16")
        header.pack(fill="x", padx=28, pady=(20, 16))
        brandmark = tk.Frame(header, bg="#765cf0", width=44, height=44)
        brandmark.pack(side="left")
        brandmark.pack_propagate(False)
        tk.Label(brandmark, text="♫", bg="#765cf0", fg="white",
                 font=("Segoe UI", 24, "bold")).pack(expand=True)
        titlebox = tk.Frame(header, bg="#0b0e16")
        titlebox.pack(side="left", padx=13)
        tk.Label(titlebox, text="UNIVERSAL", bg="#0b0e16", fg="#f7f7fc",
                 font=("Segoe UI", 15, "bold")).pack(anchor="w")
        tk.Label(titlebox, text="MUSIC  /  DOWNLOAD STUDIO", bg="#0b0e16", fg="#8993aa",
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(1, 0))
        righthead = tk.Frame(header, bg="#0b0e16")
        righthead.pack(side="right", pady=5)
        tk.Label(righthead, text="●  5 КАТАЛОГОВ ПОИСКА", bg="#14251f", fg="#61d6a5",
                 padx=12, pady=7, font=("Segoe UI", 8, "bold")).pack(side="right")

        # Main two-column workspace
        workspace = tk.Frame(self.root, bg="#0b0e16")
        workspace.pack(fill="both", expand=True, padx=28, pady=(0, 18))
        sidebar = tk.Frame(workspace, bg="#121725", width=238,
                           highlightthickness=1, highlightbackground="#20283a")
        sidebar.pack(side="left", fill="y", padx=(0, 18))
        sidebar.pack_propagate(False)

        tk.Label(sidebar, text="ТВОЯ БИБЛИОТЕКА", bg="#121725", fg="#7f8aa2",
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=18, pady=(22, 12))
        self.button(sidebar, "⌕   Поиск музыки", lambda: self.search_entry.focus_set(), True).pack(
            fill="x", padx=13, pady=(0, 7))
        tk.Label(sidebar, text="КОЛЛЕКЦИЯ", bg="#121725", fg="#7f8aa2",
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=18, pady=(24, 9))
        self.playlist_list = tk.Listbox(sidebar, bg="#121725", fg="#d9deeb",
            selectbackground="#5947b8", selectforeground="white", relief="flat",
            highlightthickness=0, font=("Segoe UI", 9), activestyle="none", height=12,
            borderwidth=0)
        self.playlist_list.pack(fill="x", padx=12)
        self.playlist_list.bind("<<ListboxSelect>>", self._select_playlist)
        self.button(sidebar, "＋  Создать плейлист", self._new_playlist).pack(
            fill="x", padx=13, pady=(10, 6))
        self.button(sidebar, "↗  Папка загрузок", self._choose_folder).pack(
            fill="x", padx=13, pady=(5, 0))

        sourcecard = tk.Frame(sidebar, bg="#192235", highlightthickness=1,
                              highlightbackground="#263149")
        sourcecard.pack(fill="x", padx=12, pady=(28, 12))
        tk.Label(sourcecard, text="ИСТОЧНИКИ", bg="#192235", fg="#8995ad",
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=13, pady=(13, 9))
        for name, detail in [("Deezer", "Популярные релизы"), ("Apple Music / iTunes", "Каталог и обложки"),
                             ("MusicBrainz", "База записей и исполнителей"), ("Audius", "Загружаемые треки"),
                             ("Internet Archive", "Архив аудио")]:
            line = tk.Frame(sourcecard, bg="#192235")
            line.pack(fill="x", padx=13, pady=4)
            tk.Label(line, text="●", bg="#192235", fg="#5bd5a0",
                     font=("Segoe UI", 8)).pack(side="left")
            tk.Label(line, text=name, bg="#192235", fg="#e1e6f2",
                     font=("Segoe UI", 9, "bold")).pack(side="left", padx=7)
            tk.Label(sourcecard, text=detail, bg="#192235", fg="#7f8aa2",
                     font=("Segoe UI", 8)).pack(anchor="w", padx=27, pady=(0, 3))
        tk.Label(sidebar, text="Поиск объединяет каталоги.\nЗагрузка зависит от возможностей\nконкретного источника.",
                 bg="#121725", fg="#77839b", justify="left",
                 font=("Segoe UI", 8)).pack(anchor="w", padx=18, pady=(5, 0))

        # Main content area
        content = tk.Frame(workspace, bg="#0b0e16")
        content.pack(side="left", fill="both", expand=True)
        hero = tk.Frame(content, bg="#0b0e16")
        hero.pack(fill="x", pady=(2, 15))
        tk.Label(hero, text="Найди свою музыку", bg="#0b0e16", fg="#f4f5fb",
                 font=("Segoe UI", 25, "bold")).pack(anchor="w")
        tk.Label(hero, text="Точные совпадения — наверху. Популярные релизы — выше похожих результатов.",
                 bg="#0b0e16", fg="#929db3", font=("Segoe UI", 9)).pack(anchor="w", pady=(5, 0))

        searchcard = tk.Frame(content, bg="#151b29", highlightthickness=1,
                              highlightbackground="#263149")
        searchcard.pack(fill="x", pady=(0, 13))
        tk.Label(searchcard, text="ПОИСК ПО НАЗВАНИЮ, ИСПОЛНИТЕЛЮ ИЛИ АЛЬБОМУ",
                 bg="#151b29", fg="#9ba6bc", font=("Segoe UI", 8, "bold")).pack(
                     anchor="w", padx=16, pady=(13, 7))
        searchrow = tk.Frame(searchcard, bg="#151b29")
        searchrow.pack(fill="x", padx=14, pady=(0, 13))
        self.search_var = tk.StringVar()
        self.search_entry = tk.Entry(searchrow, textvariable=self.search_var,
            bg="#20283a", fg="#f5f6fb", insertbackground="white", relief="flat",
            font=("Segoe UI", 12), highlightthickness=1, highlightbackground="#303b54",
            highlightcolor="#8b75ff")
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=12, padx=(0, 9))
        self.search_entry.bind("<Return>", lambda e: self.search())
        self.button(searchrow, "НАЙТИ  →", self.search, True).pack(side="left", ipady=3)

        controls = tk.Frame(content, bg="#0b0e16")
        controls.pack(fill="x", pady=(0, 12))
        tk.Label(controls, text="ФОРМАТ", bg="#0b0e16", fg="#7f8aa2",
                 font=("Segoe UI", 8, "bold")).pack(side="left", padx=(1, 7))
        ttk.Combobox(controls, textvariable=self.format_var, values=["MP3", "FLAC", "OGG"],
                     state="readonly", width=8).pack(side="left")
        tk.Checkbutton(controls, text="Только доступные для скачивания",
            variable=self.downloadable_only, bg="#0b0e16", fg="#aab4c8",
            activebackground="#0b0e16", activeforeground="white", selectcolor="#20283a",
            font=("Segoe UI", 9), borderwidth=0).pack(side="left", padx=18)
        tk.Label(controls, text="Ctrl / Shift — множественный выбор",
                 bg="#0b0e16", fg="#707c94", font=("Segoe UI", 8)).pack(side="right")

        resultcard = tk.Frame(content, bg="#151b29", highlightthickness=1,
                              highlightbackground="#263149")
        resultcard.pack(fill="both", expand=True)
        resulthead = tk.Frame(resultcard, bg="#151b29")
        resulthead.pack(fill="x", padx=16, pady=(14, 10))
        tk.Label(resulthead, text="Результаты поиска", bg="#151b29", fg="#f0f2f8",
                 font=("Segoe UI", 12, "bold")).pack(side="left")
        self.result_count = tk.Label(resulthead, text="ОЖИДАНИЕ ПОИСКА", bg="#20283a",
                 fg="#aab4c8", padx=9, pady=4, font=("Segoe UI", 8, "bold"))
        self.result_count.pack(side="right")
        tablewrap = tk.Frame(resultcard, bg="#151b29")
        tablewrap.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        columns = ("title", "artist", "source", "popularity", "availability")
        self.tree = ttk.Treeview(tablewrap, columns=columns, show="headings", selectmode="extended")
        for key, text in [("title", "ТРЕК / РЕЛИЗ"), ("artist", "ИСПОЛНИТЕЛЬ"),
                          ("source", "ИСТОЧНИК"), ("popularity", "ПОПУЛЯРНОСТЬ"),
                          ("availability", "СТАТУС")]:
            self.tree.heading(key, text=text)
        self.tree.column("title", width=300, minwidth=180)
        self.tree.column("artist", width=175, minwidth=120)
        self.tree.column("source", width=130, minwidth=100, anchor="center")
        self.tree.column("popularity", width=125, minwidth=100, anchor="center")
        self.tree.column("availability", width=145, minwidth=115, anchor="center")
        scrollbar = ttk.Scrollbar(tablewrap, orient="vertical", command=self.tree.yview,
                                  style="Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.tag_configure("deezer", foreground="#bcaeff")
        self.tree.tag_configure("audius", foreground="#68d9b0")
        self.tree.tag_configure("archive", foreground="#e7b66e")
        self.tree.bind("<Double-1>", self._open_selected)

        actions = tk.Frame(content, bg="#0b0e16")
        actions.pack(fill="x", pady=(13, 0))
        self.button(actions, "＋  В плейлист", self._add_to_playlist).pack(side="left")
        self.button(actions, "↓  Скачать выбранное", self._download_selected, True).pack(
            side="left", padx=9)
        self.button(actions, "↗  Открыть источник", self._open_selected).pack(side="left")
        tk.Label(actions, text="Скачивание в локальную папку музыки",
                 bg="#0b0e16", fg="#77839b", font=("Segoe UI", 8)).pack(side="right", pady=11)

        footer = tk.Frame(self.root, bg="#121725", height=38)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)
        tk.Label(footer, text="●", bg="#121725", fg="#5bd5a0",
                 font=("Segoe UI", 9)).pack(side="left", padx=(18, 7))
        tk.Label(footer, textvariable=self.status, bg="#121725", fg="#9ba6bc",
                 font=("Segoe UI", 8)).pack(side="left")
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=160)
        self.progress.pack(side="right", padx=20, pady=10)

    def _playlist_path(self, name=None):
        name = name or self.current_playlist.get()
        safe = "".join(c for c in name if c.isalnum() or c in " _-").strip() or "Избранное"
        return self.playlists_dir / f"{safe}.json"

    def _load_playlist(self, name=None):
        p = self._playlist_path(name)
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        except Exception:
            return []

    def _save_playlist(self, items, name=None):
        self._playlist_path(name).write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def _refresh_playlists(self):
        names = ["Избранное"] + sorted(p.stem for p in self.playlists_dir.glob("*.json") if p.stem != "Избранное")
        self.playlist_list.delete(0, "end")
        for name in names:
            self.playlist_list.insert("end", name)
        try:
            self.playlist_list.selection_set(names.index(self.current_playlist.get()))
        except ValueError:
            self.current_playlist.set("Избранное")
            self.playlist_list.selection_set(0)

    def _select_playlist(self, _event=None):
        sel = self.playlist_list.curselection()
        if sel:
            self.current_playlist.set(self.playlist_list.get(sel[0]))
            self.status.set("Выбран плейлист: " + self.current_playlist.get())

    def _new_playlist(self):
        win = tk.Toplevel(self.root)
        win.title("Новый плейлист")
        win.configure(bg=PANEL)
        win.geometry("340x150")
        win.transient(self.root)
        self.label(win, "Название плейлиста", 11, TEXT, True).pack(anchor="w", padx=18, pady=(18, 8))
        name = tk.Entry(win, bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat")
        name.pack(fill="x", padx=18, ipady=8)
        def create():
            value = name.get().strip()
            if value:
                self._save_playlist([], value)
                self.current_playlist.set(value)
                self._refresh_playlists()
                win.destroy()
        self.button(win, "Создать", create, True).pack(anchor="e", padx=18, pady=14)

    def _choose_folder(self):
        folder = filedialog.askdirectory(initialdir=self.download_dir, title="Папка для музыки")
        if folder:
            self.download_dir = folder
            self.status.set("Папка загрузки: " + folder)

    def search(self):
        term = self.search_var.get().strip()
        if not term:
            messagebox.showinfo("Поиск", "Введи название трека или исполнителя.")
            return
        self.status.set("Ищу в Deezer, Audius и Internet Archive…")
        self.result_count.config(text="ПОИСК…")
        self.progress.start(12)
        threading.Thread(target=self._search_worker, args=(term, self.downloadable_only.get()), daemon=True).start()

    def _search_worker(self, term, downloadable_only):
        found = []
        errors = []
        # Deezer: broad commercial catalogue metadata and popularity rank, not a download source.
        try:
            data = http_json(DEEZEER + "?" + urllib.parse.urlencode({"q": term, "limit": 35}))
            for x in data.get("data", []):
                artist = clean_text((x.get("artist") or {}).get("name"))
                album = clean_text((x.get("album") or {}).get("title"))
                title = clean_text(x.get("title"))
                rank = int(x.get("rank") or 0)
                found.append({"key": "deezer:" + str(x.get("id")), "title": title, "artist": artist,
                    "source": "Deezer", "popularity": rank, "pop_label": f"Rank {rank:,}" if rank else "—",
                    "availability": "Только каталог", "download": False, "url": x.get("link") or "",
                    "score": score_result(term, title, artist, rank), "kind": "deezer"})
        except Exception as e:
            errors.append("Deezer: " + str(e)[:120])

        # Apple iTunes Search: broad commercial catalogue with album artwork and store links.
        try:
            params = urllib.parse.urlencode({"term": term, "entity": "song", "limit": 35,
                                              "country": "us", "media": "music"})
            data = http_json(ITUNES_SEARCH + "?" + params)
            for x in data.get("results", []):
                title = clean_text(x.get("trackName"))
                artist = clean_text(x.get("artistName"))
                album = clean_text(x.get("collectionName"))
                if not title:
                    continue
                rank = int(x.get("trackId") or 0) % 100000
                found.append({"key": "itunes:" + str(x.get("trackId")), "title": title,
                    "artist": artist, "album": album, "cover": x.get("artworkUrl100", ""),
                    "source": "Apple / iTunes", "popularity": 0, "pop_label": "Каталог",
                    "availability": "Открыть в магазине", "download": False,
                    "url": x.get("trackViewUrl") or x.get("collectionViewUrl") or "",
                    "score": score_result(term, title, artist), "kind": "itunes"})
        except Exception as e:
            errors.append("Apple/iTunes: " + str(e)[:120])

        # MusicBrainz: open music metadata catalogue; obey its one-request-per-second policy.
        try:
            params = urllib.parse.urlencode({"query": term, "fmt": "json", "limit": 30})
            data = http_json(MUSICBRAINZ_SEARCH + "?" + params, timeout=25)
            for x in data.get("recordings", []):
                title = clean_text(x.get("title"))
                credits = x.get("artist-credit") or []
                artist_parts = []
                for credit in credits:
                    if isinstance(credit, dict):
                        artist_obj = credit.get("artist") or {}
                        if artist_obj.get("name"):
                            artist_parts.append(artist_obj["name"])
                        if credit.get("joinphrase"):
                            artist_parts.append(credit["joinphrase"])
                artist = clean_text("".join(artist_parts))
                if not title:
                    continue
                score = int(x.get("score") or 0)
                mbid = str(x.get("id") or "")
                found.append({"key": "musicbrainz:" + mbid, "title": title,
                    "artist": artist, "source": "MusicBrainz", "popularity": score,
                    "pop_label": f"Match {score}%" if score else "—",
                    "availability": "Метаданные", "download": False,
                    "url": "https://musicbrainz.org/recording/" + mbid if mbid else "https://musicbrainz.org",
                    "score": score_result(term, title, artist) + score / 10,
                    "kind": "musicbrainz"})
        except Exception as e:
            errors.append("MusicBrainz: " + str(e)[:120])

        # Audius: request tracks with downloads enabled, sorted by popularity.
        try:
            params = urllib.parse.urlencode({"query": term, "limit": 35, "sort_method": "popular",
                                             "only_downloadable": "true"})
            data = http_json(AUDIUS + "?" + params)
            for x in data.get("data", []):
                user = x.get("user") or {}
                title, artist = clean_text(x.get("title")), clean_text(user.get("name"))
                plays = int(x.get("play_count") or 0)
                track_id = str(x.get("id") or "")
                found.append({"key": "audius:" + track_id, "title": title, "artist": artist,
                    "source": "Audius", "popularity": plays, "pop_label": f"{plays:,} прослуш." if plays else "—",
                    "availability": "Есть загрузка", "download": True,
                    "url": "https://audius.co" + str(x.get("permalink", "")),
                    "download_url": AUDIUS_DOWNLOAD + urllib.parse.quote(track_id, safe="") + "/download",
                    "score": score_result(term, title, artist, plays), "kind": "audius"})
        except Exception as e:
            errors.append("Audius: " + str(e)[:120])

        # Internet Archive: archive-only fallback; exact phrase query, no broad podcast-like query.
        try:
            q = 'mediatype:audio AND "' + term.replace('"', ' ') + '"'
            params = urllib.parse.urlencode({"q": q, "fl[]": ["identifier", "title", "creator", "year", "downloads"],
                "rows": 35, "page": 1, "output": "json"}, doseq=True)
            data = http_json(IA_SEARCH + "?" + params, timeout=25)
            docs = data.get("response", {}).get("docs", [])
            for x in docs:
                ident = clean_text(x.get("identifier"))
                title = clean_text(x.get("title") or ident)
                creator = x.get("creator", "")
                if isinstance(creator, list):
                    creator = ", ".join(str(v) for v in creator[:2])
                creator = clean_text(creator)
                downloads = int(x.get("downloads") or 0)
                found.append({"key": "archive:" + ident, "identifier": ident, "title": title,
                    "artist": creator, "source": "Internet Archive", "popularity": downloads,
                    "pop_label": f"{downloads:,} загрузок" if downloads else "—",
                    "availability": "Проверить лицензию", "download": False,
                    "url": "https://archive.org/details/" + urllib.parse.quote(ident, safe=""),
                    "score": score_result(term, title, creator, downloads), "kind": "archive"})
        except Exception as e:
            errors.append("Internet Archive: " + str(e)[:120])

        # Sort exact textual matches first, then popularity; deduplicate same source IDs.
        unique = {}
        for item in found:
            if not item["title"]:
                continue
            old = unique.get(item["key"])
            if old is None or item["score"] > old["score"]:
                unique[item["key"]] = item
        results = list(unique.values())
        results.sort(key=lambda x: (x["score"], x["popularity"]), reverse=True)
        if downloadable_only:
            results = [x for x in results if x["download"]]
        self.events.put(("search", results, errors))

    def _selected_items(self):
        return [self.items[i] for i in self.tree.selection() if i in self.items]

    def _open_selected(self, _event=None):
        items = self._selected_items()
        if items and items[0].get("url"):
            webbrowser.open(items[0]["url"])

    def _add_to_playlist(self):
        chosen = self._selected_items()
        if not chosen:
            messagebox.showinfo("Плейлист", "Сначала выбери результаты.")
            return
        saved = self._load_playlist()
        known = {x.get("key") for x in saved}
        count = 0
        for item in chosen:
            if item["key"] not in known:
                saved.append(item)
                known.add(item["key"])
                count += 1
        self._save_playlist(saved)
        self.status.set(f"Добавлено в «{self.current_playlist.get()}»: {count}")

    def _download_selected(self):
        chosen = self._selected_items()
        if not chosen:
            messagebox.showinfo("Загрузка", "Выбери один или несколько результатов.")
            return
        blocked = [x for x in chosen if x["kind"] == "deezer"]
        items = [x for x in chosen if x["kind"] != "deezer"]
        if not items:
            messagebox.showinfo("Загрузка", "Эти результаты из Deezer — карточки каталога, не файлы для скачивания. Открой источник.")
            return
        if blocked:
            self.status.set(f"Deezer: {len(blocked)} трек(ов) доступны только как информация; загружаю остальные.")
        self.progress.start(12)
        threading.Thread(target=self._download_worker, args=(items, self.format_var.get().lower()), daemon=True).start()

    def _download_worker(self, items, ext):
        Path(self.download_dir).mkdir(parents=True, exist_ok=True)
        ok, skipped, failed = 0, 0, 0
        for item in items:
            try:
                if item["kind"] == "audius":
                    url = item["download_url"]
                    filename = clean_text(item["artist"] + " - " + item["title"]) or "audius_track"
                    # Audius serves the original audio; it is not transcoded to the selected format.
                    target = Path(self.download_dir) / (re.sub(r'[<>:"/\\|?*]', "_", filename) + ".mp3")
                    if target.exists():
                        skipped += 1
                        continue
                    req = urllib.request.Request(url, headers={"User-Agent": "UniversalMusicDownloader/2.0"})
                    with urllib.request.urlopen(req, timeout=90) as response, open(target, "wb") as out:
                        while True:
                            chunk = response.read(256 * 1024)
                            if not chunk:
                                break
                            out.write(chunk)
                    ok += 1
                elif item["kind"] == "archive":
                    ident = item["identifier"]
                    meta = http_json(IA_META + urllib.parse.quote(ident, safe=""), timeout=30)
                    metadata = meta.get("metadata", {})
                    license_url = metadata.get("licenseurl") or metadata.get("license_url")
                    if not license_url:
                        skipped += 1
                        continue
                    files = [f for f in meta.get("files", []) if f.get("name", "").lower().endswith("." + ext)]
                    if not files:
                        skipped += 1
                        continue
                    fileinfo = max(files, key=lambda f: int(f.get("size", 0) or 0))
                    name = Path(fileinfo["name"]).name
                    target = Path(self.download_dir) / name
                    if target.exists():
                        skipped += 1
                        continue
                    url = "https://archive.org/download/" + urllib.parse.quote(ident, safe="") + "/" + urllib.parse.quote(fileinfo["name"], safe="/")
                    req = urllib.request.Request(url, headers={"User-Agent": "UniversalMusicDownloader/2.0"})
                    with urllib.request.urlopen(req, timeout=90) as response, open(target, "wb") as out:
                        while True:
                            chunk = response.read(256 * 1024)
                            if not chunk:
                                break
                            out.write(chunk)
                    ok += 1
            except Exception:
                failed += 1
        self.events.put(("download_done", ok, skipped, failed))

    def _poll_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "search":
                    self.progress.stop()
                    results, errors = event[1], event[2]
                    for row in self.tree.get_children():
                        self.tree.delete(row)
                    self.items.clear()
                    for i, item in enumerate(results):
                        iid = str(i)
                        self.items[iid] = item
                        self.tree.insert("", "end", iid=iid, values=(item["title"], item["artist"], item["source"],
                            item["pop_label"], item["availability"]), tags=(item.get("kind", ""),))
                    suffix = (" · " + " | ".join(errors)) if errors else ""
                    self.result_count.config(text=f"{len(results)} НАЙДЕНО")
                    self.status.set(f"Найдено: {len(results)}. Сначала точные совпадения, затем популярные." + suffix)
                elif event[0] == "download_done":
                    self.progress.stop()
                    _, ok, skipped, failed = event
                    self.status.set(f"Готово. Скачано: {ok} · пропущено: {skipped} · ошибок: {failed}")
                    messagebox.showinfo("Загрузки завершены",
                        f"Скачано: {ok}\nПропущено: {skipped}\nОшибок: {failed}\n\nAudius сохраняется в исходном MP3-потоке. Для Internet Archive выбранный формат должен уже существовать.")
        except queue.Empty:
            pass
        self.root.after(120, self._poll_events)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
