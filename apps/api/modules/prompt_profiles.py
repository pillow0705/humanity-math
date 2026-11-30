"""Selectable prompt copies; published mathematical task contracts stay intact."""
import copy,json,os,re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]/'prompts'
NAMES={'insight_explore','insight_review','lean_target','lean_target_alignment','lean_work','research_synthesis','insight_early_submission','research_synthesis_early_submission'}
ACTIVE_PROFILE=json.loads((ROOT/'active-profile.json').read_text())['active_profile']
PROBLEM_ID='P003'
GRAPH_ID='basin'
if ACTIVE_PROFILE not in {'standard','route03'}:raise RuntimeError('Unsupported active prompt profile')


def selected(problem_id=None,requested=None):
    profile=ACTIVE_PROFILE if requested is None else requested
    if profile not in {'standard','route03'}:raise ValueError('Unsupported prompt profile')
    return 'standard' if problem_id is not None and problem_id!=PROBLEM_ID else profile


def text(name,problem_id=None,requested=None):
    if name not in NAMES:raise ValueError('Unsupported prompt name')
    directory=ROOT/'profiles/route03' if selected(problem_id,requested)=='route03' else ROOT
    return (directory/(name+'.md')).read_text()


def notice(requested=None):
    if selected(requested=requested)=='route03':return (ROOT/'profiles/route03/campaign.md').read_text()+'\n\n'
    return ''


def context(tx,problem_id,prefix=''):
    if selected(problem_id)!='route03':return None
    from apps.api.modules.synthesis import get_guide
    guide=get_guide(tx,problem_id)
    graph=next((g for g in guide['header']['graphs'] if g['id']==GRAPH_ID),None)
    return dict(profile='route03',problem_id=PROBLEM_ID,graph_id=GRAPH_ID,display_label='03',
                status='available' if graph else 'awaiting_target_graph',graph=copy.deepcopy(graph),
                guide_hash=guide['content_hash'],guide_url=prefix+'/api/v1/problems/'+PROBLEM_ID+'/research-guidance',
                active_insight_index_url=prefix+'/api/v1/insights/ranking?problem_id='+PROBLEM_ID+'&limit=100&offset=0',
                compact_library_url=prefix+'/api/v1/problems/'+PROBLEM_ID+'/insight-graph',
                instruction='Survey the entire active library and direct research toward the current basin proof gaps. Preserve the exact assigned Review/Lean targets and submission schemas.')


def format_paths(content,prefix=None):
    prefix=os.environ.get('PUBLIC_PREFIX','') if prefix is None else prefix
    return re.sub(r'(?<![\w/])/(?:api/v1|docs|openapi\.json)',lambda match:prefix+match.group(0),content)
