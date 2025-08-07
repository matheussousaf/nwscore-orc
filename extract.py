from typing import List, Dict, Any
import re
from collections import defaultdict

GROUP_RE = re.compile(r'^(?:Group\s*\d+|GR\d+|DPS)$', re.IGNORECASE)
HEADER_RE = re.compile(r'\bKills\b.*\bDeaths\b.*\bAssists\b', re.IGNORECASE)
STATS_NAMES = {"Kills", "Deaths", "Assists", "Healing", "Damage"}

def extract_groups(textract_response: Dict[str, Any]) -> List[Dict[str, Any]]:
    blocks = textract_response.get("Blocks", [])
    groups = _parse_from_tables(blocks)
    return groups if groups else _parse_from_lines(blocks)

def _parse_from_tables(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    id_map = {b["Id"]: b for b in blocks}
    tables = [b for b in blocks if b.get("BlockType") == "TABLE"]
    out = []
    for table in tables:
        rel = next((r for r in table.get("Relationships", []) if r["Type"]=="CHILD"), None)
        if not rel: continue
        rows_map: Dict[int, Dict[int, str]] = defaultdict(dict)
        for cid in rel["Ids"]:
            cell = id_map[cid]
            if cell.get("BlockType") != "CELL": continue
            r, c = cell["RowIndex"], cell["ColumnIndex"]
            txt = ""
            for rr in cell.get("Relationships", []):
                if rr["Type"] == "CHILD":
                    words = [id_map[w] for w in rr["Ids"]]
                    words.sort(key=lambda w: w["Geometry"]["BoundingBox"]["Left"])
                    txt = " ".join(w.get("Text","") for w in words).strip()
                    break
            rows_map[r][c] = txt
        hdr = rows_map.get(1, {})
        label = next((t for t in hdr.values() if GROUP_RE.match(t)), None)
        if not label: continue
        stat_cols = sorted(c for c,t in hdr.items() if t in STATS_NAMES)
        if len(stat_cols) != 5: continue
        first_data = rows_map.get(2, {})
        name_cols = [c for c,t in first_data.items() if t and not t.replace(",","").isdigit()]
        if not name_cols: continue
        name_col = min(name_cols)
        grp = {"group": label, "rows": []}
        for r in sorted(rows_map):
            if r == 1: continue
            row = rows_map[r]
            name = row.get(name_col, "").strip()
            if not name: continue
            entry = {"name": name}
            ok = True
            for key, col in zip(["kills","deaths","assists","healing","damage"], stat_cols):
                val = row.get(col,"").replace(",", "")
                if not val.isdigit():
                    ok = False
                    break
                entry[key] = int(val)
            if ok:
                grp["rows"].append(entry)
        if grp["rows"]:
            out.append(grp)
    return sorted(out, key=_sort_key)

def _parse_from_lines(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    entries = []
    for b in blocks:
        if b.get("BlockType") != "LINE" or not b.get("Geometry"):
            continue
        bb = b["Geometry"]["BoundingBox"]
        y = bb["Top"] + bb["Height"] / 2
        x = bb["Left"] + bb["Width"] / 2
        t = b.get("Text", "").strip()
        if t:
            entries.append((y, x, t))
    if not entries:
        return []
    entries.sort(key=lambda e: e[0])
    rows = []
    delta = 0.005
    for y, x, t in entries:
        if not rows or abs(y - rows[-1][0][0]) > delta:
            rows.append([(y, x, t)])
        else:
            rows[-1].append((y, x, t))
    sorted_rows = [[t for _,_,t in sorted(r, key=lambda e: e[1])] for r in rows]
    out = []
    current = None
    for cells in sorted_rows:
        first = cells[0].upper()
        if first.startswith("ROLE") or first.startswith("TOTAL"):
            break
        if len(cells) == 1 and GROUP_RE.match(cells[0]):
            if current:
                out.append(current)
            current = {"group": cells[0], "rows": []}
            continue
        if HEADER_RE.search(" ".join(cells)):
            continue
        if current and len(cells) >= 6:
            name = cells[0]
            try:
                stats = [int(re.sub(r'[^\d]', '', n)) for n in cells[1:6]]
            except:
                continue
            k, d, a, h, dm = stats
            current["rows"].append({
                "name": name,
                "kills": k,
                "deaths": d,
                "assists": a,
                "healing": h,
                "damage": dm
            })
    if current:
        out.append(current)
    return sorted(out, key=_sort_key)

def _sort_key(g: Dict[str, Any]) -> Any:
    lab = g["group"].upper()
    if lab == "DPS":
        return float("inf")
    m = re.search(r'\d+', lab)
    return int(m.group()) if m else float("inf")
