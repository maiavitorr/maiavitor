#!/usr/bin/env python3
"""
Verifica o projeto .3mf gerado por gerar_projeto.py, lendo o arquivo "do zero":
estrutura do pacote, consistência de ids/arquivos, malhas fechadas, diâmetros medidos
na malha (cortes) contra o nominal, colisões entre peças e limites da mesa.

Uso: python3 verificar_projeto.py TAMPAS_BUCHAS_HASTE_ACO_teste_v2.3mf
"""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
import trimesh
from shapely.geometry import Polygon

NS = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02",
      "p": "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"}
ok = True
LACOS = {"0": 2, "1": 1, "2": 1, "3": 1, "4": 2, "5": 1, "6": 2, "7": 1, "8": 3, "9": 2}   # contornos por dígito


def check(cond, msg):
    global ok
    ok &= bool(cond)
    print(("  OK   " if cond else "  FALHA ") + msg)


def malha(root):
    o = root.find("m:resources", NS).find("m:object", NS)
    me = o.find("m:mesh", NS)
    v = np.array([[float(x.get(k)) for k in "xyz"] for x in me.find("m:vertices", NS)])
    t = np.array([[int(x.get(k)) for k in ("v1", "v2", "v3")] for x in me.find("m:triangles", NS)])
    return o.get("id"), trimesh.Trimesh(v, t, process=False)


def diam_corte(m, z, interno=None):
    """Ø equivalente (pela área) dos contornos do corte em z: devolve [(Ø externo, [Ø furos])]."""
    sec = m.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    p2, _ = sec.to_2D()
    res = []
    for pg in p2.polygons_full:
        de = 2 * np.sqrt(Polygon(pg.exterior).area / np.pi)
        fu = [2 * np.sqrt(Polygon(r).area / np.pi) for r in pg.interiors]
        res.append((de, fu))
    return res


def centros_originais(tipo):
    """Centros (x, y) das 6 peças do arquivo antigo (`projeto_original/Tampas_6un*.3mf` ou `Buchas_6un*.3mf`)."""
    import glob, os
    pasta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "projeto_original")
    arq = glob.glob(os.path.join(pasta, ("Tampas_6un*" if tipo == "tampa" else "Buchas_6un*")))[0]
    root = ET.fromstring(zipfile.ZipFile(arq).read("3D/3dmodel.model"))
    out = set()
    for it in root.find("m:build", NS).findall("m:item", NS):
        v = it.get("transform").split()
        out.add((round(float(v[9]), 1), round(float(v[10]), 1)))
    return out


def verificar_perfil(z, cfg, nome_cfg):
    """Filamento, extruder e mesa do projeto, comparados com o perfil original da A1 (projeto do dachshund)."""
    import json, os
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "AMS_DOG_CANDLE_dachshund_dapple.3mf")
    ps0 = json.loads(zipfile.ZipFile(base).read("Metadata/project_settings.config"))
    ps = json.loads(z.read("Metadata/project_settings.config"))
    print("\n== perfil do projeto (filamento, mesa) contra o original da A1")
    check(set(ps) == set(ps0), f"mesmas {len(ps0)} chaves de configuração do projeto original")
    slot = [i for i, (a, b) in enumerate(zip(ps["filament_type"], ps0["filament_type"])) if a != b]
    ext = {next(md.get("value") for md in o.findall("metadata") if md.get("key") == "extruder") for o in cfg.findall("object")}
    mudou = [k for k in ps if ps[k] != ps0[k]]
    extras = [k for k in mudou if k != "curr_bed_type"]
    print(f"  --   chaves alteradas em relação ao original: {len(mudou)} (curr_bed_type: {ps0['curr_bed_type']!r} → {ps['curr_bed_type']!r})")
    if not slot:
        check(not extras and ext == {"1"}, "sem troca de filamento: só o tipo de mesa pode mudar; peças no filamento 1")
        return
    check(len(slot) == 1, f"troca de filamento em um único slot: {slot[0] + 1}")
    i = slot[0]
    petg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "perfis_bambu", "Generic_PETG_BBL_A1_mesclado.json")))
    check(ext == {str(i + 1)}, f"todas as peças atribuídas ao filamento {i + 1} (extruder={sorted(ext)})")
    fora = [k for k in extras if not (isinstance(ps[k], list) and len(ps[k]) == len(ps0[k])
                                      and all(a == b for j, (a, b) in enumerate(zip(ps[k], ps0[k])) if j != i))]
    check(not fora, f"as outras posições (slots) de todas as listas ficaram intactas ({len(extras)} chaves alteradas só no slot {i + 1})"
          + (f" — FORA: {fora[:5]}" if fora else ""))
    check(all(ps[k][i] == (petg[k][0] if isinstance(petg[k], list) else petg[k])
              for k in extras if k in petg and k not in ("filament_settings_id", "filament_ids", "filament_colour")),
          "valores do slot idênticos ao perfil oficial Generic PETG @BBL A1")
    print(f"  --   slot {i + 1}: {ps['filament_settings_id'][i]} · tipo {ps['filament_type'][i]} · cor {ps['filament_colour'][i]} · "
          f"bico {ps['nozzle_temperature'][i]}°C · fluxo {ps['filament_flow_ratio'][i]} · mesa: cool {ps['cool_plate_temp'][i]} / "
          f"eng {ps['eng_plate_temp'][i]} / smooth-high {ps['hot_plate_temp'][i]} / textured {ps['textured_plate_temp'][i]}")
    check((ps["filament_type"][i], ps["nozzle_temperature"][i], ps["filament_flow_ratio"][i], ps["hot_plate_temp"][i],
           ps["cool_plate_temp"][i]) == ("PETG", "255", "0.95", "80", "0"), "valores oficiais do PETG: 255 °C, fluxo 0,95, placa lisa/high 80 °C, Cool Plate 0 (= sem suporte)")
    outros = [j for j in range(len(ps["filament_type"])) if j != i]
    check(all(ps["filament_settings_id"][j] == ps0["filament_settings_id"][j] for j in outros), "demais slots do AMS iguais ao original")


def origem(k, n):
    """Origem da placa k (0-based) com n placas — regra do Bambu Studio (premissa: o 3MF guarda posições globais)."""
    v = n ** 0.5
    r = int(v + 0.5)
    cols = r + 1 if v > r else r
    return (k % cols) * 256 * 1.2, -(k // cols) * 256 * 1.2


def main_producao(z, nomes, topo, itens, nome_cfg, cfg):
    placas = cfg.findall("plate")
    n = len(placas)
    desc = re.search(r'name="Description">([^<]*)<', z.read("3D/3dmodel.model").decode()).group(1)
    pino = float(re.search(r"pino ([\d.]+)\)", desc).group(1))
    od, furo = map(float, re.search(r"corpo ([\d.]+) / furo ([\d.]+)", desc).groups())
    print(f"\n== PRODUÇÃO · {len(topo)} objetos · {n} placas · declarado no arquivo: pino {pino:.2f} · corpo {od:.2f} · furo {furo:.2f}")
    placa_de = {}
    for k, pl in enumerate(placas):
        for mi in pl.findall("model_instance"):
            placa_de[mi.find("metadata[@key='object_id']").get("value")] = k
    check(len(topo) == len(itens) == len(nome_cfg) == len(placa_de), "contagens iguais (3dmodel, build, model_settings, placas)")
    check(set(nome_cfg) == set(placa_de) == {o.get("id") for o in topo}, "ids consistentes entre os arquivos e atribuídos a uma placa")

    verificar_perfil(z, cfg, nome_cfg)
    pecas = {}
    for o in topo:
        oid = o.get("id")
        comp = o.find("m:components/m:component", NS)
        cam = comp.get("{%s}path" % NS["p"]).lstrip("/")
        assert cam in nomes, cam
        inner, m = malha(ET.fromstring(z.read(cam)))
        assert inner == comp.get("objectid")
        m.apply_translation(np.array(itens[oid].get("transform").split(), float)[9:12])
        ox, oy = origem(placa_de[oid], n)
        m.apply_translation((-ox, -oy, 0))                    # coordenadas relativas à placa
        pecas[oid] = (nome_cfg[oid], placa_de[oid], m)
    check(all(m.is_watertight and m.is_winding_consistent and m.volume > 0 for _, _, m in pecas.values()),
          "todas as malhas fechadas, orientação consistente, volume > 0")
    check(all(abs(m.bounds[0][2]) < 1e-4 for _, _, m in pecas.values()), "todas as peças apoiadas em z = 0")

    nt = sum(nm.lower().startswith("tampa") for nm, _, _ in pecas.values())
    nb = sum(nm.lower().startswith("bucha") for nm, _, _ in pecas.values())
    print(f"  --   {nt} tampas e {nb} buchas no projeto")
    for k in range(n):
        grupo = [(nm, m) for nm, kk, m in pecas.values() if kk == k]
        b = np.array([m.bounds for _, m in grupo])
        c = np.array([((m.bounds[0] + m.bounds[1]) / 2)[:2] for _, m in grupo]); r = np.array([max(m.extents[:2]) / 2 for _, m in grupo])
        folga = min([np.linalg.norm(c[i] - c[j]) - r[i] - r[j] for i in range(len(c)) for j in range(i + 1, len(c))] or [99])
        tipo = "buchas" if grupo[0][0].lower().startswith("bucha") else "tampas"
        if len({g[0][:5].lower() for g in grupo}) > 1:
            tipo = "buchas + tampas"
        check(b[:, 0, :2].min() >= 5 and b[:, 1, :2].max() <= 251 and folga >= 2.0,
              f"placa {k + 1}: {len(grupo):>2} {tipo} · X {b[:,0,0].min():.1f}…{b[:,1,0].max():.1f} · Y {b[:,0,1].min():.1f}…{b[:,1,1].max():.1f} "
              f"(mesa 0–256) · menor distância {folga:.1f} mm")
        if n > 1:
            check(len({g[0][:5].lower() for g in grupo}) == 1, f"placa {k + 1}: só um tipo de peça")
        if n > 1:   # mesmo padrão dos arquivos antigos (6un): centros idênticos aos de `Tampas_6un` / `Buchas_6un`
            orig = centros_originais("tampa" if tipo == "tampas" else "bucha")
            meus = {(round(float(x), 1), round(float(y), 1)) for x, y in c}
            check(len(grupo) == 6 and meus == orig, f"placa {k + 1}: 6 peças nas mesmas posições do arquivo antigo "
                                                    f"({sorted(meus)[:3]}… = {sorted(orig)[:3]}…)")

    print("\n== medidas NA MALHA contra o declarado, e ausência de texto gravado (todas as peças; imprime a primeira e a última de cada tipo)")
    todas_ok = True
    for oid, (nm, k, m) in pecas.items():
        c = (m.bounds[0] + m.bounds[1]) / 2
        m0 = m.copy(); m0.apply_translation((-c[0], -c[1], 0))
        if nm.lower().startswith("tampa"):
            (de, _), = [r for r in diam_corte(m0, 12.0) if r[0] > 5]
            fl = diam_corte(m0, 2.5)[0][0]
            lisas = [len(m0.section(plane_origin=[0, 0, zz], plane_normal=[0, 0, 1]).discrete) for zz in (2.9, 25.4, 0.2)]
            ok_ = abs(de - pino) < 0.005 and abs(fl - 34.0) < 0.05 and abs(m.extents[2] - 25.6) < 0.01 and lisas == [1, 1, 1]
            linha = f"{nm:<14} pino Ø {de:.3f} ({pino:.2f}) · flange Ø {fl:.2f} (34,00) · h {m.extents[2]:.2f} (25,60) · sem texto={lisas == [1, 1, 1]}"
        else:
            (de, fo), = diam_corte(m0, 6.0)
            fl = max(diam_corte(m0, 0.75), key=lambda r: r[0])[0]
            lisas = len(m0.section(plane_origin=[0, 0, 1.3], plane_normal=[0, 0, 1]).discrete)
            ok_ = abs(de - od) < 0.005 and abs(fo[0] - furo) < 0.005 and abs(fl - 23.4) < 0.05 and abs(m.extents[2] - 10.5) < 0.01 and lisas == 2
            linha = f"{nm:<14} corpo Ø {de:.3f} ({od:.2f}) · furo Ø {fo[0]:.3f} ({furo:.2f}) · flange Ø {fl:.2f} (23,40) · h {m.extents[2]:.2f} (10,50) · sem texto={lisas == 2}"
        todas_ok &= ok_
        if not ok_ or nm.endswith(("_00", "_23")):
            check(ok_, linha)
    check(todas_ok, f"as {len(pecas)} peças passaram nas medidas acima")
    vol = sum(m.volume for _, _, m in pecas.values())
    print(f"\nVolume sólido total: {vol/1000:.1f} cm³ (limite superior)")
    print("\nRESULTADO:", "TUDO OK" if ok else "HÁ FALHAS")
    return 0 if ok else 1


def main(caminho):
    z = zipfile.ZipFile(caminho)
    nomes = set(z.namelist())
    print("== pacote")
    for obrig in ("[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model", "Metadata/model_settings.config",
                  "Metadata/project_settings.config", "Metadata/plate_1.png"):
        check(obrig in nomes, f"contém {obrig}")
    for n in nomes:
        if n.endswith((".xml", ".model", ".rels", ".config")) and n != "Metadata/project_settings.config":
            ET.fromstring(z.read(n))                       # XML bem formado
    import json
    ps = json.loads(z.read("Metadata/project_settings.config"))
    check(ps.get("printer_settings_id") == "Bambu Lab A1 0.4 nozzle", f"perfil de impressora: {ps.get('printer_settings_id')}")
    check(z.read("3D/3dmodel.model").decode().count("BambuStudio-02.09.01.70") == 1, "Application = BambuStudio-02.09.01.70")

    root = ET.fromstring(z.read("3D/3dmodel.model"))
    topo = root.find("m:resources", NS).findall("m:object", NS)
    itens = {i.get("objectid"): i for i in root.find("m:build", NS).findall("m:item", NS)}
    cfg = ET.fromstring(z.read("Metadata/model_settings.config"))
    nome_cfg = {o.get("id"): next(md.get("value") for md in o.findall("metadata") if md.get("key") == "name")
                for o in cfg.findall("object")}
    if "Producao:" in z.read("3D/3dmodel.model").decode():
        return main_producao(z, nomes, topo, itens, nome_cfg, cfg)
    na_placa = {mi.find("metadata[@key='object_id']").get("value") for mi in cfg.find("plate").findall("model_instance")}
    print(f"\n== {len(topo)} objetos no 3dmodel.model · {len(itens)} itens de build · {len(nome_cfg)} no model_settings · {len(na_placa)} na placa 1")
    check(len(topo) == len(itens) == len(nome_cfg) == len(na_placa), "contagens iguais")
    check(set(nome_cfg) == na_placa == {o.get("id") for o in topo}, "ids de objeto consistentes entre os 3 arquivos")

    pos, rows = {}, []
    for o in topo:
        oid = o.get("id")
        comp = o.find("m:components/m:component", NS)
        caminho_obj = comp.get("{%s}path" % NS["p"]).lstrip("/")
        assert caminho_obj in nomes, caminho_obj
        inner_id, m = malha(ET.fromstring(z.read(caminho_obj)))
        assert inner_id == comp.get("objectid"), (inner_id, comp.get("objectid"))
        T = np.array(itens[oid].get("transform").split(), float)
        t = T[9:12]
        m.apply_translation(t)                              # para coordenadas da mesa
        pos[oid] = (nome_cfg[oid], m)
    check(True, "todos os componentes existem e os ids internos batem")
    check(all(m.is_watertight for _, m in pos.values()), "todas as malhas fechadas (watertight)")
    check(all(m.is_winding_consistent and m.volume > 0 for _, m in pos.values()), "orientação das faces consistente, volume > 0")
    check(all(abs(m.bounds[0][2]) < 1e-4 for _, m in pos.values()), "todas as peças apoiadas em z = 0")
    b = np.array([m.bounds for _, m in pos.values()])
    check(b[:, 0, :2].min() >= 0 and b[:, 1, :2].max() <= 256, f"dentro da mesa 256×256 (X {b[:,0,0].min():.1f}…{b[:,1,0].max():.1f}, Y {b[:,0,1].min():.1f}…{b[:,1,1].max():.1f})")

    # colisão: distância mínima entre contornos em XY (círculos) ≥ 2 mm
    cent = {k: ((m.bounds[0] + m.bounds[1]) / 2)[:2] for k, (_, m) in pos.items()}
    raio = {k: max(m.extents[:2]) / 2 for k, (_, m) in pos.items()}
    folga = min(np.linalg.norm(cent[a] - cent[c]) - raio[a] - raio[c] for a in pos for c in pos if a < c)
    check(folga >= 2.0, f"menor distância entre peças (borda a borda) = {folga:.1f} mm")

    print("\n== Diâmetros medidos NA MALHA (nominal entre parênteses)")
    for k, (nome, m) in pos.items():
        m0 = m.copy(); m0.apply_translation(-np.array([*cent[k], 0]))
        if nome.startswith("TAMPA"):
            nom = float(re.search(r"P([\d.]+)", nome).group(1))
            (de, _), = [r for r in diam_corte(m0, 12.0) if r[0] > 5]
            fl = diam_corte(m0, 2.5)[0][0]            # acima do chanfro da base (0–1,6 mm)
            check(abs(de - nom) < 0.005 and abs(fl - 34.0) < 0.05,
                  f"{nome:<24} pino Ø {de:.3f} ({nom:.2f})  flange Ø {fl:.2f} (34,00)  h={m.extents[2]:.2f} (25,60)")
        else:
            od, fu = map(float, re.search(r"OD([\d.]+)_F([\d.]+)", nome).groups())
            (de, fo), = diam_corte(m0, 6.0)
            nn = int(re.search(r"BUCHA_(\d)", nome).group(1))
            fl = max(diam_corte(m0, 0.75), key=lambda r: r[0])[0]          # flange (contorno externo)
            lacos = m0.section(plane_origin=[0, 0, 1.3], plane_normal=[0, 0, 1]).discrete
            rr = [np.hypot(l[:, 0], l[:, 1]) for l in lacos]
            gl = [r for r in rr if r.min() > 10.5 and r.max() < 15.95]
            check(abs(de - od) < 0.005 and abs(fo[0] - fu) < 0.005 and abs(fl - 32.0) < 0.05 and len(gl) == LACOS[str(nn)]
                  and min(r.min() for r in gl) > od / 2 + 0.5 and max(r.max() for r in gl) < 15.6,
                  f"{nome:<24} corpo Ø {de:.3f} ({od:.2f})  furo Ø {fo[0]:.3f} ({fu:.2f})  parede {(de-fo[0])/2:.3f}  "
                  f"flange Ø {fl:.2f}  dígito '{nn}': {len(gl)} contornos (esp. {LACOS[str(nn)]}) em r={min(r.min() for r in gl):.1f}…{max(r.max() for r in gl):.1f}  h={m.extents[2]:.2f}")

    print("\n== número gravado na face superior do flange das tampas (corte raso em z = 2,9)")
    for k, (nome, m) in pos.items():
        if not nome.startswith("TAMPA"):
            continue
        nn = re.search(r"TAMPA_(\d+)_P", nome).group(1)
        rp = float(re.search(r"P([\d.]+)", nome).group(1)) / 2
        m0 = m.copy(); m0.apply_translation(-np.array([*cent[k], 0]))
        lacos = m0.section(plane_origin=[0, 0, 2.9], plane_normal=[0, 0, 1]).discrete
        glifos = [l for l in lacos if np.hypot(l[:, 0], l[:, 1]).max() < 17.0 - 0.05]
        esp = sum(LACOS[c] for c in str(int(nn)))
        rmin = min(np.hypot(l[:, 0], l[:, 1]).min() for l in glifos)
        rmax = max(np.hypot(l[:, 0], l[:, 1]).max() for l in glifos)
        ponta = len(m0.section(plane_origin=[0, 0, 25.4], plane_normal=[0, 0, 1]).discrete)
        mesa = len(m0.section(plane_origin=[0, 0, 0.2], plane_normal=[0, 0, 1]).discrete)
        check(len(glifos) == esp and rmin >= rp + 1.0 and rmax <= 17.0 - 1.0 and ponta == 1 and mesa == 1,
              f"{nome:<16} nº {int(nn):>2}: {len(glifos)} contornos (esperado {esp}) · r = {rmin:.1f}…{rmax:.1f} mm "
              f"(pino r={rp:.2f}, borda 17,0) · ponta lisa={ponta == 1} · face da mesa lisa={mesa == 1}")

    vol = sum(m.volume for _, m in pos.values())
    print(f"\nVolume sólido total: {vol/1000:.1f} cm³ → limite superior ≈ {vol/1000*1.27:.0f} g (PETG) / {vol/1000*1.24:.0f} g (PLA); com paredes+5% de preenchimento bem menos")
    print("\nRESULTADO:", "TUDO OK" if ok else "HÁ FALHAS")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
