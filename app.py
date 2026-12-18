import json
import os
import queue
import threading
import urllib.parse
import urllib.request
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_NAME = "Universal Music Downloader"
API = "https://archive.org/advancedsearch.php"
META = "https://archive.org/metadata/"

BG = "#10111a"
PANEL = "#191b29"
PANEL2 = "#202337"
TEXT = "#f3f4fa"
MUTED = "#9ca3b8"
ACCENT = "#9b7bff"
ACCENT2 = "#6d5ce7"
GREEN = "#48d6a0"

class App:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("1120x740")
        self.root.minsize(920, 620)
        self.root.configure(bg=BG)
        self.events = queue.Queue()
        self.selected = {}
        self.download_dir = str(Path.home() / "Music" / "UniversalLibrary")
        self.playlists_dir = Path.home() / "Music" / "UniversalLibrary" / "Playlists"
        self.playlists_dir.mkdir(parents=True, exist_ok=True)
        self.current_playlist = tk.StringVar(value="Избранное")
        self.format_var = tk.StringVar(value="MP3")
        self.status = tk.StringVar(value="Готово к поиску")
        self._style()
        self._build()
        self._refresh_playlists()
        self.root.after(120, self._poll_events)

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background=PANEL, foreground=TEXT, fieldbackground=PANEL, rowheight=31, borderwidth=0)
        style.configure("Treeview.Heading", background=PANEL2, foreground=MUTED, relief="flat", font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", ACCENT2)], foreground=[("selected", "#ffffff")])
        style.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2, foreground=TEXT, arrowcolor=TEXT)

    def _label(self, parent, text, size=10, color=TEXT, bold=False):
        return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color, font=("Segoe UI", size, "bold" if bold else "normal"))

    def _button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, bg=ACCENT2 if primary else PANEL2,
                         fg="white" if primary else TEXT, activebackground=ACCENT, activeforeground="white",
                         relief="flat", bd=0, padx=14, pady=9, font=("Segoe UI", 9, "bold"), cursor="hand2")

    def _build(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=24, pady=(20, 12))
        tk.Label(header, text="♫", bg=BG, fg=ACCENT, font=("Segoe UI", 28, "bold")).pack(side="left")
        titlebox = tk.Frame(header, bg=BG)
        titlebox.pack(side="left", padx=10)
        self._label(titlebox, "UNIVERSAL MUSIC", 17, TEXT, True).pack(anchor="w")
        self._label(titlebox, "DOWNLOAD MANAGER  •  WINDOWS", 8, MUTED, True).pack(anchor="w")
        self._label(header, "Поиск  ·  Плейлисты  ·  Загрузки", 9, MUTED).pack(side="right", pady=12)
        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=24, pady=8)
        sidebar = tk.Frame(main, bg=PANEL, width=220)
        sidebar.pack(side="left", fill="y", padx=(0, 14))
        sidebar.pack_propagate(False)
        self._label(sidebar, "ТВОЯ МУЗЫКА", 9, MUTED, True).pack(anchor="w", padx=16, pady=(18, 10))
        self._button(sidebar, "⌕  Поиск музыки", self._focus_search, True).pack(fill="x", padx=12, pady=4)
        self._label(sidebar, "ПЛЕЙЛИСТЫ", 9, MUTED, True).pack(anchor="w", padx=16, pady=(24, 8))
        self.playlist_list = tk.Listbox(sidebar, bg=PANEL, fg=TEXT, selectbackground=ACCENT2, selectforeground="white",
                                        relief="flat", highlightthickness=0, font=("Segoe UI", 10), activestyle="none", height=12)
        self.playlist_list.pack(fill="x", padx=10)
        self.playlist_list.bind("<<ListboxSelect>>", self._select_playlist)
        self._button(sidebar, "+  Новый плейлист", self._new_playlist).pack(fill="x", padx=12, pady=(8, 4))
        self._button(sidebar, "Папка загрузок", self._choose_folder).pack(fill="x", padx=12, pady=(22, 4))
        self._label(sidebar, "ИСТОЧНИК", 9, MUTED, True).pack(anchor="w", padx=16, pady=(22, 4))
        self._label(sidebar, "Internet Archive", 10, GREEN, True).pack(anchor="w", padx=16)
        self._label(sidebar, "Другие источники можно\nдобавить в следующих версиях.", 8, MUTED).pack(anchor="w", padx=16, pady=6)
        content = tk.Frame(main, bg=BG)
        content.pack(side="left", fill="both", expand=True)
        self._label(content, "Найди музыку", 22, TEXT, True).pack(anchor="w", pady=(2, 3))
        self._label(content, "Ищи по названию трека, исполнителю, альбому или жанру.", 9, MUTED).pack(anchor="w", pady=(0, 14))
        searchrow = tk.Frame(content, bg=BG)
        searchrow.pack(fill="x", pady=(0, 12))
        self.search_var = tk.StringVar()
        self.search_entry = tk.Entry(searchrow, textvariable=self.search_var, bg=PANEL2, fg=TEXT, insertbackground=TEXT,
                                     relief="flat", font=("Segoe UI", 11))
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=12, padx=(0, 8))
        self.search_entry.bind("<Return>", lambda e: self.search())
        self._button(searchrow, "ИСКАТЬ", self.search, True).pack(side="left")
        filterrow = tk.Frame(content, bg=BG)
        filterrow.pack(fill="x", pady=(0, 10))
        self._label(filterrow, "Формат загрузки", 9, MUTED).pack(side="left")
        ttk.Combobox(filterrow, textvariable=self.format_var, values=["MP3", "FLAC", "OGG"], state="readonly", width=10).pack(side="left", padx=10)
        self._label(filterrow, "Открытый аудиоархив; лицензию нужно проверять для каждого элемента.", 8, MUTED).pack(side="left")
        self.tree = ttk.Treeview(content, columns=("title", "creator", "year", "id"), show="headings", selectmode="extended")
        for key, label in [("title", "НАЗВАНИЕ"), ("creator", "ИСПОЛНИТЕЛЬ / АВТОР"), ("year", "ГОД"), ("id", "ID АРХИВА")]:
            self.tree.heading(key, text=label)
        self.tree.column("title", width=280)
        self.tree.column("creator", width=190)
        self.tree.column("year", width=65, anchor="center")
        self.tree.column("id", width=250)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._selection_changed)
        bottom = tk.Frame(content, bg=BG)
        bottom.pack(fill="x", pady=(12, 0))
        self._button(bottom, "＋ В плейлист", self._add_to_playlist).pack(side="left")
        self._button(bottom, "↓ Скачать выбранное", self._download_selected, True).pack(side="left", padx=8)
        self._label(bottom, "Выбирай несколько строк через Ctrl или Shift.", 8, MUTED).pack(side="right", pady=10)
        footer = tk.Frame(self.root, bg=PANEL, height=34)
        footer.pack(fill="x", side="bottom")
        self._label(footer, "●", 9, GREEN).pack(side="left", padx=(16, 5), pady=7)
        tk.Label(footer, textvariable=self.status, bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", pady=7)
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=150)
        self.progress.pack(side="right", padx=16, pady=8)

    def _focus_search(self):
        self.search_entry.focus_set()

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

    def _playlist_path(self, name=None):
        name = name or self.current_playlist.get()
        safe = "".join(c for c in name if c.isalnum() or c in " _-").strip() or "Избранное"
        return self.playlists_dir / f"{safe}.json"

    def _load_playlist(self, name=None):
        path = self._playlist_path(name)
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return []
        return []

    def _save_playlist(self, items, name=None):
        self._playlist_path(name).write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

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
        self._label(win, "Название плейлиста", 11, TEXT, True).pack(anchor="w", padx=18, pady=(18, 8))
        name = tk.Entry(win, bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat")
        name.pack(fill="x", padx=18, ipady=8)
        def create():
            value = name.get().strip()
            if value:
                self._save_playlist([], value)
                self.current_playlist.set(value)
                self._refresh_playlists()
                win.destroy()
        self._button(win, "Создать", create, True).pack(anchor="e", padx=18, pady=14)

    def _choose_folder(self):
        folder = filedialog.askdirectory(initialdir=self.download_dir, title="Папка для музыки")
        if folder:
            self.download_dir = folder
            self.status.set("Папка загрузки: " + folder)

    def search(self):
        term = self.search_var.get().strip()
        if not term:
            messagebox.showinfo("Поиск", "Введи название трека, исполнителя, альбома или жанр.")
            return
        self.status.set("Ищу в Internet Archive…")
        self.progress.start(12)
        threading.Thread(target=self._search_worker, args=(term,), daemon=True).start()

    def _search_worker(self, term):
        query = f'mediatype:audio AND licenseurl:* AND ({term})'
        params = urllib.parse.urlencode({"q": query, "fl[]": ["identifier", "title", "creator", "year"], "rows": 60, "page": 1, "output": "json"}, doseq=True)
        try:
            req = urllib.request.Request(API + "?" + params, headers={"User-Agent": "UniversalMusicLibrary/1.0"})
            with urllib.request.urlopen(req, timeout=25) as response:
                data = json.loads(response.read().decode("utf-8"))
            self.events.put(("search", data.get("response", {}).get("docs", []), None))
        except Exception as exc:
            self.events.put(("search", [], str(exc)))

    def _selection_changed(self, _event=None):
        pass

    def _add_to_playlist(self):
        chosen = self.tree.selection()
        if not chosen:
            messagebox.showinfo("Плейлист", "Сначала выбери один или несколько результатов.")
            return
        items = self._load_playlist()
        known = {x.get("identifier") for x in items}
        added = 0
        for iid in chosen:
            item = self.selected.get(iid)
            if item and item["identifier"] not in known:
                items.append(item)
                known.add(item["identifier"])
                added += 1
        self._save_playlist(items)
        self.status.set(f"Добавлено в «{self.current_playlist.get()}»: {added}")

    def _download_selected(self):
        chosen = self.tree.selection()
        if not chosen:
            messagebox.showinfo("Загрузка", "Выбери один или несколько результатов.")
            return
        items = [self.selected[iid] for iid in chosen if iid in self.selected]
        self.progress.start(12)
        self.status.set(f"Подготовка загрузки: {len(items)} элементов…")
        threading.Thread(target=self._download_worker, args=(items,), daemon=True).start()

    def _download_worker(self, items):
        os.makedirs(self.download_dir, exist_ok=True)
        ok, skipped, failed = 0, 0, 0
        for item in items:
            ident = item["identifier"]
            try:
                req = urllib.request.Request(META + urllib.parse.quote(ident, safe=""), headers={"User-Agent": "UniversalMusicLibrary/1.0"})
                with urllib.request.urlopen(req, timeout=30) as response:
                    meta = json.loads(response.read().decode("utf-8"))
                metadata = meta.get("metadata", {})
                if not (metadata.get("licenseurl") or metadata.get("license_url")):
                    skipped += 1
                    continue
                ext = self.format_var.get().lower()
                candidates = [f for f in meta.get("files", []) if f.get("name", "").lower().endswith("." + ext)]
                if not candidates:
                    skipped += 1
                    continue
                fileinfo = max(candidates, key=lambda f: int(f.get("size", 0) or 0))
                filename = fileinfo["name"]
                target = Path(self.download_dir) / Path(filename).name
                if target.exists():
                    skipped += 1
                    continue
                url = "https://archive.org/download/" + urllib.parse.quote(ident, safe="") + "/" + urllib.parse.quote(filename, safe="/")
                req = urllib.request.Request(url, headers={"User-Agent": "UniversalMusicLibrary/1.0"})
                with urllib.request.urlopen(req, timeout=60) as response, open(target, "wb") as out:
                    while True:
                        chunk = response.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                ok += 1
                self.events.put(("status", f"Скачано: {target.name}"))
            except Exception:
                failed += 1
        self.events.put(("download_done", ok, skipped, failed))

    def _poll_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "search":
                    self.progress.stop()
                    docs, error = event[1], event[2]
                    for row in self.tree.get_children():
                        self.tree.delete(row)
                    self.selected.clear()
                    for i, doc in enumerate(docs):
                        ident = doc.get("identifier", "")
                        title = doc.get("title", ident)
                        creator = doc.get("creator", "")
                        if isinstance(creator, list):
                            creator = ", ".join(str(x) for x in creator[:2])
                        year = str(doc.get("year", ""))[:4]
                        iid = str(i)
                        self.selected[iid] = {"identifier": ident, "title": title, "creator": str(creator)}
                        self.tree.insert("", "end", iid=iid, values=(title, creator, year, ident))
                    self.status.set("Ошибка поиска: " + error if error else f"Найдено элементов: {len(docs)}. Выбери нужные строки.")
                elif event[0] == "status":
                    self.status.set(event[1])
                elif event[0] == "download_done":
                    self.progress.stop()
                    _, ok, skipped, failed = event
                    self.status.set(f"Готово. Скачано: {ok} · пропущено: {skipped} · ошибок: {failed}")
                    messagebox.showinfo("Загрузки завершены", f"Скачано: {ok}\nПропущено (нет подходящего файла/уже есть): {skipped}\nОшибок: {failed}")
        except queue.Empty:
            pass
        self.root.after(120, self._poll_events)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()

if __name__ == "__main__":
    main()
