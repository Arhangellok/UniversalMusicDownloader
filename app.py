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

BG, PANEL, PANEL2 = "#10111a", "#191b29", "#202337"
TEXT, MUTED, ACCENT, ACCENT2 = "#f3f4fa", "#9ca3b8", "#9b7bff", "#6d5ce7"
GREEN, ORANGE, RED = "#48d6a0", "#f0b35c", "#ef7777"


def http_json(url, timeout=18):
    req = urllib.request.Request(url, headers={"User-Agent": "UniversalMusicDownloader/2.0 (desktop app)"})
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
        style.configure("Treeview", background=PANEL, foreground=TEXT, fieldbackground=PANEL,
                        rowheight=32, borderwidth=0, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", background=PANEL2, foreground=MUTED,
                        relief="flat", font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", ACCENT2)], foreground=[("selected", "white")])
        style.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2, foreground=TEXT, arrowcolor=TEXT)
        style.configure("TCheckbutton", background=BG, foreground=MUTED)

    def label(self, parent, text, size=10, color=TEXT, bold=False):
        return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color,
                        font=("Segoe UI", size, "bold" if bold else "normal"))

    def button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command,
            bg=ACCENT2 if primary else PANEL2, fg="white" if primary else TEXT,
            activebackground=ACCENT, activeforeground="white", relief="flat", bd=0,
            padx=13, pady=9, font=("Segoe UI", 9, "bold"), cursor="hand2")

    def _build(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=22, pady=(16, 10))
        tk.Label(header, text="♫", bg=BG, fg=ACCENT, font=("Segoe UI", 28, "bold")).pack(side="left")
        titlebox = tk.Frame(header, bg=BG)
        titlebox.pack(side="left", padx=10)
        self.label(titlebox, "UNIVERSAL MUSIC", 17, TEXT, True).pack(anchor="w")
        self.label(titlebox, "DOWNLOAD MANAGER  •  WINDOWS", 8, MUTED, True).pack(anchor="w")
        self.label(header, "Поиск  ·  Плейлисты  ·  Загрузки", 9, MUTED).pack(side="right", pady=12)

        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=22, pady=7)
        sidebar = tk.Frame(main, bg=PANEL, width=220)
        sidebar.pack(side="left", fill="y", padx=(0, 14))
        sidebar.pack_propagate(False)
        self.label(sidebar, "ТВОЯ МУЗЫКА", 9, MUTED, True).pack(anchor="w", padx=16, pady=(18, 10))
        self.button(sidebar, "⌕  Поиск музыки", lambda: self.search_entry.focus_set(), True).pack(fill="x", padx=12, pady=4)
        self.label(sidebar, "ПЛЕЙЛИСТЫ", 9, MUTED, True).pack(anchor="w", padx=16, pady=(24, 8))
        self.playlist_list = tk.Listbox(sidebar, bg=PANEL, fg=TEXT, selectbackground=ACCENT2,
            selectforeground="white", relief="flat", highlightthickness=0, font=("Segoe UI", 10),
            activestyle="none", height=12)
        self.playlist_list.pack(fill="x", padx=10)
        self.playlist_list.bind("<<ListboxSelect>>", self._select_playlist)
        self.button(sidebar, "+  Новый плейлист", self._new_playlist).pack(fill="x", padx=12, pady=(8, 4))
        self.button(sidebar, "Папка загрузок", self._choose_folder).pack(fill="x", padx=12, pady=(22, 4))
        self.label(sidebar, "ИСТОЧНИКИ ПОИСКА", 9, MUTED, True).pack(anchor="w", padx=16, pady=(22, 6))
        for name, color in [("Deezer · каталог", GREEN), ("Audius · загрузки", GREEN),
                            ("Internet Archive · архив", GREEN)]:
            self.label(sidebar, name, 9, color, True).pack(anchor="w", padx=16, pady=3)
        self.label(sidebar, "Популярные каталоги и независимая музыка. Не каждый найденный трек доступен для скачивания.",
                   8, MUTED).pack(anchor="w", padx=16, pady=(8, 4))

        content = tk.Frame(main, bg=BG)
        content.pack(side="left", fill="both", expand=True)
        self.label(content, "Найди музыку", 22, TEXT, True).pack(anchor="w", pady=(2, 3))
        self.label(content, "Сначала точные совпадения, затем популярные и похожие результаты.",
                   9, MUTED).pack(anchor="w", pady=(0, 13))
        searchrow = tk.Frame(content, bg=BG)
        searchrow.pack(fill="x", pady=(0, 10))
        self.search_var = tk.StringVar()
        self.search_entry = tk.Entry(searchrow, textvariable=self.search_var, bg=PANEL2, fg=TEXT,
            insertbackground=TEXT, relief="flat", font=("Segoe UI", 11))
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=12, padx=(0, 8))
        self.search_entry.bind("<Return>", lambda e: self.search())
        self.button(searchrow, "ИСКАТЬ", self.search, True).pack(side="left")

        filterrow = tk.Frame(content, bg=BG)
        filterrow.pack(fill="x", pady=(0, 9))
        self.label(filterrow, "Формат", 9, MUTED).pack(side="left")
        ttk.Combobox(filterrow, textvariable=self.format_var, values=["MP3", "FLAC", "OGG"],
                     state="readonly", width=8).pack(side="left", padx=8)
        tk.Checkbutton(filterrow, text="Только доступные для скачивания", variable=self.downloadable_only,
            bg=BG, fg=MUTED, activebackground=BG, activeforeground=TEXT, selectcolor=PANEL2,
            font=("Segoe UI", 9)).pack(side="left", padx=(12, 0))
        self.label(filterrow, "Deezer показывает каталог, не файл для загрузки.", 8, MUTED).pack(side="right")

        columns = ("title", "artist", "source", "popularity", "availability")
        self.tree = ttk.Treeview(content, columns=columns, show="headings", selectmode="extended")
        headings = [("title", "ТРЕК / РЕЛИЗ"), ("artist", "ИСПОЛНИТЕЛЬ"),
                    ("source", "ИСТОЧНИК"), ("popularity", "ПОПУЛЯРНОСТЬ"),
                    ("availability", "ЗАГРУЗКА")]
        for key, text in headings:
            self.tree.heading(key, text=text)
        self.tree.column("title", width=310)
        self.tree.column("artist", width=190)
        self.tree.column("source", width=145, anchor="center")
        self.tree.column("popularity", width=115, anchor="center")
        self.tree.column("availability", width=145, anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self._open_selected)

        bottom = tk.Frame(content, bg=BG)
        bottom.pack(fill="x", pady=(11, 0))
        self.button(bottom, "＋ В плейлист", self._add_to_playlist).pack(side="left")
        self.button(bottom, "↓ Скачать выбранное", self._download_selected, True).pack(side="left", padx=8)
        self.button(bottom, "Открыть источник", self._open_selected).pack(side="left")
        self.label(bottom, "Ctrl / Shift — выбрать несколько строк.", 8, MUTED).pack(side="right", pady=10)

        footer = tk.Frame(self.root, bg=PANEL, height=34)
        footer.pack(fill="x", side="bottom")
        self.label(footer, "●", 9, GREEN).pack(side="left", padx=(15, 5), pady=7)
        tk.Label(footer, textvariable=self.status, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8)).pack(side="left", pady=7)
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=150)
        self.progress.pack(side="right", padx=16, pady=8)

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
                            item["pop_label"], item["availability"]))
                    suffix = (" · " + " | ".join(errors)) if errors else ""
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
