"""Owned native CAS companion room observations without an AS3 peer."""
from __future__ import annotations

from datetime import datetime
from contextlib import closing
import hashlib
from pathlib import Path
import re
import sqlite3
import time
from typing import Literal
from uuid import uuid4

from PIL import Image, ImageChops, ImageStat

from . import menus, screen, cas_palette
from .live import _Session, _id, _pattern, _revision
from ..utils.sims4_backend import plain, checksum, strict_json


def _root(ctx) -> Path:
    base = plain(ctx.scratch, directory=True)
    for name in ("profile", "original", "game"):
        protected = getattr(ctx, name, None)
        if protected and (base == Path(protected) or Path(protected) in base.parents):
            raise ValueError("CAS room receipts must be outside profiles and game files")
    root = base / "cas-room"
    root.mkdir(exist_ok=True)
    return plain(root, directory=True)


def _read(path: Path) -> dict:
    path = plain(path)
    if path.stat().st_size > 16*1024*1024:
        raise ValueError("CAS companion receipt exceeds its bounded size")
    result = strict_json(path.read_bytes())
    if not isinstance(result, dict):
        raise ValueError("CAS companion requires an object receipt")
    return result


def _retained(ctx, uid: str, operation: str) -> dict:
    _pattern(uid, r"[A-Za-z0-9][A-Za-z0-9_.-]{7,95}", "completed local dispatch ID")
    database = plain(Path(ctx.scratch)/"bridge-v1.sqlite")
    with closing(sqlite3.connect(database.as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("pragma query_only=on")
        db.execute("pragma trusted_schema=off")
        if db.execute("pragma application_id").fetchone()[0] != 0x534D3401:
            raise ValueError("Not the bound first-party Sims bridge journal")
        rows = db.execute("select operation,started,finished,phase,response from requests where binding=? and uid=?",
                          (ctx.binding,uid)).fetchall()
    if (len(rows)!=1 or rows[0]["operation"]!=operation or rows[0]["phase"]!="completed"
            or not rows[0]["finished"] or not rows[0]["response"] or len(rows[0]["response"])>16*1024*1024):
        raise ValueError("The exact retained completed dispatch is absent or ambiguous")
    row = dict(rows[0])
    response = strict_json(row.pop("response"))
    if (response.get("ok") is not True or response.get("operation")!=operation
            or response.get("dispatch_id")!=uid or response.get("state")!="completed"
            or not isinstance(response.get("result"),dict) or response["result"].get("ok") is not True):
        raise ValueError("The retained operation has no verified completed result")
    return {**row,"dispatch_id":uid,"result":response["result"],"response_sha256":_revision(response)}


def _envelope(ctx, source: str, digest: str, operation: str) -> dict:
    _pattern(digest,r"[a-f0-9]{64}","retained read envelope SHA-256")
    path = plain(Path(source))
    scratch = plain(Path(ctx.scratch),directory=True)
    if scratch not in path.parents or path.suffix.lower()!=".json" or checksum(path)!=digest:
        raise ValueError("Use the exact pinned read envelope inside this QA scratch")
    value = _read(path)
    if (value.get("protocol")!="sims4/1" or value.get("operation")!=operation or value.get("state")!="completed"
            or value.get("ok") is not True or not isinstance(value.get("result"),dict)
            or value["result"].get("ok",True) is not True):
        raise ValueError("The supplied read envelope is not that completed first-party operation")
    return {"dispatch_id":value.get("dispatch_id"),"result":value["result"],
            "response_sha256":digest,"source":str(path)}


def _existing_live(value: dict, target: dict, paired=None) -> None:
    from game_save import _save_live_context
    _save_live_context(value,target)
    if (type(value.get("save_slot")) is not int or value["save_slot"]!=target["slot_id"]
            or type(value.get("clock_speed")) is not int or value["clock_speed"]!=0
            or type(value["sim"].get("occult_flags")) is not int or value["sim"]["occult_flags"]!=1
            or type(value["sim"].get("current_form")) is not int or value["sim"]["current_form"]!=1
            or (paired is None and (value.get("persistence",{}).get("household_sim_ids")!=[target["sim_id"]]
            or value.get("persistence",{}).get("persisted_household_sim_ids")!=[target["sim_id"]]))):
        raise ValueError("Companion writes require one exact paused existing Human household")
    if paired is not None:
        from .cas_companion_peer import roster
        if (roster(value, target['sim_id']) != paired['roster'] or
                any(paired['target'].get(k) != target[k] for k in ('sim_id', 'save_guid', 'household_id'))):
            raise ValueError('The exact sealed companion pair changed.')


def _appearance(value: dict) -> dict:
    from apex_core.form_appearance import fingerprint
    payload=value.get("typed_payload")
    if not isinstance(payload,dict) or not payload or fingerprint(payload)["appearance_sha256"]!=value.get("appearance_sha256"):
        raise ValueError("Complete native appearance payload differs from its own fingerprint")
    return payload


def _indexed(ctx, target: dict) -> dict:
    from save_household import read
    result = read(plain(Path(ctx.profile)/"saves"/f"Slot_{target['slot_id']:08x}.save"),
                  target["expected_save_sha256"],target["household_id"],target["sim_id"])
    if (result.get("slot_id")!=target["slot_id"] or result.get("save_guid")!=target["save_guid"]
            or result.get("selected_household_is_active") is not True
            or result.get("selected_membership_verified") is not True):
        raise ValueError("The exact indexed disposable CAS origin changed")
    return result


def _bind(ctx, pid: int, status_proof: str, status_sha256: str, actor_proof: str,
          actor_sha256: str, native_proof: str, native_sha256: str, entry_id: str,
          slot_id: int, save_sha256: str) -> dict:
    session = _Session(ctx)
    if type(pid) is not int or session.identity["pid"]!=pid or type(slot_id) is not int or not 0<slot_id<0xffffffff:
        raise ValueError("Use the exact current game PID and existing normal slot")
    _pattern(save_sha256,r"[a-f0-9]{64}","indexed save SHA-256")
    status = _envelope(ctx,status_proof,status_sha256,"apex_status")
    actor = _envelope(ctx,actor_proof,actor_sha256,"sim_status")
    native = _envelope(ctx,native_proof,native_sha256,"sim_native_form")
    entry = _retained(ctx,entry_id,"cas_enter")
    current, before, appearance, accepted = status["result"],actor["result"],native["result"],entry["result"]
    if (current.get("isolated") is not True or current.get("pid")!=pid
            or current.get("script_sha256")!=session.identity["script_sha256"]
            or current.get("script_connected") is not True):
        raise ValueError("Retained origin does not authenticate the current exact disposable process")
    target = {"pid":pid,"slot_id":slot_id,"sim_id":_id(before.get("sim",{}).get("id")),
              "household_id":_id(before.get("household_id")),"save_guid":_id(before.get("save_guid")),
              "expected_save_sha256":save_sha256}
    paired = None
    if accepted.get('companion_peer_before') is not None:
        from . import cas_companion_peer
        paired = cas_companion_peer.load(ctx, session, accepted['companion_peer_before'])
        if any(paired['target'].get(k) != target[k] for k in paired['target']):
            raise ValueError('The retained companion preflight is not this exact original save target.')
    selected = None
    if accepted.get("companion_selected_before") is not None:
        if paired is not None:
            raise ValueError("A visit cannot have conflicting preservation owners.")
        from . import cas_selected_hybrid
        ref = accepted["companion_selected_before"]
        selected = cas_selected_hybrid.bind_entry(ctx, session, ref, entry_id, target)
        evidence = cas_selected_hybrid.load(ctx, session, ref, target)
        for value in (before, accepted["before"], appearance.get("live_context",{})):
            if cas_selected_hybrid._scope(value, target, evidence["roster"], target["sim_id"], slot_id) != evidence["scope"]:
                raise ValueError("The retained selected hybrid no longer matches the captured household.")
        original = evidence["seal"]["appearances"]["1"]
        if (appearance.get("stored_form_present") is not True or
                any(appearance.get("appearance", {}).get(key) != original[key]
                    for key in ("appearance_sha256", "field_sha256"))):
            raise ValueError("Hybrid Human appearance no longer matches the reviewed original.")
    else:
        _existing_live(before,target,paired)
        _existing_live(accepted.get("before",{}),target,paired)
        _existing_live(appearance.get("live_context",{}),target,paired)
    if (accepted.get("transition")!="cas-entry-submitted" or accepted.get("requested_editor")!="existing-household-full"
            or accepted.get("request_state")!="completed"
            or re.fullmatch(r"[a-f0-9]{32}",str(accepted.get("request_id",""))) is None
            or appearance.get("sim_id")!=target["sim_id"] or appearance.get("form_flags")!=1
            or appearance.get("appearance",{}).get("typed_payload") is None):
        raise ValueError("A retained full native before appearance and exact accepted existing-household entry are required")
    entry_time = datetime.fromisoformat(entry["started"]).timestamp()
    # entry.before is the fresh game-thread snapshot inside the authenticated
    # accepted entry. Public read envelopes are deliberately not journaled.
    for value in (accepted["before"],appearance["live_context"]):
        if value["sim"]["outfit_sha256"]!=before["sim"]["outfit_sha256"]:
            raise ValueError("Origin appearance changed before CAS entry")
    _appearance(appearance["appearance"])
    indexed = _indexed(ctx,target)
    ident = uuid4().hex
    path = _root(ctx)/(ident+".json")
    record = {"schema":1,"kind":"native-cas-companion-origin","origin_id":ident,
              "generation":session.generation,"identity":session.identity,"target":target,
              "sim_name":before["sim"]["name"],"before":before,"native_before":appearance,
              "entry":entry,"created":time.time(),"indexed_household_sha256":indexed.get("household_record_sha256"),
              "sources":{name:{k:row[k] for k in ("dispatch_id","response_sha256","source")}
                         for name,row in (("status",status),("actor",actor),("native",native))}}
    if paired is not None:
        record['companion_peer'] = paired
        binding=accepted.get("companion_visit_binding")
        if binding is not None:
            if (not isinstance(binding,dict) or binding.get("selected")!=target["sim_id"]
                    or binding.get("members")!=[paired["peer_id"]]
                    or type(binding.get("peer_accept_available")) is not bool
                    or type(binding.get("entry_serial")) is not int or not 0<binding["entry_serial"]<2**64):
                raise ValueError("The native CAS command did not retain this exact pair of owners.")
            _pattern(binding.get("visit_id"),r"[a-f0-9]{32}","new companion visit")
            record['companion_visit_binding']=binding
    if selected is not None:
        record['selected_hybrid'] = selected
    menus._write(path,record,exclusive=True)
    return {"ok":True,"origin_id":ident,"origin_sha256":checksum(path),"target":target,
            "entry_request_id":accepted["request_id"],"input_submitted":False,"before_retained":True}


def _origin(ctx, ident: str, digest: str, session=None) -> dict:
    _pattern(ident,r"[a-f0-9]{32}","CAS origin ID")
    _pattern(digest,r"[a-f0-9]{64}","CAS origin SHA-256")
    path = plain(_root(ctx)/(ident+".json"))
    if checksum(path)!=digest:
        raise ValueError("The immutable CAS origin receipt changed")
    value = _read(path)
    if session is not None and (value["generation"]!=session.generation or value["target"]["pid"]!=session.identity["pid"]):
        raise ValueError("CAS origin belongs to another process generation")
    return value


def _runs(values):
    result=[]
    start=None
    for index,on in enumerate([*values,False]):
        if on and start is None:
            start=index
        elif not on and start is not None:
            result.append((start,index));start=None
    return result


def _catalog(image: Image.Image, lines: list, origin_id: str) -> list:
    """Measure visible thumbnail cells from repeated native image gutters."""
    headings=[row["rect"] for row in lines if row["text"].strip().casefold()=="tops"]
    if len(headings)!=1:
        return []
    title=headings[0]
    pixels=image.convert("RGB").load()
    width,height=image.size
    left=max(0,round((title[0]+title[2])/2-width*.18))
    right=width-25
    top=title[3]+20
    bottom=round(height*.95)
    def white(x,y):
        value=pixels[x,y]
        return min(value)>222 and max(value)-min(value)<25
    counts={x:sum(white(x,y) for y in range(top,bottom)) for x in range(left,right)}
    noise=max(12,round((bottom-top)*.02))
    starts=[x for x in range(left+2,right) if counts[x]>=(bottom-top)*.5
            and counts[x-1]<=noise and counts[x-2]<=noise]
    layouts=[]
    for index,first in enumerate(starts):
        for second in starts[index+1:]:
            pitch=second-first
            if not 30<=pitch<=260:
                continue
            occupied=[x for x in range(first+pitch//2,second) if counts[x]>noise]
            if not occupied:
                continue
            cell_width=max(occupied)+1-first
            if not .75<=cell_width/pitch<=.97:
                continue
            columns=[first]
            while len(columns)<32:
                candidates=[x for x in starts if abs(x-(columns[-1]+pitch))<=2]
                if len(candidates)!=1:
                    break
                columns.append(candidates[0])
            if len(columns)>=2:
                layouts.append((len(columns),columns,pitch,cell_width))
    if not layouts:
        return []
    layouts.sort(key=lambda row:row[0],reverse=True)
    best=layouts[0]
    if len(layouts)>1 and layouts[1][0]==best[0] and layouts[1][1]!=best[1]:
        raise ValueError("Native thumbnail column geometry is ambiguous")
    _,columns,pitch,cell_width=best
    row_starts=[]
    for column in columns:
        active=[sum(white(x,y) for x in range(column,column+cell_width))>5 for y in range(top,bottom)]
        row_starts += [top+a for a,b in _runs(active) if b-a>=30]
    clustered=[]
    for y in sorted(row_starts):
        if not clustered or y-clustered[-1]>4:
            clustered.append(y)
    if len(clustered)<3:
        return []
    gaps=[b-a for a,b in zip(clustered,clustered[1:])]
    row_pitch=max(set(gaps),key=gaps.count)
    if not cell_width<=row_pitch<=cell_width*2 or gaps.count(row_pitch)<2:
        return []
    ys=[clustered[0]]
    for y in clustered[1:]:
        if abs(y-(ys[-1]+row_pitch))<=3:
            ys.append(y)
    gap=pitch-cell_width
    cell_height=row_pitch-gap
    result=[]
    for row,y in enumerate(ys):
        if y+cell_height>bottom:
            continue  # Partial last-row cards are never pointer targets.
        for col,x in enumerate(columns):
            rect=[x,y,x+cell_width,y+cell_height]
            inner=[x+8,y+8,x+cell_width-8,y+cell_height-18]
            if inner[2]<=inner[0] or inner[3]<=inner[1]:
                continue
            thumbnail=image.crop(inner).convert("RGB")
            sha=hashlib.sha256(thumbnail.tobytes()).hexdigest()
            green=total=0
            for py in range(max(0,y-6),min(height,y+cell_height+6)):
                for px in range(max(0,x-6),min(width,x+cell_width+6)):
                    if x+4<=px<x+cell_width-4 and y+4<=py<y+cell_height-4:
                        continue
                    r,g,b=pixels[px,py]
                    total+=1
                    green+=int(g>=175 and g-r>=30 and g-b>=70)
            result.append({"target_id":_revision(origin_id,"Tops",rect,sha),"bounds":rect,"inner":inner,
                           "row":row,"column":col,"thumbnail_sha256":sha,
                           "selection_border_fraction":green/max(total,1),
                           "x":(rect[0]+rect[2])//2,"y":(rect[1]+rect[3])//2,
                           "identity_scope":"visible-native-thumbnail-only"})
    return result


_EXIT_GLYPHS={
    "cancel":(17,17,144,"4b3833f7dea4660a25e581d80be33f26a925f1d41ba1fa37255af2a70153d4ce"),
    "accept":(27,26,202,"3b8edbc9212e2b7296cee3c9713982bccf96a17f1f44219aa10074499ceb4487")}


def _exits(image: Image.Image) -> dict:
    width,height=image.size
    pixels=image.convert("RGB").load()
    points={(x,y) for y in range(round(height*.93),height) for x in range(round(width*.94),width)
            if min(pixels[x,y])>=170 and max(pixels[x,y])-min(pixels[x,y])<=35}
    found={key:[] for key in _EXIT_GLYPHS}
    while points:
        pending=[points.pop()];component=set()
        while pending:
            x,y=pending.pop();component.add((x,y))
            for adjacent in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if adjacent in points:
                    points.remove(adjacent);pending.append(adjacent)
        if len(component)<100:
            continue
        left,top=min(x for x,y in component),min(y for x,y in component)
        right,bottom=max(x for x,y in component)+1,max(y for x,y in component)+1
        for name,(w,h,area,pin) in _EXIT_GLYPHS.items():
            if (right-left,bottom-top,len(component))!=(w,h,area):
                continue
            shape=bytes(int((x,y) in component) for y in range(top,bottom) for x in range(left,right))
            if hashlib.sha256(shape).hexdigest()==pin:
                found[name].append({"x":(left+right)//2,"y":(top+bottom)//2,
                                    "bounds":[left,top,right,bottom],"glyph_sha256":pin})
    return {name:values[0] for name,values in found.items() if len(values)==1}


def _palette(image: Image.Image, lines: list) -> dict | None:
    """Compatibility measurement with precise slider rather than whole submenu bounds."""
    hue=cas_palette.hue_control(image,lines,"measurement-only")
    if hue is None or len(cas_palette.swatches(image,hue,"measurement-only"))<2:
        return None
    return {"visible":True,"rainbow_track_bounds":hue["bounds"],"actions_qualified":True}


def _person(image: Image.Image) -> dict:
    width,height=image.size
    pixels=image.convert("RGB").load()
    points=set()
    for y in range(round(height*.04),round(height*.91)):
        for x in range(round(width*.25),round(width*.6)):
            r,g,b=pixels[x,y]
            if max(r,g,b)<145:
                points.add((x,y))
    largest=set()
    components=[]
    while points:
        pending=[points.pop()];component=set()
        while pending:
            x,y=pending.pop();component.add((x,y))
            for adjacent in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if adjacent in points:
                    points.remove(adjacent);pending.append(adjacent)
        if len(component)>len(largest):
            largest=component
        if len(component)>=300:
            xs=[x for x,y in component];ys=[y for x,y in component]
            components.append([min(xs),min(ys),max(xs)+1,max(ys)+1])
    if not largest:
        raise ValueError("No bounded native CAS Sim silhouette")
    left,top=min(x for x,y in largest),min(y for x,y in largest)
    right,bottom=max(x for x,y in largest)+1,max(y for x,y in largest)+1
    # Bright or cyan garments can separate the same Sim's head from trousers.
    # Establish the torso region from two independent aligned native body
    # landmarks instead of requiring the newly chosen shirt to be dark/orange.
    if bottom-top<=height*.65:
        candidates=[]
        for head in components:
            for lower in components:
                if (height*.04<=head[1]<height*.2 and head[3]<height*.4 and lower[1]>head[1]
                        and lower[3]>height*.8 and lower[3]-head[1]>height*.65
                        and abs((head[0]+head[2]-lower[0]-lower[2])/2)<width*.05
                        and min(head[2],lower[2])>max(head[0],lower[0])):
                    candidates.append([min(head[0],lower[0]),head[1],max(head[2],lower[2]),lower[3]])
        if not candidates:
            raise ValueError("Independent CAS head/lower-body region proof is unavailable")
        left,top,right,bottom=max(candidates,key=lambda box:box[3]-box[1])
    if not (height*.65<bottom-top<height*.9 and width*.04<right-left<width*.22):
        raise ValueError("CAS Sim silhouette differs from the qualified view")
    cx=(left+right)//2
    torso=[round(cx-(right-left)*.2),round(top+(bottom-top)*.18),
           round(cx+(right-left)*.2),round(top+(bottom-top)*.48)]
    return {"bounds":[left,top,right,bottom],"torso_bounds":torso,
            "torso_sha256":hashlib.sha256(image.crop(torso).convert("RGB").tobytes()).hexdigest(),
            "region_scope":"native-body-landmarks-independent-of-garment-color"}


def _photo(ctx, revision: str, origin: dict) -> dict:
    _pattern(revision,r"[a-f0-9]{64}","retained native frame revision")
    value=_read(screen._root(ctx)/f"observe-{revision}.json")
    if (value.get("generation")!=origin["generation"] or value.get("pid")!=origin["target"]["pid"]
            or value.get("overlay") is not False or value.get("blocked")
            or value.get("created",0)<datetime.fromisoformat(origin["entry"]["started"]).timestamp()-1):
        raise ValueError("Photo does not belong to this accepted native entry and exact process")
    screen._frame(ctx,value)
    return value


def _upper_body(person: dict, image: Image.Image | None = None) -> dict | None:
    """The top garment hit region in the qualified full-height adult view."""
    left,top,right,bottom=person["torso_bounds"]
    x=(left+right)//2
    y=top+(bottom-top)//3
    if right-left<48 or bottom-top<220 or not (left+16<x<right-16 and top+32<y<bottom-32):
        return None
    if image is not None:
        # A raised arm or a swinging leg can offset the center of a full-body
        # silhouette. Find a continuous interior patch on the garment itself.
        # Both the original anatomical bounds and the fresh-image gate apply.
        sample=top+round((bottom-top)*.40)
        radius=min(190, right-left+80)
        start=max(0, x-radius)
        stop=min(image.width, x+radius)
        if top+32<sample<bottom-32 and 18<=sample<image.height-18:
            band=image.crop((start,sample-17,stop,sample+18)).convert('RGB')
            pixels=band.load()
            runs=_runs([all(max(pixels[i,j])<105 for j in range(0,35,3)) for i in range(band.width)])
            inside=[(start+a,start+b) for a,b in runs
                    if 72<=b-a<=270 and start+a<x<start+b and a>0 and b<band.width]
            if len(inside)==1:
                a,b=inside[0]
                lo,hi=max(left+17,a+25),min(right-17,b-25)
                if lo<=hi:
                    x=max(lo,min(hi,(a+b)//2))
                    y=sample
    return {"x":x,"y":y,"bounds":[left,top,right,bottom]}


def _remember_name(ctx,origin,frame,analysis):
    """Keep distinct exact text renderings for this visit (closed and open catalog)."""
    anchor=analysis.get("name_anchor")
    if not anchor or not analysis.get("name_verified"):
        return
    source=frame["revision"]
    folder=_root(ctx)
    prefix=origin["origin_id"]+"-name-"
    path=folder/(prefix+anchor["sha256"]+".json")
    if not path.exists() and len(list(folder.glob(prefix+"*.json")))<8:
        menus._write(path,dict(anchor,generation=origin["generation"],source_revision=source),exclusive=True)


def _known_name(ctx,origin,image,name):
    prefix=origin["origin_id"]+"-name-"
    for path in sorted(_root(ctx).glob(prefix+"*.json"))[:8]:
        saved=_read(path)
        if saved.get("generation")!=origin["generation"] or path.stem!=prefix+saved.get("sha256",""):
            continue
        bounds=saved["bounds"]
        if hashlib.sha256(image.crop(bounds).convert("RGB").tobytes()).hexdigest()!=saved["sha256"]:
            continue
        source=_photo(ctx,saved["source_revision"],origin)
        rows=[r for r in source["lines"] if " ".join(r["text"].split()).casefold()==name
              and r["rect"][3]<image.height*.05 and r["rect"][2]<image.width*.2]
        if len(rows)!=1:
            continue
        l,t,r,b=rows[0]["rect"]
        if bounds!=[max(0,l-4),max(0,t-3),r+4,b+3]:
            continue
        with Image.open(screen._frame(ctx,source)) as ref:
            # Require the unchanged name field around the text too. A longer
            # name sharing the same prefix must not select a different Sim.
            area=(max(0,l-8),max(0,t-3),max(245,r+12),b+3)
            if ref.crop(area).convert("RGB").tobytes()==image.crop(area).convert("RGB").tobytes():
                return True
    return False


def _analyze(ctx, observed: dict, origin: dict) -> dict:
    if (observed.get("pid")!=origin["target"]["pid"] or observed.get("overlay") is not False
            or observed.get("blocked") or (observed.get("width"),observed.get("height"))!=(2560,1385)):
        raise ValueError("Unobstructed owned native CAS frame at the qualified layout is required")
    path=screen._frame(ctx,observed)
    lines=observed.get("lines")
    if (not isinstance(lines,list) or not 1<=len(lines)<=256
            or any(not isinstance(row,dict) or not isinstance(row.get("text"),str)
                   or not isinstance(row.get("rect"),list) or len(row["rect"])!=4
                   or any(type(n) is not int for n in row["rect"])
                   or not 0<=row["rect"][0]<row["rect"][2]<=observed["width"]
                   or not 0<=row["rect"][1]<row["rect"][3]<=observed["height"] for row in lines)):
        raise ValueError("CAS room needs bounded measured OCR rows")
    labels=[" ".join(row["text"].split()).casefold() for row in lines]
    if any(any(word in label for word in screen.UNSAFE) for label in labels):
        raise ValueError("A consequential dialog blocks companion CAS controls")
    result={"surface":"unknown","cas_room_visible_verified":False,"catalog":[],"actions":{},
            "as3_peer_required":False,"native_item_identity_verified":False,"write_authority":"existing-bound-ui-only"}
    with Image.open(path) as image:
        if any("cancel" in label or "are you sure" in label or label in ("yes","no","ok","0k") for label in labels):
            return {**result,"surface":"unqualified-cas-modal","modal_text":labels}
        exits=_exits(image)
        if set(exits)!={"accept","cancel"}:
            return result
        name=" ".join(origin["sim_name"].split()).casefold()
        names=[row for row in lines if " ".join(row["text"].split()).casefold()==name
               and row["rect"][3]<image.height*.05 and row["rect"][2]<image.width*.2]
        identity=False
        if len(names)==1:
            rect=names[0]["rect"]
            anchor=[max(0,rect[0]-4),max(0,rect[1]-3),rect[2]+4,rect[3]+3]
            identity=True
            result["name_anchor"]={"bounds":anchor,"sha256":hashlib.sha256(image.crop(anchor).convert("RGB").tobytes()).hexdigest()}
        elif len(names)==0:
            anchor_path=_root(ctx)/(origin["origin_id"]+"-name.json")
            if anchor_path.is_file():
                anchor=_read(anchor_path)
                identity=(anchor.get("generation")==origin["generation"]
                          and hashlib.sha256(image.crop(anchor["bounds"]).convert("RGB").tobytes()).hexdigest()==anchor["sha256"])
            if not identity and not any(row["rect"][3]<image.height*.05 and row["rect"][2]<image.width*.2 for row in lines):
                identity=_known_name(ctx,origin,image,name)
        if not identity:
            return {**result,"surface":"cas-name-unverified"}
        person=_person(image)
        controls=cas_palette.inspect(image,lines,origin["origin_id"],[])
        catalog=[] if controls["expanded"] else _catalog(image,lines,origin["origin_id"])
        if not controls["expanded"]:
            controls=cas_palette.inspect(image,lines,origin["origin_id"],catalog)
        palette=({"visible":True,"rainbow_track_bounds":controls["hue"]["bounds"],"actions_qualified":True,
                  "hue":controls["hue"],"swatches":controls["swatches"]} if controls["expanded"] else None)
        actions={"cancel":exits["cancel"],"accept":exits["accept"]}
        if not catalog and not controls["expanded"] and "tops" not in labels and (body:=_upper_body(person,image)):
            actions["open-tops"]=body
        if controls["toggle"]:
            actions["close-swatches" if controls["expanded"] else "open-swatches"]=controls["toggle"]
        if controls["expanded"]:
            actions["set-hue"]=controls["hue"]
            actions["select-swatch"]={"target_ids":[row["target_id"] for row in controls["swatches"]]}
        else:
            actions.update({key:value for key,value in controls["toolbar"].items() if value["enabled"]})
        return {**result,"surface":"cas-tops-palette" if palette else "cas-tops" if catalog else "cas-room", "cas_room_visible_verified":True,
                "name_verified":True,"person":person,"catalog":catalog,"exit_controls":exits,
                "palette":palette,"palette_controls":controls,"actions":actions,
                **({"name_anchor":result["name_anchor"]} if "name_anchor" in result else {})}


def _attach(ctx, ident: str, digest: str, revisions: list[str]) -> dict:
    if not 1<=len(revisions)<=16 or len(revisions)!=len(set(revisions)):
        raise ValueError("Attach 1–16 distinct exact retained CAS frame revisions")
    session=_Session(ctx)
    origin=_origin(ctx,ident,digest,session)
    photos=[]
    for revision in revisions:
        observed=_photo(ctx,revision,origin)
        analyzed=_analyze(ctx,observed,origin)
        _remember_name(ctx,origin,observed,analyzed)
        if analyzed.get("name_anchor"):
            name_path=_root(ctx)/(ident+"-name.json")
            if not name_path.exists():
                menus._write(name_path,{**analyzed["name_anchor"],"generation":origin["generation"],
                                       "source_revision":revision},exclusive=True)
        photos.append({"revision":revision,"image_sha256":observed["image_sha256"],"analysis":analyzed})
    path=_root(ctx)/("photos-"+uuid4().hex+".json")
    menus._write(path,{"origin_id":ident,"origin_sha256":digest,"photos":photos},exclusive=True)
    return {"ok":True,"photos":photos,"photo_receipt":str(path),"photo_receipt_sha256":checksum(path),"input_submitted":False}


def _inspect(ctx, ident: str, digest: str) -> dict:
    session=_Session(ctx)
    origin=_origin(ctx,ident,digest,session)
    _indexed(ctx,origin["target"])
    observed=screen._observe(ctx,session)
    analyzed=_analyze(ctx,observed,origin)
    _remember_name(ctx,origin,observed,analyzed)
    if analyzed.get("name_anchor"):
        path=_root(ctx)/(ident+"-name.json")
        if not path.exists():
            menus._write(path,{**analyzed["name_anchor"],"generation":origin["generation"],
                              "source_revision":observed["revision"]},exclusive=True)
    menus._write(_root(ctx)/("observe-"+observed["revision"]+".json"),
                 {"origin_id":ident,"origin_sha256":digest,"observation":observed,"analysis":analyzed,
                  "generation":session.generation,"created":time.time()},exclusive=True)
    return {"ok":True,"revision":observed["revision"],"frame":observed,**analyzed,
            "native_cas_owner_verified":False,"ui_only":True}


def _same_thumbnail(ctx, before: dict, after: dict, first: dict, last: dict) -> float:
    if first["bounds"]!=last["bounds"] or first["inner"]!=last["inner"]:
        raise ValueError("The observed native thumbnail grid moved")
    with Image.open(screen._frame(ctx,before)) as a, Image.open(screen._frame(ctx,after)) as b:
        delta=ImageChops.difference(a.crop(first["inner"]).convert("RGB"),b.crop(last["inner"]).convert("RGB"))
        error=max(ImageStat.Stat(delta).mean)
    if error>18:
        raise ValueError("The exact visible catalog item changed before selection")
    return error


def _visual_choice(ctx, before: dict, after: dict, origin: dict, target: dict) -> dict:
    analyzed=_analyze(ctx,after,origin)
    matches=[card for card in analyzed["catalog"] if card["bounds"]==target["bounds"]]
    if len(matches)!=1:
        raise ValueError("Chosen catalog cell is no longer uniquely visible")
    card=matches[0]
    thumbnail_error=_same_thumbnail(ctx,before,after,target,card)
    person=_analyze(ctx,before,origin)["person"]
    with Image.open(screen._frame(ctx,before)) as a, Image.open(screen._frame(ctx,after)) as b:
        change=ImageStat.Stat(ImageChops.difference(a.crop(person["torso_bounds"]).convert("RGB"),
                                                  b.crop(person["torso_bounds"]).convert("RGB"))).mean
    selected=[row for row in analyzed["catalog"] if row["selection_border_fraction"]>=.2]
    verified=(card["selection_border_fraction"]>=.2 and len(selected)==1 and max(change)>12)
    return {"verified":verified,"selected_bounds":card["bounds"],"selection_border_fraction":card["selection_border_fraction"],
            "thumbnail_mean_error":thumbnail_error,"torso_mean_absolute_change":change,
            "correlated_visual_choice_verified":verified,"native_item_identity_verified":False,
            "identity_scope":"visible-native-thumbnail-and-rendered-torso-only"}


def _return_read(session, origin: dict, action: str, ctx=None) -> dict:
    target=origin["target"]
    live=session.request("test_snapshot",target["sim_id"],value="forms",test=True)
    # CAS can bring the same saved household back under its scratch slot.
    # Keep the original indexed slot immutable. A scratch return grants no
    # disk selection, slot authority, or independent proof of persistence.
    transient = type(live.get("save_slot")) is int and live["save_slot"]==0
    if transient:
        if (not 0<target["slot_id"]<0xffffffff or live.get("zone_id")!=origin["before"].get("zone_id")
                or live.get("save_guid")!=origin["before"].get("save_guid")
                or live["sim"].get("id")!=origin["before"]["sim"].get("id")):
            raise ValueError("The scratch return is not bound to the original household and zone.")
    actual = {**target,"slot_id":0} if transient else target
    paired = origin.get('companion_peer')
    if "selected_hybrid" in origin:
        if paired is not None or ctx is None or not transient:
            raise ValueError("An exact slot-zero return is required for the selected hybrid.")
        from . import cas_selected_hybrid
        review = cas_selected_hybrid.returned(ctx, session, origin["selected_hybrid"], action,
                                              origin=origin, live=live)
        return dict(review, native_live_return_verified=bool(review.get("native_visit_state")),
                    complete_cancel_preservation_verified=review["ok"] if action=="cancel" else None,
                    returned_under_scratch_slot=True, runtime_slot=0, original_slot=target["slot_id"],
                    native_item_identity_verified=False, save_reload_verified=False, live=live)
    _existing_live(live,actual,paired)
    native=session.request("test_form_snapshot",target["sim_id"],value={
        "form_flags":1,"save_guid":target["save_guid"],"household_id":target["household_id"],
        "include_native_record":False},test=True)
    if (native.get("ok") is not True or native.get("sim_id")!=target["sim_id"]
            or native.get("form_flags")!=1 or not isinstance(native.get("appearance",{}).get("typed_payload"),dict)):
        raise ValueError("The exact complete native returned appearance is unavailable")
    context=native.get("live_context",{})
    _existing_live(context,actual,paired)
    if any(context.get(k)!=live.get(k) for k in ("zone_id","client_id","save_guid","save_slot","household_id")):
        raise ValueError("The native Live session moved during CAS return readback.")
    active=live.get("sim",{}).get("full_appearance")
    if active is not None and _appearance(active)!=_appearance(native["appearance"]):
        raise ValueError("The native Live and selected form readbacks disagree.")
    same=_appearance(native["appearance"])==_appearance(origin["native_before"]["appearance"])
    result = {"native_live_return_verified":True,"complete_cancel_preservation_verified":same if action=="cancel" else None,
            "returned_under_scratch_slot":transient,"runtime_slot":actual["slot_id"],"original_slot":target["slot_id"],
            "disk_save_authority":False,"save_reload_verified":False,
            "appearance_changed":not same,"native_item_identity_verified":False,"live":live,"native_after":native,
            "ok":same if action=="cancel" else True}
    if paired is not None:
        from . import cas_companion_peer
        if ctx is None:
            raise ValueError('Companion return requires its exact bound evidence context.')
        proof = cas_companion_peer.returned(ctx, session, paired)
        result.update(proof)
        result['ok'] = result['ok'] and proof['companion_peer_preserved']
        if action == 'cancel':
            result['complete_cancel_preservation_verified'] = result['ok']
    return result


def _observe_decision(session, origin, action, prior=None, **inputs):
    """Only the in-game owner can acknowledge the captured decision. No client pixels or coordinates."""
    selected = origin.get("selected_hybrid")
    visit = selected or origin.get("companion_visit_binding")
    if not visit or action not in ("cancel","accept"):
        return None
    if action=="accept" and (selected is not None or visit.get("peer_accept_available") is not True):
        raise ValueError("This editor has no qualified native evidence for the requested hybrid edit.")
    intent = "cancel" if action=="cancel" else "accept-peer"
    args = dict(visit_id=visit["visit_id"], entry_serial=visit["entry_serial"])
    if prior is None:
        args.update(operation="arm-"+intent)
    else:
        if prior.get("visit_id")!=args["visit_id"] or prior.get("entry_serial")!=args["entry_serial"]:
            raise ValueError("The CAS decision was captured for another visit.")
        args.update(operation="complete-"+intent, nonce=prior["nonce"], **inputs)
    result=session.request("test_companion_decision",origin["target"]["sim_id"],value=args,test=True)
    if (result.get("ok") is not True or result.get("request_state")!="completed" or
            result.get("input_submitted") is not False or result.get("appearance_written") is not False):
        raise ValueError("The original decision observation was not acknowledged. "+str(result.get("message",""))[:220])
    if prior is None:
        if (result.get("state")!="observing" or result.get("visit_id")!=args["visit_id"]
                or result.get("entry_serial")!=args["entry_serial"]):
            raise ValueError("The native decision window did not bind this exact visit.")
        _pattern(result.get("nonce"),r"[a-f0-9]{32}","companion decision nonce")
    else:
        decision=result.get("decision",{})
        if decision.get("kind")!=intent or any(decision.get(k)!=args[k] for k in ("visit_id","entry_serial",*inputs)):
            raise ValueError("The verified native decision differs from the retained game inputs.")
    return result


def _action(ctx, revision: str, action: str, target_id: str="", confirm: bool=False, fraction: float=.5) -> dict:
    if action not in ("open-tops","select-item","cancel","accept",*cas_palette.ACTIONS):
        raise ValueError("Choose a supported measured CAS room action")
    _pattern(revision,r"[a-f0-9]{64}","fresh CAS room observation revision")
    root=_root(ctx)
    observed=_read(root/("observe-"+revision+".json"))
    if not 0<=time.time()-observed["created"]<=120:
        raise ValueError("CAS room observation expired")
    session=_Session(ctx)
    origin=_origin(ctx,observed["origin_id"],observed["origin_sha256"],session)
    pending=root/("unresolved-control-"+origin["origin_id"]+".json")
    if pending.exists():
        raise ValueError("A prior CAS control input is unresolved; retain its receipt and do not replay")
    if (root/("return-"+origin["origin_id"]+".json")).exists():
        raise ValueError("This CAS exit already has a retained intent; do not repeat it")
    _indexed(ctx,origin["target"])
    before=observed["observation"]
    planned=_analyze(ctx,before,origin)
    if not planned["cas_room_visible_verified"]:
        raise ValueError("The exact CAS room is not currently verified")
    target=None
    gesture=None
    if action in cas_palette.ACTIONS:
        _pattern(target_id,r"[a-f0-9]{64}","measured palette/history target ID")
        gesture,target=cas_palette.plan(planned["palette_controls"],action,target_id,fraction)
        if action=="set-hue" and abs(gesture["x"]-gesture["to_x"])<=2:
            return {"ok":True,"input_submitted":False,"already_at_requested_fraction":True,
                    "ui_transition_verified":False,"native_item_identity_verified":False}
        receipt=root/("input-"+revision+".json")
    elif action=="open-tops":
        target=planned["actions"].get(action)
        if planned["surface"]!="cas-room" or target is None or target_id or confirm:
            raise ValueError("Open Tops needs a full-height verified CAS room without a catalog")
        point={key:target[key] for key in ("x","y")}
        receipt=root/("input-"+revision+".json")
    elif action=="select-item":
        _pattern(target_id,r"[a-f0-9]{64}","visible native thumbnail ID")
        matches=[card for card in planned["catalog"] if card["target_id"]==target_id]
        if len(matches)!=1:
            raise ValueError("Choose one exact visible thumbnail returned by this observation")
        target=matches[0]
        if target["selection_border_fraction"]>=.2:
            return {"ok":True,"input_submitted":False,"already_selected":True,"ui_transition_verified":False,
                    "native_item_identity_verified":False}
        point={key:target[key] for key in ("x","y")}
        receipt=root/("input-"+revision+".json")
    else:
        if confirm is not True:
            raise ValueError("Explicitly confirm this exact existing household's CAS Accept or Cancel")
        point={key:planned["exit_controls"][action][key] for key in ("x","y")}
        receipt=root/("return-"+origin["origin_id"]+".json")
    if receipt.exists():
        raise ValueError("This CAS action already has a retained intent; do not repeat it")
    proof={"ok":False,"action":action,"origin_id":origin["origin_id"],"revision":revision,
           "target_id":target_id or None,"input_submitted":None,"ui_transition_verified":False,
           "native_item_identity_verified":False,"native_live_return_verified":False,"save_requested":False,
           "input_replay_attempted":False,"outcome":"dispatch-intent"}
    if action in cas_palette.ACTIONS:
        proof.update(measured_control=target,requested_fraction=fraction if action=="set-hue" else None)
    menus._write(receipt,proof,exclusive=True)
    preflight_passed=False

    def preflight(_before, fresh, gesture):
        nonlocal preflight_passed
        _origin(ctx,observed["origin_id"],observed["origin_sha256"],session)
        _indexed(ctx,origin["target"])
        current=_analyze(ctx,fresh,origin)
        if current["surface"]!=planned["surface"] or not current["cas_room_visible_verified"]:
            raise ValueError("CAS room or visible modal changed before dispatch")
        if action in cas_palette.ACTIONS:
            fresh_gesture,_=cas_palette.plan(current["palette_controls"],action,target_id,fraction)
            if fresh_gesture!=gesture:
                raise ValueError("The measured native palette/history control moved")
            with Image.open(screen._frame(ctx,before)) as old,Image.open(screen._frame(ctx,fresh)) as new:
                torso=planned["person"]["torso_bounds"]
                first=old.crop(torso).convert("RGB");last=new.crop(torso).convert("RGB")
                difference=ImageChops.difference(first,last)
                mean_drift=max(abs(a-b) for a,b in zip(ImageStat.Stat(first).mean,ImageStat.Stat(last).mean))
                if mean_drift>8 or max(ImageStat.Stat(difference).mean)>20:
                    raise ValueError("The rendered Sim changed since this palette/history review")
        elif action=="open-tops":
            current_target=current["actions"].get(action)
            if current_target is None:
                raise ValueError("The selected Sim's upper body is unavailable")
            left,top,right,bottom=current_target["bounds"]
            if not (left+16<point["x"]<right-16 and top+32<point["y"]<bottom-32):
                raise ValueError("The native Sim moved away from the measured top garment")
        elif action=="select-item":
            rows=[card for card in current["catalog"] if card["bounds"]==target["bounds"]]
            if len(rows)!=1:
                raise ValueError("The chosen native item moved")
            _same_thumbnail(ctx,before,fresh,target,rows[0])
        elif current["exit_controls"].get(action)!=planned["exit_controls"].get(action):
            raise ValueError("The native CAS exit control changed")
        preflight_passed=True
    try:
        if gesture is None:
            gesture={"kind":"click","button":"left",**point}
        witness=_observe_decision(session,origin,action)
        if witness is not None:
            proof["decision_window"]=witness
            menus._write(receipt,proof)
        delivered=screen._act(ctx,revision,gesture,"",preflight=preflight)
        proof.update(native_input=delivered,input_submitted=delivered.get("input_submitted"),
                     native_request_id=delivered.get("native_request_id"),outcome="destination-unverified")
        menus._write(receipt,proof)
        native=delivered.get("native",{})
        if (delivered.get("input_submitted") is not True
                or not menus._native_input(native,{"width":2560,"height":1385},origin["target"]["pid"])
                or native.get("request_id")!=delivered.get("native_request_id")
                or native.get("request_state")!="completed"
                or (gesture["kind"]=="drag" and (native.get("gesture_protocol")!=1
                    or native.get("input_may_be_partial") is not False or native.get("foreground_changed") is not False))):
            proof["outcome"]="native-input-unresolved"
            menus._write(receipt,proof)
            menus._write(pending,{"source_proof":str(receipt),"native_request_id":proof.get("native_request_id"),
                                  "action":action,"origin_id":origin["origin_id"]},exclusive=True)
            return {**proof,"proof_path":str(receipt),"proof_sha256":checksum(receipt)}
        if action=="accept" and witness is not None:
            proof["native_decision"]=_observe_decision(session,origin,action,witness,
                accept_request_id=proof["native_request_id"])
            menus._write(receipt,proof)
        after=delivered.get("after")
        if action in cas_palette.ACTIONS:
            analyzed=_analyze(ctx,after,origin)
            if not analyzed["cas_room_visible_verified"]:
                raise ValueError("The owned CAS room is not verified after palette/history input")
            with Image.open(screen._frame(ctx,before)) as first,Image.open(screen._frame(ctx,after)) as last:
                visual=cas_palette.verify(action,planned,analyzed,target,fraction,first,last,planned["person"]["torso_bounds"])
            proof.update(visual=visual,after=after,ok=visual["verified"],ui_transition_verified=visual["verified"],
                         outcome="palette-history-ui-verified" if visual["verified"] else "palette-history-ui-unverified")
        elif action=="open-tops":
            # Catalog opening animates after delivery. Only recapture frames.
            # No second gesture is allowed even if the requested pane never opens.
            for attempt in range(3):
                if attempt:
                    after=screen._observe(ctx,session)
                analyzed=_analyze(ctx,after,origin)
                verified=(analyzed["surface"]=="cas-tops" and analyzed["name_verified"]
                          and len(analyzed["catalog"])>0)
                if verified:
                    _remember_name(ctx,origin,after,analyzed)
                proof.update(after=after,measured_control=target,ok=verified,
                             ui_transition_verified=verified,visible_items=len(analyzed["catalog"]),
                             outcome="tops-catalog-verified" if verified else "tops-catalog-unverified")
                if verified or analyzed["surface"]!="cas-room":
                    break
        elif action=="select-item":
            visual=_visual_choice(ctx,before,after,origin,target)
            proof.update(visual=visual,after=after,ok=visual["verified"],ui_transition_verified=visual["verified"],
                         outcome="visual-item-choice-verified" if visual["verified"] else "visual-choice-unverified")
        else:
            for attempt in range(10):
                if attempt or not isinstance(after,dict):
                    time.sleep(1)
                    after=screen._observe(ctx,session)
                proof["after"]=after
                if action=="cancel" and after.get("surface")=="blocked":
                    from .cas_cancel import measured
                    measured(ctx,after,origin)
                    proof.update(outcome="cas-cancel-confirmation-required", confirmation_required=True,
                                 message="Exit Create A Sim requires confirmation to discard the current test edits.")
                    break
                if after.get("surface")=="paused-live" and not after.get("blocked"):
                    try:
                        returned=_return_read(session,origin,action,ctx)
                    except (ValueError,RuntimeError,OSError):
                        continue
                    _indexed(ctx,origin["target"])
                    proof.update(returned,ui_transition_verified=returned["ok"],
                                 outcome=("native-cas-return-verified" if returned["ok"] else
                                          "companion-peer-preservation-mismatch" if returned.get("companion_peer_drop_or_drift") else
                                          "cancel-preservation-mismatch"))
                    break
                analyzed=_analyze(ctx,after,origin)
                if analyzed["surface"]=="unqualified-cas-modal":
                    proof["modal"]=analyzed
                    break
    except (OSError,ValueError,RuntimeError,TimeoutError,KeyError,TypeError) as error:
        proof.update(ok=False,ui_transition_verified=False,outcome="unresolved",message=str(error))
        if not preflight_passed:
            proof.update(input_submitted=False,outcome="stopped-before-input")
    menus._write(receipt,proof)
    if proof.get("outcome")=="unresolved" and proof.get("input_submitted") is not False and not pending.exists():
        menus._write(pending,{"source_proof":str(receipt),"native_request_id":proof.get("native_request_id"),
                              "action":action,"origin_id":origin["origin_id"]},exclusive=True)
    return {**proof,"proof_path":str(receipt),"proof_sha256":checksum(receipt)}


def register(api, ctx):
    @api.operation("cas_room_confirm_cancel",scope="live")
    def confirm_cancel(origin_id: str, origin_sha256: str, cancel_sha256: str, confirm_discard: bool) -> dict:
        """Discard a pending test edit via the exact Exit Create A Sim confirmation and verify the household."""
        from . import cas_cancel
        return cas_cancel.confirm(ctx,origin_id,origin_sha256,cancel_sha256,confirm_discard)

    @api.operation("cas_room_verify_return")
    def verify_return(origin_id:str,origin_sha256:str,return_sha256:str)->dict:
        """Adjudicate a previously submitted CAS exit from its retained game receipt and two native reads. No input."""
        session=_Session(ctx)
        origin=_origin(ctx,origin_id,origin_sha256,session)
        path=plain(_root(ctx)/("return-"+origin_id+".json"))
        if checksum(path)!=_pattern(return_sha256,r"[a-f0-9]{64}","CAS return proof"):
            raise ValueError("The retained CAS return changed.")
        record=_read(path)
        receipt=record.get("native_input",{})
        native=receipt.get("native",{})
        uid=record.get("native_request_id")
        if (record.get("action") not in ("accept","cancel") or record.get("origin_id")!=origin_id
                or record.get("input_submitted") is not True or receipt.get("input_submitted") is not True
                or not re.fullmatch(r"[a-f0-9]{32}",str(uid)) or uid!=native.get("request_id")
                or native.get("request_state")!="completed" or receipt.get("native_request_id")!=uid
                or record.get("revision")!=receipt.get("revision")
                or not menus._native_input(native,{"width":2560,"height":1385},origin["target"]["pid"])):
            raise ValueError("The CAS exit has no matching game input receipt.")
        discard = None
        if record["action"] == "cancel" and (
                record.get("outcome") == "cas-cancel-confirmation-required" or
                (_root(ctx)/("discard-edits-"+origin_id+".json")).exists()):
            from . import cas_cancel
            discard = cas_cancel.confirmed_discard(ctx, origin, return_sha256)
        _indexed(ctx,origin["target"])
        actual=_return_read(session,origin,record["action"],ctx)
        if discard is not None:
            actual["confirmed_discard"] = discard
        _indexed(ctx,origin["target"])
        return session.public(dict(actual,action=record["action"],native_request_id=uid,
                                   save_requested=False,input_replayed=False,original_receipt_sha256=return_sha256))

    @api.operation("cas_room_bind",scope="preview")
    def cas_room_bind(pid: int, status_proof: str, status_sha256: str, actor_proof: str,
                      actor_sha256: str, native_proof: str, native_sha256: str, entry_dispatch_id: str,
                      slot_id: int, expected_save_sha256: str) -> dict:
        """Bind retained paused native origin reads to one authenticated accepted existing-household CAS entry."""
        return _bind(ctx,pid,status_proof,status_sha256,actor_proof,actor_sha256,native_proof,native_sha256,
                     entry_dispatch_id,slot_id,expected_save_sha256)

    @api.operation("cas_room_attach",scope="preview")
    def cas_room_attach(origin_id: str, origin_sha256: str, photo_revisions: list[str]) -> dict:
        """Bind exact retained game backbuffers to their accepted CAS origin without any input."""
        return _attach(ctx,origin_id,origin_sha256,photo_revisions)

    @api.operation("cas_room_inspect",scope="preview")
    def cas_room_inspect(origin_id: str, origin_sha256: str) -> dict:
        """Observe the bound native CAS room, visible thumbnail IDs and measured explicit exit controls."""
        return _inspect(ctx,origin_id,origin_sha256)

    @api.operation("cas_room_action",scope="live")
    def cas_room_action(expected_revision: str, action: Literal["open-tops","select-item","cancel","accept","open-swatches",
                        "close-swatches","select-swatch","set-hue","undo","redo"],
                        target_id: str="", confirm: bool=False, fraction: float=.5) -> dict:
        """Use one measured native CAS item or explicitly confirmed exit, then verify pixels or native return separately."""
        return _action(ctx,expected_revision,action,target_id,confirm,fraction)
