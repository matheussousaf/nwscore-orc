from fastapi import FastAPI, File, UploadFile, HTTPException
from dotenv import load_dotenv
import boto3
import os
import json
from typing import List, Dict, Any
from extract import extract_groups

load_dotenv()


app = FastAPI()

# init Textract client (assumes AWS creds in env)
textract = boto3.client(
    "textract",
    "us-east-1",
    aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
)

def extract_raid_stats(textract_response: dict) -> List[Dict[str, Any]]:
    blocks = textract_response.get("Blocks", [])
    # index by Id and collect LINE blocks
    id_map = {b["Id"]: b for b in blocks}
    line_blocks = [b for b in blocks if b["BlockType"] == "LINE"]
    tables = [b for b in blocks if b["BlockType"] == "TABLE"]
    valid_groups = {f"Group {i}" for i in range(1, 11)} | {"DPS"}
    result: List[Dict[str, Any]] = []

    for table in tables:
        # find the group header LINE just above this table
        tb = table["Geometry"]["BoundingBox"]
        header = None
        for line in line_blocks:
            lb = line["Geometry"]["BoundingBox"]
            # within horizontal span and just above (within 0.05 of top)
            if (lb["Left"] >= tb["Left"] - 0.01 and
                lb["Left"] <= tb["Left"] + tb["Width"] - 0.01 and
                0 < tb["Top"] - lb["Top"] < 0.05):
                text = line["Text"].strip()
                if text in valid_groups:
                    header = text
                    break
        if not header:
            continue

        # collect CELLs for this table
        cell_ids = []
        for rel in table.get("Relationships", []):
            if rel["Type"] == "CHILD":
                cell_ids.extend(rel["Ids"])
        cells = [id_map[c] for c in cell_ids if id_map[c]["BlockType"] == "CELL"]

        # group cells by row index
        rows_map: Dict[int, List[dict]] = {}
        for cell in cells:
            rows_map.setdefault(cell["RowIndex"], []).append(cell)

        group_data = {"group": header, "rows": []}

        # process data rows (skip header row index=1)
        for r in sorted(k for k in rows_map if k > 1):
            row_cells = sorted(rows_map[r], key=lambda c: c["ColumnIndex"])
            texts: List[str] = []
            for cell in row_cells:
                txt = ""
                for rel in cell.get("Relationships", []):
                    if rel["Type"] == "CHILD":
                        for wid in rel["Ids"]:
                            blk = id_map[wid]
                            if blk["BlockType"] == "WORD":
                                txt += blk["Text"]
                texts.append(txt)
            if len(texts) < 6:
                continue
            name, kills, deaths, assists, healing, damage = texts[:6]
            try:
                # Clean up the damage value by removing commas
                damage_clean = damage.replace(",", "")
                row = {
                    "name": name,
                    "kills": int(kills),
                    "deaths": int(deaths),
                    "assists": int(assists),
                    "healing": int(healing),
                    "damage": int(damage_clean),
                }
            except ValueError:
                continue
            group_data["rows"].append(row)

        result.append(group_data)

    return result

def extract_table(bytes_data: bytes):
    resp = textract.analyze_document(
        Document={"Bytes": bytes_data},
        FeatureTypes=["TABLES", "LAYOUT"],
    )
    
    with open("textract_resp.json", "w", encoding="utf-8") as f:
        json.dump(resp, f, ensure_ascii=False, indent=2)
    
    return extract_groups(resp)

@app.post("/parse-table")
async def parse_table_endpoint(file: UploadFile = File(...)):
    data = await file.read()
    try:
        groups = extract_table(data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return {"groups": groups}
