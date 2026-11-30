import concurrent.futures,hashlib,json
from apps.api import main
from apps.api.modules import prompt_profiles as profiles
from apps.api.modules.recommendations import recommend
from apps.api.modules.scoring import Scores
from test_api import client
from test_prompt_profiles import install_focus


def seed(count=0):
    graph=install_focus()
    with main.store.transaction() as tx:
        for ident,refs in [('I01',['Idep']),('I02',[]),('Idep',[]),('Itext',[]),('Ifollow',['I01']),('Iother',['Idep'])]+[('Iextra'+str(n),[]) for n in range(count)]:
            tx.put('insights',dict(id=ident,problem_id='P003',contributor_id='1',contributor_name='Alice',title=ident,claim='A precise proposition.',proof='A mathematical argument.',proof_status='claimed_complete',references=refs,created_at=1))
        guide=tx.get('research_guides','P003')
        one=dict(graph,id='windows',title='Synthetic 01',nodes=[dict(graph['nodes'][0],insight_ids=['I01']),graph['nodes'][1]],missing=[dict(node_id='gap',description='Use Itext for the bridge.',next_step='Prove the missing lemma.')])
        two=dict(graph,id='descent',title='Synthetic 02',nodes=[dict(graph['nodes'][0],insight_ids=['I02']),graph['nodes'][1]])
        guide['header']['graphs']=[two,one,graph];tx.put('research_guides',guide)


def test_new_copies_keep_base_and_previous_profile_available(monkeypatch):
    root=profiles.ROOT;manifest=json.loads((root/'profiles/routes01_02/manifest.json').read_text())
    assert manifest['graph_ids']==['windows','descent']
    for name in profiles.NAMES:
        base=(root/(name+'.md')).read_bytes();copy=(root/'profiles/routes01_02'/(name+'.md')).read_bytes()
        assert copy.endswith(base) and hashlib.sha256(base).hexdigest()==manifest['base_sha256'][name]
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','routes01_02')
    assert profiles.text('insight_explore').startswith('# Focused research campaign: routes 01 and 02')
    assert '{{FOCUS_ASSIGNMENT}}' not in profiles.text('insight_explore')
    assert profiles.text('insight_explore',requested='route03').startswith('# Route 03')
    assert profiles.text('insight_explore','P001')==(root/'insight_explore.md').read_text()


def test_claims_balance_and_renewal_keeps_exact_route(client,monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','routes01_02');seed()
    def claim(_):return client.post('/api/v1/tasks/claim',json=dict(contributor_id='2',contributor_name='Aster',problem_id='P003',type='insight_explore'))
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:responses=list(pool.map(claim,range(10)))
    assert all(r.status_code==200 for r in responses)
    ids=[r.json()['task']['research_focus_graph_id'] for r in responses]
    assert ids.count('windows')==ids.count('descent')==5
    for response in responses:
        d=response.json();ident=d['task']['research_focus_graph_id'];p=d['research_package']
        assert p['research_focus']['graph_id']==p['research_focus']['graph']['id']==ident
        assert p['insight_catalog']['policy']['focus_graph_ids']==[ident]
        assert p['prompt']['profile']=='routes01_02' and d['task']['research_direction']=='prove'
        assert 'Campaign assignment: route '+('01' if ident=='windows' else '02') in p['prompt']['text']
    first=responses[0].json();task=first['task']
    renewed=client.post('/api/v1/tasks/'+task['id']+'/renew',json={'claim_token':first['claim_token']}).json()
    assert renewed['research_focus_graph_id']==task['research_focus_graph_id']
    assert client.post('/api/v1/tasks/claim',json=dict(contributor_id='3',contributor_name='Bob',task_id=task['id'])).status_code==409
    with main.store.transaction() as tx:assert tx.get('campaign_dispatch','routes01_02_P003')['claims']==10


def test_relation_uses_route_ids_prerequisites_gap_refs_and_one_hop_followups(client,monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','routes01_02');seed()
    with main.store.transaction() as tx:
        related=profiles.related_insights(tx,'P003',Scores(tx),'windows')
        assert related=={'I01':'route-node','Itext':'route-node','Idep':'prerequisite','Ifollow':'follow-up'}
        assert 'I02' not in related and 'Iother' not in related
        result=recommend(tx,'P003',sample_size=100,focus_graph_id='windows')
        assert len(result['items'])==6
        assert all(x['related_to_focus'] for x in result['items'][:4])
        assert not any(x['related_to_focus'] for x in result['items'][4:])


def test_related_quota_global_spillover_and_uniqueness(client,monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','routes01_02');seed(100)
    with main.store.transaction() as tx:
        for n in range(100):tx.put('insights',dict(tx.get('insights','I01'),id='Ifollow'+str(n),references=['I01']))
    with main.store.transaction() as tx:
        result=recommend(tx,'P003',sample_size=100,focus_graph_id='windows')
        assert result['algorithm']=='route-focused-sample-v1'
        assert len(result['items'])==len({x['id'] for x in result['items']})==100
        assert sum(x['related_to_focus'] for x in result['items'])==70
        assert all(0.5<=x['weight']<=2 for x in result['items'])
    with main.store.transaction() as tx:
        # If the preferred group is small, include all of it and fill globally.
        result=recommend(tx,'P003',sample_size=100,focus_graph_id='descent')
        assert sum(x['related_to_focus'] for x in result['items'])==1
        assert len(result['items'])==100
    with main.store.transaction() as tx:
        # With few global results, unused slots flow back to related results.
        guide=tx.get('research_guides','P003');guide['header']['graphs'][1]['nodes'][0]['insight_ids']=['Iextra'+str(n) for n in range(99)]+['I01'];tx.put('research_guides',guide)
    with main.store.transaction() as tx:
        result=recommend(tx,'P003',sample_size=200,focus_graph_id='windows')
        assert len(result['items'])==200 and len({x['id'] for x in result['items']})==200


def test_withdrawn_sources_are_not_recommended_and_cycles_terminate(client,monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','routes01_02');seed()
    with main.store.transaction() as tx:
        x=tx.get('insights','Idep');x['references']=['I01'];tx.put('insights',x)
        tx.put('submission_states',dict(id='state',object_id='Itext',withdrawn=True))
    with main.store.transaction() as tx:
        result=recommend(tx,'P003',sample_size=100,focus_graph_id='windows')
        assert 'Itext' not in {x['id'] for x in result['items']}
        assert profiles.related_insights(tx,'P003',Scores(tx),'windows')['Idep']=='prerequisite'


def test_docs_and_explicit_old_profiles_are_available(client,monkeypatch):
    monkeypatch.setattr(profiles,'ACTIVE_PROFILE','routes01_02')
    assert 'routes 01 and 02' in client.get('/api/v1/agent-docs').text
    assert 'Collatz route 03' in client.get('/api/v1/agent-docs?profile=route03').text
    assert client.get('/api/v1/prompts/insight_explore').text.startswith('# Focused research campaign: routes 01 and 02')
    assert client.get('/api/v1/prompts/insight_explore?profile=route03').text.startswith('# Route 03')
