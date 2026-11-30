import hashlib,json
from pathlib import Path
import pytest
from apps.api import main
from apps.api.modules import prompt_profiles as profiles
from apps.api.modules import core
from test_api import client,insight


def install_focus():
    with main.store.transaction() as tx:
        tx.put('problems',dict(id='P003',title='Synthetic Collatz',statement='True',status='open',created_at=1))
        graph=dict(id='basin',title='Synthetic basin route',approach='Prove the precise bridge.',goal_node_id='goal',nodes=[dict(id='gap',kind='lemma',statement='True',status='missing',insight_ids=[]),dict(id='goal',kind='goal',statement='True',status='target',insight_ids=[])],steps=[dict(id='finish',requires=['gap'],concludes='goal',explanation='The bridge yields the goal.')],missing=[dict(node_id='gap',description='Prove the bridge.',next_step='Use the shared results.')])
        tx.put('research_guides',dict(id='P003',problem_id='P003',header=dict(format='humanity-proof-graphs-v1',problem_id='P003',graphs=[dict(graph,id='different_route'),graph]),body_markdown='Synthetic shared guide',content_hash='a'*64,updated_at=1))
    return graph


def test_backups_preserve_every_original_prompt_byte_for_byte():
    root=profiles.ROOT;manifest=json.loads((root/'profiles/route03/manifest.json').read_text())
    assert set(manifest['files'])==profiles.NAMES
    for name in profiles.NAMES:
        base=(root/(name+'.md')).read_bytes();variant=(root/'profiles/route03'/(name+'.md')).read_bytes()
        assert hashlib.sha256(base).hexdigest()==manifest['base_sha256'][name]
        assert variant.endswith(base)
        assert b'graph.id=basin' in variant and len(variant)>len(base)
    assert manifest['problem_id']=='P003' and manifest['graph_id']=='basin'


def test_standard_fallback_explicit_profile_and_path_validation(monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','route03')
    assert profiles.selected('P003')=='route03' and profiles.selected('P001')=='standard'
    assert profiles.text('lean_work','P001')==(profiles.ROOT/'lean_work.md').read_text()
    assert profiles.text('lean_work',requested='standard')==(profiles.ROOT/'lean_work.md').read_text()
    with pytest.raises(ValueError):profiles.text('../lean_work')
    with pytest.raises(ValueError):profiles.text('lean_work',requested='../../')
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','standard')
    assert profiles.selected('P003')=='standard'


def test_docs_and_public_prompts_switch_without_modifying_standard(client,monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','route03');monkeypatch.setattr(main,'PREFIX','/math-collab')
    text=client.get('/api/v1/agent-docs').text
    assert text.startswith('# Active research campaign') and 'graph.id=basin' in text
    assert 'GET /math-collab/api/v1/problems/P003/research-guidance' in text
    standard=client.get('/api/v1/agent-docs?profile=standard').text
    assert standard==main.prefix_agent_paths((main.BASE/'agent-docs/index.md').read_text())
    for name in profiles.NAMES-{'insight_early_submission','research_synthesis_early_submission'}:
        focused=client.get('/api/v1/prompts/'+name).text
        original=client.get('/api/v1/prompts/'+name+'?profile=standard').text
        assert focused.startswith('# Route 03') and focused.endswith(original)
    assert client.get('/api/v1/prompts/lean_work?profile=arbitrary').status_code==422


def test_exploration_and_both_target_modes_receive_live_focus(client,monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','route03');graph=install_focus()
    response=client.post('/api/v1/tasks/claim',json=dict(contributor_id='1',contributor_name='Alice',problem_id='P003',type='insight_explore'))
    assert response.status_code==200,response.text
    package=response.json()['research_package']
    assert package['prompt']['profile']=='route03' and package['research_focus']['graph']==graph
    assert response.json()['task']['research_direction']=='prove'
    assert package['research_policy']['prove_probability']==1 and package['research_policy']['disprove_probability']==0
    assert package['research_policy']['allowed_completion_claims']==[-1,0,1]
    assert package['research_focus']['graph_id']=='basin'  # It is second, not third, in this synthetic guide.
    assert 'offset=0' in package['research_focus']['active_insight_index_url']
    i=client.post('/api/v1/insights',json=dict(insight(),problem_id='P003',title='Synthetic focused result')).json()
    with main.store.transaction() as tx:
        target=tx.get('insight_targets',i['id'])
        for mode in ['register','alignment']:
            t=dict(type='lean_target',problem_id='P003',target_ids=[i['id']],target_hashes={i['id']:target['target_hash']},mode=mode,goal='Maintain the exact assigned proposition.')
            p=main.target_registration_package(tx,t)
            assert p['prompt']['profile']=='route03' and p['research_focus']['graph']==graph
            assert p['target_ids']==[i['id']]
        tx.get('research_guides','P003')
    for kind in ['review','lean_work','research_synthesis']:
        p=main.prompt_for(dict(type=kind,problem_id='P003'))
        assert p['profile']=='route03' and p['text'].startswith('# Route 03')


def test_early_research_uses_focused_prompt_and_missing_graph_is_explicit(client,monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','route03');install_focus()
    monkeypatch.setattr(core,'INSIGHT_MIN_SECONDS',180)
    monkeypatch.setenv('PUBLIC_PREFIX','/math-collab')
    task=client.post('/api/v1/tasks/claim',json=dict(contributor_id='1',contributor_name='Alice',problem_id='P003',type='insight_explore')).json()
    r=client.post('/api/v1/insights',json=dict(insight(),problem_id='P003',task_id=task['task']['id'],claim_token=task['claim_token']))
    assert r.status_code==429 and r.json()['detail']['minimum_research_seconds']==180
    assert r.json()['detail']['research_prompt'].startswith('# Route 03')
    assert 'GET /math-collab/api/v1/insights/ranking' in r.json()['detail']['research_prompt']
    assert '/math-collab/math-collab/' not in r.json()['detail']['research_prompt']
    with main.store.transaction() as tx:
        guide=tx.get('research_guides','P003');guide['header']['graphs']=[];tx.put('research_guides',guide)
    with main.store.transaction() as tx:
        focus=profiles.context(tx,'P003')
        assert focus['status']=='awaiting_target_graph' and focus['graph'] is None
