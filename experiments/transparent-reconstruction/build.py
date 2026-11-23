#!/usr/bin/env python3
"""Separate original UI pixels into transparent layers and a cleaned background."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw
from pymatting import estimate_alpha_cf
from scipy import ndimage, sparse
from scipy.sparse.linalg import spsolve

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE_HASH = "94d3b0166729ba3703a807a2a9e341480e7b9521f50041abeed998f7ec630148"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def definitions(catalog, scope):
    items = {item["id"]: dict(item) for item in catalog["items"]}
    sequence = []

    def add(name, kind, parent="scene"):
        item = items[name]
        item.update(method_kind=kind, parent=parent)
        sequence.append(item)

    for prefix, icon in [("energy", "rocket"), ("aim", "target"), ("income", "bag")]:
        if scope == "card" and prefix != "income":
            continue
        for suffix, kind in [("price-value", "text"), ("price-coin", "icon")]:
            add(f"{prefix}-{suffix}", kind, f"{prefix}-buy")
        add(f"{prefix}-buy", "plate", f"{prefix}-card")
        for suffix, kind in [("title", "text"), (icon, "icon"), ("level", "text"), ("effect-value", "text"), ("effect-icon", "icon")]:
            add(f"{prefix}-{suffix}", kind, f"{prefix}-card")
        add(f"{prefix}-card", "plate")
    if scope == "full":
        add("settings-gear", "icon", "settings-button")
        add("settings-button", "plate")
        for prefix in ["stamina", "coins"]:
            for suffix, kind in [("value", "text"), ("icon", "icon"), ("add", "icon")]:
                add(f"{prefix}-{suffix}", kind, f"{prefix}-bar")
            add(f"{prefix}-bar", "plate")
        add("theme-text", "text", "theme-label")
        add("theme-label", "plate")
        add("logo-whole", "illustration")
        add("captain-whole", "illustration")
        for prefix in ["change", "endless", "level"]:
            add(f"{prefix}-text", "text", f"{prefix}-button")
            add(f"{prefix}-button", "plate")
        add("banner-text", "text", "banner-whole")
        add("banner-whole", "plate")
    return sequence


def binary_mask(rgb, kind):
    h, w = rgb.shape[:2]
    if min(h, w) < 8:
        raise ValueError("Crop is too small for matting")
    if kind == "text":
        # Reject neighboring glyphs when fitting the smooth local background.
        yy, xx = np.mgrid[0:h, 0:w]
        x, y = xx / w, yy / h
        features = np.stack([np.ones_like(x), x, y, x*y, x*x, y*y], axis=-1)
        border = (xx < 3) | (xx >= w-3) | (yy < 3) | (yy >= h-3)
        fit = border.copy()
        for _ in range(5):
            model = np.linalg.lstsq(features[fit], rgb[fit], rcond=None)[0]
            residual = np.max(np.abs(rgb.astype(float)-features@model),axis=-1)
            cutoff = max(5, float(np.quantile(residual[border],0.7))*2)
            fit = border & (residual <= cutoff)
        background = features @ model
        mask = np.max(np.abs(rgb.astype(float)-background), axis=-1) > 25
        mask = ndimage.binary_opening(mask, iterations=1)
    else:
        labels = np.full((h, w), cv2.GC_PR_BGD, np.uint8)
        labels[3:-3, 3:-3] = cv2.GC_PR_FGD
        labels[:2] = labels[-2:] = cv2.GC_BGD
        labels[:, :2] = labels[:, -2:] = cv2.GC_BGD
        cy, cx = h//2, w//2
        labels[max(3,cy-2):cy+3, max(3,cx-2):cx+3] = cv2.GC_FGD
        cv2.grabCut(rgb, labels, None, np.zeros((1,65)), np.zeros((1,65)), 5, cv2.GC_INIT_WITH_MASK)
        mask = (labels == cv2.GC_FGD) | (labels == cv2.GC_PR_FGD)
        mask = ndimage.binary_fill_holes(mask)
    labeled, count = ndimage.label(mask)
    if not count:
        raise ValueError("No foreground found")
    areas = np.bincount(labeled.ravel())
    keep = areas >= (3 if kind == "text" else max(8, areas[1:].max()*0.01))
    keep[0] = False
    mask = keep[labeled]
    return mask


def harmonic_fill(rgb, missing):
    if missing[0].any() or missing[-1].any() or missing[:,0].any() or missing[:,-1].any():
        raise ValueError("Inpainting requires a known border")
    flat = rgb.reshape(-1,3).astype(np.float64)
    pixels = np.flatnonzero(missing)
    if not len(pixels):
        return rgb.copy()
    index = np.full(missing.size,-1,dtype=np.int32)
    index[pixels] = np.arange(len(pixels))
    rows, cols, values = [np.arange(len(pixels))], [np.arange(len(pixels))], [np.full(len(pixels),4.0)]
    rhs = np.zeros((len(pixels),3))
    for offset in [-1,1,-missing.shape[1],missing.shape[1]]:
        neighbors = pixels+offset
        known = index[neighbors] < 0
        rhs[known] += flat[neighbors[known]]
        rows.append(np.flatnonzero(~known))
        cols.append(index[neighbors[~known]])
        values.append(np.full((~known).sum(),-1.0))
    matrix = sparse.csc_matrix((np.concatenate(values),(np.concatenate(rows),np.concatenate(cols))),shape=(len(pixels),len(pixels)))
    result = flat.copy()
    result[pixels] = spsolve(matrix,rhs)
    return np.round(np.clip(result,0,255)).astype(np.uint8).reshape(rgb.shape)


def separate(rgb, kind):
    mask = binary_mask(rgb, kind)
    erosion = 1 if kind == "text" else 2
    core = ndimage.binary_erosion(mask, iterations=erosion)
    if not core.any():
        core = mask
    support = ndimage.binary_dilation(mask, iterations=5 if kind == "text" else 9)
    support[:1] = support[-1:] = False
    support[:, :1] = support[:, -1:] = False
    trimap = np.full(mask.shape, 0.5)
    trimap[~support] = 0
    trimap[core] = 1
    image = rgb.astype(np.float64)/255
    alpha = estimate_alpha_cf(image, trimap, cg_kwargs={"rtol":1e-6,"maxiter":2000})
    alpha[alpha < 2/255] = 0
    alpha[alpha > 254/255] = 1
    background = harmonic_fill(rgb, alpha > 0)
    bg = background.astype(np.float64)/255
    delta = image-bg
    needed = np.where(delta >= 0, delta/np.maximum(1-bg,1e-8), -delta/np.maximum(bg,1e-8)).max(axis=-1)
    # A physically valid alpha keeps recovered foreground RGB inside the PNG gamut.
    alpha = np.where(alpha > 0, np.maximum(alpha, needed), 0)
    alpha8 = np.ceil(np.clip(alpha,0,1)*255).astype(np.uint8)
    a = alpha8.astype(np.float64)/255
    foreground = bg + delta/np.maximum(a[...,None],1/255)
    foreground = np.round(np.clip(foreground,0,1)*255).astype(np.uint8)
    foreground[a == 0] = 0
    rgba = np.dstack([foreground,alpha8])
    return rgba, background, trimap, mask


def checker(size):
    w,h=size
    y,x=np.mgrid[:h,:w]
    v=np.where(((x//12+y//12)%2)[...,None],220,250).astype(np.uint8)
    return Image.fromarray(np.repeat(v,3,axis=2)).convert("RGBA")


def save_contact(output, layers):
    width, cell_w, cell_h = 1200, 240, 218
    for part in range((len(layers)+19)//20):
        batch=layers[part*20:(part+1)*20]
        sheet=Image.new("RGB",(width,((len(batch)+4)//5)*cell_h),"#edf1f3")
        draw=ImageDraw.Draw(sheet)
        for n,item in enumerate(batch):
            with Image.open(output/item["src"]) as opened:
                sprite=opened.copy()
            sprite.thumbnail((220,168))
            tile=checker((220,168))
            tile.alpha_composite(sprite,((220-sprite.width)//2,(168-sprite.height)//2))
            x=(n%5)*cell_w+10;y=(n//5)*cell_h+8
            sheet.paste(tile.convert("RGB"),(x,y))
            draw.text((x,y+174),item["id"],fill="#182d40")
            draw.text((x,y+191),f'{item["size"]} alpha {item["alpha_range"]}',fill="#53616d")
        sheet.save(output/"review"/f"contact-{part+1}.png")


def build(source, output, scope="card"):
    source, output = Path(source), Path(output)
    if sha(source) != SOURCE_HASH:
        raise ValueError("Unexpected source hash")
    if output.exists():
        raise FileExistsError("Use a new output directory; old runs are immutable")
    catalog_path=ROOT/"experiments/home-element-gallery/catalog.json"
    catalog=json.loads(catalog_path.read_text())
    with Image.open(source) as opened:
        original=np.array(opened.convert("RGB"))
    definitions_list=definitions(catalog,scope)
    output.mkdir(parents=True)
    for sub in ["assets","masks","review","code"]:
        (output/sub).mkdir()
    shutil.copy2(source,output/"source.png")
    for path in [Path(__file__),HERE/"requirements.lock",catalog_path]:
        shutil.copy2(path,output/"code"/path.name)
    cv2.setRNGSeed(0)
    working=original.copy()
    layers=[]
    for item in definitions_list:
        x,y,w,h=item["bbox"]
        padding=2 if item["method_kind"]=="text" else 10
        x0,y0=max(0,x-padding),max(0,y-padding)
        x1,y1=min(original.shape[1],x+w+padding),min(original.shape[0],y+h+padding)
        crop=working[y0:y1,x0:x1].copy()
        rgba,clean,trimap,mask=separate(crop,item["method_kind"])
        image=Image.fromarray(rgba)
        bounds=image.getbbox()
        if bounds is None:
            raise ValueError(f'Empty component: {item["id"]}')
        trimmed=image.crop(bounds)
        path=output/"assets"/f'{item["id"]}.png'
        trimmed.save(path)
        Image.fromarray(np.uint8(trimap*255)).save(output/"masks"/f'{item["id"]}-trimap.png')
        working[y0:y1,x0:x1]=clean
        b=trimmed.getchannel("A")
        layers.append({"id":item["id"],"name":item["name"],"kind":item["method_kind"],"parent":item["parent"],"src":str(path.relative_to(output)),"source_rect":item["bbox"],"position":[x0+bounds[0],y0+bounds[1]],"size":list(trimmed.size),"trim_offset":[bounds[0],bounds[1]],"alpha_range":list(b.getextrema()),"semi_transparent_pixels":int(((rgba[:,:,3]>0)&(rgba[:,:,3]<255)).sum()),"sha256":sha(path)})
        print(item["id"],trimmed.size,flush=True)
    Image.fromarray(working).save(output/"assets/background.png")
    reconstructed=Image.fromarray(working).convert("RGBA")
    for item in reversed(layers):
        with Image.open(output/item["src"]) as sprite:
            reconstructed.alpha_composite(sprite,tuple(item["position"]))
    reconstructed.convert("RGB").save(output/"reconstructed.png")
    diff=np.abs(np.array(reconstructed.convert("RGB")).astype(int)-original.astype(int))
    Image.fromarray(np.uint8(np.clip(diff*20,0,255))).save(output/"review/difference-x20.png")
    side=Image.new("RGB",(original.shape[1]*2,original.shape[0]))
    side.paste(Image.fromarray(original));side.paste(reconstructed,(original.shape[1],0));side.save(output/"review/comparison.png")
    for color in ["#222831","#ff00b4","#ffffff"]:
        flat=Image.new("RGBA",reconstructed.size,color)
        for item in reversed(layers):
            with Image.open(output/item["src"]) as sprite:
                flat.alpha_composite(sprite,tuple(item["position"]))
        flat.save(output/"review"/f'components-{color[1:]}.png')
    manifest={"source_sha256":SOURCE_HASH,"scope":scope,"canvas":[original.shape[1],original.shape[0]],"composition_order":"layers listed back-to-front","background":"assets/background.png","layers":list(reversed(layers)),"background_sha256":sha(output/"assets/background.png"),"code_sha256":{p.name:sha(p) for p in (output/"code").iterdir()}}
    report={"layer_count":len(layers),"mean_absolute_error":float(diff.mean()),"max_channel_error":int(diff.max()),"changed_pixels":int(np.any(diff,axis=2).sum()),"pixels_error_over_3":int((diff.max(axis=2)>3).sum()),"visual_review":"pending","native_engine_review":"not requested; HTML validation requested","text_policy":"Original glyphs preserved as separate transparent raster layers; not yet native editable fonts."}
    write_json(output/"manifest.json",manifest);write_json(output/"report.json",report)
    save_contact(output,layers)
    return report


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--scope",choices=["card","full"],default="card")
    args=parser.parse_args()
    print(json.dumps(build(args.source,args.output,args.scope),ensure_ascii=False))
