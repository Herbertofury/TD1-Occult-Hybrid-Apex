"""Detached project-only adapter checks; opt-in real pinned Rust process proof.

Set CAS_DRAFT_TEST_CONFIG to an approved isolated read+project configuration.
Every native output uses a fresh exclusive UUID prefix; existing files and
source save/export bytes are never replaced. No live/profile operation exists.
"""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from unittest.mock import Mock
from uuid import uuid4

import pytest
from cli_anything.sims4.core import form_draft
from cli_anything.sims4.service import Service
from cli_anything.sims4.sdk import Client
from cli_anything.sims4.utils.sims4_backend import Context

ROOT=Path(__file__).resolve().parents[4]
FLAGS=(1,2,4,8,16,32,64)

def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def archive(result):return dict(name=result['output']['name'],sha256=result['output']['sha256'],revision=result['revision'])

@pytest.fixture
def api(tmp_path):
    for n in ('workspace','scratch','tools','Source'):(tmp_path/n).mkdir()
    ctx=Context(tmp_path,tmp_path/'scratch',tmp_path/'workspace',frozenset({'read','project'}))
    ctx.bind();ctx.native=Mock(side_effect=AssertionError('Unit contract check must not run a backend'))
    app=Service(ctx);form_draft.register(app,ctx)
    return app

def branch_args(**changes):return dict(source_id='current',form_flag=1,branch_id='a'*32,output='fresh.casappearance',**changes)
def invoke(api,name,args,*,write=False,uid=None):
    return api.call('form_draft_'+name,args,execute_write=write,dispatch_id=uid or uuid4().hex)

def test_permissions_and_plan_only_unbound_do_not_write_or_contact_backend(api):
    assert len(api.actions)==10
    assert {n for n,o in api.actions.items() if o.scope=='read'}=={'form_draft_inspect','form_draft_restore','form_draft_review','form_draft_rebase_review'}
    assert api.actions['form_draft_rebase_apply'].scope=='project'
    before=list(api.ctx.workspace.iterdir())
    result=invoke(api,'branch',branch_args())
    assert result['state']=='plan' and not result['result']['backend_invoked']
    assert not (api.ctx.scratch/'bridge-v1.sqlite').exists()
    api.ctx.scopes=frozenset({'read'})
    assert not invoke(api,'branch',branch_args(),write=True)['ok']
    assert list(api.ctx.workspace.iterdir())==before
    api.ctx.native.assert_not_called()

@pytest.mark.parametrize('field,value',[('source_id',1),('form_flag','1'),('form_flag',3),('branch_id',False),('output',[]),('unknown',True)])
def test_strict_top_level_types_and_unknown_fields_are_refused(api,field,value):
    args=branch_args();args[field]=value
    assert invoke(api,'branch',args)['state']=='refused'
    api.ctx.native.assert_not_called()

@pytest.mark.parametrize('value',['../escape.casappearance','nested/escape.casappearance','C:/escape.casappearance','file:stream.casappearance','con.test.casappearance','wrong.json'])
def test_actual_dispatch_refuses_unsafe_destinations_before_native(api,tmp_path,value):
    for name in ('source.save','source.json'):(api.ctx.workspace/name).write_bytes(b'owned fixture')
    api.ctx.pins['form_draft_sources']={'current':dict(save='source.save',save_sha256='b'*64,export='source.json',export_sha256='c'*64,sim_id='1')}
    args=branch_args();args['output']=value
    assert not invoke(api,'branch',args,write=True)['ok']
    api.ctx.native.assert_not_called()
    assert {p.name for p in api.ctx.workspace.iterdir()}=={'source.save','source.json'}

def test_existing_output_is_never_replaced(api):
    for name in ('source.save','source.json','fresh.casappearance'):(api.ctx.workspace/name).write_bytes(b'existing')
    api.ctx.pins['form_draft_sources']={'current':dict(save='source.save',save_sha256='b'*64,export='source.json',export_sha256='c'*64,sim_id='1')}
    assert not invoke(api,'branch',branch_args(),write=True)['ok']
    assert (api.ctx.workspace/'fresh.casappearance').read_bytes()==b'existing'
    api.ctx.native.assert_not_called()

@pytest.mark.parametrize('bad',[
    {'target':{'outfit_index':False,'outfit_id':'1','outfit_sha256':'a'*64,'part_index':0,'expected':{'part_id':'1','body_type':6}}},
    {'target':{'outfit_index':0,'outfit_id':'1','outfit_sha256':'a'*64,'part_index':0,'expected':{'part_id':'1','body_type':'6'}}},
])
def test_nested_row_fields_remain_strict(api,bad):
    args=dict(source_id='current',archive={'name':'old.casappearance','sha256':'a'*64,'revision':'b'*64},edits={'kind':'rows','rows':[bad]})
    assert not invoke(api,'review',args)['ok'];api.ctx.native.assert_not_called()

def test_plan_validation_preserves_top_level_declared_patterns(api):
    # Regression: Service.get_type_hints currently drops Annotated metadata.
    schema=api.actions['form_draft_branch'].args.model_json_schema()['properties']
    assert schema['branch_id'].get('pattern')==r'^[0-9a-f]{32}$'
    args=branch_args();args['branch_id']='not-an-exact-id'
    assert invoke(api,'branch',args)['state']=='refused'

@pytest.mark.parametrize('value',[True,1.0])
def test_literal_form_flag_never_coerces_boolean_or_float_to_human(api,value):
    args=branch_args();args['form_flag']=value
    assert invoke(api,'branch',args)['state']=='refused'

@pytest.fixture(scope='module')
def native():
    source=os.environ.get('CAS_DRAFT_TEST_CONFIG')
    if not source:pytest.skip('Set CAS_DRAFT_TEST_CONFIG for approved native detached sandbox tests')
    config=Path(source).absolute();cfg=json.loads(config.read_bytes())
    assert set(cfg['scopes'])=={'read','project'}
    assert not any(cfg.get(k) for k in ('state','profile','original','game','tray','pairing'))
    workspace=Path(cfg['workspace']);assert ROOT/'.local/evidence' in workspace.parents
    client=Client(config,grants={'read','project'})
    assert set(client.describe()['scopes'])=={'read','project'}
    sources=cfg['pins']['form_draft_sources'];assert 'current' in sources
    bound=sources['current'];inputs={workspace/bound[k]:bound[k+'_sha256'] for k in ('save','export')}
    assert all(digest(p)==h for p,h in inputs.items())
    inspected=client.form_draft_inspect(source_id='current');assert inspected['ok'],inspected
    assert tuple(r['flag'] for r in inspected['result']['forms'])==FLAGS
    yield client,workspace,inputs
    assert all(digest(p)==h for p,h in inputs.items()),'Pinned save/export must remain exact after the entire suite'

def success(response):
    assert response['ok'] and response['state']=='completed',response
    result=response['result'];assert result['live_mutation'] is False and result['save_file_written'] is False
    return result

def field_spans(raw):
    text=raw.decode('utf-8');decoder=json.JSONDecoder();at=text.index('{')+1;result={}
    while True:
        while text[at].isspace() or text[at]==',':at+=1
        if text[at]=='}':return result
        key,at=decoder.raw_decode(text,at)
        while text[at].isspace():at+=1
        assert text[at]==':';at+=1
        while text[at].isspace():at+=1
        start=at;_,at=decoder.raw_decode(text,at);result[key]=text[start:at].encode('utf-8')

def preserve_bytes(before,after,edited):
    sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT/'Source'))
    from review_accepted_shirt import wardrobe
    from live_color_probe import chunks
    from apex_core.form_appearance import decode
    from apex_core.outfit_snapshot import varint
    a,b=field_spans(before),field_spans(after)
    assert set(a)==set(b)
    assert all(a[k]==b[k] for k in a if k!='__outfits__'),'Every non-outfit field must remain byte-identical'
    raw_before=decode(json.loads(before)['__outfits__'])[1];raw_after=decode(json.loads(after)['__outfits__'])[1]
    def order(raw):
        return [(n,k,next((v for field,wire,v,_ in chunks(value) if field==1 and wire==0),None) if n==1 and k==2 else chunk)
                for n,k,value,chunk in chunks(raw)]
    assert order(raw_before)==order(raw_after),'Native outfit order and complete unknown root chunks must not change'
    def raw_outfits(raw):
        return {str(next(v for field,wire,v,_ in chunks(value) if field==1 and wire==0)):value
                for n,k,value,_ in chunks(raw) if n==1 and k==2}
    original_outfits,current_outfits=raw_outfits(raw_before),raw_outfits(raw_after)
    for uid,original in original_outfits.items():
        current=current_outfits[uid]
        selected={index:wanted for (outfit,index),wanted in edited.items() if outfit==uid}
        if not selected:
            assert original==current,'Every untouched outfit must remain exactly serialized, not just numerically equal'
            continue
        assert b''.join(chunk for n,k,v,chunk in chunks(original) if n!=12)==b''.join(chunk for n,k,v,chunk in chunks(current) if n!=12), 'Only the selected color-array bytes may change within this outfit'
        def tokens(outfit):
            container=[v for n,k,v,_ in chunks(outfit) if n==12 and k==2]
            assert len(container)==1
            result=[]
            for n,k,v,chunk in chunks(container[0]):
                if n!=1:continue
                if k==2:
                    at=0
                    while at<len(v):
                        start=at;_,at=varint(v,at);result.append(v[start:at])
                else:
                    assert k==0
                    _,start=varint(chunk,0);result.append(chunk[start:])
            return result
        old_tokens,new_tokens=tokens(original),tokens(current)
        assert len(old_tokens)==len(new_tokens)
        assert all(a==b for i,(a,b) in enumerate(zip(old_tokens,new_tokens)) if i not in selected), 'Every untouched packed-color integer retains its exact serialized bytes'
    left=wardrobe(raw_before);right=wardrobe(raw_after)
    assert left['unknown_root_sha256']==right['unknown_root_sha256']
    assert len(left['outfits'])==len(right['outfits'])
    changes=0
    for first,last in zip(left['outfits'],right['outfits']):
        for key in ('index','category','ordinal','outfit_id','non_array_sha256','array_unknown_sha256'):assert first[key]==last[key]
        assert len(first['rows'])==len(last['rows'])
        for index,(old,new) in enumerate(zip(first['rows'],last['rows'])):
            wanted=edited.get((first['outfit_id'],index))
            if wanted is None:assert old==new
            else:
                assert {k:v for k,v in old.items() if k!='packed_color'}=={k:v for k,v in new.items() if k!='packed_color'}
                assert new['packed_color']==wanted;changes+=1
    assert changes==len(edited)

@pytest.mark.parametrize('flag',FLAGS)
@pytest.mark.parametrize('mode',('one','batch','whole'))
def test_real_sdk_all_forms_one_batch_whole_history_and_exact_export(native,flag,mode):
    client,workspace,inputs=native
    prefix='pytest_'+uuid4().hex[:16]+f'_f{flag}_{mode}'
    def output(label,ext='.casappearance'):
        name=prefix+'_'+label+ext;assert not (workspace/name).exists();return name
    def write(op,args,uid=None):return client.call('form_draft_'+op,args,execute_write=True,dispatch_id=uid or uuid4().hex)
    branched=success(write('branch',dict(source_id='current',form_flag=flag,branch_id=uuid4().hex,output=output('base'))))
    initial=archive(branched);base_bytes=(workspace/initial['name']).read_bytes()
    restored=success(client.form_draft_restore(source_id='current',archive=initial))
    baseline_export=success(write('export',dict(source_id='current',archive=initial,format='typed_payload',output=output('before','.json'))))
    before=(workspace/baseline_export['output']['name']).read_bytes()
    outfits=restored['outfits']
    available=[r for o in outfits for r in o['rows'] if r['expected']['color_shift'] is not None]
    assert len(available)>=2
    if mode=='whole':
        outfit=next(o for o in outfits if len(o['rows'])>=2 and all(r['expected']['color_shift'] is not None for r in o['rows']))
        selected=outfit['rows'];edits=dict(kind='whole_outfit',outfit={k:outfit[k] for k in ('outfit_index','outfit_id','outfit_sha256')},rows=[])
    else:selected=available[:1 if mode=='one' else 2];edits=dict(kind='rows',rows=[])
    expected={}
    for row in selected:
        color=int(row['expected']['color_shift'],0) if row['expected']['color_shift'].lower().startswith('0x') else int(row['expected']['color_shift'])
        bits=((color>>32)&65535)^1
        change=dict(part_id=None,color=dict(kind='channel',channel='hue',bits=bits))
        edits['rows'].append(dict(part_index=row['part_index'],**change) if mode=='whole' else dict(target=row,**change))
        # Rust's selector uses original serialized indices; the inspection
        # helper groups categories. Bind by the independently retained UID.
        outfit_uid=str(int(row['outfit_id'],16) if row['outfit_id'].lower().startswith('0x') else int(row['outfit_id']))
        expected[(outfit_uid,row['part_index'])]=(color&~(65535<<32))|(bits<<32)
    args=dict(source_id='current',archive=initial,edits=edits)
    reviewed=success(client.form_draft_review(**args));assert reviewed['affected']
    bad=client.form_draft_restore(source_id='current',archive=dict(initial,sha256='0'*64));assert not bad['ok']
    bad=write('apply',dict(args,review_sha256='0'*64,output=output('stale')));assert not bad['ok']
    assert not (workspace/(prefix+'_stale.casappearance')).exists()
    uid=uuid4().hex;apply_args=dict(args,review_sha256=reviewed['review_sha256'],output=output('edited'))
    applied_response=write('apply',apply_args,uid);applied=success(applied_response);head=archive(applied)
    assert applied['affected']==reviewed['affected']
    replay=write('apply',apply_args,uid);assert replay['replayed'] and replay['result']==applied_response['result']
    assert not write('apply',dict(apply_args,output=prefix+'_conflict.casappearance'),uid)['ok']
    typed=success(write('export',dict(source_id='current',archive=head,format='typed_payload',output=output('after','.json'))))
    after=(workspace/typed['output']['name']).read_bytes();assert digest(workspace/typed['output']['name'])==typed['output']['sha256']
    preserve_bytes(before,after,expected)
    undone=archive(success(write('undo',dict(source_id='current',archive=head,output=output('undo')))))
    redone=archive(success(write('redo',dict(source_id='current',archive=undone,output=output('redo')))))
    for label,location,wanted in [('undo',undone,before),('redo',redone,after)]:
        exported=success(write('export',dict(source_id='current',archive=location,format='typed_payload',output=output(label,'-typed.json'))))
        assert (workspace/exported['output']['name']).read_bytes()==wanted
    copied=success(write('export',dict(source_id='current',archive=redone,format='archive',output=output('archive'))))
    assert (workspace/copied['output']['name']).read_bytes()==(workspace/redone['name']).read_bytes()
    assert (workspace/initial['name']).read_bytes()==base_bytes
    assert all(digest(p)==h for p,h in inputs.items())
