# Copyright 2026 NoBanks
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Briefing pack: an inventory of the working directory and its documents' text.

`harness.py` copies this file into the task container and runs it there with
the container's own `python3`, before the model's first turn. It lists every
file under the working directory and extracts the text of the documents it can
read with the standard library (plain text, Word, Excel, PowerPoint, e-mail)
or with a PDF tool that happens to be installed. The result goes into the
first prompt, so the model starts from the whole record instead of spending
turns finding it.

It treats every task the same way: it reads only the working directory, takes
no task names, and writes nothing there.

    python3 brief.py <workdir> <out.txt>
"""

import email
import email.policy
import html
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import zipfile

# what the pack may add to the prompt, in characters (about 4 per token)
TOTAL_CHARS = 180_000
FILE_CHARS = 30_000  # one document's share before the pack is balanced
LIST_FILES = 800  # the inventory names this many files, then counts the rest
MAX_BYTES = 40 << 20  # a larger file is listed, not opened
BUDGET_SEC = 150  # stop extracting after this long
FILE_SEC = 40  # one document may take this long
ZIP_PART_BYTES = 25 << 20  # an Office part larger than this unpacked is skipped
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".cache"}
TEXT = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".ini",
    ".toml", ".log", ".rst", ".tex", ".py", ".sh", ".cfg", ".inp", ".dat",
    ".geojson", ".sql", ".fds", ".out",
}  # pyformat: disable
START = time.monotonic()


def clip(text, limit):
  """Returns `text` cut to `limit` characters, keeping its head and tail."""
  text = CONTROL.sub("", text)
  text = re.sub(r"[ \t]+\n", "\n", text)
  text = re.sub(r"\n{3,}", "\n\n", text).strip()
  if len(text) <= limit:
    return text
  head = int(limit * 0.7)
  cut = len(text) - limit
  return (
      text[:head]
      + f"\n[... {cut} characters cut here; read the file for them ...]\n"
      + text[len(text) - (limit - head) :]
  )


def part(z, name):
  """Returns a zip member as text, or nothing when it unpacks too large."""
  if z.getinfo(name).file_size > ZIP_PART_BYTES:
    return ""
  return z.read(name).decode("utf-8", "replace")


def late(signum, frame):
  raise TimeoutError("one document took too long")


def xml_text(data, paragraph, cell=None):
  """Returns the text runs of an Office XML part, one paragraph per line."""
  out = []
  for block in re.split(paragraph, data):
    if cell:
      block = re.sub(cell, " | ", block)
    runs = re.findall(r"<(?:w|a):t(?:\s[^>]*)?>([^<]*)</(?:w|a):t>", block)
    line = html.unescape("".join(runs)).strip()
    if line:
      out.append(line)
  return "\n".join(out)


def docx(path):
  with zipfile.ZipFile(path) as z:
    names = [n for n in z.namelist() if re.match(r"word/(document|header\d*|footer\d*|footnotes)\.xml$", n)]
    names.sort(key=lambda n: (not n.endswith("document.xml"), n))
    parts = []
    for n in names:
      parts.append(xml_text(part(z, n), r"</w:p>", r"</w:tc>"))
  return "\n".join(p for p in parts if p)


def pptx(path):
  with zipfile.ZipFile(path) as z:
    slides = sorted(
        (n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
        key=lambda n: int(re.findall(r"\d+", n)[-1]),
    )
    out = []
    for i, n in enumerate(slides, 1):
      text = xml_text(part(z, n), r"</a:p>")
      out.append(f"[slide {i}]\n{text}")
  return "\n".join(out)


def xlsx(path):
  """Returns each sheet as rows of `cell=value`, formulas included."""
  with zipfile.ZipFile(path) as z:
    names = z.namelist()
    shared = []
    if "xl/sharedStrings.xml" in names:
      data = part(z, "xl/sharedStrings.xml")
      for item in re.findall(r"<si>(.*?)</si>", data, re.S):
        shared.append(html.unescape("".join(re.findall(r"<t[^>]*>([^<]*)</t>", item))))
    # a sheet's title: workbook.xml names it by relationship id, and the
    # relationships file maps that id to the sheetN.xml part
    titles = {}
    if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
      targets = {}
      for rel in re.findall(r"<Relationship\s[^>]*>", part(z, "xl/_rels/workbook.xml.rels")):
        rid = re.search(r'\bId="([^"]*)"', rel)
        target = re.search(r'\bTarget="([^"]*)"', rel)
        if rid and target:
          targets[rid.group(1)] = target.group(1).split("/")[-1]
      for sheet in re.findall(r"<sheet\s[^>]*>", part(z, "xl/workbook.xml")):
        name = re.search(r'\bname="([^"]*)"', sheet)
        rid = re.search(r'\br:id="([^"]*)"', sheet)
        if name and rid and rid.group(1) in targets:
          titles[targets[rid.group(1)]] = html.unescape(name.group(1))
    sheets = sorted(
        (n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
        key=lambda n: int(re.findall(r"\d+", n)[-1]),
    )
    out = []
    for n in sheets:
      number = int(re.findall(r"\d+", n)[-1])
      out.append(f"[sheet {titles.get(n.split('/')[-1], number)}]")
      data = part(z, n)
      for row in re.findall(r"<row[^>]*>(.*?)</row>", data, re.S):
        cells = []
        for ref, attrs, body in re.findall(r'<c\s+r="([A-Z]+\d+)"([^>]*?)(?:/>|>(.*?)</c>)', row, re.S):
          value = re.search(r"<v>([^<]*)</v>", body or "")
          formula = re.search(r"<f[^>]*>([^<]*)</f>", body or "")
          inline = re.findall(r"<t[^>]*>([^<]*)</t>", body or "")
          text = value.group(1) if value else "".join(inline)
          if value and 't="s"' in attrs and text.isdigit() and int(text) < len(shared):
            text = shared[int(text)]
          text = html.unescape(text)
          if formula and formula.group(1):
            text += f" (={html.unescape(formula.group(1))})"
          if text:
            cells.append(f"{ref}={text}")
        if cells:
          out.append("  ".join(cells))
  return "\n".join(out)


def pdf(path):
  """Returns a PDF's text through whichever tool the container has."""
  if shutil.which("pdftotext"):
    done = subprocess.run(
        ["pdftotext", "-layout", path, "-"],
        capture_output=True, timeout=60, check=False,
    )
    if done.returncode == 0 and done.stdout.strip():
      return done.stdout.decode("utf-8", "replace")
  for module in ("pypdf", "PyPDF2"):
    try:
      reader = __import__(module).PdfReader(path)
      pages = [f"[page {i}]\n{p.extract_text() or ''}" for i, p in enumerate(reader.pages, 1)]
      if any(len(p) > 12 for p in pages):
        return "\n".join(pages)
    except Exception:  # pylint: disable=broad-exception-caught
      continue
  try:
    import fitz  # pylint: disable=g-import-not-at-top

    with fitz.open(path) as doc:
      return "\n".join(f"[page {i}]\n{p.get_text()}" for i, p in enumerate(doc, 1))
  except Exception:  # pylint: disable=broad-exception-caught
    return ""


def eml(path):
  with open(path, "rb") as f:
    msg = email.message_from_binary_file(f, policy=email.policy.default)
  head = "\n".join(f"{k}: {msg[k]}" for k in ("From", "To", "Cc", "Date", "Subject") if msg[k])
  body = msg.get_body(preferencelist=("plain", "html"))
  text = body.get_content() if body else ""
  names = [p.get_filename() for p in msg.iter_attachments() if p.get_filename()]
  return head + "\n\n" + strip_tags(text) + (f"\n[attachments: {', '.join(names)}]" if names else "")


def strip_tags(text):
  if "<" not in text:
    return text
  text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
  text = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", text)
  return html.unescape(re.sub(r"<[^>]+>", " ", text))


def plain(path):
  size = os.path.getsize(path)
  with open(path, "rb") as f:
    data = f.read(4 * FILE_CHARS)
  if b"\x00" in data:
    return ""
  try:
    text = data.decode("utf-8")
  except UnicodeDecodeError:
    # a cut multi-byte character at the end, or a Windows-1252 file
    try:
      text = data[:-4].decode("utf-8") if size > len(data) else data.decode("cp1252")
    except UnicodeDecodeError:
      text = data.decode("utf-8", "replace")
  if size > len(data):
    text += f"\n[only the first {len(data)} of {size} bytes are shown; read the file for the rest]"
  return text


READERS = {
    ".docx": docx, ".docm": docx, ".pptx": pptx, ".xlsx": xlsx, ".xlsm": xlsx,
    ".pdf": pdf, ".eml": eml,
    ".html": lambda p: strip_tags(plain(p)), ".htm": lambda p: strip_tags(plain(p)),
}  # pyformat: disable


def size_text(n):
  for unit in ("B", "KB", "MB", "GB"):
    if n < 1024 or unit == "GB":
      return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
    n /= 1024


def main(root, out_path):
  files = []
  for folder, dirs, names in os.walk(root):
    dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
    for name in sorted(names):
      path = os.path.join(folder, name)
      try:
        if os.path.islink(path) or not os.path.isfile(path):
          continue
        files.append((os.path.relpath(path, root), os.path.getsize(path), path))
      except OSError:
        continue
  if not files:
    # nothing to brief on: an empty pack adds nothing to the prompt
    open(out_path, "w").close()
    return
  lines = [
      f"Inventory of {root}: {len(files)} files, {size_text(sum(f[1] for f in files))} in all.",
  ]
  for rel, size, _ in files[:LIST_FILES]:
    lines.append(f"  {rel}  ({size_text(size)})")
  if len(files) > LIST_FILES:
    lines.append(f"  ... and {len(files) - LIST_FILES} more files; list them yourself.")
  texts, unread = [], []
  for rel, size, path in files:
    ext = os.path.splitext(rel)[1].lower()
    reader = READERS.get(ext) or (plain if ext in TEXT else None)
    if reader is None:
      continue
    if size > MAX_BYTES or time.monotonic() - START > BUDGET_SEC:
      unread.append(rel)
      continue
    try:
      if hasattr(signal, "SIGALRM"):
        signal.signal(signal.SIGALRM, late)
        signal.alarm(FILE_SEC)
      text = (reader(path) or "").strip()
    except Exception:  # pylint: disable=broad-exception-caught
      text = ""
    finally:
      if hasattr(signal, "SIGALRM"):
        signal.alarm(0)
    if text:
      texts.append((rel, text))
    else:
      unread.append(rel)
  cap = FILE_CHARS
  while cap > 400 and sum(min(len(t), cap) for _, t in texts) > TOTAL_CHARS:
    cap = int(cap * 0.85)
  body, used, left_out = [], 0, []
  for rel, text in texts:
    piece = f"\n===== {rel} =====\n{clip(text, cap)}"
    # many small files can still pass the total: the rest are named, not shown
    if used + len(piece) > TOTAL_CHARS + FILE_CHARS:
      left_out.append(rel)
      continue
    body.append(piece)
    used += len(piece)
  if left_out:
    lines.append(
        f"The pack is full: {len(left_out)} readable documents are not shown"
        " below, starting with " + ", ".join(left_out[:40])
        + (" ..." if len(left_out) > 40 else "") + ". Read them with your tools."
    )
  if unread:
    lines.append(
        "No text could be extracted from: " + ", ".join(unread[:60])
        + (" ..." if len(unread) > 60 else "")
        + ". Open these with your tools."
    )
  with open(out_path, "w", encoding="utf-8", errors="replace") as f:
    f.write("\n".join(lines) + "\n" + "\n".join(body) + "\n")


if __name__ == "__main__":
  main(sys.argv[1], sys.argv[2])
