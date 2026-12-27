"""Pure image measurements for the approved native CAS swatch and history UI."""
from __future__ import annotations

import colorsys
import hashlib
import math

from PIL import Image, ImageChops, ImageStat

from .live import _revision


def _groups(values, gap=1):
    result=[]
    for value in sorted(values):
        if not result or value-result[-1][-1]>gap:
            result.append([value])
        else:
            result[-1].append(value)
    return result


def _sat(rgb):
    return max(rgb)>150 and max(rgb)-min(rgb)>100


def hue_control(image: Image.Image, lines: list, origin_id: str) -> dict | None:
    titles=[row["rect"] for row in lines if row["text"].strip().casefold()=="tops"]
    if len(titles)!=1:
        return None
    title=titles[0];pixels=image.convert("RGB").load()
    rows=[]
    for y in range(title[3]+50,min(image.height,title[3]+round(image.height*.32))):
        xs=[x for x in range(max(0,title[0]-180),min(image.width,title[2]+120)) if _sat(pixels[x,y])]
        for run in _groups(xs,12):
            if not 70<=run[-1]-run[0]<=150 or len(run)<65:
                continue
            hues={int(colorsys.rgb_to_hsv(*(channel/255 for channel in pixels[x,y]))[0]*12)%12 for x in run}
            if len(hues)>=9:
                rows.append((y,run[0],run[-1]+1))
    groups=_groups([row[0] for row in rows])
    groups=[group for group in groups if 3<=len(group)<=12]
    if len(groups)!=1:
        return None
    group=groups[0]
    matched=[row for row in rows if row[0] in group]
    left=min(row[1] for row in matched);right=max(row[2] for row in matched)
    top,bottom=min(group),max(group)+1
    caps=[]
    for y in [*range(max(0,top-8),top),*range(bottom,min(image.height,bottom+8))]:
        xs=[x for x in range(left,right) if _sat(pixels[x,y])]
        if 2<=len(xs)<=20:
            caps+=xs
    cap_groups=_groups(set(caps))
    if len(cap_groups)!=1 or not 6<=len(cap_groups[0])<=22:
        return None
    handle=round((cap_groups[0][0]+cap_groups[0][-1])/2)
    bounds=[left,top,right,bottom]
    return {"target_id":_revision(origin_id,"tyjokr-hue",bounds,handle),"bounds":bounds,
            "handle_x":handle,"y":round((top+bottom-1)/2),"fraction":(handle-left)/max(1,right-left-1),
            "identity_scope":"rendered-hue-track-and-handle-only"}


def swatches(image: Image.Image, hue: dict, origin_id: str) -> list[dict]:
    pixels=image.convert("RGB").load()
    left,top,right,_=hue["bounds"]
    region=[max(0,left-10),max(0,top-80),min(image.width,right+10),top-10]
    remaining={(x,y) for y in range(region[1],region[3]) for x in range(region[0],region[2])}
    result=[]
    while remaining:
        seed=remaining.pop();color=tuple(channel//8 for channel in pixels[seed])
        pending=[seed];component=set()
        while pending:
            x,y=pending.pop();component.add((x,y))
            for adjacent in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if adjacent in remaining and tuple(channel//8 for channel in pixels[adjacent])==color:
                    remaining.remove(adjacent);pending.append(adjacent)
        if not 80<=len(component)<=625:
            continue
        x1=min(x for x,y in component);x2=max(x for x,y in component)+1
        y1=min(y for x,y in component);y2=max(y for x,y in component)+1
        if not 12<=x2-x1<=24 or not 12<=y2-y1<=24 or not .8<=(x2-x1)/(y2-y1)<=1.2 or len(component)/((x2-x1)*(y2-y1))<.75:
            continue
        rgb=list(pixels[(x1+x2)//2,(y1+y2)//2])
        bounds=[x1,y1,x2,y2]
        border=[]
        for py in range(y1-3,y2+3):
            for px in range(x1-3,x2+3):
                if x1<=px<x2 and y1<=py<y2:
                    continue
                red,green,blue=pixels[px,py]
                border.append(green>=185 and red>=70 and blue<=60 and green-red>=25 and green-blue>=70)
        result.append({"target_id":_revision(origin_id,"native-swatch",bounds,rgb),"bounds":bounds,"rgb":rgb,
                       "x":(x1+x2)//2,"y":(y1+y2)//2,"identity_scope":"rendered-native-swatch-only"})
        result[-1]["selection_ring_fraction"]=sum(border)/len(border)
    if not 2<=len(result)<=32:
        return []
    result.sort(key=lambda row:(row["y"],row["x"]))
    # Native preset squares form the same first row. Empty custom slots and
    # Add/Delete controls below it never become preset color targets.
    first_y=result[0]["y"]
    result=[row for row in result if abs(row["y"]-first_y)<=3]
    selected=[row for row in result if row["selection_ring_fraction"]>.15]
    for row in result:
        row["selected"]=len(selected)==1 and row is selected[0]
    return result


def mini_strip(image: Image.Image, origin_id: str, regions: list[list[int]]) -> dict | None:
    """Find the native decorative preset stripes, not a thumbnail remove X."""
    pixels=image.convert("RGB").load();candidates={}
    for left,top,right,bottom in regions:
        for y in range(max(5,top+5),min(image.height-5,bottom-5)):
            spans=[];start=None;previous=None
            for x in range(left,right+1):
                color=None
                if x<right:
                    vertical=[pixels[x,py] for py in range(y-5,y+6)]
                    if max(max(v[c] for v in vertical)-min(v[c] for v in vertical) for c in range(3))<=4:
                        color=pixels[x,y]
                same=(color is not None and previous is not None and max(abs(a-b) for a,b in zip(color,previous))<=8)
                if start is not None and not same:
                    if 2<=x-start<=5:
                        spans.append((start,x,previous))
                    start=None
                if color is not None and start is None:
                    start=x
                previous=color
            for offset in range(max(0,len(spans)-4)):
                run=spans[offset:offset+5]
                if (len(run)==5 and 18<=run[-1][1]-run[0][0]<=30
                        and all(0<=b[0]-a[1]<=2 for a,b in zip(run,run[1:]))
                        and all(max(abs(a-b) for a,b in zip(first[2],last[2]))>=30 for first,last in zip(run,run[1:]))
                        and min(pixels[run[0][0]-1,y])>=120 and min(pixels[run[-1][1]+1,y])>=225):
                    key=(run[0][0],run[-1][1],tuple(tuple(row[2]) for row in run))
                    candidates.setdefault(key,[]).append(y)
    if len(candidates)!=1:
        return None
    (left,right,colors),ys=next(iter(candidates.items()))
    if len(ys)<2:
        return None
    bounds=[left,min(ys)-5,right,max(ys)+6]
    return {"target_id":_revision(origin_id,"native-swatch-toggle",bounds,colors),"bounds":bounds,
            "x":(left+right)//2,"y":(bounds[1]+bounds[3])//2,"preset_stripe_rgb":[list(rgb) for rgb in colors]}


def inspect(image: Image.Image, lines: list, origin_id: str, cards: list[dict]) -> dict:
    hue=hue_control(image,lines,origin_id)
    presets=swatches(image,hue,origin_id) if hue else []
    expanded=hue is not None and len(presets)>=2
    regions=[]
    if expanded:
        x1,y1,x2,_=presets[0]["bounds"]
        width=hue["bounds"][2]-hue["bounds"][0]
        regions.append([hue["bounds"][0],round(y1-width*.4),hue["bounds"][2],y1-4])
    else:
        for card in cards:
            if card["selection_border_fraction"]>=.2:
                x1,y1,x2,y2=card["bounds"]
                regions.append([x1,max(y1,y2-32),min(x2,x1+45),y2+4])
    toggle=mini_strip(image,origin_id,regions)
    return {"expanded":expanded,"hue":hue if expanded else None,"swatches":presets if expanded else [],
            "toggle":toggle,"toolbar":toolbar(image,origin_id),
            "swatch_coverage":"measured-first-row-native-presets","other_slots_qualified":False,
            "unexposed_controls":["saturation","brightness","add-custom-swatch","delete-custom-swatch"]}


_TOOLBAR={
    (28,19,264,"2f06367108fbb41ece91ce6ad0818560d1a5fc41aaa33b12f44ad1bf2360701d"):("undo",False),
    (30,19,286,"8124ebe17a18487b22752ecd6b54e1a921ff77588cbdb9885b67038c5b26e05a"):("undo",True),
    (29,18,264,"9a9f6e77b9522c87cb53c2813c67d0243da6d7f56d3877bf5a11c8cfc6e8f2df"):("redo",False),
    (29,19,286,"e9bf618a15223ad0bb1622f542579810bda5e7389dbd40b416051b9981f756f1"):("redo",True)}


def toolbar(image: Image.Image, origin_id: str) -> dict:
    pixels=image.convert("RGB").load();width,height=image.size
    points={(x,y) for y in range(round(height*.965),height) for x in range(round(width*.25),round(width*.75))
            if min(pixels[x,y])>=170 and max(pixels[x,y])-min(pixels[x,y])<=55}
    result={}
    while points:
        pending=[points.pop()];component=set()
        while pending:
            x,y=pending.pop();component.add((x,y))
            for adjacent in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if adjacent in points:
                    points.remove(adjacent);pending.append(adjacent)
        if not 240<=len(component)<=310:
            continue
        left=min(x for x,y in component);right=max(x for x,y in component)+1
        top=min(y for x,y in component);bottom=max(y for x,y in component)+1
        shape=bytes(int((x,y) in component) for y in range(top,bottom) for x in range(left,right))
        pin=hashlib.sha256(shape).hexdigest();key=(right-left,bottom-top,len(component),pin)
        if key in _TOOLBAR:
            name,enabled=_TOOLBAR[key]
            if name in result:
                return {}  # A duplicated glyph is ambiguous, never first-match.
            bounds=[left,top,right,bottom]
            result[name]={"target_id":_revision(origin_id,name,bounds,pin),"enabled":enabled,"bounds":bounds,
                          "x":(left+right)//2,"y":(top+bottom)//2,"glyph_sha256":pin}
    if set(result)!={"undo","redo"} or not result["undo"]["x"]<result["redo"]["x"]:
        return {}
    return result


def hue_gesture(hue: dict, fraction: float) -> dict:
    if type(fraction) not in (float,int) or not math.isfinite(fraction) or not 0<=fraction<=1:
        raise ValueError("Use a finite hue-track fraction from zero to one")
    left,_,right,_=hue["bounds"]
    return {"kind":"drag","button":"left","x":hue["handle_x"],"y":hue["y"],
            "to_x":round(left+(right-left-1)*fraction),"to_y":hue["y"],"duration_ms":180}


ACTIONS=("open-swatches","close-swatches","select-swatch","set-hue","undo","redo")


def plan(controls: dict, action: str, target_id: str, fraction: float) -> tuple[dict,dict]:
    if action in ("open-swatches","close-swatches"):
        target=controls.get("toggle")
        if controls["expanded"]!=(action=="close-swatches"):
            raise ValueError("The native swatch submenu is not in the expected open/closed state")
    elif action=="select-swatch":
        rows=[row for row in controls["swatches"] if row["target_id"]==target_id]
        target=rows[0] if controls["expanded"] and len(rows)==1 else None
    elif action=="set-hue":
        target=controls.get("hue") if controls["expanded"] else None
    elif action in ("undo","redo"):
        target=controls["toolbar"].get(action)
        if controls["expanded"] or not target or not target["enabled"]:
            raise ValueError("Close the swatch submenu and use a verified enabled native history button")
    else:
        raise ValueError("Unknown measured palette action")
    if not target or target["target_id"]!=target_id:
        raise ValueError("The exact measured palette/history target is absent or stale")
    if action=="set-hue":
        return hue_gesture(target,fraction),target
    return {"kind":"click","button":"left","x":target["x"],"y":target["y"]},target


def verify(action: str, before: dict, after: dict, target: dict, fraction: float,
           first: Image.Image, last: Image.Image, torso: list[int]) -> dict:
    delta=ImageChops.difference(first.crop(torso).convert("RGB"),last.crop(torso).convert("RGB"))
    change=ImageStat.Stat(delta).mean
    old_mean=ImageStat.Stat(first.crop(torso).convert("RGB")).mean
    new_mean=ImageStat.Stat(last.crop(torso).convert("RGB")).mean
    color_change=[abs(a-b) for a,b in zip(old_mean,new_mean)]
    result={"verified":False,"torso_mean_absolute_change":change,"native_item_identity_verified":False,
            "torso_color_mean_change":color_change,
            "native_history_cursor_verified":False,"verification_scope":"native-ui-and-rendered-pixels-only"}
    if action in ("open-swatches","close-swatches"):
        verified=after["palette_controls"]["expanded"]==(action=="open-swatches")
        if action=="open-swatches":
            colors=[row["rgb"] for row in after["palette_controls"]["swatches"]]
            verified=verified and colors==target["preset_stripe_rgb"]
        else:
            toggle=after["palette_controls"].get("toggle")
            verified=verified and bool(after["catalog"]) and bool(toggle and toggle["preset_stripe_rgb"]==target["preset_stripe_rgb"])
        result.update(verified=verified and max(color_change)<=8,submenu_open=after["palette_controls"]["expanded"],
                      unexpected_render_change=max(color_change)>8)
    elif action=="set-hue":
        actual=after["palette_controls"].get("hue")
        gesture=hue_gesture(target,fraction)
        verified=bool(actual and actual["bounds"]==target["bounds"] and abs(actual["handle_x"]-gesture["to_x"])<=3)
        result.update(verified=verified,hue_handle_verified=verified,requested_fraction=fraction,
                      observed_fraction=actual["fraction"] if actual else None,
                      requested_handle_x=gesture["to_x"],observed_handle_x=actual["handle_x"] if actual else None,
                      rendered_color_change_observed=max(color_change)>4)
    elif action=="select-swatch":
        rows=[row for row in after["palette_controls"]["swatches"] if row["target_id"]==target["target_id"]]
        ring=bool(len(rows)==1 and rows[0].get("selected") is True)
        observed=ImageStat.Stat(last.crop(torso).convert("RGB")).mean
        expected_hsv=colorsys.rgb_to_hsv(*(c/255 for c in target["rgb"]))
        observed_hsv=colorsys.rgb_to_hsv(*(c/255 for c in observed))
        hue_distance=min(abs(expected_hsv[0]-observed_hsv[0]),1-abs(expected_hsv[0]-observed_hsv[0]))
        color=(observed_hsv[2]<.3 if expected_hsv[2]<.2 else observed_hsv[1]<.3 if expected_hsv[1]<.1 else hue_distance<.12)
        was_selected=target.get("selected") is True
        result.update(verified=ring and (not was_selected or (max(color_change)>8 and color)),selection_ring_verified=ring,
                      already_selected_before=was_selected,
                      rendered_color_consistent=color,expected_rgb=target["rgb"],observed_torso_rgb=observed)
    elif action in ("undo","redo"):
        opposite="redo" if action=="undo" else "undo"
        enabled=after["palette_controls"]["toolbar"].get(opposite,{}).get("enabled") is True
        result.update(verified=enabled and max(color_change)>8,opposite_history_button_enabled=enabled,
                      visual_history_change_observed=max(color_change)>8)
    return result
