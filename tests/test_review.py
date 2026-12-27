import copy
import json
from pathlib import Path

from boardphase.cli import main
from boardphase.diagnose import diagnose
from boardphase.drc import parse_result, parse_sch_result, load_any_result
from boardphase.eprj3 import open_project
from boardphase.review import make_review, render_review_html

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / 'tests/fixtures/eprj3-example'


def payload_for(*reports):
    _, evidence = diagnose(open_project(PROJECT), drcs=reports, max_rounds=1)
    return evidence.as_dict()


def test_actual_historical_pcb_drc_coordinates(tmp_path, capsys):
    reports = sorted((ROOT / 'corpus/official-format-example').glob('drc-*.json'))
    path = tmp_path / 'report.bs.json'
    args = ['diagnose', '--project', str(PROJECT), '--out', str(path), '--rounds', '1']
    for r in reports:
        args += ['--drc', str(r)]
    assert main(args) == 0
    capsys.readouterr()
    assert main(['review', str(path), '--json']) == 0
    review = json.loads(capsys.readouterr().out)
    engine = [r for r in review['items'] if r['level'] == 'reported_drc']
    expected = sum(load_any_result(r).total_count for r in reports)
    assert len(engine) == expected == 15
    c1 = [r for r in engine if r['target'] == 'C1' and 'NO_CONNECTION' in r['title']]
    assert len(c1) == 2
    assert len({r['location']['objects'][0]['id'] for r in c1}) == 2
    assert all(r['location']['position']['unit'] == 'mil' for r in c1)
    assert all(r['source_sha256'] and r['action'] for r in engine)


def test_pcb_exact_objects_layers_coordinates_and_optimization():
    pcb = parse_result(dict(state='failed', totalCount=1, failedItems=0,
        violations=[dict(ruleName='Silk Overlap',errorType='WARNING',obj1='abcdefgh12345678e1',
            obj2='1234567812345678e2',obj2Type='Track',obj1Type='Text',position={'x':12.34567,'y':-1.23},layerIds=[1,'top'])]),
        {'abcdefgh12345678':'C1','1234567812345678':'R1'})
    row = next(r for r in make_review(payload_for(pcb))['items'] if r['level']=='reported_drc')
    assert row['target']=='C1' and row['category']=='可制造性/可读性'
    assert row['location']['objects'][1] == {'id':'1234567812345678e2','target':'R1','type':'Track'}
    assert row['location']['position']=={'x':12.34567,'y':-1.23,'unit':'mil'}
    assert row['location']['layers']==[1,'top']


def test_schematic_location_preserves_page_pin_and_all_objects():
    report = parse_sch_result(dict(sheets=[{'uuid':'page-A','name':'Power','violations':1}],
        sheetCount=1,allPassed=False,violations=[dict(rule='CHECKFLOATPIN',type='warn',net='SIG',
        primitives=[{'primitiveId':'026609ef8516fca0-gge7','name':'CN1.1','sheet':'page-A'},
                    {'primitiveId':'U2.3','name':'U2.3','sheet':'page-A'}])]),
        {'026609ef8516fca0':'CN1'})
    row = next(r for r in make_review(payload_for(report))['items'] if r['level']=='reported_drc')
    assert row['location']['primitives'][0] == {'id':'026609ef8516fca0-gge7','name':'CN1.1',
        'sheet':'page-A','sheet_name':'Power','target':'CN1'}
    assert row['location']['primitives'][1]['name']=='U2.3'
    assert row['location']['net']=='SIG'


def test_negative_controls_no_false_confirmed_defects():
    for raw in [None, parse_result(dict(state='passed',totalCount=0,failedItems=0,violations=[]))]:
        review = make_review(payload_for(*([raw] if raw else [])))
        assert review['counts']['reported_drc']==review['counts']['structural_conflict']==0
        assert review['counts']['review_candidate'] >= 2  # missing visible U1/U2 records aren't proven faults
        assert review['coverage']['electrical_intent']=='not_validated'
    raw = parse_result(dict(state='incomplete',totalCount=1,failedItems=1,violations=[{'ruleName':'Clearance','obj1':'R1'}]))
    review = make_review(payload_for(raw))
    assert review['coverage']['drc']=='incomplete'
    assert review['counts']['reported_drc']==0 and review['counts']['incomplete_drc']==1


def test_structural_conflict_vs_single_device_network_and_model_hallucination():
    payload = {'project':'synthetic','material':'''## L1 结构层 · 器件
- R1
- R2
- U1
## L1 结构层 · 连接
- R1.1 -> A
- R1.1 -> B
- R2.1 -> B
- R2.1 -> B
## L2 约束层 · 引擎判词
- （无判词）
''','diagnosis':{'worker':'llm','open_gaps':['NONEXISTENT','U1','B']}}
    result = make_review(payload)
    assert result['counts']['reported_drc']==0
    conflict = [row for row in result['items'] if row['level']=='structural_conflict']
    assert len(conflict)==1 and conflict[0]['target']=='R1.1'
    assert '不能直接判定实际短路' in conflict[0]['action']
    single = [r for r in result['items'] if '仅一独立器件' in r['title']]
    assert [r['target'] for r in single]==['A']
    assert not any(r['target']=='NONEXISTENT' for r in result['items'])
    assert [r['target'] for r in result['items'] if r['level']=='model_candidate']==['B']


def test_unmatched_location_and_legacy_rows_are_not_promoted():
    report = parse_result(dict(state='failed',totalCount=1,failedItems=0,
        violations=[dict(ruleName='Clearance',obj1='C1',position={'x':1,'y':2})]))
    payload=payload_for(report)
    legacy=copy.deepcopy(payload)
    legacy['diagnosis']['drc']['reports'][0].pop('locations')
    assert make_review(legacy)['counts']['incomplete_drc']==1
    report_location=payload['diagnosis']['drc']['reports'][0]['locations'][0]
    report_location['record']['target']='invented'
    r=make_review(payload)
    assert r['counts']['reported_drc']==0 and r['coverage']['drc']=='incomplete'


def test_html_escapes_review_and_cli_refuses_tampered_material(tmp_path,capsys):
    report=parse_result(dict(state='failed',totalCount=1,failedItems=0,
        violations=[dict(ruleName='Clearance',obj1='R1',explanation='<script>evil</script>')]))
    payload=payload_for(report)
    page=render_review_html(make_review(payload))
    assert '<script>' not in page and '&lt;script&gt;evil&lt;/script&gt;' in page
    path=tmp_path/'tampered.json'
    payload['material']+='altered'
    path.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
    assert main(['review',str(path)]) != 0
    assert '拒绝生成定位报告' in capsys.readouterr().err


def test_pcb_only_complete_does_not_claim_schematic_coverage():
    pcb = parse_result(dict(state='passed',totalCount=0,failedItems=0,violations=[]))
    r=make_review(payload_for(pcb))
    assert r['coverage']['pcb_drc']=='declared_complete'
    assert r['coverage']['schematic_drc']=='missing'
    assert any(row['target']=='schematic DRC' and row['level']=='missing_data' for row in r['items'])


def test_invalid_pcb_coordinate_not_a_precise_location():
    pcb = parse_result(dict(state='failed',totalCount=1,failedItems=0,
        violations=[dict(ruleName='Clearance',obj1='R1',position={'x':True,'y':float('nan')})]))
    row=next(row for row in make_review(payload_for(pcb))['items'] if row['level']=='reported_drc')
    assert 'position' not in row['location']
    payload=payload_for(parse_result(dict(state='failed',totalCount=1,failedItems=0,
        violations=[dict(ruleName='Clearance',obj1='R1',position={'x':5,'y':8})])))
    payload['diagnosis']['drc']['reports'][0]['locations'][0]['position']['x']=99
    row=next(row for row in make_review(payload)['items'] if row['level']=='reported_drc')
    assert 'position' not in row['location']


def test_localizes_every_injected_conflicting_pin_without_order_false_positives():
    # This fixture has real-format connection records; the added second nets are
    # synthetic data inconsistencies, not manufactured electrical defects.
    from boardphase.workers import parse
    _, evidence=diagnose(open_project(PROJECT),max_rounds=1)
    original=evidence.as_dict()
    edges=sorted(set(parse(original['material']).edges))
    assert len(edges)==24 and len({(part,pad) for part,pad,net in edges})==24
    nets=sorted({net for _,_,net in edges})
    assert len(nets)==2
    line_break='\n## L1 结构层 · 网络清单'
    before, after=original['material'].split(line_break,1)
    for part,pad,net in edges:
        alternate=next(n for n in nets if n!=net)
        for changed, expected in [(f'{part}.{pad} -> {alternate}',[f'{part}.{pad}']),
                                  (f'{part}.{pad} -> {net}',[])]:
            # Preserve the exact material source except for one known addition.
            variant={**original,'material':before.rstrip()+f'\n- {changed}\n'+line_break+after}
            candidates=[row['target'] for row in make_review(variant)['items']
                        if row['level']=='structural_conflict']
            assert candidates==expected
    # A reordered source has no changed pin mapping.
    component_text='\n'.join(f'- {part}.{pad} -> {net}' for part,pad,net in reversed(edges))
    head, _=before.split('## L1 结构层 · 连接',1)
    reordered={**original,'material':head+'## L1 结构层 · 连接\n'+component_text+'\n'+line_break+after}
    assert make_review(reordered)['counts']['structural_conflict']==0


def test_all_corpus_snapshots_without_drc_source_do_not_claim_engine_verified():
    paths=list((ROOT/'corpus').glob('*/material.md'))
    assert len(paths)==30
    for path in paths:
        result=make_review({'project':path.parent.name,'material':path.read_text(encoding='utf-8'),
                            'diagnosis':{}})
        assert result['coverage']['drc']=='missing'
        assert result['counts']['reported_drc']==0


def test_global_netlist_error_does_not_invent_physical_location():
    report = parse_result(dict(state="failed", totalCount=1, failedItems=0,
        violations=[dict(ruleName="IMPORT_CHANGES__NETLIST_ERROR", errorType="ERROR",
                         position={"x": 0, "y": 0}, explanation="PCB and schematic netlist does not match")]))
    row = next(r for r in make_review(payload_for(report))["items"] if r["level"] == "reported_drc")
    assert "position" not in row["location"]
    assert "全板" in row["location_note"]
    assert "Import Changes" in row["action"]
