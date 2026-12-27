"""Exact QA02 first-load arrival route. One screen._act write per named step.

Only the observed Spring picker, Oasis map and occupied-lot layout are
qualified. Loading pixels and native delivery never establish Live success.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import time
from typing import Literal

from PIL import Image

from . import game, menus, screen
from .live import _Session, _id, _pattern, _revision, _text
from ..utils.sims4_backend import checksum, plain, strict_json

Action = Literal["select-spring", "confirm-spring", "select-lot", "play-household"]
_SPRING_LINES = ("spring is a great time to plant your garden", "watch out for those mud puddles!")
# Native connected-component occupancy pins, independently identical in two
# approved captures of each active control. These are shapes, not coordinates.
_ICON_PINS = {
    "check": (45,42,602,"2898c8f6338f02af80488dddf01ab9ffe6160710ca7a1c68a50c88fa35c9b8b7"),
    "play": (52,61,1611,"3928cbacfe2b572b2d64309510b31832f7d12ab6b575c5d7bf43406c4a9fb134"),
    "spring": (131,162,7068,"8df661dad6e5a1288f092886142fe907e7cc3bc168024d797fdbfbd83b293315"),
}


def _root(ctx) -> Path:
    root = plain(ctx.scratch, directory=True) / "arrival"
    root.mkdir(exist_ok=True)
    return plain(root, directory=True)


def _read(path: Path) -> dict:
    path = plain(path)
    if path.stat().st_size > 16*1024*1024:
        raise ValueError("Arrival proof exceeds its JSON bound")
    value = strict_json(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError("Arrival requires an object proof")
    return value


def _rows(observed: dict) -> dict:
    if (observed.get("blocked") or observed.get("overlay") is not False
            or (observed.get("width"),observed.get("height")) != (2560,1385)
            or not isinstance(observed.get("lines"),list) or not 1 <= len(observed["lines"]) <= 256):
        raise ValueError("Arrival requires the approved unobstructed native 2560x1385 layout")
    rows = {}
    for row in observed["lines"]:
        text, rect = row.get("text"), row.get("rect")
        if (not isinstance(text,str) or not 1 <= len(text) <= 256 or not isinstance(rect,list)
                or len(rect) != 4 or any(type(x) is not int for x in rect)
                or not 0 <= rect[0] < rect[2] <= observed["width"]
                or not 0 <= rect[1] < rect[3] <= observed["height"]):
            raise ValueError("Arrival OCR needs exact bounded rectangles")
        label = " ".join(text.split()).casefold()
        if any(word in label for word in screen.UNSAFE) or label in ("save game?","leaving so soon?"):
            raise ValueError("Another dialog blocks arrival")
        rows.setdefault(label,[]).append(rect)
    return rows


def _one(rows: dict, label: str) -> list:
    if len(rows.get(label,[])) != 1:
        raise ValueError("Arrival label is missing or ambiguous: "+label)
    return rows[label][0]


def _components(image: Image.Image, region: tuple, pink=False) -> list:
    rgb=image.convert("RGB")
    pixels=rgb.load()
    points=set()
    for y in range(region[1],region[3]):
        for x in range(region[0],region[2]):
            red,green,blue=pixels[x,y]
            accepted=(red>=150 and red-green>=35 and blue-green>=10) if pink else (
                blue>=130 and blue-red>=65 and blue-green>=40 and red<=80 and 30<=green<=150)
            if accepted:
                points.add((x,y))
                if len(points)>100000:
                    raise ValueError("Arrival icon scan is ambiguous")
    result=[]
    while points:
        pending=[points.pop()]
        component=set()
        while pending:
            x,y=pending.pop()
            component.add((x,y))
            for adjacent in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if adjacent in points:
                    points.remove(adjacent)
                    pending.append(adjacent)
        if len(component)>=100:
            result.append(component)
    return result


def _icon(image: Image.Image, kind: str, region=None) -> dict:
    if image.size != (2560,1385):
        raise ValueError("This icon is qualified only at its observed native layout")
    region=region or (round(image.width*.9),round(image.height*.85),image.width,image.height)
    width,height,area,digest=_ICON_PINS[kind]
    found=[]
    for component in _components(image,region,pink=kind=="spring"):
        left,top=min(x for x,y in component),min(y for x,y in component)
        right,bottom=max(x for x,y in component)+1,max(y for x,y in component)+1
        if (right-left,bottom-top,len(component)) != (width,height,area):
            continue
        mask=bytes(int((x,y) in component) for y in range(top,bottom) for x in range(left,right))
        if hashlib.sha256(mask).hexdigest()!=digest:
            continue
        cx=sum(x for x,y in component)/area
        cy=sum(y for x,y in component)/area
        x,y=min(component,key=lambda p:(p[0]-cx)**2+(p[1]-cy)**2)
        found.append({"x":x,"y":y,"bounds":[left,top,right,bottom],"mask_sha256":digest,"component_area":area})
    if len(found)!=1:
        raise ValueError("The exact measured arrival "+kind+" icon is absent or ambiguous")
    return found[0]


def _avatar(image: Image.Image, rows: dict, name: str) -> dict:
    title,residential=_one(rows,name),_one(rows,"residential")
    sizes=[box for label,boxes in rows.items() if re.fullmatch(r"[0-9]{2}x[0-9]{2}",label) for box in boxes]
    if len(sizes)!=1:
        raise ValueError("Selected lot size is absent or ambiguous")
    size=sizes[0]
    cx=(title[0]+title[2])/2
    if not (image.width*.55<cx<image.width*.85 and image.height*.55<title[1]<image.height*.7
            and title[3]<residential[1]<residential[3]<size[1] and 70<=size[1]-residential[3]<=160
            and abs((residential[0]+residential[2])/2-cx)<=30 and abs((size[0]+size[2])/2-cx)<=30):
        raise ValueError("Household name, Residential and dimensions are not one selected card")
    radius=max(40,title[2]-title[0])
    bounds=[round(cx-radius),residential[3]+4,round(cx+radius),size[1]-3]
    crop=image.crop(bounds).convert("RGB")
    values=list(crop.get_flattened_data() if hasattr(crop,"get_flattened_data") else crop.getdata())
    dark=sum(max(p)-min(p)>=12 and min(p)<140 for p in values)
    if len(set(values))<200 or not .025<dark/len(values)<.65:
        raise ValueError("Selected household avatar is absent or occluded")
    return {"bounds":bounds,"sha256":hashlib.sha256(crop.tobytes()).hexdigest(),
            "avatar_present_verified":True,"facial_identity_verified":False}


def _classify(observed: dict, image: Image.Image, expected_name: str) -> dict:
    rows=_rows(observed)
    if image.size!=(observed["width"],observed["height"]):
        raise ValueError("Arrival OCR and pixels differ")
    result={"surface":"unknown","actions":{},"world":None}
    if "select a season to play in!" in rows:
        heading=_one(rows,"select a season to play in!")
        labels=[_one(rows,name) for name in ("spring","summer","fall","winter")]
        if (not heading[3]<min(box[1] for box in labels)
                or max(box[1] for box in labels)-min(box[1] for box in labels)>3
                or not all(labels[i][2]<labels[i+1][0] for i in range(3))):
            raise ValueError("Season arrangement differs from the qualified native layout")
        if all(len(rows.get(label,[]))==1 for label in _SPRING_LINES):
            return {**result,"surface":"spring-selected","actions":{"confirm-spring":_icon(image,"check")}}
        if any(label in rows for label in _SPRING_LINES):
            raise ValueError("Spring description is incomplete")
        spring,summer=labels[:2]
        center=(spring[0]+spring[2])/2
        radius=((summer[0]+summer[2])/2-center)/2
        region=(round(center-radius),heading[3],round(center+radius),spring[1])
        return {**result,"surface":"season-picker","actions":{"select-spring":_icon(image,"spring",region)}}
    if "oasis springs" in rows:
        header=_one(rows,"oasis springs")
        if header[3]>image.height*.12 or not image.width*.3<header[0]<image.width*.7:
            raise ValueError("Oasis Springs is not the unique native world header")
        result.update(surface="oasis-map",world="Oasis Springs")
        name=" ".join(expected_name.split()).casefold()
        if name in rows and "residential" in rows:
            return {**result,"surface":"selected-household","selected_household_name":expected_name,
                    "avatar":_avatar(image,rows,name),"actions":{"play-household":_icon(image,"play")}}
        from game_map import marker_target
        ocr={"ok":True,"width":image.width,"height":image.height,"lines":[
            {"text":line["text"],"words":[{"text":line["text"],"x":line["rect"][0],"y":line["rect"][1],
             "width":line["rect"][2]-line["rect"][0],"height":line["rect"][3]-line["rect"][1]}]}
            for line in observed["lines"]]}
        try:
            result["played_marker"]=marker_target(image,ocr,"Oasis Springs")
            result["actions"]["select-lot"]={"measured_played_lot":True}
        except ValueError:
            result["marker_pending"]=True
        return result
    if len(rows) <= 3:
        from game_load import loading_pixels
        if loading_pixels(image):
            return {**result,"surface":"loading"}
    if "paused" in rows:
        return {**result,"surface":"live-pixels-unverified"}
    return result


def _household_metadata(ctx, target: dict, sim_id: str) -> dict:
    from save_household import read
    return read(plain(ctx.profile/"saves"/f"Slot_{target['slot_id']:08x}.save"),
                target["expected_save_sha256"],target["household_id"],sim_id)


def _binding(ctx, session, target: dict) -> dict:
    if session.identity["pid"]!=target["expected_pid"]:
        raise ValueError("The exact arrival game PID changed")
    path=game.proofs(ctx,target["load_proof_id"])
    if checksum(plain(path))!=target["load_proof_sha256"]:
        raise ValueError("The exact indexed-load proof changed")
    proof=_read(path)
    identity=proof.get("identity",{})
    if (proof.get("operation")!="load-exact-existing-disposable-save" or proof.get("input_replay_attempted") is not False
            or proof.get("save_files_unchanged") is not True or proof.get("before_saves")!=proof.get("after_saves")
            or any(identity.get(k)!=session.identity.get(k) for k in ("pid","test_token","script_sha256"))):
        raise ValueError("Load proof does not authenticate this current process/profile/script")
    expected={"slot_id":target["slot_id"],"household_id":target["household_id"],
              "save_guid":target["save_guid"],"file_sha256":target["expected_save_sha256"]}
    if any(proof.get("target",{}).get(k)!=v for k,v in expected.items()):
        raise ValueError("Arrival slot/GUID/household/hash differs from indexed load")
    from game_map import _indexed_play_receipt
    _indexed_play_receipt(proof,None,target["expected_pid"])
    sim_id=_id(proof["target"].get("sim_id"))
    metadata=_household_metadata(ctx,target,sim_id)
    household=metadata.get("household",{})
    if (metadata.get("file_sha256")!=target["expected_save_sha256"] or metadata.get("save_guid")!=target["save_guid"]
            or metadata.get("slot_id")!=target["slot_id"] or metadata.get("active_household_id")!=target["household_id"]
            or str(household.get("id"))!=target["household_id"]
            or " ".join(str(household.get("name","")).split()).casefold()!=target["expected_household_name"].casefold()):
        raise ValueError("Expected name is not the hash-bound indexed household")
    return {"sim_id":sim_id,"household_record_sha256":metadata.get("household_record_sha256"),
            "load_proof_sha256":target["load_proof_sha256"]}


def _analyze(ctx, observation: dict, name: str) -> dict:
    with Image.open(screen._frame(ctx,observation)) as image:
        return _classify(observation,image,name)


def _lot_receipt(ctx, session, target: dict) -> dict:
    root=screen._root(ctx)
    files=list(root.glob("input-*.json"))
    if len(files)>512:
        raise ValueError("Input inventory needs review before household Play")
    candidates=[]
    for path in files:
        receipt=_read(path)
        if receipt.get("generation")!=session.generation or receipt.get("action")!="played-lot":
            continue
        after=receipt.get("after",{})
        if (receipt.get("input_submitted") is not True or after.get("pid")!=target["expected_pid"]
                or not 0<=time.time()-after.get("created",0)<=180):
            continue
        if not menus._native_input(receipt.get("native",{}),{"width":after.get("width"),"height":after.get("height")},target["expected_pid"]):
            continue
        if _analyze(ctx,after,target["expected_household_name"])["surface"]!="selected-household":
            continue
        if (root/f"input-{after['revision']}.json").exists():
            raise ValueError("Selected household frame already owns input; do not replay Play")
        before=_read(root/f"observe-{receipt['revision']}.json")
        screen._lot_center(screen._frame(ctx,before),"Oasis Springs")
        candidates.append((after["created"],{"path":str(path),"sha256":checksum(path),
                                             "native_request_id":receipt.get("native_request_id")}))
    if not candidates:
        raise ValueError("Play requires a fresh verified screen_select_lot receipt for this household")
    return max(candidates,key=lambda row:row[0])[1]


def _inspect(ctx, target: dict) -> dict:
    session=_Session(ctx)
    bound=_binding(ctx,session,target)
    observed=screen._observe(ctx,session)
    recognized=_analyze(ctx,observed,target["expected_household_name"])
    for _attempt in range(4):
        if not recognized.get("marker_pending"):
            break
        time.sleep(1)
        observed=screen._observe(ctx,session)
        recognized=_analyze(ctx,observed,target["expected_household_name"])
    if recognized["surface"]=="selected-household":
        recognized["selection_receipt"]=_lot_receipt(ctx,session,target)
    revision=observed["revision"]
    menus._write(_root(ctx)/f"observe-{revision}.json",{"target":target,"binding":bound,
        "generation":session.generation,"created":time.time(),"observation":observed,"recognized":recognized},exclusive=True)
    return {"ok":True,"revision":revision,**recognized,"frame":observed,"target":target,
            "native_live_verified":False,"native_slot_verified":False}


def _native_live(session, target: dict, sim_id: str) -> dict | None:
    value=session.request("test_snapshot",sim_id=sim_id,test=True)
    if (value.get("ok") is not True or value.get("zone_running") is not True or value.get("in_build_buy") is not False
            or type(value.get("save_slot")) is not int or value.get("save_slot")!=target["slot_id"] or value.get("save_guid")!=target["save_guid"]
            or value.get("household_id")!=target["household_id"] or value.get("sim",{}).get("id")!=sim_id
            or value.get("sim",{}).get("instanced") is not True):
        return None
    return {k:value.get(k) for k in ("save_slot","save_guid","household_id","zone_id","zone_running","clock_speed")}


def _action(ctx, action: str, revision: str) -> dict:
    if action not in ("select-spring","confirm-spring","select-lot","play-household"):
        raise ValueError("Use one permitted named arrival action")
    _pattern(revision,r"[a-f0-9]{64}","arrival observation revision")
    root=_root(ctx)
    saved=_read(root/f"observe-{revision}.json")
    if not 0<=time.time()-saved["created"]<=120:
        raise ValueError("Arrival observation expired")
    session=_Session(ctx)
    if session.generation!=saved["generation"]:
        raise ValueError("Arrival process generation changed")
    target,observed=saved["target"],saved["observation"]
    bound=_binding(ctx,session,target)
    current=_analyze(ctx,observed,target["expected_household_name"])
    if {k:v for k,v in saved["recognized"].items() if k!="selection_receipt"}!=current:
        raise ValueError("Arrival observation or target changed")
    if action not in current["actions"]:
        raise ValueError("The requested arrival step is absent or ambiguous")
    if action=="play-household":
        _lot_receipt(ctx,session,target)
    route=_revision(session.generation,target)
    receipt=root/f"step-{route}-{action}.json"
    if receipt.exists():
        raise ValueError("This exact load route already owns that step; do not replay")
    point=current["actions"][action]
    if action=="select-lot":
        x,y=screen._lot_center(screen._frame(ctx,observed),"Oasis Springs")
        gesture={"kind":"played-lot","x":x,"y":y,"world":"Oasis Springs"}
    else:
        gesture={"kind":"click","button":"left","x":point["x"],"y":point["y"]}
    proof={"ok":False,"action":action,"revision":revision,"target":target,"input_submitted":None,
           "ui_transition_verified":False,"native_live_verified":False,"native_slot_verified":False,
           "input_replay_attempted":False,"outcome":"dispatch-intent"}
    menus._write(receipt,proof,exclusive=True)
    try:
        def preflight(before, fresh, submitted_gesture):
            _binding(ctx,session,target)
            recognized=_analyze(ctx,fresh,target["expected_household_name"])
            if recognized!=current or action not in recognized["actions"]:
                raise ValueError("Fresh arrival world/name/avatar/control differs before dispatch")
            if action=="play-household":
                _lot_receipt(ctx,session,target)
        delivered=screen._act(ctx,revision,gesture,"",preflight=preflight)
        proof.update(native=delivered,input_submitted=delivered.get("input_submitted"),
                     native_request_id=delivered.get("native_request_id"),outcome="destination-unverified")
        menus._write(receipt,proof)
        if delivered.get("input_submitted") is not True or delivered.get("outcome")=="native-input-unresolved":
            return proof
        after=delivered.get("after")
        for attempt in range(30 if action=="play-household" else 3):
            if attempt or not isinstance(after,dict):
                time.sleep(1)
                after=screen._observe(ctx,session)
            recognized=_analyze(ctx,after,target["expected_household_name"])
            proof.update(after=after,recognized=recognized)
            verified=recognized["surface"]=={"select-spring":"spring-selected","confirm-spring":"oasis-map",
                                               "select-lot":"selected-household"}.get(action)
            if action=="play-household":
                try:
                    live=_native_live(session,target,bound["sim_id"])
                except (ValueError,RuntimeError,OSError,TimeoutError):
                    live=None
                if live:
                    proof.update(native_live_verified=True,native_slot_verified=True,live=live)
                    verified=True
            if verified:
                proof.update(ok=True,outcome="arrival-transition-verified",ui_transition_verified=True,next_revision=after["revision"])
                break
        if isinstance(after,dict):
            record={"target":target,"binding":bound,"generation":session.generation,"created":time.time(),
                    "observation":after,"recognized":dict(proof.get("recognized",{}))}
            if record["recognized"].get("surface")=="selected-household":
                record["recognized"]["selection_receipt"]=_lot_receipt(ctx,session,target)
            path=root/f"observe-{after['revision']}.json"
            if not path.exists():
                menus._write(path,record,exclusive=True)
    except (OSError,ValueError,RuntimeError,TimeoutError,KeyError) as error:
        proof.update(ok=False,ui_transition_verified=False,native_live_verified=False,
                     native_slot_verified=False,outcome="unresolved",message=str(error))
    menus._write(receipt,proof)
    return proof


def register(api, ctx):
    @api.operation("arrival_inspect",scope="preview")
    def arrival_inspect(expected_pid: int, slot_id: int, household_id: str, save_guid: str,
                        expected_save_sha256: str, expected_household_name: str,
                        load_proof_id: str, load_proof_sha256: str) -> dict:
        """Inspect the exact indexed load's Spring/Oasis/selected-household arrival screen."""
        if type(expected_pid) is not int or not 0<expected_pid<2**32 or type(slot_id) is not int or not 0<slot_id<0xffffffff:
            raise ValueError("Use the exact positive running PID and normal save slot")
        target={"expected_pid":expected_pid,"slot_id":slot_id,"household_id":_id(household_id),"save_guid":_id(save_guid),
                "expected_save_sha256":_pattern(expected_save_sha256,r"[a-f0-9]{64}","save SHA-256"),
                "expected_household_name":_text(expected_household_name,128,"indexed household name").strip(),
                "load_proof_id":_pattern(load_proof_id,r"[a-f0-9]{32}","indexed load proof ID"),
                "load_proof_sha256":_pattern(load_proof_sha256,r"[a-f0-9]{64}","indexed load proof SHA-256")}
        return _inspect(ctx,target)

    @api.operation("arrival_action",scope="live")
    def arrival_action(action: Action, expected_revision: str) -> dict:
        """Perform one measured arrival step once and independently verify its fresh destination."""
        return _action(ctx,action,expected_revision)
