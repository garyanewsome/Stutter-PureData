"""A tiny writer for Pure Data patch files, so connections are made by name
and not by counting boxes. Patches are plain text: `#X obj x y name args;` per
box and `#X connect from outlet to inlet;` per cable, numbered in order."""


def _escape(text: str) -> str:
    """Inside a box, $ ; and , are written with a backslash in the file."""
    return text.replace("$", "\\$").replace(";", " \\;").replace(",", " \\,")


class Patch:
    def __init__(self, name="patch", size=(900, 700)):
        self.name = name
        self.size = size
        self.boxes: list[str] = []
        self.ids: dict[str, int] = {}
        self.cables: list[tuple[str, int, str, int]] = []

    def _add(self, key: str, line: str) -> str:
        if key in self.ids:
            raise ValueError(f"duplicate box name {key!r}")
        self.ids[key] = len(self.boxes)
        self.boxes.append(line)
        return key

    def obj(self, key, x, y, text):
        return self._add(key, f"#X obj {x} {y} {_escape(text)};")

    def msg(self, key, x, y, text):
        return self._add(key, f"#X msg {x} {y} {_escape(text)};")

    def comment(self, key, x, y, text):
        return self._add(key, f"#X text {x} {y} {_escape(text)};")

    def raw(self, key, line):
        """A box written out in full (GUI objects like tgl, nbx, hradio)."""
        return self._add(key, line)

    def connect(self, src, outlet, dst, inlet=0):
        self.cables.append((src, outlet, dst, inlet))

    def chain(self, *keys):
        """Connects each box's first outlet to the next box's first inlet."""
        for a, b in zip(keys, keys[1:]):
            self.connect(a, 0, b, 0)

    def text(self) -> str:
        w, h = self.size
        lines = [f"#N canvas 0 50 {w} {h} 12;", *self.boxes]
        for src, outlet, dst, inlet in self.cables:
            lines.append(f"#X connect {self.ids[src]} {outlet} {self.ids[dst]} {inlet};")
        return "\n".join(lines) + "\n"

    def write(self, path):
        with open(path, "w") as f:
            f.write(self.text())
