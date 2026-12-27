"""Finish one already acknowledged CAS Cancel on a marked existing household.

Only the game's Exit Create A Sim row is eligible. The neighboring reset row
is always forbidden. A permission to cancel an edit cannot exit an unbound new
game, reset a family, select another dialog, or grant a disk save.
"""
from __future__ import annotations
import hashlib
from pathlib import Path
import re
import time
from PIL import Image
from . import menus, screen
from .live import _Session, _pattern
from ..utils.sims4_backend import plain, checksum

# English 1.130.87.1020, 2560x1385. Native text and the inner opaque part of
# the actual upper button matched on two independent background captures.
_HEADING="leaving so soon?"
_RESET="reset current household"
_ROWS=(_HEADING,"all progress on your current household will be lost.","exit create a sim",_RESET)
_PINS=(
    ((1160,607,1390,638),"0b475387a5d68ba9b246c312a42c9712dc153e7d93aec6cfa00fc47d1c5d16db"),
    ((1104,648,1418,675),"f0e270f69c52925b61cc9de5c428e80132568f9e4250128ac5268cc0a87584f5"),
    ((1130,718,1430,742),"e9e08cad307c4ae698d0b91643e2842ebd3041cc6a28b76144e2387bfa14b721"),
)


def measured(ctx, image, origin):
    if (image.get("surface")!="blocked" or image.get("blocked")!=[_HEADING,_RESET]
            or image.get("overlay") is not False or image.get("pid")!=origin["target"]["pid"]
            or (image.get("width"),image.get("height"))!=(2560,1385)
            or not isinstance(image.get("lines"),list) or not 5<=len(image["lines"])<=256):
        raise ValueError("No verified existing-household CAS cancellation dialog")
    labels={}
    for row in image["lines"]:
        if not isinstance(row,dict) or not isinstance(row.get("text"),str):
            raise ValueError("Invalid CAS confirmation text")
        rect=row.get("rect")
        if (not isinstance(rect,list) or len(rect)!=4 or any(type(v)is not int for v in rect)
                or not 0<=rect[0]<rect[2]<=2560 or not 0<=rect[1]<rect[3]<=1385):
            raise ValueError("Unmeasured CAS confirmation text")
        label=" ".join(row["text"].split()).casefold()
        if any(term in label for term in screen.UNSAFE):
            raise ValueError("Another consequential dialog blocks CAS cancellation")
        if label not in _ROWS and rect[0]<1460 and rect[2]>1100 and rect[1]<790 and rect[3]>595:
            raise ValueError("Unknown text over the CAS confirmation")
        labels.setdefault(label,[]).append(rect)
    name=" ".join(origin["sim_name"].split()).casefold()
    if (not name or len(labels.get(name,[]))!=1 or labels[name][0][2]>512 or labels[name][0][3]>69
            or any(len(labels.get(key,[]))!=1 for key in _ROWS)):
        raise ValueError("The selected Sim or the exact CAS warning has changed")
    for label,y in zip(_ROWS,(623,661,728,767)):
        left,top,right,bottom=labels[label][0]
        if (not 1100<=left<right<=1460 or abs((top+bottom)/2-y)>4
                or not left<1278<right or not 7<=bottom-top<=24):
            raise ValueError("The measured Exit and Reset controls have moved")
    with Image.open(screen._frame(ctx,image)) as pixels:
        if pixels.size!=(2560,1385) or any(hashlib.sha256(pixels.crop(area).convert("RGB").tobytes()).hexdigest()!=digest
                                           for area,digest in _PINS):
            raise ValueError("The original CAS warning or Exit Create A Sim button pixels changed")
    x,y,r,b=labels[_ROWS[2]][0]
    return dict(kind="click",button="left",x=(x+r)//2,y=(y+b)//2)


def prior(ctx, origin, digest):
    from . import cas_room
    path=plain(cas_room._root(ctx)/("return-"+origin["origin_id"]+".json"))
    if checksum(path)!=_pattern(digest,r"[a-f0-9]{64}","original Cancel receipt SHA-256"):
        raise ValueError("The original cancel receipt changed")
    record=cas_room._read(path)
    accepted=record.get("native_input",{})
    native=accepted.get("native",{})
    uid=record.get("native_request_id")
    if (record.get("action")!="cancel" or record.get("origin_id")!=origin["origin_id"]
            or record.get("input_submitted") is not True or record.get("save_requested") is not False
            or record.get("native_live_return_verified") is not False or record.get("input_replay_attempted") is not False
            or record.get("outcome") not in ("unresolved","cas-cancel-confirmation-required")
            or accepted.get("generation")!=origin["generation"] or accepted.get("input_submitted") is not True
            or not re.fullmatch("[a-f0-9]{32}",str(uid)) or uid!=native.get("request_id")
            or accepted.get("native_request_id")!=uid or native.get("request_state")!="completed"
            or accepted.get("revision")!=record.get("revision") or accepted.get("action")!="click"
            or not menus._native_input(native,{"width":2560,"height":1385},origin["target"]["pid"])):
        raise ValueError("A completed original CAS Cancel is required")
    submitted=plain(screen._root(ctx)/("input-"+_pattern(record["revision"],r"[a-f0-9]{64}","cancel observation")+".json"))
    if cas_room._read(submitted)!=accepted:
        raise ValueError("Independent game input and the cancel receipt differ")
    measured(ctx,record["after"],origin)
    return record


def confirmed_discard(ctx, origin, original_sha):
    """Authenticate both submitted inputs before reading a delayed Cancel return."""
    from . import cas_room
    original = prior(ctx, origin, original_sha)
    receipt = plain(cas_room._root(ctx)/("discard-edits-"+origin["origin_id"]+".json"))
    record = cas_room._read(receipt)
    response = record.get("native_input", {})
    native = response.get("native", {})
    revision = _pattern(record.get("revision"), r"[a-f0-9]{64}", "confirmation revision")
    uid = _pattern(record.get("native_request_id"), r"[a-f0-9]{32}", "confirmation request")
    if (record.get("action") != "discard-cas-edits" or record.get("origin_id") != origin["origin_id"]
            or record.get("cancel_sha256") != original_sha
            or record.get("cancel_request_id") != original["native_request_id"]
            or record.get("input_submitted") is not True or record.get("input_replayed") is not False
            or record.get("reset_requested") is not False or record.get("save_requested") is not False
            or response.get("generation") != origin["generation"] or response.get("action") != "click"
            or response.get("revision") != revision or response.get("input_submitted") is not True
            or uid == original["native_request_id"] or response.get("native_request_id") != uid
            or native.get("request_id") != uid or native.get("request_state") != "completed"
            or not menus._native_input(native, {"width":2560,"height":1385}, origin["target"]["pid"])):
        raise ValueError("No independent Exit Create A Sim confirmation completed for this Cancel.")
    folder = screen._root(ctx)
    observed = cas_room._read(plain(folder/("observe-"+revision+".json")))
    if (cas_room._read(plain(folder/("input-"+revision+".json"))) != response
            or observed.get("generation") != origin["generation"] or observed.get("revision") != revision
            or revision == original["after"]["revision"] or observed["created"] < original["after"]["created"]
            or measured(ctx, observed, origin) != measured(ctx, original["after"], origin)):
        raise ValueError("The retained confirmation and its independent game evidence disagree.")
    return dict(native_request_id=uid, proof_sha256=checksum(receipt), input_replayed=False)


class CancelConfirmation:
    """Internal single-use dispatch bound to both immutable operation receipts."""
    def __init__(self, origin, digest, cancel_sha):
        self.origin=origin
        self.digest=digest
        self.cancel_sha=cancel_sha

    def check(self, ctx, session, before, current, gesture):
        from . import cas_room
        source=cas_room._origin(ctx,self.origin["origin_id"],self.digest,session)
        if source!=self.origin or before.get("generation")!=source["generation"]:
            raise ValueError("The exact bound cancel visit changed")
        cas_room._indexed(ctx,source["target"])
        original=prior(ctx,source,self.cancel_sha)
        if (before["revision"]==current["revision"] or before["revision"]==original["after"]["revision"]
                or before["created"]<original["after"]["created"] or current["created"]<before["created"]
                or any(measured(ctx,image,source)!=gesture for image in (original["after"],before,current))):
            raise ValueError("CAS confirmation target changed between observations")


def confirm(ctx, origin_id, origin_sha256, cancel_sha256, confirm_discard):
    from . import cas_room
    if confirm_discard is not True:
        raise ValueError("Explicit disposal of the pending test edits is required")
    session=_Session(ctx)
    origin=cas_room._origin(ctx,origin_id,origin_sha256,session)
    cas_room._indexed(ctx,origin["target"])
    cancelled=prior(ctx,origin,cancel_sha256)
    visit=CancelConfirmation(origin,origin_sha256,cancel_sha256)
    receipt=cas_room._root(ctx)/("discard-edits-"+origin_id+".json")
    if receipt.exists():
        raise ValueError("This visit already has an Exit Create A Sim intent. Verify its return.")
    current=screen._observe(ctx,session)
    target=measured(ctx,current,origin)
    if measured(ctx,cancelled["after"],origin)!=target:
        raise ValueError("The original measured Cancel dialog changed")
    proof=dict(ok=False,origin_id=origin_id,action="discard-cas-edits",cancel_sha256=cancel_sha256,
               cancel_request_id=cancelled["native_request_id"],input_submitted=None,
               input_replayed=False,reset_requested=False,save_requested=False,
               revision=current["revision"],outcome="dispatch-intent")
    menus._write(receipt,proof,exclusive=True)
    try:
        response=screen._act(ctx,current["revision"],target,"",cancel_confirmation=visit)
        proof.update(native_input=response,input_submitted=response.get("input_submitted"),
                     native_request_id=response.get("native_request_id"),outcome="unconfirmed-return")
        menus._write(receipt,proof)
        native=response.get("native",{})
        if (response.get("input_submitted") is not True or native.get("request_state")!="completed"
                or response.get("native_request_id")!=native.get("request_id")
                or response.get("native_request_id")==cancelled["native_request_id"]
                or not menus._native_input(native,{"width":2560,"height":1385},origin["target"]["pid"])):
            raise ValueError("No exact game acknowledgment of Exit Create A Sim. Do not repeat confirmation.")
        if cancelled.get("decision_window") is not None:
            proof["native_decision"]=cas_room._observe_decision(session,origin,"cancel",cancelled["decision_window"],
                cancel_request_id=cancelled["native_request_id"],discard_request_id=proof["native_request_id"])
        menus._write(receipt,proof)
        until=time.monotonic()+60
        for _ in range(25):
            try:
                result=cas_room._return_read(session,origin,"cancel",ctx)
            except (OSError,ValueError,RuntimeError,TimeoutError) as exc:
                proof["last_observation_error"]=str(exc)[:300]
                if time.monotonic()>=until:
                    break
                time.sleep(1)
            else:
                cas_room._indexed(ctx,origin["target"])
                proof.pop("last_observation_error",None)
                proof.update(result,outcome="native-cancel-preserved" if result["ok"] else "cancel-preservation-mismatch")
                break
    except (OSError,ValueError,RuntimeError,TimeoutError,KeyError,TypeError) as exc:
        proof.update(ok=False,outcome="unresolved",message=str(exc)[:400])
    menus._write(receipt,proof)
    return session.public(dict(proof,proof_sha256=checksum(receipt)))
