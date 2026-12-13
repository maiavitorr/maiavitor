"""Extrai metadados de um projeto .3mf do Bambu Studio (para títulos/descrições verídicos)."""
from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET


@dataclass
class PrintInfo:
    name: str = ""
    printer_model: str = ""
    nozzle_mm: float | None = None
    layer_height_mm: float | None = None
    filaments: list[str] = field(default_factory=list)       # ex.: "PLA Matte"
    colors: list[str] = field(default_factory=list)          # hex
    infill: str = ""
    bed: str = ""
    est_time_s: float | None = None                          # só existe se o 3mf foi fatiado
    est_weight_g: float | None = None
    source: str = ""

    def facts(self) -> dict:
        """Somente fatos conhecidos — é o que alimenta o gerador de texto (nada é inventado).

        Filamentos/cores são os configurados no projeto; num 3mf não fatiado não dá para saber
        quais slots do AMS foram de fato usados na peça.
        """
        d = {
            "nome_do_modelo": self.name,
            "impressora": self.printer_model,
            "bico_mm": self.nozzle_mm,
            "altura_de_camada_mm": self.layer_height_mm,
            "filamentos_do_projeto": self.filaments,
            "cores_hex_do_projeto": self.colors,
            "preenchimento": self.infill,
            "mesa": self.bed,
            "tempo_estimado_s": self.est_time_s,
            "peso_estimado_g": self.est_weight_g,
        }
        return {k: v for k, v in d.items() if v not in (None, "", [])}


def _first(v):
    return v[0] if isinstance(v, list) and v else v


def _clean_name(raw: str) -> str:
    stem = re.sub(r"\.(stl|3mf|step|obj)$", "", raw, flags=re.I)
    while True:                                   # "dog candle-5_fixed" -> "dog candle"
        new = re.sub(r"[_\-\s]+(fixed|final|v\d+|\d+)$", "", stem, flags=re.I)
        if new == stem:
            break
        stem = new
    return re.sub(r"[_]+", " ", stem).strip()


def read_3mf(path: str | Path) -> PrintInfo:
    path = Path(path)
    info = PrintInfo(source=path.name)
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())

        if "Metadata/model_settings.config" in names:
            root = ET.fromstring(z.read("Metadata/model_settings.config"))
            for obj in root.iter("object"):
                for m in obj.findall("metadata"):
                    if m.get("key") == "name" and m.get("value"):
                        info.name = _clean_name(m.get("value"))
                        break
                if info.name:
                    break

        if "Metadata/project_settings.config" in names:
            ps = json.loads(z.read("Metadata/project_settings.config"))
            info.printer_model = ps.get("printer_model", "") or ""
            nz = _first(ps.get("nozzle_diameter"))
            info.nozzle_mm = float(nz) if nz else None
            lh = ps.get("layer_height")
            info.layer_height_mm = float(lh) if lh else None
            info.infill = ps.get("sparse_infill_density", "") or ""
            info.bed = ps.get("curr_bed_type", "") or ""
            types = ps.get("filament_type") or []
            ids = ps.get("filament_settings_id") or []
            # "Bambu PLA Matte @BBL A1" -> "PLA Matte"
            for t, sid in zip(types, ids or types):
                label = re.sub(r"\s*@.*$", "", str(sid)).replace("Bambu ", "").replace("Generic ", "").strip()
                info.filaments.append(label or str(t))
            info.colors = list(ps.get("filament_colour") or [])

        # Só presente quando o projeto foi fatiado e exportado com o G-code.
        if "Metadata/slice_info.config" in names:
            root = ET.fromstring(z.read("Metadata/slice_info.config"))
            for m in root.iter("metadata"):
                if m.get("key") == "prediction" and m.get("value"):
                    info.est_time_s = float(m.get("value"))
                elif m.get("key") == "weight" and m.get("value"):
                    info.est_weight_g = float(m.get("value"))
    return info


def extract_thumbnail(path: str | Path, dest: str | Path) -> Path | None:
    """Salva a imagem da placa (Metadata/plate_1.png) — útil como miniatura de vídeo longo."""
    with zipfile.ZipFile(path) as z:
        for cand in ("Metadata/plate_1.png", "Auxiliaries/.thumbnails/thumbnail_middle.png"):
            if cand in z.namelist():
                dest = Path(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(cand))
                return dest
    return None
