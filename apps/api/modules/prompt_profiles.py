"""Selectable prompt copies; published mathematical task contracts stay intact."""
import copy,json,os,re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]/'prompts'
NAMES={'insight_explore','insight_review','lean_target','lean_target_alignment','lean_work','research_synthesis','insight_early_submission','research_synthesis_early_submission'}
ACTIVE_PROFILE=json.loads((ROOT/'active-profile.json').read_text())['active_profile']
PROBLEM_ID='P003'
CAMPAIGNS={'route03':[('basin','03')],'routes01_02':[('windows','01'),('descent','02')]}
if ACTIVE_PROFILE not in {'standard',*CAMPAIGNS}:raise RuntimeError('Unsupported active prompt profile')


def selected(problem_id=None,requested=None):
    profile=ACTIVE_PROFILE if requested is None else requested
    if profile not in {'standard',*CAMPAIGNS}:raise ValueError('Unsupported prompt profile')
    return 'standard' if problem_id is not None and problem_id!=PROBLEM_ID else profile


def route_ids(problem_id=None,requested=None):
    return [ident for ident,label in CAMPAIGNS.get(selected(problem_id,requested),[])]


def assigned_ids(problem_id,task=None):
    ids=route_ids(problem_id)
    assigned=(task or {}).get('research_focus_graph_id')
    return [assigned] if assigned in ids else ids


def assign(tx,task):
    if task['type']!='insight_explore' or selected(task['problem_id'])!='routes01_02':return
    ids=route_ids(task['problem_id']);key='routes01_02_'+task['problem_id']
    state=tx.get('campaign_dispatch',key) or dict(id=key,claims=0)
    task['research_focus_graph_id']=ids[state['claims']%len(ids)]
    state['claims']+=1;tx.put('campaign_dispatch',state)


def text(name,problem_id=None,requested=None,task=None):
    if name not in NAMES:raise ValueError('Unsupported prompt name')
    profile=selected(problem_id,requested)
    directory=ROOT/'profiles'/profile if profile!='standard' else ROOT
    content=(directory/(name+'.md')).read_text()
    if profile=='routes01_02':
        ids=[ident for ident,label in CAMPAIGNS[profile]]
        if (task or {}).get('research_focus_graph_id') in ids:ids=[task['research_focus_graph_id']]
        assignment=' and '.join('route '+label+' (graph.id='+ident+')' for ident,label in CAMPAIGNS[profile] if ident in ids)
        content=content.replace('{{FOCUS_ASSIGNMENT}}',assignment)
    return content


def notice(requested=None):
    profile=selected(requested=requested)
    return (ROOT/'profiles'/profile/'campaign.md').read_text()+'\n\n' if profile!='standard' else ''


def context(tx,problem_id,prefix='',task=None):
    profile=selected(problem_id)
    if profile=='standard':return None
    from apps.api.modules.synthesis import get_guide
    guide=get_guide(tx,problem_id);ids=assigned_ids(problem_id,task)
    graphs=[g for g in guide['header']['graphs'] if g['id'] in ids]
    labels=[label for ident,label in CAMPAIGNS[profile] if ident in ids]
    return dict(profile=profile,problem_id=PROBLEM_ID,graph_id=ids[0] if len(ids)==1 else None,graph_ids=ids,display_label='+'.join(labels),
                status='available' if len(graphs)==len(ids) else 'awaiting_target_graph',graph=copy.deepcopy(graphs[0]) if len(ids)==len(graphs)==1 else None,graphs=copy.deepcopy(graphs),
                guide_hash=guide['content_hash'],guide_url=prefix+'/api/v1/problems/'+PROBLEM_ID+'/research-guidance',
                active_insight_index_url=prefix+'/api/v1/insights/ranking?problem_id='+PROBLEM_ID+'&limit=100&offset=0',
                compact_library_url=prefix+'/api/v1/problems/'+PROBLEM_ID+'/insight-graph',
                instruction='Survey the entire active library and direct research toward the assigned proof gaps. Preserve exact assigned Review/Lean targets and submission schemas.')


def related_insights(tx,problem_id,scores,focus_graph_id=None):
    if selected(problem_id)!='routes01_02':return {}
    from apps.api.modules.synthesis import get_guide
    ids=route_ids(problem_id)
    if focus_graph_id in ids:ids=[focus_graph_id]
    all_insights=scores.objects['insights'];active={i for i,x in all_insights.items() if x['problem_id']==problem_id and i not in scores.withdrawn|scores.superseded}
    seeds=set()
    def collect(value):
        if isinstance(value,str):seeds.update(i for i in re.findall(r'\bI[A-Za-z0-9_-]{1,99}\b',value) if i in all_insights)
        elif isinstance(value,dict):
            for item in value.values():collect(item)
        elif isinstance(value,list):
            for item in value:collect(item)
    for graph in get_guide(tx,problem_id)['header']['graphs']:
        if graph['id'] in ids:collect(graph)
    closure=set(seeds);pending=list(seeds)
    while pending:
        for ref in all_insights[pending.pop()].get('references',[]):
            if ref in all_insights and ref not in closure:closure.add(ref);pending.append(ref)
    result={i:'route-node' if i in seeds else 'prerequisite' for i in closure&active}
    # One hop from directly cited results admits new contributions without
    # absorbing every branch that happens to cite a common basic prerequisite.
    for ident in active-set(result):
        if set(all_insights[ident].get('references',[]))&seeds:result[ident]='follow-up'
    return result


def format_paths(content,prefix=None):
    prefix=os.environ.get('PUBLIC_PREFIX','') if prefix is None else prefix
    return re.sub(r'(?<![\w/])/(?:api/v1|docs|openapi\.json)',lambda match:prefix+match.group(0),content)
