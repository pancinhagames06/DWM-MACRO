"""tkinter falso, só para testar a lógica da interface sem tela.

Imita o suficiente da API usada em dmo_macro/gui: variáveis com trace,
Treeview com seleção, Listbox, Text, Canvas, PhotoImage (valida PNG).
Não verifica aparência nem layout — isso só no Windows de verdade.
"""
from __future__ import annotations

import base64
import sys
import types


class TclError(Exception):
    pass


class Variable:
    def __init__(self, master=None, value=None):
        self._v = value
        self._cbs = []

    def get(self):
        return self._v

    def set(self, v):
        self._v = v
        for cb in list(self._cbs):
            cb("name", "", "write")

    def trace_add(self, mode, cb):
        self._cbs.append(cb)
        return f"cb{len(self._cbs)}"


class StringVar(Variable):
    def __init__(self, master=None, value=""):
        super().__init__(master, value)

    def set(self, v):
        super().set(str(v))


class BooleanVar(Variable):
    def __init__(self, master=None, value=False):
        super().__init__(master, bool(value))

    def set(self, v):
        super().set(bool(v))


class IntVar(Variable):
    pass


class DoubleVar(Variable):
    pass


class Widget:
    _counter = 0

    def __init__(self, master=None, **kw):
        self.master = master
        self.opts = dict(kw)
        self.bindings = {}
        self._state = set()
        self.children_list = []
        if master is not None and hasattr(master, "children_list"):
            master.children_list.append(self)

    # geometria
    def pack(self, **kw):
        self.pack_opts = kw
        if self.master is not None:
            if not hasattr(self.master, "pack_order"):
                self.master.pack_order = []
            self.master.pack_order.append(self)
    def grid(self, **kw): return None
    def place(self, **kw): return None
    def columnconfigure(self, *a, **kw): return None
    def rowconfigure(self, *a, **kw): return None

    # opções
    def configure(self, **kw):
        self.opts.update(kw)
    config = configure

    def cget(self, k):
        return self.opts.get(k)

    def __getitem__(self, k):
        return self.opts.get(k)

    def bind(self, seq, fn=None, add=None):
        self.bindings[seq] = fn

    def state(self, spec=None):
        if spec is None:
            return tuple(self._state)
        for s in spec:
            if s.startswith("!"):
                self._state.discard(s[1:])
            else:
                self._state.add(s)

    def instate(self, spec):
        return all((s[1:] not in self._state) if s.startswith("!") else (s in self._state) for s in spec)

    # janela
    def after(self, ms, fn=None, *args):
        root = _root_of(self)
        root._after.append((ms, fn, args))
        return f"after#{len(root._after)}"

    def after_cancel(self, i): return None
    def bind_all(self, seq, fn=None, add=None): _root_of(self).opts[f"all{seq}"] = fn
    def unbind_all(self, seq): _root_of(self).opts.pop(f"all{seq}", None)
    def winfo_height(self): return 100
    def winfo_width(self): return 100
    def winfo_screenwidth(self): return 1920
    def winfo_screenheight(self): return 1080
    def destroy(self): self.opts["destroyed"] = True
    def focus_set(self): return None
    def grab_set(self): return None
    def transient(self, m=None): return None
    def title(self, t=None): self.opts["title"] = t
    def geometry(self, g=None): self.opts["geometry"] = g
    def minsize(self, *a): return None
    def protocol(self, name, fn): self.opts[f"protocol_{name}"] = fn
    def option_add(self, *a): return None
    def mainloop(self): return None
    def update(self): return None
    def update_idletasks(self): return None
    def attributes(self, *a): return None
    def bell(self): return None
    def wm_frame(self): return "0x1a2b"
    def iconbitmap(self, *a, **kw): self.opts["icon"] = kw.get("default") or (a[0] if a else None)
    def withdraw(self): self.opts["withdrawn"] = True


def _root_of(w):
    while getattr(w, "master", None) is not None:
        w = w.master
    if not hasattr(w, "_after"):
        w._after = []
    return w


class Tk(Widget):
    def __init__(self, *a, **kw):
        super().__init__(None, **kw)
        self._after = []

    def run_after(self, rounds=1):
        """Executa os callbacks agendados com after() (cada um reagenda o próximo)."""
        for _ in range(rounds):
            pending, self._after = self._after, []
            for _ms, fn, args in pending:
                if fn:
                    fn(*args)


class Toplevel(Widget):
    pass


class Frame(Widget):
    pass


class Label(Widget):
    pass


class Canvas(Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.items = {}
        self._n = 0

    def _new(self, kind, *a, **kw):
        self._n += 1
        self.items[self._n] = (kind, a, kw)
        return self._n

    def create_image(self, *a, **kw): return self._new("image", *a, **kw)
    def create_rectangle(self, *a, **kw): return self._new("rect", *a, **kw)
    def create_text(self, *a, **kw): return self._new("text", *a, **kw)
    def create_window(self, *a, **kw): return self._new("window", *a, **kw)
    def itemconfigure(self, i, **kw): self.items[i][2].update(kw)
    def bbox(self, *a): return (0, 0, 100, 100)
    def yview_scroll(self, n, what): self.opts["scrolled"] = self.opts.get("scrolled", 0) + n
    def yview(self, *a): return None
    def coords(self, i, *a): self.items[i] = (self.items[i][0], a, self.items[i][2])

    def delete(self, *ids):
        if "all" in ids:
            self.items.clear()
        for i in ids:
            self.items.pop(i, None)


class Listbox(Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.rows = []
        self._sel = ()

    def insert(self, idx, *vals):
        self.rows.extend(vals)

    def delete(self, a, b=None):
        self.rows = []
        self._sel = ()

    def itemconfig(self, i, **kw):
        if not 0 <= i < len(self.rows):
            raise TclError("item fora da lista")

    def curselection(self):
        return self._sel

    def select(self, i):
        self._sel = (i,)


class Text(Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.lines = []

    def insert(self, idx, text, *tags):
        self.lines.extend(text.splitlines())

    def delete(self, a, b=None):
        n = int(str(b).split(".")[0]) if b else len(self.lines)
        self.lines = self.lines[n - 1:]

    def index(self, i):
        return f"{len(self.lines) + 1}.0"

    def see(self, i): return None
    def tag_configure(self, *a, **kw): return None
    def yview(self, *a): return None


class PhotoImage:
    def __init__(self, master=None, data=None, **kw):
        raw = base64.b64decode(data)
        if not raw.startswith(b"\x89PNG"):
            raise TclError("dados não são PNG")
        self.data = data


# ------------------------------------------------------------------ ttk
class Style:
    def __init__(self, master=None): pass
    def theme_use(self, name=None): return "clam"
    def configure(self, *a, **kw): return None
    def map(self, *a, **kw): return None


class Notebook(Widget):
    def add(self, child, **kw):
        self.opts.setdefault("tabs", []).append(kw.get("text"))


class LabelFrame(Widget):
    pass


class TtkLabel(Widget):
    pass


class Button(Widget):
    def invoke(self):
        cmd = self.opts.get("command")
        return cmd() if cmd else None


class Entry(Widget):
    pass


class Spinbox(Widget):
    pass


class Combobox(Widget):
    pass


class Checkbutton(Widget):
    pass


class Radiobutton(Widget):
    pass


class Scrollbar(Widget):
    def set(self, *a): return None


class Treeview(Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.rows = {}
        self.order = []
        self._sel = ()

    def heading(self, *a, **kw): return None
    def column(self, *a, **kw): return None

    def insert(self, parent, index, iid=None, values=()):
        iid = iid or f"I{len(self.order)}"
        self.rows[iid] = tuple(values)
        self.order.append(iid)
        return iid

    def get_children(self, item=""):
        return tuple(self.order)

    def delete(self, *iids):
        for i in iids:
            self.rows.pop(i, None)
            if i in self.order:
                self.order.remove(i)
        self._sel = tuple(s for s in self._sel if s in self.rows)

    def selection(self):
        return self._sel

    def selection_set(self, iid):
        if iid not in self.rows:
            raise TclError(f"item {iid} inexistente")
        self._sel = (iid,)
        fn = self.bindings.get("<<TreeviewSelect>>")
        if fn:
            fn(None)

    def item(self, iid, **kw):
        if "values" in kw:
            self.rows[iid] = tuple(kw["values"])
        return {"values": self.rows.get(iid)}


class Calls:
    """Registro das caixas de diálogo e respostas programadas."""
    answers: dict = {}
    log: list = []


def _dialog(name, default=None):
    def fn(*a, **kw):
        Calls.log.append((name, a, kw))
        return Calls.answers.get(name, default)
    return fn


def install():
    tk = types.ModuleType("tkinter")
    for n, obj in dict(Tk=Tk, Toplevel=Toplevel, Frame=Frame, Label=Label, Canvas=Canvas, Listbox=Listbox,
                       Text=Text, PhotoImage=PhotoImage, StringVar=StringVar, BooleanVar=BooleanVar,
                       IntVar=IntVar, DoubleVar=DoubleVar, TclError=TclError, Variable=Variable).items():
        setattr(tk, n, obj)
    ttk = types.ModuleType("tkinter.ttk")
    for n, obj in dict(Style=Style, Notebook=Notebook, Frame=Frame, LabelFrame=LabelFrame, Label=TtkLabel,
                       Button=Button, Entry=Entry, Spinbox=Spinbox, Combobox=Combobox, Checkbutton=Checkbutton,
                       Radiobutton=Radiobutton, Scrollbar=Scrollbar, Treeview=Treeview).items():
        setattr(ttk, n, obj)
    mb = types.ModuleType("tkinter.messagebox")
    mb.askyesno = _dialog("askyesno", False)
    mb.askokcancel = _dialog("askokcancel", True)
    mb.showerror = _dialog("showerror")
    mb.showinfo = _dialog("showinfo")
    fd = types.ModuleType("tkinter.filedialog")
    fd.askopenfilename = _dialog("askopenfilename", "")
    tk.ttk, tk.messagebox, tk.filedialog = ttk, mb, fd
    sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.messagebox": mb, "tkinter.filedialog": fd})
    for m in [m for m in sys.modules if m.startswith("dmo_macro.gui.") and m != "dmo_macro.gui.services"]:
        del sys.modules[m]
    return Calls
