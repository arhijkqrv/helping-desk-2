"""Read the cells of an .xlsx file with the standard library only.

An .xlsx file is a zip archive of XML files: the texts are in xl/sharedStrings.xml and
every sheet is in xl/worksheets/. Reading them directly means the project needs no
extra package (such as openpyxl) to import a survey exported from Google Forms or Excel.
"""

import re
import zipfile
import xml.etree.ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "p": "http://schemas.openxmlformats.org/package/2006/relationships"}


def text_of(node) -> str:
    return "".join(t.text or "" for t in node.iter("{%s}t" % NS["m"]))


def column_number(ref: str) -> int:
    number = 0
    for letter in re.match(r"[A-Z]+", ref).group(0):
        number = number * 26 + ord(letter) - 64
    return number


def read(path: str) -> dict[str, list[list[str]]]:
    """{sheet name: rows}, every row as a list of cell texts (empty string for an empty cell)."""
    with zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = [text_of(item) for item in root.findall("m:si", NS)]
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {rel.get("Id"): rel.get("Target") for rel in rels.findall("p:Relationship", NS)}
        sheets = {}
        for sheet in workbook.find("m:sheets", NS):
            part = targets[sheet.get("{%s}id" % NS["r"])].lstrip("/")
            part = part if part.startswith("xl/") else "xl/" + part
            root = ET.fromstring(archive.read(part))
            rows = []
            for row in root.find("m:sheetData", NS).findall("m:row", NS):
                cells = {}
                for cell in row.findall("m:c", NS):
                    kind, value = cell.get("t"), cell.find("m:v", NS)
                    if kind == "s" and value is not None:
                        content = shared[int(value.text)]
                    elif kind == "inlineStr":
                        content = text_of(cell)
                    elif value is not None:
                        content = value.text or ""
                    else:
                        content = ""
                    cells[column_number(cell.get("r"))] = content
                if cells:
                    rows.append([cells.get(i, "") for i in range(1, max(cells) + 1)])
            sheets[sheet.get("name")] = rows
        return sheets
